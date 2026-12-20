"""Check supervisor behavior with deterministic proposals and real files."""
import contextlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import ultra


class RepairTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(contextlib.chdir(self.enterContext(tempfile.TemporaryDirectory())))
        self.file = Path("interval.py")
        self.file.write_text("return end - start")
        self.source = self.file.read_text()
        self.fix = {"edits": [{"file": self.file.name, "old": self.source,
                               "new": "return max(0, end - start + 1)"}]}
        self.enterContext(patch.object(ultra, "running", return_value=contextlib.nullcontext(22222)))
        self.check = self.enterContext(patch.object(ultra, "run_check"))
        self.agent = self.enterContext(patch.object(ultra, "decide"))

    def run_task(self, attempts=3):
        return ultra.repair("Count closed interval", [self.file], ["run-tests"], "low", attempts)

    def test_success_requires_review_and_rerun(self):
        self.check.side_effect = [(False, "wrong count"), (True, "ok"), (True, "ok")]
        self.agent.side_effect = [self.fix, dict(passed=True, reason="Handles equal and reversed inputs")]
        self.assertEqual(self.run_task(), 0)
        self.assertEqual(self.check.call_count, 3)
        self.assertIs(self.agent.call_args_list[1].args[2], ultra.REVIEW)
        self.assertEqual(self.file.read_text(), self.fix["edits"][0]["new"])

    def test_failed_reverification_rolls_back(self):
        self.check.side_effect = [(False, "wrong"), (True, "ok"), (False, "flaky")]
        self.agent.side_effect = [self.fix, dict(passed=True, reason="Looks correct")]
        with self.assertRaisesRegex(RuntimeError, "limit"):
            self.run_task(1)
        self.assertEqual(self.file.read_text(), self.source)

    def test_reviewer_rejects_incomplete_fix(self):
        bad = {"edits": [{"file": self.file.name, "old": self.source, "new": "return end - start + 1"}]}
        self.fix["edits"][0]["old"] = bad["edits"][0]["new"]
        self.check.side_effect = [(False, "wrong"), (True, "ok"), (True, "ok"), (True, "ok")]
        self.agent.side_effect = [bad, dict(passed=False, reason="Reversed range still fails"), self.fix,
                                  dict(passed=True, reason="Reversed range is clamped")]
        self.assertEqual(self.run_task(), 0)
        self.assertIn("Reversed range", self.agent.call_args_list[2].args[-1]["feedback"])

    def test_only_authorized_file_and_unambiguous_patch(self):
        for edit in [dict(file="../private", old="a", new="b"), dict(file="x", old="a", new="b"),
                     dict(file="x", old="", new="b")]:
            with self.assertRaises(ValueError):
                ultra.apply_edits({"x": "aa"}, [edit])

    def test_concurrent_change_preserved(self):
        self.check.return_value = (False, "wrong")

        def other_writer(*args):
            self.file.write_text("external change")
            return self.fix
        self.agent.side_effect = other_writer
        with self.assertRaisesRegex(RuntimeError, "Concurrent change"):
            self.run_task()
        self.assertEqual(self.file.read_text(), "external change")

    def test_bad_check_fails_before_edit(self):
        for output in ["Check incomplete. No tests ran or some were skipped.",
                       "Check executable unavailable on the restricted PATH.", "Invalid command quoting."]:
            self.check.return_value = False, output
            with self.assertRaisesRegex(RuntimeError, "cannot verify"):
                self.run_task()
        self.agent.assert_not_called()

    def test_never_modify_tests_or_aliases(self):
        self.file = self.file.rename("test_interval.py")
        with self.assertRaisesRegex(ValueError, "cannot be automatic"):
            self.run_task()
        with self.assertRaisesRegex(ValueError, "distinct"):
            ultra.repair("task", [self.file, self.file], ["check"], "low", 1)
        self.check.assert_not_called()


if __name__ == "__main__":
    unittest.main()
