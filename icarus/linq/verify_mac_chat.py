"""Opt-in local Mac measurements and Muse dialogue with a disposable phone pairing."""
import argparse
from contextlib import closing, redirect_stderr, redirect_stdout
from io import StringIO
import os
from pathlib import Path
import re
import secrets
import sys
from unittest.mock import patch


SOURCE = Path(__file__).resolve().parent
CASES = (
    ("How many GB do I have left on my Mac?", "disk"),
    ("Can you check how much disk space we have left?", "disk"),
    ("Is my startup drive almost full?", "disk"),
    ("How much room is left on my laptop?", "disk"),
    ("What percentage of my Mac’s storage is free?", "disk"),
    ("How many gigs can I still fit on this computer?", "disk"),
    ("Do I have enough space on my Mac for a 50 GB download?", "disk"),
    ("What's my available storage right now?", "disk"),
    ("Can you see how full my hard drive is?", "disk"),
    ("Before I export, how many gigabytes are still available on my Mac?", "disk"),
    ("Give me the free space on my Mac in GB.", "disk"),
    ("I just got a disk almost full warning. How much is left?", "disk"),
    ("Is my MacBook on battery power right now?", "battery"),
    ("When did this laptop last reboot?", "uptime"),
    ("What’s the CPU load on my Mac right now?", "overview"),
    ("How much RAM does this Mac have?", "memory"),
    ("How much swap is my Mac using?", "memory"),
    ("Is my laptop charging?", "battery"),
    ("How’s my Mac performing today?", "overview"),
    ("How much space is still available on this computer?", "disk"),
    ("And now?", "disk"),
    ("What about 12 GiB?", "disk"),
    ("What does RAM stand for?", None),
    ("What does SSD stand for?", None),
)
FOLLOWUPS = {"And now?", "What about 12 GiB?"}
ANSWERS = {
    "disk": r"\d+\.\d+ GB free out of \d+(?:\.\d+)? (?:GB|TB) \(\d+\.\d+% free\)",
    "battery": r"Mac battery is at \d+%|AC power and no built-in battery",
    "uptime": r"Time since the Mac started is (?:\d+[dhm](?: \d+[hm]){0,2}|less than a minute), including sleep\.",
    "overview": r"One-minute system load is \d+\.\d+ on \d+ logical CPUs",
    "memory": r"\d+(?:\.\d+)? GiB physical RAM\. (?:Swap uses \d+\.\d+ GiB|No swap allocated)",
}


def require(value):
    if not value:
        raise RuntimeError("Verification failed")


def load(installed):
    sys.path.insert(0, str(SOURCE))
    import install
    install.check_cli()
    app = install.ROOT / "app" if installed else SOURCE
    if installed:
        for path in (install.ROOT, app, *(app / f for f in install.FILES + install.SHARED if f.endswith(".py"))):
            info = path.stat()
            require(path.resolve(strict=True) == path and info.st_uid == os.getuid() and not info.st_mode & 0o022)
        sys.path.insert(0, str(app))
    # Both source fixtures put their own directory first. Load runtime modules
    # before importing the fixtures, then restore priority for lazy imports.
    import assistant
    import inbox
    import thread_chat
    import verify_dialogue as dialogue
    sys.path.insert(0, str(app))
    for module in (assistant, inbox, thread_chat, dialogue.worker, assistant.conversation):
        require(Path(module.__file__).resolve().parent == app)
    require(Path(assistant.mac_status.__file__).resolve().parent == (app if installed else SOURCE.parent))
    require(Path(assistant.mac_checks.__file__).resolve().parent == (app if installed else SOURCE.parent))
    require(Path(dialogue.fixture.__file__).resolve().parent == SOURCE)
    return dialogue


class Terminal(StringIO):
    def isatty(self):
        return True


def terminal_turn(thread, demo, text):
    # Use the actual interactive input gate. Demo.terminal also checks that
    # nothing handled locally reached the synthetic phone transport.
    original = thread._ask
    replies = []

    def ask(store, question, safe):
        require(store is demo.store and question == text and safe())
        with patch.object(thread, "_ask", original):
            replies.append(demo.terminal(question))
        return replies[-1], None

    with patch.object(sys, "stdin", Terminal(text + "\n/exit\n")), \
            patch.object(sys, "stdout", Terminal()) as output, patch.object(thread, "_ask", ask):
        thread.run(demo.store, lambda: True)
        require(len(replies) == 1 and "Icarus  | " + replies[0] in output.getvalue())
    return replies[0]


