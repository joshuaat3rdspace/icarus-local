"""One private, reconnectable Mac Terminal. No listener or transport setup."""
import ctypes
import fcntl
import os
from pathlib import Path
import pwd
import re
import secrets
import stat
import subprocess
import sys
import tempfile
import time


_SCREEN = "/usr/bin/screen"
_TARGET = Path(__file__).resolve().with_name("icarus")
_SESSION = re.compile(r"([1-9][0-9]{0,8})\.ic-[a-f0-9]{24}")
_INVALID = "I couldn't verify the private mobile session. Check it on the Mac before retrying."
_BUSY = "Icarus mobile is already attached. On that terminal press Ctrl-A, then d, to detach."
_TERMINAL = "Run icarus mobile directly in an interactive macOS terminal."
# Disable the screen command prompt, secondary shells, logging, copies and
# file transfers. Keep only Ctrl-A d to detach and Ctrl-A a for literal Ctrl-A.
_CONFIG = ("startup_message off\nautodetach on\naltscreen on\ndeflogin off\n"
           "defscrollback 0\ndeflog off\nlogfile /dev/null\n"
           + "".join(f"bind \\{n:03o}\n" for n in range(1, 128) if n not in (4, 97, 100)))


def _require(valid, message=_INVALID):
    if not valid:
        raise ValueError(message)


def _terminal():
    if (sys.platform != "darwin" or not os.getuid() or os.getuid() != os.geteuid()
            or "ICARUS_ACTIVE" in os.environ):
        return False
    try:
        return (all(os.isatty(fd) for fd in (0, 1, 2))
                and len({os.fstat(fd).st_rdev for fd in (0, 1, 2)}) == 1
                and os.tcgetpgrp(0) == os.getpgrp())
    except OSError:
        return False


def _directory(path, private=False):
    if private:
        path.mkdir(mode=0o700, exist_ok=True)
    info = path.lstat()
    _require(stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid()
             and not info.st_mode & (0o077 if private else 0o022))


def _launcher(home):
    _require(home.is_absolute() and home.resolve(strict=True) == home)
    for path in (home, home / ".local", home / ".local/bin", home / ".local/share",
                 home / ".local/share/icarus"):
        _directory(path)
    launcher = home / ".local/bin/icarus"
    _require(launcher.lstat().st_uid == os.getuid() and launcher.resolve(strict=True) == _TARGET)
    info = _TARGET.lstat()
    _require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid()
             and not info.st_mode & 0o022 and os.access(launcher, os.X_OK))
    return str(launcher)


def _endpoint(sockets):
    # Apple screen uses FIFOs. Refuse ambiguity, stale processes and arbitrary
    # user sessions, even if their labels happen to start with the same prefix.
    with os.scandir(sockets) as entries:
        entry = next(entries, None)
        if entry is None:
            return None
        _require(next(entries, None) is None)
        match = _SESSION.fullmatch(entry.name)
        _require(match)
        info = entry.stat(follow_symlinks=False)
    _require((stat.S_ISFIFO(info.st_mode) or stat.S_ISSOCK(info.st_mode))
             and info.st_uid == os.getuid() and info.st_nlink == 1)
    mode = stat.S_IMODE(info.st_mode)
    _require(mode != 0o700, _BUSY)
    _require(mode == 0o600)
    path = ctypes.create_string_buffer(4096)
    proc = ctypes.CDLL("/usr/lib/libproc.dylib").proc_pidpath
    proc.argtypes = [ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32]
    _require(proc(int(match[1]), path, len(path)) > 0 and path.value == os.fsencode(_SCREEN))
    return entry.name, f"{entry.name} {info.st_dev} {info.st_ino} {info.st_birthtime!r}\n"


def _session(state, sockets, command, env, home, launcher):
    record = state / "session"
    try:
        info = record.lstat()
    except FileNotFoundError:
        saved = None
    else:
        _require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and info.st_nlink == 1
                 and stat.S_IMODE(info.st_mode) == 0o600 and info.st_size <= 200)
        saved = record.read_bytes()
    existing = _endpoint(sockets)
    if existing:
        _require(existing[1].encode() == saved)
        return existing[0]

    label = "ic-" + secrets.token_hex(12)
    # Do not let /usr/bin/screen truncate the private endpoint name.
    _require(len(os.fsencode(sockets / ("123456789." + label))) < 104)
    process = subprocess.run([*command, "-T", "screen-256color", "-dmS", label, launcher],
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             cwd=home, env=env, timeout=5)
    _require(process.returncode == 0)
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        created = _endpoint(sockets)
        if created:
            _require(created[0].split(".", 1)[1] == label)
            with tempfile.NamedTemporaryFile(dir=state, delete=False) as output:
                output.write(created[1].encode())
            os.replace(output.name, record)
            return created[0]
        time.sleep(0.05)
    raise ValueError("Icarus mobile didn't start. Check the local installation on the Mac.")


def _connect(account):
    home = Path(account.pw_dir)
    launcher = _launcher(home)
    state = home / ".local/share/icarus/mobile"
    sockets = state / "s"
    _directory(state, private=True)
    _directory(sockets, private=True)
    lock = os.open(state, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError(_BUSY) from None
        # The server reopens its original config path on every reattach.
        config = state / "screenrc"
        expected = _CONFIG.encode("ascii")
        try:
            with os.fdopen(os.open(config, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as output:
                output.write(expected)
        except FileExistsError:
            info = config.lstat()
            _require(stat.S_ISREG(info.st_mode) and stat.S_IMODE(info.st_mode) == 0o600
                     and info.st_uid == os.getuid() and info.st_nlink == 1
                     and info.st_size == len(expected) and config.read_bytes() == expected)
        env = dict(HOME=str(home), USER=account.pw_name, LOGNAME=account.pw_name,
                   SHELL="/bin/zsh", PATH="/usr/bin:/bin:/usr/sbin:/sbin", LANG="en_US.UTF-8",
                   TERM="xterm-256color", SCREENDIR=str(sockets),
                   SYSSCREENRC="/dev/null", SCREENRC=str(config))
        command = [_SCREEN, "-c", str(config), "-U"]
        name = _session(state, sockets, command, env, home, launcher)
        print("Press Ctrl-A, then d, to detach. Run icarus mobile to reconnect.", flush=True)
        # Strict -r will refuse a client that attached after the last check.
        return subprocess.call([*command, "-A", "-r", name], cwd=home, env=env)
    finally:
        os.close(lock)


def run():
    _require(_terminal(), _TERMINAL)
    try:
        return _connect(pwd.getpwuid(os.getuid()))
    except (AttributeError, KeyError, OSError, RuntimeError, subprocess.SubprocessError):
        raise ValueError(_INVALID) from None
