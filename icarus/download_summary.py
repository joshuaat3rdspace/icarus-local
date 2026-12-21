"""Aggregate file metadata for the top level of the owner's Downloads folder."""
import os
from pathlib import Path
import stat
import threading
import time


_GB = 10**9
_MONTH = 30 * 86400 * 10**9
_LIMIT = 10000
_SECONDS = 3
_OPEN = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK
_FAILED = ("I couldn't verify the files in Downloads. Check folder access on this Mac and try again. "
           "I haven't changed anything.")


def _directory(info):
    if not (stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid() and not info.st_mode & 0o022):
        raise ValueError("Unavailable folder")


def _count(fd, device, deadline):
    files = total = large = large_bytes = older = older_bytes = 0
    partial = False
    now = time.time_ns()
    with os.scandir(fd) as entries:
        for index, entry in enumerate(entries):
            if index >= _LIMIT or time.monotonic() >= deadline:
                partial = True
                break
            # Do not access names, enter directories, follow links or open files.
            try:
                info = entry.stat(follow_symlinks=False)
            except OSError:
                partial = True
                continue
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                continue
            if (info.st_uid != os.getuid() or info.st_dev != device
                    or not 0 <= info.st_blocks < 2**55):
                partial = True
                continue
            # Darwin reports allocated blocks in 512-byte units, including sparse files.
            size = info.st_blocks * 512
            if size >= _GB:
                if not 0 < info.st_mtime_ns <= now:
                    partial = True
                    continue
                large += 1
                large_bytes += size
                if info.st_mtime_ns <= now - _MONTH:
                    older += 1
                    older_bytes += size
            files += 1
            total += size
    return files, total, large, large_bytes, older, older_bytes, partial


def _measure():
    deadline = time.monotonic() + _SECONDS
    home = Path.home()
    if home == Path("/") or not home.is_absolute() or home.resolve(strict=True) != home:
        raise ValueError("Unavailable home")
    root = os.open(home, _OPEN)
    try:
        info = os.fstat(root)
        _directory(info)
        fd = os.open("Downloads", _OPEN, dir_fd=root)
        try:
            before = os.fstat(fd)
            _directory(before)
            if before.st_dev != info.st_dev:
                raise ValueError("Different volume")
            counts = _count(fd, info.st_dev, deadline)
            after = os.stat("Downloads", dir_fd=root, follow_symlinks=False)
            _directory(after)
            if not os.path.samestat(before, after):
                raise ValueError("Folder changed")
            if before.st_mtime_ns != after.st_mtime_ns:
                return (*counts[:-1], True)
            return counts
        finally:
            os.close(fd)
    finally:
        os.close(root)


def _size(amount):
    if amount == 0:
        return "0 GB"
    if amount < _GB // 10:
        return "less than 0.1 GB"
    return f"{amount / _GB:.1f} GB"


def report():
    """Only aggregate counts and estimated sizes leave this module."""
    try:
        files, total, large, large_bytes, older, older_bytes, partial = _measure()
    except (OSError, RuntimeError, ValueError, OverflowError):
        return _FAILED
    if partial and not files:
        return _FAILED
    text = "Partial estimate. " if partial else ""
    text += f"I found {files} top-level file{'s' if files != 1 else ''} in Downloads. Estimated size is {_size(total)}."
    if large:
        subject = "1 file uses" if large == 1 else f"{large} files use"
        text += f" {subject} 1 GB or more ({_size(large_bytes)} total)."
        if older:
            verb = "was" if older == 1 else "were"
            text += f" {older} of those {verb} last modified at least 30 days ago ({_size(older_bytes)})."
        else:
            text += " All those large files were modified within 30 days."
    elif files:
        text += " None uses 1 GB or more."
    return text + " Subfolders and links excluded. Review files before deleting."


# A macOS permission prompt can suspend openat before the directory scan begins.
# Never let it block the phone queue or accumulate parallel scans. Late answers
# belong only to the original call and are discarded after the timeout.
_INSPECTION = threading.Lock()
_WAIT_SECONDS = 7
_WAITING = ("I couldn't read Downloads in time. Check for a folder access prompt on the Mac. "
            "I left your files alone.")


def bounded_report():
    if not _INSPECTION.acquire(blocking=False):
        return _WAITING
    result=[]
    def inspect():
        try:
            result.append(report())
        finally:
            _INSPECTION.release()
    try:
        job=threading.Thread(target=inspect,daemon=True)
        job.start()
    except RuntimeError:
        _INSPECTION.release()
        return _FAILED
    job.join(_WAIT_SECONDS)
    return result[0] if result and not job.is_alive() else _WAITING
