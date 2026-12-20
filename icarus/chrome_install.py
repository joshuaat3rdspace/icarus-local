"""Register one per-user Chrome native host. Extension loading remains explicit."""

import base64
import hashlib
import json
import os
from pathlib import Path
import shlex
import stat
import sys
import tempfile

NAME = "local.icarus.bridge"
HOSTS = Path("Library/Application Support/Google/Chrome/NativeMessagingHosts")


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _file(path, limit=100_000):
    _require(path.resolve() == path and path.is_file() and path.stat().st_size <= limit,
             "Missing, linked or oversized bridge component")
    return path.read_bytes()


def _origin(source):
    manifest = json.loads(_file(source / "extension/manifest.json"))
    _require(isinstance(manifest, dict) and isinstance(manifest.get("key"), str),
             "Expected a Chrome extension public key")
    public = base64.b64decode(manifest["key"], validate=True)
    digest = hashlib.sha256(public).hexdigest()[:32]
    expected = "".join(chr(ord("a") + int(c, 16)) for c in digest)
    actual = _file(source / "extension_id", 64).decode("ascii").strip()
    _require(public and actual == expected, "Chrome extension ID does not match the manifest key")
    return f"chrome-extension://{actual}/"


def _target(home, base, source):
    # Follow the same atomic CLI link as the user. Do not execute a foreign
    # symlink target just because a file called chrome_host.py is beside it.
    launcher = home / ".local/bin/icarus"
    _require(launcher.parent.resolve() == launcher.parent and launcher.is_symlink()
             and launcher.is_file() and os.access(launcher, os.X_OK), "Check the Icarus launcher")
    resolved = launcher.resolve(strict=True)
    root = resolved.parent
    _require(resolved.name == "icarus", "Unexpected Icarus launcher")
    if root != source:
        _require(root.parent == base / "releases" and (root / ".source").is_symlink()
                 and (root / ".source").resolve() == source and root.stat().st_uid == os.getuid()
                 and root.stat().st_mode & 0o077 == 0, "Unrecognized Icarus release")
        hashes = json.loads(_file(root / ".installed.json"))
        _require(isinstance(hashes, dict), "Invalid Icarus release record")
        for name in ("icarus", "runtime.py", "chrome_host.py", "extension_id", "VERSION"):
            digest = hashlib.sha256(_file(root / name, 2_000_000)).hexdigest()
            _require(hashes.get(name) == digest, "Icarus release has changed")
        _require(_file(root / "extension_id") == _file(source / "extension_id"),
                 "Icarus extension ID has changed")
    host = root / "chrome_host.py"
    _file(host, 2_000_000)
    return host


def _registration(home, base, source, python):
    origin = _origin(source)
    script = base / "bridge" / NAME
    manifest = home / HOSTS / (NAME + ".json")
    command = shlex.join([str(python), "-IB", str(source / "chrome_install.py")])
    body = f'#!/bin/sh\numask 077\nexec {command} "$@"\n'
    config = dict(name=NAME, description="Icarus local browser assistant", path=str(script),
                  type="stdio", allowed_origins=[origin])
    return [(script, body.encode(), 0o700),
            (manifest, (json.dumps(config, indent=2) + "\n").encode(), 0o600)]


def _matches(path, data, mode):
    _require(path.parent.resolve() == path.parent, "Preserving linked Chrome bridge directory")
    if not path.exists() and not path.is_symlink():
        return False
    info = path.lstat()
    _require(stat.S_ISREG(info.st_mode) and stat.S_IMODE(info.st_mode) == mode
             and info.st_uid == os.getuid() and info.st_nlink == 1 and info.st_size == len(data)
             and path.read_bytes() == data, f"Preserving conflicting bridge file: {path.name}")
    return True


def _create(path, data, mode):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = path.parent.stat()
    _require(path.parent.resolve() == path.parent and info.st_uid == os.getuid()
             and info.st_mode & 0o022 == 0, "Unsafe Chrome bridge directory")
    # Publish a complete file without replacing a concurrent installation.
    with tempfile.NamedTemporaryFile(dir=path.parent) as temp:
        temp.write(data)
        temp.flush()
        os.fchmod(temp.fileno(), mode)
        os.link(temp.name, path)


def _configure(operation, home, base, source, python):
    _require(operation in ("status", "install", "remove"), "Unknown Chrome operation")
    files = _registration(home, base, source, python)
    present = [_matches(*item) for item in files]
    if operation == "remove":
        for item in reversed(files):
            if _matches(*item):
                item[0].unlink()
        print("Icarus native host removed. Chrome extensions are managed separately.")
        return
    if operation == "install" or all(present):
        _target(home, base, source)
        _file(source / "chrome_install.py", 2_000_000)
        _require(python.is_file() and os.access(python, os.X_OK), "Missing Icarus Python runtime")
    if operation == "install":
        created = []
        try:
            for item in files:
                if not _matches(*item):
                    _create(*item)
                    created.append(item)
        except BaseException:
            for item in reversed(created):
                if _matches(*item):
                    item[0].unlink()
            raise
        print("Icarus native host registered. Load the unpacked extension from", source / "extension")
    elif all(present):
        print("Icarus native host registered. Verify extension activation in Chrome.")
    elif any(present):
        print("Incomplete native host registration. Run icarus chrome install.")
    else:
        print("Icarus native host not registered.")


def run(operation):
    import runtime
    _require(not os.getenv("ICARUS_ACTIVE"), "Run Chrome setup directly outside Icarus")
    _configure(operation, Path.home(), runtime.BASE, runtime.SOURCE_ROOT, runtime.PYTHON)


def _launch(home, base, source, python, args):
    _require(args == [_origin(source)], "Unrecognized Chrome extension")
    host = _target(home, base, source)
    os.execv(python, [str(python), "-IB", str(host), args[0]])


if __name__ == "__main__":
    # Keep Chrome's native messaging stdio free of diagnostics and page data.
    source = Path(__file__).resolve().parent
    base = Path.home() / ".local/share/icarus"
    try:
        _launch(Path.home(), base, source, base / "venv/bin/python", sys.argv[1:])
    except Exception:
        sys.exit(1)
