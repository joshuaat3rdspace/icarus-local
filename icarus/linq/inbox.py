"""One owner, one device, one chat. Only called from the signed listener pipe."""
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import subprocess
import threading
import time
from datetime import datetime
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
import provider
import worker

ID = re.compile(r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}", re.I)
OPTOUT = re.compile(r"stop|unsubscribe|opt[ -]?out|cancel|end|quit", re.I)
PAIR = re.compile(r"Icarus[ \t\r\n]+pair[ \t\r\n]+([0-9a-f]{16})")
CONFIRM = ("Icarus is connected. Send Icarus help for actions. "
           "Keep sensitive details out of messages. Send STOP to pause.")
OFFLINE = "I couldn't complete that question safely. Try a short, non-sensitive text question."
GUIDANCE = ("I couldn't use that message safely. Try a short question without sensitive details "
            "or links. For private work, open Terminal on your Mac and run icarus. "
            "Text Icarus help for supported requests.")
_DECISION = re.compile(r"(?:approve|deny)(?: [a-f0-9]{10})?", re.I | re.ASCII)
_LEAD = r"^\W*(?:(?:hey )?icarus[,!:]? )?(?:please )?/?"
_CONTROL = re.compile(_LEAD + r"(?:approve|deny|unpair|pair|stop|cancel|quit|end|unsubscribe|opt[ -]?out)\b"
                      r"|\b(?:approve|deny|pair)\W+[a-f0-9]{4,}\b|\bicarus pair\b")
_RECORD = re.compile(_LEAD + r"(?:stage|details|replace|forget)\b")
MAX_AGE = 600
PENDING = ("queued", "working")


class Denied(Exception):
    pass


def require(value, reason):
    if not value:
        raise Denied(reason)


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def timestamp(value):
    parsed = datetime.fromisoformat(value)
    require(parsed.tzinfo is not None, "time")
    return parsed.timestamp()


def read_event(event, cfg, now, *, allow_chat=False):
    """The sender, device and destination come from provider metadata alone."""
    require(event["event_type"] == "message.received" and
            event["partner_id"] == cfg["partner"], "account")
    require(event.get("webhook_version") == "2026-02-03", "version")
    m = event["data"]
    chat, sender = m["chat"], m["sender_handle"]
    line = chat.get("owner_handle") or {}
    require(all(ID.fullmatch(i) for i in (event["event_id"],m["id"],chat["id"])), "id")
    require(m["direction"] == "inbound" and chat["is_group"] is False, "route")
    require(sender["is_me"] is False and sender["handle"] == cfg["owner"], "sender")
    require(line.get("is_me") is True and line.get("handle") == cfg["line"], "line")
    require(all(h.get("left_at") is None and h.get("status","active") == "active"
                for h in (line,sender)), "inactive")
    parts = m["parts"]
    require(type(parts) is list and len(parts)==1 and parts[0]["type"]=="text", "parts")
    raw = parts[0]["value"]
    require(type(raw) is str and 0 < len(raw) <= 2000, "size")
    raw = raw.replace("\u00a0", " ").replace("\u202f", " ")
    text = raw.strip(" \r\n\t")
    # Copying the displayed phrase on iOS can insert a newline before the nonce.
    # Only the exact enrollment grammar can span lines during local enrollment.
    match = PAIR.fullmatch(text)
    if match:
        text = "Icarus pair " + match[1]
    elif allow_chat and ("\n" in raw or "\r" in raw):
        # Preserve even outer newlines until the job is bound to chat only.
        # Stripping them here could turn a pasted block into a command.
        text = raw.replace("\r\n", "\n").replace("\r", "\n").replace("\t", " ")
    health = (chat.get("health_status") or {}).get("status")
    if health=="OPTED_OUT":
        raise Denied("opted_out")
    require(health=="HEALTHY", "health")
    require(all(x.get("service")=="iMessage" for x in (line,sender,m)), "protocol")
    require(text.replace("\n", " ").isprintable() and text.strip()
            and (allow_chat or "\n" not in text), "content")
    sent = min(timestamp(m["sent_at"]),timestamp(event["created_at"]))
    require(-30 <= now-sent < MAX_AGE and
            all(-30 <= now-timestamp(x) < MAX_AGE for x in (m["sent_at"],event["created_at"])), "time")
    device = m.get("device_id")
    require(type(device) is str and 8<=len(device)<=512 and device.isascii() and device.isprintable(),
            "device_absent")
    require(m.get("device_status") in ("known","first_contact","new"), "device_status")
    return (event["event_id"],m["id"],chat["id"],digest(device),m["device_status"],sent,text)


