"""Offline count, time, scope and privacy checks for the Downloads summary."""
from contextlib import nullcontext, redirect_stderr, redirect_stdout
from io import StringIO
import os
from pathlib import Path
import stat
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import download_summary as summary


class DownloadSummary(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.object(Path, "home", return_value=self.home))
        self.dir = self.home / "Downloads"
        self.dir.mkdir(mode=0o700)
        self.now = 20000 * 86400 * 10**9
        self.enterContext(patch.object(summary.time, "time_ns", return_value=self.now))

    def read(self):
        output = StringIO()
        with redirect_stdout(output), redirect_stderr(output):
            text = summary.report()
        self.assertEqual(output.getvalue(), "")
        self.assertLess(len(text), 425)
        self.assertTrue(text.isprintable())
        for value in ("Canary", ".fixture", str(self.home), "/"):
            self.assertNotIn(value, text)
        return text

    def item(self, size=0, **changes):
        attrs = dict(st_dev=self.home.stat().st_dev, st_uid=os.getuid(), st_nlink=1,
                     st_mode=stat.S_IFREG, st_blocks=size//512, st_mtime_ns=self.now)
        entry = Mock(spec=["stat"])
        entry.stat.return_value = SimpleNamespace(**{**attrs, **changes})
        return entry

    def sample(self, *entries):
        with patch.object(os, "scandir", return_value=nullcontext(entries)):
            return self.read()

    def test_exact_size_threshold_old_recent_and_subthreshold(self):
        gb = summary._GB
        cutoff = self.now - summary._MONTH
        files = (self.item(gb, st_mtime_ns=cutoff), self.item(2*gb, st_mtime_ns=cutoff+1),
                 self.item(gb-512, st_mtime_ns=cutoff-1))
        result = self.sample(*files)
        self.assertIn("3 top-level files", result)
        self.assertIn("Estimated size is 4.0 GB", result)
        self.assertIn("2 files use 1 GB or more (3.0 GB total)", result)
        self.assertIn("1 of those was last modified at least 30 days ago (1.0 GB)", result)
        for item in files:
            item.stat.assert_called_once_with(follow_symlinks=False)

    def test_no_file_opens_links_subdirectories_or_child_names(self):
        (self.dir / "Canary.fixture").write_text("Canary")
        folder = self.dir / "FolderCanary"
        folder.mkdir()
        (folder / "child").touch()
        (self.dir / "LinkCanary").symlink_to(folder / "child")
        os.link(folder / "child", self.dir / "hardlink")
        os.mkfifo(self.dir / "pipe")
        real = os.open
        opened = []

        def traced(path, flags, **kwargs):
            self.assertTrue(flags & os.O_NOFOLLOW and flags & os.O_DIRECTORY)
            opened.append(path)
            return real(path, flags, **kwargs)

        with patch.object(os, "open", side_effect=traced), \
                patch.object(os, "read", side_effect=AssertionError("No file reads")), \
                patch("builtins.open", side_effect=AssertionError("No file reads")):
            result = self.read()
        self.assertIn("1 top-level file in Downloads", result)
        self.assertIn("None uses 1 GB", result)
        self.assertEqual(opened, [self.home, "Downloads"])

    def test_unchanged_empty_is_not_a_failure(self):
        result = self.read()
        self.assertIn("0 top-level files", result)
        self.assertNotIn("Partial", result)
        self.assertNotIn("30 days", result)

    def test_partial_unknown_file_state_and_date(self):
        denied = self.item()
        denied.stat.side_effect = PermissionError("Canary")
        good = self.item(summary._GB)
        for omitted in (denied, self.item(st_uid=os.getuid()+1), self.item(st_dev=-1),
                        self.item(st_blocks=-1), self.item(summary._GB, st_mtime_ns=self.now+1)):
            result = self.sample(good, omitted)
            self.assertIn("Partial estimate", result)
            self.assertIn("1 top-level file in Downloads", result)
            self.assertIn("modified within 30 days", result)
        self.assertEqual(self.sample(denied), summary._FAILED)

    def test_bounded_count_and_time(self):
        second = self.item()
        with patch.object(summary, "_LIMIT", 1):
            self.assertIn("Partial estimate", self.sample(self.item(), second))
        with patch.object(summary.time, "monotonic", side_effect=[0, 0, 4]):
            self.assertIn("Partial estimate", self.sample(self.item(), second))
        second.stat.assert_not_called()

    def test_unavailable_symlinked_and_shared_folder(self):
        with patch.object(os, "scandir", side_effect=PermissionError("Canary")):
            self.assertEqual(self.read(), summary._FAILED)
        self.dir.chmod(0o777)
        self.assertEqual(self.read(), summary._FAILED)
        self.dir.chmod(0o700)
        renamed = self.home / "Canary"
        self.dir.rename(renamed)
        self.assertEqual(self.read(), summary._FAILED)
        self.dir.symlink_to(renamed)
        self.assertEqual(self.read(), summary._FAILED)

    def test_permission_prompt_has_a_deadline_and_no_late_reply(self):
        import threading
        release=threading.Event()
        lock=threading.Lock()
        def delayed():
            release.wait(5)
            return "Late value"
        with patch.object(summary,"_INSPECTION",lock), patch.object(summary,"_WAIT_SECONDS",.05), \
             patch.object(summary,"report",side_effect=delayed) as read:
            try:
                self.assertEqual(summary.bounded_report(),summary._WAITING)
                self.assertEqual(summary.bounded_report(),summary._WAITING)
                self.assertEqual(read.call_count,1)
            finally:
                release.set()
                self.assertTrue(lock.acquire(timeout=3))
                lock.release()
        with patch.object(summary,"report",return_value="Fresh"):
            self.assertEqual(summary.bounded_report(),"Fresh")

    def test_changed_directory_fails_closed(self):
        def swap(fd):
            self.dir.rename(self.home / "Canary")
            self.dir.mkdir()
            return nullcontext([self.item()])

        with patch.object(os, "scandir", side_effect=swap):
            self.assertEqual(self.read(), summary._FAILED)


if __name__ == "__main__":
    unittest.main()
