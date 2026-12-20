"""Run one trusted, user-specified verification command. Never accept model output as argv."""
import contextlib
import os
from pathlib import Path
import re
import selectors
import shlex
import shutil
import signal
import subprocess
import tempfile
import time


# Pass paths as sandbox parameters, never interpolate them into executable policy text.
# Filesystem regex filters on macOS are already case insensitive.
_PROFILE = r"""
(version 1)
(allow default)
(deny network*)
(allow network-outbound (remote ip "localhost:*"))
(allow network-bind network-inbound (local ip "localhost:*"))
(deny file-write*)
(allow file-write* (subpath (param "TEMP")) (literal "/dev/null"))
(deny file-read-data (subpath "/Users"))
(allow file-read-data (subpath (param "WORK")) (subpath (param "TEMP"))
    (subpath (param "UV_PYTHON")) (subpath (param "PYENV")))
(deny file-read* file-read-data file-write*
    (regex #"/[^/]*[.]env[^/]*(/|$)")
    (regex #"/([.](git|aws|ssh|gnupg|netrc|npmrc|pypirc|docker|kube)|id_(rsa|ed25519|ecdsa))(/|$)")
    (regex #"/[^/]*(credential|secret|password|oauth[-_.]?client)[^/]*$")
    (regex #"/[^/]*(private[-_.]?key|auth[-_.]?token|service[-_.]?account)[^/]*$")
    (regex #"[.](key|pem|p12|pfx|keystore|kdbx|jks)$"))
(allow file-read* file-read-data (require-all
    (require-any (subpath "/opt/homebrew/Cellar") (subpath "/usr/local/Cellar")
                 (subpath "/Library/Frameworks/Python.framework")
                 (subpath "/Library/Developer/CommandLineTools/Library/Frameworks/Python3.framework")
                 (subpath "/Applications/Xcode.app/Contents/Developer/Library/Frameworks/Python3.framework")
                 (subpath (param "UV_PYTHON")) (subpath (param "PYENV")))
    (regex #"/lib/python3[.][0-9]+/secrets[.]py$")))
(deny mach-lookup (global-name "com.apple.securityd") (global-name "com.apple.security.agent"))
"""
_CHECK_PATH = re.compile(
    r"(?:^|/)(?:__tests__|tests?|specs?|fixtures?|__fixtures__|__snapshots__)(?:/|$)|"
    r"(?:^|/)(?:conftest\.py|test[^/]*\.py|(?:tests?|specs?|fixtures?)[._-][^/]*|"
    r"[^/]*[-_.](?:tests?|specs?|fixtures?)\.[^/]+|[^/]*\.snap)$", re.I)
_LIMIT = 8192
_SENSITIVE = re.compile(
    r"password|passwd|passphrase|authorization|cookie|secret|credential|bearer\s|"
    r"private[ _-]?key|api[ _-]?key|(?:token|signature|session)[\"']?\s*[:=]|"
    r"\b(?:AKIA|ASIA)[A-Z0-9]{16}|\b(?:sk-|gh[pousr]_|xox[baprs]-|github_pat_)\S+|"
    r"://[^/\s]*@|[a-z0-9/+_=.-]{40,}", re.I)
_INCOMPLETE = re.compile(
    r"\b(?:ran|collected) 0 (?:tests?|items?)\b|\bno (?:matching )?tests? (?:found|ran|collected)\b|"
    r"\b(?:skipped|pending)\s*[=:]\s*[1-9]\d*\b|\b[1-9]\d* (?:skipped|pending)\b|"
    r"\b(?:all tests skipped|tests? skipped|skipping tests)\b|\btests:\s+0 total\b|"
    r"#\s+(?:tests 0|skipped [1-9]\d*)\b|\[no test files\]",
    re.I)


def is_check_path(path: str | Path) -> bool:
    """Keep conventional tests, fixtures and snapshots out of Ultra's editable set."""
    return bool(_CHECK_PATH.search(Path(path).as_posix()))


def _report(raw: bytearray) -> str:
    if len(raw) >= 4 * _LIMIT:
        # The label of a sensitive value might be on the discarded part of the line.
        raw = raw.partition(b"\n")[2]
    text = raw.decode("utf-8", "replace")
    text = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", text)
    text = "".join(c for c in text if c.isprintable() or c in "\n\t")
    text = re.sub(r"-----BEGIN [^-]+-----.*?(?:-----END [^-]+-----|\Z)",
                  "[redacted]", text, flags=re.S)
    lines = ["[redacted]" if _SENSITIVE.search(line) else line for line in text.splitlines()]
    clean = "\n".join(lines)
    return clean[-_LIMIT:].strip()


