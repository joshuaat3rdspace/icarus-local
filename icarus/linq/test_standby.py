"""Exercise the phone-side standby protocol with a disposable local child."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, call, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from standby import Standby


_CHILD = """
import os
from pathlib import Path
import sys

assert sys.argv[1:] == ["--phone-standby"]
assert sys.flags.isolated and sys.dont_write_bytecode
assert Path.cwd() == Path.home()
assert os.environ["ICARUS_NO_MEMORY"] == "1"
assert "STANDBY_TEST_PARENT" not in os.environ
assert os.umask(0o077) == 0o077
mode = Path("mode").read_text()
Path("started").touch()
if mode == "exit":
    sys.exit(1)
if mode != "wait":
    os.write(1, b"WRONG\\n" if mode == "bad" else b"READY\\n")
data = sys.stdin.buffer.read(1 if mode == "expire" else -1)
Path("received").write_bytes(data)
"""


class StandbyTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.object(Path, "home", return_value=self.home))
        self.enterContext(patch.dict(os.environ, STANDBY_TEST_PARENT="fixture"))
        self.launcher = self.home / ".local/bin/icarus"
        self.launcher.parent.mkdir(parents=True, mode=0o700)
        self.target = self.home / "release/icarus"
        self.target.parent.mkdir(mode=0o700)
        self.target.touch(mode=0o700)
        self.launcher.symlink_to(self.target)
        self.runtime = self.target.with_name("runtime.py")
        self.runtime.write_text(_CHILD)
        self.runtime.chmod(0o600)
        self.mode = self.home / "mode"
        self.mode.write_text("ready")
        self.started = self.home / "started"
        self.received = self.home / "received"
        self.lease = Standby()
        self.addCleanup(self.lease.close)

    def use(self, cancelled=lambda: False):
        return self.lease.use(self.launcher, cancelled)

    def test_reuse_heartbeats_and_eof_without_signals(self):
        with self.use():
            first = self.lease.proc
            self.assertIsNotNone(first)
            self.assertIsNone(first.poll())
            self.assertTrue(self.started.exists())
        with self.use():
            self.assertIs(first, self.lease.proc)
        self.lease.close()
        self.lease.close()
        self.assertIsNone(self.lease.proc)
        self.assertEqual(first.returncode, 0)
        self.assertTrue(first.stdin.closed and first.stdout.closed)
        self.assertEqual(self.received.read_bytes(), b"...")

    def test_expired_keeper_is_reaped_and_replaced(self):
        self.mode.write_text("expire")
        with self.use():
            old = self.lease.proc
        self.assertEqual(old.wait(timeout=4), 0)
        self.mode.write_text("ready")
        with self.use():
            self.assertIsNotNone(self.lease.proc)
            self.assertIsNot(old, self.lease.proc)
            self.assertTrue(old.stdin.closed and old.stdout.closed)

    def test_early_exit_or_invalid_readiness_uses_cold_path(self):
        for mode in ("exit", "bad"):
            self.mode.write_text(mode)
            with self.subTest(mode=mode), self.use():
                self.assertIsNone(self.lease.proc)
                self.assertTrue(self.started.exists())
            self.started.unlink()
        self.assertEqual(self.received.read_bytes(), b"")

    def test_launch_failure_falls_back_without_swallowing_task_errors(self):
        with patch("standby.subprocess.Popen", side_effect=OSError("fixture")) as launch:
            with self.assertRaisesRegex(RuntimeError, "task failed"), self.use():
                self.assertIsNone(self.lease.proc)
                raise RuntimeError("task failed")
            launch.assert_called_once()

    def test_startup_deadline_releases_child_and_allows_cold_request(self):
        self.mode.write_text("wait")
        with patch("standby.time") as clock:
            clock.monotonic.side_effect = [0, 121]
            with self.use():
                self.assertIsNone(self.lease.proc)
                self.assertEqual(self.received.read_bytes(), b"")

    def test_cancel_before_start(self):
        with patch("standby.subprocess.Popen") as launch:
            with self.assertRaisesRegex(ValueError, "Cancelled"), self.use(lambda: True):
                self.fail("Cancelled request was dispatched")
            launch.assert_not_called()

    def test_cancel_during_startup_closes_pipe_without_dispatching(self):
        self.mode.write_text("wait")
        with self.assertRaisesRegex(ValueError, "Cancelled"), self.use(self.started.exists):
            self.fail("Cancelled request was dispatched")
        self.assertIsNone(self.lease.proc)
        self.assertEqual(self.received.read_bytes(), b"")

    def test_cancel_during_request_skips_post_heartbeat(self):
        stopped = False
        with self.use(lambda: stopped):
            proc = self.lease.proc
            stopped = True
        self.assertEqual(proc.returncode, 0)
        self.assertIsNone(self.lease.proc)
        self.assertEqual(self.received.read_bytes(), b"")

    def test_unsafe_permissions_or_wrong_owner_never_spawn(self):
        with patch("standby.subprocess.Popen") as launch:
            for path in (self.launcher.parent, self.target.parent, self.target, self.runtime):
                previous = path.stat().st_mode & 0o777
                try:
                    path.chmod(previous | 0o022)
                    with self.subTest(path=path.name), self.use():
                        self.assertIsNone(self.lease.proc)
                finally:
                    path.chmod(previous)
            with patch("standby.os.getuid", return_value=os.getuid() + 1), self.use():
                self.assertIsNone(self.lease.proc)
            launch.assert_not_called()

    def test_unexpected_launcher_or_linked_runtime_never_spawn(self):
        with patch("standby.subprocess.Popen") as launch:
            with self.lease.use(self.target, lambda: False):
                self.assertIsNone(self.lease.proc)
            moved = self.runtime.with_name("other.py")
            self.runtime.rename(moved)
            self.runtime.symlink_to(moved)
            with self.use():
                self.assertIsNone(self.lease.proc)
            self.runtime.unlink()
            with self.use():
                self.assertIsNone(self.lease.proc)
            launch.assert_not_called()

    def test_slow_borrower_gets_background_reap_never_a_kill(self):
        child = self.lease.proc = Mock()
        child.wait.side_effect = [subprocess.TimeoutExpired("standby", 13), 0]
        with patch("threading.Thread") as thread:
            self.lease.close()
            thread.assert_called_once_with(target=child.wait, daemon=True)
            thread.return_value.start.assert_called_once_with()
            thread.call_args.kwargs["target"]()
        self.assertEqual(child.wait.call_args_list, [call(timeout=13), call()])
        child.stdin.close.assert_called_once_with()
        child.stdout.close.assert_called_once_with()
        child.terminate.assert_not_called()
        child.kill.assert_not_called()
        self.assertIsNone(self.lease.proc)


if __name__ == "__main__":
    unittest.main()
