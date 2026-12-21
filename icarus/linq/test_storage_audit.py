"""Offline, synthetic metadata. No account, system volume or real worktree access."""
import os
from pathlib import Path
import plistlib
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import storage_audit as audit


def snapshot(hour, purgeable=True):
    return dict(SnapshotName=f"com.apple.TimeMachine.2025-02-10-{hour:02}2415.local",
                Purgeable=purgeable, SnapshotUUID="PrivateValue")


class StorageAudit(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.object(Path, "home", return_value=self.home))
        self.codex = self.home / ".codex/worktrees"
        self.claude = self.home / ".claude/worktrees"
        self.codex.mkdir(parents=True)
        (self.codex / "PrivateValue").mkdir()
        (self.codex / "second").mkdir()
        (self.codex / "ignore-file").touch()
        (self.codex / "ignore-link").symlink_to(self.home)
        self.raw = plistlib.dumps(dict(Snapshots=[
            snapshot(1), snapshot(2, False), dict(SnapshotName="com.apple.os.update-PrivateValue")]))
        self.size = {}
        self.run = self.enterContext(patch.object(subprocess, "run", side_effect=self.probe))

    def probe(self, args, **kw):
        self.assertEqual(kw["cwd"], "/")
        self.assertTrue(kw["check"])
        self.assertFalse(kw.get("shell"))
        self.assertEqual(kw["env"], {"LC_ALL": "C", "PATH": "/usr/bin:/bin"})
        self.assertEqual(kw["stdin"], subprocess.DEVNULL)
        self.assertEqual(kw["stderr"], subprocess.DEVNULL)
        self.assertEqual(kw["stdout"], subprocess.PIPE)
        self.assertGreater(kw["timeout"], 0)
        if args[0] == "/usr/sbin/diskutil":
            self.assertEqual(args, ("/usr/sbin/diskutil", "apfs", "listSnapshots", "/System/Volumes/Data", "-plist"))
            self.assertLessEqual(kw["timeout"], 5)
            result = self.raw
        else:
            self.assertEqual(args[:2], ("/usr/bin/du", "-skxP"))
            self.assertEqual(len(args), 3)
            path = Path(args[-1])
            self.assertIn(path, (self.codex, self.claude))
            self.assertLessEqual(kw["timeout"], 75)
            result = self.size.get(path, b"1048576\t" + os.fsencode(path) + b"\n")
        if isinstance(result, Exception):
            raise result
        return SimpleNamespace(stdout=result)

    def safe(self, text):
        self.assertLessEqual(len(text), 310)
        self.assertTrue(text.isprintable())
        self.assertNotIn("PrivateValue", text)
        self.assertNotIn("/", text)
        self.assertNotIn(str(self.home), text)
        return text

    def test_separate_scopes_and_combined_aggregates(self):
        data = audit.facts()
        self.assertEqual(data, dict(snapshots=dict(count=2, purgeable=1), worktrees={
            "Codex": dict(state="measured", folders=2, bytes=2**30),
            "Claude": dict(state="absent", folders=None, bytes=None)}))
        text = self.safe(audit.format_report(data))
        self.assertIn("2 local Time Machine snapshots", text)
        self.assertIn("1 marked purgeable", text)
        self.assertIn("Snapshot sizes unknown", text)
        self.assertIn("Codex 1.1 GB (2 folders)", text)
        self.assertIn("Claude absent", text)
        self.assertIn("Reclaimable space unknown", text)
        self.run.reset_mock()
        self.assertEqual(audit.facts("worktrees"), {"worktrees": data["worktrees"]})
        self.assertEqual(self.run.call_count, 1)
        self.run.reset_mock()
        self.assertEqual(audit.facts("snapshots"), {"snapshots": data["snapshots"]})
        self.assertEqual(self.run.call_count, 1)

    def test_unknown_snapshot_data_does_not_look_like_zero(self):
        for value in (b"PrivateValue", b"<plist>", b"", b"xx"*600000, None, PermissionError("PrivateValue"),
                      subprocess.TimeoutExpired("PrivateValue", 5), plistlib.dumps({}),
                      plistlib.dumps({"Snapshots": "bad"}), plistlib.dumps({"Snapshots": [0]}),
                      plistlib.dumps({"Snapshots": [snapshot(42)]}),
                      plistlib.dumps({"Snapshots": [snapshot(1), snapshot(1)]}),
                      plistlib.dumps({"Snapshots": [{"SnapshotName": "com.apple.TimeMachine.PrivateValue"}]})):
            self.raw = value
            self.assertIn("unavailable", self.safe(audit.report("snapshots")))
        self.raw = plistlib.dumps({"Snapshots":[]})
        self.assertIn("0 local Time Machine snapshots", self.safe(audit.report("snapshots")))
        self.raw = plistlib.dumps({"Snapshots":[snapshot(1, 1)]})
        answer = self.safe(audit.report("snapshots"))
        self.assertIn("1 local Time Machine snapshot", answer)
        self.assertNotIn("purgeable", answer)

    def test_partial_results_preserve_independent_measurements(self):
        self.claude.mkdir(parents=True)
        self.size[self.codex] = subprocess.TimeoutExpired("PrivateValue", 60)
        text = self.safe(audit.report())
        self.assertIn("Codex size timed out (2 folders)", text)
        self.assertIn("Claude 1.1 GB", text)
        self.assertIn("2 local Time Machine snapshots", text)
        self.size[self.codex] = subprocess.CalledProcessError(1, "PrivateValue", output=b"0\tPrivateValue\n")
        self.assertIn("size unavailable", self.safe(audit.report()))
        self.raw = OSError("PrivateValue")
        self.assertIn("Claude 1.1 GB", self.safe(audit.report()))

    def test_reject_incomplete_multiple_malformed_or_wrong_path_rows(self):
        path = os.fsencode(self.codex)
        for value in (b"0\tPrivateValue\n", b"42\t"+path, b"123\t"+path+b"\n0\t"+path+b"\n",
                      b"-1\t"+path+b"\n", b"9"*17+b"\t"+path+b"\n", b"\xff", b"x"*9000):
            self.size[self.codex] = value
            self.assertIn("size unavailable", self.safe(audit.report("worktrees")))

    def test_skip_linked_pools_and_parents(self):
        self.claude.parent.symlink_to(self.codex.parent)
        self.codex.rename(self.codex.parent / "other")
        self.codex.symlink_to(self.codex.parent / "other")
        with patch.object(os, "scandir", side_effect=AssertionError("Linked pool")):
            self.assertEqual(self.safe(audit.report("worktrees")).count("unavailable"), 2)
        self.run.assert_not_called()

    def test_shared_timeout_and_unreadable_counts(self):
        self.claude.mkdir(parents=True)
        with patch.object(audit.time, "monotonic", side_effect=(10, 11, 86)), \
                patch.object(os, "scandir", side_effect=PermissionError("PrivateValue")):
            answer = self.safe(audit.report("worktrees"))
        self.assertIn("Codex 1.1 GB", answer)
        self.assertIn("Claude size timed out", answer)
        self.assertNotIn("folders", answer)
        self.assertEqual(self.run.call_count, 1)

    def test_bounded_numerical_output_and_invalid_scope(self):
        for bad in ("all", os.fspath(self.codex), None, [], "snapshots\n"):
            self.assertRaises(ValueError, audit.report, bad)
        self.run.assert_not_called()
        for value in (1024*10**16, "PrivateValue"):
            row = dict(state="measured", bytes=value, folders=10000)
            self.safe(audit.format_report(dict(snapshots=dict(count=4096, purgeable=4096),
                                              worktrees={"Codex":row, "Claude":row})))
