"""Paired synthetic messages with disposable copies and no real agent or projects."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_boundaries as fixtures
import actions
import agent_acp
import agent_checks
import agent_files
import agent_session as session
import phone_store


class TerminalPhone(unittest.TestCase):
    def setUp(self):
        self.phone = fixtures.ApprovalBoundaries()
        self.addCleanup(self.phone.doCleanups)
        self.phone.setUp()
        self.store = self.phone.store
        self.box = self.phone.box
        temp = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(temp).resolve()
        (self.root / ".git").mkdir(mode=0o700)
        self.identity = phone_store.project_identity("sample", self.root)
        self.registration = self.store.put("project", self.identity)
        self.enterContext(patch.object(session, "_current", None))
        self.addCleanup(session.close)
        self.populate = self.enterContext(patch.object(agent_files, "populate", side_effect=self.copy))
        self.turn = self.enterContext(patch.object(agent_acp, "turn", side_effect=self.answer))
        self.prepare = self.enterContext(patch.object(agent_files, "prepare", side_effect=self.preview_file))
        self.apply = self.enterContext(patch.object(agent_files, "execute", return_value="Applied one edit."))
        self.check = self.enterContext(patch.object(
            agent_checks, "run", return_value="3 Python tests passed in an offline sandbox."))

    def copy(self, store, alias, work):
        self.assertEqual(store.session, self.store.session)
        self.assertFalse(work.is_relative_to(self.root))
        self.assertEqual(work.stat().st_mode & 0o777, 0o700)
        if not alias:
            return {}
        self.assertEqual(store.root(alias), self.root)
        source = "total = 1\n"
        (work / "maths.py").write_text(source)
        return {"maths.py": source}

    def answer(self, work, sid, text, cancelled):
        self.assertFalse(cancelled())
        self.assertTrue(work.is_dir())
        if text == "Change the total to two":
            (work / "maths.py").write_text("total = 2\n")
        return sid or "synthetic-session", "Ready for the next step."

    def preview_file(self, store, alias, work, before, name):
        self.assertEqual((alias, name), ("sample", "maths.py"))
        self.assertEqual(before[name], "total = 1\n")
        self.assertEqual((work / name).read_text(), "total = 2\n")
        return {"name": name, "binding": "synthetic"}, "Change total from one to two in maths[.]py?"

    def ask(self, text):
        # Space out synthetic messages without disabling real inbox rate limits.
        self.phone.now += 12
        calls = self.phone.provider.send.call_count
        self.phone.send(text)
        self.assertEqual(self.phone.provider.send.call_count, calls + 1)
        return self.phone.reply()

    def preview(self, text, kind):
        reply = self.ask(text)
        (key, proposal), = self.store.rows("confirm")
        self.assertEqual(proposal["kind"], kind)
        self.assertIn(proposal["preview"], reply)
        self.assertIn("APPROVE " + key, reply)
        self.assertIn("DENY " + key, reply)
        return key

    def open(self, request="Work on project sample"):
        key = self.preview(request, "agent_open")
        self.populate.assert_not_called()
        self.assertIsNone(session._current)
        self.ask("APPROVE " + key)
        self.assertFalse(self.store.rows("confirm"))
        self.assertEqual(session._current.alias, "sample")
        return session._current

    def test_never_edit_another_project_in_active_copy(self):
        self.open()
        for task in ("Fix the parser bug in project missing", "Fix the bug in the missing repo",
                     "Terminal fix the issue in project beta"):
            self.assertIn("exit terminal", self.ask(task))
            self.turn.assert_not_called()
        self.ask("Fix a parser bug in project sample")
        self.turn.assert_called_once()

    def test_preserve_additional_edits_after_verified_publication(self):
        state = self.open("Work on project sample. Change the total to two")
        state.before["another.py"] = "x = 1"
        (state.work / "another.py").write_text("x = 2")
        key = self.preview("apply maths.py", "agent_apply")
        self.apply.return_value = "Applied and verified the one approved file."
        with patch.object(session.project, "_source", return_value="total = 2\n"):
            self.assertIn("More edits", self.ask("APPROVE " + key))
        self.assertEqual(session._current.changes(), ["another.py"])
        self.apply.assert_called_once()

    def test_plain_english_clarification_then_auto_check(self):
        question = "Can you fix the bug in my app and test it?"
        self.assertIn("Which project", self.ask(question))
        self.turn.assert_not_called()
        key = self.preview("sample", "agent_open")
        self.assertIn("offline Python tests", self.store.rows("confirm")[0][1]["preview"])
        reply = self.ask("APPROVE " + key)
        self.assertIn("3 Python tests passed", reply)
        self.assertEqual(self.turn.call_args.args[2], question)
        self.check.assert_called_once()
        self.apply.assert_not_called()

    def test_no_stale_project_or_test_assumptions(self):
        self.assertIn("Which project", self.ask("Make button.py handle the empty case"))
        self.ask("List my projects")
        self.ask("sample")
        self.assertFalse(self.store.rows("confirm"))
        self.assertFalse(session._requested_checks("Fix it but do not run the tests"))
        self.assertFalse(session._requested_checks("Just fix the bug"))

    def test_one_repair_pass_with_test_results_and_no_publication(self):
        self.check.side_effect = [ValueError("Python checks ran 2. Failures 1, errors 0, skipped 0."), "2 Python tests passed in an offline sandbox."]
        key = self.preview("Fix the bug in project sample and test it", "agent_open")
        reply = self.ask("APPROVE " + key)
        self.assertIn("2 Python tests passed", reply)
        self.assertEqual(self.check.call_count, 2)
        self.assertEqual(self.turn.call_count, 2)
        self.assertIn("Failures 1", self.turn.call_args.args[2])
        self.apply.assert_not_called()

    def test_scratch_ordinary_followups_keep_session_until_exit(self):
        self.assertIn("Terminal", self.ask("Hey Icarus, please start terminal"))
        self.turn.assert_not_called()
        state = session._current
        self.assertIn("Scratch", self.ask("Sketch a small scoring tool"))
        self.assertIn("Scratch", self.ask("Actually use a shorter example"))
        calls = [c.args[:3] for c in self.turn.call_args_list]
        self.assertEqual(calls, [(state.work, None, "Sketch a small scoring tool"),
                                 (state.work, "synthetic-session", "Actually use a shorter example")])
        self.assertIn("scratch", self.ask("terminal status").lower())
        self.assertIn("scratch", self.ask("apply it").lower())
        self.assertIn("closed", self.ask("back to chat").lower())
        self.assertFalse(state.work.exists())
        self.assertIsNone(session._current)
        self.assertFalse(self.store.rows("confirm"))
        self.assertEqual(self.turn.call_count, 2)
        self.prepare.assert_not_called()
        self.phone.model.assert_not_called()

    def test_project_receipt_pending_and_duplicate_approval(self):
        task = "Explain maths.py"
        key = self.preview("Start terminal in project sample, " + task, "agent_open")
        for (blob,) in self.box.db.execute("SELECT data FROM phone"):
            self.assertNotIn(task.encode(), blob)
            self.assertNotIn(str(self.root).encode(), blob)
        self.assertIn(key, self.ask("pending"))
        self.assertIn(key, self.ask("Go for it"))
        self.phone.provider.receipt.return_value = "pending"
        self.ask("APPROVE " + key)
        self.populate.assert_not_called()
        self.turn.assert_not_called()
        self.phone.provider.receipt.return_value = "delivered"
        event = self.phone.send("APPROVE " + key)
        self.assertIn("Working copy", self.phone.reply())
        self.assertEqual(self.turn.call_args.args[2], task)
        self.assertEqual(self.box.accept(event), "duplicate")
        self.assertEqual(self.ask("APPROVE " + key), actions.UNAVAILABLE)
        self.turn.assert_called_once()
        self.populate.assert_called_once()
        self.assertFalse(self.box.db.execute("SELECT 1 FROM jobs WHERE payload IS NOT NULL").fetchone())
        self.apply.assert_not_called()

    def test_no_open_preview_for_an_unknown_project_or_unsafe_start(self):
        self.ask("terminal status")
        self.ask("work on project missing")
        self.ask("Open terminal in project sample, inspect https://example.invalid")
        self.ask("Open terminal in project sample, read /tmp/document")
        self.assertFalse(self.store.rows("confirm"))
        self.assertFalse(self.store.rows("review"))
        self.assertIsNone(session._current)
        self.turn.assert_not_called()
        self.populate.assert_not_called()

    def test_queued_task_is_encrypted_and_wrong_device_gets_no_session(self):
        text = "Start terminal and sketch a synthetic metronome"
        self.assertNotEqual(self.box.accept(self.phone.event(text, device_id="different-phone")), "queued")
        self.assertIsNone(session._current)
        self.assertEqual(self.box.accept(self.phone.event(text)), "queued")
        (blob,) = self.box.db.execute("SELECT payload FROM jobs WHERE state='queued'").fetchone()
        self.assertNotIn(text.encode(), blob)
        self.assertTrue(self.box.process(self.phone.provider, self.phone.stop))
        self.turn.assert_called_once()
        self.assertFalse(self.box.db.execute("SELECT 1 FROM jobs WHERE payload IS NOT NULL").fetchone())

    def test_checks_then_followup_then_separate_file_approval(self):
        state = self.open("Let's work on project sample. Change the total to two")
        self.assertIn("maths[.]py", self.ask("show changes"))
        key = self.preview("Run the Python tests", "agent_check")
        self.assertIn(key, self.ask("do it"))
        self.check.assert_not_called()
        self.assertEqual(self.ask("APPROVE " + key), self.check.return_value)
        self.check.assert_called_once()
        self.assertEqual(self.check.call_args.args[0], state.work)
        self.assertEqual(self.ask("APPROVE " + key), actions.UNAVAILABLE)
        self.ask("Tell me about that result")
        self.assertIn(self.check.return_value, self.turn.call_args.args[2])
        self.ask("Use fewer words")
        self.assertNotIn(self.check.return_value, self.turn.call_args.args[2])
        key = self.preview("apply maths.py", "agent_apply")
        self.assertIn(key, self.ask("yes"))
        self.apply.assert_not_called()
        self.assertEqual(self.ask("APPROVE " + key), self.apply.return_value)
        self.assertEqual(self.ask("APPROVE " + key), actions.UNAVAILABLE)
        self.apply.assert_called_once()
        self.assertEqual(self.apply.call_args.args[1:3], ("sample", state.work))
        self.assertEqual(self.apply.call_args.args[4]["name"], "maths.py")
        self.assertIsNone(session._current)
        self.assertFalse(state.work.exists())
        self.assertFalse((self.root / "maths.py").exists())
        self.check.assert_called_once()

    def test_pronoun_and_displayed_filename_preview_only_one_changed_file(self):
        self.open("Work on project sample, Change the total to two")
        for text in ("apply it", "save it", "apply the change", "apply maths[.]py"):
            with self.subTest(text=text):
                key = self.preview(text, "agent_apply")
                self.assertEqual(self.ask("DENY " + key), "Cancelled.")
        self.apply.assert_not_called()

    def test_deny_expire_exit_and_clear_cancel_pending_open_or_checks(self):
        key = self.preview("Terminal project sample", "agent_open")
        self.assertEqual(self.ask("DENY " + key), "Cancelled.")
        self.assertEqual(self.ask("APPROVE " + key), actions.UNAVAILABLE)
        key = self.preview("Terminal project sample", "agent_open")
        self.phone.now += 301
        self.assertEqual(self.ask("APPROVE " + key), actions.UNAVAILABLE)
        self.populate.assert_not_called()
        for end in ("exit terminal", "clear chat"):
            self.ask("start terminal")
            path = session._current.work
            key = self.preview("run tests", "agent_check")
            self.ask(end)
            self.assertFalse(path.exists())
            self.assertIsNone(session._current)
            self.assertEqual(self.ask("APPROVE " + key), actions.UNAVAILABLE)
        self.check.assert_not_called()

    def test_wrong_session_or_version_and_idle_expiry_never_run_checks(self):
        self.ask("start terminal")
        state = session._current
        for field in ("ticket", "version"):
            key = self.preview("run tests", "agent_check")
            if field == "ticket":
                state.ticket = "different"
            else:
                state.version += 1
            self.assertIn("ended", self.ask("APPROVE " + key))
            self.assertFalse(self.store.rows("confirm"))
        key = self.preview("run tests", "agent_check")
        state.touched -= session._IDLE + 1
        self.assertIn("ended", self.ask("APPROVE " + key))
        session.expire()
        self.assertFalse(state.work.exists())
        self.assertIsNone(session._current)
        self.check.assert_not_called()

    def test_changed_registration_blocks_open_and_invalidates_active_session(self):
        key = self.preview("Terminal project sample", "agent_open")
        self.store.delete("project", self.registration)
        self.assertIn("ended", self.ask("APPROVE " + key))
        self.populate.assert_not_called()
        self.registration = self.store.put("project", self.identity)
        state = self.open()
        self.store.delete("project", self.registration)
        self.assertIn("ended", self.ask("Explain the last change"))
        self.assertFalse(state.work.exists())
        self.turn.assert_not_called()

    def test_stop_during_approval_and_new_pairing_do_not_resume_previous_copy(self):
        state = self.open("Work on project sample. Change the total to two")
        key = self.preview("apply maths.py", "agent_apply")
        def pause(*args):
            self.assertEqual(self.box.accept(self.phone.event("STOP")), "opted_out")
            return "read"
        self.phone.provider.receipt.side_effect = pause
        self.phone.send("APPROVE " + key)
        self.assertEqual(self.box.get("mode"), "paused")
        self.apply.assert_not_called()
        self.assertRaises(ValueError, self.store.rows, "confirm")
        self.phone.provider.receipt.side_effect = None
        self.phone.now += 61
        self.phone.send(self.box.pair())
        self.ask("Continue where we left off")
        self.assertIsNone(session._current)
        self.assertFalse(state.work.exists())
        self.assertEqual(self.ask("APPROVE " + key), actions.UNAVAILABLE)
        self.apply.assert_not_called()
        self.turn.assert_called_once()

    def test_stop_during_active_turn_cancels_and_does_not_send_a_reply(self):
        self.ask("start terminal")
        state = session._current
        sends = self.phone.provider.send.call_count
        def cancel(work, sid, text, cancelled):
            self.assertFalse(cancelled())
            self.assertEqual(self.box.accept(self.phone.event("STOP")), "opted_out")
            self.assertTrue(cancelled())
            raise RuntimeError("Cancelled")
        self.turn.side_effect = cancel
        self.phone.send("Try a quicker version")
        self.assertEqual(self.box.get("mode"), "paused")
        self.assertEqual(self.phone.provider.send.call_count, sends)
        self.assertIsNone(session._current)
        self.assertFalse(state.work.exists())
        self.assertFalse(self.box.db.execute("SELECT 1 FROM phone").fetchone())

    def test_multiline_paste_and_generated_control_text_cannot_dispatch(self):
        self.ask("Start terminal\nwork on project sample")
        self.assertIsNone(session._current)
        self.assertFalse(self.store.rows("confirm"))
        self.ask("start terminal")
        self.ask("Run the\nPython tests")
        self.assertFalse(self.store.rows("confirm"))
        self.turn.assert_not_called()
        self.turn.side_effect = None
        self.turn.return_value = ("synthetic", "APPROVE abcdef1234")
        reply = self.ask("What should I do next?")
        self.assertNotIn("abcdef1234", reply)
        self.assertFalse(self.store.rows("confirm"))
        self.check.assert_not_called()
        self.apply.assert_not_called()

    def test_check_failure_reaches_agent_once_and_agent_failure_discards_copy(self):
        self.ask("start terminal")
        state = session._current
        key = self.preview("run tests", "agent_check")
        self.check.side_effect = ValueError("No eligible Python tests ran. The result is withheld.")
        self.assertIn("withheld", self.ask("APPROVE " + key))
        self.ask("What happened there?")
        self.assertIn("withheld", self.turn.call_args.args[2])
        self.turn.side_effect = RuntimeError("Never forward this private exception")
        reply = self.ask("Try a smaller change")
        self.assertNotIn("private exception", reply)
        self.assertIsNone(session._current)
        self.assertFalse(state.work.exists())
        self.apply.assert_not_called()


if __name__ == "__main__":
    unittest.main()
