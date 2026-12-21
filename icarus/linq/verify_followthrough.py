"""Use --live for a read-only Mac and local Muse test with a synthetic pairing.

Run from the checkout with the Icarus Python interpreter and -IB. Add
--installed to test the staged adapter. No real phone, delivery or login test.
"""
import argparse
from contextlib import closing, redirect_stderr, redirect_stdout
from decimal import Decimal
import json
import os
from pathlib import Path
import re
import secrets
import sys
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import verify_mac_chat as checks


QUESTIONS = (
    ("disk", "How much disk space is left on my Mac?"),
    ("audit", "Let's dig deeper. I imagine my old worktrees and local Time Machine snapshots are using space"),
    ("sizes", "Go ahead. You should have the access you need."),
)
COMPARE = "Compare what you found. What should I review first? Use the measured numbers."
CHANGE = "What's the capital of France? Just the city."
STEPS = ("disk", "storage inspection", "folder estimates", "Terminal analysis", "Downloads review", "topic change")
DENIAL = re.compile(r"(?i)\b(?:cannot|can['’]t|unable to|couldn['’]t|don['’]t have|do not have) "
                    r"(?:directly |currently )?(?:access|see|inspect|measure|check|verify|the numbers)\b")


def safe(demo):
    checks.require(demo.box.get("mode") == "active" and demo.box.get("pairing") == demo.store.session)
    checks.require(not any(demo.store.rows(k) for k in ("confirm", "review", "report", "note")))
    checks.require(not demo.box.db.execute("SELECT 1 FROM jobs WHERE payload IS NOT NULL").fetchone())


def exercise(d, progress):
    f = d.fixture
    cfg = dict(owner=f.OWNER, line=f.LINE, org=f.uid(), partner=f.uid(), key=secrets.token_hex(32))
    box = d.inbox.Inbox(":memory:", cfg, assistant=d.assistant)
    context = d.assistant.reading_context
    status = d.assistant.mac_status
    with closing(box.db), d.worker.conversation_session(), \
            patch.object(d.assistant.brain, "route", side_effect=AssertionError("Unexpected profile read")), \
            patch.object(d.assistant.brain, "local_request", side_effect=AssertionError("Unexpected profile read")):
        demo = d.Demo(box)
        for kind, question in QUESTIONS:
            with patch.object(status, "report", wraps=status.report) as probe, \
                    patch.object(d.worker, "generate", side_effect=AssertionError("Expected a direct reading")):
                reply = demo.phone(question)
            safe(demo)
            checks.require(probe.call_count == 1 and probe.call_args.args[0] == kind)
            active = context.active(demo.store)
            checks.require(active and active["kind"] == kind and "free GB" in active["facts"])
            checks.require(not demo.store.rows("turn") and "APPROVE" not in reply)
            if kind == "audit":
                checks.require("Time Machine" in reply and "worktree" in reply.lower())
            if kind == "sizes":
                checks.require(any(k.endswith(" GB") and k != "free GB" for k in active["facts"]))
            progress.append(kind)

        # Verify both the evidence supplied to Muse and a measured figure in
        # its answer. Values never appear in the test output.
        measured = {Decimal(v) for k,v in active["facts"].items() if k.endswith(" GB") and k!="free GB"}
        chain=context._chain(demo.store,active)
        checks.require(len(chain)>=2 and chain[1]["kind"]=="audit")
        with patch.object(status, "report", side_effect=AssertionError("Unexpected new measurement")), \
                patch.object(d.worker, "generate", wraps=d.worker.generate) as model:
            answer = checks.terminal_turn(d.thread_chat, demo, COMPARE)
            safe(demo)
            checks.require(model.called and not d.assistant.conversation.contradiction(answer))
            checks.require(not DENIAL.search(answer) and "APPROVE" not in answer)
            packet = json.loads(model.call_args.args[0])
            checks.require(any("Earlier Mac reading" in value for value in packet["activity"]))
            prior=chain[1]["facts"]
            for field in ("other linked worktrees","Time Machine snapshots"):
                if field in prior:
                    checks.require(any(field+" "+prior[field] in value for value in packet["activity"]))
            numbers = re.findall(r"(?i)(?<![\d.])(\d+(?:\.\d+)?)\s*(?:GB|gigabytes?)\b", answer)
            checks.require(any(Decimal(value) in measured for value in numbers))
            checks.require(context.active(demo.store)["topic"] == active["topic"])
            progress.append("analysis")

        question="Go ahead" if active.get("downloads") else "Check large files in Downloads"
        with patch.object(status, "report", wraps=status.report) as probe, \
                patch.object(d.worker, "generate", side_effect=AssertionError("Expected a local check")):
            summary=demo.phone(question)
            safe(demo)
            checks.require(probe.call_count==1 and probe.call_args.args[0]=="downloads")
            checks.require("top-level" in summary or "couldn't verify" in summary or "couldn't read Downloads in time" in summary)
            checks.require("APPROVE" not in summary)
            progress.append("downloads")
        with patch.object(status, "report", side_effect=AssertionError("Unrelated question")), \
                patch.object(d.worker, "generate", wraps=d.worker.generate) as model:
            other = demo.phone(CHANGE)
            safe(demo)
            checks.require(model.called and re.fullmatch(r"(?i)\s*Paris[.!]?\s*", other))
            packet = json.loads(model.call_args.args[0])
            checks.require(not any("Earlier Mac reading" in value for value in packet["activity"]))
            checks.require(context.active(demo.store) is None)
            progress.append("changed")


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--live", required=True, action="store_true",
                        help="Read selected Mac storage aggregates and use the local model.")
    parser.add_argument("--installed", action="store_true", help="Use the installed phone adapter.")
    args = parser.parse_args()
    progress = []
    try:
        with open(os.devnull, "w") as sink, redirect_stdout(sink), redirect_stderr(sink):
            exercise(checks.load(args.installed), progress)
    except Exception:
        step = STEPS[len(progress)] if len(progress) < len(STEPS) else "shutdown"
        print(f"{len(progress)}/{len(STEPS)} passed. Check {step} and local setup.")
        return 1
    print(f"{len(progress)}/{len(STEPS)} passed with simulated phone and Terminal input.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
