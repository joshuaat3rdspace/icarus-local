"""Offline approval and sandbox tests. Prune only a disposable uv cache."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import cache_service as service


class ApprovalTests(unittest.TestCase):
    def setUp(self):
        self.spec = dict(operation="uv-prune-v1", binding="a" * 64, layout="b" * 64)
        self.inputs = (self.spec, Path("/fixture/.local/bin/uv"), Path("/fixture/.cache/uv"))
        self.check = self.enterContext(patch.object(service, "_inputs", return_value=self.inputs))
        self.measure = self.enterContext(patch.object(service, "_measure", return_value=(2*10**9, 8*10**9)))
        self.invoke = self.enterContext(patch.object(service, "_invoke", return_value=True))
        self.enterContext(patch("subprocess.Popen", side_effect=AssertionError("Unexpected process")))

    def test_read_only_preview_then_new_before_and_after_readings(self):
        spec, preview = service.propose()
        self.assertLessEqual(len(preview), 350)
        for value in ("offline", "unknown", "download", "environments", "2.00 GB", "8.00 GB"):
            self.assertIn(value, preview)
        self.assertNotIn("/fixture", preview + json.dumps(spec))
        self.invoke.assert_not_called()
        self.measure.side_effect = [(3*10**9, 7*10**9), (10**9, 6*10**9)]
        result = service.execute(json.loads(json.dumps(spec)), lambda: False)
        self.assertIn("from 3.00 GB to 1.00 GB", result)
        self.assertIn("from 7.00 GB to 6.00 GB", result)
        self.assertNotIn("reclaimed", result)
        self.invoke.assert_called_once()

    def test_spec_injection_preflight_cancellation_and_identity_swap(self):
        for bad in (None, {}, dict(self.spec, path="/"), dict(self.spec, args=["--force"]),
                    dict(self.spec, operation="clean"), dict(self.spec, binding="b" * 64)):
            self.assertEqual(service.execute(bad, lambda: False), service._REFUSED)
        self.assertIn("Cancelled", service.execute(self.spec, lambda: True))
        self.assertIn("Cancelled", service.execute(self.spec, Mock(side_effect=[False, True])))
        self.check.side_effect = [self.inputs, (dict(self.spec, layout="changed"), *self.inputs[1:])]
        self.assertEqual(service.execute(self.spec, lambda: False), service._REFUSED)
        self.invoke.assert_not_called()

    def test_failures_never_leak_output_or_retry(self):
        self.measure.side_effect = subprocess.TimeoutExpired("sensitive-path", 1)
        with self.assertRaisesRegex(ValueError, "^I couldn't verify"):
            service.propose()
        self.assertEqual(service.execute(self.spec, lambda: False), service._REFUSED)
        self.invoke.assert_not_called()
        self.measure.side_effect = None
        self.invoke.return_value = False
        self.assertEqual(service.execute(self.spec, lambda: False), service._INCOMPLETE)
        self.invoke.assert_called_once()
        self.invoke.return_value = True
        self.measure.side_effect = [(1024, 2048), OSError("sensitive-path")]
        self.assertEqual(service.execute(self.spec, lambda: False), service._INCOMPLETE)
        self.assertEqual(self.invoke.call_count, 2)


class ChildTests(unittest.TestCase):
    def test_own_child_only_and_fixed_arguments(self):
        for cancel in (False, True):
            with patch.object(subprocess, "Popen") as start, patch.object(service, "_TIMEOUT", 0):
                process = start.return_value.__enter__.return_value
                process.poll.return_value = None
                uv, cache = Path("/fixture/.local/bin/uv"), Path("/fixture/.cache/uv")
                self.assertFalse(service._invoke(uv, cache, lambda: cancel))
                process.kill.assert_called_once_with()
                process.wait.assert_called_once_with()
                argv = start.call_args.args[0]
                self.assertEqual(argv[0], "/usr/bin/sandbox-exec")
                self.assertEqual(argv[argv.index(str(uv)):], [str(uv), "cache", "prune",
                                 "--offline", "--no-config", "--no-python-downloads",
                                 "--no-progress", "--cache-dir", str(cache)])
                options = start.call_args.kwargs
                self.assertEqual(options["cwd"], "/")
                self.assertEqual(set(options["env"]), {"LANG", "PATH", "HOME", "UV_LOCK_TIMEOUT"})
                for stream in ("stdin", "stdout", "stderr"):
                    self.assertEqual(options[stream], subprocess.DEVNULL)
                self.assertIn("(deny network*)", service._SANDBOX)

    def test_malformed_or_wrong_du_result_is_unavailable(self):
        with patch.object(subprocess, "run") as run:
            for raw in (b"", b"1\t/wrong\n", b"-1\t/cache\n", b"1\t/cache\n2\t/cache\n"):
                run.return_value.stdout = raw
                with self.assertRaises(ValueError):
                    service._measure(Path("/cache"))


@unittest.skipUnless(sys.platform == "darwin" and hasattr(os, "O_NOFOLLOW_ANY"),
                     "Requires macOS no-follow and sandbox support")
class DisposableCache(unittest.TestCase):
    def setUp(self):
        self.installed = service._home() / ".local/bin/uv"
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory(dir="/private/tmp",
                                                                      prefix="icarus-uv-test-")))
        self.uv, self.cache = self.home / ".local/bin/uv", self.home / ".cache/uv"
        self.uv.parent.mkdir(parents=True)
        self.enterContext(patch.object(service, "_home", return_value=self.home))
        # A regression ignoring the patched fixture must fail before spawning.
        spawn = subprocess.Popen
        def guarded(argv, *args, **kwargs):
            if argv[0] == "/usr/bin/du":
                self.assertEqual(argv[-1], str(self.cache))
            else:
                self.assertIn(str(self.uv), argv)
                self.assertEqual(argv[-2:], ["--cache-dir", str(self.cache)])
                if "prune" in argv:
                    self.assertEqual(argv[0], "/usr/bin/sandbox-exec")
                    self.assertEqual(self.cache.resolve(strict=True), self.cache)
            return spawn(argv, *args, **kwargs)
        self.enterContext(patch.object(subprocess, "Popen", side_effect=guarded))

    def mock_cache(self):
        # Header-only fixture for validation. It is never executed.
        self.enterContext(patch.object(service, "_invoke", side_effect=AssertionError("No prune")))
        self.uv.write_bytes(b"\xcf\xfa\xed\xfe" + b"x"*16)
        self.uv.chmod(0o700)
        (self.cache / "archive-v0").mkdir(parents=True)
        (self.cache / "CACHEDIR.TAG").write_bytes(service._TAG)
        (self.cache / ".gitignore").write_bytes(b"*")
        (self.cache / ".lock").touch()
        return service.propose()[0]

    def test_changing_uv_or_directories_invalidates_approval(self):
        spec = self.mock_cache()
        original = self.uv.read_bytes()
        self.uv.write_bytes(original[:-1] + b"y")
        self.assertEqual(service.execute(spec, lambda: False), service._REFUSED)
        spec, _ = service.propose()
        self.cache.rename(self.home / "old")
        shutil.copytree(self.home / "old", self.cache)
        self.assertEqual(service.execute(spec, lambda: False), service._REFUSED)
        self.uv.parent.chmod(0o777)
        with self.assertRaises(ValueError):
            service.propose()

    def test_symlinks_hardlinks_foreign_layout_and_bad_marker(self):
        spec = self.mock_cache()
        for path in (self.uv, self.uv.parent, self.cache, self.cache.parent,
                     self.cache / "archive-v0", self.cache / ".lock", self.cache / "CACHEDIR.TAG"):
            with self.subTest(item=path.name):
                target = self.home / "substitute"
                path.rename(target)
                path.symlink_to(target)
                self.assertEqual(service.execute(spec, lambda: False), service._REFUSED)
                path.unlink()
                target.rename(path)
        (self.cache / "unexpected").mkdir()
        with self.assertRaises(ValueError):
            service.propose()
        (self.cache / "unexpected").rmdir()
        os.link(self.cache / ".lock", self.home / "alias")
        with self.assertRaises(ValueError):
            service.propose()
        (self.home / "alias").unlink()
        (self.cache / "CACHEDIR.TAG").write_bytes(b"wrong")
        with self.assertRaises(ValueError):
            service.propose()

    def test_real_uv_preserves_reachable_package_and_outside_files(self):
        import fcntl
        if not self.installed.is_file() or self.installed.is_symlink():
            self.skipTest("Install standalone uv to exercise the disposable cache")
        shutil.copyfile(self.installed, self.uv)
        self.uv.chmod(0o700)
        def setup(*args):
            subprocess.run([str(self.uv), *args, "--offline", "--no-config", "--no-python-downloads",
                            "--no-progress", "--cache-dir", str(self.cache)],
                           cwd="/", env=dict(HOME=str(self.home), PATH="/usr/bin:/bin",
                                             LANG="en_US.UTF-8", TMPDIR=str(self.home)),
                           stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=20, check=True)

        env = self.home / ".venv"
        setup("venv", str(env), "--python", sys.executable)
        wheel = self.home / "examplefixture-1.0-py3-none-any.whl"
        with zipfile.ZipFile(wheel, "w") as z:
            info = "examplefixture-1.0.dist-info/"
            z.writestr("examplefixture/__init__.py", "")
            z.writestr(info+"WHEEL", "Wheel-Version: 1.0\nGenerator: Test\n"
                       "Root-Is-Purelib: true\nTag: py3-none-any\n")
            z.writestr(info+"METADATA", "Metadata-Version: 2.1\nName: examplefixture\nVersion: 1.0\n")
            z.writestr(info+"RECORD", "examplefixture/__init__.py,,\n"+info+"RECORD,,\n")
        setup("pip", "install", "--no-index", "--no-deps", "--python", str(env / "bin/python"), str(wheel))
        archive = self.cache / "archive-v0"
        linked = list(archive.iterdir())
        self.assertTrue(linked)
        unused = archive / "unreachablefixture"
        unused.mkdir()
        (unused / "fixture").write_bytes(os.urandom(32768))
        before = service._measure(self.cache)[0]
        spec, _ = service.propose()
        self.assertTrue(unused.exists())
        with (self.cache / ".lock").open("rb") as held, patch.object(service, "_TIMEOUT", 5):
            fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.assertEqual(service.execute(spec, lambda: False), service._INCOMPLETE)
            self.assertTrue(unused.exists())
        spec, _ = service.propose()
        self.assertIn("finished pruning", service.execute(spec, lambda: False))
        self.assertLess(service._measure(self.cache)[0], before)
        self.assertFalse(unused.exists())
        self.assertTrue(all(folder.exists() for folder in linked))
        self.assertTrue((env / "pyvenv.cfg").is_file())
        # A nested link pointing out of the disposable cache cannot grant writes.
        protected = self.home / "outside"
        protected.mkdir()
        (protected / "keep").write_bytes(b"retained")
        (archive / "external-link").symlink_to(protected)
        spec, _ = service.propose()
        service.execute(spec, lambda: False)
        self.assertEqual((protected / "keep").read_bytes(), b"retained")


if __name__ == "__main__":
    unittest.main()
