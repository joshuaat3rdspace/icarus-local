"""Small, anchored grammar for fresh, authenticated owner requests.

No model calls or I/O. This selects an existing route, never an approval.
Keep the original request for policy checks and treat arguments as data.
"""
from datetime import date
import re


_FLAGS = re.IGNORECASE | re.ASCII
_LEAD = re.compile(
    r"^(?:(?:hey +)?icarus[,!:]? +)?(?:please[, ]+)?"
    r"(?:(?:can|could|would|will) +you +(?:please[, ]+)?)?", _FLAGS)
_LIST = re.compile(
    r"(?:(?:show|list|tell|give)(?: me)?(?: a list of)?(?: all)?(?: of)? "
    r"(?:(?:the|my|your|our|available|registered|installed|active) )*"
    r"|what (?:are|are all of) (?:the|my|your|our) )"
    r"(skills|roles|projects|connectors|mcps|pending approvals|pending requests)", _FLAGS)
_NOUN = {"pending approvals":"pending", "pending requests":"pending", "mcps":"connectors"}
_DATE = r"(?:today|tomorrow|[0-9]{4}-[0-9]{2}-[0-9]{2})"
_CALENDAR = re.compile(
    r"(?:(?:(?:show(?: me)?|check|read|list|pull up|what(?: is|['’]s)(?: on)?|"
    r"what do i have on) (?:my |the )?(?:calendar|schedule|agenda|meetings|events|availability))"
    r"|(?:when am i (?:free|available)|what time am i free|what do i have scheduled|"
    r"what meetings do i have|(?:do i have )?any (?:meetings|events)|"
    r"how does my (?:calendar|schedule) look|what(?: does| is|['’]s) my (?:calendar|schedule) (?:look )?like))"
    rf"(?: (?:for |on )?({_DATE}))?", _FLAGS)
_UNREAD = re.compile(
    r"(?:(?:check|show(?: me)?|list|read|look at|pull up|what(?: is|['’]s) in) "
    r"(?:my |the )?(?:inbox|(?:unread )?e-?mails?|(?:unread )?mail)"
    r"|check (?:my (?:inbox|mail) )?for (?:any )?unread (?:mail|e-?mails?)"
    r"|(?:do i have )?any unread (?:mail|e-?mails?)"
    r"|how many unread (?:e-?mails|messages) (?:do i have|are in my inbox))", _FLAGS)
_SEARCH = re.compile(
    r"(?:search(?: through)?|find|check|look in|list|show(?: me)?) "
    r"(?:my |the )?(calendar|inbox|mail|e-?mails?) (for|from|about|matching) (.+)", _FLAGS)
_APP = re.compile(r"(?:open|launch|activate|start) (?:the )?(?:google (?=chrome))?"
                  r"(calculator|chrome|clock|dictionary)(?: app)?(?: on my mac)?", _FLAGS)
_TESTS = re.compile(r"(?:run|start) (?:the )?(?:icarus (?:ultra )?tests?|"
                    r"(?:ultra )?tests? (?:for|on) icarus)(?: suite)?", _FLAGS)
_USE = re.compile(
    r"use (?:the |my |your )?([a-z][a-z0-9]*(?:[ -][a-z0-9]+){0,6}) "
    r"(skill|role|agent)(?: to |: )(.+)", _FLAGS)
_ASK = re.compile(r"ask (?:the |my |your )?([a-z][a-z0-9]*(?:[ -][a-z0-9]+){0,6}?)"
                  r"(?: (?:agent|role))?(?: to |: )(.+)", _FLAGS)
# Bare 'ask PERSON to ...' must never be mistaken for a request to contact someone.
_ROLES = frozenset(("career-assistant","correspondence-assistant","data-analyst","finance-analyst",
                    "operations-lead","research-librarian","work-coordinator"))
_SESSION = re.compile(
    r"(?:use|work in) (?:my |the |your )?(computer|mac|browser|chrome|google chrome|ergo)"
    r"(?: to |: )(.+)", _FLAGS)
_ERGO = re.compile(r"(?:ask|consult) ergo(?: to |: | )(.+)", _FLAGS)
_MAIL = re.compile(r"(?:send (?:an? )?e-?mail(?: to)?|e-?mail(?= (?:to |[^ ]+@))"
                   r"(?: to)?)(?: (.+))?", _FLAGS)
_ADDRESS = (r"[A-Za-z0-9_+-]+(?:\.[A-Za-z0-9_+-]+)*@"
            r"(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z]{2,63}")
