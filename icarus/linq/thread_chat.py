"""Authenticated, local conversation using the current phone pairing's history."""
import re
import sqlite3
import subprocess
import sys

import assistant
import brain
import briefing
import conversation
import worker


_INTRO = (
    "Local Icarus conversation. Terminal shows what you type and keeps scrollback.\n"
    "Typing a question shares it and the answer with the encrypted chat on this Mac. "
    "The paired phone can use this context in later replies. This window sends no messages.\n"
    "A confirmed profile lookup stays in this Terminal and out of shared chat.\n"
    "Keep secrets, links, commands and approval codes out. Use icarus separately for tools. "
    "You cannot authorize phone actions here."
)
_HELP = "Ask a question, /last or /last 1-3 for recent turns, /more for this window's reply, /exit to leave."
_ENDED = "The active pairing changed or the terminal is unavailable. Chat closed."
_BLOCKED = "Use plain, non-sensitive conversation here. No commands or approvals."
_WITHHELD = "Reply withheld by the local sharing check. Try a narrower question."
_ID = re.compile(r"[0-9a-f]{10,}|\b(?:pin|otp|code|verification number)\W{0,6}[0-9]{3,}\b")
_COMMAND = re.compile(
    r"^(?:[!$/>]|(?:icarus-text|approve|deny|unpair|pair|quit|stop|unsubscribe|"
    r"clear chat|stage|details|replace|forget|bash|zsh|sh|sudo|git|curl|rm|python3?)\b)")
_PAGE_END = " ... Text MORE to continue."


def _safe_text(text, limit):
    if type(text) is not str or not 0 < len(text) <= limit or not text.isprintable():
        return False
    normal = worker._normalize(text)
    return bool(normal) and not any(rule.search(normal) for rule in (
        worker._PRIVATE, worker._LINK, assistant.CONTROL, assistant.PROTECTED, _ID))


def _question(text):
    return (_safe_text(text, 2000) and (worker.permitted(text) or assistant.troubleshooting(text) or briefing.choices(text) or briefing.direct(text))
            and not _COMMAND.search(worker._normalize(text)))


def _turn(value):
    return (type(value) is dict and set(value) <= {"user", "assistant", "mid"}
            and _question(value.get("user")) and _safe_text(value.get("assistant"), 1500))


class _Dialogue:
    """Restrict the shared chat engine to dialogue. Stage output before sharing.

    A phone page can contain pending private information. Never read, replace
    or delete one here, even if a phone message arrives during generation.
    """
    def __init__(self, store):
        self.store = store
        self.box = store.box
        self.turn = None
        self.tail = ""
        self.based_on = None

    def rows(self, kind):
        if kind == "turn":
            return [("", v) for _, v in self.store.rows(kind) if _turn(v)]
        if kind == "note":
            return [("", v) for _, v in self.store.rows(kind) if _safe_text(v, 500)]
        if kind in ("topic","reading"):
            return self.store.rows(kind)
        if kind == "confirm":
            # observations() only needs to know whether a preview is still open.
            return [("", {"mid": v["mid"]}) for _, v in self.store.rows(kind)]
        raise ValueError("Not a dialogue record")

    def put(self, kind, value):
        if kind == "turn" and self.turn is None:
            self.turn = value
        elif kind == "page":
            self.tail = value
        else:
            raise ValueError("Unexpected chat write")

    def delete(self, kind):
        if kind != "page":
            raise ValueError("Unexpected chat deletion")
        self.tail = ""


def _ask(store, text, safe):
    if conversation._CAPABILITIES.fullmatch(text) and safe():
        return conversation.POWER, None
    kind=(assistant.mac_checks.explicit(text) or assistant.reading_context.next_check(store,text))
    if not kind and _question(text):
        plan=briefing.direct(text)
        if not plan:
            recent=conversation.recent(store)[:1]
            if recent and recent[0]["name"] in ("calendar","briefing") and recent[0]["phase"]=="reply":
                follow=conversation.followup(store,"chat","",text)
                if follow and follow[0]=="calendar":
                    plan=briefing.Brief((follow[1],),False)
        if not plan:
            plan=briefing.resolve(text,safe)
        if plan:
            answer=briefing.read(plan,safe)
            if not safe() or not _safe_text(answer,500):
                return _WITHHELD,None
            parts=briefing.parts(plan)
            name=parts[0][0] if len(parts)==1 else "briefing"
            conversation.note(store,{"mid":None},name,"",text,answer)
            return answer,None
    if not kind:
        chat = _Dialogue(store)
        reply = assistant._talk(chat, "chat", "", text, safe, mid=None, owner_chat=True)
        if isinstance(reply,assistant.mac_checks.Check):
            kind=reply.kind
    if kind:
        reply=assistant._measurement(kind,text,safe)
        reply=assistant.reading_context.finish(store,kind,reply,text)
        conversation.note(store, {"mid":None}, "measure", kind, text, reply)
        return reply,None
    if not safe():
        raise ValueError("Pairing changed")
    if (not _safe_text(reply, 500) or (chat.tail and not _safe_text(chat.tail, 5000))
            or (chat.turn is not None and not _turn(chat.turn))):
        return _WITHHELD, None
    if chat.turn is None:
        # Fixed refusal or status. No dialogue was generated.
        return reply, None
    if chat.turn.get("mid") is not None or chat.turn["user"] != text[:1000]:
        raise ValueError("Unexpected chat record")
    turn = dict(chat.turn, mid=None)
    key = store.put("turn", turn)
    if not safe():
        raise ValueError("Pairing changed")
    conversation.note(store, {"mid": None}, "chat", "", text, reply,based_on=chat.based_on)
    return reply.removesuffix(_PAGE_END), (key, turn, chat.tail) if chat.tail else None


