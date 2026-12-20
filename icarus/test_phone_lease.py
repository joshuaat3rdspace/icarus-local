"""Cross-process lease tests. Real temporary flocks, no socket or model launch."""
import contextlib
import fcntl
from pathlib import Path
import select
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import runtime


# Separate processes matter for advisory lock ownership. Substitute only the
# model and OS launcher. Exercise the same standby loop, signals and teardown.
_CHILD = """
import sys
from pathlib import Path
from contextlib import nullcontext
from types import SimpleNamespace as Obj
sys.path.insert(0, sys.argv[1])
import runtime as r
r.BASE = Path(sys.argv[2])
r._PHONE_IDLE = float(sys.argv[3])
r.validate_weights = lambda: None
r.socket = Obj(create_server=lambda a: nullcontext(Obj(
    getsockname=lambda: ('127.0.0.1', 41001), fileno=lambda: 91)))
sys.modules['muse_inference.config'] = Obj(load_settings=lambda x: Obj(model_dump_json=lambda: '{}'))
def launch(*args, **kwargs):
    print("simulated loader output", flush=True)
    print("simulated diagnostic", file=sys.stderr, flush=True)
    (r.BASE/'started').touch()
    return Obj(pid=12345, poll=lambda: None)
r.subprocess = Obj(Popen=launch, DEVNULL=-1)
r.owns_port = lambda pid, port: sys.argv[4] != "invalid"
def models(*args):
    if sys.argv[4] == "starting":
        raise RuntimeError("not ready")
    return {"data": [{"id":r.MODEL}]}
r.api = models
r.terminate_group = lambda proc: (r.BASE/'retired').write_text(str(proc.pid))
r.phone_standby()
"""


