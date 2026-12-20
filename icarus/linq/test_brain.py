"""Exercise opt-in, disclosure and revocation with throwaway files and an in-memory inbox."""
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
