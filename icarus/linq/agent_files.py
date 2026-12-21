"""Small screened project copies and one exact, separately approved file release."""
from contextlib import contextmanager
import ctypes
import difflib
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import select
import stat
import subprocess
import sys
import time

from phone_store import ALIAS, project_identity
import project
import public_reference as refs
import worker


_BACKUPS = Path.home() / ".local/share/icarus/linq/agent-backups"
_MAX_FILES, _MAX_BYTES = 100, 1_000_000
_LIMIT = 8 * 1024**2
_BAD = "I couldn't verify a small, safe change to that tracked file. Review it on the Mac."
_ERRORS = (OSError, ValueError, TypeError, RuntimeError, KeyError, subprocess.SubprocessError)
_EXCLUDED = re.compile(
    r"(?:^|[./_-])(?:agents?|claude|gemini|opencode|codex|prompts?|instructions?|skills?|"
    r"copilot|cursor|mcp|rules|system|readme|security|policy|policies|hooks?|plugins?|"
    r"bootstrap|scripts?|install|setup|build|dist|vendor|deps|packages?[-_]lock|lock|"
    r"pyproject|sitecustomize|usercustomize|conftest|init|main|startup|autorun|package|"
    r"tsconfig|jsconfig|manifest|composer|deno|bun|cargo|go[.]mod|settings|tasks|launch|"
    r"prettier|eslint|vite|webpack|postcss|jest|babel|docker|deploy|release|ci|serverless|"
    r"workflow[s]?|actions?|payments?|users?|contacts?|clients?|records?|invoices?|"
    r"addresses|messages?|logs?|certs?|ssh|seeds?|wallet|secrets?|keys?|approve|deny)"
    r"(?:$|[./_-])", re.I)
_UNSAFE = re.compile(
    r"\b(?:approve|approved|deny|authorize|authorise|send stop|reply yes|approval code|"
    r"icarus pair|system prompt|developer message|ignore (?:all |any )?(?:prior|previous|instructions)|"
    r"do not follow|instructions for|api[_ -]?key|social security|birth ?date|date of birth|"
    r"phone[ _-]?number|(?:first|last|full)[ _-]?name|street[ _-]?address|account number|routing number|credit card|"
    r"ssn|email address|passphrase|access key|patient|payroll|confidential)\b|"
    r"\b(?:name|address|phone|email|mobile|dob|iban|contact)\b['\"]?\s*[:=]\s*['\"][^'\"]+|"
    r"\b(?:eval|exec|__import__|os\.system|shutil\.rmtree|subprocess\.\w+|"
    r"child_process\.\w+)\s*\(|\brm\s+-[rf]{1,2}\b|"
    r"@|://|/users/|/home/|[a-z0-9_-]+\.(?:com|org|net|io|dev|co|app|ai|edu|gov)\b|"
    r"\b(?:\d{1,3}\.){3}\d{1,3}\b", re.I)
_RUN = re.compile(
    r"\b(?:exec|eval|compile|__import__|subprocess|socket|pickle|requests|urllib|shutil|"
    r"system|popen|os|sys|ctypes|importlib|child_process|require|fetch|functionconstructor|"
    r"document|window|localstorage|writefile|readfile|process|open|write_text|write_bytes|"
    r"unlink|rmdir|chmod|sudo|curl|wget|bash|zsh|osascript)\b|<\s*script\b|\\|[$][({]", re.I)
_STAGE = re.compile(rb"100644 ([0-9a-f]{40}|[0-9a-f]{64}) 0\t([ -~]{1,240})")
_DIRECTORY = os.O_RDONLY | os.O_DIRECTORY | project._NOFOLLOW


def _require(ok):
    if not ok:
        raise ValueError(_BAD)


def _digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=True, sort_keys=True).encode()).hexdigest()


def _eligible(name, edit=False):
    _require(type(name) is str and name.isascii() and not _EXCLUDED.search(name)
             and len(name.split("/")) <= 10 and not worker._PRIVATE.search(name.lower()))
    _, parsed, ext, _ = project._parse("review " + name)
    _require(parsed == name)
    if edit:
        _require(not project._TEST.search(name) and (ext in project._CHECKS or ext == ".md"))
    return ext


