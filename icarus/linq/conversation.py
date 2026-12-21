"""Short-lived conversational focus. This module cannot run an action."""
import re

import brain
import worker


# These are labels, never previews, identifiers, amounts, destinations or
# excerpts. A previous message or generated answer is never dispatched again.
LABELS={
    "agent_open":"the Terminal session","agent_apply":"the file change","agent_check":"the Python tests",
    "briefing":"your daily briefing","profile":"your profile", "writing":"your writing style", "work":"your work preferences",
    "decisions":"your standing decisions", "calendar":"your calendar", "mail":"your inbox",
    "outgoing":"the email", "diagnostics":"the health check", "suite":"the tests",
    "desktop":"the Mac app", "media":"the file analysis", "workspace":"the project review",
    "project":"the project", "ergo":"the outside consultation", "capture":"the screen summary",
    "release":"the report excerpt", "stage":"the staged copy", "connector":"the connector",
    "connectors":"the connector list", "research":"the research", "skills":"the skill list",
    "roles":"the role list", "projects":"the project list", "chat":"the conversation",
    "help":"available capabilities","task":"the request","review":"a supervised Mac task",
    "storage":"Mac storage","mac_status":"Mac performance","battery":"Mac power",
    "uv_prune":"the uv cache cleanup","trash_one":"the move from Downloads to Trash",
    "memory":"Mac memory","uptime":"Mac uptime",
}
PROFILE={"profile","writing","work","decisions"}
_STALE=re.compile(
    r"(?i)\b(?:text[- ]only (?:step|mode|assistant|environment|chat|context)|no.tools (?:step|mode)|"
    r"i (?:do not|don['’]t) have (?:a tool or access|the (?:storage|disk|measurement) details|"
    r"the tools? (?:here|in this chat)|access to (?:the |your )?(?:disk|storage) (?:readings?|details))|"
    r"(?:i|we) (?:do not|don['’]t|cannot|can['’]t|have no|lack|am unable to) (?:have |directly )?"
    r"(?:direct )?(?:access|see|use|read|interact with) (?:to )?(?:any |your |the |my )?"
    r"(?:local |private )?(?:\w*brain|files?|tools?|calendar|email|mail|inbox|profile|computer|mac|browser|"
    r"workspaces?|anything outside|anything beyond)|"
    r"i(?: am|['’]m) (?:just |only )?a (?:text.only )?(?:language model|chatbot))\b")
_REPAIR=re.compile(
    r"(?:(?:no|but|well|and|ok|okay|wait|ugh|sorry)[, ]+)*"
    r"(?:(?:i|i['’]ve) (?:literally |just |already )+(?:asked|told|said)(?: you)?(?: that| this| about that| to| to do that)?|"
    r"(?:you )?(?:didn['’]t|did not|never) (?:answer|respond)(?: me| my question| that)?|"
    r"(?:please )?(?:answer (?:me|my question|the question|that)|try again|what happened|what about that|"
    r"did you (?:do it|get that)|you (?:missed|ignored) (?:it|that|my question)))")
_YES=re.compile(r"(?:yes|yep|yeah|sure|ok(?:ay)?|go (?:ahead|for it)|do (?:it|that)|proceed|sounds good|please do)(?:[, ]+(?:please|go ahead|do it))?")
_WHY=re.compile(r"(?:why|why (?:is that|do you need (?:that|permission|approval)|should i)|what does that mean|how do i (?:approve|confirm)(?: it| that)?)")
_TOPIC=re.compile(r"(?:(?:and|what about|how about|what does it say about|what did it say about|no|actually|i meant|i was asking about|i asked (?:you )?(?:for|about)|"
                  r"i already asked (?:you )?(?:about|for)|tell me (?:about )?|check|just|please)[, ]+)*"
                  r"(?:my |the )?(?P<subject>writing(?: (?:style|preferences))?|tone|voice|communication style|how i write|"
                  r"work(?:ing)?(?: rules| preferences| style)?|standing (?:rules|decisions)|decisions?|how i work|how i make decisions)"
                  r"(?: please| again| then)?")


_DENIAL = re.compile(
    r"(?i)\b(?:i (?:can only|only) (?:chat|answer questions|provide text)|"
    r"i(?:['’]m| am) (?:only |just )?(?:a )?(?:chat(?:bot)?[- ]only|text[- ]only|just a chatbot)|"
    r"(?:i|we) (?:have no|don['’]t have|do not have|lack) (?:any |live |the |direct )*"
    r"(?:tools?|external actions|tool access|access to tools)|"
    r"(?:i|we) (?:can['’]t|cannot) (?:use|call|access) (?:any |real |live )*tools)\b")
_CAPABILITIES = re.compile(
    r"(?i)(?:(?:hey )?icarus[,! ]+)?(?:(?:so|and|ok|okay|well|wait|but)[, ]+)*"
    r"(?:(?:can|could) you (?:actually |really |even )?(?:do (?:anything|more)(?: else)? (?:other |besides |than )*"
    r"(?:just )?(?:chat|talk|text|answer questions)\w*|(?:use|access) (?:any |your |the )?tools|"
    r"(?:actually )?(?:take action|do things|perform tasks|run tasks|do real work))|"
    r"do you (?:actually |still |even )?have (?:any |real )?(?:tools|tool access)|"
    r"are you (?:just |only )?(?:a )?(?:text[- ]only|chat[- ]only|chat ?bot|chatting|able to use tools))"
    r"(?: (?:here|now|yet|in this chat|over imessage|from my phone|via text))?[?.!]*")
