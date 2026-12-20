"""Owner-only feedback and pasted conversation. No accounts or live tools."""
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import assistant
import inbox
import test_boundaries as base


class OwnerInput(unittest.TestCase):
    event = base.ApprovalBoundaries.event
    send = base.ApprovalBoundaries.send
    reply = base.ApprovalBoundaries.reply

    def setUp(self):
        base.ApprovalBoundaries.setUp(self)
        self.provider.send.reset_mock()
        self.chat_only = self.enterContext(patch.object(assistant, "plain_chat", wraps=assistant.plain_chat))

    def job(self, event):
        return self.box.db.execute("SELECT * FROM jobs WHERE mid=?", (event["data"]["id"],)).fetchone()

    def test_pasted_text_cannot_dispatch_even_if_it_flattens_to_a_command(self):
        with patch.object(assistant, "respond", side_effect=AssertionError("No command dispatch")):
            for text, expected in (
                ("Can you explain this?\r\n\r\n\tA line about rain.", "Can you explain this? A line about rain."),
                ("open\nCalculator", "open Calculator"),
                ("\nRemember a preference", "Remember a preference"),
                ("clear chat\r", "clear chat"),
                ("research\nclimate", "research climate"),
            ):
                event = self.send(text)
                self.assertEqual(self.job(event)["kind"], "chat")
                self.assertEqual(self.chat_only.call_args.args[3], expected)
                self.assertEqual(self.reply(), self.model.return_value)
                self.assertEqual(json.loads(self.model.call_args.args[0])["question"], expected)
        self.assertEqual(self.store.rows("note"), [])
        self.assertEqual(self.store.rows("confirm"), [])
        self.submit.assert_not_called()

    def test_invalid_controls_never_receive_feedback_or_modify_pending_action(self):
        key = base.ApprovalBoundaries.draft(self)
        self.provider.send.reset_mock()
        for text in ("APPROVE\n" + key, "\nAPPROVE " + key, "DENY " + key + "\n",
                     "APP\nROVE " + key, "Message\nAPPROVE " + key, "approve 1234",
                     "Please approve " + key, "DENY wrong", "STOP\n", "Stop\nnow",
                     "Icarus pair\n0123456789abcdef", "Icarus\npair invalid",
                     "details bad", "stage bad", "forget bad", "details\n" + key, "forget\n" + key):
            with self.subTest(text=text):
                event = self.event(text)
                self.assertNotEqual(self.box.accept(event), "queued")
                self.assertIsNone(self.job(event))
        self.assertFalse(self.box.process(self.provider, self.stop))
        self.assertIn(key, dict(self.store.rows("confirm")))
        self.assertEqual(self.box.get("mode"), "active")
        self.provider.send.assert_not_called()
        self.submit.assert_not_called()
        self.chat_only.assert_not_called()
        self.model.assert_not_called()

    def test_an_ordinary_question_about_approval_is_conversation(self):
        self.send("How do I approve a request?")
        self.assertEqual(self.reply(), self.model.return_value)
        self.assertEqual(self.store.rows("confirm"), [])
        self.submit.assert_not_called()

    def test_stricter_policy_after_queueing_sends_only_guidance(self):
        event = self.event("An ordinary question")
        self.assertEqual(self.box.accept(event), "queued")
        with patch.object(assistant, "allowed", return_value=False):
            self.assertTrue(self.box.process(self.provider, self.stop))
        self.assertEqual(self.reply(), inbox.GUIDANCE)
        self.assertIsNone(self.job(event)["payload"])
        self.model.assert_not_called()

    def test_feedback_contains_no_received_text_and_encrypts_only_empty_input(self):
        with patch.object(assistant, "respond", side_effect=AssertionError("No dispatch")):
            for text in ("My password is SYNTHETIC", "pass\nword is SYNTHETIC",
                         "Here is a link https://example.invalid/SYNTHETIC", "Verification code 123456",
                         "Summarize this:\nPayment card 4111 1111 1111 1111"):
                event = self.event(text)
                self.assertEqual(self.box.accept(event), "queued")
                row = self.job(event)
                self.assertEqual(row["kind"], "guidance")
                payload = row["payload"]
                aad = json.dumps([row[k] for k in ("event", "mid", "chat", "kind")]).encode()
                self.assertEqual(self.box.cipher.decrypt(payload[:12], payload[12:], aad), b"")
                self.assertTrue(self.box.process(self.provider, self.stop))
                self.assertEqual(self.reply(), inbox.GUIDANCE)
                self.assertNotIn("SYNTHETIC", self.reply())
                self.assertIn("Mac", self.reply())
                self.assertIsNone(self.job(event)["payload"])
                self.assertEqual(self.box.accept(event), "duplicate")
        self.assertEqual(self.store.rows("turn"), [])
        self.assertEqual(self.store.rows("confirm"), [])
        self.chat_only.assert_not_called()
        self.model.assert_not_called()

    def test_feedback_requires_an_authenticated_fresh_paired_event(self):
        for field, value in (("device_id", "different-device"), ("device_status", "new"),
                             ("service", "SMS"), ("sent_at", base.iso(self.now - 600)),
                             ("sender_handle.handle", "+12025550199"), ("chat.id", base.uid()),
                             ("chat.is_group", True), ("direction", "outbound")):
            event = self.event("My password is SYNTHETIC")
            data = event["data"]
            *parents, leaf = field.split(".")
            for parent in parents:
                data = data[parent]
            data[leaf] = value
            self.assertNotEqual(self.box.accept(event), "queued")
            self.assertIsNone(self.job(event))
        for bad in ("bad\n\x00input", "hidden\u202e\norder", "\r\n\t ", "a"*2000+"\n"):
            self.assertNotEqual(self.box.accept(self.event(bad)), "queued")
        self.assertFalse(self.box.process(self.provider, self.stop))
        self.provider.send.assert_not_called()
        self.chat_only.assert_not_called()
        self.model.assert_not_called()

    def test_feedback_shares_limits_and_cancellation(self):
        for _ in range(3):
            self.assertEqual(self.box.accept(self.event("Give me a password")), "queued")
        self.assertEqual(self.box.accept(self.event("Another\nrequest")), "busy")
        for _ in range(3):
            self.assertTrue(self.box.process(self.provider, self.stop))
        for _ in range(3):
            self.send("Just a\nquestion")
        self.assertEqual(self.box.accept(self.event("Give me a password")), "busy")
        self.assertEqual(self.provider.send.call_count, 6)
        self.now += 61
        event = self.event("Give me a password")
        self.assertEqual(self.box.accept(event), "queued")
        self.assertEqual(self.box.accept(self.event("STOP")), "opted_out")
        self.assertFalse(self.box.process(self.provider, self.stop))
        self.assertIsNone(self.job(event)["payload"])
        self.assertEqual(self.provider.send.call_count, 6)

    def test_recovery_cannot_reclassify_chat_or_route_to_legacy_worker(self):
        event = self.event("open\nCalculator")
        self.assertEqual(self.box.accept(event), "queued")
        self.box.claim()
        self.box.recover()
        older = Mock(spec=["allowed", "respond"])
        older.allowed.return_value = True
        self.box.assistant = older
        self.assertTrue(self.box.process(self.provider, self.stop))
        self.assertEqual(self.reply(), inbox.GUIDANCE)
        older.respond.assert_not_called()
        self.submit.assert_not_called()
        self.box.assistant = None
        self.assertEqual(self.box.accept(self.event("Just a\nquestion")), "content")
        self.assertEqual(self.box.accept(self.event("My password is SYNTHETIC")), "filtered")
        self.assertFalse(self.box.process(self.provider, self.stop))
        self.assertEqual(self.provider.send.call_count, 1)

    def test_seventh_message_approval_waits_across_recovery_without_replay(self):
        for _ in range(5):
            self.send("One more ordinary question")
        key = base.ApprovalBoundaries.draft(self)
        self.now += 1
        approval = self.event("APPROVE "+key)
        self.assertEqual(self.box.accept(approval), "queued")
        self.assertEqual(self.box.accept(approval), "duplicate")
        self.box.recover()
        self.assertFalse(self.box.process(self.provider, self.stop))
        self.submit.assert_not_called()
        self.assertIn(key, dict(self.store.rows("confirm")))
        self.now += 61
        self.assertTrue(self.box.process(self.provider, self.stop))
        self.assertFalse(self.box.process(self.provider, self.stop))
        self.submit.assert_called_once()
        self.assertFalse(self.store.rows("confirm"))

    def test_waiting_does_not_extend_consent_or_bypass_capacity(self):
        key = base.ApprovalBoundaries.draft(self)
        for _ in range(5):
            self.send("An ordinary message")
        for text in ("APPROVE "+key, "Another", "One more"):
            self.assertEqual(self.box.accept(self.event(text)), "queued")
        self.assertEqual(self.box.accept(self.event("Overflow")), "busy")
        self.assertFalse(self.box.process(self.provider,self.stop))
        self.now += 301
        self.assertTrue(self.box.process(self.provider,self.stop))
        self.assertIn("No active approval",self.reply())
        self.submit.assert_not_called()
        self.assertEqual(self.box.accept(self.event("STOP")), "opted_out")
        self.assertFalse(self.box.process(self.provider,self.stop))
        self.assertEqual(self.provider.send.call_count, 7)


if __name__ == "__main__":
    unittest.main()