def check_turn(dialogue, demo, surface, text, kind):
    store = demo.store
    if text not in FOLLOWUPS:
        store.put("topic", dict(name="writing", phase="reply", mid=None))
    before = store.rows("turn")
    status = dialogue.assistant.mac_status
    report = status.report
    measurements = []

    def observe(name, *args, **kwargs):
        require(name == kind and kind is not None)
        result = report(name, *args, **kwargs)
        measurements.append(result)
        return result

    with patch.object(status, "report", side_effect=observe) as probe, \
            patch.object(dialogue.worker, "generate", wraps=dialogue.worker.generate) as model:
        reply = (demo.phone(text) if surface == "phone"
                 else terminal_turn(dialogue.thread_chat, demo, text))
    require(demo.box.get("mode") == "active" and demo.box.get("pairing") == store.session)
    require(not demo.box.db.execute("SELECT 1 FROM jobs WHERE payload IS NOT NULL").fetchone())
    require(not any(store.rows(k) for k in ("confirm", "review", "report", "page", "note")))
    if kind:
        require(probe.call_count == 1 and measurements == [reply])
        require(all(call.kwargs.get("discover") for call in model.call_args_list))
        require(re.search(ANSWERS[kind], reply))
        for size in ("50 GB", "12 GiB"):
            if size in text:
                require(reply.startswith(("Yes for the file alone.", "No.")) and size in reply)
        require(store.rows("turn") == before)
        name = {"overview": "mac_status", "disk": "storage"}.get(kind, kind)
        mid = None
        if surface == "phone":
            mid = demo.box.db.execute("SELECT mid FROM jobs ORDER BY rowid DESC LIMIT 1").fetchone()[0]
        require(store.rows("topic")[0][1] == dict(name=name, phase="reply", mid=mid))
    else:
        require(not probe.called and model.called)
        phrase = r"random[ -]access memory" if "RAM" in text else r"solid[ -]state (?:drive|disk)"
        require(re.search(phrase, reply, re.I))


def run(dialogue):
    fixture = dialogue.fixture
    cfg = dict(owner=fixture.OWNER, line=fixture.LINE, partner=fixture.uid(),
               org=fixture.uid(), key=secrets.token_hex(32))
    now = 1893456000
    box = dialogue.inbox.Inbox(":memory:", cfg, clock=lambda: now, assistant=dialogue.assistant)
    failures = []
    with closing(box.db), dialogue.worker.conversation_session(), \
            patch.object(dialogue.assistant.brain, "route", side_effect=RuntimeError) as profile, \
            patch.object(dialogue.assistant.brain, "local_request", side_effect=RuntimeError) as local:
        demo = dialogue.Demo(box)
        for surface in ("phone", "terminal"):
            for number, (text, kind) in enumerate(CASES, 1):
                now += 70 if number % 4 == 1 else 1
                profile.reset_mock()
                local.reset_mock()
                try:
                    check_turn(dialogue, demo, surface, text, kind)
                    require(not profile.called and not local.called)
                except Exception:
                    failures.append(f"{surface} {number}")
                finally:
                    demo.provider.posts.clear()
    return failures


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--live", action="store_true", required=True,
                        help="Run read-only Mac checks and load the local model for dialogue controls")
    parser.add_argument("--installed", action="store_true", help="Use installed bridge modules instead of source")
    args = parser.parse_args()
    try:
        with open(os.devnull, "w") as sink, redirect_stdout(sink), redirect_stderr(sink):
            failures = run(load(args.installed))
    except Exception:
        print("Verification unavailable. Check the CLI, bridge and local Python environment.")
        return 2
    print(f"{2 * len(CASES) - len(failures)}/{2 * len(CASES)} passed with simulated phone and Terminal input.")
    if failures:
        print("Failed cases " + ", ".join(failures))
    return int(bool(failures))


if __name__ == "__main__":
    raise SystemExit(main())
