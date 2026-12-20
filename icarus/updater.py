"""Opt-in code updates from pinned, SSH-signed Git tags. No automatic network use."""

import fcntl
import hashlib
import io
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import tempfile

_TAG = re.compile(r"v(0|[1-9]\d{0,5})\.(0|[1-9]\d{0,5})\.(0|[1-9]\d{0,5})", re.ASCII)
_PATH = re.compile(r"[A-Za-z0-9_-][A-Za-z0-9._-]*(?:/[A-Za-z0-9_-][A-Za-z0-9._-]*)*")
_REQUIRED = {"icarus", "icarus.py", "runtime.py", "updater.py", "VERSION", "UPDATE_SIGNER",
             "UPDATE_REMOTE", "requirements.lock", "speech-requirements.lock", "install.sh",
             "install-speech.sh", "terminal/package.json", "chrome/package.json",
             "terminal/package-lock.json", "chrome/package-lock.json"}
_OVERLAYS = {"runtime.py", "icarus.py", "terminal.py", "checks.py", "test_checks.py",
             "ergo_mcp.py", "test_icarus.py", "test_ergo.py", "install.sh"}
_MAX_FILE = 2_000_000
_GIT = ["/usr/bin/git", "-c", "core.hooksPath=/dev/null", "-c", "credential.helper=",
        "-c", "http.followRedirects=false", "-c", "fetch.fsckObjects=true",
        "-c", "gc.auto=0", "-c", "maintenance.auto=false"]


def _require(condition, reason):
    if not condition:
        raise ValueError(reason)


def _version(tag):
    match = _TAG.fullmatch(tag)
    _require(match, "Expected a stable vMAJOR.MINOR.PATCH version")
    return tuple(map(int, match.groups()))


def _read(root, name):
    _require(isinstance(name, str) and _PATH.fullmatch(name), "Invalid release path")
    path = root / name
    _require(path.resolve() == path and path.is_file() and path.stat().st_size <= _MAX_FILE,
             f"Missing, linked or oversized file: {name}")
    return path.read_bytes()


def _env(home):
    return dict(HOME=str(home), PATH="/usr/bin:/bin:/usr/sbin:/sbin:/opt/homebrew/bin",
                GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_NOSYSTEM="1", GIT_TERMINAL_PROMPT="0",
                GIT_ALLOW_PROTOCOL="https", GIT_NO_REPLACE_OBJECTS="1", GIT_ATTR_NOSYSTEM="1",
                HF_HUB_OFFLINE="1", PYTHONDONTWRITEBYTECODE="1")


def _git(tmp, *args, data=b""):
    result = subprocess.run([*_GIT, *args], cwd=tmp, env=_env(tmp), input=data,
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=60)
    _require(result.returncode == 0, "Could not retrieve a verified release. Check network and tags")
    return result.stdout


def _verify_tag(tmp, tag, oid, signer):
    # Verify the original bytes, including the name and target commit. A signed
    # tag copied to a different name must not authorize that release.
    _version(tag)
    _require(re.fullmatch(r"[0-9a-f]{40}", oid), "Invalid tag object")
    _require(_git(tmp, "rev-parse", "refs/tags/" + tag).strip() == oid.encode(),
             "Release changed during download")
    raw = _git(tmp, "cat-file", "tag", oid)
    message, marker, tail = raw.partition(b"-----BEGIN SSH SIGNATURE-----\n")
    header = re.match(rb"object ([0-9a-f]{40})\ntype commit\ntag ([^\n]+)\ntagger ", message)
    _require(header and header[2] == tag.encode() and marker and len(raw) < 65536
             and tail.rstrip().endswith(b"-----END SSH SIGNATURE-----"),
             "Expected an annotated, SSH-signed release tag")
    _require(re.fullmatch(rb"ssh-ed25519 [a-zA-Z0-9+/]{68}", signer), "Invalid pinned signer")
    allowed, signature = tmp / "allowed", tmp / "signature"
    allowed.write_bytes(b'icarus namespaces="git" ' + signer + b"\n")
    signature.write_bytes(marker + tail)
    result = subprocess.run(["/usr/bin/ssh-keygen", "-Y", "verify", "-I", "icarus", "-n", "git",
                             "-f", str(allowed), "-s", str(signature)], input=message,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, cwd=tmp,
                            env=_env(tmp), timeout=10)
    _require(result.returncode == 0, "Release signature did not match the pinned key")
    return header[1].decode()


