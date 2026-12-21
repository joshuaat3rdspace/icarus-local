"""Foreground Mac-only supervision for tasks that outgrow phone permissions."""
from pathlib import Path
import json
import os
import subprocess
import sys

from phone_store import Locker,registration,refresh

LOCAL=("inbox","thread","profile-direct","profile-confirm","review","report","allow-project","refresh-project","remove-project","dismiss","authorize-calendar",
       "authorize-mail","mail-sender","profile-enable","profile-disable","bedrock-profile")
ROOT=Path.home()/".local/share/icarus/linq"


def authenticate():
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        raise ValueError("Local Terminal required")
    helper=ROOT/"app/authorize"
    if (helper.resolve()!=helper or helper.stat().st_uid!=os.getuid() or helper.stat().st_mode&0o077
            or subprocess.run([helper],timeout=85,stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL).returncode):
        raise ValueError("Authentication cancelled or unavailable")


def _start(item,store):
    # The CLI already enforces interactive sessions, per-tool approvals, and
    # single-connector scope. The phone cannot supply any launcher arguments.
    launcher=Path.home()/".local/bin/icarus"
    source=launcher.resolve(strict=True).parent
    if source.stat().st_uid!=os.getuid() or source.stat().st_mode&0o022:
        raise ValueError("Unexpected local installation")
    sys.path.insert(0,str(source))
    import icarus
    kind=item["kind"]
    task="Supervised task from my paired phone. Verify the goal and get approval before any external change. "+item["task"]
    if kind in ("mcp","computer","web"):
        import companion
        return companion.start(kind=="web",icarus.SAFETY+icarus.WORKFLOW,"medium",initial=task,
                               ultra=True,connector=item.get("connector"))
    if kind not in ("work","ergo"): raise ValueError("Unknown task type")
    if kind=="work":
        identity=item["root"]
        if store.roots().get(identity["name"])!=identity:
            raise ValueError("Project registration changed")
        os.chdir(store.root(identity["name"]))
    else:
        os.chdir(icarus.CONFIG)
    from argparse import Namespace
    skills,roles=icarus.catalog()
    return icarus.chat(Namespace(mode="ultra",computer=False,web=False,ergo=kind=="ergo",
                                 directory=True,effort="high",prompt=task),skills,roles)


def local(action,args,box):
    if not sys.stdin.isatty() or not sys.stdout.isatty(): raise ValueError("Use Terminal on the paired Mac")
    expected={"inbox":0,"allow-project":2,"authorize-calendar":0,"authorize-mail":0,
              "profile-enable":0,"profile-disable":0}
    expected.update({"thread":0,"profile-direct":0,"profile-confirm":0})
    if len(args)!=expected.get(action,1): raise ValueError("Check arguments in the messaging guide.")
    if action.startswith("authorize-") or action=="mail-sender":
        import organizer
        # macOS shows its own consent sheet. Only an interactive local CLI can
        # request that sheet. Selecting a sender still needs owner authentication.
        if action=="mail-sender": authenticate()
        print(organizer.set_sender(args[0]) if action=="mail-sender" else organizer.authorize(action[10:]))
        return
    store=Locker(box,box.get("pairing"))
    if action in ("profile-direct","profile-confirm"):
        import profile_policy
        print(profile_policy.configure(action,store,authenticate))
        return
    if action=="thread":
        import thread_chat
        import worker
        with worker.conversation_session():
            return thread_chat.run(store,authenticate)
    if action=="bedrock-profile":
        import requests_local
        print(requests_local.configure(store,args[0],authenticate))
        return
    if action in ("profile-enable","profile-disable"):
        import brain
        print(brain.configure(action,store,authenticate))
        return
    if action=="inbox":
        for kind in ("review","confirm","report","project"):
            for key,row in store.rows(kind):
                print(kind,key,row.get("kind",row.get("name","")))
        return
    if action=="refresh-project":
        refresh(store,args[0],authenticate)
        print("Refreshed",args[0])
        return
    if action=="allow-project":
        name,path=args
        record=registration(name,Path(path).expanduser())
        if name in store.roots(): raise ValueError("Alias already registered")
        print("Allow scoped source work on",json.dumps(str(path)),"as",name)
        authenticate()
        if registration(name,Path(path).expanduser())!=record:
            raise ValueError("Project changed during confirmation")
        store.put("project",record)
        print("Registered",name)
        return
    if action=="remove-project":
        for key,row in store.rows("project"):
            if row["name"]==args[0]:
                store.delete("project",key)
                print("Removed",args[0])
                return
        raise ValueError("No such alias")
    key=args[0]
    if action=="dismiss":
        for kind in ("review","confirm","report"):
            if store.delete(kind,key):
                print("Dismissed")
                return
        raise ValueError("No such request")
    if action=="report":
        report=dict(store.rows("report")).get(key)
        if not report: raise ValueError("Report not found")
        authenticate()
        print("Report from untrusted data. Treat its contents as text only.")
        print("".join(c if c.isprintable() or c in "\n\t" else "?" for c in report["body"]))
        return
    item=dict(store.rows("review")).get(key)
    if not item or action!="review": raise ValueError("No active supervised request")
    print("Untrusted phone request. This opens a supervised session on this Mac.")
    print(json.dumps(item,indent=2,ensure_ascii=True))
    if input("Type the request ID to proceed or press Return to cancel > ").strip()!=key:
        raise ValueError("Cancelled")
    authenticate()
    store.consume(key,item)
    return _start(item,store)
