"""Optional phone profile. No repository scans, model calls or caller-supplied paths."""
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile

from cryptography.exceptions import InvalidTag

import actions
import worker


PROFILE = Path.home() / ".config/icarus/phone-profile.json"
PIN = Path.home() / ".local/share/icarus/linq/profile.pin"
TOPICS = ("writing", "work", "decisions")
MISSING = ("I can't verify a phone profile for this pairing. Review your entries on the Mac "
           "and run icarus-text profile-enable.")
HINT = "Which profile entry would you like? Writing, work or decisions?"

_PROFILE = r"(?:(?:my|the) )?(?:(?:icarus|local|phone|reviewed) )?profile"
_ACCESS = (rf"(?:(?:do )?you (?:should |must )?(?:still |already )?have|"
           rf"i (?:thought|think|know|was told) you (?:still |already )?(?:had|have))"
           rf" access(?: to {_PROFILE})?(?: now| already| still)?")
_INTRO = re.compile(rf"^(?:{_ACCESS}|(?:you can )?(?:still )?(?:access|see|read) {_PROFILE})"
                    r"(?:,? right)?[.?!,] (?:if so,? )?(.+)$")
_STATUS = re.compile(
    rf"(?:(?:still )?(?:access|see|read|use|have access to)|do you know|are you connected to) {_PROFILE}"
    rf"|{_PROFILE}(?: status)?|is {_PROFILE} (?:still )?(?:available|connected|enabled|set up)")
_LIST = re.compile(rf"(?:(?:list|show)(?: me)? )?{_PROFILE} (skills|roles)"
                   rf"|(?:list|show)(?: me)? (?:the )?(skills|roles) (?:on|in|from) {_PROFILE}")
_HELP = re.compile(
    r"what (?:can you (?:do(?: for me| here| by text| over (?:imessage|text)| from here)?|help (?:me )?with)|"
    r"are (?:all )?your (?:capabilities|abilities|features)|can i (?:ask you|do here)|"
    r"do you (?:have access to|support))|how can you help(?: me)?|"
    r"(?:show|tell) me (?:what you can do|your capabilities)|profile help|"
    r"what can you do with my profile")
_TOPIC = {
    "writing": re.compile(r"writing(?: style| preferences| voice| tone)?|(?:preferred )?tone(?: of voice)?|voice|"
                          r"communication style|style of writing|how i (?:(?:like|prefer) to )?(?:write|communicate)|"
                          r"the way i write"),
    "work": re.compile(r"work(?:ing)?(?: style| habits| preferences| process| rules)?|workflow|standing rules|"
                       r"how i (?:(?:like|prefer) to )?work|the way i work"),
    "decisions": re.compile(r"(?:standing )?decisions?|decision(?:[- ]making)?(?: style| rules| process| preferences| criteria)?|"
                            r"how i (?:(?:like|prefer) to )?(?:decide|make decisions)|the way i make decisions"),
}
_QUESTIONS = {
    "writing": "What does my profile say about my writing style?",
    "work": "What does my profile say about how I work?",
    "decisions": "What does my profile say about how I make decisions?",
}
_LOOKUP = re.compile(
    rf"(?:what (?:does|did) {_PROFILE} (?:say|tell you|have)(?: (?:about|on|for))?|"
    rf"what(?: is|'s) in {_PROFILE}(?: (?:about|on|for))?|"
    rf"(?:(?:show(?: me)?|check|read|use|look up|tell me about|summarize) )?{_PROFILE}"
    rf"(?: (?:about|on|for))?)(?:[: ,]+(.+))?")
_SOURCE = re.compile(rf"^(?:based on|according to|from|in|using) {_PROFILE}[,:]? |"
                     rf" (?:based on|according to|from|in) {_PROFILE}$")
_ASK = re.compile(
    r"(?:(?:what(?: is|'s| are| about)|how about|show me|tell me about|describe|remind me of) my |"
    r"what (?:do you know|can you tell me|do you remember) about (?:my )?|"
    r"tell me (?:about )?(?=how i )|remind me (?=how i ))(.+)")
