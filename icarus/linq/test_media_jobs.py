"""Offline tests against disposable repositories and a fake local CLI."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import media_jobs as jobs


class Store:
    def __init__(self, root):
        self.path = root
        self.reports = []

    def root(self, alias):
        if alias != "app":
            raise ValueError("Not registered")
        return self.path

    def put(self, kind, data):
        if kind != "report":
            raise AssertionError("Expected encrypted report")
        self.reports.append(data)
        return "abcdef1234"


def active():
    return False


class FileJobs(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.tmp = Path(tmp).resolve()
        self.root = self.tmp / "repo"
        self.root.mkdir(mode=0o700)
        self.git("init", "-q")
        self.store = Store(self.root)
        self.launcher = self.tmp / "icarus"
        self.launcher.touch(mode=0o700)
        self.cli = self.tmp / "icarus.py"
        self.enterContext(patch.object(jobs.worker, "_LAUNCHER", self.launcher))
        self.file = self.track("docs/note.md", b"Color guide")
        self.text = "research offline app docs/note.md | Which colors?"

    def git(self, *args):
        subprocess.run(["/usr/bin/git", *args], env=jobs.project._ENV, cwd=self.root,
                       check=True, capture_output=True)

    def track(self, name, contents):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(contents)
        path.chmod(0o600)
        self.git("add", "--", name)
        return path

    def proposal(self, text=None):
        spec, preview = jobs.propose(self.store, *jobs.parse(text or self.text))
        self.assertLessEqual(len(preview), 397)
        self.assertIn("Linq", preview)
        self.assertIn(spec["digest"][:10], preview)
        self.assertNotIn(str(self.root), preview)
        return json.loads(json.dumps(spec))

    def test_parse(self):
        for text, expected in (
            ("image app cover.png | Describe the layout", ("image", "app cover.png | Describe the layout")),
            ("analyze the video demo.mp4 in project app", ("video", "app demo.mp4")),
            ("Icarus, please transcribe recording.wav in app", ("transcribe", "app recording.wav")),
            ("Can you describe the image Cards.png from project APP?", ("image", "app Cards.png")),
            ("research offline app guide.md | Details", ("offline", "app guide.md | Details")),
            ("offline research note.md in app | Details", ("offline", "app note.md | Details")),
            ("research online", None), ("research offline", ("offline", "")),
            ("research offline:", ("offline", "")), ("research: offline", ("offline", "")),
            ("help", None), ("image app file.png\n", None), (42, None),
        ):
            with self.subTest(text=text):
                self.assertEqual(jobs.parse(text), expected)

    def test_invalid_requests(self):
        for arg in ("notregistered docs/note.md", "app /docs/note.md", "app docs/../note.md",
                    "app .git/note.md", "app *", "app docs//note.md", "app docs/note.md --web",
                    "app docs/note.md | --web", "app docs/note.md | search http://example.test",
                    "app docs/note.md | APPROVE abcdef1234", "app docs/note.md | password",
                    "app docs/note.md | run command", "app docs/note.md | test | other",
                    "app docs/note.md | " + "Z " * 100):
            with self.subTest(arg=arg), self.assertRaises(ValueError):
                jobs.propose(self.store, "offline", arg)
        for command in ("image", "video", "transcribe", "research", "--web", "shell"):
            with self.assertRaises(ValueError):
                jobs.propose(self.store, command, "app docs/note.md")

    def test_private_paths_and_document_contents(self):
        for name in ("private/docs.md", "finance/plan.md", "auth.md", "patient.csv",
                     "payroll.md", "keychain.md", "id_card.md", "backup/guide.md"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                jobs._request("offline", "app " + name)
        for data in (b"password=fixture", b"\x00abc", b"\xff", b""):
            self.file.write_bytes(data)
            with self.assertRaises(ValueError):
                self.proposal()

    def test_size_and_mode(self):
        self.file.chmod(0o666)
        with self.assertRaises(ValueError):
            self.proposal()
        self.file.chmod(0o600)
        with self.file.open("wb") as out:
            out.truncate(2 * 1024**2 + 1)
        with self.assertRaises(ValueError):
            self.proposal()

    def test_disguised_document_is_not_media(self):
        for cmd, name in (("image", "cover.png"), ("video", "movie.mp4"),
                          ("transcribe", "clip.mp3"), ("offline", "guide.pdf")):
            self.track(name, b"Ordinary text")
            with self.subTest(cmd=cmd), self.assertRaises(ValueError):
                jobs.propose(self.store, cmd, "app " + name)
        self.track("paper.pdf", b"%PDF-1.7\n")
        self.assertEqual(self.proposal("offline app paper.pdf")["cmd"], "offline")

    def test_untracked_removed_or_ignored(self):
        spec = self.proposal()
        (self.root / ".gitignore").write_text("docs/\n")
        with self.assertRaises(ValueError):
            self.proposal()
        self.refuse(spec)
        (self.root / ".gitignore").unlink()
        self.git("rm", "--cached", "--", "docs/note.md")
        with self.assertRaises(ValueError):
            self.proposal()
        self.refuse(spec)

    def refuse(self, spec):
        with patch.object(jobs, "_run") as run, self.assertRaises((OSError, ValueError)):
            jobs.execute(self.store, spec, active)
        run.assert_not_called()
        self.assertFalse(self.store.reports)

    def test_linked_file_or_parent(self):
        spec = self.proposal()
        duplicate = self.tmp / "duplicate"
        duplicate.hardlink_to(self.file)
        self.refuse(spec)
        duplicate.unlink()
        self.file.rename(duplicate)
        self.file.symlink_to(duplicate)
        with self.assertRaises(ValueError):
            self.proposal()
        self.file.unlink()
        duplicate.rename(self.file)
        folder = self.tmp / "folder"
        self.file.parent.rename(folder)
        self.file.parent.symlink_to(folder)
        with self.assertRaises(ValueError):
            self.proposal()

    def test_approval_binds_identity_contents_and_question(self):
        spec = self.proposal()
        self.refuse(dict(spec, digest="0"*64))
        self.refuse(dict(spec, inode=0))
        self.refuse(dict(spec, root=[0, 0]))
        self.refuse(dict(spec, arg="app docs/note.md | Another question"))
        self.refuse(dict(spec, cmd="image"))
        self.file.write_bytes(b"Other guide")
        self.refuse(spec)
        spec = self.proposal()
        new = self.tmp / "new"
        new.write_bytes(self.file.read_bytes())
        new.replace(self.file)
        self.refuse(spec)

    def test_cli_contract(self):
        # Exercise the actual isolated Python child, argv, stdin and cleanup.
        self.cli.write_text("""
