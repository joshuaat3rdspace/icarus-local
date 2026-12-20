"""Synthetic owner messages through the in-memory inbox, router and approval gate."""
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import actions
import assistant
import brain
import conversation
import test_boundaries as fixtures


STATUS = "Can you see my profile?"
WRITING = "What is my writing style?"
REPORT = "SyntheticCalendarCanary. Mac report aabbccdeed."
ENTRY = "SyntheticProfileCanary."
PREVIEW = "SyntheticPreviewCanary."


class ConversationFlow(unittest.TestCase):
    def setUp(self):
        # Reuse the complete synthetic transport and provider fixture without
        # inheriting or re-running the separate suite of boundary tests.
        self.phone = fixtures.ApprovalBoundaries()
        self.addCleanup(self.phone.doCleanups)
        self.phone.setUp()
        self.store = self.phone.store
        self.model = self.phone.model
        self.provider = self.phone.provider
        # The local and portable profiles have different aliases. Substitute
        # one status phrase and synthetic content, keeping the topic parser,
        # encrypted store, delivery checks and single-use decision logic real.
        original = brain.intent
        self.enterContext(patch.object(brain, "intent", side_effect=lambda text:
                                       "status" if text == STATUS else original(text)))
        self.route = self.enterContext(patch.object(brain, "route", side_effect=self._route))
        self.read = self.enterContext(patch.object(brain, "execute", return_value=ENTRY))
        self.report = self.enterContext(patch.object(assistant, "_report", return_value=REPORT))
        self.enterContext(patch.object(assistant, "_catalog", return_value=(["example"], ["reviewer"])))

    @staticmethod
    def _route(store, row, kind, question, catalog, control):
        if kind == "status":
            return "Yes. A reviewed profile is connected."
        if kind == "lookup":
            topic = brain.topic(question)
            if not topic:
                return "Choose a profile topic."
            return actions.propose(store, row, "brain", {"topic":topic}, PREVIEW)
        return "Synthetic service help."

    def send(self, text):
        # Keep the real six-per-minute rate limit and five-minute approvals.
        self.phone.now += 10
        self.phone.send(text)
        return self.phone.reply()

    def preview(self, text=WRITING, topic="writing"):
        reply = self.send(text)
        key, item = self.store.rows("confirm")[0]
        self.assertEqual(item["values"], {"topic":topic})
        self.assertIn("APPROVE " + key, reply)
        self.assertNotIn(ENTRY, reply)
        return key

    def test_missed_question_resolves_one_topic_and_reuses_only_the_open_preview(self):
        self.assertIn("Yes.", self.send(STATUS))
        self.assertIn("writing", self.send("I already asked you").lower())
        self.assertFalse(self.store.rows("confirm"))
        key = self.preview("My writing style")
        for reply in ("I already asked you", "Why?", "Yes", "Go ahead"):
            self.assertIn("APPROVE " + key, self.send(reply))
            self.assertEqual(list(dict(self.store.rows("confirm"))), [key])
        self.read.assert_not_called()
        self.model.assert_not_called()
        self.assertEqual(self.send("APPROVE " + key), ENTRY)
        self.read.assert_called_once()

    def test_correction_names_a_topic_without_repeating_the_access_answer(self):
        self.send(STATUS)
        self.preview("I already asked you about my writing style")
        self.assertEqual([c.args[2] for c in self.route.call_args_list], ["status", "lookup"])
        self.assertEqual(brain.topic(self.route.call_args.args[3]), "writing")
        self.read.assert_not_called()
        self.model.assert_not_called()

    def test_private_and_portable_previews_use_the_same_safe_topic_labels(self):
        for topic in ("writing", "work", "decisions"):
            with self.subTest(topic=topic):
                canonical = brain.question(topic)
                self.assertEqual(brain.topic(canonical), topic)
                for spec in ({"topic":topic}, {"question":canonical}):
                    self.assertEqual(conversation.subject({"kind":"brain", "values":spec}), topic)

    def test_wrong_device_and_duplicate_approval_cannot_release_again(self):
        key = self.preview()
        approval = "APPROVE " + key
        wrong = self.phone.event(approval, device_id="another-device")
        self.assertEqual(self.phone.box.accept(wrong), "unpaired")
        self.assertFalse(self.phone.box.process(self.provider, self.phone.stop))
        self.assertIn(key, self.send("Why?"))
        self.read.assert_not_called()
        event = self.phone.send(approval)
        self.assertEqual(self.phone.reply(), ENTRY)
        self.assertEqual(self.phone.box.accept(event), "duplicate")
        self.assertEqual(self.send(approval), actions.UNAVAILABLE)
        self.assertNotIn(key, self.send("I already asked you"))
        self.assertFalse(self.store.rows("confirm"))
        self.read.assert_called_once()

    def test_missing_receipt_never_consumes_or_runs_a_preview(self):
        key = self.preview()
        self.provider.receipt.side_effect = [OSError("offline"), "pending", "read"]
        for attempt in range(2):
            result = self.send("APPROVE " + key)
            self.assertNotIn(ENTRY, result)
            if attempt:
                self.assertIn("Nothing ran", result)
            self.assertIn(key, dict(self.store.rows("confirm")))
            self.read.assert_not_called()
        self.assertEqual(self.send("APPROVE " + key), ENTRY)
        self.read.assert_called_once()

    def test_failed_preview_delivery_cannot_become_a_followup_approval(self):
        with patch.object(self.provider, "send", return_value=(None, "failed")):
            self.send(WRITING)
        self.assertFalse(conversation.recent(self.store))
        for text in ("Yes", "Why?", "I already asked you"):
            self.assertNotIn("APPROVE ", self.send(text))
        self.read.assert_not_called()

    def test_topic_change_does_not_recommend_an_unrelated_approval(self):
        key = self.preview()
        self.assertEqual(self.send("calendar today"), REPORT)
        self.assertNotIn(key, self.send("Yes"))
        self.assertIn(key, dict(self.store.rows("confirm")))
        self.read.assert_not_called()

    def test_supervised_task_stays_on_the_mac_through_interruptions(self):
        self.send("browser Review the sample page")
        key, _ = self.store.rows("review")[0]
        for followup in ("I already asked you", "Why?", "Yes"):
            reply = self.send(followup)
            self.assertIn("Mac", reply)
            self.assertNotIn("APPROVE ", reply)
        self.assertIn(key, dict(self.store.rows("review")))
        self.assertFalse(self.store.rows("confirm"))
        self.assertEqual(self.send("APPROVE " + key), actions.UNAVAILABLE)
        self.assertIn(key, dict(self.store.rows("review")))
        self.model.assert_not_called()

    def test_multiple_open_requests_need_an_explicit_choice_and_deny_stays_closed(self):
        first = self.preview()
        self.phone.now += 10
        second = self.phone.draft()
        for text in ("yes", "why?"):
            reply = self.send(text)
            self.assertNotIn(first, reply)
            self.assertNotIn(second, reply)
            self.assertEqual(len(self.store.rows("confirm")), 2)
        self.assertEqual(self.send("DENY " + second), "Cancelled.")
        self.assertNotIn(first, self.send("I already asked you"))
        reply = self.send("Yes")
        self.assertNotIn(second, reply)
        self.assertNotIn(first, reply)
        self.assertEqual(list(dict(self.store.rows("confirm"))), [first])
        self.read.assert_not_called()
        self.phone.submit.assert_not_called()

    def test_expired_confirmation_reminder_never_reissues_the_action(self):
        key = self.preview()
        self.phone.now += 301
        self.assertNotIn(key, self.send("Yes"))
        self.assertEqual(self.send("APPROVE " + key), actions.UNAVAILABLE)
        self.assertFalse(self.store.rows("confirm"))
        self.read.assert_not_called()
        self.route.assert_called_once()

    def test_calendar_followup_stops_after_topic_change_expiry_or_clear(self):
        self.send("calendar today")
        self.assertEqual(self.send("And tomorrow?"), REPORT)
        self.assertEqual([c.args[1:3] for c in self.report.call_args_list],
                         [("calendar", "today"), ("calendar", "tomorrow")])
        self.send("mail unread")
        self.assertNotEqual(self.send("And tomorrow?"), REPORT)
        self.assertEqual(self.report.call_count, 3)
        self.send("calendar today")
        self.phone.now += 1801
        self.assertFalse(conversation.recent(self.store))
        self.assertNotEqual(self.send("And tomorrow?"), REPORT)
        self.send("calendar today")
        self.send("clear chat")
        self.assertFalse(conversation.recent(self.store))
        self.assertFalse(conversation.history(self.store))
        self.assertNotEqual(self.send("And tomorrow?"), REPORT)
        self.assertEqual(self.report.call_count, 5)

    def test_unseen_chat_and_legacy_denial_stay_out_of_later_prompts(self):
        self.store.put("turn", {"user":"LegacyCanary", "assistant":
                                "No. In this text-only step I do not have access to your profile."})
        self.assertIn("Which detail", self.send("I already asked you"))
        self.model.assert_not_called()
        good = {"user":"Which heading?", "assistant":"Overview."}
        self.store.put("turn", good)
        with patch.object(self.provider, "send", return_value=(None, "failed")):
            self.send("UnseenChatCanary")
        self.assertEqual(conversation.history(self.store), [good])
        self.send("Can you shorten it?")
        prompt = self.model.call_args.args[0]
        self.assertEqual(json.loads(prompt)["conversation"], [good])
        self.assertNotIn("Canary", prompt)

    def test_short_conversational_revisions_do_not_become_commands(self):
        for request in ("More detail please", "Remember when we discussed the trip?",
                        "Work on the first one", "Open to suggestions", "Help me make it stronger",
                        "Pending revisions can wait.", "Skills for this role should be in the first line."):
            self.assertEqual(self.send(request), self.model.return_value)
            self.assertEqual(json.loads(self.model.call_args.args[0])["question"], request)
        for kind in ("note","review","confirm"):
            self.assertFalse(self.store.rows(kind))

    def test_model_denial_cannot_replace_verified_profile_status(self):
        self.send(STATUS)
        self.model.return_value = "I cannot access your profile."
        self.assertIn("Yes.", self.send("Is that really true?"))
        self.assertFalse(conversation.history(self.store))
        self.assertFalse(self.store.rows("confirm"))
        self.read.assert_not_called()

    def test_status_fallback_preserves_topic_for_the_next_correction(self):
        self.send(STATUS)
        self.model.return_value = "I cannot access your profile."
        self.assertIn("Yes.", self.send("Is that really true?"))
        focus = conversation.recent(self.store)
        self.assertEqual([(row["name"], row["phase"]) for row in focus],
                         [("profile", "available"), ("profile", "available")])
        self.assertNotEqual(focus[0]["mid"], focus[1]["mid"])
        self.assertIn("writing", self.send("I already asked you").lower())
        self.preview("Writing style")
        self.model.assert_called_once()
        self.read.assert_not_called()

    def test_contracted_model_disclaimers_are_neither_replayed_nor_saved(self):
        self.store.put("turn", {"user":"StaleCanary", "assistant":"I'm only a language model."})
        self.store.put("turn", {"user":"OlderCanary", "assistant":"I’m just a chatbot."})
        self.assertFalse(conversation.history(self.store))
        self.model.return_value = "I'm only a language model."
        self.assertIn("specific detail", self.send("Can we revisit that?"))
        self.route.assert_not_called()
        self.assertNotIn("Canary", self.model.call_args.args[0])
        self.assertFalse(conversation.history(self.store))
        self.assertEqual(conversation.recent(self.store)[0]["name"], "chat")

    def test_ultra_keeps_context_for_both_passes_without_tool_results_or_ids(self):
        self.store.put("note", "Keep paragraphs short.")
        self.send("Suggest a heading.")
        self.send("calendar today")
        key = self.preview()
        self.assertEqual(self.send("APPROVE " + key), ENTRY)
        self.model.reset_mock()
        self.model.side_effect = ["First draft.", "Checked answer."]
        self.assertEqual(self.send("ultra Refine that heading."), "Checked answer.")
        self.assertEqual(self.model.call_count, 2)
        turns = []
        for call in self.model.call_args_list:
            self.assertTrue(call.kwargs["dialog"])
            raw = call.args[0]
            for marker in (ENTRY, REPORT, "aabbccdeed", PREVIEW, key, self.phone.chat, "APPROVE "):
                self.assertNotIn(marker, raw)
            turns.append(json.loads(raw))
        first, second = turns
        self.assertEqual(first["preferences"], ["Keep paragraphs short."])
        self.assertEqual(first["conversation"], [{"user":"Suggest a heading.", "assistant":"Only a draft."}])
        self.assertEqual(first["question"], "Refine that heading.")
        self.assertIn("calendar", " ".join(first["activity"]))
        self.assertIn("writing", " ".join(first["activity"]))
        self.assertEqual(first["review"], "")
        self.assertEqual(second, {**first, "review":"First draft."})
        self.assertEqual(len(conversation.history(self.store)), 2)

    def test_older_goal_and_revision_survive_interruptions_without_old_model_claims(self):
        goal = "My goal is to write a museum guide."
        revision = "Actually, keep the museum guide brief."
        self.model.return_value = "EarlierDraftCanary."
        self.send(goal)
        self.send(revision)
        self.model.return_value = "A short answer."
        for adjective in ("red", "blue", "green", "pink", "purple", "yellow"):
            self.send("Describe the " + adjective + " banner.")
        self.model.reset_mock()
        self.send("ultra Revisit the museum guide.")
        self.assertEqual(self.model.call_count, 2)
        for call in self.model.call_args_list:
            raw = call.args[0]
            data = json.loads(raw)
            labels = " ".join(data["activity"])
            self.assertIn(goal, labels)
            self.assertIn(revision, labels)
            self.assertLess(labels.index(goal), labels.index(revision))
            self.assertNotIn("EarlierDraftCanary", raw)
            self.assertEqual(len(data["conversation"]), 6)
        self.phone.now += 86401
        self.send("Revisit the museum guide.")
        fresh = json.loads(self.model.call_args.args[0])
        self.assertFalse(fresh["activity"])
        self.assertFalse(fresh["conversation"])

    def test_stop_and_new_pair_cannot_inherit_focus_or_pending_permissions(self):
        key = self.preview()
        self.assertEqual(self.phone.box.accept(self.phone.event("STOP")), "opted_out")
        self.assertRaises(ValueError, self.store.rows, "topic")
        self.phone.send(self.phone.box.pair())
        self.phone.now += 61
        self.assertEqual(self.send("APPROVE " + key), actions.UNAVAILABLE)
        self.assertNotIn("APPROVE ", self.send("Writing style"))
        self.read.assert_not_called()
        self.route.assert_called_once()


if __name__ == "__main__":
    unittest.main()
