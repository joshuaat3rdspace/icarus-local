"""Run synthetic checks inside disposable projects on macOS."""
import contextlib
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from checks import is_check_path, run_check


@unittest.skipUnless(sys.platform == "darwin", "macOS sandbox required")
class CheckTests(unittest.TestCase):
    def setUp(self):
        stack = self.enterContext(contextlib.ExitStack())
        folder = stack.enter_context(tempfile.TemporaryDirectory())
        project = Path(folder) / 'hello "world"'
        project.mkdir()
        stack.enter_context(contextlib.chdir(project))

    def script(self, source, timeout=10):
        Path("probe.py").write_text(source)
        return run_check("python3 probe.py", timeout=timeout)

    def test_unittest_result(self):
        for body, expected, phrase in [
            ("self.assertTrue(True)", True, "Ran 1 test"),
            ("self.fail('wrong sum')", False, "wrong sum"),
            ("self.skipTest('offline')", False, "skipped=1"),
            ("pass", False, "Ran 0 tests"),
        ]:
            with self.subTest(body=body):
                source = "import unittest\nclass Tiny(unittest.TestCase):\n    def test_case(self): " + body
                Path("test_tiny.py").write_text(source if body != "pass" else "")
                passed, report = run_check("python3 -m unittest discover")
                self.assertEqual(passed, expected, report)
                self.assertIn(phrase, report)

    @unittest.skipUnless(shutil.which("npm"), "npm unavailable")
    def test_npm(self):
        Path("package.json").write_text(json.dumps({"scripts": {"test": "node -e 'console.log(42)'"}}))
        passed, report = run_check("npm test")
        self.assertTrue(passed, report)
        self.assertIn("42", report)

    def test_no_shell(self):
        for invalid in ["", "  ", "missing-program-icarus", "echo 'hi", "sh -c true", "ls > result",
                        "echo $HOME", "echo ok\ntrue", "ls | cat", "echo ok; touch result", "true && false"]:
            with self.subTest(command=invalid):
                self.assertFalse(run_check(invalid)[0])
        self.assertFalse(Path("result").exists())

    def test_restricted_env_and_path(self):
        venv = Path(".venv/bin")
        venv.mkdir(parents=True)
        fixture = venv / "fixture"
        fixture.write_text('#!/bin/sh\necho "$1"\n')
        fixture.chmod(0o700)
        self.assertEqual(run_check('fixture "two words"'), (True, "two words"))
        with patch.dict(os.environ, {"AWS_SECRET_ACCESS_KEY": "synthetic", "PYTHONPATH": "/bad"}):
            ok, report = self.script("""
import os, pathlib, tempfile
assert "AWS_SECRET_ACCESS_KEY" not in os.environ and "PYTHONPATH" not in os.environ
assert pathlib.Path("probe.py").is_file()
with tempfile.TemporaryDirectory() as tmp:
    assert pathlib.Path(tmp).parent == pathlib.Path.home()
    pathlib.Path(tmp, "test_generated.py").write_text("ok")
""")
        self.assertTrue(ok, report)

    def test_project_read_only_during_checks(self):
        Path("unrelated.txt").write_text("preserved")
        Path("helper.py").write_text("from pathlib import Path\nPath('unrelated.txt').unlink()")
        ok, _ = self.script("import helper")
        self.assertFalse(ok)
        self.assertEqual(Path("unrelated.txt").read_text(), "preserved")
        for action in ("Path('unrelated.txt').write_text('lost')", "Path('new.txt').touch()",
                       "Path('subfolder').mkdir()", "Path('helper.py').rename('moved.py')"):
            with self.subTest(action=action):
                self.assertFalse(self.script("from pathlib import Path\n" + action)[0])
        self.assertEqual(Path("unrelated.txt").read_text(), "preserved")
        self.assertTrue(Path("helper.py").exists())
        self.assertFalse(Path("new.txt").exists())
        self.assertFalse(Path("subfolder").exists())

    def test_trusted_python_secrets_module(self):
        ok, report = self.script("import secrets\nassert secrets.__name__ == 'secrets'")
        self.assertTrue(ok, report)
        if Path("/usr/bin/python3").is_file():
            ok, report = run_check("/usr/bin/python3 probe.py")
            self.assertTrue(ok, report)
        Path("app-secrets.py").write_text("unrelated")
        ok, _ = self.script("open('app-secrets.py').read()")
        self.assertFalse(ok)

    def test_check_path(self):
        for name in ["test_x.py", "x_test.go", "a/TESTS/check.py", "lib/thing.spec.ts",
                     "fixture.json", "__fixtures__/a.txt", "testdata/thing.snap", "x/conftest.py",
                     "a/__tests__/b.js", "spec/widget.rb", "ui/widget.test.jsx", "a/fixtures/img.jpg"]:
            self.assertTrue(is_check_path(Path(name)), name)
        for name in ["src/context.py", "app/testimony.ts", "contest.py", "main.rs", "app/species.py"]:
            self.assertFalse(is_check_path(name), name)

    def test_private_paths_and_tests(self):
        private = [".git/config", ".env", ".ENV.prod", "custom.env", "credentials.json", "example.pem",
                   "client_secret.json", "sub/.env.local", "service-account.json"]
        protected = ["tests/case.py", "test_tiny.py", "component.spec.js", "suite_test.py",
                     "lib/__tests__/sample.js", "../untouched"]
        for filename in private + protected:
            target = Path(filename)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text("fixture")
        Path("alias").symlink_to("../untouched")
        ok, report = self.script(f"""
from pathlib import Path
for name in {private!r}:
    try: Path(name).read_text()
    except PermissionError: continue
    raise AssertionError("readable: " + name)
for name in {private + protected + ['alias']!r}:
    try: Path(name).write_text("modified")
    except PermissionError: continue
    raise AssertionError("writable: " + name)
""")
        self.assertTrue(ok, report)
        for filename in private + protected:
            self.assertEqual(Path(filename).read_text(), "fixture")

    def test_network_is_loopback_only(self):
        ok, report = self.script("""
import errno, socket
with socket.socket() as listener:
    listener.bind(("127.0.0.1", 0))
    listener.listen()
    with socket.create_connection(listener.getsockname(), timeout=1): pass
with socket.socket() as remote:
    remote.settimeout(1)
    status = remote.connect_ex(("192.0.2.1", 9))
    assert status in (errno.EACCES, errno.EPERM), status
""")
        self.assertTrue(ok, report)

    def test_timeout_kills_helpers(self):
        ok, report = self.script("""
import subprocess, sys, time
proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(10)"])
print("running", proc.pid, flush=True)
time.sleep(10)
""", timeout=1)
        self.assertFalse(ok)
        self.assertIn("timed out", report)
        self.assertIn("running", report)
        pid = int(report.split()[-1])
        for _ in range(40):
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                break
            time.sleep(.05)
        else:
            self.fail("Helper still running after timeout")

    def test_bounded_redacted_output(self):
        ok, report = self.script("""
print("long line" * 100000)
print("api_key=synthetic-value")
print("Bearer synthetic-value")
print("token: synthetic-value")
print("-----BEGIN " + "PRIVATE KEY-----")
print("synthetic-value")
print("-----END PRIVATE KEY-----")
print("stack trace")
raise SystemExit(1)
""")
        self.assertFalse(ok)
        self.assertLess(len(report), 8500)
        self.assertNotIn("synthetic-value", report)
        self.assertIn("stack trace", report)

    def test_truncation_keeps_skip_and_hides_partial_line(self):
        ok, report = self.script("""
print("# skipped 2")
print("api_key=" + "a b " * 25000 + "synthetic-value")
print("done")
""")
        self.assertFalse(ok)
        self.assertIn("skipped", report)
        self.assertNotIn("synthetic-value", report)
        self.assertIn("done", report)


if __name__ == "__main__":
    unittest.main()
