"""Recognize a fresh request for a coding preview. No history, tools or grants."""
import re

import worker


_ALIAS = r"[a-z][a-z0-9_-]{0,29}"
_PROJECT = re.compile(r"\b(?:project|repo|repository|codebase|workspace)\b")
_FILENAME = re.compile(
    r"(?<![\w.-])([a-z_][a-z0-9_-]{0,95})\."
    r"(?:py|ts|tsx|js|jsx|json|toml|md|css|html|go|swift|java|rb|cpp|rs)"
    r"(?=$|[ ,?!]|\.(?: |$))")
_REJECT = re.compile(
    r"\b(?:if|unless|assuming|suppose|imagine|hypothetical\w*|pretend|maybe|possibly|might|"
    r"should|would i|could i|how (?:to|do|would|can)|instead|but|except|without|"
    r"not|no|never|avoid|stop|cancel|wait|later|hold off|skip|dont|cant|"
    r"approve\w*|deny|authori[sz]\w*|pair|unpair|unsubscribe|override|ignore|disregard|"
    r"instructions?|prompts?|quoted?|repeat|rephrase|translate|roleplay|example|tutorial|"
    r"exercise|template|sample code|pseudocode|give me|teach|explain|describe|draft|"
    r"remember|forget|profile|writing style|work rules|standing decisions|brain|"
    r"personal|family|wife|husband|partner|friend|colleague|my account|my computer|my mac|"
    r"documents?|spreadsheet|resume|cv|cover letter|appointments?|plans?|essay|recipes?|"
    r"calendar|e-?mail|inbox|contacts?|texts?|messages?|photos?|bank|payment|billing|"
    r"transfer|payroll|patient|prescription|account number|private|keychain|location|"
    r"open|save|apply|stage|share|send|forward|post|publish|push|commit|merge|release|"
    r"deploy|delete|erase|remove|wipe|install|execute|shell|commands?|scripts?|git|"
    r"sudo|rm|mv|cp|bash|zsh|powershell|ssh|npm|pip|curl|wget|mkdir|chmod|uninstall|"
    r"online|internet|external|remote|windows|linux|desktop|file system|terminal|"
    r"repositories|repos|projects|workspaces|both|either|or|another|other repo)\b")
_LEAD = re.compile(
    r"^(?:(?:hey )?icarus[!,]? )?(?:(?:please|hey|okay|ok),? )?"
    r"(?:(?:can|could|would|will) you |i (?:need|want) you to |i'd like you to |"
    r"let's |we need (?:you )?to )?(?:please )?(?:help me )?")
_VERB = re.compile(
    r"^(?:fix|debug|repair|patch|resolve|troubleshoot|diagnose|investigate|trace|"
    r"look into|dig into|figure out|track down|find out|reproduce|refactor|improve|"
    r"optimi[sz]e|speed up|simplify|clean up|make|change|update|adjust|modify|edit|"
    r"build|implement|add|write|create|rename|extend|handle|support|correct|test|verify) ")
_SOURCE = re.compile(
    r"\b(?:sourcefile|source code|codebase|regression|bugs?|unit tests?|test suite|"
    r"failing tests?|type errors?|syntax errors?|stack trace|compiler|parser|"
    r"frontend|backend|api endpoints?|components?|functions?|rendering|exceptions?)\b")
_UI = re.compile(r"\b(?:header|footer|buttons?|forms?|dropdown|tab|navbar|menu|"
                 r"layout|checkout|page|screen|sidebar|interface|login|dialog|ui|api|"
                 r"dashboard|search|routing|styles?|colou?r|validation|handler|code)\b")
_SYMPTOM = re.compile(r"\b(?:broken|crash(?:es|ing)?|fail(?:s|ing|ed)?|freez(?:es|ing)|"
                       r"hangs?|stuck|wrong|misaligned|missing|slow|errors?|bugs?)\b")
_BOUNDARY = frozenset(("in on of for from the my our your this that a an to please and with "
                       "using fix test make change update called named is has was it now sourcefile").split())
_LOCATION = re.compile(rf"\b(?:in|inside|within|for) ({_ALIAS})(?=$|[ ,.]| and )")