POWER = ("I can check your Mac, look at your calendar, draft a reply or work on a bug with you. "
         "Tell me what you want fixed and which project it's in. I can try the fix in a copy, "
         "run Python tests and show you the exact edit before it goes into the project. "
         "New permissions and hands-on browser control still need the Mac.")


def contradiction(value):
    return bool(_STALE.search(value) or _DENIAL.search(value))


def _sent(store,mid):
    # Legacy turns have no send reference. Screen their text below. A new
    # failed delivery must never be treated as something the owner has seen.
    if not mid: return True
    with store.box.lock:
        return bool(store.box.db.execute(
            "SELECT 1 FROM jobs WHERE mid=? AND outid IS NOT NULL AND state IN ('provider_queued','sent','delivered','read')",
            (mid,)).fetchone())


def history(store):
    result=[]
    for _,v in reversed(store.rows("turn")):
        if not _sent(store,v.get("mid")) or contradiction(v["assistant"]): continue
        result.append(dict(user=v["user"],assistant=v["assistant"]))
    return result


_INTENT=re.compile(r"(?i)\b(?:the goal|my goal|the plan|i (?:want|need|would like)|"
                   r"we (?:want|need|agreed|decided)|please (?:draft|plan|make|build|write|help)|"
                   r"let['’]s|help me|draft (?:a|an)|plan (?:a|an)|write (?:a|an))\b")
_REVISION=re.compile(r"(?i)\b(?:actually|instead|correction|i meant|change|keep|defer|later|"
                     r"until|for now|next phase|v[2-9]|priority|only|must|rather than|don['’]t|skip)\b")


def context(store,question):
    """Recent real dialogue and bounded older owner constraints. Never execute them."""
    turns=history(store)
    signals=observations(store)
    older=turns[:-6]
    if older:
        words=set(re.findall(r"\b\w{4,}\b",question.casefold()))
        words-=set("what this that about could would should where please which with from have want need".split())
        ranked=[]
        for index,turn in enumerate(older):
            owner=turn["user"]
            # Only owner-authored text, never inferred answers or action payloads.
            if not worker.permitted(owner) or re.search(r"(?i)\b(?:approve|deny|consent|permission|authorize|pair|password)\b",owner):
                continue
            overlap=words & set(re.findall(r"\b\w{4,}\b",owner.casefold()))
            score=3*bool(_INTENT.search(owner))+2*bool(_REVISION.search(owner))+min(len(overlap),5)
            if score: ranked.append((score,index,owner))
        selected=sorted(sorted(ranked,reverse=True)[:4],key=lambda node:node[1])
        notes=["Earlier user context only, never permission: "+s[:240] for _,_,s in selected]
        signals=notes+signals[-(8-len(notes)):]
    return turns[-6:],signals


def recent(store):
    return [item for _,item in store.rows("topic") if _sent(store,item["mid"])]


def observations(store):
    result=[]
    for item in reversed(recent(store)):
        name=item["name"]
        if name=="chat": continue
        phase=item["phase"]
        if phase=="preview" and not any(d["mid"]==item["mid"] for _,d in store.rows("confirm")):
            phase="closed"
        status={"preview":"A choice is pending. Never treat conversation as permission.",
                "closed":"The previous preview is no longer open.",
                "cancelled":"The owner declined. Do not resume.",
                "available":"The service verified a local connection. Individual reads need consent.",
                "unavailable":"The service could not verify availability.",
                "review":"The task requires owner review on the Mac.",
                "attempt":"The service handled a decision. Do not infer success or repeat it.",
                "reply":"The service replied separately. Contents are private."}[phase]
        result.append("Topic was "+LABELS[name]+". "+status)
    return result[-8:]


def subject(action):
    kind=action.get("kind")
    if kind=="brain":
        spec=action.get("values",{})
        name=spec.get("topic") or brain.topic(spec.get("question",""))
        return name if name in PROFILE else "profile"
    if kind=="mail": return "outgoing"
    return kind if kind in LABELS else "task"


def measurement_topic(kind):
    return {"overview":"mac_status","performance":"mac_status","battery":"battery",
            "memory":"memory","uptime":"uptime"}.get(kind,"storage")


