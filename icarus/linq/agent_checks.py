"""Run approved unittest discovery on an isolated, read-only second snapshot.

The caller supplies its own private temporary work directory, never a project
root. A test result is evidence from project code, not authority to publish,
apply changes or approve another action. The child never receives a credential,
the original path, or a writable filesystem. No unsandboxed fallback.
"""
import ctypes
import os
from pathlib import Path
import re
import stat
import struct
import subprocess
import sys
import tempfile
import time

import project
import public_reference as refs


_TIMEOUT = 15
_RSS = 384 * 1024**2
_PER_FILE = 64 * 1024
_TOTAL = 2 * 1024**2
_WITHHELD = "I couldn't verify the isolated Python checks. The result is withheld."
_EMPTY = "No eligible Python tests ran. The result is withheld."
_CHANGED = ("A copied test or package marker was added, removed or changed. "
            "I won't count that as verification. The result is withheld.")
_CANCELLED = "Python checks cancelled. The result is withheld."
_TIMEOUT_MSG = "Python checks exceeded the time limit. The result is withheld."
_MEMORY_MSG = "Python checks exceeded the memory limit. The result is withheld."
_RECORD = struct.Struct(">4sIIII")
_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,99}")
_SANDBOX = """
(version 1)
(deny default)
(import "dyld-support.sb")
(allow process-exec (literal (param "PY")))
(allow file-read* (literal (param "PY")) (literal (param "LIB"))
       (subpath (param "STD")) (subpath (param "COPY"))
       (literal "/dev/null") (literal "/dev/urandom"))
(deny file-read* (subpath (param "SITE")) (subpath (param "DIST")))
(deny process-fork)
(deny network*)
"""
# Only a small, fixed-size result record ever reaches the parent. Both normal
# output channels go to /dev/null before discovery imports any project code.
_RUN = """
import os, resource, struct, sys
fd = os.dup(1)
os.dup2(2, 1)
for which, limit in ((resource.RLIMIT_NPROC, 0), (resource.RLIMIT_FSIZE, 0),
                     (resource.RLIMIT_CORE, 0), (resource.RLIMIT_CPU, 8),
                     (resource.RLIMIT_NOFILE, 32)):
    resource.setrlimit(which, (limit, limit))
stdlib = sys.argv[1]
sys.path[:] = [stdlib, stdlib + '/lib-dynload']
import unittest
suite = unittest.defaultTestLoader.discover('.')
result = unittest.TestResult()
suite.run(result)
skips = len(result.skipped) + len(result.expectedFailures)
fails = len(result.failures) + len(result.unexpectedSuccesses)
errors = len(result.errors)
if result.shouldStop or not all(name in sys.modules for name in sys.argv[2:]):
    errors += 1
if not result.wasSuccessful() and not (fails or errors):
    errors += 1
os.write(fd, struct.pack('>4sIIII', b'ICT1', result.testsRun, fails, errors, skips))
os.close(fd)
"""


class _Rejected(ValueError):
    pass


def _check(condition):
    if not condition:
        raise _Rejected(_WITHHELD)


def _guard(cancelled, deadline):
    if cancelled() is not False:
        raise _Rejected(_CANCELLED)
    if time.monotonic() >= deadline:
        raise _Rejected(_TIMEOUT_MSG)


def _private(work):
    _check(isinstance(work, Path) and work.is_absolute() and ".." not in work.parts)
    # macOS presents the temporary root via /var, a system alias of /private/var.
    tmp = Path(tempfile.gettempdir())
    for root in (tmp, tmp.resolve(strict=True), Path("/private/tmp")):
        if work != root and work.is_relative_to(root):
            path = root.resolve(strict=True) / work.relative_to(root)
            _check(path == path.resolve(strict=True))
            info = path.stat()
            _check(stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid()
                   and stat.S_IMODE(info.st_mode) == 0o700)
            return path
    raise _Rejected(_WITHHELD)


