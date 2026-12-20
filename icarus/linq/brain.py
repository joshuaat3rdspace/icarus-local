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
MISSING = ("I can't verify an enabled phone profile for this pairing. Review the file on the Mac "
           "and run icarus-text profile-enable. No profile text was shared.")
HINT = "Try profile writing, profile work or profile decisions. Each entry needs a separate approval."

_PROFILE = r"(?:(?:my|the) )?(?:(?:icarus|local|phone) )?profile"
_STATUS = re.compile(
    rf"(?:(?:(?:do )?you have access to|can you (?:access|see|read|use)) )?{_PROFILE}(?: status)?"
    rf"|is {_PROFILE} (?:available|connected|enabled)")
_LIST = re.compile(rf"(?:(?:list|show)(?: me)? )?{_PROFILE} (skills|roles)")
_LOOKUP = re.compile(
    rf"(?:what does {_PROFILE} say about |(?:show(?: me)? |check |read )?{_PROFILE}[: ]+)"
    r"(?:my )?(writing(?: style| preferences)?|work(?: style| preferences)?|decisions?|decision rules)")
_BLOCKED = re.compile(
    r"\b(?:approve|deny|confirm|pair|unpair|stop|reply|authorize|grant|permission|trigger|ignore|"
    r"bank|medical|health|patient|payroll|salary|financial|social security|account|address|"
    r"passport|identity|phone|contact|email|private|personal|confidential|pin|login|code|key|"
    r"secret|token|credential|password|passcode|passphrase|recovery|verification)s?\b")


def _words(text):
    if type(text) is not str or not 0 < len(text) <= 2000 or not text.isprintable():
        return ""
    value = " ".join(text.strip().lower().replace("’", "'").split())
    value = re.sub(r"^(?:(?:hey )?icarus[,!:]? )?(?:and )?(?:(?:could|would|can) you )?(?:please )?",
                   "", value)
    return value.removesuffix("?").removesuffix(".")


def intent(text):
    """Classify only direct requests. Never infer an approval or a file path."""
    words = _words(text)
    if words in ("what can you do", "what can you help me with", "what are your capabilities",
                 "what can you do for me", "what can i ask you", "profile help"):
        return "help"
    if _STATUS.fullmatch(words) or re.fullmatch(rf"(?:access|see|read|use) {_PROFILE}", words):
        return "status"
    if match := _LIST.fullmatch(words):
        return match[1]
    if _LOOKUP.fullmatch(words) or re.fullmatch(rf"(?:what does {_PROFILE} say about |{_PROFILE} )[^?]+", words):
        return "lookup"
    return None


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
        return "Phone profile enabled for this pairing. Try profile writing."
    except (OSError, RuntimeError, EOFError, ValueError) as exc:
        raise ValueError("Check profile format, permissions, pairing and local approval") from exc


def _revision(sealed, record, topic):
    return hashlib.sha256(sealed + json.dumps([record, topic], sort_keys=True).encode()).hexdigest()


def _verified(store, topic=None):
    """Check metadata before phone approval without opening the profile itself."""
    _, sealed = _read(PIN)
    record = json.loads(store.box.cipher.decrypt(sealed[:12], sealed[12:], _aad(store)))
    _require(_inspect(PROFILE) == record["identity"])
    return record, _revision(sealed, record, topic)


def route(store, row, kind, question, catalog, control):
    if kind in ("skills", "roles", "status", "help"):
        try:
            skills, roles = catalog()
        except (ValueError, OSError, subprocess.SubprocessError):
            return "I can't verify the current workflows on this Mac."
        if kind in ("skills", "roles"):
            return ", ".join(roles if kind == "roles" else skills) or "No matching workflows found."
        headline = f"I can see {len(skills)} skills and {len(roles)} roles. "
        if kind == "help":
            return (headline + "Ask about your calendar, check your inbox, draft text or run Icarus tests. "
                    "Sending mail and running tests need confirmation. Broader tasks need Mac review. "
                    "Ask about my profile to check optional phone profile access.")
        try:
            _verified(store)
        except (OSError, ValueError, RuntimeError, InvalidTag):
            return headline + MISSING
        return "Yes. This pairing can request your reviewed phone profile. " + headline + HINT
    match = _LOOKUP.fullmatch(_words(question))
    if kind != "lookup" or not match or control.search(question) or not worker.permitted(question):
        return HINT
    topic = match[1].split()[0]
    if topic == "decision":
        topic = "decisions"
    try:
        record, revision = _verified(store, topic)
    except (OSError, ValueError, RuntimeError, InvalidTag):
        return MISSING
    if topic not in record["topics"]:
        return "That entry was not enabled on your Mac."
    return actions.propose(store, row, "brain", dict(topic=topic, revision=revision, record=record),
                           f"Read your reviewed profile entry for {topic} on this Mac and send that entire "
                           "entry verbatim through Linq to this chat, up to 300 characters.")


def execute(spec, cancelled):
    """Only called by actions after fresh delivery checks and consuming the approval."""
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
