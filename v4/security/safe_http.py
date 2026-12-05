"""
SSRF-safe outbound HTTP for user-controlled destinations (webhooks, notifier URLs).

Enforced at the network boundary, not by string matching:
  * scheme must be http/https; user-info and malformed authorities are rejected
  * the hostname is resolved and EVERY resolved address must be publicly
    routable (ipaddress.is_global), including IPv4 embedded in IPv6
    (IPv4-mapped, NAT64 64:ff9b::/96, 6to4 2002::/16, Teredo)
  * non-standard numeric IPv4 forms (2130706433, 0x7f000001, 0177.0.0.1,
    127.1) are normalised by the resolver and then checked like any other IP
  * the connection is pinned to the validated IP (Host header / TLS SNI keep
    the original name), so a DNS-rebinding second lookup cannot redirect it
  * redirects are not followed automatically; each hop is re-validated
"""
from __future__ import annotations

import asyncio
import ipaddress
import socket
from urllib.parse import urljoin, urlsplit, urlunsplit

import httpx

ALLOWED_SCHEMES = {"http", "https"}
BLOCKED_HOSTNAMES = {"localhost", "metadata.google.internal", "metadata", "instance-data"}
_NAT64 = ipaddress.ip_network("64:ff9b::/96")


class UnsafeDestination(ValueError):
    """Raised when a URL resolves to a destination that must not be contacted."""


def _embedded_ipv4(ip: ipaddress.IPv6Address):
    if ip.ipv4_mapped:
        return ip.ipv4_mapped
    if ip.sixtofour:
        return ip.sixtofour
    if ip.teredo:
        return ip.teredo[1]
    if ip in _NAT64:
        return ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
    return None


def is_public_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.scope_id:
            return False
        inner = _embedded_ipv4(ip)
        if inner is not None and not is_public_ip(inner):
            return False
    return ip.is_global and not ip.is_multicast


def _split(url: str):
    parts = urlsplit(url.strip())
    scheme = parts.scheme.lower()
    if scheme not in ALLOWED_SCHEMES:
        raise UnsafeDestination(f"scheme '{scheme or '(none)'}' is not allowed")
    if parts.username is not None or parts.password is not None or "@" in parts.netloc:
        raise UnsafeDestination("credentials in URL are not allowed")
    try:
        host = parts.hostname
        port = parts.port or (443 if scheme == "https" else 80)
    except ValueError as exc:
        raise UnsafeDestination(f"malformed URL authority: {exc}") from exc
    if not host:
        raise UnsafeDestination("URL has no host")
    host = host.rstrip(".").lower()
    if "%" in host:
        raise UnsafeDestination("IPv6 zone identifiers are not allowed")
    if host in BLOCKED_HOSTNAMES or host.endswith(".localhost") or host.endswith(".internal"):
        raise UnsafeDestination(f"host '{host}' is not allowed")
    return parts, scheme, host, port


def check_url_static(url: str) -> None:
    """Syntax-level checks plus IP-literal checks (no DNS). Raises UnsafeDestination."""
    _, _, host, _ = _split(url)
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        try:  # legacy numeric IPv4 forms accepted by inet_aton / resolvers
            ip = ipaddress.IPv4Address(socket.inet_aton(host))
        except OSError:
            return
    if not is_public_ip(ip):
        raise UnsafeDestination(f"destination {ip} is not publicly routable")


def resolve_public(url: str, resolver=socket.getaddrinfo):
    """Validate ``url`` and return (parts, scheme, host, port, pinned_ip)."""
    parts, scheme, host, port = _split(url)
    check_url_static(url)
    try:
        infos = resolver(host, port, proto=socket.IPPROTO_TCP)
    except (socket.gaierror, UnicodeError) as exc:
        raise UnsafeDestination(f"cannot resolve '{host}'") from exc
    addrs = []
    for info in infos:
        ip = ipaddress.ip_address(info[4][0].split("%")[0])
        if not is_public_ip(ip):
            raise UnsafeDestination(f"'{host}' resolves to non-public address {ip}")
        addrs.append(ip)
    if not addrs:
        raise UnsafeDestination(f"'{host}' has no addresses")
    return parts, scheme, host, port, addrs[0]


async def safe_request(
    method: str,
    url: str,
    *,
    content: bytes | str | None = None,
    json=None,
    headers: dict | None = None,
    timeout: float = 15.0,
    max_redirects: int = 0,
    resolver=socket.getaddrinfo,
    transport: httpx.AsyncBaseTransport | None = None,
) -> httpx.Response:
    """Perform an HTTP request only to validated public destinations."""
    current = url
    for _ in range(max_redirects + 1):
        parts, scheme, host, port, ip = await asyncio.to_thread(resolve_public, current, resolver)
        ip_host = f"[{ip}]" if ip.version == 6 else str(ip)
        default_port = 443 if scheme == "https" else 80
        netloc = ip_host if port == default_port else f"{ip_host}:{port}"
        pinned = urlunsplit((scheme, netloc, parts.path or "/", parts.query, ""))
        req_headers = dict(headers or {})
        req_headers["Host"] = host if port == default_port else f"{host}:{port}"
        extensions = {"sni_hostname": host} if scheme == "https" else {}
        async with httpx.AsyncClient(timeout=timeout, follow_redirects=False, transport=transport) as client:
            resp = await client.request(
                method, pinned, content=content, json=json, headers=req_headers, extensions=extensions
            )
        if resp.is_redirect and "location" in resp.headers:
            current = urljoin(current, resp.headers["location"])
            continue
        return resp
    raise UnsafeDestination("too many redirects")
