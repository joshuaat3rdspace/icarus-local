"""Exercise the actual macOS profile using only disposable synthetic projects."""
import os
from pathlib import Path
import sys
import tempfile
import textwrap
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import agent_checks as checks


@unittest.skipUnless(sys.platform == "darwin", "macOS containment checks")
class OfflineDiscovery(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir="/private/tmp")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.work = self.root / "work"
        self.work.mkdir(mode=0o700)

    def file(self, name, body):
        target = self.work / name
        target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        target.write_text(textwrap.dedent(body), encoding="utf-8")
        return target

    def check(self, cancelled=lambda: False, *, baseline=None):
        return checks.run(self.work, cancelled, baseline=baseline)

    def test_import_local_and_nested_tests_without_touching_first_copy(self):
        self.file("maths.py", "def double(x): return x * 2")
        self.file("tests/__init__.py", "")
        self.file("tests/test_example.py", """
            import unittest, maths
            class Example(unittest.TestCase):
                def test_one(self): self.assertEqual(maths.double(2), 4)
                def test_two(self): self.assertEqual(maths.double(3), 6)
        """)
        expected = {p:p.read_bytes() for p in self.work.rglob("*.py")}
        self.assertEqual(self.check(), "2 Python tests passed in an offline sandbox.")
        self.assertEqual({p:p.read_bytes() for p in self.work.rglob("*") if p.is_file()}, expected)

    def test_nested_project_discovery_uses_synthetic_empty_markers_only_in_sandbox(self):
        baseline = {
            "maths.py": "def double(x): return x + 2\n",
            "tests/unit/test_maths.py": (
                "import unittest, maths\n"
                "from pathlib import Path\n"
                "class Example(unittest.TestCase):\n"
                "    def test_edit(self): self.assertEqual(maths.double(3), 6)\n"
                "    def test_package(self):\n"
                "        for folder in ('tests', 'tests/unit'):\n"
                "            self.assertEqual((Path(folder) / '__init__.py').read_bytes(), b'')\n"),
        }
        self.file("maths.py", "def double(x): return x * 2\n")
        self.file("tests/unit/test_maths.py", baseline["tests/unit/test_maths.py"])
        self.assertEqual(self.check(baseline=baseline), "2 Python tests passed in an offline sandbox.")
        self.assertFalse(list(self.work.rglob("__init__.py")))
        self.assertEqual(len(baseline), 2)

    def test_exact_original_python_test_inventory_required_before_launch(self):
        source = "import unittest\nclass K(unittest.TestCase):\n def test_a(self): pass\n"
        original = self.file("test_original.py", source)
        baseline = {original.name: source}
        with patch.object(checks, "_invoke") as child:
            for name in ("test_generated.py", "testMore.py", "other_test.py", "tests/unit/helper.py",
                         "tests/__init__.py", "pkg/__init__.py", "fixtures/case.py"):
                with self.subTest(name=name):
                    added = self.file(name, "pass\n")
                    with self.assertRaisesRegex(ValueError, "added, removed or changed"):
                        self.check(baseline=baseline)
                    added.unlink()
            original.write_bytes(source.replace("\n", "\r\n").encode())
            with self.assertRaisesRegex(ValueError, "added, removed or changed"):
                self.check(baseline=baseline)
            original.unlink()
            with self.assertRaisesRegex(ValueError, "added, removed or changed"):
                self.check(baseline=baseline)
            child.assert_not_called()

    def test_project_with_no_tests_cannot_substitute_a_generated_test(self):
        self.file("test_generated.py", "import unittest\nclass K(unittest.TestCase):\n def test_a(self): pass")
        with patch.object(checks, "_invoke") as child:
            for before in ({}, {"maths.py": "pass"}, {"test_generated.py": None}, []):
                with self.assertRaisesRegex(ValueError, "withheld"):
                    self.check(baseline=before)
            child.assert_not_called()
        self.assertEqual(self.check(), "1 Python test passed in an offline sandbox.")

    def test_package_hook_never_imported_even_if_present_in_snapshot(self):
        init = self.file("tests/__init__.py", "raise RuntimeError('unexpected package hook')")
        case = self.file("tests/test_example.py", "import unittest\nclass K(unittest.TestCase):\n def test_a(self): pass")
        tests = {"tests/test_example.py": case.read_text()}
        with patch.object(checks, "_invoke") as child:
            for before in (None, tests, {**tests, "tests/__init__.py": ""},
                           {**tests, "tests/__init__.py": init.read_text()}):
                with self.assertRaisesRegex(ValueError, "withheld"):
                    self.check(baseline=before)
            child.assert_not_called()

    def test_actual_sandbox_blocks_external_reads_writes_environment_children_and_network(self):
        marker = self.root / "outside.txt"
        marker.write_text("disposable")
        self.file("ignored.txt", "also disposable")
        self.file("test.py", f"""
            import os, socket, subprocess, sys, unittest
            from pathlib import Path
            class Fence(unittest.TestCase):
                def test_read(self):
                    with self.assertRaises(PermissionError):
                        Path({str(marker)!r}).read_text()
                    with self.assertRaises(PermissionError):
                        Path({str(self.work / 'test.py')!r}).read_text()
                    self.assertFalse(Path("ignored.txt").exists())
                def test_write(self):
                    with self.assertRaises(PermissionError):
                        Path("output").write_text("x")
                    with self.assertRaises(PermissionError):
                        Path({str(marker)!r}).write_text("blocked")
                def test_initialization(self):
                    self.assertNotIn("ICARUS_DUMMY", os.environ)
                    self.assertTrue(sys.flags.isolated and sys.flags.no_site)
                    self.assertFalse(any("site-packages" in p for p in sys.path))
                    self.assertEqual(Path.cwd(), Path(os.environ["HOME"]))
                def test_children(self):
                    with self.assertRaises(OSError):
                        subprocess.run(["/usr/bin/true"], check=True)
                    with self.assertRaises(OSError):
                        subprocess.run([sys.executable, "-ISB", "-c", "pass"], check=True)
                def test_network(self):
                    with self.assertRaises(PermissionError):
                        with socket.socket() as sock:
                            sock.bind(("127.0.0.1", 0))
        """)
        with patch.dict(os.environ, ICARUS_DUMMY="only-for-this-test"):
            self.assertEqual(self.check(), "5 Python tests passed in an offline sandbox.")
        self.assertEqual(marker.read_text(), "disposable")

    def test_untrusted_output_never_reported(self):
        self.file("test_result.py", """
            import os, sys, unittest
            print("UNTRUSTED" * 100000)
            os.write(2, b"UNTRUSTED")
            class Example(unittest.TestCase):
                def test_fails(self): self.fail("UNTRUSTED")
                def test_raises(self): raise RuntimeError("UNTRUSTED")
                @unittest.skip("UNTRUSTED")
                def test_skipped(self): pass
        """)
        with self.assertRaisesRegex(ValueError, "ran 3. Failures 1, errors 1, skipped 1") as err:
            self.check()
        self.assertNotIn("UNTRUSTED", str(err.exception))

    def test_empty_skipped_missing_and_forged_success_are_withheld(self):
        with self.assertRaisesRegex(ValueError, "No eligible"):
            self.check()
        for body in (
            "import unittest",
            "import missing_disposable_module",
            "import os\nprint('OK')\nos._exit(0)",
            "import unittest\n@unittest.skip('x')\nclass K(unittest.TestCase):\n def test_a(self): pass",
        ):
            with self.subTest(body=body):
                self.file("test_result.py", body)
                with self.assertRaisesRegex(ValueError, "withheld"):
                    self.check()

    def test_unimported_test_file_cannot_silently_pass(self):
        self.file("test_one.py", "import unittest\nclass K(unittest.TestCase):\n def test_a(self): pass")
        self.file("nested/test_other.py", "raise ValueError('not a Python package')")
        with self.assertRaisesRegex(ValueError, "withheld"):
            self.check()

    def test_private_work_directory_no_links_or_sensitive_inputs(self):
        fixture = self.file("test_one.py", "pass")
        outside = self.root / "outside.py"
        outside.write_text("pass")
        with patch.object(checks, "_invoke") as child:
            self.work.chmod(0o755)
            with self.assertRaises(ValueError):
                self.check()
            self.work.chmod(0o700)
            alias = self.root / "alias"
            alias.symlink_to(self.work, target_is_directory=True)
            with self.assertRaises(ValueError):
                checks.run(alias, lambda: False)
            fixture.unlink()
            fixture.symlink_to(outside)
            with self.assertRaises(ValueError):
                self.check()
            fixture.unlink()
            fixture.hardlink_to(outside)
            with self.assertRaises(ValueError):
                self.check()
            fixture.unlink()
            self.file("test_one.py", "password = 'synthetic'")
            with self.assertRaises(ValueError):
                self.check()
            self.file("test_one.py", "x" * (checks._PER_FILE + 1))
            with self.assertRaises(ValueError):
                self.check()
            child.assert_not_called()

    def test_process_cleanup_on_timeout_cancellation_and_memory_limit(self):
        self.file("test_slow.py", "import time\ntime.sleep(30)")
        with patch.object(checks, "_TIMEOUT", 0.3):
            with self.assertRaisesRegex(ValueError, "time limit"):
                self.check()
        start = time.monotonic()
        with self.assertRaisesRegex(ValueError, "cancelled"):
            self.check(lambda: time.monotonic() - start > 0.2)
        with patch.object(checks, "_RSS", 1):
            with self.assertRaisesRegex(ValueError, "memory limit"):
                self.check()
        self.assertLess(time.monotonic() - start, 5)

    def test_no_fallback_on_missing_profile_or_platform(self):
        self.file("test_sample.py", "pass")
        with patch.object(checks.subprocess, "Popen", side_effect=OSError("UNTRUSTED")) as start:
            with patch.object(checks.sys, "platform", "linux"):
                with self.assertRaises(ValueError):
                    self.check()
            start.assert_not_called()
            with self.assertRaisesRegex(ValueError, "withheld") as err:
                self.check()
            self.assertNotIn("UNTRUSTED", str(err.exception))
            start.assert_called_once()
            self.assertEqual(start.call_args.args[0][0], "/usr/bin/sandbox-exec")


if __name__ == "__main__":
    unittest.main()
