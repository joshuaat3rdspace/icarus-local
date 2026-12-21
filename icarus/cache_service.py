"""One fixed, approval-bound Mac cache action. No paths or options come from chat."""
import hashlib
import json
import os
from pathlib import Path
import pwd
import re
import stat
import subprocess
import sys
import time


_TAG = b"Signature: 8a477f597d28d172789f06886806bc55"
_BUCKET = re.compile(r"(?:archive|builds|built-wheels|environments|flat-index|git|"
                     r"interpreter|sdists|simple|wheels)-v[0-9]{1,3}")
_FLAGS = ("cache", "prune", "--offline", "--no-config", "--no-python-downloads",
          "--no-progress", "--cache-dir")
_DATA = "/System/Volumes/Data"
_TIMEOUT = 60
_SANDBOX = """
(version 1)
(deny default)
(import "dyld-support.sb")
(allow process-exec (literal (param "UV")))
(allow sysctl-read)
(allow file-read* (subpath "/System") (subpath "/usr/lib")
       (literal "/dev/null") (literal "/dev/random") (literal "/dev/urandom")
       (literal (param "UV")) (subpath (param "CACHE")))
(allow file-read-metadata (literal "/") (literal "/Users")
       (literal "/private") (literal "/private/tmp")
       (literal (param "HOME")) (literal (param "PARENT")))
(allow file-write-unlink (subpath (param "CACHE")))
(allow file-write-data (literal (param "LOCK")))
(deny file-write-unlink (literal (param "CACHE")) (literal (param "TAG"))
       (literal (param "LOCK")))
(deny network*)
"""
_UNAVAILABLE = "I couldn't verify the local uv installation, cache, sandbox or disk measurements."
_REFUSED = "I couldn't recheck the approved uv cache and measurements. No prune started."
_INCOMPLETE = "I couldn't verify that uv finished. The cache may have changed. Check it before retrying."
_ERRORS = (OSError, ValueError, RuntimeError, KeyError, AttributeError, subprocess.SubprocessError)


def _home():
    # Resolve the account once from the OS, independent of shell configuration.
    return Path(pwd.getpwuid(os.getuid()).pw_dir)


def _require(ok):
    if not ok:
        raise ValueError(_UNAVAILABLE)


def _identity(st):
    return st.st_dev, st.st_ino, st.st_mode, st.st_uid


def _file(path, data_device, *, content=None, executable=False):
    flags = os.O_RDONLY | os.O_NOFOLLOW_ANY | os.O_NONBLOCK
    with os.fdopen(os.open(path, flags), "rb") as f:
        st = os.fstat(f.fileno())
        _require(stat.S_ISREG(st.st_mode) and st.st_nlink == 1 and st.st_uid == os.getuid()
                 and st.st_dev == data_device and not st.st_mode & 0o6000)
        if content is None and not executable:
            # uv creates its empty coordination file with mode 0666. Never
            # accept a link to another file, or a nonempty file, in its place.
            _require(path.name == ".lock" and st.st_size == 0)
            return _identity(st)
        _require(not st.st_mode & 0o022)
        if executable:
            _require(st.st_mode & stat.S_IXUSR and 0 < st.st_size <= 256 * 1024**2)
            _require(f.read(4) in (b"\xcf\xfa\xed\xfe", b"\xca\xfe\xba\xbe", b"\xca\xfe\xba\xbf"))
            f.seek(0)
            digest = hashlib.file_digest(f, "sha256").hexdigest()
            _require(os.fstat(f.fileno()).st_ctime_ns == st.st_ctime_ns)
            return _identity(st), st.st_size, st.st_ctime_ns, digest
        _require(st.st_size == len(content) and f.read(len(content) + 1) == content)
        return _identity(st), st.st_ctime_ns


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def _inputs():
    _require(sys.platform == "darwin" and os.getuid() != 0 and hasattr(os, "O_NOFOLLOW_ANY"))
    _require(os.access("/usr/bin/sandbox-exec", os.X_OK))
    home = _home()
    _require(home.is_absolute() and len(home.parts) >= 3 and home.resolve(strict=True) == home
             and str(home).isprintable())
    uv, cache = home / ".local/bin/uv", home / ".cache/uv"
    device = os.stat(_DATA).st_dev

    def directory(path):
        st = path.lstat()
        _require(stat.S_ISDIR(st.st_mode) and st.st_uid == os.getuid()
                 and not st.st_mode & 0o022 and st.st_dev == device)
        return _identity(st)

    roots = [directory(p) for p in (home, uv.parent.parent, uv.parent, cache.parent, cache)]
    binary = _file(uv, device, executable=True)
    marker = _file(cache / "CACHEDIR.TAG", device, content=_TAG)
    lock = _file(cache / ".lock", device)
    ignore = _file(cache / ".gitignore", device, content=b"*")
    # Refuse unexpected top-level contents rather than letting uv classify an
    # unrelated folder as obsolete. Nested wheel links are normal uv metadata.
    buckets = {}
    with os.scandir(cache) as entries:
        for entry in entries:
            if entry.name in ("CACHEDIR.TAG", ".lock", ".gitignore"):
                continue
            _require(len(buckets) < 64 and _BUCKET.fullmatch(entry.name))
            buckets[entry.name] = directory(cache / entry.name)
    _require(buckets)
    binding = _digest([str(home), roots, binary, marker, lock, ignore, _FLAGS, _SANDBOX])
    return dict(operation="uv-prune-v1", binding=binding, layout=_digest(buckets)), uv, cache


