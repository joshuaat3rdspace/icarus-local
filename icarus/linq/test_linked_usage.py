"""Synthetic worktree metadata, temporary directories, no real git or du."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import linked_usage as usage


class LinkedUsage(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.object(Path, "home", return_value=self.home))
        self.github = self.home / "Developer/GitHub"
        self.authority = self.github / "fixture/.git/worktrees"
        self.authority.mkdir(parents=True)
        self.run = self.enterContext(patch.object(subprocess, "run", side_effect=self.du))

    def link(self, relative, key="record"):
        path = self.home / relative
        path.mkdir(parents=True, exist_ok=True)
        record = self.authority / key
        record.mkdir()
        (record / "gitdir").write_text(str(path / ".git") + "\n")
        (path / ".git").write_text("gitdir: " + str(record) + "\n")
        return path, record

    def du(self, cmd, **kwargs):
        self.assertEqual(cmd[:2], ["/usr/bin/du", "-skxP"])
        self.assertEqual(kwargs["cwd"], "/")
        self.assertEqual(kwargs["env"], {"PATH": "/usr/bin:/bin", "LC_ALL": "C"})
        self.assertTrue(kwargs["check"])
        self.assertTrue(0 < kwargs["timeout"] <= 12)
        self.assertIs(kwargs["stdin"], subprocess.DEVNULL)
        self.assertIs(kwargs["stderr"], subprocess.DEVNULL)
        self.assertFalse(kwargs.get("shell"))
        return SimpleNamespace(stdout=b"".join(b"32\t"+os.fsencode(p)+b"\n" for p in cmd[2:]))

    def test_three_roots_owner_verification_nesting_and_pool_exclusion(self):
        first, _ = self.link("Data/a project/outer")
        self.link("Data/a project/outer/child", "nested")
        second, _ = self.link("Developer/GitHub/fixture/.claude/worktrees/one", "local")
        third, _ = self.link(".gemini/antigravity/fixture/child", "extra")
        fourth, _ = self.link("Developer/GitHub/sibling", "sibling")
        self.link(".codex/worktrees/fixture/unit", "codex")
        self.link(".claude/worktrees/fixture/unit", "claude")
        self.assertEqual(usage.facts(), dict(count=4, bytes=4*32*1024, partial=False, dated=0, older=0))
        self.run.assert_called_once()
        self.assertCountEqual(self.run.call_args.args[0][2:], list(map(str, (first, second, third, fourth))))

    def test_empty_is_distinct_from_unavailable(self):
        self.assertEqual(usage.facts(), dict(count=0, bytes=0, partial=False, dated=0, older=0))
        with patch.object(os, "getuid", return_value=os.getuid()+1):
            self.assertEqual(usage.facts(), dict(count=None, bytes=None, partial=True, dated=0, older=0))
        self.run.assert_not_called()

    def test_reject_outside_root_dot_paths_and_traversal(self):
        for n, relative in enumerate(("Documents/other", "Data/secrets/item", "Data/.ssh/item",
                                      "Data/bad/.git/config", ".gemini/temp", "Data")):
            self.link(relative, str(n))
        path, record = self.link("Data/group/tree", "traversal")
        (record / "gitdir").write_text(str(path / "../tree/.git") + "\n")
        self.assertEqual(usage.facts(), dict(count=0, bytes=None, partial=True, dated=0, older=0))
        self.run.assert_not_called()

    def test_gitdir_must_be_exact_regular_bounded_and_reciprocal(self):
        path, record = self.link("Data/scope/linked")
        for raw in (b"", b"gitdir: ../target\n", b"x" * 4097, b"\xff", b"other", b"gitdir: " +
                    os.fsencode(record) + b"\nsecond line", b"gitdir: " + os.fsencode(record) + b"\x00"):
            (path / ".git").write_bytes(raw)
            self.assertTrue(usage.facts()["partial"])
        (path / ".git").write_text("gitdir: " + str(record))
        os.link(path / ".git", path / "other")
        self.assertTrue(usage.facts()["partial"])
        (path / ".git").unlink()
        os.mkfifo(path / ".git")
        self.assertTrue(usage.facts()["partial"])
        self.run.assert_not_called()

    def test_untrusted_directories_and_symlinks_never_scanned(self):
        path, record = self.link("Data/tree")
        for item in (path, path.parent, record, record / "gitdir", path / ".git"):
            renamed = item.with_name("elsewhere")
            item.rename(renamed)
            item.symlink_to(renamed)
            self.assertEqual(usage.facts()["count"], 0)
            item.unlink()
            renamed.rename(item)
        path.chmod(0o777)
        self.assertTrue(usage.facts()["partial"])
        self.run.assert_not_called()

    def test_missing_failed_invalid_and_renamed_batches_are_unknown(self):
        path, _ = self.link("Data/private-canary")
        out = StringIO()
        with redirect_stdout(out), redirect_stderr(out):
            for case in (b"", b"0\twrong\n", b"-1\twrong\n", b"0\twrong\n0\twrong\n",
                         subprocess.CalledProcessError(1, "canary"), subprocess.TimeoutExpired("canary", 1)):
                self.run.side_effect = case if isinstance(case, Exception) else [SimpleNamespace(stdout=case)]
                self.assertEqual(usage.facts(), dict(count=1, bytes=None, partial=True, dated=0, older=0))

            def swap(cmd, **kwargs):
                path.rename(path.with_name("renamed"))
                return self.du(cmd, **kwargs)

            self.run.side_effect = swap
            self.assertEqual(usage.facts(), dict(count=1, bytes=None, partial=True, dated=0, older=0))
        self.assertEqual(out.getvalue(), "")

    def test_partial_sum_excludes_timed_out_batch(self):
        self.link("Data/ok", "ok")
        self.link("Data/slow", "slow")

        def probe(cmd, **kwargs):
            if Path(cmd[-1]).name == "slow":
                raise subprocess.TimeoutExpired("canary", 1)
            return self.du(cmd, **kwargs)

        self.run.side_effect = probe
        with patch.object(usage, "_BATCH", 1):
            self.assertEqual(usage.facts(), dict(count=2, bytes=32*1024, partial=True, dated=0, older=0))

    def test_reflog_samples_only_stat_verified_outer_dates(self):
        day = 86400 * 10**9
        now = 20000 * day
        cutoff = now - 30 * day
        for key, stamp in (("outer", cutoff), ("outer/nested", cutoff-day), ("new", cutoff+1),
                           ("old", cutoff-1), ("future", now+day), ("missing", None)):
            _, record = self.link("Data/" + key, key.replace("/", "-"))
            if stamp is not None:
                head = record / "logs/HEAD"
                head.parent.mkdir()
                head.write_bytes(b"fixture")
                os.utime(head, ns=(stamp, stamp))
        real_open = os.open

        def only_metadata_files(name, flags, **kwargs):
            if not flags & os.O_DIRECTORY:
                self.assertIn(name, ("gitdir", ".git"))
            return real_open(name, flags, **kwargs)

        with patch.object(usage.time, "time_ns", return_value=now), \
                patch.object(os, "open", side_effect=only_metadata_files):
            self.assertEqual(usage.facts(), dict(count=5, bytes=5*32*1024, partial=False, dated=3, older=2))

    def test_untrusted_reflogs_do_not_affect_measurement(self):
        for key in ("link", "directory", "hardlink", "unsafe", "pipe"):
            _, record = self.link("Data/" + key, key)
            head = record / "logs/HEAD"
            head.parent.mkdir()
            if key == "link":
                head.symlink_to(record / "gitdir")
            elif key == "hardlink":
                (record / "target").touch()
                os.link(record / "target", head)
            elif key == "pipe":
                os.mkfifo(head)
            elif key == "unsafe":
                head.touch()
                head.chmod(0o666)
            else:
                head.touch()
                head.parent.rename(record / "elsewhere")
                head.parent.symlink_to(record / "elsewhere")
        self.assertEqual(usage.facts(), dict(count=5, bytes=5*32*1024, partial=False, dated=0, older=0))

    def test_deadline_prevents_starting_a_late_batch(self):
        self.link("Data/late")
        with patch.object(usage.time, "monotonic", side_effect=[10, 100]):
            self.assertEqual(usage.facts(), dict(count=0, bytes=None, partial=True, dated=0, older=0))
        self.run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
