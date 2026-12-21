"""Bounded read-only estimates for verified Git worktrees outside the two home pools."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import os
from pathlib import Path
import stat
import subprocess
import time


_REPOS = ("Developer", "GitHub")
_ROOTS = (_REPOS, ("Data",), (".gemini", "antigravity"))
_POOLS = ((".codex", "worktrees"), (".claude", "worktrees"))
_OPEN = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
_LIMIT = 4096
_BATCH = 6
_ERRORS = (OSError, ValueError, RuntimeError, subprocess.SubprocessError)


def _require(condition):
    if not condition:
        raise ValueError("Unverified worktree")


def _trusted(info, device):
    _require(info.st_uid == os.getuid() and info.st_dev == device and not info.st_mode & 0o022)


@contextmanager
def _directory(home, parts, device):
    """Anchor every lookup at home and never follow an intermediate link."""
    fd = os.open(home, _OPEN | os.O_DIRECTORY)
    try:
        ancestors = []
        _trusted(os.fstat(fd), device)
        for name in parts:
            _require(name and name not in (".", "..") and "/" not in name and name.isprintable())
            child = os.open(name, _OPEN | os.O_DIRECTORY, dir_fd=fd)
            os.close(fd)
            fd = child
            info = os.fstat(fd)
            _trusted(info, device)
            ancestors.append(info.st_ino)
        yield fd, tuple(ancestors)
    finally:
        os.close(fd)


def _line(fd, name, device):
    """Read only a small, singly linked metadata file, never a pipe or device."""
    original = os.stat(name, dir_fd=fd, follow_symlinks=False)
    _trusted(original, device)
    _require(stat.S_ISREG(original.st_mode) and original.st_nlink == 1 and 0 < original.st_size <= _LIMIT)
    source = os.open(name, _OPEN, dir_fd=fd)
    try:
        info = os.fstat(source)
        _trusted(info, device)
        _require(os.path.samestat(original, info) and info.st_nlink == 1 and stat.S_ISREG(info.st_mode))
        raw = os.read(source, _LIMIT + 1)
        _require(len(raw) == info.st_size <= _LIMIT)
        value = raw.removesuffix(b"\n").decode("utf-8")
        _require(value and value.isprintable())
        return value
    finally:
        os.close(source)


def _verified(home, metadata, device):
    with _directory(home, metadata, device) as (fd, _):
        target = _line(fd, "gitdir", device)
    path = Path(target)
    _require(path.name == ".git" and str(path) == target and path.is_absolute())
    parts = path.parent.relative_to(home).parts
    _require(0 < len(parts) <= 32 and ".." not in parts)
    if parts[:2] in _POOLS:
        return None
    root = next((p for p in _ROOTS if parts[:len(p)] == p), None)
    _require(root and len(parts) > len(root))
    for i, part in enumerate(parts[len(root):], len(root)):
        _require(not part.startswith(".") or part == ".worktrees"
                 or parts[i:i+2] == (".claude", "worktrees"))
        _require(part.casefold() not in {"credentials", "keychains", "secrets", "private keys"})
    with _directory(home, parts, device) as (fd, ancestors):
        _require(_line(fd, ".git", device) == "gitdir: " + str(home.joinpath(*metadata)))
    return path.parent, ancestors


def _inventory(home, device, deadline):
    found = {}
    partial = False
    remaining = 4096
    with _directory(home, _REPOS, device) as (root, _), os.scandir(root) as repos:
        for index, repo in enumerate(repos):
            if index >= 1024 or time.monotonic() >= deadline:
                return found, True
            try:
                if repo.name.startswith(".") or not repo.is_dir(follow_symlinks=False):
                    continue
                base = _REPOS + (repo.name, ".git", "worktrees")
                with _directory(home, base, device) as (fd, _), os.scandir(fd) as records:
                    for record in records:
                        if remaining <= 0 or time.monotonic() >= deadline:
                            return found, True
                        remaining -= 1
                        try:
                            metadata = base + (record.name,)
                            entry = _verified(home, metadata, device)
                            if entry:
                                path, ancestors = entry
                                found[ancestors[-1]] = (path, ancestors, metadata)
                        except _ERRORS:
                            partial = True
            except (FileNotFoundError, NotADirectoryError):
                # A sibling need not be a repository or have any linked checkouts.
                continue
            except _ERRORS:
                partial = True
    return found, partial


def _reflog_dates(home, device, entries, deadline):
    """Sample HEAD reflog modification dates only. These cannot establish inactivity."""
    now = time.time_ns()
    cutoff = now - 30 * 86400 * 10**9
    dated = older = 0
    for _, _, metadata in entries:
        if time.monotonic() >= deadline:
            break
        try:
            with _directory(home, metadata + ("logs",), device) as (fd, _):
                info = os.stat("HEAD", dir_fd=fd, follow_symlinks=False)
                _trusted(info, device)
                if (stat.S_ISREG(info.st_mode) and info.st_nlink == 1
                        and 0 < info.st_mtime_ns <= now):
                    dated += 1
                    older += info.st_mtime_ns <= cutoff
        except _ERRORS:
            # Missing or unsafe reflogs say nothing about the size of a verified checkout.
            continue
    return dict(dated=dated, older=older)


def _measure(home, device, entries, deadline):
    # Check both ends again around a physical, single-volume scan. Never
    # interpret a path as a command or release du output or diagnostics.
    def verify():
        for path, ancestors, metadata in entries:
            _require(_verified(home, metadata, device) == (path, ancestors))

    try:
        if time.monotonic() >= deadline:
            return None
        verify()
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return None
        paths = [str(item[0]) for item in entries]
        data = subprocess.run(["/usr/bin/du", "-skxP", *paths], cwd="/",
                              env={"PATH": "/usr/bin:/bin", "LC_ALL": "C"},
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              timeout=min(12, remaining), check=True).stdout
        _require(type(data) is bytes and len(data) <= _BATCH * (_LIMIT + 32) and data.endswith(b"\n"))
        expect = {os.fsencode(p) for p in paths}
        total = 0
        for row in data[:-1].split(b"\n"):
            amount, sep, name = row.partition(b"\t")
            _require(sep and name in expect and amount.isdigit() and len(amount) <= 16)
            expect.remove(name)
            total += int(amount) * 1024
        _require(not expect)
        verify()
        return total
    except _ERRORS:
        return None


def facts():
    """Count distinct outer checkouts. A partial total covers successful batches only."""
    try:
        deadline = time.monotonic() + 52
        home = Path.home()
        _require(home.is_absolute() and home.resolve(strict=True) == home and home != Path("/"))
        device = home.stat().st_dev
        found, partial = _inventory(home, device, deadline)
        entries = [item for item in found.values() if not any(i in found for i in item[1][:-1])]
        dates = _reflog_dates(home, device, entries, deadline)
        if not entries:
            return dict(count=0, bytes=None if partial else 0, partial=partial, **dates)
        batches = [entries[i:i+_BATCH] for i in range(0, len(entries), _BATCH)]
        with ThreadPoolExecutor(max_workers=3) as pool:
            readings = list(pool.map(lambda batch: _measure(home, device, batch, deadline), batches))
        sizes = [size for size in readings if size is not None]
        return dict(count=len(entries), bytes=sum(sizes) if sizes else None,
                    partial=partial or len(sizes) != len(batches), **dates)
    except _ERRORS:
        return dict(count=None, bytes=None, partial=True, dated=0, older=0)
