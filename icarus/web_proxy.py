"""Temporary loopback CONNECT proxy for the isolated browser's public web requests.

Check the entire DNS result before opening a numeric socket. Chrome performs
TLS and certificate validation. This only constrains traffic sent to this proxy.
"""

import asyncio
import ipaddress
import re
import socket
from contextlib import asynccontextmanager

_HEADER = 16_384
_MAX_CLIENTS = 32
_DENIED = b"HTTP/1.1 403 Forbidden\r\nConnection: close\r\nContent-Length: 0\r\n\r\n"
_OK = b"HTTP/1.1 200 Connection Established\r\n\r\n"
_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
_LOCAL_TLDS = {"alt", "arpa", "corp", "example", "home", "internal", "intranet",
               "invalid", "lan", "local", "localdomain", "localhost", "onion", "test"}

# Additional IANA special-purpose ranges, including globally reachable exceptions.
# https://www.iana.org/assignments/iana-ipv4-special-registry/
# https://www.iana.org/assignments/iana-ipv6-special-registry/
_V4_SPECIAL = tuple(map(ipaddress.ip_network, (
    "0.0.0.0/8", "192.0.0.0/24", "192.31.196.0/24", "192.52.193.0/24",
    "192.88.99.0/24", "192.175.48.0/24",
)))
_V6_UNICAST = ipaddress.ip_network("2000::/3")
_V6_SPECIAL = tuple(map(ipaddress.ip_network, (
    "2001::/23", "2001:db8::/32", "2002::/16", "2620:4f:8000::/48", "3fff::/20",
)))


def allowed_hostname(host: str) -> bool:
    """Check DNS syntax only. Every resolved address must also pass _public."""
    if not isinstance(host, str) or not 3 <= len(host) <= 253 or not host.isascii():
        return False
    labels = host.lower().split(".")
    if (len(labels) < 2 or labels[-1] in _LOCAL_TLDS or
            not all(_LABEL.fullmatch(label) for label in labels) or
            not re.fullmatch(r"[a-z]{2,63}|xn--[a-z0-9-]+", labels[-1])):
        return False
    return True


def _host(request):
    lines = request[:-4].decode("ascii").split("\r\n")
    match = re.fullmatch(r"CONNECT ([A-Za-z0-9.-]{3,253}):443 HTTP/1\.1", lines[0])
    if not match or not allowed_hostname(match[1]):
        raise ValueError
    host = match[1].lower()
    hosts = []
    for line in lines[1:]:
        header = re.fullmatch(r"([A-Za-z0-9-]+):([\x20-\x7e\t]*)", line)
        if not header or header[1].lower() in ("content-length", "transfer-encoding"):
            raise ValueError
        if header[1].lower() == "host":
            hosts.append(header[2].strip().lower())
    if hosts not in ([host], [host + ":443"]):
        raise ValueError
    return host


def _public(ip):
    if (not ip.is_global or ip.is_multicast or ip.is_reserved or ip.is_unspecified
            or ip.is_link_local or ip.is_loopback):
        return False
    if ip.version == 4:
        return not any(ip in network for network in _V4_SPECIAL)
    # The unicast allowlist also rules out mapped addresses and both standard
    # NAT64 prefixes. Reject 6to4, Teredo, scoped and other special addresses.
    return (ip.scope_id is None and ip in _V6_UNICAST and
            not any(ip in network for network in _V6_SPECIAL))


async def _resolve(host):
    # End with a dot to prevent local search suffixes being appended.
    answers = await asyncio.get_running_loop().getaddrinfo(
        host + ".", 443, type=socket.SOCK_STREAM, proto=socket.IPPROTO_TCP,
        flags=socket.AI_NUMERICSERV)
    if not 1 <= len(answers) <= 64:
        raise ValueError
    endpoints = []
    for family, _, _, _, addr in answers:
        ip = ipaddress.ip_address(addr[0])
        expected = socket.AF_INET6 if ip.version == 6 else socket.AF_INET
        if (family != expected or addr[1] != 443 or not _public(ip) or
                (ip.version == 6 and addr[3] != 0)):
            raise ValueError
        if (family, str(ip)) not in endpoints:
            endpoints.append((family, str(ip)))
    return endpoints


async def _connect(host):
    async with asyncio.timeout(6):
        endpoints = await _resolve(host)
    # Try both address families even if one of them has numerous DNS records.
    for i, (family, _) in enumerate(endpoints):
        if family != endpoints[0][0]:
            endpoints.insert(1, endpoints.pop(i))
            break
    for family, address in endpoints[:4]:
        try:
            async with asyncio.timeout(3):
                return await asyncio.open_connection(
                    address, 443, family=family,
                    flags=socket.AI_NUMERICHOST | socket.AI_NUMERICSERV)
        except OSError:
            continue
    raise ConnectionError


async def _pipe(reader, writer):
    while data := await reader.read(65536):
        writer.write(data)
        await writer.drain()


async def _tunnel(reader, writer, remote, upstream):
    async with asyncio.timeout(10):
        writer.write(_OK)
        await writer.drain()
        # Require a TLS handshake record beginning with ClientHello. Do not
        # terminate TLS, inspect the hostname inside it or log traffic.
        prefix = await reader.readexactly(6)
        if (prefix[:2] != b"\x16\x03" or prefix[2] > 3 or
                not 1 <= int.from_bytes(prefix[3:5]) <= 16384 or prefix[5] != 1):
            return
        upstream.write(prefix)
        await upstream.drain()
    tasks = [asyncio.create_task(_pipe(reader, upstream)),
             asyncio.create_task(_pipe(remote, writer))]
    try:
        await asyncio.wait(tasks, timeout=600, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


async def _close(writer):
    writer.close()
    try:
        async with asyncio.timeout(1):
            await writer.wait_closed()
    except OSError:
        writer.transport.abort()


async def _serve(reader, writer):
    upstream = None
    try:
        async with asyncio.timeout(5):
            host = _host(await reader.readuntil(b"\r\n\r\n"))
        remote, upstream = await _connect(host)
        await _tunnel(reader, writer, remote, upstream)
    except (ValueError, OSError, asyncio.LimitOverrunError, asyncio.IncompleteReadError):
        if upstream is None:
            writer.write(_DENIED)
    finally:
        if upstream is not None:
            await asyncio.gather(_close(writer), _close(upstream))
        else:
            await _close(writer)


@asynccontextmanager
async def proxy():
    """Bind a private, ephemeral IPv4 loopback endpoint for one browser session."""
    clients = {}
    stopping = False

    def accept(reader, writer):
        if stopping or len(clients) >= _MAX_CLIENTS:
            writer.close()
            return
        task = asyncio.create_task(_serve(reader, writer))
        clients[task] = writer
        task.add_done_callback(clients.pop)

    server = await asyncio.start_server(accept, "127.0.0.1", 0, limit=_HEADER, backlog=_MAX_CLIENTS)
    try:
        port = server.sockets[0].getsockname()[1]
        yield f"http://127.0.0.1:{port}"
    finally:
        stopping = True
        server.close()
        for task, writer in clients.items():
            writer.transport.abort()
            task.cancel()
        await asyncio.gather(*clients, return_exceptions=True)
        await server.wait_closed()
