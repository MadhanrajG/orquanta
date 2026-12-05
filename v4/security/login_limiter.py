"""
Login brute-force protection.

Client IP: the direct peer address is authoritative. X-Forwarded-For is only
consulted when the direct peer is a trusted proxy (TRUSTED_PROXY_CIDRS, comma
separated CIDRs, default empty = trust nobody). The header is then walked from
the right, skipping trusted hops, so a client-supplied leftmost value can never
choose the rate-limit key.

Limits apply independently per IP and per account (normalised email), so
rotating IPs does not help against one account and rotating accounts does not
help from one IP. Failures only are counted; a success clears the account and
IP buckets. State is per process (bounded); multi-instance deployments should
also rate-limit at the edge.
"""
from __future__ import annotations

import ipaddress
import os
import time
from collections import OrderedDict, deque

SOFT_LIMIT, SOFT_WINDOW = 5, 60.0     # failures / seconds -> 60 s block
HARD_LIMIT, HARD_WINDOW = 10, 300.0   # failures / seconds -> 300 s block
_MAX_KEYS = 50_000


def _parse_cidrs(raw: str):
    nets = []
    for part in (p.strip() for p in raw.split(",")):
        if part:
            nets.append(ipaddress.ip_network(part, strict=False))
    return nets


TRUSTED_PROXIES = _parse_cidrs(os.getenv("TRUSTED_PROXY_CIDRS", ""))


def _is_trusted(addr: str, trusted) -> bool:
    try:
        ip = ipaddress.ip_address(addr)
    except ValueError:
        return False
    return any(ip in net for net in trusted)


def client_ip(peer: str | None, forwarded_for: str | None, trusted=None) -> str:
    trusted = TRUSTED_PROXIES if trusted is None else trusted
    peer = peer or "unknown"
    if not forwarded_for or not _is_trusted(peer, trusted):
        return peer
    hops = [h.strip() for h in forwarded_for.split(",") if h.strip()]
    for hop in reversed(hops):
        try:
            ipaddress.ip_address(hop)
        except ValueError:
            return peer  # malformed chain: fall back to the proxy address
        if not _is_trusted(hop, trusted):
            return hop
    return hops[0] if hops else peer


class LoginLimiter:
    def __init__(self) -> None:
        self._buckets: "OrderedDict[str, deque]" = OrderedDict()

    def _bucket(self, key: str) -> deque:
        b = self._buckets.get(key)
        if b is None:
            b = deque()
            self._buckets[key] = b
            if len(self._buckets) > _MAX_KEYS:
                self._buckets.popitem(last=False)
        return b

    def _retry_after(self, key: str, now: float) -> int:
        b = self._bucket(key)
        while b and b[0] < now - HARD_WINDOW:
            b.popleft()
        if len(b) >= HARD_LIMIT:
            return int(HARD_WINDOW)
        if sum(1 for t in b if t > now - SOFT_WINDOW) >= SOFT_LIMIT:
            return int(SOFT_WINDOW)
        return 0

    @staticmethod
    def _keys(ip: str, email: str) -> tuple[str, str]:
        return f"ip:{ip}", f"acct:{(email or '').strip().lower()}"

    def check(self, ip: str, email: str) -> int:
        """Return 0 if allowed, else seconds the caller should wait."""
        now = time.monotonic()
        return max(self._retry_after(k, now) for k in self._keys(ip, email))

    def record_failure(self, ip: str, email: str) -> None:
        now = time.monotonic()
        for k in self._keys(ip, email):
            self._bucket(k).append(now)

    def record_success(self, ip: str, email: str) -> None:
        for k in self._keys(ip, email):
            self._buckets.pop(k, None)


login_limiter = LoginLimiter()
