"""Synthetic phone conversations that change from profile help to Mac status."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import assistant
import test_boundaries as fixtures


DISK = "Great. Whats going on with my computer right now? Looks like we are low on disk space"
WEATHER = "How is the weather in Denver?"


class MacConversation(unittest.TestCase):
    def setUp(self):
        self.phone = fixtures.ApprovalBoundaries()
        self.addCleanup(self.phone.doCleanups)
        self.phone.setUp()
        self.store = self.phone.store
        self.report = self.enterContext(patch.object(assistant.mac_status, "report",
                                                    return_value="36 GB free on the Mac."))
        self.route = self.enterContext(patch.object(assistant.brain, "route", return_value="Profile status."))
        self.read = self.enterContext(patch.object(assistant.brain, "reference_value", return_value="Use short sentences."))
        self.enterContext(patch.object(assistant.brain, "direct_revision", return_value="a" * 64))
        assistant.profile_policy.grant(self.store)

    def writing_topic(self):
        self.store.put("topic", dict(name="writing", phase="reply", mid=None))

    def ask(self, text):
        sent = self.phone.provider.send.call_count
        self.phone.send(text)
        self.assertEqual(self.phone.provider.send.call_count, sent + 1)
        self.route.assert_not_called()
        self.read.assert_not_called()
        self.phone.submit.assert_not_called()
        self.assertFalse(self.store.rows("review"))
        return self.phone.reply()

    def test_disk_question_after_writing_and_followups_use_fresh_reports(self):
        self.writing_topic()
        self.assertIn("36 GB free on the Mac.", self.ask(DISK))
        self.report.return_value = "Downloads use 15 GB."
        self.assertIn("Downloads use 15 GB.", self.ask("What is taking up all that space?"))
        self.report.return_value = "41 GB free on the Mac."
        self.assertIn("41 GB free on the Mac.", self.ask("And now?"))
        self.assertEqual(self.report.call_count, 3)
        self.phone.model.assert_not_called()
        self.assertFalse(self.store.rows("confirm"))

    def test_unrelated_model_denial_does_not_reopen_profile(self):
        self.writing_topic()
        self.phone.model.return_value = "I cannot access your computer."
        reply = self.ask(WEATHER)
        self.phone.model.assert_called_once()
        self.report.assert_not_called()
        self.assertNotRegex(reply, r"(?i)profile|writing style|reviewed (?:notes|entries)")
        self.assertNotIn(self.phone.model.return_value, reply)
        self.assertFalse(self.store.rows("confirm"))

    def test_subject_change_ends_disk_followups_and_preserves_pending_email(self):
        key = self.phone.draft()
        pending = self.store.rows("confirm")
        self.writing_topic()
        self.assertIn("36 GB free on the Mac.", self.ask(DISK))
        self.phone.model.assert_not_called()
        self.phone.model.return_value = "I don't have a current forecast."
        for text in (WEATHER, "And now?"):
            reply = self.ask(text)
            self.assertNotIn(key, reply)
            self.assertNotIn("36 GB", reply)
            self.assertEqual(self.store.rows("confirm"), pending)
        self.report.assert_called_once()

    def test_earlier_approval_is_never_the_answer_to_an_unrelated_question(self):
        key=self.phone.draft()
        self.phone.model.return_value="I cannot access your computer directly."
        for q in ("Ultra "+WEATHER,"I already asked you"):
            reply=self.ask(q)
            self.assertNotIn(key,reply)
            self.assertNotIn("Profile status",reply)
        self.assertIn(key,dict(self.store.rows("confirm")))

    def test_paste_does_not_call_the_diagnostic(self):
        self.writing_topic()
        self.ask("I have a question.\n"+DISK)
        self.report.assert_not_called()
        self.phone.model.assert_called_once()


if __name__ == "__main__":
    unittest.main()
