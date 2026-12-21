"""Signed synthetic phone events, in-memory approvals and fake local targets only."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import assistant
import maintenance
import test_boundaries as fixtures


NAME = "Sample Track Take2.WAV"
MOVE = f"Please move {NAME} from Downloads to Trash."
PRUNE = "Can you free up some disk space on my Mac?"
DISK = "How much disk space is left on my Mac?"


class MaintenancePhone(unittest.TestCase):
    def setUp(self):
        self.phone = fixtures.ApprovalBoundaries()
        self.addCleanup(self.phone.doCleanups)
        self.phone.setUp()
        self.store = self.phone.store
        self.report = self.enterContext(patch.object(
            assistant.mac_status, "report", return_value="42 GB free on the Mac."))
        self.cache = dict(operation="uv-prune-v1", binding="synthetic", layout="example")
        self.target = dict(name=NAME, ino=10, size=400)
        self.check = self.enterContext(patch.object(
            maintenance.cache_service, "propose", return_value=(self.cache, "Prune the uv cache offline?")))
        self.inspect = self.enterContext(patch.object(
            maintenance.download_trash, "propose", return_value=(self.target, f"Move {NAME} to Trash?")))
        self.prune = self.enterContext(patch.object(
            maintenance.cache_service, "execute", return_value="uv finished pruning offline."))
        self.move = self.enterContext(patch.object(
            maintenance.download_trash, "execute", return_value=f"Moved {NAME} to Trash."))

    def ask(self, text):
        before = self.phone.provider.send.call_count
        self.phone.send(text)
        self.assertEqual(self.phone.provider.send.call_count, before + 1)
        return self.phone.reply()

    def preview(self, text, kind, spec):
        reply = self.ask(text)
        (key, item), = self.store.rows("confirm")
        self.assertEqual((item["kind"], item["values"]), (kind, spec))
        self.assertIn(item["preview"], reply)
        self.assertIn("APPROVE " + key, reply)
        self.assertIn("DENY " + key, reply)
        self.assertEqual(self.store.rows("topic")[0][1]["name"], kind)
        self.move.assert_not_called()
        self.prune.assert_not_called()
        return key

    def test_preview_then_exact_approval_once(self):
        key = self.preview(PRUNE, "uv_prune", self.cache)
        self.check.assert_called_once_with()
        self.assertIn("APPROVE " + key, self.ask("yes"))
        self.prune.assert_not_called()
        self.assertEqual(self.ask("APPROVE " + key), self.prune.return_value)
        self.assertFalse(self.store.rows("confirm"))
        self.ask("APPROVE " + key)
        self.prune.assert_called_once()
        self.assertEqual(self.prune.call_args.args[0], self.cache)
        self.move.assert_not_called()
        self.report.assert_not_called()
        self.phone.model.assert_not_called()

    def test_filename_round_trip_and_receipt(self):
        self.assertFalse(assistant.worker.permitted(MOVE))
        key = self.preview(MOVE, "trash_one", self.target)
        self.inspect.assert_called_once_with(NAME)
        self.assertIn(NAME, self.phone.reply())
        self.assertNotIn(NAME, str(self.store.rows("topic")))
        self.phone.provider.receipt.return_value = "sent"
        self.ask("APPROVE " + key)
        self.move.assert_not_called()
        self.phone.provider.receipt.return_value = "delivered"
        self.assertEqual(self.ask("APPROVE " + key), self.move.return_value)
        self.assertEqual(self.inspect.call_count, 2)
        self.move.assert_called_once()
        self.assertEqual(self.move.call_args.args[0], self.target)
        self.assertFalse(self.store.rows("confirm"))
        self.phone.model.assert_not_called()

    def test_changed_file_consumes_approval_without_move(self):
        key = self.preview(MOVE, "trash_one", self.target)
        self.inspect.return_value = dict(self.target, ino=11), "Different file."
        self.assertIn("changed", self.ask("APPROVE " + key))
        self.assertFalse(self.store.rows("confirm"))
        self.move.assert_not_called()

    def test_approval_expires_and_cannot_resurrect_denial(self):
        key = self.preview(PRUNE, "uv_prune", self.cache)
        self.assertEqual(self.ask("DENY " + key), "Cancelled.")
        self.ask("APPROVE " + key)
        self.phone.now += 61
        key = self.preview(MOVE, "trash_one", self.target)
        self.phone.now += 301
        self.ask("APPROVE " + key)
        self.assertFalse(self.store.rows("confirm"))
        self.prune.assert_not_called()
        self.move.assert_not_called()

    def test_fix_it_requires_recent_storage_evidence(self):
        self.ask("Can you fix it?")
        self.check.assert_not_called()
        self.ask(DISK)
        self.phone.now += 901
        self.ask("Can you fix it?")
        self.check.assert_not_called()
        self.ask(DISK)
        self.preview("Can you fix it?", "uv_prune", self.cache)
        self.check.assert_called_once()

    def test_pasted_or_generated_requests_never_propose(self):
        self.phone.model.return_value = PRUNE
        self.ask("Help me come up with a question.")
        self.ask("free up\ndisk space")
        self.ask("I don't want you to free up disk space.")
        self.check.assert_not_called()
        self.inspect.assert_not_called()
        self.assertFalse(self.store.rows("confirm"))

    def test_secret_filter_precedes_filename_exception(self):
        for name in ("password.txt", "gift cards.csv", "verification code.zip", "../file.wav"):
            with self.subTest(name=name):
                self.assertFalse(assistant.allowed(MOVE.replace(NAME, name)))
        self.inspect.assert_not_called()

    def test_preflight_failures_do_not_create_pending_requests(self):
        self.check.side_effect = ValueError("sensitive details")
        self.inspect.side_effect = PermissionError("sensitive details")
        for prompt in (PRUNE, MOVE):
            self.assertNotIn("sensitive details", self.ask(prompt))
            self.assertFalse(self.store.rows("confirm"))
        self.prune.assert_not_called()
        self.move.assert_not_called()


if __name__ == "__main__":
    unittest.main()
