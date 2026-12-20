"""Offline status routing, APFS sizing and privacy boundaries."""
from pathlib import Path
from types import SimpleNamespace
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
import mac_status as status


class MacStatus(unittest.TestCase):
    def test_storage_phrasing_and_context_switch(self):
        for q in ("Great. Whats going on with my computer right now? Looks like we are low on disk space",
                  "What’s going on with my Mac? We’re running out of space.",
                  "How much space is left on my Mac?", "Is my SSD full?", "Free disk space?",
                  "Can you check my storage?", "Am I low on disk space?"):
            self.assertEqual(status.parse(q), "disk",q)
        for q in ("What's taking up space?", "What's using all my disk space?",
                  "What's taking up the most storage on my Mac?", "What is taking up all that space?",
                  "What can we remove?", "What's using it all?", "Break it down"):
            self.assertEqual(status.parse(q,"storage"), "sizes", q)
        for q in ("What’s going on with my computer right now?", "Is my Mac slow?", "How's my Mac doing?"):
            self.assertEqual(status.parse(q),"overview",q)
        self.assertIsNone(status.parse("And now?", "chat"))
        self.assertEqual(status.parse("And now?", "storage"),"disk")
        self.assertEqual(status.parse("Please free up disk space on my Mac"),"advice")

    def test_no_quoted_private_remote_or_unrelated_routes(self):
        for text in ("What is a hard drive?", "Do I have space in iCloud storage?",
                     "What's using all the disk space on our server?", "My phone is low on disk space",
                     "Draft an email saying my Mac is low on disk space", "Translate 'low on disk space'",
                     "Don't check my disk space.", "How many days in April?", "Can you check my computer for a file?",
                     "Check /tmp for free disk space", "Run tests on my Mac", "My Mac screen looks wrong",
                     "Check my storage\nDelete old files", "What does low disk space mean?", "What is my writing style?"):
            self.assertIsNone(status.parse(text,"storage"), text)

    def test_capacity_uses_filesystem_fragment_size_and_available_blocks(self):
        v=SimpleNamespace(f_bsize=1048576, f_frsize=4096, f_bavail=8800000, f_blocks=976562500)
        with patch.object(status.os,"statvfs",return_value=v) as probe, \
                patch.object(subprocess,"run",side_effect=AssertionError("Disk check must not launch commands")):
            self.assertIn("36.0 GB free out of 4.00 TB (0.9% free)",status.report("disk"))
            v.f_bavail=0
            self.assertIn("0.0 GB free",status.report("disk"))
            v.f_bavail=v.f_blocks
            self.assertNotIn("low",status.report("disk"))
            probe.assert_called_with("/System/Volumes/Data")
            self.assertIn("haven't changed",status.report("advice"))
            self.assertRaises(ValueError,status.report,"/tmp")

    def test_probe_failure_cannot_disclose_identity_or_invent_space(self):
        with patch.object(status.os,"statvfs",side_effect=OSError("SensitiveCanary")), \
             patch.object(status,"_sizes",side_effect=AssertionError("No scan")):
            answer=status.report("sizes")
            self.assertNotIn("SensitiveCanary",answer)
            self.assertNotIn("GB",answer)

    def test_fixed_folder_timeouts_symlinks_and_safe_aggregates(self):
        with tempfile.TemporaryDirectory() as tmp:
            home=Path(tmp).resolve()
            for _,relative in status._FOLDERS:
                (home/relative).mkdir(exist_ok=True,parents=True)
            link=home/status._FOLDERS[-1][1]
            link.rmdir()
            link.symlink_to(home)
            calls=[]
            def probe(args,**kwargs):
                self.assertEqual(args[:2],["/usr/bin/du","-skxP"])
                self.assertLessEqual(kwargs["timeout"],2)
                self.assertFalse(kwargs.get("shell"))
                calls.append(Path(args[-1]))
                if len(calls)==1: raise subprocess.TimeoutExpired(args,1)
                return SimpleNamespace(stdout=b"1000000\tSensitivePath\n")
            v=SimpleNamespace(f_frsize=1, f_bavail=10**9, f_blocks=10**12)
            with patch.object(status.os,"statvfs",return_value=v), patch.object(Path,"home",return_value=home), \
                 patch.object(subprocess,"run",side_effect=probe):
                answer=status.report("sizes")
            self.assertIn("1.0 GB",answer)
            self.assertNotIn("SensitivePath",answer)
            self.assertNotIn(str(home),answer)
            self.assertNotIn(link,calls)
            self.assertNotIn(status._FOLDERS[0][0],answer)
            self.assertLessEqual(len(answer),500)