class Lease(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.object(runtime, "BASE", self.base))
        self.enterContext(patch.object(runtime, "validate_weights"))
        self.lock = self.base / "inference.lock"
        self.enterContext(patch.object(runtime, "socket", SimpleNamespace(
            create_server=lambda _: nullcontext_socket())))
        config = SimpleNamespace(load_settings=lambda _: SimpleNamespace(model_dump_json=lambda: "{}"))
        self.enterContext(patch.dict(sys.modules, {"muse_inference.config": config}))
        self.proc = SimpleNamespace(pid=23456, poll=lambda: None)
        self.launch = Mock(return_value=self.proc)
        self.enterContext(patch.object(runtime, "subprocess", SimpleNamespace(
            Popen=self.launch, DEVNULL=subprocess.DEVNULL)))
        self.enterContext(patch.object(runtime, "api", return_value={"data":[{"id":runtime.MODEL}]}))
        self.enterContext(patch.object(runtime, "owns_port", return_value=True))
        self.retire = self.enterContext(patch.object(runtime, "terminate_group"))
        self.active = self.enterContext(patch.object(
            runtime, "active_port", return_value=runtime.VerifiedPort(41001, 12345)))

    def child(self, idle=90, mode="normal", ready=True):
        args = [sys.executable, "-IB", "-c", _CHILD, str(Path(runtime.__file__).parent),
                str(self.base), str(idle), mode]
        proc = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, cwd=self.base, bufsize=0)
        def close():
            if proc.poll() is None:
                proc.stdin.close()
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=3)
            proc.stdin.close()
            proc.stdout.close()
            proc.stderr.close()
        self.addCleanup(close)
        if ready:
            self.assertTrue(select.select([proc.stdout], [], [], 5)[0])
            self.assertEqual(proc.stdout.readline(), b"READY\n")
            self.assertEqual(self.lock.read_text(), "12345 41001\n")
        return proc

    def done(self, proc, retired=True):
        self.assertEqual(proc.wait(timeout=4), 0)
        self.assertEqual(proc.stdout.read(), b"")
        self.assertEqual(proc.stderr.read(), b"")
        if retired:
            self.assertEqual((self.base / "retired").read_text(), "12345")
            self.assertEqual(self.lock.read_text(), "")

    def test_idle_heartbeat_and_retirement(self):
        proc = self.child(.9)
        time.sleep(.5)
        proc.stdin.write(b".")
        time.sleep(.55)
        self.assertIsNone(proc.poll())
        self.done(proc)

    def test_exclusive_terminal_yields_only_the_standby(self):
        proc = self.child()
        with runtime.running() as port:
            self.assertEqual((port.pid, int(port)), (23456, 42001))
            self.assertEqual(self.lock.read_text(), "23456 42001\n")
            self.assertEqual((self.base / "retired").read_text(), "12345")
            self.retire.assert_not_called()
        self.retire.assert_called_once_with(self.proc)
        self.done(proc)

    def test_busy_foreground_never_waits_or_terminates_another_process(self):
        with self.lock.open("a+") as owner:
            fcntl.flock(owner, fcntl.LOCK_EX)
            owner.write("existing session\n")
            owner.flush()
            self.done(self.child(ready=False), retired=False)
            self.assertFalse((self.base / "started").exists())
            with patch.object(runtime.time, "sleep", side_effect=AssertionError("No wait")):
                with self.assertRaisesRegex(RuntimeError, "in use"), runtime.running():
                    self.fail()
            self.assertEqual(self.lock.read_text(), "existing session\n")
            self.retire.assert_not_called()
            self.launch.assert_not_called()

    def test_idle_expiry_never_interrupts_borrower(self):
        proc = self.child(.5)
        with runtime.running(reuse=True) as port:
            self.assertEqual(port.pid, 12345)
            self.active.assert_called_once()
            time.sleep(.8)
            self.assertIsNone(proc.poll())
            self.assertEqual(self.lock.read_text(), "12345 41001\n")
        self.done(proc)
        self.launch.assert_not_called()
        self.retire.assert_not_called()

    def test_termination_drains_all_borrowers(self):
        proc = self.child()
        with runtime.running(reuse=True):
            with runtime.running(reuse=True):
                proc.terminate()
                time.sleep(.35)
                self.assertIsNone(proc.poll())
            time.sleep(.2)
            self.assertIsNone(proc.poll())
        self.done(proc)

    def test_eof(self):
        proc = self.child()
        proc.stdin.close()
        self.done(proc)

    def test_unrecognized_byte_retires_without_echo(self):
        proc = self.child()
        proc.stdin.write(b".!")
        self.done(proc)

    def test_invalid_listener_never_ready(self):
        self.done(self.child(mode="invalid", ready=False))

    def test_foreground_can_preempt_startup(self):
        proc = self.child(mode="starting", ready=False)
        deadline = time.monotonic() + 4
        while not (self.base / "started").exists():
            self.assertLess(time.monotonic(), deadline)
            time.sleep(.03)
        with runtime.running() as port:
            self.assertEqual(port.pid, 23456)
        self.done(proc)

    def test_second_keeper_exits_silently(self):
        original = self.child()
        self.done(self.child(ready=False), retired=False)
        self.assertIsNone(original.poll())
        self.assertEqual(self.lock.read_text(), "12345 41001\n")
        original.stdin.close()
        self.done(original)

    def test_no_linked_or_shared_lock_files(self):
        target = self.base / "fixture"
        target.write_text("unchanged")
        path = self.base / "phone-borrowers.lock"
        path.symlink_to(target)
        self.done(self.child(ready=False), retired=False)
        path.unlink()
        path.hardlink_to(target)
        self.done(self.child(ready=False), retired=False)
        self.assertEqual(target.read_text(), "unchanged")
        self.assertFalse((self.base / "started").exists())


def nullcontext_socket():
    return contextlib.nullcontext(SimpleNamespace(
        getsockname=lambda: ("127.0.0.1", 42001), fileno=lambda: 90))


if __name__ == "__main__":
    unittest.main()
