"""Isolated routing and approval tests. No live folder opens or cache commands."""
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import sys
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import maintenance as m


class RequestTests(unittest.TestCase):
    def test_direct_requests(self):
        for request in ("free up disk space", "Can you free up some disk space on my Mac?",
                        "Please prune my uv cache.", "Icarus, clean up the uv cache please",
                        "Could you please free up space on this MacBook?"):
            with self.subTest(request=request):
                self.assertEqual(m.parse(request), ("uv_prune", ""))
        for request in ("move Music Sample (2).WAV from Downloads to Trash",
                        "Please move Music Sample (2).WAV from my Downloads folder to the Trash.",
                        "Hey Icarus, can you move Music Sample (2).WAV from Downloads to Trash?"):
            with self.subTest(request=request):
                self.assertEqual(m.parse(request), ("trash_one", "Music Sample (2).WAV"))

    def test_only_a_recent_storage_context_can_resolve_a_direct_followup(self):
        for request in ("Can you fix it?", "Please fix that", "fix this"):
            with self.subTest(request=request):
                self.assertIsNone(m.parse(request))
                self.assertIsNone(m.parse(request, storage="yes"))
                self.assertEqual(m.parse(request, storage=True), ("uv_prune", ""))

    def test_questions_quotes_assent_and_multiple_requests_are_not_commands(self):
        for text in (None, {}, "Can Icarus fix these actual problems?", "Go for it", "yes",
                     "APPLY", "don't free up disk space", "He said prune my uv cache",
                     "prune my uv cache and clear Trash", "I want to know how to free up disk space",
                     "prune my uv cache\n", "fix this then move report.pdf from Downloads to Trash",
                     "free up disk space" + " " * 301, "remove old worktrees", "clear all caches"):
            with self.subTest(request=text):
                self.assertIsNone(m.parse(text, storage=True))

    def test_filename_is_a_single_safe_basename(self):
        for name in ("../song.mp3", "/tmp/song.mp3", "one.zip and two.zip", "two  spaces.zip",
                     "latest.zip", "taxes.pdf", "secret.txt", "Music*.wav", ".env", "a\nb.mov",
                     "x;touch other.txt", "foo\u202epdf.txt", "file.zip ", "a" * 121 + ".mp4"):
            with self.subTest(name=name):
                self.assertIsNone(m.parse(f"move {name} from Downloads to Trash"))


