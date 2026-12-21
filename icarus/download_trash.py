"""One exact Downloads file, explicit approval by the caller, no permanent deletion."""
from contextlib import contextmanager, ExitStack
import ctypes
import os
from pathlib import Path
import re
import stat
import sys


_OPEN = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK
_RENAME_EXCL = 0x00000004  # Darwin sys/stdio.h
_RENAME_NOFOLLOW_ANY = 0x00000010
_FIELDS = {"name", "dev", "ino", "size", "mtime_ns", "ctime_ns",
           "home_ino", "downloads_ino", "trash_ino"}
_BLOCKED = ("I couldn't verify that exact file, folder access or an unused name in Trash. "
            "Check Downloads and Trash in Finder.")
_UNCERTAIN = ("The Mac reported a move but I couldn't verify the result. "
              "Check Downloads and Trash in Finder before trying again.")
_EXTENSIONS = frozenset("""
    7z aac aif aiff apk avi bz2 csv dmg doc docx epub flac gif gz heic heif iso
    jpeg jpg m4a m4v md mkv mov mp3 mp4 mpeg mpg odt pages pdf pkg png ppt pptx
    psd rar rtf tar tar.bz2 tar.gz tar.xz tif tiff txt wav webm webp xls xlsx xz zip
""".split())
_SENSITIVE = re.compile(
    r"pass(?:word|phrase|code|wd)|secret|credential|authtoken|cookie|bearer|authorization|"
    r"private|confidential|keychain|keystore|recovery|backupcode|seedphrase|verification|"
    r"apikey|accesskey|signingkey|clientid|clientsecret|creditcard|debitcard|socialsecurity|"
    r"passport|licensekey|payroll|payslip|accountnumber|bank|invoice|patient|medical|insurance|"
    r"taxreturn|identity|diagnos|prescription|githubpat|https?|localhost|bitcoin|"
    r"accesscode|authkey|idcard|driverslicense|refreshtoken|accesstoken|financial|taxform|taxrecord|idtoken")
_RESERVED = re.compile(
    r"\b(?:approve|approved|approval|deny|denied|confirm|password|pin|token|tokens|id|ids|"
    r"key|keys|rsa|ssh|auth|oauth|env|pem|aws|otp|2fa|mfa|ssn|cvv|iban|card|wallet|"
    r"pay|tax|taxes|w2|1099|patient|health|signature|www|url|link|filevault|"
    r"all|everything|every|latest|oldest|newest|largest|biggest|wildcard|"
    r"ignore|bypass|delete|erase|trash|wipe|empty|replace|sudo|shell|command)\b")
# Darwin sys/stat.h. Some Python builds omit the vault, restricted and dataless flags.
_PROTECTED = 0x00000080 | 0x00080000 | 0x00100000 | 0x40000000
_FLAGS = _PROTECTED | sum(getattr(stat, name, 0) for name in (
    "UF_HIDDEN", "UF_IMMUTABLE", "UF_APPEND", "SF_IMMUTABLE", "SF_APPEND"))


def _require(ok):
    if not ok:
        raise ValueError(_BLOCKED)


def _filename(name):
    # Exact, unmodified spelling. No path, link, quote, bidi text or shell syntax.
    _require(type(name) is str and 1 <= len(name) <= 120
             and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9() ._-]*", name)
             and "  " not in name and ".." not in name)
    stem, sep, ext = name.lower().rpartition(".")
    if stem.endswith(".tar") and ext in ("gz", "bz2", "xz"):
        stem, ext = stem[:-4], "tar." + ext
    _require(sep and ext in _EXTENSIONS and stem and stem == stem.strip()
             and not re.search(r"(?<![0-9])\.|\.(?![0-9])", stem))
    words = re.sub(r"[(). _-]+", " ", stem)
    compact = words.replace(" ", "")
    _require(not _RESERVED.search(words) and not _SENSITIVE.search(compact)
             and not re.search(r"[a-f0-9]{8,}|\d{6,}|[a-z0-9]{25,}|(?:^|[^a-z0-9])(?:sk|gh[pousr]|xox[baprs])[-_]", stem)
             and not re.search(r"(?:akia|asia)[a-z0-9]{8,}|\d+\.\d+\.\d+\.\d+", stem)
             and sum(c.isdigit() for c in stem) < 7)


def _exclusive():
    _require(sys.platform == "darwin" and os.getuid() == os.geteuid() and os.getuid() != 0)
    rename = ctypes.CDLL("/usr/lib/libSystem.B.dylib", use_errno=True).renameatx_np
    rename.argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint)
    rename.restype = ctypes.c_int
    return rename


