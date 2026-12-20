"""All keys, accounts and event data in these tests are synthetic."""
from datetime import datetime, timedelta
from pathlib import Path
import os
import re
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import ANY, Mock, call, patch

sys.path.insert(0,str(Path(__file__).resolve().parent))
import organizer as org

SENDER="author@example.invalid"
TO="recipient@example.invalid"
SUBJECT="Meeting follow-up"
BODY='Literal " ; $(test) | & `code`'
DAY=datetime(2026,12,15)
NOW=DAY.replace(hour=8)
QUERY="UNTRUSTED FIXTURE"
def event(start,end,busy=True,title=QUERY):
    return dict(title=title,start=(DAY+timedelta(hours=start)).timestamp(),
                end=(DAY+timedelta(hours=end)).timestamp(),busy=busy,all=False)


class OrganizerTests(unittest.TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.output=self.root/"report"
        self.enterContext(patch.object(org,"ROOT",self.root))
        self.enterContext(patch.object(org.vault,"open_sealed",side_effect=AssertionError("No credentials")))
        self.signer=self.enterContext(patch.object(org,"_signer",return_value=org.Ed25519PrivateKey.generate()))
        self.tx=self.enterContext(patch.object(org,"_exchange"))
        self.tty=self.enterContext(patch.object(org.os,"isatty",return_value=True))
        self.enterContext(patch.object(org,"_run_cmd",side_effect=AssertionError("No native apps")))

    def run_report(self,kind,query):
        return org.run(kind,query,self.output,lambda:False)

    def test_calendar_merged_overlap_and_free(self):
        data=dict(rows=[event(8,11),event(10,12),event(13,14,False),event(15,19)])
        status,hits=org._calendar(data,DAY,DAY+timedelta(days=1),"",NOW)
        self.assertIn("12:00-15:00",status)
        self.assertNotIn(QUERY,status)
        self.assertEqual(len(hits),4)
        self.assertIn(QUERY,hits[0])
        self.assertIn("none",org._calendar(dict(rows=[event(-1,24)]),DAY,
                              DAY+timedelta(days=1),"",NOW)[0])

    def test_calendar_prevents_past_times(self):
        self.assertEqual(org._windows(DAY,DAY.replace(hour=14,second=1),[]),"14:01-17:00")
        self.assertEqual(org._windows(DAY,DAY.replace(hour=16,minute=31),[]),"none")
        self.assertEqual(org._windows(DAY,DAY.replace(hour=18),[]),"none")
        self.assertEqual(org._windows(DAY,NOW,[(NOW,DAY.replace(hour=16,minute=30))]),"16:30-17:00")

    def test_calendar_query_and_dates(self):
        self.assertEqual(org._interval("today",NOW)[0],DAY)
        self.assertEqual(org._interval("tomorrow",NOW)[0],DAY+timedelta(days=1))
        self.assertEqual(org._interval("2026-12-17",NOW)[0],DAY+timedelta(days=2))
        start,end,term=org._interval("fixture",NOW)
        status,rows=org._calendar(dict(rows=[event(10,11),event(9,14,title="Different")]),
                                  start,end,term,NOW)
        self.assertEqual(len(rows),1)
        self.assertNotIn(QUERY,status)
        self.assertNotIn("Open blocks",status)
        self.assertIn("valid calendar",self.run_report("calendar","9999-12-30"))
        self.tx.assert_not_called()

    def test_calendar_response_excludes_titles_and_queries(self):
        self.tx.return_value={"state":"ok","rows":[]}
        status=self.run_report("calendar","tomorrow")
        self.assertIn("09:00-17:00",status)
        self.assertTrue(self.output.exists())
        self.assertLess(len(status),400)
        self.assertNotIn("tomorrow",repr(self.tx.call_args))
        self.assertNotIn("grant",self.tx.call_args.kwargs)

    def test_mail_only_counts_and_private_header_report(self):
        self.tx.return_value=dict(state="ok",total=2,rows=[
            dict(subject=QUERY+"\x1b\n\u202e",sender=SENDER,date=DAY.timestamp(),read=False),
            dict(subject="another",sender=TO,date=DAY.timestamp(),read=True)])
        status=self.run_report("mail","unread")
        self.assertIn("1 matches",status)
        self.assertNotIn("unread",repr(self.tx.call_args))
        self.assertNotIn(QUERY,status)
        self.assertNotIn(SENDER,status)
        self.assertIn(QUERY,self.output.read_text())
        self.assertNotIn(TO,self.output.read_text())
        self.assertNotIn("\x1b",self.output.read_text())
        self.assertNotIn("\u202e",self.output.read_text())
        self.assertEqual(self.output.stat().st_mode & 0o777,0o600)

    def test_mail_search_confined_to_local_headers(self):
        rows=[dict(subject=QUERY,sender=SENDER,date=NOW.timestamp(),read=True)]*100
        status=self.run_report("mail"," ")  # invalid
        self.tx.assert_not_called()
        self.tx.return_value=dict(state="ok",total=105,rows=rows)
        status=self.run_report("mail","FiXtUrE")
        self.assertIn("100 headers of 105",status)
        self.assertNotIn("fixture",repr(self.tx.call_args).lower())
        self.assertLess(len(status),400)

    def test_no_remote_grants(self):
        for state in ("closed","unavailable","denied",None):
            self.tx.return_value=dict(state=state)
            self.run_report("mail","query")
            self.assertFalse(self.output.exists())
        for kind in ("submit","authorize","senders","health",None):
            self.run_report(kind,"anything")
        self.assertEqual(self.tx.call_count,4)
        for c in self.tx.call_args_list:
            self.assertEqual(c.args,("mail",))
            self.assertNotIn("grant",c.kwargs)

    def test_invalid_inputs_and_cancel(self):
        for query in ("a"*121, "", None, "bad\x00", "bad\nname", "bad\u202e"):
            self.run_report("mail",query)
        org.run("calendar","today",self.output,lambda:True)
        self.tx.assert_not_called()
        self.tx.return_value=dict(state="ok",rows=[])
        org.run("calendar","today",self.output,Mock(side_effect=[False,True]))
        self.assertFalse(self.output.exists())

    def test_reject_links_and_deny_non_private_folder(self):
        other=self.root/"other"
        self.output.symlink_to(other)
        self.run_report("mail","inbox")
        self.assertFalse(other.exists())
        self.output.unlink()
        self.root.chmod(0o755)
        self.run_report("mail","inbox")
        self.tx.assert_not_called()

    def test_bad_source_or_error_never_reports_zero_busy(self):
        self.tx.return_value=dict(state="ok",rows=[{"title":QUERY}])
        status=self.run_report("calendar","today")
        self.assertIn("unavailable",status)
        self.assertNotIn("Open blocks",status)
        self.tx.side_effect=TimeoutError(QUERY)
        self.assertNotIn(QUERY,self.run_report("mail","inbox"))
        self.assertFalse(self.output.exists())

    def test_authorization_foreground_only(self):
        self.tty.return_value=False
        self.assertIn("Terminal",org.authorize("calendar"))
        self.assertRaises(ValueError,org.set_sender,SENDER)
        self.tx.assert_not_called()
        self.tty.return_value=True
        self.tx.return_value=dict(state="authorized")
        self.assertIn("verified",org.authorize("mail"))
        self.tx.assert_called_once_with("mail",True)

    def test_single_sender_submission_literal_parameters(self):
        self.tx.side_effect=[dict(state="ok",addresses=[SENDER]),dict(state="submitted")]
        self.assertTrue(org.send_mail(SENDER,TO,SUBJECT,BODY))
        self.assertEqual(self.tx.call_args_list,[call("senders"),call("submit",fields=[SENDER,TO,SUBJECT,BODY],cancelled=ANY)])
        self.assertNotIn(BODY,org._SWIFT)

    def test_stop_during_sender_check_cancels_submission(self):
        self.tx.return_value=dict(state="ok",addresses=[SENDER])
        stopped=Mock(side_effect=[False,True])
        with self.assertRaises(RuntimeError):
            org.send_mail(SENDER,TO,SUBJECT,BODY,cancelled=stopped)
        self.tx.assert_called_once_with("senders")

    def test_no_implicit_default_or_ambiguous_sender(self):
        for addresses in ([SENDER,SENDER],[SENDER,TO],[],["bad"]):
            self.tx.return_value=dict(state="ok",addresses=addresses)
            self.assertRaises(ValueError,org.prepare_mail,TO,SUBJECT,BODY)
        self.tx.return_value=dict(state="ok",addresses=[TO])
        self.assertRaises(RuntimeError,org.send_mail,SENDER,TO,SUBJECT,BODY)
        self.assertTrue(all(item==call("senders") for item in self.tx.call_args_list))

    def test_explicit_pin_requires_verified_sender_and_tamper_detection(self):
        self.tx.return_value=dict(state="ok",addresses=[SENDER,TO])
        self.assertIn("Verified",org.set_sender(SENDER))
        self.assertEqual(org.prepare_mail(TO,SUBJECT,BODY),SENDER)
        path=self.root/"mail.sender"
        self.assertNotIn(SENDER.encode(),path.read_bytes())
        self.assertEqual(path.stat().st_mode & 0o777,0o600)
        path.write_bytes(path.read_bytes()[:-1])
        self.assertRaises(ValueError,org.prepare_mail,TO,SUBJECT,BODY)

    def test_no_recipient_expansion_and_no_resubmit(self):
        for invalid in (TO+","+SENDER,"\nBcc: "+SENDER,"Name <"+TO+">","a..b@example.invalid",TO+";"):
            self.assertRaises(ValueError,org.prepare_mail,invalid,SUBJECT,BODY)
        self.assertRaises(ValueError,org.prepare_mail,TO,SUBJECT+"\rX-Injected: value",BODY)
        self.assertRaises(ValueError,org.prepare_mail,TO,SUBJECT,"x"*191)
        self.tx.assert_not_called()
        self.tx.side_effect=[dict(state="ok",addresses=[SENDER]),TimeoutError(QUERY)]
        with self.assertRaisesRegex(RuntimeError,"unconfirmed"):
            org.send_mail(SENDER,TO,SUBJECT,BODY)
        self.assertEqual(self.tx.call_count,2)


@unittest.skipUnless(os.environ.get("ICARUS_ORGANIZER_TEST_NATIVE")=="1" and sys.platform=="darwin",
                     "Opt-in compiler and isolated app test")
class NativeProbe(unittest.TestCase):
    def test_compiled_identity_and_fresh_challenge(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(org,"ROOT",Path(tmp).resolve()), \
             patch.object(org,"BUNDLE","local.icarus.organizer.probe"), \
             patch.object(org,"_signer",return_value=org.Ed25519PrivateKey.generate()), \
             patch.object(org.vault,"open_sealed",side_effect=AssertionError("No credentials")):
            org.prepare()
            org.prepare()
            self.assertEqual(org._exchange("health"),dict(state="ready"))
            self.assertFalse(tuple(org.ROOT.glob("q*")))
            # A different caller can't authenticate, even if they launch the real helper.
            exe=org._validate(org._signer())
            with patch.object(org,"_validate",return_value=exe), \
                 patch.object(org,"_signer",return_value=org.Ed25519PrivateKey.generate()):
                with self.assertRaises(ValueError):
                    org._exchange("health")
            # Compile fixed AppleScript without ever executing the scripts.
            for idx,source in enumerate(re.findall('"""(.*?)"""',org._SWIFT,re.S)):
                subprocess.run(["/usr/bin/osacompile","-l","AppleScript","-o",
                              str(org.ROOT/(str(idx)+".scpt")),"-"],input=source.encode(),
                              capture_output=True,timeout=10,check=True)
            (org.ROOT/"organizer.signature").write_bytes(b"tampered")
            with self.assertRaises(Exception):
                org._exchange("health")
