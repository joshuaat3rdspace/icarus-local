"""Short-lived, paired conversational evidence. No prompt, path or command replay."""
from decimal import Decimal
import re

import conversation
import mac_checks
import worker


# Only fixed measurement labels and bounded numbers can become a fact.
_NUMBER = r"([0-9]{1,7}(?:\.[0-9]{1,3})?)"
_FACTS = {
    "free GB": _NUMBER+r" GB free",
    "free percent": _NUMBER+r"% free",
    "Time Machine snapshots": _NUMBER+r" local Time Machine snapshot",
    "marked purgeable": _NUMBER+r" marked purgeable",
    "other linked worktrees": _NUMBER+r" other linked worktrees",
    "linked GB": r"other linked worktrees is "+_NUMBER+r" GB",
    "HEAD logs 30d+": _NUMBER+r" of \d+ HEAD logs",
    "dated HEAD logs": r"of "+_NUMBER+r" HEAD logs",
    "top-level Downloads files": _NUMBER+r" top-level files? in Downloads",
    "top-level GB": r"Estimated size is "+_NUMBER+r" GB",
    "files at least 1 GB": _NUMBER+r" files? uses? 1 GB or more",
    "large file GB": r"1 GB or more \("+_NUMBER+r" GB total",
    "large files 30d+": _NUMBER+r" of those (?:was|were) last modified",
    "large old file GB": r"30 days ago \("+_NUMBER+r" GB",
    "load": r"system load is "+_NUMBER,
    "logical CPUs": _NUMBER+r" logical CPUs",
    "RAM GiB": _NUMBER+r" GiB physical RAM",
    "swap GiB": r"Swap uses "+_NUMBER+r" GiB",
    "battery percent": r"battery is at "+_NUMBER+r"%",
    "uptime days": _NUMBER+r"d\b",
    "uptime hours": _NUMBER+r"h\b",
    "uptime minutes": _NUMBER+r"m\b",
}
for _label in ("Codex","Claude","Downloads","Build data","Local models","Simulators",
               "Android emulators","Caches","Icarus runtime","App archives"):
    _FACTS[_label+" GB"] = re.escape(_label)+" "+_NUMBER+r" GB"


def _extract(reply):
    facts={key:m[1] for key,pattern in _FACTS.items() if (m:=re.search(pattern,reply))}
    if "No swap allocated." in reply:
        facts["swap GiB"]="0"
    return facts


def save(store, topic_id, kind, reply, previous=None):
    if kind not in mac_checks.CHECKS and kind!="advice":
        return
    facts = _extract(reply)
    if not facts:
        return
    parent=None
    if previous and conversation.measurement_topic(kind)==conversation.measurement_topic(previous["kind"]):
        parent=previous["topic"]
    store.put("reading",dict(topic=topic_id, kind=kind, facts=facts,parent=parent,
                              downloads="I can check large files in Downloads." in reply,
                              partial=bool(re.search("partial|unavailable|timed out",reply,re.I)),
                              at=int(store.box.now())))


def _current(store):
    for key,item in store.rows("topic"):
        if conversation._sent(store,item.get("mid")):
            return key,item
    return None,{}


def active(store):
    key,topic = _current(store)
    if topic.get("phase")!="reply":
        return None
    if topic.get("name")=="chat":
        key=topic.get("based_on")
    elif topic.get("name") not in mac_checks.FOCUS:
        return None
    if key:
        for _,row in store.rows("reading"):
            if row.get("topic")==key and 0 <= store.box.now()-row.get("at",0) < 900:
                return row
    return None


def focus(store):
    _,topic=_current(store)
    if topic.get("phase")=="reply" and topic.get("name") in mac_checks.FOCUS:
        return topic["name"]
    row=active(store)
    return conversation.measurement_topic(row["kind"]) if row else "general"


def _chain(store, row):
    """Never inherit across a topic change, a skipped delivery or an expired parent."""
    rows = {item["topic"]:item for _,item in store.rows("reading")}
    result = []
    while row and len(result)<3 and 0 <= store.box.now()-row["at"] < 900:
        result.append(row)
        row=rows.get(row.get("parent"))
    return result


def reference(store, question):
    row=active(store)
    if not row:
        return None
    subject=conversation.measurement_topic(row["kind"])
    if not (mac_checks.related(question,subject) or mac_checks.advance(question) and not store.rows("confirm")):
        return None
    evidence=[]
    seen=set()
    for item in _chain(store,row):
        facts=[]
        for key,value in item["facts"].items():
            if key not in seen and key in _FACTS and type(value) is str and re.fullmatch(_NUMBER,value):
                seen.add(key)
                facts.append(key+" "+value)
        if facts:
            age=int(store.box.now()-item["at"])
            suffix=", partial" if item.get("partial") else ""
            evidence.append((f"Earlier Mac reading ({age}s ago{suffix}). "+", ".join(facts)+".")[:300])
    if not evidence:
        return None
    notes = ("Compare measured sizes in GB. APFS may share blocks. Snapshot bytes, safe deletions "
             "and reclaimable space are unknown. An older HEAD log doesn't prove inactivity. "
             "Downloads file counts exclude subfolders. Subsets overlap with totals. Nothing was deleted."
             if subject=="storage" else
             "Load and swap usage alone do not establish memory pressure or CPU utilization.")
    return row["topic"],evidence+[notes]