import os, sys
from pathlib import Path
assert sys.argv[1:3] == ["--effort", "low"]
mode = sys.argv[3]
name = sys.argv[5] if mode == "research" else sys.argv[4]
assert name.startswith("source.")
assert Path(name).is_file() and not Path(name).is_symlink()
assert not Path(name).stat().st_mode & 0o277
assert os.environ["ICARUS_NO_MEMORY"] == "1" and "FAKE_PARENT" not in os.environ
assert str(Path.cwd()) == os.environ["TMPDIR"]
assert {p.name for p in Path.cwd().iterdir()} == {name}
if mode == "research":
    assert sys.argv[4] == "--file" and len(sys.argv) == 6
    assert Path(name).read_bytes() == b"Color guide"
    assert sys.stdin.read().endswith("Which colors?")
    print('Blue [S1 L1-L1]\\n\\nSources\\nS1 = "source.md"')
elif mode == "transcribe":
    assert len(sys.argv) == 5 and not sys.stdin.read()
    print("[00:00.010-00:01.100] Blue")
else:
    assert sys.argv[5].endswith("Which colors?")
    assert sys.argv[6:] == (["--verify"] if mode == "video" else [])
    print("Blue")
""")
        self.track("cover.png", b"\x89PNG\r\n\x1a\n")
        self.track("demo.mp4", b"\0\0\0\x20ftypisom")
        self.track("clip.wav", b"RIFF\x00\x00\x00\x00WAVE")
        texts = (self.text, "image app cover.png | Which colors?",
                 "analyze the video demo.mp4 in project app | Which colors?",
                 "transcribe clip.wav in app")
        for text in texts:
            with self.subTest(text=text), patch.dict(os.environ, FAKE_PARENT="example"):
                spec = self.proposal(text)
                original = (self.root / spec["name"]).read_bytes()
                with patch.object(jobs.subprocess, "Popen", wraps=subprocess.Popen) as popen:
                    result = jobs.execute(self.store, spec, active)
                    invocation = popen.call_args
                self.assertFalse(invocation.kwargs["cwd"].exists())
                self.assertFalse(invocation.kwargs["shell"])
                self.assertNotIn("Which colors", str(invocation.args))
                self.assertNotIn(spec["name"], str(invocation.args))
                self.assertIn("Blue", result)
                self.assertNotIn("source.md", result)
                self.assertIn("abcdef1234", result)
                self.assertEqual((self.root / spec["name"]).read_bytes(), original)
                self.assertEqual(self.store.reports[-1]["kind"], spec["cmd"])
                self.assertIn("Blue", self.store.reports[-1]["body"])

    def test_excerpts_screen_whole_result(self):
        spec = self.proposal()
        for secret in ("password", "555 111 2222", "APPROVE abcdef1234",
                       "https://example.test", "x@example.test", "sudo", "I sent a message",
                       "ＡＰＰＲＯＶＥ abcdef1234"):
            answer = "safe " * 100 + secret
            with self.subTest(secret=secret), patch.object(jobs, "_run", return_value=answer):
                result = jobs.execute(self.store, spec, active)
                self.assertIn("withheld", result)
                self.assertNotIn("safe", result)
                self.assertEqual(self.store.reports[-1], {"kind": "offline", "body": answer})
        answer = "Read carefully. " * 60
        with patch.object(jobs, "_run", return_value=answer):
            result = jobs.execute(self.store, spec, active)
            self.assertIn("Read carefully", result)
            self.assertLessEqual(len(result), 500)
            self.assertEqual(self.store.reports[-1]["body"], answer)

    def test_cancellation_and_untrusted_cli(self):
        spec = self.proposal()
        with self.assertRaises(RuntimeError):
            jobs.execute(self.store, spec, lambda: True)
        self.cli.write_text("import time\ntime.sleep(20)\n")
        def cancel_child():
            return len(child_calls) > 0
        child_calls = []
        process = subprocess.Popen
        def track_child(*args, **kwargs):
            proc = process(*args, **kwargs)
            if args[0][0] == sys.executable:
                child_calls.append(proc)
            return proc
        with patch.object(subprocess, "Popen", side_effect=track_child), self.assertRaises(RuntimeError):
            jobs.execute(self.store, spec, cancel_child)
        self.assertEqual(len(child_calls), 1)
        self.assertIsNotNone(child_calls[0].poll())
        with patch.object(jobs, "_WAIT", 0), self.assertRaises(RuntimeError):
            jobs.execute(self.store, spec, active)
        self.cli.chmod(0o666)
        with self.assertRaises(ValueError):
            jobs.execute(self.store, spec, active)
        self.assertFalse(self.store.reports)

    def test_closed_input_cannot_pass_off_an_unrelated_answer(self):
        self.cli.write_text("print('unrelated answer')\n")
        spawn = subprocess.Popen

        def early_exit(*args, **kwargs):
            child = spawn(*args, **kwargs)
            if args[0][0] == sys.executable:
                child.wait(timeout=10)
            return child

        with patch.object(subprocess, "Popen", side_effect=early_exit):
            with self.assertRaisesRegex(ValueError, "before reading"):
                jobs.execute(self.store, self.proposal(), active)
        self.assertFalse(self.store.reports)

    def test_child_errors_controls_and_overflow(self):
        for code in ("raise RuntimeError('private error')", "print('abc\\x1b[0m')",
                     "print('a' * 100000)", "print('   ')"):
            self.cli.write_text(code)
            with self.subTest(code=code), self.assertRaises(ValueError) as caught:
                jobs.execute(self.store, self.proposal(), active)
            self.assertNotIn("private error", str(caught.exception))
            self.assertFalse(self.store.reports)


if __name__ == "__main__":
    unittest.main()