def _tree(tmp, commit):
    listing = _git(tmp, "ls-tree", "-rlz", commit, "--", "icarus/")
    files = {}
    total = 0
    for line in listing.rstrip(b"\0").split(b"\0"):
        metadata, path = line.decode("ascii").split("\t", 1)
        mode, kind, oid, size = metadata.split()
        name = path.removeprefix("icarus/")
        _require(name != path and _PATH.fullmatch(name) and kind == "blob" and
                 mode in {"100644", "100755"} and re.fullmatch("[0-9a-f]{40}", oid)
                 and name.lower() not in {n.lower() for n in files}, "Unsafe release entry")
        total += int(size)
        _require(len(files) < 256 and 0 <= int(size) <= _MAX_FILE and total <= 16_000_000,
                 "Release exceeds code update limits")
        files[name] = (mode, oid, int(size))
    _require(_REQUIRED <= files.keys(), "Release lacks required files")
    stream = io.BytesIO(_git(tmp, "cat-file", "--batch",
                             data=b"".join(oid.encode() + b"\n" for _, oid, _ in files.values())))
    result = {}
    for name, (mode, oid, size) in files.items():
        _require(stream.readline() == f"{oid} blob {size}\n".encode(), "Mismatched release object")
        result[name] = (mode, stream.read(size))
        _require(stream.read(1) == b"\n", "Truncated release object")
    return result


def _fetch(root, current):
    remote = _read(root, "UPDATE_REMOTE").decode("ascii").strip()
    signer = _read(root, "UPDATE_SIGNER").strip()
    _require(re.fullmatch(r"https://github\.com/[a-zA-Z0-9-]+/icarus-local\.git", remote),
             "Invalid pinned release origin")
    with tempfile.TemporaryDirectory(prefix="icarus-release-") as name:
        tmp = Path(name).resolve()
        _git(tmp, "init", "--bare", "--template=", "--quiet")
        refs = _git(tmp, "ls-remote", "--refs", "--tags", remote, "refs/tags/v*")
        available = {}
        for ref in refs.decode("utf-8").splitlines():
            oid, _, tag = ref.partition("\trefs/tags/")
            if _TAG.fullmatch(tag) and re.fullmatch("[0-9a-f]{40}", oid):
                available[tag] = oid
        _require(current in available, "Current version has no published stable release tag")
        latest = max(available, key=_version)
        tags = list(dict.fromkeys((current, latest)))
        _git(tmp, "fetch", "--quiet", "--no-tags", "--depth=1", "--no-recurse-submodules",
             remote, *(f"refs/tags/{t}:refs/tags/{t}" for t in tags))
        commits = {t: _verify_tag(tmp, t, available[t], signer) for t in tags}
        trees = {t: _tree(tmp, commit) for t, commit in commits.items()}
        for t in tags:
            _require(trees[t]["VERSION"][1].strip() == t.encode(), "Release version mismatch")
        return latest, trees[current], trees[latest]


def _digest(content):
    return {name: hashlib.sha256(data).hexdigest() for name, data in content.items()}


def _snapshot(root, names):
    return _digest({name: _read(root, name) for name in names})


def _prepare(root, old, new, personal):
    _require(old.keys() == new.keys() and _REQUIRED <= old.keys(),
             "Release layout changed. Use a separate reviewed installation")
    original, candidate = {}, {}
    for name, (mode, baseline) in old.items():
        changed = new[name] != old[name]
        code = re.fullmatch(r"[a-z][a-z0-9_]*\.py", name)
        _require(not changed or (mode == new[name][0] and (code or name == "VERSION")),
                 f"Release changes {name}. Use a separate reviewed installation")
        # Workflow roots remain attached to the original installation.
        if name.startswith(("skills/", "agents/")):
            continue
        local = _read(root, name)
        overlay = personal and not changed and name in _OVERLAYS
        _require(local == baseline or overlay, f"Preserving local changes to {name}. Update stopped")
        original[name] = local
        candidate[name] = new[name][1] if changed else local
    return _digest(original), candidate