def _protected(path):
    """Discovery modules plus package, test helper and fixture code."""
    leaf = path.rsplit("/", 1)[-1].lower()
    return (leaf.endswith(".py") and (leaf.startswith("test") or leaf == "__init__.py"
                                     or project._TEST.search(path) is not None))


def _copy(work, dest, cancelled, deadline, *, baseline=None):
    """Filter again, even when the caller has already filtered its work copy."""
    remaining = None
    if baseline is not None:
        _check(type(baseline) is dict and len(baseline) <= 512 and all(
            type(name) is str and type(value) is str for name, value in baseline.items()))
        remaining = {name: value.encode("utf-8") for name, value in baseline.items() if _protected(name)}
    tests = []
    packages = set()
    entries = files = total = 0

    def visit(folder, parts):
        nonlocal entries, files, total
        _check(len(parts) <= 10)
        fd = os.open(folder, os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW_ANY)
        try:
            with os.scandir(fd) as listing:
                for entry in listing:
                    _guard(cancelled, deadline)
                    entries += 1
                    _check(entries <= 512 and entry.name != ".git" and not entry.is_symlink())
                    name = entry.name
                    if not parts and name.casefold() == refs.DIRECTORY:
                        continue
                    if entry.is_dir(follow_symlinks=False):
                        if name.startswith(".") or name == "__pycache__":
                            continue
                        info = entry.stat(follow_symlinks=False)
                        _check(_NAME.fullmatch(name) and not project._PRIVATE_PATH.search(name)
                               and info.st_uid == os.getuid() and not info.st_mode & 0o022)
                        visit(folder / name, (*parts, name))
                        continue
                    if not name.lower().endswith(".py"):
                        continue
                    files += 1
                    stem = name[:-3]
                    _check(name.endswith(".py") and files <= 128 and _NAME.fullmatch(stem)
                           and not project._PRIVATE_PATH.search(name)
                           and entry.is_file(follow_symlinks=False))
                    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
                    with os.fdopen(os.open(name, flags, dir_fd=fd), "rb") as source:
                        info = os.fstat(source.fileno())
                        _check(stat.S_ISREG(info.st_mode) and info.st_nlink == 1
                               and info.st_uid == os.getuid() and not info.st_mode & 0o022
                               and info.st_size <= _PER_FILE)
                        data = source.read(_PER_FILE + 1)
                        _check(len(data) == info.st_size and os.fstat(source.fileno()).st_ctime_ns == info.st_ctime_ns)
                    total += len(data)
                    # Compare exactly the bytes going into the isolated snapshot.
                    # Even an empty baseline forbids inventing project tests.
                    relative = "/".join((*parts, name))
                    if remaining is not None and _protected(relative):
                        if remaining.pop(relative, None) != data:
                            raise _Rejected(_CHANGED)
                    if name.lower() == "__init__.py":
                        # No package hook from the source or the agent may run
                        # during discovery. Generate clean markers below.
                        _check(not data)
                        continue
                    _check(total <= _TOTAL and b"\x00" not in data
                           and not project._SENSITIVE.search(data.decode("utf-8")))
                    target = dest.joinpath(*parts, name)
                    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                    with target.open("xb") as out:
                        os.fchmod(out.fileno(), 0o400)
                        out.write(data)
                    if name.startswith("test"):
                        tests.append(".".join((*parts, stem)))
                        packages.update(parts[:i] for i in range(1, len(parts) + 1))
        finally:
            os.close(fd)

    visit(work, ())
    if remaining:
        raise _Rejected(_CHANGED)
    if not tests:
        raise _Rejected(_EMPTY)
    # Python 3.12 unittest descends into packages only. Supply empty markers
    # in this second copy, without touching the workspace or running hooks.
    for parts in sorted(packages):
        _guard(cancelled, deadline)
        dest.joinpath(*parts, "__init__.py").touch(mode=0o400, exist_ok=False)
    return sorted(tests)