def _measure(cache):
    result = subprocess.run(["/usr/bin/du", "-skxP", str(cache)], cwd="/",
                            env={"PATH": "/usr/bin:/bin", "LC_ALL": "C"},
                            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, timeout=25, check=True)
    count, sep, name = result.stdout.partition(b"\t")
    _require(sep and count.isdigit() and len(count) <= 16 and name == os.fsencode(cache) + b"\n")
    volume = os.statvfs(_DATA)
    unit = volume.f_frsize or volume.f_bsize
    _require(unit > 0 and 0 <= volume.f_bavail <= volume.f_blocks and volume.f_blocks > 0)
    return int(count) * 1024, volume.f_bavail * unit


def _size(value):
    if value >= 10**9:
        return f"{value / 10**9:.2f} GB"
    if value >= 10**6:
        return f"{value / 10**6:.2f} MB"
    return f"{value // 1024} KiB"


def propose():
    """Read-only. Only the caller may issue a one-time approval for this spec."""
    try:
        spec, _, cache = _inputs()
        allocated, free = _measure(cache)
        _require(_inputs()[0] == spec)
    except _ERRORS:
        raise ValueError(_UNAVAILABLE) from None
    preview = (f"Prune unreachable packages in the local uv cache offline? "
               f"Cache estimate {_size(allocated)}. Startup disk free {_size(free)}. "
               "Savings are unknown. uv can also remove cached environments. "
               "You may need to recreate them or download packages again.")
    return spec, preview


def _invoke(uv, cache, cancelled):
    args = ["/usr/bin/sandbox-exec", "-D", f"UV={uv}", "-D", f"CACHE={cache}",
            "-D", f"LOCK={cache}/.lock", "-D", f"TAG={cache}/CACHEDIR.TAG",
            "-D", f"HOME={cache.parent.parent}", "-D", f"PARENT={cache.parent}",
            "-p", _SANDBOX, str(uv), *_FLAGS, str(cache)]
    env = dict(PATH="/usr/bin:/bin", LANG="en_US.UTF-8", HOME="/", UV_LOCK_TIMEOUT="3")
    with subprocess.Popen(args, cwd="/", env=env, close_fds=True, umask=0o077,
                          start_new_session=True, stdin=subprocess.DEVNULL,
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as proc:
        try:
            deadline = time.monotonic() + _TIMEOUT
            while proc.poll() is None:
                if cancelled() or time.monotonic() >= deadline:
                    return False
                try:
                    proc.wait(timeout=.15)
                except subprocess.TimeoutExpired:
                    continue
            return proc.returncode == 0
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()


def execute(spec, cancelled):
    """Called once, after approval consumption. No fallback, retries or dynamic flags."""
    if cancelled():
        return "Cancelled before starting the uv prune."
    try:
        expected, uv, cache = _inputs()
        _require(type(spec) is dict and spec == expected)
        before, free = _measure(cache)
        _require(_inputs()[0] == expected)
    except _ERRORS:
        return _REFUSED
    if cancelled():
        return "Cancelled before starting the uv prune."
    try:
        if not _invoke(uv, cache, cancelled) or cancelled():
            return _INCOMPLETE
        # A successful prune can itself remove obsolete versioned buckets.
        _require(_inputs()[0]["binding"] == expected["binding"])
        after, remaining = _measure(cache)
        _require(_inputs()[0]["binding"] == expected["binding"] and not cancelled())
    except _ERRORS:
        return _INCOMPLETE
    return (f"uv finished pruning offline. Cache estimate went from {_size(before)} to {_size(after)}. "
            f"Startup disk free went from {_size(free)} to {_size(remaining)}. "
            "Shared files and other disk activity can affect these numbers.")