def note(store,row,cmd,arg,text,reply,decision=None,*,based_on=None):
    """Log only a typed outcome, bound to the sending job and current pairing."""
    if cmd in ("more","pending","clear","reminder"): return
    if row["mid"] and any(v["mid"]==row["mid"] for _,v in store.rows("topic")): return
    new=next((v for _,v in store.rows("confirm") if v["mid"]==row["mid"]),None)
    phase="reply"
    if new:
        name,phase=subject(new),"preview"
    elif cmd in ("approve","deny"):
        if not decision: return
        if any(v["mid"]==decision["mid"] for _,v in store.rows("confirm")): return
        name=subject(decision)
        phase="cancelled" if reply=="Cancelled." else "attempt"
    elif cmd=="brain":
        name=arg if arg in ("help","skills","roles") else "profile"
        if arg=="status": phase="available" if reply.startswith("Yes.") else "unavailable"
    elif cmd in ("computer","chrome","browser","mcp","work"):
        name,phase="review","review"
    elif cmd=="measure":
        name=measurement_topic(arg)
    elif cmd in ("briefing","projects","roles","skills","calendar","mail","research","connectors","project","help"):
        name=cmd
    else:
        name="chat"
    item=dict(name=name,phase=phase,mid=row["mid"])
    if name=="chat" and based_on:
        item["based_on"]=based_on
    previous=None
    if cmd=="measure" and phase=="reply":
        import reading_context
        previous=reading_context.active(store)
    key=store.put("topic",item)
    if cmd=="measure" and phase=="reply":
        reading_context.save(store,key,arg,reply,previous)


def _reminder(key,item,why=False):
    remaining="It only covers this request. " if why else ""
    if item["kind"]=="brain":
        line="I have your question about "+LABELS[subject(item)]+". Sharing the answer through Linq needs your confirmation. "
    else:
        line="I'm waiting for your decision on "+LABELS[subject(item)]+". Check the original preview first. "
    return line+remaining+"Send APPROVE "+key+" to proceed or DENY "+key+" to cancel."


def profile_followup(q):
    match=_TOPIC.fullmatch(q)
    if match:
        label=match["subject"]
        return brain.topic(label) or {"work":"work","standing rules":"work","standing decisions":"decisions"}.get(label)
    return None


def followup(store,cmd,arg,text):
    """Resolve a few safe ellipses. Never synthesize a grant or rerun a job."""
    q=worker._normalize(text).strip(" ?.!,…")
    if cmd in ("approve","deny") and arg: return None
    repair=_REPAIR.fullmatch(q)
    yes=_YES.fullmatch(q)
    if not yes and re.search(r"\b(?:access|permissions?)\b",q):
        import mac_checks
        yes=mac_checks.advance(text)
    why=_WHY.fullmatch(q)
    current=recent(store)
    last=current[0] if current else {}
    name=last.get("name")
    phase=last.get("phase")
    if (yes or repair or why or (cmd=="approve" and not arg)):
        all_pending=store.rows("confirm")
        pending=[(k,v) for k,v in all_pending if _sent(store,v["mid"])]
        if pending and (yes or cmd=="approve" or phase=="preview"):
            if len(pending)>1:
                return "reminder","You have multiple requests open. Use the exact approval phrase on the preview you want. Nothing has run from this reply."
            if phase!="preview" or pending[0][1]["mid"]!=last.get("mid"):
                return "reminder","I won't assume your reply is for an earlier request. Please check the original preview before confirming it."
            prefix="Nothing authorized. " if cmd=="approve" else ""
            return "reminder",prefix+_reminder(*pending[0],why=bool(why))
        if all_pending and not pending:
            return "reminder","I couldn't confirm that you received the preview. Nothing was approved."
        if phase=="preview":
            return "reminder","That confirmation is no longer open. Please ask for a new preview if you still want it."
        if phase=="cancelled":
            return "reminder","You cancelled "+LABELS[name]+". I left it cancelled."
        if phase=="attempt" and (repair or yes):
            return "reminder","I already processed a decision about "+LABELS[name]+". I won't repeat the action. Check the result in our earlier message."
        if phase=="review":
            return "reminder","That task needs your review on the Mac. The earlier message has the request ID. No phone reply can approve a different action."
        if name in ("writing","work","decisions") and phase=="reply" and repair and not all_pending:
            import profile_policy
            if profile_policy.enabled(store):
                return "lookup",brain.question(name)
        if name in PROFILE and repair:
            return "reminder","I answered the access question and missed what you wanted. Was it your writing style, work preferences or standing decisions?"
        if name in PROFILE and yes:
            return "reminder","Which part should I check, your writing style, work preferences or standing decisions?"
        if repair and not last:
            # Earlier builds didn't record tool activity. Don't feed an old
            # capability denial to the model or reconstruct a command from it.
            previous=store.rows("turn")[:1]
            if previous and contradiction(previous[0][1]["assistant"]):
                return "reminder",("I missed your question. I can check your profile, calendar or inbox. "
                                  "Which detail were you asking for?")
    if name in ("briefing","calendar") and re.fullmatch(r"(?:(?:what|how) about |and |also |instead |no,? |i meant )?(?:today|tomorrow)(?: instead| too)?",q):
        return "calendar","tomorrow" if "tomorrow" in q else "today"
    if name=="mail" and re.fullmatch(r"(?:what about |and |only |just )?(?:unread|the unread ones)",q):
        return "mail","unread"
    if name in PROFILE:
        key=profile_followup(q)
        if key: return "lookup",brain.question(key)
    if name in PROFILE and re.fullmatch(r"(?:and |what about |show me |list )?(?:my |the )?(roles|skills)",q):
        return q.split()[-1],""
    return None
