"""Disposable pseudo-terminals, a private temp home and a fake Icarus only."""
from contextlib import redirect_stderr
import io
import os
from pathlib import Path
import select
import shlex
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

import icarus as cli
import mobile


class MobileDispatch(unittest.TestCase):
    def test_bare_command_only(self):
        with patch.object(mobile, "run", return_value=0) as run, redirect_stderr(io.StringIO()):
            with patch.object(sys, "argv", ["icarus", "mobile"]):
                self.assertEqual(cli.main(), 0)
            for args in (["mobile", "message"], ["mobile", "--web"], ["--web", "mobile"],
                         ["--computer", "mobile"], ["--ergo", "mobile"],
                         ["--effort", "high", "mobile"], ["-C", ".", "mobile"]):
                with patch.object(sys, "argv", ["icarus", *args]), self.assertRaises(SystemExit):
                    cli.main()
            run.assert_called_once_with()

    def test_no_nested_or_redirected_terminal(self):
        with patch.object(mobile, "_connect") as connect:
            with patch.dict(os.environ, {"ICARUS_ACTIVE": ""}), self.assertRaises(ValueError):
                mobile.run()
            with patch.object(os, "isatty", return_value=False), self.assertRaises(ValueError):
                mobile.run()
            connect.assert_not_called()

    def test_endpoint_collision_or_substitution(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(subprocess, "run") as start:
            state = Path(temp)
            sockets = state / "s"
            sockets.mkdir()
            endpoint = sockets / ("111.ic-" + "1" * 24)
            endpoint.symlink_to("missing")
            with self.assertRaises(ValueError):
                mobile._endpoint(sockets)
            (sockets / "second").touch()
            with self.assertRaises(ValueError):
                mobile._endpoint(sockets)
            with patch.object(mobile, "_endpoint", return_value=(endpoint.name, "unmanaged")):
                with self.assertRaises(ValueError):
                    mobile._session(state, sockets, [], {}, state, "stub")
                (state / "session").write_text("different")
                (state / "session").chmod(0o600)
                with self.assertRaises(ValueError):
                    mobile._session(state, sockets, [], {}, state, "stub")
            start.assert_not_called()

    def test_unsafe_state_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            state = Path(temp) / "state"
            state.mkdir()
            state.chmod(0o755)
            with self.assertRaises(ValueError):
                mobile._directory(state, private=True)
            link = Path(temp) / "link"
            link.symlink_to(state)
            with self.assertRaises(ValueError):
                mobile._directory(link, private=True)


_CLIENT = """
import fcntl, os, signal, struct, sys, termios
from pathlib import Path
from types import SimpleNamespace
os.setsid()
os.umask(0o077)
for sig in (signal.SIGHUP, signal.SIGTERM):
    signal.signal(sig, lambda n, frame: sys.exit(128 + n))
fcntl.ioctl(0, termios.TIOCSCTTY, 0)
fcntl.ioctl(0, termios.TIOCSWINSZ, struct.pack('HHHH',24,80,0,0))
sys.path.insert(0, sys.argv[1])
import mobile
home = Path(sys.argv[2])
mobile._TARGET = home / 'stub'
account = SimpleNamespace(pw_dir=str(home),pw_name=mobile.pwd.getpwuid(os.getuid()).pw_name)
mobile.pwd.getpwuid = lambda _: account
try:
    sys.exit(mobile.run())
except ValueError as exc:
    print(str(exc), flush=True)
    sys.exit(1)
"""

_STUB = """
import os, signal, sys
signal.alarm(15)
assert len(sys.argv) == 1
assert not {'UNTRUSTED', 'SSH_AUTH_SOCK', 'PYTHONPATH'} & os.environ.keys()
assert os.isatty(0) and os.isatty(1)
print('ready stub', flush=True)
answer = ''
for command in sys.stdin:
    if command.strip() == 'quit':
        break
    if command.strip() == 'save':
        answer = 'remembered'
        print('state set', flush=True)
        continue
    print('stub reply ' + answer, flush=True)
"""


@unittest.skipUnless(sys.platform == "darwin" and os.getuid(), "macOS user terminal required")
class MobileSession(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(dir="/private/tmp")
        self.addCleanup(directory.cleanup)
        self.home = Path(directory.name)
        (self.home / ".local/share/icarus").mkdir(mode=0o700, parents=True)
        (self.home / ".local/bin").mkdir(mode=0o700)
        target = self.home / "stub"
        # Apple screen derives HOME from the OS account. Use an absolute temp
        # stub path here to keep the test completely outside that account.
        command = shlex.join([sys.executable, "-IB", str(self.home / "stub.py")])
        target.write_text('#!/bin/sh\nexec ' + command + ' "$@"\n')
        target.chmod(0o700)
        (self.home / "stub.py").write_text(_STUB)
        (self.home / ".local/bin/icarus").symlink_to(target)
        (self.home / ".screenrc").write_text("logfile UNWANTED_LOG\ndeflog on\n")

    def open_client(self):
        master, slave = os.openpty()
        handle = os.fdopen(master, "wb", buffering=0)
        self.addCleanup(handle.close)
        try:
            client = subprocess.Popen(
                [sys.executable, "-IB", "-c", _CLIENT, str(Path(mobile.__file__).parent), str(self.home)],
                cwd=self.home, stdin=slave, stdout=slave, stderr=slave,
                env=dict(HOME=str(self.home), PATH="/usr/bin:/bin", UNTRUSTED="example",
                         PYTHONPATH="ignore", SSH_AUTH_SOCK="ignore", SCREENDIR="ignore",
                         SCREENRC="ignore", SYSSCREENRC="ignore", TERM="dumb"))
        finally:
            os.close(slave)
        self.addCleanup(self.close_client, client, handle)
        return client, handle

    @staticmethod
    def close_client(client, master):
        if client.poll() is None:
            if not master.closed:
                master.write(b"quit\n")
            try:
                client.wait(timeout=2)
            except subprocess.TimeoutExpired:
                client.kill()
                client.wait(timeout=2)

    def expect(self, master, expected):
        seen = b""
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            if select.select([master], [], [], .1)[0]:
                try:
                    value = os.read(master.fileno(), 8192)
                except OSError:
                    break
                if not value:
                    break
                seen += value
                if expected in seen:
                    return
        self.fail("Expected terminal output missing for " + repr(expected))

    def test_private_screen_reconnect_and_busy_rejection(self):
        first, master = self.open_client()
        self.expect(master, b"ready stub")
        master.write(b"save\n")
        self.expect(master, b"state set")
        second, other = self.open_client()
        self.expect(other, b"already attached")
        self.assertEqual(second.wait(timeout=3), 1)
        master.write(b"\x01d")
        self.expect(master, b"[detached]")
        self.assertEqual(first.wait(timeout=3), 0)
        state = self.home / ".local/share/icarus/mobile"
        saved = (state / "session").read_bytes()
        reconnected, new = self.open_client()
        self.expect(new, b"ready stub")
        new.write(b"check\n")
        self.expect(new, b"stub reply remembered")
        self.assertEqual((state / "session").read_bytes(), saved)
        new.write(b"quit\n")
        self.expect(new, b"[screen is terminating]")
        self.assertEqual(reconnected.wait(timeout=3), 0)
        self.assertFalse((self.home / "UNWANTED_LOG").exists())
        self.assertFalse((self.home / "screenlog.0").exists())

    def test_terminal_hangup_survives_and_config_tampering_blocks_reattach(self):
        first, master = self.open_client()
        self.expect(master, b"ready stub")
        master.write(b"save\n")
        self.expect(master, b"state set")
        master.close()
        first.wait(timeout=3)
        state = self.home / ".local/share/icarus/mobile"
        config = state / "screenrc"
        saved = config.read_bytes()
        config.write_bytes(b"deflog on\n")
        rejected, second = self.open_client()
        self.expect(second, b"couldn't verify")
        self.assertEqual(rejected.wait(timeout=3), 1)
        config.write_bytes(saved)
        reconnected, new = self.open_client()
        self.expect(new, b"ready stub")
        new.write(b"check\n")
        self.expect(new, b"stub reply remembered")
        new.write(b"quit\n")
        self.expect(new, b"[screen is terminating]")
        self.assertEqual(reconnected.wait(timeout=3), 0)


if __name__ == "__main__":
    unittest.main()
