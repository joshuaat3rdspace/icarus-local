"""Fixture-only host measurements. No host probes, model, network or user files."""
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import mac_status as status


class HostMetrics(unittest.TestCase):
    def setUp(self):
        self.volume = SimpleNamespace(f_frsize=1, f_bsize=4096, f_blocks=4*10**12, f_bavail=36*10**9)
        self.disk = self.enterContext(patch.object(status.os, "statvfs", return_value=self.volume))
        self.run = self.enterContext(patch.object(subprocess, "run", side_effect=self.probe))
        self.enterContext(patch.object(status, "_sizes", side_effect=AssertionError("No directory scans")))
        self.enterContext(patch.object(status.os, "getloadavg", return_value=(3.4, 2.0, 1.1)))
        self.enterContext(patch.object(status.os, "cpu_count", return_value=8))
        self.enterContext(patch.object(status.time, "time", return_value=1700000000))
        self.results = {
            "batt": b"Now drawing from 'Battery Power'\n -InternalBattery-0 (id=987654) "
                    b"73%; discharging; 4:16 remaining present: true\n",
            "kern.boottime": b"{ sec = 1699909940, usec = 21844 } date omitted\n",
            "hw.memsize": b"68719476736\n",
            "vm.swapusage": b"total = 4096.00M  used = 1536.00M  free = 2560.00M  (encrypted)\n",
        }

    def probe(self, args, **opts):
        expected = ["/usr/bin/pmset", "-g", "batt"] if args[-1] == "batt" else [
            "/usr/sbin/sysctl", "-n", args[-1]]
        self.assertEqual(args, expected)
        self.assertLessEqual(opts["timeout"], 2)
        self.assertEqual(opts["cwd"], "/")
        self.assertEqual(opts["env"], {"PATH": "/usr/bin:/bin", "LC_ALL": "C"})
        self.assertFalse(opts.get("shell"))
        self.assertTrue(opts["check"])
        self.assertEqual(opts["stdin"], subprocess.DEVNULL)
        self.assertEqual(opts["stderr"], subprocess.DEVNULL)
        return SimpleNamespace(stdout=self.results[args[-1]])

    def report(self, kind, text=""):
        message = status.report(kind, text)
        self.assertTrue(message.isprintable())
        self.assertLess(len(message), 500)
        self.assertNotIn("SensitiveCanary", message)
        return message

    def test_decimal_input_calls_only_statvfs_and_reads_fresh_space(self):
        for q in ("Do I have enough free disk space to install a 50GB app?",
                  "Is there room for 50 gigabytes?", "Can I download 50 gigs?",
                  "Can you check if there's space for 50 GB on my Mac?",
                  "Will a 50-gigabyte file fit?", "Will 50000 MB fit?"):
            with self.subTest(q=q):
                self.assertEqual(status.parse(q), "disk")
                self.assertTrue(status.is_fit_question(q))
                self.assertTrue(self.report("disk", q).startswith("No."))
        text = "Do I have room for a 50 GB download?"
        self.assertIn("14.00 GB short", self.report("disk", text))
        self.volume.f_bavail = 60*10**9
        self.assertIn("10.00 GB left", self.report("disk", text))
        self.assertIn("extra space", self.report("disk", text))
        self.disk.assert_called_with("/System/Volumes/Data")
        self.run.assert_not_called()

    def test_byte_precision_binary_and_decimal_units(self):
        self.volume.f_bavail = 50*10**9
        self.assertIn("no space left", self.report("disk", "Will 50GB fit?"))
        self.assertTrue(self.report("disk", "Will 50 GiB fit?").startswith("No."))
        self.assertIn("0.95 TB short", self.report("disk", "Will 1 TB fit?"))
        self.volume.f_bavail = 2**39
        for amount in ("0.5 TiB", "512 GiB", "512 gibibytes", "524288 MiB"):
            with self.subTest(amount=amount):
                self.assertIn("no space left", self.report("disk", f"Will {amount} fit?"))
        self.volume.f_bavail -= 1
        self.assertIn("1 byte short", self.report("disk", "Will 512 GiB fit?"))
        self.volume.f_bavail = 1181116006
        self.assertTrue(self.report("disk", "Will 1.1 GiB fit?").startswith("No."))
        self.volume.f_bavail += 1
        self.assertTrue(self.report("disk", "Will 1.1 GiB fit?").startswith("Yes"))

    def test_ambiguous_or_invalid_size_never_guesses(self):
        for request in ("50 GB or 60 GB", "10-20 GB", "2 files of 20GB each", "two 20 GB files",
                        "20GB plus 2TB", "0 GB", "-1 GB", "1,5 GB", "2e3 GB", "12.0.5GB"):
            question = f"Is there room for {request}?"
            with self.subTest(request=request):
                self.assertTrue(status.is_fit_question(question))
                answer = self.report("disk", question)
                self.assertIn("single file size", answer)
                self.assertNotRegex(answer, r"^(?:Yes|No)\b")

    def test_no_quantity_and_scoped_short_followup(self):
        for query in ("How many gigs can I still fit on this computer?", "How much GB is free?"):
            self.assertFalse(status.is_fit_question(query))
            self.assertEqual(status.parse(query), "disk")
            answer = self.report("disk", query)
            self.assertIn("36.0 GB free", answer)
            self.assertNotIn("single file size", answer)
        query = "What about 10 GB?"
        self.assertTrue(status.is_fit_question(query))
        self.assertIsNone(status.parse(query))
        self.assertIsNone(status.parse(query, "chat"))
        self.assertEqual(status.parse(query, "storage"), "disk")
        self.assertIn("26.00 GB left", self.report("disk", query))

    def test_unrelated_requests_never_relax_install_guard(self):
        for text in ("Can you install a 50GB app?", "Please download a 50 GB file if I have enough space",
                     "Install 50 GB now", "Do I have space for 50GB on my external drive?",
                     "Will 50 GB fit in iCloud?", "Can I download 50 GB from my server?",
                     "What does 50GB mean?", "Is 50 GB enough RAM?", "Is my data plan 50 GB?",
                     "Please write a draft asking if 50 GB will fit",
                     'Translate "Can I download 50 GB?"', "Is there space for 10GB? Then install it",
                     "Will 5 GB fit on my phone?", "Will 30 GB fit?\ninstall X", None, 42):
            with self.subTest(text=text):
                self.assertFalse(status.is_fit_question(text))
                self.assertIsNone(status.parse(text))
        self.disk.assert_not_called()
        self.run.assert_not_called()

    def test_battery_reports_only_level_state_and_known_power_source(self):
        answer = self.report("battery", "SensitiveCanary")
        self.assertIn("73%, discharging", answer)
        self.assertIn("Battery Power", answer)
        self.assertNotIn("987654", answer)
        self.results["batt"] = b"Now drawing from 'AC Power'\n"
        self.assertIn("no built-in battery", self.report("battery"))
        self.results["batt"] += b"-InternalBattery-0 100%; charged; SensitiveCanary"
        self.assertIn("100%, charged", self.report("battery"))
        self.results["batt"] = b"-InternalBattery-0 101%; bad; SensitiveCanary"
        self.assertIn("couldn't verify", self.report("battery"))
        self.disk.assert_not_called()

    def test_uptime_is_duration_and_never_boot_timestamp(self):
        message = self.report("uptime")
        self.assertIn("1d 1h 1m", message)
        self.assertNotIn("1699909940", message)
        self.results["kern.boottime"] = b"{ sec = 1699999990, usec = 20 }"
        self.assertIn("less than a minute", self.report("uptime"))
        self.results["kern.boottime"] = b"{ sec = 1700000001, usec = 20 }"
        self.assertIn("couldn't verify", self.report("uptime"))
        self.disk.assert_not_called()

    def test_physical_memory_and_swap_with_no_pressure_claim(self):
        answer = self.report("memory")
        self.assertIn("64 GiB physical RAM", answer)
        self.assertIn("1.50 GiB of 4.00 GiB", answer)
        self.assertIn("Activity Monitor", answer)
        self.assertIn("don't measure memory pressure", answer)
        self.results["vm.swapusage"] = b"total = 0.00M used = 0.00M free = 0.00M"
        self.assertIn("No swap allocated", self.report("memory"))
        self.results["vm.swapusage"] = b"total = 1M used = 9M free = 0M"
        answer = self.report("memory")
        self.assertIn("unavailable", answer)
        self.assertIn("64 GiB", answer)
        self.disk.assert_not_called()

    def test_overview_load_and_partial_failure(self):
        answer = self.report("overview")
        self.assertIn("36.0 GB free", answer)
        self.assertIn("3.4 on 8 logical CPUs", answer)
        self.disk.side_effect = OSError("SensitiveCanary")
        self.assertIn("3.4 on 8 logical CPUs", self.report("overview"))
        self.assertIn("couldn't measure", self.report("disk", "Will 50 GB fit?"))
        with patch.object(status.os, "getloadavg", return_value=(float("nan"), 0, 0)):
            self.assertIn("load unavailable", self.report("overview"))
        self.run.assert_not_called()

    def test_timeouts_and_malformed_data_never_leak_details(self):
        for error in (subprocess.TimeoutExpired("SensitiveCanary", 2),
                      OSError("SensitiveCanary"), subprocess.CalledProcessError(1, "SensitiveCanary"),
                      SimpleNamespace(stdout=b"SensitiveCanary\xff"), SimpleNamespace(stdout=b"x"*4097)):
            self.run.side_effect = error if isinstance(error, Exception) else None
            self.run.return_value = error
            for kind in ("battery", "memory", "uptime"):
                self.assertEqual(status.parse(kind), kind)
                answer = self.report(kind)
                self.assertRegex(answer, "unavailable|couldn't verify")


if __name__ == "__main__":
    unittest.main()
