"""Recover only the exact signed subscription minted by this installation.

The listener holds listener.lock over preflight, retirement and creation.
An existing provider record is never sufficient to establish ownership.
"""
import hashlib
import hmac
import json
import os
import re
import stat
import tempfile

import provider


PATH = "/api/partner/v3/webhook-subscriptions"
SIGNED = re.compile(r"https://webhook\.linqapp\.com/relay/[A-Za-z0-9_.=~%+-]{1,255}\?format=signed")
HEX = re.compile(r"[a-f0-9]{64}")


class Conflict(Exception):
    """Leave an unrecognized provider registration and pairing untouched."""


def _require(ok):
    if not ok:
        raise Conflict()


def _fingerprint(cfg, pid, binding):
    _require(type(pid) is int and 1 < pid < 2**31)
    _require(isinstance(binding, str) and HEX.fullmatch(binding))
    data = ["icarus-relay-v1", cfg["org"], cfg["owner"], cfg["line"], pid, binding]
    return hmac.digest(cfg["token"].encode(), json.dumps(data).encode(), "sha256").hex()


def remember(root, cfg, pid, binding):
    """Accept only the dedicated child pipe's creation or successful update."""
    record = dict(pid=pid, proof=_fingerprint(cfg, pid, binding))
    path = root / "relay-owner.json"
    with tempfile.NamedTemporaryFile(mode="w", dir=root, delete=False) as out:
        os.fchmod(out.fileno(), 0o600)
        json.dump(record, out)
        out.flush()
        os.fsync(out.fileno())
    os.replace(out.name, path)


def _record(root):
    try:
        with open(root / "relay-owner.json", "r", opener=lambda p,f: os.open(
                p, f | os.O_NOFOLLOW | os.O_NONBLOCK)) as stream:
            info = os.fstat(stream.fileno())
            _require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid()
                     and not info.st_mode & 0o077 and info.st_size <= 256)
            value = json.loads(stream.read(257), object_pairs_hook=provider._unique)
        _require(type(value) is dict and set(value) == {"pid", "proof"})
        _require(type(value["proof"]) is str and HEX.fullmatch(value["proof"]))
        return value
    except (OSError, ValueError, provider.Error):
        raise Conflict() from None


def _alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        raise Conflict() from None
    return True


def subscription(rows):
    _require(type(rows) is list and len(rows) == 1 and type(rows[0]) is dict)
    sub = rows[0]
    url = sub.get("target_url")
    _require(sub.get("is_active") is True and sub.get("subscribed_events") == ["message.received"]
             and isinstance(url, str) and SIGNED.fullmatch(url))
    return sub


def _owned(root, cfg, rows):
    sub = subscription(rows)
    identifier = sub.get("id")
    _require(type(identifier) is str and provider._UUID.fullmatch(identifier))
    _require(sub.get("phone_numbers") in (None, [], [cfg["line"]])
             and not sub.get("routing_id_header") and not sub.get("routing_key_header"))
    binding = hashlib.sha256((identifier + "\n" + sub["target_url"]).encode()).hexdigest()
    record = _record(root)
    _require(hmac.compare_digest(record["proof"], _fingerprint(cfg, record["pid"], binding)))
    return identifier, record["pid"]


def verify(root, cfg, rows, child=None):
    _, pid = _owned(root, cfg, rows)
    _require((child is None or pid == child) and _alive(pid))


def prepare(root, cfg, client):
    """Caller has verified the dedicated account and holds the listener lock."""
    rows = client._request(PATH).get("subscriptions")
    if rows == []:
        return True
    identifier, pid = _owned(root, cfg, rows)
    if _alive(pid):
        return False  # orphan may still be shutting down
    # Verify the exact endpoint again immediately before the one scoped DELETE.
    latest = client._request(PATH).get("subscriptions")
    _require(_owned(root, cfg, latest) == (identifier, pid) and not _alive(pid))
    try:
        _require(client.retire_relay(identifier) is True)
    except provider.Error:
        # On an ambiguous response verify the outcome without replaying a write.
        _require(client._request(PATH).get("subscriptions") == [])
    else:
        _require(client._request(PATH).get("subscriptions") == [])
    return True
