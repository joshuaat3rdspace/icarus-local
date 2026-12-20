"""Paired in-memory chat with synthetic authentication, caller and model."""
import io
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import assistant
import conversation
import review
import test_boundaries as base
import thread_chat


class Terminal(io.StringIO):
    def isatty(self):
        return True


class ThreadChat(unittest.TestCase):
    event = base.ApprovalBoundaries.event
    send = base.ApprovalBoundaries.send
    reply = base.ApprovalBoundaries.reply

    def setUp(self):
        base.ApprovalBoundaries.setUp(self)
        self.provider.reset_mock()
        self.auth = Mock(return_value=None)
        self.terminal = Terminal()
        self.enterContext(patch.object(sys, "stdin", Terminal()))
        self.enterContext(patch.object(sys, "stdout", self.terminal))

    def interact(self, *lines):
        with patch("builtins.input", side_effect=lines), \
             patch.object(assistant, "respond", side_effect=AssertionError("No dispatch")), \
             patch.object(assistant, "_dispatch", side_effect=AssertionError("No actions")):
            thread_chat.run(self.store, self.auth)
        self.assertEqual(self.provider.mock_calls, [])
        self.submit.assert_not_called()
        return self.terminal.getvalue()

    def test_tty_and_authentication_before_access(self):
        for channel in ("stdin", "stdout"):
            with patch.object(sys, channel, io.StringIO()):
                self.assertRaises(ValueError, thread_chat.run, self.store, self.auth)
        self.auth.assert_not_called()
        self.auth.side_effect = ValueError("Synthetic decline")
        with patch.object(self.store, "rows", side_effect=AssertionError("No history")):
            self.assertRaises(ValueError, self.interact, "/last")
        self.auth.assert_called_once_with()
        self.model.assert_not_called()

    def test_launch_does_not_replay_history(self):
        self.store.put("turn", dict(user="Synthetic prior question", assistant="Previous answer"))
        out = self.interact("/help", "/exit")
        self.assertIn("encrypted chat", out)
        self.assertIn("/last", out)
        self.assertNotIn("Previous answer", out)
        self.assertNotIn("Synthetic prior question", out)
        self.auth.assert_called_once_with()
        self.model.assert_not_called()

    def test_owner_entrypoint_authenticates_once_with_no_dispatch(self):
        with patch.object(review, "authenticate", self.auth), \
             patch("builtins.input", side_effect=["Tell me about rain.", "Explain more.", "/exit"]), \
             patch.object(assistant, "_dispatch", side_effect=AssertionError("No commands")):
            review.local("thread", [], self.box)
        self.auth.assert_called_once_with()
        self.assertEqual(len(conversation.history(self.store)), 2)
        self.assertEqual(self.provider.mock_calls, [])
        self.assertRaises(ValueError, review.local, "thread", ["unexpected"], self.box)

    def test_model_contradiction_does_not_start_profile_inspection(self):
        self.model.return_value = "I cannot access your files."
        with patch.object(assistant.brain, "route", side_effect=AssertionError("No profile inspection")):
            self.interact("Could you explain again?", "/exit")
        self.assertEqual(self.store.rows("turn"), [])

    def test_storage_after_profile_uses_live_local_measurement_without_messaging(self):
        self.store.put("topic",dict(name="writing",phase="reply",mid=None))
        with patch.object(assistant.mac_status,"report",side_effect=["Disk A", "Folders B", "Disk C"]) as probe:
            out=self.interact("Great. Whats going on with my computer right now? Looks like we are low on disk space",
                              "What's taking up space?", "And now?", "/exit")
        for answer in ("Disk A","Folders B","Disk C"):
            self.assertIn(answer,out)
        self.assertEqual([c.args[0] for c in probe.call_args_list],["disk","sizes","disk"])
        self.assertFalse(self.store.rows("turn"))
        self.assertFalse(self.store.rows("confirm"))
        self.model.assert_not_called()

    def test_local_profile_requires_explicit_read_and_fresh_auth_and_stays_local(self):
        key = self.store.put("confirm", dict(mid=base.uid(), kind="brain", values={}, preview="Phone only"))
        with patch.object(assistant.brain, "local_request", return_value={"topic":"writing"}) as prepare, \
             patch.object(assistant.brain, "execute", return_value="Local profile entry.") as read:
            out = self.interact("What is my writing style?", "yes", "What is my writing style?",
                                "READ", "/last", "/exit")
        self.assertEqual(self.auth.call_count, 2)
        self.assertEqual(prepare.call_count, 2)
        read.assert_called_once()
        self.assertEqual(out.count("Local profile entry."), 1)
        self.assertIn("Cancelled.", out)
        self.assertNotIn(key, out)
        self.assertIn(key, dict(self.store.rows("confirm")))
        self.assertFalse(self.store.rows("turn"))
        self.model.assert_not_called()

    def test_profile_followup_checks_availability_and_honors_denied_local_auth(self):
        self.auth.side_effect = [None, False]
        with patch.object(assistant.brain, "intent", side_effect=["status", None, None]), \
             patch.object(assistant.brain, "route", return_value="Yes. Available."), \
             patch.object(assistant.brain, "local_request", return_value={}) as prepare, \
             patch.object(assistant.brain, "execute") as read:
            out = self.interact("Is it connected?", "I already asked you", "What does it say about my tone?",
                                "READ", "/exit")
        self.assertIn("Yes. Available.", out)
        self.assertIn("Cancelled.", out)
        prepare.assert_called_once_with(self.store, "writing")
        self.assertFalse(self.store.rows("confirm"))
        read.assert_not_called()
        self.model.assert_not_called()

    def test_continuity_both_directions_without_automatic_messages(self):
        self.store.put("note", "Prefer brief answers")
        self.store.put("topic", dict(name="calendar", phase="reply", mid=None))
        self.store.put("report", dict(kind="mail", body="Private synthetic report"))
        self.model.return_value = "The first option is blue."
        self.send("Which option is blue?")
        self.provider.reset_mock()
        self.model.return_value = "The other one is green."
        out = self.interact("What about the other one?", "/exit")
        self.auth.assert_called_once_with()
        payload = json.loads(self.model.call_args.args[0])
        self.assertIn("Prefer brief answers", payload["preferences"])
        self.assertEqual(payload["conversation"][-1]["assistant"], "The first option is blue.")
        self.assertIn("calendar", " ".join(payload["activity"]))
        self.assertTrue(self.model.call_args.kwargs["dialog"])
        self.assertNotIn("Private synthetic report", str(payload) + out)
        self.assertIn("The other one is green.", out)
        self.assertIsNone(self.store.rows("turn")[0][1]["mid"])
        self.assertEqual(self.store.rows("topic")[0][1], dict(name="chat", phase="reply", mid=None))
        self.send("Which two colors did we discuss?")
        self.assertIn("The other one is green.", self.model.call_args.args[0])
        self.assertEqual(self.provider.send.call_count, 1)

    def test_last_is_bounded_and_omits_failed_sensitive_and_stale_content(self):
        for index in range(3):
            self.store.put("turn", dict(user=f"Topic {index}", assistant=f"Answer {index}"))
        self.store.put("turn", dict(user="Stale question", assistant="I cannot access your profile."))
        self.store.put("turn", dict(user="Unsent question", assistant="Unsent reply", mid=base.uid()))
        self.store.put("turn", dict(user="Private detail", assistant="abcdef1234"))
        self.store.put("note", "Private preference")
        self.store.put("page", "Private page")
        out = self.interact("/last", "/last 2", "/last 3", "/last 4", "/exit")
        self.assertEqual([out.count(f"Answer {i}") for i in range(3)], [1, 2, 3])
        for marker in ("Unsent", "Stale", "Private", "abcdef1234"):
            self.assertNotIn(marker, out)
        self.assertEqual(len(self.store.rows("turn")), 6)
        self.model.assert_not_called()

    def test_control_text_secrets_and_pasted_commands_do_not_execute(self):
        key = self.store.put("confirm", dict(mid=base.uid(), kind="mail", values={}, preview="Example"))
        out = self.interact("APPROVE " + key, "DENY " + key, key, "STOP", "git status", "/last\n/exit",
                            "My password is SYNTHETIC", "https://example.invalid", "sudo whoami", "/exit")
        self.assertNotIn(key, out)
        self.assertNotIn("SYNTHETIC", out)
        self.assertEqual(self.box.get("mode"), "active")
        self.assertIn(key, dict(self.store.rows("confirm")))
        self.assertEqual(self.store.rows("turn"), [])
        self.model.assert_not_called()

    def test_private_phone_page_and_pending_item_are_never_replayed(self):
        self.store.put("page", "Private pending phone page")
        key = self.store.put("confirm", dict(mid=base.uid(), kind="mail", values={}, preview="Mail preview"))
        self.model.return_value = "A sentence. " * 54 + "Last words."
        out = self.interact("/more", "Write a story.", "/more", "/more", "/exit")
        self.assertEqual(out.count("Last words."), 1)
        self.assertEqual(out.count("No more of this window"), 2)
        self.assertEqual(self.store.rows("page")[0][1], "Private pending phone page")
        for marker in ("Private pending phone page", "Mail preview", key):
            self.assertNotIn(marker, out + self.model.call_args.args[0])
        self.assertIn(key, dict(self.store.rows("confirm")))
        self.model.assert_called_once()

    def test_unsafe_continuation_is_not_shared_even_as_a_partial_turn(self):
        self.model.return_value = "A sentence. " * 54 + "abcdeabcde"
        out = self.interact("Write a story.", "/more", "/last", "/exit")
        self.assertNotIn("A sentence.", out)
        self.assertNotIn("abcdeabcde", out)
        self.assertEqual(self.store.rows("turn"), [])
        self.assertEqual(self.store.rows("page"), [])

    def test_expired_turn_cannot_supply_more(self):
        self.model.return_value = "A sentence. " * 54 + "Hidden tail."
        def lines():
            yield "Write a story."
            self.now += 86401
            yield "/more"
            yield "/exit"
        with patch("builtins.input", side_effect=lines()):
            thread_chat.run(self.store, self.auth)
        self.assertNotIn("Hidden tail.", self.terminal.getvalue())
        self.assertEqual(conversation.history(self.store), [])
        self.assertEqual(self.provider.mock_calls, [])

    def test_pairing_change_during_generation_discards_reply(self):
        def changed(*args, **kwargs):
            self.box.pause()
            self.assertTrue(kwargs["cancelled"]())
            return "Do not show this answer."
        self.model.side_effect = changed
        out = self.interact("What is green?")
        self.assertNotIn("Do not show", out)
        self.assertIn("Chat closed", out)
        self.assertEqual(self.box.db.execute("SELECT count(*) FROM phone").fetchone()[0], 0)

    def test_failed_generation_does_not_retry_or_echo_diagnostics(self):
        self.model.side_effect = RuntimeError("Synthetic diagnostic")
        out = self.interact("What is green?", EOFError())
        self.assertNotIn("Synthetic diagnostic", out)
        self.model.assert_called_once()
        self.assertEqual(conversation.history(self.store), [])


if __name__ == "__main__":
    unittest.main()