def _test(root):
    import runtime
    # macOS will not apply a second sandbox to an already sandboxed process.
    # These suites exercise their own sandbox profiles with synthetic inputs.
    nested = {"test_checks", "test_media", "test_desktop_bridge"}
    suites = {p.stem for p in root.glob("test*.py") if p.is_file() and not p.is_symlink()}
    _require(nested < suites and all(re.fullmatch(r"test[a-z0-9_]*", name) for name in suites),
             "Incomplete offline test catalog")
    wrapper = ["/usr/bin/sandbox-exec", "-p", runtime.LOCAL_NETWORK]
    runner = ["-c", "import sys,unittest;sys.path.insert(0,sys.argv.pop(1));unittest.main(module=None)", str(root)]
    for label, prefix, args in (
            ("components", wrapper, [*runner, *sorted(suites - nested)]),
            ("sandbox checks", [], [*runner, *sorted(nested)]),
            ("doctor", wrapper, [str(root / "icarus.py"), "doctor"])):
        check = subprocess.run([*prefix, str(runtime.PYTHON), "-IB", *args], cwd=root, env=_env(Path.home()),
                               stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, timeout=240)
        _require(check.returncode == 0, f"Release {label} failed. Active copy unchanged")


def _switch(link, current, destination, previous, expected, link_state):
    _require(link.is_symlink() and link.lstat() == link_state and link.resolve() == current / "icarus"
             and _snapshot(current, previous) == previous and _snapshot(destination, expected) == expected,
             "Installation changed during checks. Update stopped")
    pending = link.with_name(".icarus-" + secrets.token_hex(8))
    pending.symlink_to(destination / "icarus")
    try:
        os.replace(pending, link)
    finally:
        pending.unlink(missing_ok=True)


def _transaction(root, source, releases, link, personal, apply, rollback):
    _require(link.is_symlink() and link.resolve() == root / "icarus",
             "Run this command with the installed Icarus launcher")
    link_state = link.lstat()
    current = _read(root, "VERSION").decode("ascii").strip()
    _version(current)
    if rollback:
        _require(root.parent == releases and root != source, "No preceding release available")
        record = root / ".previous.json"
        _require(record.resolve() == record and record.is_file() and record.stat().st_size < 100_000,
                 "Missing or invalid rollback metadata")
        history = json.loads(record.read_bytes())
        _require(isinstance(history, dict) and isinstance(history.get("root"), str)
                 and isinstance(history.get("files"), dict), "Invalid rollback metadata")
        prior = Path(history["root"])
        expected = history["files"]
        _require(prior.resolve() == prior and (prior == source or
                 (prior.parent == releases and (prior / ".source").resolve() == source)) and
                 _REQUIRED <= expected.keys() and _snapshot(prior, expected) == expected,
                 "Previous installation changed. Rollback stopped")
        before = _snapshot(root, expected)
        previous = _read(prior, "VERSION").decode("ascii").strip()
        _require(_version(previous) < _version(current), "Invalid preceding release")
        _test(prior)
        _switch(link, root, prior, before, expected, link_state)
        print(f"Rolled back from {current} to {previous}.")
        return
    latest, old, new = _fetch(root, current)
    _require(_version(latest) >= _version(current), "Refusing a downgrade")
    if latest == current:
        print(f"Latest signed release is {current}.")
        return
    before, candidate = _prepare(root, old, new, personal)
    if not apply:
        print(f"Signed code update available from {current} to {latest}. Run icarus update --apply.")
        return
    releases.mkdir(mode=0o700, exist_ok=True)
    _require(releases.resolve() == releases, "Unexpected linked release directory")
    stage = Path(tempfile.mkdtemp(prefix=latest + "-", dir=releases))
    try:
        for name, data in candidate.items():
            path = stage / name
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            path.write_bytes(data)
            path.chmod(0o700 if new[name][0] == "100755" else 0o600)
        (stage / ".source").symlink_to(source)
        (stage / ".previous.json").write_text(json.dumps(dict(root=str(root), files=before)))
        (stage / ".installed.json").write_text(json.dumps(_digest(candidate)))
        _require(os.access(stage / "icarus", os.X_OK), "Missing executable launcher")
        _test(stage)
        _require((stage / ".source").resolve() == source, "Original workflow path changed")
        _switch(link, root, stage, before, _digest(candidate), link_state)
    finally:
        if link.resolve() != stage / "icarus":
            shutil.rmtree(stage)
    print(f"Activated {latest} after offline checks. Run icarus rollback to restore {current}.")


def run(apply=False, rollback=False):
    """Only launch from the installed CLI. No background updater or plugin hook."""
    import runtime
    _require(not (apply and rollback) and not os.getenv("ICARUS_ACTIVE"),
             "Run update or rollback directly outside an Icarus session")
    link = Path.home() / ".local/bin/icarus"
    with (runtime.BASE / "inference.lock").open("a+") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError("Finish the current Icarus session before updating") from None
        _transaction(runtime.ROOT, runtime.SOURCE_ROOT, runtime.BASE / "releases", link,
                     hasattr(runtime, "BRAIN"), apply, rollback)
