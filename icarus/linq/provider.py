"""Narrow Linq v3 client for a single enrolled owner and shared line.

No inbound replay, chat creation, redirects, mutation retries or credential discovery.
The caller pins the chat during pairing and persists one unique key per job.
"""

import http.client
import json
import re
import ssl
import time


_API = "api.linqapp.com"
_CONTACTS = "prod.zero-service.linqapp.com"
_PREFIX = "/api/partner/v3"
_LIMIT = 65536
_PHONE = re.compile(r"\+[1-9][0-9]{6,14}")
_UUID = re.compile(r"[a-fA-F0-9]{8}(?:-[a-fA-F0-9]{4}){3}-[a-fA-F0-9]{12}")
_CODES = ("auth", "contacts", "opted_out", "unsafe", "transport", "rejected",
          "downgrade", "unknown")


class Error(Exception):
    """Safe to surface by code. Never include remote bodies, headers or errors."""

    def __init__(self, code: str):
        self.code = code if code in _CODES else "unknown"
        super().__init__(self.code)


def _require(condition, code="unsafe"):
    if not condition:
        raise Error(code)


def _uuid(value, code="unsafe"):
    _require(type(value) is str and _UUID.fullmatch(value)
             and value != "00000000-0000-0000-0000-000000000000", code)


def _service(value):
    if value in ("SMS", "RCS"):
        raise Error("downgrade")
    _require(value == "iMessage", "unknown")


def _unique(pairs):
    obj = dict(pairs)
    _require(len(obj) == len(pairs), "unknown")
    return obj


def _decode(raw):
    try:
        result = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique)
    except (ValueError, RecursionError):
        result = None
    _require(type(result) is dict, "unknown")
    return result


def _check_result(status, raw):
    if status == 401:
        raise Error("auth")
    if status == 403:
        try:
            error = _decode(raw).get("error")
        except Error:
            error = None
        if type(error) is dict and error.get("code") in (2024, "2024"):
            raise Error("opted_out")
        raise Error("auth")
    if 300 <= status < 500:
        raise Error("rejected")
    _require(status == 200 and len(raw) <= _LIMIT, "unknown")
    return _decode(raw)


