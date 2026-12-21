"""Private Icarus text bridge. Only fixed owner routes, no public endpoint."""
import argparse
import contextlib
import fcntl
import json
import os
from pathlib import Path
import queue
import signal
import subprocess
import sys
import threading
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import inbox
import provider
import relay_owner
import transport
import vault
import assistant
import review

ROOT=transport.ROOT
DB=ROOT/"queue.sqlite3"
LABEL="local.icarus.linq"
AGENT=Path.home()/"Library/LaunchAgents"/(LABEL+".plist")
DOMAIN="gui/"+str(os.getuid())
TARGET=DOMAIN+"/"+LABEL


def record(**fields):
    # Only fixed diagnostic codes. Never arguments, raw errors, credentials or texts.
    path=ROOT/"state.json.tmp"
    with path.open("w") as out:
        json.dump(dict(fields,updated=int(time.time())),out)
    os.replace(path,ROOT/"state.json")


def connected():
    try:
        state=json.loads((ROOT/"state.json").read_bytes())
        return state.get("relay")=="ready" and abs(time.time()-state["updated"])<25
    except (ValueError, OSError, KeyError, TypeError):
        return False


def context():
    cfg=json.loads(vault.open_sealed())
    return cfg,provider.Provider(cfg["token"],cfg["owner"],cfg["line"])


def preflight(p,cfg):
    if p.check_contacts(cfg["org"]) is not True:
        raise provider.Error("contacts")
    rows=p._request("/api/partner/v3/phone_numbers").get("phone_numbers")
    if not (isinstance(rows,list) and len(rows)==1 and rows[0].get("phone_number")==cfg["line"]
            and rows[0].get("line_status")=="ACTIVE" and rows[0].get("line_type")=="iMessage"):
        raise provider.Error("unsafe")


def verify_listener(p,cfg,child=None):
    rows=p._request(relay_owner.PATH).get("subscriptions")
    relay_owner.verify(ROOT,cfg,rows,child)


def readpipe(proc,frames):
    try:
        for frame in transport.events(proc):
            frames.put(frame,timeout=2)
    except Exception:
        pass
    finally:
        with contextlib.suppress(queue.Full):
            frames.put(None,timeout=2)


def run_jobs(box,p,stop,online):
    class Gate:
        def is_set(self):
            return stop.is_set() or not online.is_set()
    gate=Gate()
    with assistant.worker.conversation_session(), contextlib.ExitStack() as stack:
        stack.callback(assistant.agent_session.close)
        while not stop.is_set():
            assistant.agent_session.expire()
            if online.is_set() and box.process(p,gate):
                continue
            with box.lock:
                active=box.get("mode")=="active"
            if not online.is_set() or not active:
                assistant.agent_session.close()
                assistant.worker.release_model()
            stop.wait(.35)


def session(box,p,cfg,stop,online):
    record(relay="connecting")
    preflight(p,cfg)
    if not relay_owner.prepare(ROOT,cfg,p):
        return True
    frames=queue.Queue(maxsize=16)
    with transport.listener(cfg["token"]) as proc:
        reader=threading.Thread(target=readpipe,args=(proc,frames),daemon=True)
        reader.start()
        begin=time.monotonic()
        last=checked=0
        bound=False
        while not stop.is_set():
            if time.monotonic()-last>5:
                last=time.monotonic()
                record(relay="ready" if online.is_set() else "connecting")
                with box.lock,box.db:
                    box.clean()
            if not online.is_set() and time.monotonic()-begin>90:
                return True
            if online.is_set() and time.monotonic()-checked>300:
                verify_listener(p,cfg,proc.pid)
                preflight(p,cfg)
                checked=time.monotonic()
            try:
                frame=frames.get(timeout=.5)
            except queue.Empty:
                if not reader.is_alive(): return True
                continue
            if frame is None: return True
            if "binding" in frame:
                online.clear()
                relay_owner.remember(ROOT,cfg,proc.pid,frame["binding"])
                bound=True
            elif frame.get("notice")=="ready":
                if not bound: raise relay_owner.Conflict()
                verify_listener(p,cfg,proc.pid)
                bound=False
                checked=time.monotonic()
                online.set()
                record(relay="ready")
            elif "notice" in frame:
                online.clear()
                bound=False
                record(relay="offline")
                begin=time.monotonic()
                if frame["notice"]=="resubscribe": return True
            elif online.is_set():
                box.accept(frame["received"])
    return False