def _command(folder, tests):
    py, prefix = Path(sys.executable).resolve(strict=True), Path(sys.base_prefix).resolve(strict=True)
    version = f"python{sys.version_info.major}.{sys.version_info.minor}"
    stdlib = prefix / "lib" / version
    _check(py.parent == prefix / "bin" and py.name.startswith("python")
           and stdlib.resolve(strict=True) == stdlib and stdlib.is_dir())
    library = stdlib.with_name("lib" + version + ".dylib")
    if prefix.parent.parent.name == "Python.framework":
        # The framework bin/ launcher re-execs this same runtime. Select it
        # directly, preserving a single exact executable in the sandbox.
        py = prefix / "Resources/Python.app/Contents/MacOS/Python"
        library = prefix / "Python"
        _check(py.resolve(strict=True) == py and library.resolve(strict=True) == library)
    bindings = dict(PY=py, STD=stdlib, LIB=library,
                    SITE=stdlib / "site-packages", DIST=stdlib / "dist-packages", COPY=folder)
    args = ["/usr/bin/sandbox-exec"]
    for key, value in bindings.items():
        args.extend(("-D", f"{key}={value}"))
    return [*args, "-p", _SANDBOX, str(py), "-ISB", "-c", _RUN, str(stdlib), *tests]


def _invoke(folder, tests, cancelled, deadline):
    args = _command(folder, tests)
    # Darwin does not enforce a useful RLIMIT_AS. Sample the child's resident
    # and physical footprint from outside the sandbox. This is a watchdog, not
    # a hard allocation cap. rusage_info_v0 = UUID[16] + ten uint64_t fields.
    usage = ctypes.CDLL("/usr/lib/libproc.dylib").proc_pid_rusage
    usage.argtypes = (ctypes.c_int, ctypes.c_int, ctypes.c_void_p)
    usage.restype = ctypes.c_int
    record = (ctypes.c_uint64 * 12)()
    _guard(cancelled, deadline)
    with subprocess.Popen(args, cwd=folder, close_fds=True, start_new_session=True,
                          env=dict(HOME=str(folder), TMPDIR=str(folder), LANG="en_US.UTF-8"),
                          stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, umask=0o077) as child:
        try:
            while child.poll() is None:
                _guard(cancelled, deadline)
                if usage(child.pid, 0, ctypes.byref(record)) != 0:
                    _check(child.poll() is not None)
                    break
                if max(record[8], record[9]) > _RSS:
                    raise _Rejected(_MEMORY_MSG)
                try:
                    child.wait(timeout=0.04)
                except subprocess.TimeoutExpired:
                    pass
            _check(child.returncode == 0)
            os.set_blocking(child.stdout.fileno(), False)
            data = child.stdout.read(_RECORD.size + 1)
            _check(data and len(data) == _RECORD.size)
            return _RECORD.unpack(data)
        finally:
            if child.poll() is None:
                child.kill()
                child.wait()


def run(work: Path, cancelled, *, baseline=None) -> str:
    """Use the original screened text map for projects. Only scratch omits it."""
    try:
        deadline = time.monotonic() + _TIMEOUT
        _guard(cancelled, deadline)
        _check(sys.platform == "darwin")
        source = _private(work)
        with tempfile.TemporaryDirectory(prefix="icarus-check-", dir="/private/tmp") as temp:
            folder = Path(temp)
            tests = _copy(source, folder, cancelled, deadline, baseline=baseline)
            tag, count, failed, errors, skipped = _invoke(folder, tests, cancelled, deadline)
        _guard(cancelled, deadline)
        _check(tag == b"ICT1" and max(count, failed, errors, skipped) <= 10000)
        if failed or errors or skipped:
            raise _Rejected(f"Python checks ran {count}. Failures {failed}, errors {errors}, "
                            f"skipped {skipped}. The result is withheld.")
        if not count:
            raise _Rejected(_EMPTY)
        noun = "test" if count == 1 else "tests"
        return f"{count} Python {noun} passed in an offline sandbox."
    except _Rejected:
        raise
    except Exception:
        raise ValueError(_WITHHELD) from None
