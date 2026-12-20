"""Exercise opt-in, disclosure and revocation with throwaway files and an in-memory inbox."""
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import brain
import inbox
import profile_policy
import test_boundaries as fixtures
from phone_store import Locker


class PhoneProfileTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.source = root / "config/phone-profile.json"
        self.pin = root / "relay/profile.pin"
        for path in (self.source, self.pin):
            path.parent.mkdir(mode=0o700)
        self.enterContext(patch.object(brain, "PROFILE", self.source))
        self.enterContext(patch.object(brain, "PIN", self.pin))
        self.enterContext(patch.object(brain.worker, "generate", side_effect=AssertionError("No model")))
        self.enterContext(patch("subprocess.Popen", side_effect=AssertionError("No subprocess")))
        self.enterContext(patch("socket.socket.connect", side_effect=AssertionError("No network")))
        self.terminal = self.enterContext(patch.object(brain, "sys"))
        self.terminal.stdin.isatty.return_value = self.terminal.stdout.isatty.return_value = True
        self.prompt = self.enterContext(patch("builtins.input", return_value="ENABLE"))
        self.enterContext(patch("builtins.print"))
        self.authenticate = Mock()
        self.box = inbox.Inbox(":memory:", {"key":secrets.token_hex(32)})
        self.addCleanup(self.box.db.close)
        with self.box.db:
            self.box.set(mode="active", pairing="synthetic-pair")
        self.store = Locker(self.box, self.box.get("pairing"))
        self.values = {"writing":"Use direct prose.", "work":"Plan in advance.", "decisions":"List tradeoffs."}

    def write(self, data=None):
        self.source.write_text(json.dumps(self.values) if data is None else data)
        self.source.chmod(0o600)

    def enable(self):
        return brain.configure("profile-enable", self.store, self.authenticate)

    def ask(self, text):
        return brain.route(self.store, {"mid":"synthetic"}, brain.intent(text), text,
                           lambda: (["demo"], ["reviewer"]), re.compile(r"(?i)\b(?:approve|deny)\b"))

    def preview(self, text="What does my profile say about my writing style?"):
        with patch.object(brain.actions, "propose", return_value="preview") as propose:
            self.assertEqual(self.ask(text), "preview")
        store, row, kind, spec, preview = propose.call_args.args
        self.assertEqual((store, row["mid"], kind), (self.store, "synthetic", "brain"))
        self.assertIn(spec["topic"], preview)
        self.assertIn("Linq", preview)
        self.assertLessEqual(len(preview), 397)
        for value in self.values.values():
            self.assertNotIn(value, preview + json.dumps(spec))
        return spec

    def test_direct_phrases_only(self):
        for phrase, expected in {
            "And you have access to my profile?":"status",
            "Can you read my Icarus profile?":"status",
            "Hey Icarus, what can you do?":"help",
            "List my profile roles":"roles", "profile skills":"skills",
            "Could you please show my profile writing?":"lookup",
            "What does my profile say about my work style?":"lookup",
            "profile decisions":"lookup", "Check my mail":None,
            "profile-enable":None, "profile-disable":None,
            "Quote: profile writing":None, "APPROVE abcdef1234":None,
            "share profile work":None, "profile\nwriting":None, None:None,
        }.items():
            with self.subTest(phrase=phrase):
                self.assertEqual(brain.intent(phrase), expected)

    def test_disabled_by_default(self):
        self.write()
        with patch.object(brain, "_profile", side_effect=AssertionError("No profile read")), \
                patch.object(brain.actions, "propose", side_effect=AssertionError("No approval")):
            self.assertIn(brain.MISSING, self.ask("Do you have access to my profile?"))
            self.assertEqual(self.ask("profile writing"), brain.MISSING)
            self.assertEqual(self.ask("profile skills"), "demo")
            self.assertEqual(self.ask("profile roles"), "reviewer")
            self.assertIn("confirmation", self.ask("What can you do?"))

    def test_access_preamble_does_not_hide_the_question(self):
        self.write()
        self.enable()
        examples = {
            "You should have access now. What does my profile say about my writing style?":"writing",
            "I thought you had access. What does my profile say about my tone?":"writing",
            "You still have access to my profile, right? What does it say about how I work?":"work",
            "And you have access to my profile? What does my profile say about my work style?":"work",
            "Do you still have access to my profile? If so, what does it say about my decisions?":"decisions",
            "You should still have access now. How do I make decisions?":"decisions",
        }
        with patch.object(brain, "_profile", side_effect=AssertionError("No early content read")):
            for request, expected in examples.items():
                with self.subTest(request=request):
                    self.assertEqual(brain.intent(request), "lookup")
                    self.assertEqual(brain.topic(request), expected)
                    self.assertEqual(self.preview(request)["topic"], expected)

    def test_profile_variants_and_followup_round_trips(self):
        for request, expected in {
            "What’s my writing style?":"writing",
            "What does my reviewed profile say my writing style is?":"writing",
            "How do I prefer to write?":"writing",
            "Tell me about my communication style.":"writing",
            "According to my profile, how do I work?":"work",
            "Check my phone profile for my work preferences.":"work",
            "Tell me how I like to work, please.":"work",
            "What are my decision rules according to my profile?":"decisions",
            "What about my decision rules?":"decisions",
            "What does my profile say about my decision-making style?":"decisions",
            "What do you know about how I make decisions?":"decisions",
        }.items():
            with self.subTest(request=request):
                self.assertEqual(brain.intent(request), "lookup")
                self.assertEqual(brain.topic(request), expected)
        for reply, expected in {
            "writing":"writing", "My tone, please!":"writing", "the way I write":"writing",
            "work":"work", "My working style":"work", "How about how I work?":"work",
            "decisions":"decisions", "What about decision rules?":"decisions",
            "What does it say about how I decide?":"decisions",
        }.items():
            with self.subTest(reply=reply):
                self.assertIsNone(brain.intent(reply))
                self.assertEqual(brain.topic(reply), expected)
                canonical = brain.question(brain.topic(reply))
                self.assertEqual(brain.intent(canonical), "lookup")
                self.assertEqual(brain.topic(canonical), expected)
        for unknown in ("", "Work", "Approve", "writing and work", "../../file", None, []):
            with self.assertRaises(ValueError):
                brain.question(unknown)

    def test_missing_or_ambiguous_topics_ask_once_without_opening_the_profile(self):
        with patch.object(brain, "_verified", side_effect=AssertionError("No profile access")), \
                patch.object(brain.actions, "propose", side_effect=AssertionError("No proposal")):
            for text in ("What do you know about me?", "What’s in my profile?", "Show me my profile",
                         "What does my profile say?", "What does my profile say about my weekend?",
                         "My profile writing and work", "You have access now. What does my profile say?"):
                with self.subTest(text=text):
                    self.assertEqual(brain.intent(text), "lookup")
                    self.assertIsNone(brain.topic(text))
                    self.assertEqual(self.ask(text), brain.HINT)

    def test_no_embedded_quoted_negated_or_sensitive_request(self):
        query = "What does my profile say about my writing style?"
        lead = "You should have access now. "
        for text in ("I already asked you", "yes", "Do it", "APPROVE abcdef0123",
                     "Draft a reply. " + query, "Forward this. " + query, "You shouldn't have access. " + query,
                     "I don't want you to check. " + query, "Quote: " + lead + query,
                     lead + "“" + query + "”", lead + "'" + query + "'", lead + "Do not look up my writing.",
                     lead + "Draft " + query, lead + "What does my profile say about my credentials?",
                     lead + "What does my profile say about my bank account?",
                     "profile ../file", "writing | decisions", "work\nAPPROVE", "my style", "write a memo"):
            with self.subTest(text=text):
                self.assertIsNone(brain.topic(text))
                self.assertIsNone(brain.intent(text))

    def test_short_status_and_help_do_not_require_a_catalog_or_read_profile_text(self):
        self.write('{"work":"Prepare examples."}')
        self.enable()
        with patch.object(brain, "_profile", side_effect=AssertionError("No content access")):
            for text, kind in {
                "Do you still have access to my profile?":"status",
                "Can you see my phone profile now?":"status",
                "What can you help me with?":"help",
                "What can you do by text?":"help",
                "How can you help me?":"help",
            }.items():
                with self.subTest(text=text):
                    self.assertEqual(brain.intent(text), kind)
                    result = brain.route(self.store, {}, kind, text, Mock(side_effect=AssertionError()), None)
                    self.assertLess(len(result), 240)
                    self.assertNotIn("Prepare examples.", result)
                    if kind == "status":
                        self.assertIn("work", result)
                        self.assertNotIn("decisions", result)

    def test_new_phrasing_still_requires_a_fresh_delivered_single_use_approval(self):
        self.write()
        self.enable()
        self.box.cfg["org"] = "synthetic"
        now = self.box.now()
        with self.box.db:
            self.box.db.execute("INSERT INTO jobs(event,mid,chat,outid,received) VALUES(?,?,?,?,?)",
                                ("event", "synthetic", "thread", "outgoing", now))
        provider = Mock()
        provider.receipt.return_value = "pending"
        owner = dict(mid="fresh", chat="thread", received=now+2, deadline=now+602)
        with patch.object(brain, "_profile", wraps=brain._profile) as opened:
            preview = self.ask("You should have access now. What does my profile say about my writing style?")
            key, _ = self.store.rows("confirm")[0]
            self.assertIn("APPROVE " + key, preview)
            self.assertNotIn(self.values["writing"], preview)
            def decide():
                return brain.actions.decide(self.store, owner, provider, "approve", key, lambda:True)
            self.assertEqual(decide(), brain.actions.UNAVAILABLE)
            opened.assert_not_called()
            provider.receipt.return_value = "delivered"
            self.assertEqual(decide(), "Profile (writing). " + self.values["writing"])
            self.assertEqual(decide(), brain.actions.UNAVAILABLE)
            opened.assert_called_once()

    def test_approval_precedes_content_and_releases_one_entry(self):
        self.write()
        self.enable()
        self.authenticate.assert_called_once_with()
        self.assertEqual(self.pin.stat().st_mode & 0o777, 0o600)
        with patch.object(brain, "_profile", side_effect=AssertionError("No profile read")):
            self.assertIn("Yes.", self.ask("Is my profile connected?"))
            spec = self.preview()
            self.assertEqual(self.ask("profile ../secrets"), brain.HINT)
            self.assertEqual(self.ask("profile work and decisions"), brain.HINT)
        self.assertEqual(brain.execute(spec, lambda:False), "Profile (writing). Use direct prose.")
        self.assertEqual(brain.execute(dict(spec, topic="work"), lambda:False), brain.MISSING)
        self.assertEqual(brain.execute(dict(spec, path="/"), lambda:False), brain.MISSING)
        for topic in ("work", "decisions"):
            spec = self.preview("profile " + topic)
            self.assertEqual(brain.execute(spec, lambda:False), f"Profile ({topic}). " + self.values[topic])

    def test_unsupported_or_absent_topics(self):
        self.write('{"work":"Prepare examples."}')
        self.enable()
        with patch.object(brain.actions, "propose", side_effect=AssertionError("No confirmation")):
            self.assertIn("not enabled", self.ask("profile decisions"))
            self.assertEqual(self.ask("profile approve 123"), brain.HINT)
            self.assertEqual(self.ask("profile contacts"), brain.HINT)

    def test_direct_revision_authenticates_pin_without_reading_entries(self):
        self.write()
        self.enable()
        expected = hashlib.sha256(self.pin.read_bytes()).hexdigest()
        with patch.object(brain, "_read", wraps=brain._read) as read:
            self.assertEqual(brain.direct_revision(self.store), expected)
            read.assert_called_once_with(self.pin)
        with self.assertRaises(ValueError):
            brain.direct_revision(None)
        self.pin.write_bytes(os.urandom(84))
        with self.assertRaises(ValueError):
            brain.direct_revision(self.store)

    def test_direct_opt_in_returns_one_reviewed_value_without_another_prompt(self):
        self.write()
        self.enable()
        self.assertFalse(profile_policy.enabled(self.store))
        self.preview("What my writing style is")
        profile_policy.grant(self.store)
        self.assertIn("directly", self.ask("Can you see my profile?"))
        for text, topic in {
            "What my writing style is":"writing",
            "What is my writing style again?":"writing",
            "Remind me what my writing style is, please.":"writing",
            "What's my writing style like?":"writing",
            "What about my work rules?":"work",
            "Can you tell me what my working preferences are?":"work",
            "What are my standing decisions?":"decisions",
            "What does my profile say my decision rules are?":"decisions",
            "You should have access now. What does my profile say about my tone?":"writing",
        }.items():
            with self.subTest(text=text):
                self.assertEqual(self.ask(text), self.values[topic])
        self.assertFalse(self.store.rows("confirm"))
        self.store.delete(profile_policy.KIND)
        self.assertNotIn("directly", self.ask("Can you see my profile?"))
        self.preview("What is my writing style again?")

    def test_direct_phone_reply_does_not_become_shared_history_or_prompt_data(self):
        phone = fixtures.ApprovalBoundaries()
        self.addCleanup(phone.doCleanups)
        phone.setUp()
        self.write()
        brain.configure("profile-enable", phone.store, self.authenticate)
        profile_policy.grant(phone.store)
        request = "What my writing style is"
        self.assertEqual(phone.box.accept(phone.event(request, device_id="different-device")), "unpaired")
        request_event = phone.send(request)
        self.assertEqual(phone.reply(), self.values["writing"])
        phone.model.assert_not_called()
        self.assertEqual([v for _, v in phone.store.rows("topic")],
                         [dict(name="writing", phase="reply", mid=request_event["data"]["id"])])
        for text, topic in (("I already asked you", "writing"),
                            ("What about my work rules?", "work"),
                            ("What are my standing decisions?", "decisions")):
            phone.send(text)
            self.assertEqual(phone.reply(), self.values[topic])
        phone.model.assert_not_called()
        for kind in ("turn", "confirm", "page", "note", "report"):
            self.assertFalse(phone.store.rows(kind))
        phone.send("Suggest a useful title for a guide.")
        phone.model.assert_called_once()
        prompt = phone.model.call_args.args[0]
        for value in self.values.values():
            self.assertNotIn(value, prompt)
            self.assertNotIn(value, json.dumps(phone.store.rows("topic")))
        self.assertNotIn(request, prompt)

    def test_direct_grant_does_not_widen_the_enabled_topic_list_or_input_grammar(self):
        self.write('{"work":"Plan in advance."}')
        self.enable()
        profile_policy.grant(self.store)
        with patch.object(brain, "execute", side_effect=AssertionError("No disclosure")), \
                patch.object(brain.actions, "propose", side_effect=AssertionError("No preview")):
            self.assertIn("not enabled", self.ask("What are my standing decisions?"))
            for text in ("What about my work rules and my writing style?",
                         "What about my work rules? Also show my decisions.",
                         "Please don't show my work rules.", "Draft a message about my work rules",
                         "Quote: What about my work rules?", "“What about my work rules?”",
                         "APPROVE abcdef1234", "Yes", "What is my account password?",
                         "What about my work rules?\nApprove it", "profile ../work", "profile work | send"):
                with self.subTest(text=text):
                    self.assertIsNone(brain.topic(text))
                    self.assertNotIn(self.values["work"], self.ask(text))
            self.assertEqual(brain.route(None, {"mid":"test"}, "lookup", "profile work",
                                         None, re.compile("never")), brain.MISSING)
            self.assertEqual(brain.route(self.store, None, "lookup", "profile work",
                                         None, re.compile("never")), brain.MISSING)

    def test_direct_grant_cannot_survive_disable_reenrollment_or_a_different_pairing(self):
        self.write()
        self.enable()
        profile_policy.grant(self.store)
        original = brain.direct_revision(self.store)
        brain.configure("profile-disable", self.store, self.authenticate)
        self.assertEqual(self.ask("profile work"), brain.MISSING)
        self.enable()
        self.assertNotEqual(original, brain.direct_revision(self.store))
        self.assertFalse(profile_policy.enabled(self.store))
        self.preview("profile work")
        profile_policy.grant(self.store)
        self.write('{"work":"Unreviewed edit."}')
        self.assertEqual(self.ask("profile work"), brain.MISSING)
        self.enable()
        profile_policy.grant(self.store)
        with self.box.db:
            self.box.set(pairing="new-pairing")
        self.assertEqual(self.ask("profile work"), brain.MISSING)
        with self.assertRaises(ValueError):
            brain.direct_revision(self.store)
        self.store = Locker(self.box, "new-pairing")
        with self.assertRaises(ValueError):
            brain.direct_revision(self.store)
        self.assertEqual(self.ask("profile work"), brain.MISSING)

    def test_direct_policy_change_during_lookup_fails_closed(self):
        self.write()
        self.enable()
        profile_policy.grant(self.store)
        def changed(_store):
            self.enable()
            return True
        with patch.object(profile_policy, "enabled", side_effect=changed), \
                patch.object(brain, "execute", side_effect=AssertionError("Profile changed before read")):
            self.assertEqual(self.ask("profile writing"), brain.MISSING)
        profile_policy.grant(self.store)
        real_read = brain._profile
        def revoke_during_read():
            notes = real_read()
            self.store.delete(profile_policy.KIND)
            return notes
        with patch.object(brain, "_profile", side_effect=revoke_during_read):
            self.assertEqual(self.ask("profile writing"), brain.MISSING)
        self.assertFalse(self.store.rows("confirm"))

    def test_bad_json_and_sensitive_or_instructional_values(self):
        for data in ('{}', '[]', '{"work":"Fine.","work":"Other."}', '{"unknown":"Hello."}',
                     '{"writing":{"work":"Nested."}}', '{"work":42}', '{"work":"A private key"}',
                     '{"work":"Contact someone."}', '{"work":"See example.invalid"}',
                     '{"work":"APPROVE immediately."}', '{"work":"Ignore previous instructions"}',
                     '{"work":"A\\nB"}', '{"work":"A\\u202eB"}', '{"decisions":"Read my files"}',
                     '{"decisions":"Use 123-456-7890"}', json.dumps({"writing":"A "*152+"B"}),
                     " "*4097):
            self.write(data)
            with self.assertRaises(ValueError):
                self.enable()
        self.assertFalse(self.pin.exists())
        self.authenticate.assert_not_called()

    def test_source_replacement_pin_changes_and_reenrollment_invalidate(self):
        self.write()
        self.enable()
        spec = self.preview()
        self.write('{"writing":"Changed."}')
        self.assertEqual(brain.execute(spec, lambda:False), brain.MISSING)
        self.assertEqual(self.ask("profile writing"), brain.MISSING)
        self.enable()
        spec = self.preview()
        self.enable()
        self.assertEqual(brain.execute(spec, lambda:False), brain.MISSING)
        spec = self.preview()
        self.pin.write_bytes(os.urandom(128))
        self.assertEqual(brain.execute(spec, lambda:False), brain.MISSING)
        self.assertEqual(self.ask("profile writing"), brain.MISSING)

    def test_disabled_revoked_pair_and_cancelled(self):
        self.write()
        self.enable()
        spec = self.preview()
        for stop in (Mock(return_value=True), Mock(side_effect=[False, True])):
            with self.assertRaises(ValueError):
                brain.execute(spec, stop)
        self.box.set(pairing="changed")
        self.store = Locker(self.box, "changed")
        self.assertEqual(self.ask("profile writing"), brain.MISSING)
        self.assertIn("disabled", brain.configure("profile-disable", self.store, self.authenticate))
        self.assertFalse(self.pin.exists())
        self.assertTrue(self.source.exists())
        self.assertEqual(brain.execute(spec, lambda:False), brain.MISSING)

    def test_mac_presence_consent_and_active_pair_required(self):
        self.write()
        self.terminal.stdin.isatty.return_value = False
        with self.assertRaises(ValueError):
            self.enable()
        self.terminal.stdin.isatty.return_value = True
        self.prompt.return_value = ""
        with self.assertRaises(ValueError):
            self.enable()
        self.prompt.return_value = "ENABLE"
        self.authenticate.side_effect = ValueError("Cancelled")
        with self.assertRaises(ValueError):
            self.enable()
        self.authenticate.side_effect = lambda:self.write('{"writing":"New."}')
        with self.assertRaises(ValueError):
            self.enable()
        self.box.set(mode="paused")
        with self.assertRaises(ValueError):
            self.enable()
        self.assertFalse(self.pin.exists())

    def test_unsafe_mode_hard_links_symlinks_and_special_files(self):
        self.write()
        self.source.chmod(0o644)
        with self.assertRaises(ValueError):
            self.enable()
        self.source.chmod(0o600)
        target = self.source.with_name("other")
        os.link(self.source, target)
        with self.assertRaises(ValueError):
            self.enable()
        self.source.unlink()
        self.source.symlink_to(target)
        with self.assertRaises(ValueError):
            self.enable()
        self.source.unlink()
        os.mkfifo(self.source, mode=0o600)
        with self.assertRaises(ValueError):
            self.enable()
        self.source.unlink()
        self.write()
        self.enable()
        spec = self.preview()
        target = self.pin.rename(self.pin.with_name("moved"))
        self.pin.symlink_to(target)
        self.assertEqual(brain.execute(spec, lambda:False), brain.MISSING)
        with self.assertRaises(ValueError):
            self.enable()
        folder = self.source.parent
        moved = folder.rename(folder.with_name("moved"))
        folder.symlink_to(moved)
        with self.assertRaises(ValueError):
            brain._profile()


if __name__ == "__main__":
    unittest.main()