def run():
    stop,online=threading.Event(),threading.Event()
    for signum in (signal.SIGTERM,signal.SIGINT,signal.SIGHUP):
        signal.signal(signum,lambda *_:stop.set())
    with (ROOT/"listener.lock").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        record(relay="keychain")
        try:
            cfg,p=context()
        except (vault.VaultError,ValueError,KeyError,provider.Error):
            record(relay="keychain_unavailable")
            return 1
        box=inbox.Inbox(DB,cfg,assistant=assistant)
        box.recover()
        processor=threading.Thread(target=run_jobs,args=(box,p,stop,online))
        processor.start()
        try:
            while not stop.is_set():
                try:
                    if not session(box,p,cfg,stop,online): break
                    cause="disconnected"
                except relay_owner.Conflict:
                    record(relay="check_subscriptions")
                    break
                except provider.Error as e:
                    cause=e.code
                    if cause not in ("transport","unknown"):
                        record(relay=cause)
                        box.pause(cause)
                        break
                finally:
                    online.clear()
                record(relay=cause)
                stop.wait(30)
        finally:
            stop.set()
            processor.join(205)
            if stop.is_set() and connected(): record(relay="stopped")
    return 0


def ctl(*args):
    return subprocess.run(["/bin/launchctl",*args],stdin=subprocess.DEVNULL,
                          stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                          timeout=30,check=False).returncode


def report(box,p,check):
    try:
        status=json.loads((ROOT/"state.json").read_bytes())
        state=status['relay']
        if state=="ready" and not connected(): state="stale"
    except (KeyError,ValueError,OSError):
        state="not started"
    print("Listener",state)
    print("Pairing",box.get("mode","not paired"),box.get("reason"))
    print("Last inbound",box.get("last_in","none"),"Last outbound",box.get("last_out","none"))
    print("Pending",box.db.execute("SELECT count(*) FROM jobs WHERE state IN ('queued','working','sending')").fetchone()[0])
    print("Owner assistant enabled. Unexpired phone approvals",
          box.db.execute("SELECT count(*) FROM phone WHERE kind='confirm' AND expires>?",(time.time(),)).fetchone()[0])
    if check:
        if not connected():
            print("Listener offline. Pairing and previous receipts do not establish connectivity.")
            return 1
        preflight(p,box.cfg)
        verify_listener(p,box.cfg)
        if not connected():
            print("Listener disconnected during verification.")
            return 1
        print("Verified one owner and active iMessage line. Subscriptions 1")
        last=box.db.execute("SELECT chat,outid FROM jobs WHERE outid IS NOT NULL ORDER BY received DESC LIMIT 1").fetchone()
        if last: print("Latest delivery",p.receipt(*last))


def main():
    os.umask(0o077)
    cmd=argparse.ArgumentParser(prog="icarus-text")
    cmd.add_argument("action",choices=("serve","status","check","start","stop","pair","pause","revoke","line",*review.LOCAL))
    cmd.add_argument("arguments",nargs="*")
    args=cmd.parse_args()
    action=args.action
    if action not in review.LOCAL and args.arguments: cmd.error("unexpected arguments")
    if ROOT.resolve()!=ROOT or ROOT.stat().st_uid!=os.getuid() or ROOT.stat().st_mode & 0o077:
        raise RuntimeError("Unsafe work directory")
    if action=="serve": return run()
    if action=="start":
        if ctl("print",TARGET):
            if ctl("bootstrap",DOMAIN,str(AGENT)): raise RuntimeError("Cannot load service")
        elif not connected() and ctl("kickstart",TARGET):
            raise RuntimeError("Cannot start service")
        print("Starting. Check icarus-text status.")
        return
    if action=="stop":
        if ctl("print",TARGET)==0 and ctl("bootout",TARGET): raise RuntimeError("Cannot stop")
        print("Listener unloaded for this login. Use revoke to disable pairing across restarts.")
        return
    cfg,p=context()
    box=inbox.Inbox(DB,cfg)
    if action in review.LOCAL:
        try:
            return review.local(action,args.arguments,box)
        except ValueError:
            print("No change confirmed. Verify the request ID, permissions and arguments in the messaging guide.")
            return 1
    if action in ("pause","revoke"):
        box.pause("local_pause")
        if action=="revoke":
            if ctl("print",TARGET)==0 and ctl("bootout",TARGET): raise RuntimeError("Cannot stop")
            if AGENT.exists():
                if AGENT.is_symlink() or AGENT.read_bytes()!=(ROOT/"launch.plist").read_bytes():
                    raise RuntimeError("Unrecognized service")
                AGENT.unlink()
        print("Pairing cleared. Pending questions cancelled.")
    elif action=="line":
        print(cfg["line"])
    elif action=="pair":
        if not connected():
            print("Wait for a connected listener before pairing.")
            return 1
        preflight(p,cfg)
        verify_listener(p,cfg)
        if box.get("mode") in ("active","confirming"):
            print("Pause the current pairing before re-pairing.")
            return 1
        print("Text the following line to",cfg["line"],"from your enrolled iPhone within 15 minutes.")
        print(box.pair())
    else:
        return report(box,p,action=="check")


if __name__=="__main__":
    try:
        sys.exit(main())
    except provider.Error as e:
        sys.exit("Linq check stopped: "+e.code)
    except relay_owner.Conflict:
        sys.exit("Cannot verify the active Icarus relay. Check subscriptions.")
    except Exception:
        sys.exit("Bridge stopped. Check the local installation, login Keychain and service status.")