def _capture(child, timeout: int, tail: bytearray) -> tuple[int, bool]:
    """Drain even noisy commands without retaining unbounded output or waiting on orphan pipes."""
    deadline = time.monotonic() + timeout
    incomplete = False
    with selectors.DefaultSelector() as selector:
        selector.register(child.stdout, selectors.EVENT_READ)
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0 or not selector.select(remaining):
                raise subprocess.TimeoutExpired("check", timeout)
            chunk = os.read(child.stdout.fileno(), 16384)
            if not chunk:
                return child.wait(timeout=max(0, deadline - time.monotonic())), incomplete
            # Look across chunk boundaries even when the summary scrolls out of the report.
            if not incomplete:
                incomplete = bool(_INCOMPLETE.search((tail[-128:] + chunk).decode("utf-8", "replace")))
            tail.extend(chunk)
            if len(tail) > 4 * _LIMIT:
                del tail[:-4 * _LIMIT]


def run_check(command: str, timeout: int = 180) -> tuple[bool, str]:
    """Run against the read-only project with a disposable home and private scratch space."""
    if (not isinstance(command, str) or len(command) > 4096 or not command.isprintable()
            or any(c in command for c in ";&|<>\x60$") or type(timeout) is not int or timeout <= 0):
        return False, "Invalid command or timeout. Supply one command without shell operators."
    try:
        argv = shlex.split(command)
    except ValueError:
        return False, "Invalid command quoting."
    if not argv or not argv[0] or Path(argv[0]).name in {"sh", "zsh", "bash", "fish", "dash", "ksh"}:
        return False, "Supply the executable and arguments directly."

    root = Path.cwd().resolve()
    home = Path.home().resolve()
    if root in {Path("/"), home, home.parent, Path("/private/tmp")}:
        return False, "Run checks inside a project directory."
    path = "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
    venv = root / ".venv/bin"
    if venv.is_dir() and ":" not in str(venv):
        path = f"{venv}:{path}"
    program = shutil.which(argv[0], path=path)
    if not program:
        return False, "Check executable unavailable on the restricted PATH."

    tail = bytearray()
    try:
        with tempfile.TemporaryDirectory(dir="/private/tmp", prefix="icarus-check-") as temp:
            env = dict(PATH=path, HOME=temp, TMPDIR=temp, LANG="en_US.UTF-8", CI="1",
                       NO_COLOR="1", DO_NOT_TRACK="1", PYTHONNOUSERSITE="1",
                       PYTHONDONTWRITEBYTECODE="1", PIP_NO_INDEX="1", HF_HUB_OFFLINE="1",
                       XDG_CACHE_HOME=temp, PYTEST_ADDOPTS="-p no:cacheprovider",
                       npm_config_offline="true", npm_config_update_notifier="false",
                       GIT_TERMINAL_PROMPT="0", ICARUS_ACTIVE="1")
            args = ["/usr/bin/sandbox-exec", "-D", f"WORK={root}", "-D", f"TEMP={temp}",
                    "-D", f"UV_PYTHON={home}/.local/share/uv/python", "-D", f"PYENV={home}/.pyenv/versions",
                    "-p", _PROFILE, program, *argv[1:]]
            with subprocess.Popen(args, shell=False, env=env, start_new_session=True,
                                  stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                  stderr=subprocess.STDOUT) as child:
                try:
                    result, incomplete = _capture(child, timeout, tail)
                finally:
                    # Also stop helpers that outlive their test runner.
                    with contextlib.suppress(ProcessLookupError):
                        os.killpg(child.pid, signal.SIGKILL)
    except subprocess.TimeoutExpired:
        return False, f"Check timed out after {timeout}s.\n{_report(tail)}"
    except OSError as exc:
        return False, f"Sandboxed check unavailable ({type(exc).__name__})."
    output = _report(tail)
    if result:
        return False, f"Check exited {result}.\n{output}"
    if incomplete or _INCOMPLETE.search(output):
        return False, f"Check incomplete. No tests ran or some were skipped.\n{output}"
    return True, output or "Check exited successfully without output."