def _owner_input(assistant, text):
    """Classify only after authenticating the live owner, chat and paired device."""
    multiline = "\n" in text
    normal = worker._normalize(text)
    if not _DECISION.fullmatch(text):
        require(not _CONTROL.search(normal), "filtered")
    if multiline:
        # Check both wrapped sentences and credentials split mid-word by a paste.
        flat = " ".join(text.split())
        lines = text.split("\n")
        joined = worker._normalize("".join(line.strip() for line in lines))
        for part in (normal, joined, *(worker._normalize(line) for line in lines)):
            require(not _CONTROL.search(part) and not _RECORD.search(part), "filtered")
        if (callable(getattr(assistant, "plain_chat", None)) and worker.permitted(flat)
                and not worker._PRIVATE.search(joined) and assistant.allowed(flat)):
            return "chat", flat
    elif assistant.allowed(text):
        return "question", text
    else:
        # Don't send feedback about a malformed authorization or record ID.
        require(not _RECORD.search(normal) and not _DECISION.fullmatch(text), "filtered")
    # Queue a fixed response under the ordinary limits, never the rejected input.
    return "guidance", ""


class Inbox:
    def __init__(self, path, cfg, clock=time.time, *, assistant=None):
        self.assistant=assistant
        self.cfg, self.now = cfg, clock
        self.cipher = AESGCM(bytes.fromhex(cfg["key"]))
        self.lock = threading.RLock()
        self.db = sqlite3.connect(path, timeout=6, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
            PRAGMA secure_delete=ON;
            PRAGMA synchronous=FULL;
            CREATE TABLE IF NOT EXISTS state(k TEXT PRIMARY KEY,v TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS phone(
              id TEXT PRIMARY KEY,kind TEXT NOT NULL,expires INTEGER NOT NULL,data BLOB NOT NULL);
            CREATE TABLE IF NOT EXISTS jobs(
              event TEXT PRIMARY KEY, mid TEXT UNIQUE, chat TEXT, deadline REAL, kind TEXT,
              state TEXT, payload BLOB, sendkey TEXT UNIQUE, outid TEXT, received REAL);
        """)

    def get(self,k,default=""):
        r=self.db.execute("SELECT v FROM state WHERE k=?", (k,)).fetchone()
        return r[0] if r else default

    def set(self,**values):
        self.db.executemany("INSERT OR REPLACE INTO state VALUES(?,?)",
                            ((k,str(v)) for k,v in values.items()))

    def recover(self):
        with self.lock, self.db:
            # An interrupted POST must never be tried a second time.
            self.db.execute("UPDATE jobs SET state='unknown',payload=NULL WHERE state='sending'")
            self.db.execute("UPDATE jobs SET state='queued' WHERE state='working'")
            if self.get("mode")=="confirming" and not self.db.execute(
                    "SELECT 1 FROM jobs WHERE state='queued' AND kind='pair'").fetchone():
                self.pause("unconfirmed")
            self.clean()

    def clean(self):
        now=self.now()
        self.db.execute("DELETE FROM phone WHERE expires>0 AND expires<=?",(now,))
        self.db.execute("UPDATE jobs SET state='expired',payload=NULL WHERE state IN ('working','queued') AND deadline<=?",(now,))
        self.db.execute("DELETE FROM jobs WHERE received<?",(now-86400,))
        if self.get('mode')=="awaiting" and float(self.get("until","0")) < now:
            self.pause("pair_expired")
        if self.get("mode")=="confirming" and not self.db.execute(
                "SELECT 1 FROM jobs WHERE kind='pair' AND state IN ('queued','working','sending')").fetchone():
            self.pause("pair_expired")

    def pause(self,why="paused"):
        with self.lock, self.db:
            self.db.execute("DELETE FROM phone")
            self.set(mode="paused",reason=why,challenge="",device="",chat="",until=0,
                     pairing=secrets.token_hex(16))
            self.db.execute("UPDATE jobs SET state='cancelled',payload=NULL WHERE state IN ('working','queued')")

    def pair(self):
        with self.lock, self.db:
            self.pause()
            text = "Icarus pair " + secrets.token_hex(8)
            self.set(challenge=digest(text),mode="awaiting",until=self.now()+900,
                     reason="pair_requested",attempts=0,begin=self.now())
            return text

    def accept(self,event):
        with self.lock, self.db:
            self.clean()
            try:
                state=self.get("mode")
                ev,mid,chat,device,trust,sent,text=read_event(
                    event,self.cfg,self.now(),allow_chat=bool(self.assistant and state in ("active","confirming")))
                require(not self.db.execute("SELECT 1 FROM jobs WHERE event=? OR mid=?",(ev,mid)).fetchone(),
                        "duplicate")
                if OPTOUT.fullmatch(text):
                    if state in ("active","confirming"):
                        require(self.get("chat")==chat and self.get("device")==device and trust=="known","unpaired")
                    self.db.execute("INSERT INTO jobs(event,mid,chat,kind,state,received) VALUES(?,?,?,'stop','consumed',?)",
                                    (ev,mid,chat,self.now()))
                    raise Denied("opted_out")
                if state=="awaiting":
                    require(self.now() <= float(self.get("until")) and
                            sent>=float(self.get("begin"))-5,"time")
                    if not hmac.compare_digest(digest(text),self.get("challenge")):
                        count=int(self.get('attempts','0'))+1
                        self.set(attempts=count)
                        if count>=5:
                            self.pause("pair_limit")
                        raise Denied("pair_mismatch")
                    self.set(mode="confirming",challenge="",device=device,chat=chat,pairing=mid)
                    kind="pair"
                    text=""
                else:
                    # The single worker finishes confirmation before another job.
                    # Pause cancels these queued questions if confirmation fails.
                    require(state=="active" or (state=="confirming" and self.db.execute(
                        "SELECT 1 FROM jobs WHERE mid=? AND kind='pair' AND state='sending'",
                        (self.get("pairing"),)).fetchone()), "not_ready")
                    require(self.get("chat")==chat and self.get("device")==device and trust=="known","unpaired")
                    if self.assistant:
                        kind,text=_owner_input(self.assistant,text)
                    else:
                        require(not text.casefold().startswith("icarus pair ") and worker.permitted(text),"filtered")
                        kind="question"
                    n=self.db.execute("SELECT count(*) FROM jobs WHERE received>?",(self.now()-60,)).fetchone()[0]
                    load=self.db.execute("SELECT count(*) FROM jobs WHERE state IN ('queued','working','sending')").fetchone()[0]
                    # A seventh quick follow-up can be the answer to our own
                    # preview. Defer eligible paired requests in the existing
                    # encrypted queue. Never extend their original deadlines.
                    require(load<3 and (n<6 or (self.assistant and kind in ("question","chat"))), "busy")
                nonce=os.urandom(12)
                aad=json.dumps([ev,mid,chat,kind]).encode()
                payload=nonce+self.cipher.encrypt(nonce,text.encode(),aad)
                self.db.execute("INSERT INTO jobs VALUES(?,?,?,?,?,?,?,?,?,?)",
                    (ev,mid,chat,sent+MAX_AGE,kind,'queued',payload,secrets.token_hex(20),None,self.now()))
                reason="queued"
            except Denied as error:
                reason=str(error)
                if reason=="opted_out": self.pause(reason)
            except (ValueError,TypeError,KeyError,AttributeError,OverflowError,IndexError):
                reason="malformed"
            self.set(last_in=reason,in_time=int(self.now()))
            return reason

    def claim(self):
        with self.lock,self.db:
            self.clean()
            r=self.db.execute("SELECT * FROM jobs WHERE state='queued' ORDER BY received,rowid LIMIT 1").fetchone()
            if not r: return None
            if self.assistant:
                now=self.now()
                starts=[t for t in json.loads(self.get("starts","[]")) if t>now-60]
                if len(starts)>=6 and r["kind"]!="pair":
                    return None
                # Store only recent timestamps. The rate window survives restarts.
                self.set(starts=json.dumps((starts+[now])[-6:]))
            self.db.execute("UPDATE jobs SET state='working' WHERE mid=?",(r["mid"],))
            return r

    def process(self,p,stopped,model=worker.answer):
        if stopped.is_set(): return False
        with self.lock:
            r=self.claim()
            generation=self.get("pairing")
        if r is None: return False
        mode="confirming" if r["kind"]=="pair" else "active"
        def safe():
            with self.lock:
                return (not stopped.is_set() and self.get("mode")==mode and self.get("pairing")==generation and
                        self.get("chat")==r["chat"] and self.now()<r["deadline"])
        status,outid="failed",None
        try:
            aad=json.dumps([r[k] for k in ("event","mid","chat","kind")]).encode()
            blob=r["payload"]
            text=self.cipher.decrypt(blob[:12],blob[12:],aad).decode()
            if mode=="confirming": reply=CONFIRM
            elif self.assistant:
                require(safe(),"cancelled")
                try:
                    if r["kind"]=="guidance":
                        require(not text,"filtered")
                        reply=GUIDANCE
                    elif r["kind"]=="chat":
                        # Never feed flattened text through the action router, even on restart.
                        chat=getattr(self.assistant,"plain_chat",None)
                        if callable(chat) and worker.permitted(text) and self.assistant.allowed(text):
                            reply=chat(self,generation,r,text,safe)
                        else:
                            reply=GUIDANCE
                    else:
                        require(r["kind"]=="question","filtered")
                        current,_=_owner_input(self.assistant,text)
                        reply=(self.assistant.respond(self,generation,r,p,text,safe)
                               if current=="question" else GUIDANCE)
                    require(type(reply) is str and 0<len(reply)<=500 and reply.isprintable(),"filtered")
                except (ValueError,RuntimeError,TypeError,OSError,KeyError,IndexError,subprocess.SubprocessError):
                    reply="That task did not finish. Check the Mac before retrying any action. Send Icarus help for examples."
            else:
                require(r["kind"]=="question" and worker.permitted(text),"filtered")
                require(safe(),"cancelled")
                try:
                    reply=model(text)
                    require(worker.permitted(reply) and len(reply)<=500,"filtered")
                except (ValueError, RuntimeError):
                    reply=OFFLINE
            require(safe(),"cancelled")
            require(p.check_contacts(self.cfg["org"]),"contacts")
            with self.lock,self.db:
                require(safe(),"cancelled")
                row=self.db.execute("UPDATE jobs SET state='sending',payload=NULL WHERE mid=? AND state='working'",(r["mid"],))
                require(row.rowcount==1,"cancelled")
            # Provider rechecks the live chat before posting. Use a persisted key once.
            outid,status=p.send(r["chat"],reply,r["sendkey"],before_send=safe,anchor=r["mid"])
        except provider.Error as ex:
            status=ex.code
        except Denied as ex:
            status=str(ex)
        except Exception:
            status="unknown"
        with self.lock,self.db:
            self.db.execute("UPDATE jobs SET state=?,outid=?,payload=NULL WHERE mid=? AND state IN ('working','sending')",
                            ("provider_queued" if status=="queued" else status,outid,r["mid"]))
            self.set(last_out=status,out_time=int(self.now()))
            if self.get("mode")==mode and self.get("chat")==r["chat"] and self.get("pairing")==generation:
                if status in ("auth","contacts","unsafe","downgrade","opted_out","unknown"):
                    self.pause(status)
                elif mode=="confirming":
                    if outid:
                        self.set(mode="active",reason="paired")
                    else: self.pause(status)
            return True