class Provider:
    __slots__ = ("_token", "_owner", "_line")

    def __init__(self, token: str, owner: str, line: str):
        _require(type(token) is str and re.fullmatch(r"[!-~]{1,4096}", token), "auth")
        _require(type(owner) is str and type(line) is str and _PHONE.fullmatch(owner)
                 and _PHONE.fullmatch(line) and line != owner)
        self._token = token
        self._owner = owner
        self._line = line

    def _request(self, path, payload=None, *, contacts=False):
        return _check_result(*self._exchange(path, payload, contacts=contacts))

    def retire_relay(self, subscription_id: str) -> bool:
        """Remove one relay after the caller verifies ownership. Re-list before replacing it."""
        status, raw = self._exchange(subscription_id, retire=True)
        _require(len(raw) <= _LIMIT, "unknown")
        if status == 404 or (status in (200, 204) and raw == b""):
            return True
        result = _check_result(status, raw)
        _require(len(result) == 1 and (result.get("success") is True or result.get("deleted") is True),
                 "unknown")
        return True

    def _exchange(self, resource, payload=None, *, contacts=False, retire=False):
        host = _CONTACTS if contacts else _API
        if retire:
            _require(not contacts and payload is None)
            _uuid(resource)
            method, path = "DELETE", f"{_PREFIX}/webhook-subscriptions/{resource}"
        else:
            method, path = ("POST" if payload is not None else "GET"), resource
        body = json.dumps(payload, separators=(",", ":")).encode() if payload is not None else None
        headers = {"Authorization": "Bearer " + self._token,
                   "Content-Type": "application/json", "Accept": "application/json"}
        try:
            # Use the verified system trust store without implicit SSLKEYLOGFILE.
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            context.load_default_certs()
            connection = http.client.HTTPSConnection(host, context=context, timeout=10)
            try:
                # Do not inherit process-wide HTTP debug output from other clients.
                connection.set_debuglevel(0)
                connection.request(method, path, body=body, headers=headers)
                response = connection.getresponse()
                status, raw = response.status, response.read(_LIMIT + 1)
            finally:
                connection.close()
        except (http.client.HTTPException, OSError, ValueError, OverflowError):
            pass
        else:
            return status, raw
        # The server may already have accepted an interrupted mutation. Never replay it.
        raise Error("transport" if method == "GET" else "unknown")

    def check_contacts(self, org_id: str) -> bool:
        _require(type(org_id) is str and re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", org_id), "contacts")
        result = self._request("/cli/contacts?orgId=" + org_id, contacts=True)
        contacts = result.get("contacts")
        _require(type(contacts) is list and len(contacts) == 1 and type(contacts[0]) is dict
                 and contacts[0].get("contactPhone") == self._owner, "contacts")
        return True

    def check_chat(self, chat_id: str) -> bool:
        _uuid(chat_id)
        chat = self._request(f"{_PREFIX}/chats/{chat_id}")
        _require(chat.get("id") == chat_id and chat.get("is_group") is False)
        health = chat.get("health_status")
        _require(type(health) is dict)
        if health.get("status") == "OPTED_OUT":
            raise Error("opted_out")
        _require(health.get("status") == "HEALTHY")
        _service(chat.get("service"))
        handles = chat.get("handles")
        _require(type(handles) is list and len(handles) == 2)
        expected = {self._owner: False, self._line: True}
        for handle in handles:
            _require(type(handle) is dict)
            phone = handle.get("handle")
            _require(type(phone) is str and phone in expected and handle.get("is_me") is expected[phone])
            _require(handle.get("status") in (None, "active") and handle.get("left_at") is None)
            _service(handle.get("service"))
            if handle.get("line_type") is not None:
                _service(handle["line_type"])
            del expected[phone]
        return True

    def _status(self, message, *, allow_pending=False):
        sender = message.get("from_handle")
        if sender is not None:
            _require(type(sender) is dict and sender.get("handle") == self._line
                     and sender.get("is_me", message.get("is_from_me")) is True)
            _service(sender.get("service"))
        status = message.get("delivery_status")
        if status == "failed":
            raise Error("rejected")
        if allow_pending and status in ("pending", "queued") and message.get("service") is None:
            return None
        _service(message.get("service"))
        _require(status in ("pending", "queued", "sent", "delivered", "read"), "unknown")
        return status

    def _reconcile(self, chat_id, anchor, text, expected=None):
        """Resolve just this uncertain operation. Never process history as input."""
        _uuid(chat_id)
        _uuid(anchor)
        if expected is not None:
            _uuid(expected)
        time.sleep(1.5)
        rows = self._request(f"{_PREFIX}/chats/{chat_id}/messages?limit=4").get("messages")
        _require(isinstance(rows, list) and 2 <= len(rows) <= 4 and
                 all(type(row) is dict and row.get("chat_id") == chat_id for row in rows), "unknown")
        # Newest first. Only an exact, unambiguous response immediately after
        # the signed incoming message can match. Ignore later inbound questions.
        anchors = [i for i, row in enumerate(rows) if row.get("id") == anchor]
        _require(len(anchors)==1 and anchors[0]>0, "unknown")
        idx = anchors[0]
        received, sent = rows[idx], rows[idx-1]
        owner = received.get("from_handle")
        _require(received.get("is_from_me") is False and type(owner) is dict
                 and owner.get("handle")==self._owner and owner.get("is_me") is False)
        _service(received.get("service"))
        _require(all(r.get("is_from_me") is False for r in rows[:idx-1]), "unknown")
        outbound_id = sent.get("id")
        _uuid(outbound_id, "unknown")
        _require(sent.get("is_from_me") is True and outbound_id != anchor
                 and (expected is None or outbound_id==expected), "unknown")
        parts = sent.get("parts")
        _require(type(parts) is list and len(parts)==1 and type(parts[0]) is dict and
                 parts[0].get("type")=="text" and parts[0].get("value")==text, "unknown")
        self._status(sent)
        status = self.receipt(chat_id, outbound_id)
        _require(status in ("delivered", "read"), "unknown")
        return outbound_id, status

    def send(self, chat_id: str, text: str, key: str, *, before_send=None, anchor=None) -> tuple[str, str]:
        """Single attempt to the checked chat with a caller-persisted idempotency key."""
        _require(type(text) is str and 1 <= len(text) <= 500 and text.isprintable()
                 and text.strip() and self._token not in text)
        _require(type(key) is str and re.fullmatch(r"[a-zA-Z0-9_-]{1,255}", key))
        if anchor is not None:
            _uuid(anchor)
        _require(self.check_chat(chat_id))
        if before_send is not None:
            _require(before_send(), "rejected")
        payload = {"message": {"parts": [{"type": "text", "value": text}], "idempotency_key": key}}
        outbound_id = None
        try:
            result = self._request(f"{_PREFIX}/chats/{chat_id}/messages", payload)
            message = result.get("message")
            _require(result.get("chat_id") == chat_id and type(message) is dict, "unknown")
            outbound_id = message.get("id")
            _uuid(outbound_id, "unknown")
            _require(message.get("chat_id",chat_id)==chat_id and message.get("is_from_me", True) is True)
            status = self._status(message, allow_pending=True)
            if status is None or (anchor and status in ("queued","pending","sent")):
                time.sleep(1.5)
                status = self.receipt(chat_id, outbound_id)
            return outbound_id, status
        except Error as error:
            if error.code != "unknown" or not anchor or (before_send and not before_send()):
                raise
            return self._reconcile(chat_id, anchor, text, outbound_id)

    def receipt(self, chat_id: str, outbound_id: str) -> str:
        _uuid(chat_id)
        _uuid(outbound_id)
        message = self._request(f"{_PREFIX}/messages/{outbound_id}")
        _require(message.get("id") == outbound_id and message.get("chat_id") == chat_id
                 and message.get("is_from_me") is True)
        return self._status(message)
