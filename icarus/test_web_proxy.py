"""Proxy regression tests. Real loopback clients, mocked DNS and upstreams."""

import asyncio
import ipaddress
import socket
import unittest
from unittest.mock import AsyncMock, Mock, patch
from urllib.parse import urlsplit

if __package__:
    from . import web_proxy as web
else:
    import web_proxy as web

_REQUEST = (b"CONNECT docs.example.com:443 HTTP/1.1\r\nHost: docs.example.com:443\r\n"
            b"Proxy-Connection: keep-alive\r\n\r\n")
_HELLO = b"\x16\x03\x01\x00\x08\x01mocked!"
_LOOPBACK = asyncio.open_connection


def record(ip, scope=0):
    v6 = ":" in ip
    return (socket.AF_INET6 if v6 else socket.AF_INET, socket.SOCK_STREAM,
            socket.IPPROTO_TCP, "", (ip, 443, 0, scope) if v6 else (ip, 443))


class AddressTests(unittest.TestCase):
    def test_address_policy(self):
        for ip in ("8.8.8.8", "2606:4700:4700::1111"):
            self.assertTrue(web._public(ipaddress.ip_address(ip)))
        for ip in ("127.0.0.1", "0.0.0.0", "10.0.0.1", "172.16.1.2", "192.168.0.4",
                   "100.64.0.1", "192.0.0.9", "192.88.99.1", "169.254.169.254",
                   "224.0.0.2", "240.0.0.5", "192.0.2.3", "198.18.1.1", "203.0.113.8",
                   "::", "::1", "fec0::1", "fd12::1", "fe80::1", "ff02::1", "::ffff:8.8.8.8",
                   "64:ff9b::808:808", "64:ff9b:1::abcd", "2002:0808:0808::1", "2001::1",
                   "3fff::1", "2001:db8::1", "2606:4700:4700::1111%en0"):
            with self.subTest(ip=ip):
                self.assertFalse(web._public(ipaddress.ip_address(ip)))

    def test_valid_connect(self):
        self.assertEqual(web._host(_REQUEST), "docs.example.com")
        self.assertEqual(web._host(_REQUEST.replace(b"docs", b"DOCS")), "docs.example.com")

    def test_bad_authorities(self):
        for authority in ("localhost", "localhost.localdomain", "printer.local", "some.lan",
                          "host.home.arpa", "name.test", "test", "host.internal", "127.0.0.1",
                          "0x7f.0x1", "[::1]", "1.1.1.1", "@".join(("user", "docs.example.com")),
                          "example.com/", "example.com:443", "example.com?value", ".foo.com",
                          "-a.com", "d..com", "foo.com.", "a" * 64 + ".com"):
            with self.subTest(authority=authority), self.assertRaises(ValueError):
                web._host(_REQUEST.replace(b"docs.example.com", authority.encode()))


class ProxyTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.dns = self.enterContext(patch.object(asyncio.get_running_loop(), "getaddrinfo",
                                                  return_value=[record("8.8.8.8")]))
        self.remote = asyncio.StreamReader()
        self.upstream = Mock(drain=AsyncMock(), wait_closed=AsyncMock())
        self.connect = self.enterContext(patch.object(
            asyncio, "open_connection", return_value=(self.remote, self.upstream)))

    async def local(self, url):
        parsed = urlsplit(url)
        self.assertEqual(parsed.hostname, "127.0.0.1")
        reader, writer = await _LOOPBACK("127.0.0.1", parsed.port)
        self.addAsyncCleanup(web._close, writer)
        return reader, writer

    async def denied(self, url, request):
        reader, writer = await self.local(url)
        writer.write(request)
        response = await asyncio.wait_for(reader.read(), 2)
        self.assertEqual(response, web._DENIED)
        self.connect.assert_not_called()

    async def test_denied_before_dns(self):
        async with web.proxy() as url:
            for request in (b"GET http://example.com HTTP/1.1\r\n\r\n", _REQUEST.replace(b"443", b"80"),
                            _REQUEST.replace(b"443", b"8080"), _REQUEST.replace(b"Host:", b"X:"),
                            _REQUEST.replace(b"Host:", b"Host: other.com\r\nHost:"),
                            _REQUEST.replace(b"Host:", b"Content-Length: 1\r\nHost:"),
                            _REQUEST.replace(b"Host:", b"Transfer-Encoding: chunked\r\nHost:"),
                            _REQUEST.replace(b"Host:", b"Host:\n"), _REQUEST.replace(b"Host", b"\xff"),
                            _REQUEST.replace(b"Host:", b"Host: wrong.com:443\r\nX:"),
                            b"a" * (web._HEADER + 1) + b"\r\n\r\n"):
                with self.subTest(length=len(request)):
                    await self.denied(url, request)
        self.dns.assert_not_called()

    async def test_all_answers_are_validated(self):
        async with web.proxy() as url:
            public = record("8.8.8.8")
            for answers in ([], [public, record("192.168.1.1")],
                            [record("::1"), public], [public] * 64 + [record("127.0.0.1")],
                            [record("2606:4700:4700::1111", scope=1)]):
                self.dns.return_value = answers
                await self.denied(url, _REQUEST)
            self.dns.side_effect = socket.gaierror()
            await self.denied(url, _REQUEST)

    async def test_connect_pins_numeric_ip_and_relays_bytes(self):
        self.dns.side_effect = [[record("8.8.8.8")], [record("127.0.0.1")]]
        async with web.proxy() as url:
            reader, writer = await self.local(url)
            writer.write(_REQUEST + _HELLO)
            self.assertEqual(await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 2), web._OK)
            self.remote.feed_data(b"encrypted data")
            self.assertEqual(await asyncio.wait_for(reader.readexactly(14), 2), b"encrypted data")
            self.dns.assert_awaited_once()
            self.assertEqual(self.dns.await_args.args, ("docs.example.com.", 443))
            self.connect.assert_awaited_once_with(
                "8.8.8.8", 443, family=socket.AF_INET,
                flags=socket.AI_NUMERICHOST | socket.AI_NUMERICSERV)
            self.assertEqual(b"".join(c.args[0] for c in self.upstream.write.call_args_list), _HELLO)
        self.upstream.close.assert_called()
        self.assertEqual(await asyncio.wait_for(reader.read(), 2), b"")

    async def test_fallback_uses_only_validated_endpoints(self):
        self.dns.return_value = [record("2606:4700:4700::1111"), record("8.8.8.8")]
        self.connect.side_effect = [TimeoutError(), (self.remote, self.upstream)]
        self.assertEqual(await web._connect("docs.example.com"), (self.remote, self.upstream))
        self.assertEqual([c.args[0] for c in self.connect.await_args_list],
                         ["2606:4700:4700::1111", "8.8.8.8"])
        self.dns.assert_awaited_once()

    async def test_plaintext_is_not_forwarded(self):
        async with web.proxy() as url:
            reader, writer = await self.local(url)
            writer.write(_REQUEST + b"GET / HTTP/1.1\r\n\r\n")
            self.assertEqual(await asyncio.wait_for(reader.read(), 2), web._OK)
            self.upstream.write.assert_not_called()

    async def test_cleanup_cancels_partial_request(self):
        async with web.proxy() as url:
            reader, writer = await self.local(url)
            writer.write(b"CONNECT")
            await writer.drain()
        try:
            self.assertEqual(await asyncio.wait_for(reader.read(), 2), b"")
        except ConnectionResetError:
            pass
        with self.assertRaises(OSError):
            await _LOOPBACK("127.0.0.1", urlsplit(url).port)
        self.connect.assert_not_called()


if __name__ == "__main__":
    unittest.main()