@contextmanager
def _folders():
    home = Path.home()
    _require(home.is_absolute() and home != Path("/") and home.resolve(strict=True) == home)
    with ExitStack() as stack:
        def directory(path, parent=None):
            fd = os.open(path, _OPEN, dir_fd=parent)
            stack.callback(os.close, fd)
            return fd
        root = directory(home)
        _directory(os.fstat(root), private=False)
        source = directory("Downloads", root)
        trash = directory(".Trash", root)
        yield home, root, source, trash


def _directory(info, *, private=True):
    _require(stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid()
             and not info.st_mode & (0o077 if private else 0o022)
             and not getattr(info, "st_flags", 0) & (_FLAGS & ~getattr(stat, "UF_HIDDEN", 0)))


def _check_folders(home, root, source, trash):
    base = os.fstat(root)
    _directory(base, private=False)
    _require(os.path.samestat(base, home.lstat()))
    result = {"home_ino": base.st_ino}
    for label, basename, fd in (("downloads_ino", "Downloads", source), ("trash_ino", ".Trash", trash)):
        info = os.fstat(fd)
        _directory(info)
        _require(info.st_dev == base.st_dev
                 and os.path.samestat(info, os.stat(basename, dir_fd=root, follow_symlinks=False))
                 and os.access(".", os.W_OK | os.X_OK, dir_fd=fd, effective_ids=True))
        result[label] = info.st_ino
    _require(len(set(result.values())) == 3)
    return result


def _exact(fd, name):
    # Case-insensitive macOS lookups accept aliases. Only accept an exact entry.
    with os.scandir(fd) as entries:
        for index, entry in enumerate(entries):
            _require(index < 10000)
            if entry.name == name:
                return
    raise ValueError(_BLOCKED)


def _absent(fd, name):
    try:
        os.stat(name, dir_fd=fd, follow_symlinks=False)
    except FileNotFoundError:
        return
    raise ValueError(_BLOCKED)


def _identity(fd, name):
    info = os.stat(name, dir_fd=fd, follow_symlinks=False)
    _require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and info.st_nlink == 1
             and info.st_dev == os.fstat(fd).st_dev and not info.st_mode & 0o6133
             and not getattr(info, "st_flags", 0) & _FLAGS)
    return dict(name=name, dev=info.st_dev, ino=info.st_ino, size=info.st_size,
                mtime_ns=info.st_mtime_ns, ctime_ns=info.st_ctime_ns)


def _snapshot(folders, name):
    _, _, source, trash = folders
    _exact(source, name)
    _absent(trash, name)
    return {**_check_folders(*folders), **_identity(source, name)}


def propose(name):
    """Prepare one JSON-safe binding for the caller's expiring approval store."""
    try:
        _filename(name)
        _exclusive()
        with _folders() as folders:
            spec = _snapshot(folders, name)
        size = spec["size"]
        display = f"{size:,} bytes" if size != 1 else "1 byte"
        if size >= 10**9:
            display = f"{size/10**9:.2f} GB ({display})"
        preview = (f'Move only "{name}" ({display}) from Downloads to Trash? '
                   "This won't free space until Trash is emptied separately. I won't empty it.")
        _require(preview.isprintable() and len(preview) <= 350)
        return spec, preview
    except Exception:
        raise ValueError(_BLOCKED) from None


def execute(spec, cancelled):
    """Caller must consume an exact, verified approval first. Never retry a move."""
    moved = False
    try:
        _require(type(spec) is dict and set(spec) == _FIELDS and all(type(k) is str for k in spec))
        spec = spec.copy()
        _require(all(type(v) is int for k, v in spec.items() if k != "name"))
        name = spec["name"]
        _filename(name)
        _require(cancelled() is False)
        rename = _exclusive()
        encoded = name.encode("ascii")
        with _folders() as folders:
            _, _, source, trash = folders
            _require(_snapshot(folders, name) == spec)
            _require(cancelled() is False)
            # Nothing supplied by the caller runs between this last identity
            # check and the atomic no-replace operation.
            _require({**_check_folders(*folders), **_identity(source, name)} == spec)
            _require(rename(source, encoded, trash, encoded, _RENAME_EXCL | _RENAME_NOFOLLOW_ANY) == 0)
            moved = True
            _check_folders(*folders)
            _absent(source, name)
            _exact(trash, name)
            result = _identity(trash, name)
            # The rename changes ctime. All other file identity fields must match.
            _require(all(result[k] == spec[k] for k in result if k != "ctime_ns"))
        return (f'Moved "{name}" from Downloads to Trash. To restore it, open Trash in Finder '
                "and drag that file back to Downloads. Space is still in use.")
    except Exception:
        if moved:
            return _UNCERTAIN
        raise ValueError(_BLOCKED) from None
