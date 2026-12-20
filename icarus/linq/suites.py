"""One fixed, offline test suite for the public Icarus checkout on this Mac.

Only the local policy can select suite inputs. The caller owns one-shot approval
and cancellation. Neither Git commands nor project tools run in the checkout.
"""
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import time


# Icarus 2.1.0, commit 9b36d963578711d04e07a53d702ab2986345516f.
# Review and repin the complete dependency set locally for a different release.
_PINS = {
    "test_ultra.py": "248b2ab9c3f426dbdb0397d749c53b795c8890f98d1bddf6c23f797f635ec905",
    "ultra.py": "30acb20283d8c3edec54b50cf6bff10f551f99de83b5eeb188b60bbe2f2f5069",
    "checks.py": "a9f74c79cf6b502517cb710aefbbaf7fd6cf67df0ba1398b10c64916669c1ac1",
    "runtime.py": "96c479c4fc7f03e0a6a42a4f33caac2f6d8b3e63758c71838a997b6f1ca6124a",
}
_SANDBOX = """
(version 1)
(deny default)
(import "dyld-support.sb")
(allow process-exec (literal (param "PY")))
(allow sysctl-read)
(allow file-read* (subpath "/System") (subpath "/usr/lib")
       (literal "/dev/null") (literal "/dev/random") (literal "/dev/urandom")
       (subpath (param "PYROOT")) (subpath (param "TEMP")))
(allow file-write* (subpath (param "WORK")) (literal "/dev/null"))
(deny network*)
"""
_RUN = """
import hashlib, json, pathlib, sys, tempfile, unittest
root = pathlib.Path.cwd()
if pathlib.Path(tempfile.gettempdir()) != root / "work":
    sys.exit(3)
src = root / "src"
pins = json.loads(sys.argv[1])
for name, digest in pins.items():
    if hashlib.sha256((src / name).read_bytes()).hexdigest() != digest:
        sys.exit(3)
sys.path.insert(0, str(src))
import test_ultra
suite = unittest.defaultTestLoader.loadTestsFromModule(test_ultra)
result = unittest.TestResult()
suite.run(result)
ok = (result.testsRun == 7 and result.wasSuccessful() and not result.skipped
      and not result.expectedFailures and not result.unexpectedSuccesses)
sys.exit(0 if ok else 4)
"""
_TIMEOUT = 15


def _require(ok):
    if not ok:
        raise ValueError("Unapproved suite, changed project or unavailable sandbox.")


def _read(path, digest):
    _require(path.is_absolute() and path.resolve(strict=True) == path)
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW_ANY | os.O_NONBLOCK), "rb") as f:
        st = os.fstat(f.fileno())
        _require(stat.S_ISREG(st.st_mode) and st.st_nlink==1 and st.st_uid==os.getuid()
                 and not st.st_mode & 0o022 and 0 < st.st_size < 65536)
        raw = f.read(65536)
    _require(len(raw)==st.st_size and hashlib.sha256(raw).hexdigest()==digest)
    return raw


def _inputs(locker, alias):
    _require(type(alias) is str and alias == "icarus" and sys.platform == "darwin")
    try:
        try:
            root = locker.root(alias)
        except ValueError:
            # The installer can bind four public files without granting project access.
            pin=Path.home()/".local/share/icarus/linq/suite-root"
            _require(pin.resolve()==pin and pin.stat().st_uid==os.getuid() and
                     not pin.stat().st_mode & 0o077 and pin.stat().st_size<=4096)
            root=Path(pin.read_text())
        _require(root.name=="icarus-local" and root.is_absolute() and root.resolve()==root)
        st = root.stat()
        _require(st.st_uid==os.getuid() and not st.st_mode & 0o022)
        sources = {n:_read(root / "icarus" / n, h) for n,h in _PINS.items()}
        # Bind approval to both the registered checkout and reviewed runner.
        digest = hashlib.sha256(json.dumps([_PINS,_RUN,_SANDBOX],sort_keys=True).encode()).hexdigest()
        spec = dict(alias=alias, suite="ultra-2.1.0", identity=f"{st.st_dev}-{st.st_ino}",
                    digest=digest)
        return spec, sources
    except (OSError, AttributeError, RuntimeError):
        raise ValueError("Cannot verify the pinned Icarus tests.") from None


def propose(locker, alias: str):
    spec, _ = _inputs(locker, alias)
    preview = ("Run the 7 pinned Icarus 2.1.0 Ultra supervisor tests in an offline sandbox "
               "on a temporary copy of icarus-local. No model calls or project changes. "
               "Suite " + spec["digest"][:12])
    return spec, preview


def _guard(cancelled):
    if cancelled():
        raise RuntimeError("Test run cancelled.")


def _invoke(folder, cancelled):
    py, prefix = Path(sys.executable).resolve(), Path(sys.base_prefix).resolve()
    _require(py.is_relative_to(prefix / "bin") and
             prefix not in (Path("/"),Path.home(),Path("/usr"),Path("/opt"),Path("/Users")))
    work = folder / "work"
    args = ["/usr/bin/sandbox-exec", "-D", f"PY={py}", "-D", f"PYROOT={prefix}",
            "-D", f"TEMP={folder}", "-D", f"WORK={work}", "-p", _SANDBOX,
            str(py), "-ISB", "-c", _RUN, json.dumps(_PINS)]
    env = dict(HOME=str(work), TMPDIR=str(work), PATH="/usr/bin:/bin", LANG="en_US.UTF-8")
    _guard(cancelled)
    with subprocess.Popen(args, cwd=folder, env=env, start_new_session=True, umask=0o077,
                          stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL, close_fds=True) as proc:
        try:
            deadline = time.monotonic() + _TIMEOUT
            while proc.poll() is None:
                _guard(cancelled)
                if time.monotonic() >= deadline:
                    raise RuntimeError("Test run timed out.")
                try:
                    proc.wait(timeout=.15)
                except subprocess.TimeoutExpired:
                    continue
            _guard(cancelled)
            return proc.returncode
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()


def execute(locker, spec, cancelled) -> str:
    """Revalidate approval inputs. Import only the pinned snapshot in isolation."""
    _guard(cancelled)
    _require(type(spec) is dict)
    expected, sources = _inputs(locker, spec.get("alias"))
    _require(expected==spec)
    try:
        with tempfile.TemporaryDirectory(dir="/private/tmp",prefix="icarus-suite-") as folder:
            root = Path(folder)
            (root / "work").mkdir(mode=0o700)
            (root / "src").mkdir(mode=0o700)
            for name, data in sources.items():
                path = root / "src" / name
                with path.open("xb") as f:
                    os.fchmod(f.fileno(),0o400)
                    f.write(data)
            code = _invoke(root,cancelled)
    except (OSError, subprocess.SubprocessError):
        raise RuntimeError("Sandbox unavailable. No unsandboxed fallback.") from None
    _guard(cancelled)
    _require(_inputs(locker,"icarus")[0]==expected)
    if code==0:
        return "All 7 pinned Ultra supervisor tests passed in an offline sandbox. No project files changed."
    if code==4:
        return "The pinned Ultra supervisor tests failed or were incomplete. No project files changed."
    raise RuntimeError("Sandboxed test run could not be verified.")