_FIELDS = re.compile(
    rf"({_ADDRESS})(?:,? (?:with (?:the )?)?)subject(?:: | )(.+?)"
    r"(?:,? (?:and (?:the )?)?)(?:body|message)(?:: | )(.+)", _FLAGS)
_UNSAFE = re.compile(r"(?:^| )(?:approve|deny|unpair|pair|forget|remember|unsubscribe)(?: |$)"
                     r"|(?:^| )(?:and then|then|unless|if you|instead of)(?: |$)"
                     r"|(?:^| )['‘’]|[\x22“”\x60;|]", _FLAGS)
_TIME = re.compile(r"\b(?:today|tomorrow|yesterday|tonight|morning|afternoon|evening|week|"
                   r"month|weekend|monday|tuesday|wednesday|thursday|friday|saturday|sunday|"
                   r"next|last|this|new|unread)\b|\b[0-9]{4}-", _FLAGS)


def _email(payload):
    """Incomplete or ambiguous fields route to syntax help, never a guessed send."""
    help_only = ("send","email ")
    if not payload:
        return help_only
    if "|" in payload:
        parts = [v.strip() for v in payload.split("|")]
        if (len(parts)!=3 or not all(parts) or not re.fullmatch(_ADDRESS,parts[0],_FLAGS)):
            return help_only
        return "send","email "+payload
    fields = _FIELDS.fullmatch(payload)
    if not fields:
        return help_only
    address, subject, body = fields.groups()
    # Duplicate field labels indicate ambiguous boundaries. Preserve punctuation
    # and case, including a final question mark belonging to the message body.
    if re.search(r"\b(?:cc|bcc|subject|body|message):|\band (?:the )?(?:cc|bcc|subject|body|message)\b",
                 subject+" "+body,_FLAGS):
        return help_only
    return "send",f"email {address} | {subject} | {body}"


def parse(text: str) -> tuple[str,str] | None:
    """Only unambiguous, complete owner intents are eligible for routing."""
    if type(text) is not str or not 0<len(text)<=2000 or not text.isprintable():
        return None
    request = _LEAD.sub("",text.strip(),count=1)
    if not request or request.startswith(("/",'"',"'","“","‘","`")):
        return None
    match = _MAIL.fullmatch(request)
    if match:
        return _email(match[1])
    if _UNSAFE.search(request):
        return None
    # Match only the grammar case-insensitively. Don't rewrite task text.
    match = _USE.fullmatch(request)
    if match:
        name,kind,task=match.groups()
        return ("skill" if kind.lower()=="skill" else "role",name.lower().replace(" ","-")+" "+task)
    match = _ERGO.fullmatch(request)
    if match:
        return "ergo",match[1]
    match = _ASK.fullmatch(request)
    if match:
        name=match[1].lower().replace(" ","-")
        if name in _ROLES:
            return "role",name+" "+match[2]
    match = _SESSION.fullmatch(request)
    if match:
        mode=match[1].lower()
        return {"mac":"computer","google chrome":"chrome"}.get(mode,mode),match[2]
    simple = re.sub(r"(?:,? please)?[?.!]?\Z","",request,flags=_FLAGS)
    simple = re.sub(r"^(?:tell|show) me (?=what\b|when\b|how many\b)", "", simple, flags=_FLAGS)
    match = _LIST.fullmatch(simple) or re.fullmatch(
        r"what (skills|roles|projects|connectors|mcps|pending approvals) "
        r"(?:(?:do )?(?:i|you|we) have(?: access to)?|are available)",simple,_FLAGS)
    if match:
        noun=match[1].lower()
        return _NOUN.get(noun,noun),""
    if _TESTS.fullmatch(simple):
        return "tests","icarus"
    match=_APP.fullmatch(simple)
    if match:
        return "open",match[1].capitalize()
    match=_CALENDAR.fullmatch(simple)
    if match:
        day=(match[1] or "today").lower()
        if day not in ("today","tomorrow"):
            try:
                date.fromisoformat(day)
            except ValueError:
                return None
        return "calendar",day
    if _UNREAD.fullmatch(simple):
        return "mail","unread"
    match=_SEARCH.fullmatch(simple)
    if match:
        source,preposition,term=match.groups()
        if source.lower()=="calendar" and preposition.lower()=="from":
            return None
        if (not re.fullmatch(r"[\w][\w .@'’+-]{0,119}",term) or _TIME.search(term)
                or re.search(r"\b(?:and|or|then|before|after|instead|except|not|without)\b",term,_FLAGS)):
            return None
        return ("calendar" if source.lower()=="calendar" else "mail",term)
    return None