def _complete(chain):
    kinds={item["kind"] for item in chain}
    return "sizes" in kinds and ("audit" in kinds or "worktrees" in kinds)


_METRICS = {"disk":("free GB","free space","GB"),"overview":("load","one-minute load",""),
            "performance":("load","one-minute load",""),"battery":("battery percent","battery level","percentage points"),
            "memory":("swap GiB","swap use","GiB")}


def _change(previous,kind,reply,now):
    if kind not in _METRICS:
        return reply
    key,metric,unit=_METRICS[kind]
    before=previous["facts"].get(key)
    after=_extract(reply).get(key)
    if not before or not after:
        return reply
    delta=Decimal(after)-Decimal(before)
    description="unchanged" if delta==0 else ("up " if delta>0 else "down ")+str(abs(delta))
    if delta and unit:
        description+=" "+unit
    prefix=f"Compared with {int(now-previous['at'])}s ago, {metric} is {description}. "
    return prefix+reply if len(prefix+reply)<=500 else reply


def finish(store,kind,reply,text):
    """Replace a circular offer with a concrete recommendation once both scans ran."""
    row=active(store)
    if not row:
        return reply
    if mac_checks.trend(text):
        return _change(row,kind,reply,store.box.now())
    if kind not in ("sizes","worktrees","audit"):
        return reply
    current=_extract(reply)
    chain=[dict(kind=kind,facts=current)]+_chain(store,row)[:2]
    if not current or not _complete(chain):
        return reply
    merged={key:val for item in reversed(chain) for key,val in item["facts"].items()
            if key in _FACTS and key.endswith(" GB") and key not in ("free GB","top-level GB","large file GB","large old file GB")
            and type(val) is str and re.fullmatch(_NUMBER,val)}
    if not merged:
        return reply
    largest=max(merged,key=lambda key:float(merged[key]))
    label=largest[:-3]
    label={"linked":"other linked worktrees","Codex":"Codex worktrees",
           "Claude":"Claude worktrees"}.get(label,label)
    summary=f" I'd review {label} first ({merged[largest]} GB estimated)."
    base=reply.removesuffix(" I can check snapshots and worktrees next.").removesuffix(
        " I can compare other large folders next.")
    offer=" I can check large files in Downloads."
    if label=="Downloads" and len(base+summary+offer)<=500:
        summary+=offer
    return base+summary if len(base+summary)<=500 else base


def _missed_check(store):
    """Recover a legacy missed read only from delivered, matching owner turns.

    No model-provided request or argument is ever parsed here. A switch to
    another subject, a paste, or a missing job ends the chain immediately.
    """
    turns = {v["mid"]:v for _,v in store.rows("turn") if v.get("mid")}
    for item in conversation.recent(store)[:2]:
        mid=item.get("mid")
        if item["name"]!="chat" or not mid or mid not in turns:
            return None
        turn=turns[mid]
        if not conversation.contradiction(turn["assistant"]):
            return None
        with store.box.lock:
            job=store.box.db.execute("SELECT kind FROM jobs WHERE mid=?",(mid,)).fetchone()
        if not job or job[0]!="question" or not worker.permitted(turn["user"]):
            return None
        if not mac_checks.advance(turn["user"]):
            return mac_checks.audit_kind(turn["user"])
    return None


def next_check(store, text):
    """Resolve a direct owner request, or progress a delivered read-only task."""
    previous=focus(store)
    if not mac_checks.advance(text):
        if mac_checks.trend(text):
            row=active(store)
            if row:
                return row["kind"] if row["kind"] in _METRICS else mac_checks.FOCUS[previous]
        if mac_checks.interpret(text,previous) and active(store):
            return None
        return mac_checks.continuation(text,previous)
    # Generic assent can never decide an approval or start a privileged job.
    if store.rows("confirm"):
        return None
    row=active(store)
    if row:
        if row.get("downloads"):
            return "downloads"
        if _complete(_chain(store,row)):
            return None
        return {"disk":"sizes","advice":"sizes","sizes":"audit","audit":"sizes",
                "worktrees":"sizes","snapshots":"worktrees","overview":"performance",
                "memory":"performance","uptime":"performance","battery":"battery",
                "performance":"performance"}.get(row["kind"])
    return _missed_check(store)
