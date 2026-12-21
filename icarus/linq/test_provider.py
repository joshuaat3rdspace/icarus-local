"""Protocol tests with synthetic data. All HTTPS connections are mocked."""
from collections import deque
from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import ssl
import sys
import unittest
from unittest.mock import Mock, patch

if __package__:
    from . import provider
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import provider


TOKEN = "dummy-transport-canary"
OWNER = "+12025550101"
LINE = "+12025550102"
OTHER = "+12025550103"
CHAT = "f8476d1c-02ce-4789-bcf8-9dc47a812d10"
MESSAGE = "272c6310-3f13-4291-a394-0c7ec7166482"
KEY = "job_1-6f0cf07a630f"
ANCHOR = "e05b30b1-6957-4201-97e3-ca29851301ac"
TEXT = "Answer for the fixture."


def handle(phone):
    return dict(handle=phone, is_me=phone == LINE, service="iMessage",
                line_type="iMessage", left_at=None, status="active")


def chat(**changes):
    data = dict(id=CHAT, is_group=False, handles=[handle(OWNER), handle(LINE)],
                service="iMessage", health_status={"status": "HEALTHY"})
    return {**data, **changes}


def outbound(**changes):
    data = dict(id=MESSAGE, service="iMessage", from_handle=handle(LINE),
                delivery_status="queued", parts=[dict(type="text", value=TEXT)])
    return {**data, **changes}


def receipt(**changes):
    data = outbound(chat_id=CHAT, is_from_me=True, delivery_status="delivered")
    return {**data, **changes}


class ProviderTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(provider.time, "sleep"))
        self.enterContext(patch("socket.getaddrinfo", side_effect=AssertionError("network forbidden")))
        self.transport = self.enterContext(patch.object(provider.http.client, "HTTPSConnection"))
        self.clients = deque()
        self.transport.side_effect = lambda *a, **kw: self.clients.popleft()
        self.api = provider.Provider(TOKEN, OWNER, LINE)

    def response(self, payload, status=200):
        connection = Mock()
        response = connection.getresponse.return_value
        response.status = status
        if isinstance(payload, Exception):
            response.read.side_effect = payload
        else:
            response.read.return_value = (payload if isinstance(payload, bytes)
                                          else json.dumps(payload).encode())
        self.clients.append(connection)
        return connection

    def assert_error(self, code, function, *args):
        with self.assertRaises(provider.Error) as failed:
            function(*args)
        self.assertEqual(failed.exception.code, code)
        self.assertEqual(str(failed.exception), code)

    def test_relay_retirement_validates_one_subscription_and_fixed_endpoint(self):
        for status, body in ((200, b""), (200, {"success": True}), (200, {"deleted": True}),
                             (204, b""), (404, {"error": "not found"})):
            before = self.transport.call_count
            conn = self.response(body, status)
            self.assertIs(self.api.retire_relay(ANCHOR), True)
            self.assertEqual(self.transport.call_count, before + 1)
            self.assertEqual(self.transport.call_args.args, ("api.linqapp.com",))
            context = self.transport.call_args.kwargs["context"]
            self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
            self.assertTrue(context.check_hostname)
            self.assertIsNone(context.keylog_filename)
            conn.set_debuglevel.assert_called_once_with(0)
            conn.request.assert_called_once()
            request = conn.request.call_args
            self.assertEqual(request.args, ("DELETE", f"/api/partner/v3/webhook-subscriptions/{ANCHOR}"))
            self.assertIsNone(request.kwargs["body"])
            self.assertEqual(request.kwargs["headers"]["Authorization"], "Bearer " + TOKEN)
            conn.getresponse.return_value.read.assert_called_once_with(provider._LIMIT + 1)
            conn.close.assert_called_once()

    def test_relay_retirement_never_accepts_a_path_contacts_or_payload(self):
        for value in ("", None, {}, 0, "0"*32, "00000000-0000-0000-0000-000000000000",
                      ANCHOR + "\n", ANCHOR + "?all=1", "../" + ANCHOR, ANCHOR + "/other",
                      "/api/partner/v3/webhook-subscriptions/" + ANCHOR, "https://example.invalid"):
            self.assert_error("unsafe", self.api.retire_relay, value)
        for options in ({"contacts": True}, {"payload": {}}):
            with self.assertRaisesRegex(provider.Error, "^unsafe$"):
                self.api._exchange(ANCHOR, retire=True, **options)
        self.transport.assert_not_called()

    def test_relay_retirement_does_not_follow_redirects_retry_or_expose_failures(self):
        log = io.StringIO()
        with redirect_stdout(log), redirect_stderr(log):
            cases = [(status, {"error": TOKEN}, code) for status, code in (
                (301, "rejected"), (307, "rejected"), (401, "auth"), (403, "auth"),
                (409, "rejected"), (429, "rejected"), (503, "unknown"))]
            cases.extend((status, body, "unknown") for status, body in (
                (201, b""), (202, {"success": True}), (204, b"unexpected"),
                (200, TimeoutError(TOKEN)), (200, ssl.SSLError(TOKEN)), (200, b"\xff"),
                (200, b" " * (provider._LIMIT + 1)), (200, b'{"success":true,"success":true}'),
                (200, {}), (200, {"deleted": False}), (200, {"success": 1}),
                (200, {"success": True, "error": TOKEN}), (200, {"message": TOKEN})))
            for status, body, code in cases:
                before = self.transport.call_count
                conn = self.response(body, status)
                self.assert_error(code, self.api.retire_relay, ANCHOR)
                self.assertEqual(self.transport.call_count, before + 1)
                conn.request.assert_called_once()
                self.assertEqual(conn.request.call_args.args[0], "DELETE")
                conn.close.assert_called_once()
        self.assertEqual(log.getvalue(), "")

    def test_contacts_endpoint_and_single_owner(self):
        connection = self.response({"contacts": [{"contactPhone": OWNER, "createdAt": "fixture"}]})
        self.assertIs(self.api.check_contacts("org_311-42"), True)
        self.assertEqual(self.transport.call_args.args, ("prod.zero-service.linqapp.com",))
        request = connection.request.call_args
        self.assertEqual(request.args, ("GET", "/cli/contacts?orgId=org_311-42"))
        self.assertIsNone(request.kwargs["body"])
        self.assertEqual(request.kwargs["headers"]["Authorization"], "Bearer " + TOKEN)
        contact = {"contactPhone": OWNER}
        for invalid in ([], [contact, contact], [{"contactPhone": OTHER}], [None], {}, None):
            self.response({"contacts": invalid})
            self.assert_error("contacts", self.api.check_contacts, "org_311-42")

    def test_checked_route_and_idempotency(self):
        for _ in range(2):
            preflight = self.response(chat(handles=[handle(LINE), handle(OWNER)]))
            post = self.response({"chat_id": CHAT, "message": outbound()})
            self.assertEqual(self.api.send(CHAT, TEXT, KEY), (MESSAGE, "queued"))
            self.assertEqual(preflight.request.call_args.args, ("GET", f"/api/partner/v3/chats/{CHAT}"))
            self.assertEqual(post.request.call_args.args, ("POST", f"/api/partner/v3/chats/{CHAT}/messages"))
            self.assertEqual(json.loads(post.request.call_args.kwargs["body"]), {
                "message": {"parts": [{"type": "text", "value": TEXT}], "idempotency_key": KEY}})
            for connection in (preflight, post):
                connection.set_debuglevel.assert_called_once_with(0)
                connection.request.assert_called_once()
                connection.close.assert_called_once()
                self.assertEqual(connection.getresponse.return_value.read.call_args.args, (65537,))
        for call in self.transport.call_args_list:
            self.assertEqual(call.args, ("api.linqapp.com",))
            self.assertTrue(0 < call.kwargs["timeout"] <= 10)
            self.assertEqual(call.kwargs["context"].verify_mode, ssl.CERT_REQUIRED)
            self.assertTrue(call.kwargs["context"].check_hostname)
            self.assertIsNone(call.kwargs["context"].keylog_filename)

    def test_no_post_for_unsafe_chat(self):
        cases = [chat(id=MESSAGE), chat(is_group=True), chat(is_group=0),
                 chat(health_status=None), chat(health_status={"status": "CRITICAL"}),
                 chat(handles=None), chat(handles=[handle(LINE)]),
                 chat(handles=[handle(LINE), handle(OWNER), handle(OTHER)]),
                 chat(handles=[handle(OTHER), handle(LINE)]),
                 chat(handles=[handle(LINE), handle(LINE)]),
                 chat(handles=[handle(OWNER), {**handle(OTHER), "is_me": True}])]
        for mutation in ({"is_me": 0}, {"is_me": True}, {"status": "removed"},
                         {"left_at": "earlier"}, {"handle": []}):
            cases.append(chat(handles=[{**handle(OWNER), **mutation}, handle(LINE)]))
        for bad_chat in cases:
            conn = self.response(bad_chat)
            self.assert_error("unsafe", self.api.send, CHAT, TEXT, KEY)
            self.assertEqual(conn.request.call_args.args[0], "GET")
        self.assertEqual(len(cases), self.transport.call_count)

    def test_downgrade_or_unverified_transport(self):
        for service, code in (("SMS", "downgrade"), ("RCS", "downgrade"), (None, "unknown")):
            for data in (chat(service=service),
                         chat(handles=[handle(OWNER), {**handle(LINE), "service": service}])):
                self.response(data)
                self.assert_error(code, self.api.send, CHAT, TEXT, KEY)
            self.response(chat())
            self.response({"chat_id": CHAT, "message": outbound(service=service)})
            if service is None:
                self.response(receipt(service=None))
            self.assert_error(code, self.api.send, CHAT, TEXT, KEY)
            self.response(receipt(service=service))
            self.assert_error(code, self.api.receipt, CHAT, MESSAGE)
        self.response(chat(handles=[handle(OWNER), {**handle(LINE), "line_type": "RCS"}]))
        self.assert_error("downgrade", self.api.check_chat, CHAT)

    def test_delayed_transport_only_checks_original_receipt(self):
        for body, error in ((receipt(),None),(receipt(service="SMS"),"downgrade"),
                            (receipt(chat_id=MESSAGE),"unsafe"),(receipt(is_from_me=False),"unsafe")):
            self.response(chat())
            post=self.response({"chat_id":CHAT,"message":outbound(service=None)})
            check=self.response(body)
            if error:
                self.assert_error(error, self.api.send, CHAT, TEXT, KEY)
            else:
                self.assertEqual(self.api.send(CHAT,TEXT,KEY),(MESSAGE,"delivered"))
            post.request.assert_called_once()
            self.assertEqual(check.request.call_args.args,("GET",f"/api/partner/v3/messages/{MESSAGE}"))

    def test_ambiguous_send_recovers_only_exact_confirmed_reply_never_reposts(self):
        inbound = receipt(id=ANCHOR, is_from_me=False, from_handle=handle(OWNER))
        followup = dict(inbound, id="5f7bf080-822f-4c4a-aab8-de304b996faf")
        self.response(chat())
        post=self.response(TimeoutError())
        history=self.response(dict(messages=[followup,receipt(),inbound]))
        proof=self.response(receipt(delivery_status="read"))
        self.assertEqual(self.api.send(CHAT,TEXT,KEY,anchor=ANCHOR),(MESSAGE,"read"))
        self.assertEqual(post.request.call_count,1)
        self.assertEqual(history.request.call_args.args,("GET",f"/api/partner/v3/chats/{CHAT}/messages?limit=4"))
        self.assertEqual(proof.request.call_args.args,("GET",f"/api/partner/v3/messages/{MESSAGE}"))
        for rows in ([],[inbound,receipt()],[receipt(),receipt(),inbound],
                     [receipt(parts=[]),inbound],[receipt(),dict(inbound,from_handle=handle(OTHER))],
                     [receipt(),dict(inbound,chat_id=MESSAGE)],[receipt(),dict(inbound,id=MESSAGE)],
                     [receipt(service="SMS"),inbound],[receipt(id=ANCHOR),inbound],
                     [receipt(parts=[dict(type="text",value="different")]),inbound]):
            self.response(dict(messages=rows))
            with self.assertRaises(provider.Error):
                self.api._reconcile(CHAT,ANCHOR,TEXT)
        self.response(dict(messages=[receipt(),inbound]))
        self.response(receipt(delivery_status="pending"))
        self.assert_error("unknown",self.api._reconcile,CHAT,ANCHOR,TEXT)

    def test_untrusted_arguments_never_reach_transport(self):
        self.assert_error("unsafe", provider.Provider, TOKEN, OWNER, OWNER)
        self.assert_error("unsafe", provider.Provider, TOKEN, "bad", LINE)
        for token in (None, "", TOKEN + "\r\nx: test", "a"*4097):
            self.assert_error("auth", provider.Provider, token, OWNER, LINE)
        for value in ("", None, {}, "../path", CHAT+"\n", "0"*32, CHAT+"?route=1"):
            self.assert_error("unsafe", self.api.check_chat, value)
            self.assert_error("unsafe", self.api.receipt, CHAT, value)
        for value in ("", "test&other=1", None, "a"*129):
            self.assert_error("contacts", self.api.check_contacts, value)
        for text in ("", " ", TEXT + "\n", TOKEN, None, "x"*501, "a\u202eb"):
            self.assert_error("unsafe", self.api.send, CHAT, text, KEY)
        for key in (None, "", [], "a"*256, "name/other", "bad\x00"):
            self.assert_error("unsafe", self.api.send, CHAT, TEXT, key)
        self.transport.assert_not_called()

    def test_opt_out_auth_and_redirect(self):
        self.response(chat(health_status={"status": "OPTED_OUT"}))
        self.assert_error("opted_out", self.api.send, CHAT, TEXT, KEY)
        for code in ("2024", 2024):
            self.response(chat())
            self.response({"error": {"code": code}}, 403)
            self.assert_error("opted_out", self.api.send, CHAT, TEXT, KEY)
        for status, code in [(401, "auth"), (403, "auth"), (307, "rejected"),
                             (429, "rejected"), (503, "unknown")]:
            conn = self.response({"error": TOKEN}, status)
            self.assert_error(code, self.api.send, CHAT, TEXT, KEY)
            conn.request.assert_called_once()
            conn.close.assert_called_once()
        self.assertEqual(self.transport.call_count, 10)

    def test_uncertain_post_never_retried_or_logged(self):
        output = io.StringIO()
        with redirect_stdout(output), redirect_stderr(output):
            for payload in (TimeoutError(TOKEN), ssl.SSLError(TOKEN), b"\xff", b"{}"*33000,
                            b'{"message":{}, "message":{}}', b"[]", b"<html>", {},
                            {"chat_id": MESSAGE, "message": outbound()},
                            {"chat_id": CHAT, "message": outbound(id="invalid")},
                            {"chat_id": CHAT, "message": outbound(delivery_status=TOKEN)}):
                before = self.transport.call_count
                self.response(chat())
                conn = self.response(payload)
                self.assert_error("unknown", self.api.send, CHAT, TEXT, KEY)
                self.assertEqual(self.transport.call_count, before + 2)
                conn.close.assert_called_once()
        self.assertEqual(output.getvalue(), "")
        self.assertNotIn(TOKEN, repr(self.api))
        self.response(TimeoutError(TOKEN))
        self.assert_error("transport", self.api.check_chat, CHAT)

    def test_receipt_exact_identity_and_delivery(self):
        for state in ("pending", "queued", "sent", "delivered", "read"):
            conn = self.response(receipt(delivery_status=state))
            self.assertEqual(self.api.receipt(CHAT, MESSAGE), state)
            self.assertEqual(conn.request.call_args.args, ("GET", f"/api/partner/v3/messages/{MESSAGE}"))
        for invalid in (receipt(is_from_me=False), receipt(is_from_me=1), receipt(chat_id=MESSAGE),
                        receipt(id=CHAT), receipt(from_handle=handle(OTHER))):
            self.response(invalid)
            self.assert_error("unsafe", self.api.receipt, CHAT, MESSAGE)
        self.response(receipt(delivery_status="failed"))
        self.assert_error("rejected", self.api.receipt, CHAT, MESSAGE)


if __name__ == "__main__":
    unittest.main()
