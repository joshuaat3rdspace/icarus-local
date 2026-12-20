"""An encrypted, pairing-specific choice for reviewed profile entries only."""
import re
import subprocess
import sys

from cryptography.exceptions import InvalidTag

import brain


KIND = "profile_grant"


def _revision(store):
    revision = brain.direct_revision(store)
    if type(revision) is not str or not re.fullmatch("[a-f0-9]{64}", revision):
        raise ValueError("Profile not verified.")
    return revision


def enabled(store):
    """Recheck the current enrollment. Never fall back to another pairing."""
    try:
        records = store.rows(KIND)
        return len(records) == 1 and records[0][1] == _revision(store)
    except (InvalidTag, ValueError, RuntimeError, KeyError, OSError, subprocess.SubprocessError):
        return False


def answer(store, row, name, value):
    """Store a topic label for follow-ups, never the reply itself."""
    if (name not in ("writing", "work", "decisions") or row is None or not row["mid"]
            or type(value) is not str or not value.isprintable() or not 0 < len(value) <= 420
            or not enabled(store)):
        raise ValueError("Profile unavailable")
    store.put("topic", dict(name=name, phase="reply", mid=row["mid"]))
    return value


# Match the whole follow-up. A word such as "example" or "write" in a fresh
# question is not a request to bring a reviewed entry into the model prompt.
_EXAMPLES = (r"(?:(?:give|show|tell) me )?(?:(?:an?|another|one|two|three|some|a few|[123]) )?"
             r"(?:more )?examples?")
_APPLICATION = re.compile(
    rf"(?:{_EXAMPLES}(?: (?:of|for) (?:it|that|this|those|the above))?|"
    r"(?:illustrate|explain|apply) (?:it|that|this|those)(?: to me| in practice)?|"
    r"what do you mean(?: by (?:that|this))?|"
    r"what (?:would|does) (?:it|that|this) (?:look like|mean|sound like)(?: in practice)?|"
    r"how (?:does|would) (?:it|that|this) (?:work|apply)(?: in practice)?)")
_TARGET = (r"(?:it|that|this|(?:the )?(?:first|second|third|last|1st|2nd|3rd)"
           r"(?: one| draft| version| option| example)?)")
_VOICE = re.compile(
    rf"(?:(?:{_EXAMPLES} of |show me )?how (?:i(?:'d| would| might| could| should)?|would i|do i) "
    rf"(?:say|phrase|word|write|communicate|explain) (?:{_TARGET}|that [^.!?;]+|"
    r"(?:an? |the )?(?:note|message|reply|email|update|announcement)(?: [^.!?;]+)?)|"
    rf"{_EXAMPLES} for (?:an? |the )?(?:[a-z]+ ){{0,3}}(?:delay|update|note|message|reply|email|announcement)|"
    rf"(?:make {_TARGET} (?:a (?:bit|little) )?(?:warmer|shorter|friendlier|more direct|sound like me)|"
    rf"(?:use|shorten|rephrase|rewrite|word|say) {_TARGET}(?: in my (?:voice|tone|style))?)"
    r"(?:(?:[.,] | and )(?:just )?(?:keep it (?:short|brief)|add (?:a )?(?:quick )?(?:thanks|thank you)))?|"
    rf"why (?:do you think {_TARGET} sounds|does {_TARGET} sound) like me)")
_EXCLUDE = re.compile(r"\b(?:ignore|forget|new topic|unrelated|instead of|without|do not|don't|never|"
                      r"send|publish|post|approve|deny|export|upload|reveal|forward)\b|[\"“”‘`]|(?:^| )'")


def reference(store, question):
    """One freshly verified entry for a related follow-up on the phone.

    This path never routes a tool. Ordinary conversation, quoted commands,
    Terminal sessions, pasted blocks and one-time grants do not unlock it.
    """
    import conversation
    import worker
    if not worker.permitted(question):
        return None
    q = worker._normalize(question).replace("’", "'")
    if _EXCLUDE.search(q):
        return None
    q = re.sub(r"^(?:(?:actually|ok|okay|and|so),? )?(?:please )?"
               r"(?:(?:can|could|would) you (?:please )?)?", "", q)
    q = re.sub(r"(?:,? please)?[.!?]*$", "", q)
    general = _APPLICATION.fullmatch(q)
    if not general and not _VOICE.fullmatch(q):
        return None
    # A draft revision may extend a specific verified reply, but never jump
    # over another conversation, an older unmarked chat or a failed attempt.
    recent = conversation.recent(store)[:6]
    index = next((i for i, item in enumerate(recent) if item["name"] != "chat"), None)
    if index is None:
        return None
    prior = recent[index]
    name = prior["name"]
    if (prior["phase"] != "reply" or name not in ("writing", "work", "decisions")
            or (name != "writing" and not general)
            or any(x["phase"] != "reply" or x.get("applied") != name for x in recent[:index])):
        return None
    try:
        if not enabled(store):
            return None
        revision = _revision(store)
        value = brain.reference_value(store, name)
        if (not enabled(store) or revision != _revision(store) or not worker.permitted(value)
                or len(value)>360):
            return None
        return revision, name, value
    except (InvalidTag, ValueError, OSError, RuntimeError, KeyError, subprocess.SubprocessError):
        return None


def current(store, reference):
    try:
        return enabled(store) and _revision(store) == reference[0]
    except (InvalidTag, ValueError, OSError, RuntimeError, KeyError, subprocess.SubprocessError):
        return False


def grant(store, expected=None):
    """For trusted local setup only. No message or model can call this path."""
    revision = _revision(store)
    if expected is not None and revision != expected:
        raise ValueError("Profile changed during review.")
    records = store.rows(KIND)
    store.put(KIND, revision, replace=records[0][0] if records else None)
    if not enabled(store):
        raise ValueError("Profile changed. Check the enrollment.")


def configure(action, store, authenticate):
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        raise ValueError("Local Terminal required.")
    if action == "profile-confirm":
        if authenticate() is False:
            raise ValueError("Authentication required.")
        store.delete(KIND)
        return "Profile questions will require confirmation again."
    if action != "profile-direct":
        raise ValueError("Unknown profile setting.")
    try:
        expected = _revision(store)
        print("Allow direct replies about all enabled, reviewed profile topics on this paired phone?")
        print("Writing, work and decisions can appear in notifications and pass through Linq.")
        print("Local Muse may use the selected entry for related phone follow-ups. Generated drafts enter chat history.")
        print("Other actions keep their approval rules. Use icarus-text profile-confirm to undo.")
        if input("Type DIRECT to enable or press Return to cancel > ") != "DIRECT":
            return "No change."
        if authenticate() is False:
            raise ValueError("Authentication required.")
        grant(store, expected)
        return "Direct answers enabled for the reviewed profile and current pairing."
    except (InvalidTag, EOFError, OSError, RuntimeError, subprocess.SubprocessError) as exc:
        raise ValueError("Check your reviewed profile and local authentication.") from exc