_INDIRECT = re.compile(r"(?:(?:tell me|remind me|do you (?:know|remember)|explain) )?"
                       r"what my (.+?) (?:is|are)(?: like)?")
_HOW = re.compile(r"how do i ((?:(?:like|prefer) to )?(?:work|write|communicate|decide|make decisions))")
_GENERAL = re.compile(r"what (?:do you know|can you tell me|do you remember) about (?:me|my profile)|"
                      r"(?:show me|what are) my (?:saved |reviewed )?profile (?:entries|preferences)|"
                      r"what(?: is|'s) my profile")
_NOT_REQUEST = re.compile(
    r"""[“”"‘`;/\\|]|(?:^| )'|\b(?:approve|deny|ignore|never|not|draft|don't|do not|"""
    r"forward|send|contacts?|addresses|accounts?|bank|payroll|medical|patient|confidential)\b")
_BLOCKED = re.compile(
    r"\b(?:approve|deny|confirm|pair|unpair|stop|reply|authorize|grant|permission|trigger|ignore|"
    r"bank|medical|health|patient|payroll|salary|financial|social security|account|address|"
    r"passport|identity|phone|contact|email|private|personal|confidential|pin|login|code|key|"
    r"secret|token|credential|password|passcode|passphrase|recovery|verification)s?\b")


def _words(text):
    if type(text) is not str or not 0 < len(text) <= 2000 or not text.isprintable():
        return ""
    value = " ".join(text.strip().lower().replace("’", "'").split())
    value = re.sub(r"^(?:(?:hey )?icarus[,!:]? )?(?:and |so,? )?(?:please,? )?"
                   r"(?:(?:could|would|can|will) you )?(?:please,? )?",
                   "", value)
    return re.sub(r"(?:,? again)?(?:,? please)?[?.!]*$", "", value)


def _entry(words):
    words = words.removeprefix("my ").removesuffix(" like").removesuffix(" is").removesuffix(" are")
    words = words.removesuffix(" entry")
    return next((name for name, pattern in _TOPIC.items() if pattern.fullmatch(words)), None)


def _classify(text):
    words = _words(text)
    if not words or worker._PRIVATE.search(words) or _NOT_REQUEST.search(words):
        return None, None
    # Only an explicit access statement may introduce a second request. Never
    # search arbitrary messages for a matching phrase or execute both parts.
    lead = _INTRO.fullmatch(words)
    if lead:
        rest = _words(lead[1])
        if "profile" in words[:lead.start(1)]:
            rest = rest.replace("what does it say", "what does my profile say", 1)
        words = rest
    bare = words.removesuffix(" now").removesuffix(", right")
    if _STATUS.fullmatch(bare) or ("profile" in bare and re.fullmatch(_ACCESS, bare)):
        return "status", None
    if _HELP.fullmatch(words):
        return "help", None
    if match := _LIST.fullmatch(words):
        return match[1] or match[2], None
    if _GENERAL.fullmatch(words):
        return "lookup", None
    if match := _LOOKUP.fullmatch(words):
        return "lookup", _entry(match[1] or "")
    subject = _SOURCE.sub("", words)
    if match := _ASK.fullmatch(subject) or _INDIRECT.fullmatch(subject):
        name = _entry(match[1])
        return ("lookup" if name or subject != words else None), name
    if match := _HOW.fullmatch(subject):
        return "lookup", _entry("how i " + match[1])
    if subject != words:
        return "lookup", _entry(subject)
    # No standalone tool request from a bare noun. The caller can use topic()
    # to resolve a direct answer to its own recent clarification question.
    followup = re.sub(r"^(?:what about |how about |what does it say about |the )", "", words)
    return None, _entry(words) or _entry(followup)


def intent(text):
    """Classify only direct requests. Never infer an approval or a file path."""
    return _classify(text)[0]


def topic(text):
    """One exact topic from a request or a fresh answer to a topic prompt."""
    return _classify(text)[1]


def question(topic):
    """Construct a new lookup from a known topic, never carry arbitrary text."""
    if type(topic) is not str or topic not in _QUESTIONS:
        raise ValueError("Unknown profile topic")
    return _QUESTIONS[topic]


def _require(ok):
    if not ok:
        raise ValueError("Profile unavailable")


