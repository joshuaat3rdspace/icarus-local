"""Local setup and lifetime tests using a synthetic pairing and profile digest."""
import io
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import profile_policy as policy
import review
import test_boundaries as fixtures


class ProfileConsent(unittest.TestCase):
    def setUp(self):
        self.phone = fixtures.ApprovalBoundaries()
        self.addCleanup(self.phone.doCleanups)
        self.phone.setUp()
        self.store = self.phone.store
        self.revision = self.enterContext(patch.object(policy.brain, "direct_revision", return_value="a"*64))
        self.auth = self.enterContext(patch.object(review, "authenticate"))
        self.choice = self.enterContext(patch("builtins.input", return_value="DIRECT"))
        self.enterContext(patch("builtins.print"))
        self.enterContext(patch.object(sys, "stdin", Mock(isatty=Mock(return_value=True))))
        self.enterContext(patch.object(sys, "stdout", Mock(isatty=Mock(return_value=True))))

    def setup_mode(self, mode="profile-direct"):
        review.local(mode, [], self.phone.box)

    def test_off_until_confirmed_locally_and_revocable(self):
        self.assertFalse(policy.enabled(self.store))
        self.choice.return_value = "yes"
        self.setup_mode()
        self.auth.assert_not_called()
        self.assertFalse(policy.enabled(self.store))
        self.choice.return_value = "DIRECT"
        self.auth.return_value = False
        self.assertRaises(ValueError, self.setup_mode)
        self.assertFalse(policy.enabled(self.store))
        self.auth.return_value = None
        self.setup_mode()
        self.assertTrue(policy.enabled(self.store))
        self.assertEqual(len(self.store.rows(policy.KIND)), 1)
        self.setup_mode("profile-confirm")
        self.assertFalse(policy.enabled(self.store))
        self.assertEqual(self.auth.call_count, 3)

    def test_noninteractive_setup_and_phone_text_cannot_grant(self):
        with patch.object(sys, "stdin", io.StringIO()):
            self.assertRaises(ValueError, self.setup_mode)
        self.phone.send("profile-direct")
        self.phone.send("DIRECT")
        self.assertFalse(policy.enabled(self.store))
        self.auth.assert_not_called()
        self.assertFalse(self.store.rows("confirm"))

    def test_revision_change_during_review_or_after_grant(self):
        self.revision.side_effect = ["a"*64, "b"*64]
        self.assertRaises(ValueError, self.setup_mode)
        self.assertFalse(policy.enabled(self.store))
        self.revision.side_effect = None
        self.setup_mode()
        self.revision.return_value = "c"*64
        self.assertFalse(policy.enabled(self.store))
        self.assertRaises(ValueError, policy.answer, self.store, {"mid":fixtures.uid()}, "work", "Sample.")
        self.assertFalse(self.store.rows("topic"))

    def test_stop_clears_consent_and_old_session_cannot_use_it(self):
        self.setup_mode()
        self.assertTrue(policy.enabled(self.store))
        self.assertEqual(self.phone.box.accept(self.phone.event("STOP")), "opted_out")
        self.assertFalse(policy.enabled(self.store))
        self.assertEqual(self.phone.box.db.execute(
            "SELECT COUNT(*) FROM phone WHERE kind=?", (policy.KIND,)).fetchone()[0], 0)

    def test_profile_choice_cannot_approve_other_actions(self):
        self.setup_mode()
        key = self.phone.draft()
        self.phone.send("Yes")
        self.assertIn("APPROVE " + key, self.phone.reply())
        self.assertIn(key, dict(self.store.rows("confirm")))
        self.phone.submit.assert_not_called()

    def test_style_applies_to_draft_revisions_and_explanations_without_other_topics(self):
        self.setup_mode()
        self.store.put("topic", dict(name="writing",phase="reply",mid=None))
        with patch.object(policy.brain,"reference_value",return_value="Use specific numbers.") as selected:
            for text in ("Give me two examples for a Tuesday delay.", "Make the second one warmer.",
                         "Actually use the first one.", "Why does that sound like me?"):
                self.phone.send(text)
                seen,topic=selected.call_args.args
                self.assertEqual((seen.session,topic),(self.store.session,"writing"))
                self.assertIn("Use specific numbers.", self.phone.model.call_args.args[0])
            self.phone.send("How many days are there in April?")
            self.assertNotIn("Use specific numbers.", self.phone.model.call_args.args[0])
            self.assertEqual(selected.call_count,4)
            self.assertNotIn("Use specific numbers.",str(self.store.rows("turn")))
            self.assertFalse(self.store.rows("confirm"))

    def test_one_time_approvals_and_pasted_requests_do_not_add_profile_context(self):
        self.store.put("topic", dict(name="writing",phase="attempt",mid=None))
        self.setup_mode()
        with patch.object(policy.brain,"reference_value",side_effect=AssertionError("unexpected read")):
            self.phone.send("Give me an example")
            self.store.put("topic", dict(name="writing",phase="reply",mid=None))
            self.phone.send("Give me an example\nof a useful update.")
            self.setup_mode("profile-confirm")
            self.phone.send("Give me an example")
            self.assertEqual(self.phone.model.call_count,3)

    def test_revocation_during_generation_withholds_draft(self):
        self.setup_mode()
        self.store.put("topic", dict(name="writing",phase="reply",mid=None))
        def revoke(*args,**kwargs):
            self.store.delete(policy.KIND)
            return "Withheld draft."
        self.phone.model.side_effect=revoke
        with patch.object(policy.brain,"reference_value",return_value="Keep it simple."):
            self.phone.send("Give me an example.")
        self.assertIn("profile changed",self.phone.reply())
        self.assertFalse(self.store.rows("turn"))
