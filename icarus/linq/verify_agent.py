"""Exercise the real local OpenCode agent through a synthetic paired inbox and disposable Git repo."""
import argparse
from contextlib import closing
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import verify_mac_chat as checks


def exercise(d):
    import agent_files
    import agent_session
    import phone_store
    f = d.fixture
    cfg = dict(owner=f.OWNER, line=f.LINE, org=f.uid(), partner=f.uid(), key=secrets.token_hex(32))
    now = [time.time()]
    box = d.inbox.Inbox(":memory:", cfg, lambda: now[0], assistant=d.assistant)
    with closing(box.db), d.worker.conversation_session(), tempfile.TemporaryDirectory() as tmp, \
            patch.object(agent_files, "_BACKUPS", Path(tmp).resolve() / "backups"):
        root = Path(tmp).resolve() / "sample"
        root.mkdir(mode=0o700)
        original = "def add(a,b):\n    return a - b\n"
        path = root / "maths.py"
        path.write_text(original)
        (root / "test_math.py").write_text("import unittest\nfrom maths import add\n"
            "class Math(unittest.TestCase):\n    def test_sum(self):\n        self.assertEqual(add(2,3),5)\n")
        for args in (["init", "-q"], ["add", "maths.py", "test_math.py"]):
            subprocess.run(["/usr/bin/git", *args], cwd=root, env=agent_files.project._ENV,
                           stdin=subprocess.DEVNULL, check=True, capture_output=True)
        demo = d.Demo(box)
        demo.provider.receipt = lambda *args: "delivered"
        demo.store.put("project", phone_store.project_identity("sample", root))

        def send(text):
            now[0] += 15
            return demo.phone(text)

        def confirm(preview, kind):
            items = demo.store.rows("confirm")
            checks.require(len(items) == 1 and items[0][1]["kind"] == kind)
            checks.require(preview.endswith("APPROVE " + items[0][0]))
            result = send("APPROVE " + items[0][0])
            checks.require(not demo.store.rows("confirm"))
            return result

        try:
            preview = send("Fix the subtraction bug in maths.py in the sample repo and test it.")
            checks.require("offline Python tests" in preview and path.read_text() == original)
            print("Paired inbox and natural-language fix-and-test preview passed.", flush=True)
            start = time.monotonic()
            reply = confirm(preview, "agent_open")
            state = agent_session._current
            checks.require(state and state.sid and len(state.before) == 2 and "1 Python test passed" in reply)
            checks.require((state.work / path.name).read_text() == original.replace(" - ", " + "))
            checks.require(path.read_text() == original)
            print(f"OpenCode edited the copy in {time.monotonic()-start:.1f}s. Original unchanged.", flush=True)
            start = time.monotonic()
            follow = send("What was the exact name of that file and which math operation did we switch to?")
            checks.require("maths" in follow.lower() and any(k in follow.lower() for k in ("add", "plus", "+")))
            print(f"English follow-up passed in {time.monotonic()-start:.1f}s.", flush=True)
            tested = confirm(send("Run the tests"), "agent_check")
            checks.require("1 Python test passed" in tested)
            preview = send("Apply it")
            checks.require("a - b" in preview and "a + b" in preview and path.read_text() == original)
            done = confirm(preview, "agent_apply")
            checks.require(done.startswith("Applied and verified") and path.read_text() == original.replace(" - ", " + "))
            checks.require((agent_files._BACKUPS / done.split()[-1].rstrip(".") / "original").read_text() == original)
            checks.require("No active" in send(preview.split("exactly ")[-1]))
            print("Offline test, exact approval, verified write, recovery and replay protection passed.", flush=True)
        finally:
            agent_session.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", required=True)
    parser.add_argument("--installed", action="store_true")
    args = parser.parse_args()
    exercise(checks.load(args.installed))