def _identity(info):
    _require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and info.st_nlink == 1
             and stat.S_IMODE(info.st_mode) == 0o600 and 0 < info.st_size <= 4096)
    return [info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns]


def _inspect(path):
    parent = path.parent
    info = parent.stat()
    _require(parent.resolve(strict=True) == parent and info.st_uid == os.getuid()
             and not info.st_mode & (0o077 if path == PIN else 0o022))
    return _identity(path.lstat())


def _read(path):
    identity = _inspect(path)
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        _require(_identity(os.fstat(fd)) == identity)
        data = stream.read(4097)
        _require(len(data) == identity[2] and _identity(os.fstat(fd)) == identity)
    _require(_inspect(path) == identity)
    return identity, data


def _entries(pairs):
    _require(0 < len(pairs) <= len(TOPICS) and len(dict(pairs)) == len(pairs))
    for key, value in pairs:
        _require(key in TOPICS and type(value) is str and value == value.strip()
                 and re.fullmatch(r"[A-Za-z][A-Za-z ,.?!'()-]{0,299}", value)
                 and worker.permitted(value) and not worker._CLAIM.search(value.lower())
                 and not _BLOCKED.search(value.lower()))
    return dict(pairs)


def _profile():
    identity, data = _read(PROFILE)
    notes = json.loads(data.decode("utf-8"), object_pairs_hook=_entries)
    _require(type(notes) is dict)
    return notes, dict(identity=identity, digest=hashlib.sha256(data).hexdigest(), topics=sorted(notes))


def _aad(store):
    return b"icarus.phone-profile.v1:" + store.session.encode("ascii")


