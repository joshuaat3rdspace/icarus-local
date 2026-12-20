"""Exercise the complete dispatch and approval path, without network or live tools."""
from pathlib import Path
import subprocess
import sys
import unittest
import tempfile
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parent))
import test_boundaries as base
import assistant
import actions
import requests_local
import diagnostics
import media_jobs


class LongInput(unittest.TestCase):
    def test_slow_reader_receives_all_bytes(self):
        with tempfile.TemporaryDirectory() as tmp:
            cli=Path(tmp)/"fixture"
            cli.write_text("#!/bin/sh\nsleep 1.2\nwc -c\n")
            cli.chmod(0o700)
            with patch.object(assistant.worker,"_LAUNCHER",cli),patch.object(assistant.worker,"_TIMEOUT",10):
                result=assistant.worker._invoke(b"a"*110000,[],64,lambda:False)
            self.assertEqual(int(result),110000)


class Routes(unittest.TestCase):
    setUp=base.ApprovalBoundaries.setUp
    send=base.ApprovalBoundaries.send
    event=base.ApprovalBoundaries.event
    reply=base.ApprovalBoundaries.reply

    def test_local_error_does_not_unpair_or_destroy_notes(self):
        self.send("Remember I like short answers")
        with patch.object(assistant,"_catalog",side_effect=subprocess.TimeoutExpired("test",10)):
            self.send("List my roles")
        self.assertIn("did not finish",self.reply())
        self.assertEqual(self.box.get("mode"),"active")
        self.assertEqual(len(self.store.rows("note")),1)

    def test_maximum_preview_fits(self):
        text=actions.propose(self.store,dict(mid=base.uid()),"desktop",{},"A"*397)
        self.assertIn("APPROVE ",text)
        self.assertLessEqual(len(text),500)

    def test_plain_language_email_needs_exact_approval(self):
        self.send("Could you send an email to alice@example.org with subject Arrival and body Running late.")
        key,item=self.store.rows("confirm")[0]
        self.assertEqual(item["values"]["body"],"Running late.")
        self.assertEqual(item["values"]["subject"],"Arrival")
        self.assertIn("alice@example.org",self.reply())
        self.submit.assert_not_called()
        self.send("DENY "+key)
        self.send("APPROVE "+key)
        self.submit.assert_not_called()

    def test_guide_only_for_setup(self):
        self.send("Update yourself")
        self.assertIn("Terminal",self.reply())
        self.assertEqual(self.store.rows("confirm"),[])
        self.assertEqual(self.store.rows("review"),[])

    def test_capability_queries_and_supervised_routes(self):
        for text in ("Can you see Chrome?", "Are you connected to Chrome?", "Check your Chrome status"):
            self.assertTrue(assistant.allowed(text))
            self.assertEqual(assistant._request(text),("diagnostics","chrome"))
        self.assertEqual(assistant._request("Can you access my email?"),("brain","help"))
        self.assertEqual(assistant._request("Work in my browser to check weather"),("browser","check weather"))
        self.assertNotEqual(assistant._request("Capture this idea for later")[0],"capture")

    def test_local_only_research_never_goes_public(self):
        for q in ("Research project work offline only","Research locally about the tides",
                  "Research weather without internet","Research off-line climate models"):
            self.send(q)
            self.assertIn("kept this offline",self.reply())
        self.model.assert_not_called()

    def test_diagnostics_confirmed_and_replay_blocked(self):
        with patch.object(diagnostics,"propose",return_value=({"check":"doctor"},"Run a health check.")), \
             patch.object(diagnostics,"execute",return_value="Healthy.") as run:
            self.send("Check Icarus health")
            key,item=self.store.rows("confirm")[0]
            self.assertEqual(item["kind"],"diagnostics")
            run.assert_not_called()
            self.send("APPROVE "+key)
            self.assertEqual(self.reply(),"Healthy.")
            self.send("APPROVE "+key)
            run.assert_called_once()
        self.model.assert_not_called()

    def test_untrusted_or_quoted_tasks_cannot_trigger_capabilities(self):
        self.send("Share Are there any new emails?")
        self.send('Explain the phrase “check my calendar”')
        self.send("Draft a note saying run the Icarus tests")
        self.assertEqual(self.store.rows("confirm"),[])
        self.assertEqual(self.store.rows("report"),[])
        self.assertEqual(self.model.call_count,3)

    def test_approved_capture_is_local_only_screened_and_cleaned(self):
        paths=[]
        def shot(argv,**kwargs):
            path=Path(argv[-1])
            self.assertEqual(path.name,"source.png")
            paths.append(path)
            path.write_bytes(b"synthetic")
            return subprocess.CompletedProcess(argv,0)
        with patch.object(subprocess,"run",side_effect=shot), \
             patch.object(media_jobs,"_run",return_value="Verification number is 4321.") as analyze:
            self.send("What is on my screen?")
            key,item=self.store.rows("confirm")[0]
            self.assertEqual(item["kind"],"capture")
            self.assertFalse(paths)
            self.send("APPROVE "+key)
            self.assertEqual(analyze.call_args.args[2],"source.png")
            self.assertNotIn("4321",self.reply())
            self.assertFalse(paths[0].exists())
        self.assertEqual(self.store.rows("turn"),[])

    def test_scope_and_negative_calendar_or_mail_read(self):
        with patch.object(assistant,"_report",return_value="Report ready.") as report:
            self.send("Could you check my calendar tomorrow?")
            self.assertEqual(report.call_args.args[1:3],("calendar","tomorrow"))
            self.send("When am I free on 2027-03-15?")
            self.assertEqual(report.call_args.args[1:3],("calendar","2027-03-15"))
            self.send("Do I have any new emails?")
            self.assertEqual(report.call_args.args[1:3],("mail","unread"))
            self.send("What if I do not want to check my calendar?")
            self.assertEqual(report.call_count,3)

    def test_workspace_rechecks_and_has_no_file_choice_from_model(self):
        spec=dict(alias="demo",root={"name":"demo"},files={"main.py":"invalid"},question="Explain change")
        with patch.object(self.store,"roots",return_value={"demo":spec["root"]}), \
             patch.object(self.store,"root",return_value=Path("/fixture")), \
             patch.object(requests_local.project,"_source",return_value="changed"):
            result=requests_local.execute(self.store,"workspace",spec,lambda:False)
        self.assertIn("changed",result)
        self.model.assert_not_called()

    def test_paid_question_is_not_rewritten_and_can_be_cancelled(self):
        with patch.object(requests_local,"_profile",return_value="sample"), \
             patch.object(requests_local,"_ergo") as ask:
            self.send("Ask Ergo to explain how rainbows form.")
            key,item=self.store.rows("confirm")[0]
            self.assertEqual(item["values"]["question"],"explain how rainbows form.")
            self.assertIn("AWS charges",self.reply())
            self.send("DENY "+key)
            self.send("APPROVE "+key)
            ask.assert_not_called()
