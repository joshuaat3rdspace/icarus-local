"""Resolve a short owner follow-up to an existing report preview, never to a grant."""
import re

from cryptography.exceptions import InvalidTag

from phone_store import ID


_REPORTS = {"mail": "mail", "calendar": "calendar", "project": "review"}
_REQUEST = re.compile(
    r"(?:(?:hey )?icarus[,!]? )?"
    r"(?:(?:and|ok|okay|so|please),? )?(?:(?:can|could|would) you (?:please )?)?"
    r"(?:what did you (?:find(?: out)?|learn|see|discover|notice|turn up)|"
    r"what (?:did|does) (?:it|that|the report|the review) (?:say|show|find)|"
    r"what(?:'s| is) in (?:it|there|that|the report)|"
    r"tell me more(?: about (?:it|that|this|the report|the review))?|"
    r"(?:show|read|give|tell) me (?:more|what you found|what it says)|"
    r"(?:summari[sz]e|recap) (?:it|that|the report|the results|what you found)|"
    r"(?:(?:show me|read me|give me|can i see|what are) )?"
    r"(?:(?:the|more|those|some|the key) )?(?:highlights|details|results|findings|takeaways))"
    r"(?:,? please)?[.!?]{0,3}"
)


def _candidate(store, row):
    """A failed or intervening turn closes the shortcut, even without a topic."""
    with store.transaction() as db:
        now = store.box.now()
        if (row["kind"] != "question" or row["chat"] != store.box.get("chat")
                or db.execute("SELECT 1 FROM phone WHERE kind IN ('confirm','review') "
                              "AND (expires=0 OR expires>?) LIMIT 1", (now,)).fetchone()):
            return None
        previous = db.execute(
            "SELECT mid,chat,state,outid,kind FROM jobs WHERE rowid < "
            "(SELECT rowid FROM jobs WHERE mid=? AND chat=? AND kind='question' "
            "AND state='working' AND deadline>?) ORDER BY rowid DESC LIMIT 1",
            (row["mid"], row["chat"], now)).fetchone()
        if (not previous or previous["kind"] != "question"
                or previous["chat"] != row["chat"] or not previous["mid"]
                or not previous["outid"] or previous["state"] not in
                ("delivered", "read", "sent", "pending", "provider_queued")):
            return None

        # Inspect only the latest encrypted records. Never search earlier reports
        # for a usable excerpt or pass a report body to a conversational model.
        def latest(kind):
            record = db.execute("SELECT * FROM phone WHERE kind=? AND expires>? "
                                "ORDER BY rowid DESC LIMIT 1", (kind, now)).fetchone()
            return (record["id"], store._read(record)) if record else (None, {})

        _, topic = latest("topic")
        if (topic.get("mid") != previous["mid"] or topic.get("phase") != "reply"
                or topic.get("name") not in _REPORTS):
            return None
        key, report = latest("report")
        if (not key or not ID.fullmatch(key) or report.get("mid") != previous["mid"]
                or report.get("kind") != _REPORTS[topic["name"]]):
            return None
        from assistant import _clean_answer
        prefix = "Untrusted report excerpt: "
        summary = report.get("summary")
        if (type(summary) is not str or not summary.startswith(prefix)
                or len(summary) > len(prefix) + 400 or not summary.isprintable()
                or not _clean_answer(summary[len(prefix):])):
            return None
        return key, previous["mid"], previous["outid"], previous["state"], topic["name"]


def followup(store, row, provider, text):
    """Return only a typed details command from the paired, single-line phone path."""
    if type(text) is not str or not 0 < len(text) <= 128 or not text.isprintable():
        return None
    plain = text.replace("’", "'")
    question = " ".join(plain.lower().split())
    if not plain.isascii() or not _REQUEST.fullmatch(question):
        return None
    try:
        candidate = _candidate(store, row)
        if not candidate:
            return None
        key, _, outid, state, name = candidate
        if "the review" in question and name != "project":
            return None
        if state not in ("delivered", "read"):
            # Do not hold a database lock during a receipt check. The owner may
            # pause, clear the conversation or change focus while it is in flight.
            try:
                receipt = provider.receipt(row["chat"], outid)
            except Exception:
                return None
            if receipt not in ("delivered", "read") or _candidate(store, row) != candidate:
                return None
        return "details", key
    except (InvalidTag, ValueError, KeyError, IndexError, TypeError, AttributeError):
        return None
