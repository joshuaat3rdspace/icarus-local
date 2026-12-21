"""Actions are typed records from direct signed text. No model selects a capability."""
from pathlib import Path
import hashlib
import json
import os
import re
import tempfile

from phone_store import ID
import worker

ROOT=Path.home()/".local/share/icarus/linq"
UNAVAILABLE="No active approval matched. Nothing new was authorized. Check the last outcome before trying again."
BAD="The proposal was withheld. Check the command, addresses or local permissions."
UNKNOWN="I could not verify the final action. Check the destination before repeating it."
ADDRESS=re.compile(r"[A-Za-z0-9_.+-]{1,64}@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,24}")


def propose(locker, row, kind, values, preview):
    if kind not in {"mail","desktop","stage","suite","connector","release","agent_open","agent_check","agent_apply",
                    "brain","diagnostics","media","workspace","capture","ergo","uv_prune","trash_one"}:
        raise ValueError("Unknown action")
    if not preview or not preview.isprintable() or len(preview)>397:
        return "Too long for a complete preview. Shorten it. No action taken."
    item=dict(kind=kind,values=values,preview=preview,mid=row["mid"],created=locker.box.now())
    key=locker.put("confirm",item)
    return f"{preview} Expires in 5 min. Send DENY {key} to cancel. To proceed send exactly APPROVE {key}"


def email(locker, row, text):
    import organizer
    parts = [s.strip() for s in text.split("|")]
    if len(parts)!=3:
        return "Format: send email address | subject | short body. Only use non-sensitive content."
    to,subject,body=parts
    if (not ADDRESS.fullmatch(to) or len(to)>100 or not 0<len(subject)<=60 or not 0<len(body)<=190
            or not (subject+body).isascii() or any(not s.isprintable() for s in parts)
            or worker._LINK.search(worker._normalize(subject+" "+body))
            or re.search(r"(?i)\b(?:approve|deny|wire|payment|purchase|reset|payroll|bank|invoice)\b",text)):
        return BAD
    try:
        sender=organizer.prepare_mail(to,subject,body)
    except (RuntimeError,ValueError,OSError):
        return "Cannot verify the sending account. Check Apple Mail and run icarus-text authorize-mail on the Mac."
    if not isinstance(sender,str) or not ADDRESS.fullmatch(sender) or len(sender)>100:
        return BAD
    return propose(locker,row,"mail",dict(sender=sender,to=to,subject=subject,body=body),
                   f"Send one email from {sender} to {to} | Subject {subject} | Body {body} |")


def desktop(locker,row,task):
    import desktop
    spec=desktop.propose(task)
    if spec:
        return propose(locker,row,"desktop",spec,spec["preview"])
    return None


def stage(locker, row, key):
    item=dict(locker.rows("report")).get(key)
    if not item or item.get("kind")!="fix":
        return "No eligible patch found. Use the ID from a completed project fix."
    display=item["file"].replace(".","[.]")
    return propose(locker,row,"stage",dict(report=key,hash=hashlib.sha256(item["body"].encode()).hexdigest()),
        f"Create an isolated copy of {display} with patch {key} in {item['alias']} staging. Original unchanged.")


def _publish_copy(locker,key,values,cancelled):
    import project
    row=dict(locker.rows("report")).get(values["report"])
    if not row or row["kind"]!="fix" or hashlib.sha256(row["body"].encode()).hexdigest()!=values["hash"]:
        raise ValueError("Patch unavailable")
    root=locker.root(row["alias"])
    target=ROOT/"staged"
    target.mkdir(mode=0o700,exist_ok=True)
    if target.resolve()!=target or target.stat().st_uid!=os.getuid() or target.stat().st_mode & 0o077:
        raise ValueError("Invalid staging directory")
    folder=target/key
    folder.mkdir(mode=0o700)
    if cancelled(): raise ValueError("Cancelled")
    project.stage(root,row["task"],row["body"],folder,expected_source_hash=row["source"])
    return "Created a checked copy in private staging "+key+". No changes to the live project."


def _perform(locker,key,item,cancelled):
    kind, spec=item["kind"],item["values"]
    if cancelled(): raise ValueError("Cancelled")
    if kind in ("agent_open","agent_check","agent_apply"):
        import agent_session
        return agent_session.execute(locker,kind,spec,cancelled)
    if kind in ("uv_prune","trash_one"):
        import maintenance
        return maintenance.execute(kind,spec,cancelled)
    if kind=="brain":
        import brain
        return brain.execute(spec,cancelled)
    if kind=="diagnostics":
        import diagnostics
        worker.release_model()
        return diagnostics.execute(spec,cancelled)
    if kind=="media":
        import media_jobs
        return media_jobs.execute(locker,spec,cancelled)
    if kind in ("workspace","capture","ergo"):
        import requests_local
        return requests_local.execute(locker,kind,spec,cancelled)
    if kind=="desktop":
        import desktop
        return desktop.execute(spec,cancelled)
    if kind=="mail":
        import organizer
        ok=organizer.send_mail(**spec,cancelled=cancelled)
        return "Apple Mail accepted the outgoing message. Delivery is unverified." if ok is True else UNKNOWN
    if kind=="stage":
        return _publish_copy(locker,key,spec,cancelled)
    if kind=="suite":
        import suites
        return suites.execute(locker,spec,cancelled)
    if kind=="connector":
        import phone_mcp
        return phone_mcp.execute(locker,spec,cancelled)
    if kind=="release":
        report=dict(locker.rows("report")).get(spec["id"])
        if not report or report["kind"] not in {"review","mail","calendar"}:
            return UNAVAILABLE
        # Only the screened summary computed for this request can ever leave the Mac.
        if not report.get("summary") or report["summary"]!=spec["summary"]:
            return UNAVAILABLE
        return report["summary"]
    raise ValueError("Unknown action")


def decide(locker,row,provider,cmd,key,safe):
    key=key.lower()
    if cmd not in ("approve","deny") or not ID.fullmatch(key):
        return UNAVAILABLE
    if cmd=="deny":
        return "Cancelled." if (locker.delete("confirm",key) or locker.delete("review",key)) else UNAVAILABLE
    item=dict(locker.rows("confirm")).get(key)
    b=locker.box
    if not item or item["mid"]==row["mid"] or row["deadline"]-600<item["created"]-3:
        return UNAVAILABLE
    # Require a fresh, later, verified owner message. The challenge must itself
    # have reached the pinned iMessage thread. Never accept a quoted approval.
    with b.lock:
        previous=b.db.execute("SELECT chat,outid,received FROM jobs WHERE mid=?",(item["mid"],)).fetchone()
    if not previous or previous["chat"]!=row["chat"] or previous["received"]>=row["received"] or not previous["outid"]:
        return UNAVAILABLE
    try:
        if (not safe() or not provider.check_contacts(b.cfg["org"]) or not provider.check_chat(row["chat"])
                or provider.receipt(row["chat"],previous["outid"]) not in ("delivered","read")):
            return UNAVAILABLE
    except Exception:
        return "Could not verify the original iMessage delivery. No approval consumed."
    if not safe(): return UNAVAILABLE
    # Commit the spend *before* handing off to the OS. A crash cannot replay a send.
    try:
        locker.consume(key,item,"confirm")
    except ValueError:
        return UNAVAILABLE
    try:
        return _perform(locker,key,item,lambda:not safe())
    except Exception:
        return UNKNOWN
