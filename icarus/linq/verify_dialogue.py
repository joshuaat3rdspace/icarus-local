"""Opt-in test of the installed Muse CLI, with synthetic phone and Terminal input."""
import argparse
from contextlib import closing
from pathlib import Path
import re
import secrets
import sys
import threading
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import assistant
import inbox
import install
import test_inbox as fixture
import thread_chat
import worker
from phone_store import Locker


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


class Demo:
    event = fixture.InboxTests.event

    def __init__(self, box):
        self.box, self.cfg = box, box.cfg
        self.chat = fixture.uid()
        self.provider = fixture.FakeProvider()
        self.stop = threading.Event()
        self.phone(self.box.pair())
        require(box.get("mode") == "active", "Synthetic pairing failed.")
        self.store = Locker(box, box.get("pairing"))

    @property
    def now(self):
        return self.box.now()

    def phone(self, text):
        before = len(self.provider.posts)
        require(self.box.accept(self.event(text)) == "queued", "Synthetic inbound rejected.")
        require(self.box.process(self.provider, self.stop), "No synthetic response.")
        require(len(self.provider.posts) == before + 1, "Unexpected number of synthetic posts.")
        return self.provider.posts[-1][1]

    def terminal(self, text):
        before = len(self.provider.posts)
        reply, _ = thread_chat._ask(self.store, text, lambda: self.box.get("mode") == "active")
        require(len(self.provider.posts) == before, "A local response reached the phone transport.")
        return reply

    def scenario(self):
        # The six diversions put both original decisions outside the recent
        # six-turn window. The final question must use earlier user context.
        script = [
            (self.phone, "Let's plan a retreat in Portland in May for four people with a total of $340. "
             "We will leave merchandise for V2. In one sentence, give me the per-person budget.", r"\b85\b"),
            (self.terminal, "Actually make that five people. Keep the money and date the same. "
             "Just the new amount per person.", r"\b68\b"),
            (self.phone, "What's the capital of France? Just the name.", r"\bparis\b"),
            (self.terminal, "Give me one word for a very small building.", r"^\w+[.!]?$"),
            (self.phone, "How many inches make one foot? Only the number.", r"\b12\b"),
            (self.terminal, "What's the opposite of uphill? One word.", r"\bdownhill\b"),
            (self.phone, "What number comes after nineteen? Just the number.", r"\b20\b"),
            (self.terminal, "Give me one word for a young goat.", r"\bkid\b"),
            (self.phone, "Back to the retreat. Remind me of the city, month, headcount, per-person budget "
             "and the thing we deferred. Be concise.", None),
        ]
        for i, (surface, text, expected) in enumerate(script, 1):
            start = time.monotonic()
            reply = surface(text)
            checks = [expected] if expected else [r"\bportland\b", r"\bmay\b", r"\b(5|five)\b",
                                                  r"\b68\b", r"\bmerch"]
            ok = all(re.search(pattern, reply, re.I) for pattern in checks)
            print(i, surface.__name__, f"{time.monotonic()-start:.2f}s", "PASS" if ok else "FAIL", flush=True)
            require(ok, "Unexpected answer. Check this turn locally. No reply contents logged.")
        require(len(self.store.rows("turn")) == len(script), "Missing conversation turn.")
        require(not self.store.rows("review") and not self.store.rows("confirm"), "Unexpected action.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", required=True, help="Load local model weights")
    parser.parse_args()
    install.check_cli()
    cfg = dict(owner=fixture.OWNER, line=fixture.LINE, partner=fixture.uid(), org=fixture.uid(),
               key=secrets.token_hex(32))
    box = inbox.Inbox(":memory:", cfg, assistant=assistant)
    with closing(box.db), worker.conversation_session():
        Demo(box).scenario()
    print("Local conversation passed. No live messaging, Mac authentication or external actions tested.")


if __name__ == "__main__":
    main()
