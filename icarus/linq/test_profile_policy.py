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
            for count,text in enumerate((
                    "Give me two examples of how I’d say that a project is delayed until Tuesday.",
                    "Make the second one warmer. Keep it short.",
                    "Actually use the first one. Just add a quick thanks.",
                    "Why do you think that sounds like me?"), 1):
                self.phone.send(text)
                self.assertEqual(selected.call_count,count)
                seen,topic=selected.call_args.args
                self.assertEqual((seen.session,topic),(self.store.session,"writing"))
                self.assertIn("Use specific numbers.", self.phone.model.call_args.args[0])
                latest=self.store.rows("topic")[0][1]
                self.assertEqual((latest["name"],latest["phase"],latest["applied"]),("chat","reply","writing"))
            for text in ("How many days are there in April?", "Give me an example."):
                self.phone.send(text)
                self.assertNotIn("Use specific numbers.", self.phone.model.call_args.args[0])
                self.assertNotIn("applied",self.store.rows("topic")[0][1])
            self.assertEqual(selected.call_count,4)
            self.assertNotIn("Use specific numbers.",str(self.store.rows("turn")))
            self.assertNotIn("Use specific numbers.",str(self.store.rows("topic")))
            self.assertFalse(self.store.rows("confirm"))

    def test_example_and_revision_words_require_a_related_whole_request(self):
        self.setup_mode()
        self.store.put("topic", dict(name="writing",phase="reply",mid=None))
        with patch.object(policy.brain,"reference_value",return_value="Keep it brief.") as selected:
            for text in ("Give me an example of a lunar eclipse.",
                         "What does it mean if a computer runs out of storage?",
                         "Show me how a disk works.",
                         "How do I write a sorting algorithm?",
                         "Why is it warmer in summer?",
                         "Use the first one to explain gravity.",
                         "Give me an example. What time is it?",
                         "“Make the second one warmer.”",
                         "Don't give me an example."):
                with self.subTest(text=text):
                    self.assertIsNone(policy.reference(self.store,text))
            selected.assert_not_called()
            for text in ("Give me two examples for a Tuesday delay.", "Make the second one warmer.",
                         "Actually use the first one.", "Why does that sound like me?"):
                with self.subTest(text=text):
                    self.assertEqual(policy.reference(self.store,text)[1],"writing")

    def test_followup_needs_an_unbroken_chain_to_a_current_verified_reply(self):
        self.setup_mode()
        with patch.object(policy.brain,"reference_value",return_value="Keep it brief.") as selected:
            for intervening in (dict(name="chat",phase="reply"),
                                dict(name="chat",phase="reply",applied="work"),
                                dict(name="chat",phase="attempt",applied="writing"),
                                dict(name="calendar",phase="reply")):
                with self.subTest(intervening=intervening):
                    self.store.put("topic",dict(name="writing",phase="reply",mid=None))
                    self.store.put("topic",dict(intervening,mid=None))
                    self.store.put("topic",dict(name="chat",phase="reply",mid=None,applied="writing"))
                    self.assertIsNone(policy.reference(self.store,"Give me an example."))
            self.store.put("topic",dict(name="writing",phase="reply",mid=None))
            self.phone.now+=1700
            self.store.put("topic",dict(name="chat",phase="reply",mid=None,applied="writing"))
            self.phone.now+=101
            self.assertIsNone(policy.reference(self.store,"Make it shorter."))
            selected.assert_not_called()

    def test_only_general_clarifications_can_use_work_or_decision_context(self):
        self.setup_mode()
        with patch.object(policy.brain,"reference_value",return_value="Review first."):
            for name in ("work","decisions"):
                self.store.put("topic",dict(name=name,phase="reply",mid=None))
                self.assertIsNone(policy.reference(self.store,"Make the second one warmer."))
                self.assertEqual(policy.reference(self.store,"What does that mean?")[1],name)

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