def _more(store, pending):
    if pending:
        key, turn, tail = pending
        # A cleared, expired or evicted turn also invalidates its continuation.
        if dict(store.rows("turn")).get(key) == turn:
            cut = tail.rfind(" ", 300, 500) if len(tail) > 500 else len(tail)
            if cut < 0:
                cut = 500
            rest = tail[cut:].lstrip()
            return tail[:cut], (key, turn, rest) if rest else None
    return "No more of this window's reply.", None


def _profile(store, text, previous, safe, authenticate):
    """Read one reviewed local entry only after a new confirmation. Never dispatch a phone job."""
    kind = brain.intent(text)
    name = brain.topic(text)
    if kind in ("status", "help", "roles", "skills"):
        result = brain.route(store, None, kind, "", assistant._catalog, assistant.CONTROL)
        return result, kind == "status"
    if previous and conversation._REPAIR.fullmatch(worker._normalize(text).strip(" ?.!,…")):
        return "I heard the access question. Which part should I check, writing, work or decisions?", True
    if kind != "lookup":
        if not previous:
            return None, False
        name = conversation.profile_followup(worker._normalize(text).strip(" ?.!,…"))
        if not name:
            return None, False
    if name not in ("writing", "work", "decisions"):
        return "Which part should I check, writing, work or decisions?", True
    try:
        spec = brain.local_request(store, name)
    except (ValueError, OSError, RuntimeError, subprocess.SubprocessError):
        return brain.MISSING, True
    if not safe():
        raise ValueError("Pairing changed")
    print("Read", conversation.LABELS[name], "once on this Mac? The answer stays in Terminal scrollback.")
    if input("Type READ or press Return to cancel > ") != "READ" or not safe():
        return "Cancelled.", False
    if authenticate() is False or not safe():
        return "Cancelled.", False
    result = brain.execute(spec, lambda: not safe())
    if not safe() or not _safe_text(result, 500):
        return _WITHHELD, False
    return result, True


def run(store, authenticate):
    """Enter a single authenticated conversation. Never follow a new pairing."""
    session = store.session

    def safe():
        if not session or store.session != session or not sys.stdin.isatty() or not sys.stdout.isatty():
            return False
        with store.box.lock:
            return store.box.get("mode") == "active" and store.box.get("pairing") == session

    if not safe():
        raise ValueError("Open a local Terminal with an active phone pairing.")
    print(_INTRO)
    if authenticate() is False:
        raise ValueError("Local authentication required.")
    pending = None
    profile_focus = False
    print(_HELP)
    while safe():
        try:
            line = input("You > ")
            if not safe():
                break
            if not line.isprintable():
                print(_BLOCKED)
                continue
            text = line.strip()
            if not text:
                continue
            if text == "/exit":
                return
            if text == "/help":
                print(_HELP)
                continue
            last = re.fullmatch(r"/last(?: ([123]))?", text)
            if last:
                turns = conversation.history(_Dialogue(store))[-int(last[1] or 1):]
                if not safe():
                    break
                if not turns:
                    print("No recent shareable chat turns.")
                for turn in turns:
                    print("You     |", turn["user"])
                    print("Icarus  |", turn["assistant"])
                continue
            if text == "/more":
                reply, pending = _more(store, pending)
            elif text.startswith("/"):
                print(_HELP)
                continue
            elif not (_question(text) or (_safe_text(text,2000) and not _COMMAND.search(worker._normalize(text))
                                          and assistant.mac_checks.explicit(text,assistant._focus(store)))):
                print(_BLOCKED)
                continue
            else:
                pending = None
                reply, profile_focus = _profile(store, text, profile_focus, safe, authenticate)
                if reply is None:
                    reply, pending = _ask(store, text, safe)
            if not safe():
                break
            print("Icarus  |", reply, " … /more" if pending else "")
        except (EOFError, KeyboardInterrupt):
            print()
            return
        except (OSError, RuntimeError, ValueError, KeyError, TypeError, sqlite3.Error,
                subprocess.SubprocessError):
            if not safe():
                break
            print("Local chat could not finish. Check Icarus on this Mac.")
    print(_ENDED)