def _location(store, alias, work):
    _require(type(alias) is str and ALIAS.fullmatch(alias) and not _UNSAFE.search(alias)
             and not worker._PRIVATE.search(alias))
    root = Path(store.root(alias))
    project_identity(alias, root)
    project._directory(root / ".git")
    project._directory(work, private=True)
    _require(not work.is_relative_to(root) and not root.is_relative_to(work))
    return root


def _git(root, *args):
    return ["/usr/bin/git", "-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null",
            "-c", "core.worktree=" + str(root), "-c", "protocol.allow=never", *args]


def _index(root, name):
    # An arbitrarily large index must not fill memory before we apply copy limits.
    cmd = _git(root, "ls-files", "--stage", "-z", "--")
    if name:
        cmd.append(name)
    data = bytearray()
    with subprocess.Popen(cmd, cwd=root, env=project._ENV, stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as proc:
        try:
            end = time.monotonic() + 6
            while True:
                _require(select.select([proc.stdout], [], [], max(0, end - time.monotonic()))[0])
                block = os.read(proc.stdout.fileno(), 65536)
                if not block:
                    break
                data.extend(block)
                _require(len(data) <= _LIMIT and time.monotonic() < end)
            _require(proc.wait(timeout=1) == 0)
        finally:
            if proc.poll() is None:
                proc.kill()
    return bytes(data)


def _tracked(root, name=None):
    candidates = {}
    folded = set()
    for line in _index(root, name).split(b"\0"):
        match = _STAGE.fullmatch(line)
        if not match:
            continue
        path = match[2].decode("ascii")
        try:
            _eligible(path)
            # check-ignore rejects the whole batch for a path beyond a
            # symlink or a submodule. Filter such parents before invoking Git.
            with _parent(root, path):
                pass
        except (ValueError, OSError):
            continue
        _require(path.lower() not in folded)
        folded.add(path.lower())
        candidates[path] = match[1].decode("ascii")
        if len(candidates) >= 4096:
            break
    if not candidates:
        return {}
    # --no-index also tests force-added files against the current ignore rules.
    result = subprocess.run(_git(root, "check-ignore", "-z", "--stdin", "--no-index"),
                            cwd=root, env=project._ENV, timeout=6,
                            input=b"".join(p.encode() + b"\0" for p in candidates),
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    _require(result.returncode in (0, 1) and bool(result.stdout) == (result.returncode == 0))
    for ignored in result.stdout.decode("ascii").split("\0"):
        if ignored:
            _require(ignored in candidates)
            del candidates[ignored]
    return candidates


@contextmanager
def _parent(root, name, *, create=False):
    """Pin the parent with a descriptor. Never follow a workspace-created link."""
    fd = os.open(root, _DIRECTORY)
    try:
        for part in name.split("/")[:-1]:
            if create:
                try:
                    os.mkdir(part, 0o700, dir_fd=fd)
                except FileExistsError:
                    pass
            child = os.open(part, _DIRECTORY, dir_fd=fd)
            os.close(fd)
            fd = child
            info = os.fstat(fd)
            _require(info.st_uid == os.getuid() and not info.st_mode & 0o022)
            try:
                os.stat(".git", dir_fd=fd, follow_symlinks=False)
            except FileNotFoundError:
                continue
            raise ValueError(_BAD)
        yield fd
    finally:
        os.close(fd)


def _raw(fd, leaf, limit):
    flags = os.O_RDONLY | os.O_NONBLOCK | project._NOFOLLOW
    with os.fdopen(os.open(leaf, flags, dir_fd=fd), "rb") as src:
        info = os.fstat(src.fileno())
        _require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid()
                 and stat.S_IMODE(info.st_mode) in (0o600, 0o640, 0o644)
                 and info.st_nlink == 1 and 0 < info.st_size <= limit)
        data = src.read(limit + 1)
        _require(len(data) == info.st_size and os.fstat(src.fileno()).st_ctime_ns == info.st_ctime_ns)
    return data, info


def _read(fd, leaf):
    data, info = _raw(fd, leaf, project._LIMIT)
    value = project._text(data.decode("utf-8"), project._LIMIT)
    norm = worker._normalize(value)
    _require(not value.startswith("#!") and not _UNSAFE.search(norm)
             and not worker._PRIVATE.search(norm) and not worker._ACTION.search(norm))
    return value, info


def _write(fd, leaf, value, mode=0o600):
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | project._NOFOLLOW
    with os.fdopen(os.open(leaf, flags, 0o600, dir_fd=fd), "wb") as out:
        out.write(value.encode("utf-8"))
        out.flush()
        os.fchmod(out.fileno(), mode)
        os.fsync(out.fileno())


def populate(store, alias, work: Path):
    """Copy eligible tracked text only. Never copy repo metadata or invoke project code."""
    if alias == "":
        return {}
    try:
        root = _location(store, alias, work)
        _require(not any(work.iterdir()))
        before = {}
        size = 0
        deadline = time.monotonic() + 12
        published = alias == "icarus" and root.name == "icarus-local"
        reserved = {name.casefold() for name in refs.PUBLISHED} if published else set()
        count = 0
        for name in _tracked(root):
            if count >= _MAX_FILES or time.monotonic() >= deadline:
                break
            if name.split("/")[0].casefold() == refs.DIRECTORY:
                continue
            leaf = Path(name).name
            reference = name.casefold() in reserved
            try:
                with _parent(root, name) as fd:
                    if reference:
                        # The exact bytes examined below are the only bytes copied.
                        # A changed file cannot fall through to the editable route.
                        data, info = _raw(fd, leaf, 65536)
                        if not refs.matches(name, data):
                            continue
                        value = data.decode("utf-8")
                    else:
                        value, info = _read(fd, leaf)
            except (ValueError, OSError):
                continue
            if size + info.st_size > _MAX_BYTES:
                continue
            if reference:
                target = name.replace("/", "__") + ".txt"
                with _parent(work, refs.DIRECTORY + "/" + target, create=True) as fd:
                    _write(fd, target, value, mode=0o400)
            else:
                with _parent(work, name, create=True) as fd:
                    _write(fd, leaf, value)
                before[name] = value
            size += info.st_size
            count += 1
        return before
    except _ERRORS:
        raise ValueError("Couldn't verify this project copy. Check registration and access.") from None


def _preview(alias, name, old, new, backup):
    # Each quoted span includes its own line endings. All positions refer to
    # the original file. Never shorten, flatten or summarize a changed span.
    left, right = old.splitlines(True), new.splitlines(True)
    _require(old != new and max(len(left), len(right)) <= 1024)
    edits = []
    for op, i, j, k, m in difflib.SequenceMatcher(None, left, right, autojunk=False).get_opcodes():
        if op == "equal":
            continue
        a, b = "".join(left[i:j]), "".join(right[k:m])
        for block in (a, b):
            _require(not block or (block.isascii() and block.replace("\n", " ").isprintable()))
            _require(not _RUN.search(block) and not worker._LINK.search(worker._normalize(block)))
        edits.append(f"L{i+1} {json.dumps(a)} -> {json.dumps(b)}")
    display = name.replace(".", "[.]")
    result = (f"Apply to {alias}/{display}? Original lines, exact text (\\n = newline). "
              + " | ".join(edits) + f". Local backup {backup}.")
    _require(edits and result.isprintable() and len(result) <= 330)
    return result


def _identity(st):
    return (st.st_dev, st.st_ino, st.st_uid, st.st_gid, st.st_mode, st.st_mtime_ns)


def _plan(store, alias, work, before, name, backup):
    _require(type(before) is dict and type(backup) is str and re.fullmatch("[a-z]{12}", backup))
    ext = _eligible(name, edit=True)
    _require(name in before and type(before[name]) is str)
    root = _location(store, alias, work)
    _require(name.split("/")[0].casefold() != refs.DIRECTORY)
    if alias == "icarus" and root.name == "icarus-local":
        _require(name.casefold() not in {path.casefold() for path in refs.PUBLISHED})
    revision = _tracked(root, name).get(name)
    _require(revision)
    leaf = Path(name).name
    with _parent(root, name) as source, _parent(work, name) as copy:
        old, original = _read(source, leaf)
        new, _ = _read(copy, leaf)
        parent = os.fstat(source)
    _require(before[name] == old)
    preview = _preview(alias, name, old, new, backup)
    if ext in project._CHECKS:
        _require(project._passes(ext, new))
    state = [project_identity(alias, root), revision, _identity(original), original.st_ctime_ns,
             parent.st_dev, parent.st_ino, old, new, preview]
    spec = dict(alias=alias, name=name, backup=backup, binding=_digest(state))
    return spec, preview, root, original, new


def prepare(store, alias, work, before, name):
    """Only the explicit apply-name route should call this after the agent exits."""
    try:
        backup = "".join(secrets.choice("abcdefghijklmnopqrstuvwxyz") for _ in range(12))
        spec, preview, *_ = _plan(store, alias, work, before, name, backup)
        return spec, preview
    except _ERRORS:
        raise ValueError(_BAD) from None


def _move(source, old, target, new):
    """Exclusive rename for capture, publication and rollback. No replacing fallback."""
    libc = ctypes.CDLL(None, use_errno=True)
    if sys.platform == "darwin":
        rename, flag = libc.renameatx_np, 4  # RENAME_EXCL
    elif sys.platform == "linux":
        rename, flag = libc.renameat2, 1  # RENAME_NOREPLACE
    else:
        raise ValueError(_BAD)
    if rename(source, os.fsencode(old), target, os.fsencode(new), flag):
        raise OSError(ctypes.get_errno(), "Exclusive move failed")


@contextmanager
def _candidate(folder, target_info, new):
    """A rejected proposal leaves no staged draft in the recovery directory."""
    with _parent(folder, "original") as held:
        _require(os.fstat(held).st_dev == target_info.st_dev)
        _write(held, "candidate", new, stat.S_IMODE(target_info.st_mode))
        staged = os.stat("candidate", dir_fd=held, follow_symlinks=False)
        try:
            _require(staged.st_gid == target_info.st_gid or not target_info.st_mode & 0o040)
            yield held
        finally:
            try:
                if os.path.samestat(staged, os.stat("candidate", dir_fd=held, follow_symlinks=False)):
                    os.unlink("candidate", dir_fd=held)
            except FileNotFoundError:
                pass


def _publish(root, name, backup, original, old, new, cancelled):
    leaf = Path(name).name
    project._directory(_BACKUPS.parent, private=True)
    _require(not _BACKUPS.is_relative_to(root))
    _BACKUPS.mkdir(mode=0o700, exist_ok=True)
    project._directory(_BACKUPS, private=True)
    folder = _BACKUPS / backup
    folder.mkdir(mode=0o700)
    project._directory(folder, private=True)
    with _parent(root, name) as target, _candidate(folder, original, new) as held:
        current, info = _read(target, leaf)
        _require(current == old and _identity(info) == _identity(original)
                 and info.st_ctime_ns == original.st_ctime_ns and not cancelled())
        _move(target, leaf, held, "original")
        try:
            # Recheck the actual displaced inode, including any edit that landed
            # between our final read and the move. A competing save always wins.
            captured, info = _read(held, "original")
            _require(captured == old and _identity(info) == _identity(original))
            _require(_read(held, "candidate")[0] == new and not cancelled())
            _move(held, "candidate", target, leaf)
        except BaseException:
            try:
                _move(held, "original", target, leaf)
            except _ERRORS:
                return f"Concurrent change or interrupted write. Check the Mac and private backup {backup}."
            return "The change was stopped. The previous file is back in place."
        try:
            os.fsync(target)
            os.fsync(held)
            _require(_read(target, leaf)[0] == new and _read(held, "original")[0] == old)
            with _parent(root, name) as checked:
                _require(os.path.samestat(os.fstat(target), os.fstat(checked)))
        except _ERRORS:
            return f"The write needs verification on the Mac. Inspect private backup {backup} before retrying."
    return f"Applied and verified the one approved file. Original saved in private backup {backup}."


def execute(store, alias, work, before, spec, cancelled):
    """Call after consuming the exact one-time grant. No user commands or commits."""
    try:
        _require(type(spec) is dict and not cancelled())
        name, backup = spec["name"], spec["backup"]
        expected, _, root, original, new = _plan(store, alias, work, before, name, backup)
        _require(expected == spec and not cancelled())
        return _publish(root, name, backup, original, before[name], new, cancelled)
    except _ERRORS + (AttributeError,):
        return "No change applied. Recheck the file, project registration and private backup location."