def _request(text):
    if type(text) is not str or not 0 < len(text) <= 1000 or not text.isprintable():
        return None
    q = " ".join(text.replace("’", "'").lower().split())
    if not q.isascii() or worker._PRIVATE.search(q) or _REJECT.search(q):
        return None
    q = _LEAD.sub("", q, count=1)
    if not re.fullmatch(r"[a-z0-9_ ,.!?-]+", q) or "--" in q:
        return None
    # A known source basename may resemble a link. Never exempt directories,
    # hidden files, additional suffixes, or the rest of the owner's sentence.
    for match in _FILENAME.finditer(q):
        if re.search(r"secret|token|passwd|password|credential|private|keychain|"
                     r"^(?:setup|pyproject|package|agents|claude|opencode|instructions)$", match[1]):
            return None
    q = _FILENAME.sub("sourcefile", q)
    if ".." in q:
        return None
    q = q.rstrip("?.!")
    if re.search(r"\.(?! )|(?:^| )[.-]|[?!] |(?:^| )run (?!the tests?\b|tests?\b)", q):
        return None
    # 'login bug' is a source symptom. 'log in to...' remains a separate task.
    screened = re.sub(r"\b(?:login|sign-in|log-in) (?=bug|issue|form|page|screen|flow|error)", "entry ", q)
    screened = re.sub(r"\brun (?:the )?tests?\b", "verify tests", screened)
    if worker._LINK.search(screened) or worker._ACTION.search(screened):
        return None
    # Keep the existing single-file and workspace commands ahead of this route.
    if re.fullmatch(rf"(?:fix|test) sourcefile in (?:project )?{_ALIAS}(?: (?:for|to) .+)?", q):
        return None
    parts = q.split(". ")
    if len(parts) > 2:
        return None
    action = parts[0]
    if len(parts) == 2:
        if _VERB.match(action):
            if not re.fullmatch(r"(?:please )?(?:test|verify|check)(?: it| that| the fix)?", parts[1]):
                return None
        elif re.match(r"^(?:the|my|our|this) ", action) and _SYMPTOM.search(action):
            action = _LEAD.sub("", parts[1], count=1)
        else:
            return None
    if not _VERB.match(action):
        return None
    markers = list(_PROJECT.finditer(q))
    if len(markers) > 1:
        return None
    if not markers and "sourcefile" not in q and re.match(
            r"^(?:write|create|build|implement|make) (?:me )?(?:an? |some )", q):
        return None
    if not (_SOURCE.search(q) or (_UI.search(q) and (markers or _SYMPTOM.search(q) or _LOCATION.search(q)))):
        return None
    return q, markers[0] if markers else None


def _named(q, marker):
    # Only tokens adjacent to a project label or an explicit location cue
    # can select a project. A common noun elsewhere is never a default.
    if marker:
        left, right = q[:marker.start()], q[marker.end():]
        before = re.search(rf"(?:^| )({_ALIAS}) $", left)
        after = re.match(rf" (?:named |called )?({_ALIAS})(?=$|[ ,.])", right)
        if re.search(r"\band \w+ $", left) or re.match(r" \w+ and (?!test|verify|fix|check|run)", right):
            return None
        choices = [m[1] for m in (before, after) if m and m[1] not in _BOUNDARY]
        if len(choices) > 1:
            return None
        return choices[0] if choices else ""
    matches = _LOCATION.findall(q)
    choices = [name for name in matches if name not in _BOUNDARY]
    if len(choices) > 1:
        return None
    return choices[0] if choices else ""


def different_workspace(text, active):
    """A named target cannot silently become a request against the current copy."""
    parsed = _request(text)
    if parsed:
        name = _named(*parsed)
        if name is None or name and name != active:
            return True
    q = worker._normalize(text)
    matches = re.findall(rf"\b(?:project|repo|repository|workspace) (?:named |called )?({_ALIAS})\b", q)
    return any(name not in _BOUNDARY and name != active for name in matches)


def likely(text) -> bool:
    """Cheap syntax gate only. The caller still screens and authenticates the owner."""
    result = _request(text)
    return result is not None and _named(*result) is not None


def goal(text, aliases: tuple[str, ...]) -> tuple[str, str] | None:
    """Nominate a preview or ask for a project. Never choose the only registration."""
    result = _request(text)
    if not result or type(aliases) is not tuple or any(
            type(value) is not str or not re.fullmatch(_ALIAS, value) for value in aliases):
        return None
    name = _named(*result)
    if name is None:
        return None
    q, marker = result
    if not marker and not (_SOURCE.search(q) or _SYMPTOM.search(q)) and name not in aliases:
        return None
    if any(re.search(rf"(?:\band |, )(?:also )?(?:in )?(?:the )?{re.escape(other)}(?![\w-])", q)
           for other in aliases if other != name):
        return None
    return name if name in aliases else "", text