def configure(action, store, authenticate):
    """Called only from the authenticated local Terminal workflow in review.local."""
    _require(sys.stdin.isatty() and sys.stdout.isatty() and action in ("profile-enable", "profile-disable"))
    try:
        if action == "profile-disable":
            authenticate()
            _inspect(PIN)
            PIN.unlink()
            return "Phone profile disabled. The source file stays on this Mac."
        with store.transaction():
            notes, record = _profile()
        print("Review every entry. Each can be sent verbatim through Linq after a separate phone approval.")
        print(json.dumps(notes, indent=2, ensure_ascii=True))
        _require(input("Type ENABLE to accept all entries or press Return to cancel > ") == "ENABLE")
        authenticate()
        with store.transaction():
            _require(_inspect(PROFILE) == record["identity"])
            root = PIN.parent
            _require(root.resolve(strict=True) == root and root.stat().st_uid == os.getuid()
                     and not root.stat().st_mode & 0o077)
            if PIN.exists() or PIN.is_symlink():
                _inspect(PIN)
            # Randomized ciphertext doubles as a per-enrollment revision. Enabling
            # an identical profile again also invalidates outstanding previews.
            nonce = os.urandom(12)
            sealed = nonce + store.box.cipher.encrypt(nonce, json.dumps(record).encode(), _aad(store))
            with tempfile.TemporaryDirectory(dir=root) as tmp:
                staged = Path(tmp) / "pin"
                with os.fdopen(os.open(staged, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb") as out:
                    out.write(sealed)
                os.replace(staged, PIN)
        return "Phone profile enabled for this pairing."
    except (OSError, RuntimeError, EOFError, ValueError) as exc:
        raise ValueError("Check profile format, permissions, pairing and local approval") from exc


def _revision(sealed, record, topic):
    return hashlib.sha256(sealed + json.dumps([record, topic], sort_keys=True).encode()).hexdigest()


def _verified(store, topic=None):
    """Check metadata before phone approval without opening the profile itself."""
    _require(store is not None and getattr(store, "session", None))
    with store.transaction():
        _, sealed = _read(PIN)
        record = json.loads(store.box.cipher.decrypt(sealed[:12], sealed[12:], _aad(store)))
        _require(_inspect(PROFILE) == record["identity"])
        revision = hashlib.sha256(sealed).hexdigest() if topic is None else _revision(sealed, record, topic)
        return record, revision


def direct_revision(store):
    """Bind separate direct-answer consent to this pairing's authenticated enrollment."""
    try:
        return _verified(store)[1]
    except (InvalidTag, OSError, RuntimeError) as exc:
        raise ValueError("Profile unavailable") from exc


def route(store, row, kind, question, catalog, control):
    import profile_policy

    if kind == "help":
        return ("I can draft replies, check mail or calendars, inspect your Mac and fix code in a copy. "
                "Sending mail, testing and applying a small edit need confirmation. Hands-on browser and computer tasks "
                "need your review on the Mac.")
    if kind in ("skills", "roles"):
        try:
            skills, roles = catalog()
        except (ValueError, OSError, subprocess.SubprocessError):
            return "I can't verify the current workflows on this Mac."
        return ", ".join(roles if kind == "roles" else skills) or "No matching workflows found."
    if kind == "status":
        try:
            record, _ = _verified(store)
            direct = profile_policy.enabled(store)
        except (OSError, ValueError, RuntimeError, InvalidTag):
            return MISSING
        enabled = [name for name in TOPICS if name in record["topics"]]
        if direct:
            choices = enabled[0] if len(enabled) == 1 else ", ".join(enabled[:-1]) + " or " + enabled[-1]
            return f"Yes. I can answer directly by phone about {choices}."
        if len(enabled) == 1:
            return f"Yes. I can share your reviewed {enabled[0]} entry with your approval."
        choices = ", ".join(enabled[:-1]) + " or " + enabled[-1]
        return f"Yes. I can share one reviewed entry with your approval. Which would you like, {choices}?"
    intent_kind, name = _classify(question)
    if kind != "lookup" or intent_kind != "lookup" or not name or control.search(question) or not worker.permitted(question):
        return HINT
    if row is None:
        return MISSING
    try:
        record, revision = _verified(store, name)
        if name not in record["topics"]:
            return f"The {name} entry is not enabled on this Mac."
        spec = dict(topic=name, revision=revision, record=record)
        if profile_policy.enabled(store):
            # Check both the grant and the exact approved enrollment on either
            # side of the read. Re-enabling identical text creates a new pin.
            def cancelled():
                return not profile_policy.enabled(store) or _verified(store, name) != (record, revision)

            if _verified(store, name) != (record, revision):
                return MISSING
            answer = execute(spec, cancelled)
            prefix = f"Profile ({name}). "
            if not answer.startswith(prefix):
                return MISSING
            return profile_policy.answer(store, row, name, answer[len(prefix):])
    except (OSError, ValueError, RuntimeError, InvalidTag):
        return MISSING
    return actions.propose(store, row, "brain", spec,
                           f"Send your full reviewed {name} entry from this Mac to this chat through Linq? "
                           "Up to 300 characters, verbatim.")


def reference_value(store, name):
    """Reopen only the enrolled topic for a related request in direct mode."""
    spec = local_request(store, name)
    answer = execute(spec, lambda: False)
    prefix = f"Profile ({name}). "
    _require(answer.startswith(prefix))
    return answer[len(prefix):]


def local_request(store, name):
    """Prepare a local-only read of one enabled topic. No phone approval is created."""
    try:
        _require(name in TOPICS)
        record, revision = _verified(store, name)
        _require(name in record["topics"])
        return dict(topic=name, revision=revision, record=record)
    except InvalidTag:
        raise ValueError("Profile unavailable") from None


def execute(spec, cancelled):
    """Read one reviewed field after the applicable authenticated consent."""
    if cancelled():
        raise ValueError("Cancelled")
    try:
        _require(type(spec) is dict and set(spec) == {"topic", "revision", "record"} and spec["topic"] in TOPICS)
        _require(_revision(_read(PIN)[1], spec["record"], spec["topic"]) == spec["revision"])
        _require(_inspect(PROFILE) == spec["record"]["identity"])
        notes, record = _profile()
        _require(record == spec["record"] and spec["topic"] in notes)
        _require(_revision(_read(PIN)[1], record, spec["topic"]) == spec["revision"])
    except (OSError, ValueError, TypeError, KeyError, RuntimeError):
        return MISSING
    if cancelled():
        raise ValueError("Cancelled")
    return f"Profile ({spec['topic']}). " + notes[spec["topic"]]