class ApprovalTests(unittest.TestCase):
    def setUp(self):
        self.name = "Sample (1).mp3"
        self.spec = dict(name=self.name, ino=12, size=80)
        self.cache = dict(operation="uv-prune-v1", binding="test", layout="test")
        self.prepare = self.mock(m.download_trash, "propose", (self.spec.copy(), "Review move?"))
        self.move = self.mock(m.download_trash, "execute", "Moved one file.")
        self.check = self.mock(m.cache_service, "propose", (self.cache.copy(), "Review prune?"))
        self.prune = self.mock(m.cache_service, "execute", "uv finished pruning offline.")

    def mock(self, module, name, value):
        stub = patch.object(module, name, return_value=value)
        self.addCleanup(stub.stop)
        return stub.start()

    def test_strict_kinds_and_bound_arguments(self):
        for pair in (("trash_one", "../song.mp3"), ("uv_prune", "--force"), ("trash_one", ""),
                     ("unsupported", ""), ("uv_prune", None)):
            with self.subTest(pair=pair), self.assertRaises(ValueError):
                m.propose(*pair)
        self.prepare.assert_not_called()
        self.check.assert_not_called()
        self.assertEqual(m.execute("unsupported", self.spec, lambda: False), m._INVALID)
        self.move.assert_not_called()
        self.prune.assert_not_called()

    def test_preview_and_recheck(self):
        def active():
            return False
        self.assertEqual(m.propose("trash_one", self.name), (self.spec, "Review move?"))
        self.move.assert_not_called()
        self.assertEqual(m.execute("trash_one", self.spec, active), self.move.return_value)
        self.assertEqual(self.prepare.call_count, 2)
        self.move.assert_called_once_with(self.spec, active)
        self.assertEqual(m.propose("uv_prune", ""), (self.cache, "Review prune?"))
        self.prune.assert_not_called()
        self.assertEqual(m.execute("uv_prune", self.cache, active), self.prune.return_value)
        self.prune.assert_called_once_with(self.cache, active)

    def test_stale_target_and_bad_preview(self):
        for key, value in (("ino", 14), ("size", 81), ("name", "other.mp3")):
            self.prepare.return_value = ({**self.spec, key: value}, "Review?")
            self.assertEqual(m.execute("trash_one", self.spec, lambda: False), m._STALE)
        for text in ("", "x" * 351, "hidden\nnext"):
            self.prepare.return_value = (self.spec, text)
            with self.assertRaises(ValueError):
                m.propose("trash_one", self.name)
        self.move.assert_not_called()

    def test_cancel_before_and_after_preflight(self):
        for state in (None, True):
            for kind, spec in (("uv_prune", self.cache), ("trash_one", self.spec)):
                self.assertEqual(m.execute(kind, spec, lambda: state), m._CANCELLED)
        self.prepare.assert_not_called()
        checks = iter([False, True])
        self.assertEqual(m.execute("trash_one", self.spec, lambda: next(checks)), m._CANCELLED)
        self.prepare.assert_called_once_with(self.name)
        self.move.assert_not_called()
        self.prune.assert_not_called()

    def test_timeout_has_one_read_worker_and_no_late_move(self):
        started = threading.Event()
        release = threading.Event()
        def slow(name):
            started.set()
            release.wait(2)
            return self.spec, "Review move?"
        self.prepare.side_effect = slow
        with patch.object(m, "_WAIT_SECONDS", 0.05):
            try:
                self.assertEqual(m.execute("trash_one", self.spec, lambda: False), m._WAITING)
                self.assertTrue(started.wait(1))
                with self.assertRaisesRegex(ValueError, "folder access"):
                    m.propose("trash_one", self.name)
                self.prepare.assert_called_once_with(self.name)
            finally:
                release.set()
                self.assertTrue(m._CHECK.acquire(timeout=1))
                m._CHECK.release()
        self.prepare.side_effect = None
        self.assertEqual(m.propose("trash_one", self.name)[0], self.spec)
        self.move.assert_not_called()

    def test_no_raw_exceptions(self):
        self.prepare.side_effect = OSError("unsafe data")
        self.assertNotIn("unsafe data", m.execute("trash_one", self.spec, lambda: False))
        self.prune.side_effect = OSError("unsafe data")
        self.assertEqual(m.execute("uv_prune", self.cache, lambda: False), m._UNCERTAIN)
        self.prune.assert_called_once()

    def terminal(self, answer="APPLY", tty_in=True, tty_out=True, env=None, preview=False):
        stream = StringIO()
        with (patch.dict(m.os.environ, env or {}, clear=True),
              patch.object(m.sys, "stdin", StringIO()),
              redirect_stdout(stream),
              patch.object(m.sys.stdin, "isatty", return_value=tty_in),
              patch.object(m.sys.stdout, "isatty", return_value=tty_out),
              patch("builtins.input", return_value=answer) as prompt):
            code = m.interactive("uv_prune", "", preview_only=preview)
            return code, stream.getvalue(), prompt.call_count

    def test_human_terminal_only(self):
        for condition in (dict(tty_in=False), dict(tty_out=False), dict(env={"ICARUS_ACTIVE": "1"}),
                          dict(env={"ICARUS_ACTIVE": ""})):
            code, _, calls = self.terminal(**condition)
            self.assertEqual((code, calls), (1, 0))
        self.check.assert_not_called()
        self.prune.assert_not_called()

    def test_preview_cancel_expiration_and_exact_confirmation(self):
        self.assertEqual(self.terminal(preview=True), (0, "Review prune?\n", 0))
        for answer in ("", "apply", "yes", "APPLY ", "APPLY\n"):
            self.assertEqual(self.terminal(answer)[0], 1)
        with patch.object(m, "_TTL", 0):
            self.assertEqual(self.terminal()[0], 1)
        self.prune.assert_not_called()
        self.assertEqual(self.terminal(), (0, "Review prune?\nuv finished pruning offline.\n", 1))
        self.prune.assert_called_once()


if __name__ == "__main__":
    unittest.main()
