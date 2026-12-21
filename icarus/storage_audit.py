"""Aggregate storage readings from the startup Data volume and two fixed pools."""
from datetime import datetime
import os
from pathlib import Path
import plistlib
import re
import stat
import subprocess
import time
from xml.parsers.expat import ExpatError


_SNAPSHOTS = ("/usr/sbin/diskutil", "apfs", "listSnapshots", "/System/Volumes/Data", "-plist")
_POOLS = (("Codex", ".codex"), ("Claude", ".claude"))
_TM = re.compile(r"com\.apple\.TimeMachine\.([0-9]{4}-[0-9]{2}-[0-9]{2}-[0-9]{6})\.local")


def _read(args, timeout, limit):
    result = subprocess.run(args, cwd="/", env={"PATH": "/usr/bin:/bin", "LC_ALL": "C"},
                            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, check=True, timeout=timeout)
    if type(result.stdout) is not bytes or not 0 < len(result.stdout) <= limit:
        raise ValueError("Invalid aggregate")
    return result.stdout


def _snapshots():
    unknown = dict(count=None, purgeable=None)
    try:
        data = plistlib.loads(_read(_SNAPSHOTS, 5, 1024*1024))
        rows = data["Snapshots"]
        if type(rows) is not list or len(rows) > 4096:
            return unknown
        seen = set()
        flags = []
        for row in rows:
            name = row["SnapshotName"]
            if (type(name) is not str or not name or not name.isprintable()
                    or name in seen or len(name) > 512):
                return unknown
            seen.add(name)
            if not name.startswith("com.apple.TimeMachine."):
                continue
            match = _TM.fullmatch(name)
            if not match:
                return unknown
            datetime.strptime(match[1], "%Y-%m-%d-%H%M%S")
            flags.append(row.get("Purgeable"))
        return dict(count=len(flags), purgeable=sum(flags) if all(type(f) is bool for f in flags) else None)
    except (OSError, ValueError, TypeError, KeyError, IndexError, ExpatError, OverflowError,
            RuntimeError, plistlib.InvalidFileException, subprocess.SubprocessError):
        return unknown


def _slots(path):
    # Only count immediate directories. A slot can contain multiple checkouts
    # or be empty. Never open files or execute anything in a checkout.
    try:
        with os.scandir(path) as entries:
            count = 0
            for index, entry in enumerate(entries):
                if index >= 10000:
                    return None
                if entry.is_dir(follow_symlinks=False):
                    count += 1
        return count
    except OSError:
        return None


def _pool(folder, deadline):
    row = dict(state="unavailable", folders=None, bytes=None)
    try:
        home = Path.home()
        device = home.stat().st_dev
        if not home.is_absolute() or home.resolve(strict=True) != home:
            return row
        path = home
        for part in (folder, "worktrees"):
            path = path / part
            try:
                info = path.lstat()
            except FileNotFoundError:
                return dict(row, state="absent")
            if (not stat.S_ISDIR(info.st_mode) or info.st_dev != device
                    or info.st_uid != os.getuid() or info.st_mode & 0o022):
                return row
        row["folders"] = _slots(path)
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return dict(row, state="timeout")
        # Physical traversal, stay on this volume. A nonzero exit can carry
        # an incomplete total, so require a successful single matching row.
        output = _read(("/usr/bin/du", "-skxP", str(path)), remaining, 8192)
        kb, sep, source = output.partition(b"\t")
        if not (sep and source == os.fsencode(path) + b"\n" and kb.isdigit() and len(kb) <= 16):
            return row
        return dict(row, state="measured", bytes=int(kb)*1024)
    except subprocess.TimeoutExpired:
        return dict(row, state="timeout")
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
        return row


def facts(scope="both"):
    """Read fixed metadata only. Return no paths, names, raw errors or identifiers."""
    if type(scope) is not str or scope not in ("both", "snapshots", "worktrees"):
        raise ValueError("Unknown storage report")
    data = {}
    if scope != "worktrees":
        data["snapshots"] = _snapshots()
    if scope != "snapshots":
        deadline = time.monotonic() + 75
        data["worktrees"] = {label: _pool(folder, deadline) for label, folder in _POOLS}
    return data


def _number(value, limit):
    return type(value) is int and 0 <= value <= limit


def _summary(row):
    if row["state"] == "absent":
        return "absent"
    count = row["folders"]
    folders = f" ({count} folder{'s' if count != 1 else ''})" if _number(count, 10000) else ""
    if row["state"] == "timeout":
        return "size timed out" + folders
    if row["state"] != "measured" or not _number(row["bytes"], 1024*10**16):
        return "size unavailable" + folders
    size = row["bytes"] / 10**9
    total = "<0.1 GB" if 0 < size < 0.1 else f"{size:.1f} GB"
    return total + folders


def format_report(data):
    """Render only reviewed labels and numeric aggregates, including partial results."""
    parts = []
    if "snapshots" in data:
        count, purgeable = data["snapshots"]["count"], data["snapshots"]["purgeable"]
        if not _number(count, 4096):
            parts.append("Local Time Machine snapshot count on Data unavailable.")
        else:
            suffix = "" if count == 1 else "s"
            parts.append(f"{count} local Time Machine snapshot{suffix} on Data.")
            if count and _number(purgeable, count):
                parts.append(f"{purgeable} marked purgeable.")
            if count:
                parts.append("Snapshot sizes unknown.")
    if "worktrees" in data:
        estimates = [label + " " + _summary(data["worktrees"][label]) for label, _ in _POOLS]
        parts.append("Worktree pool estimates. " + ", ".join(estimates) + ".")
        parts.append("APFS may share blocks. Reclaimable space unknown.")
    return " ".join(parts)


def report(scope="both"):
    return format_report(facts(scope))
