"""
SSRF guard regression tests (v4/security/safe_http.py + InputValidator.validate_url).

Every "blocked" case asserts rejection, so these tests fail if a prohibited
destination is ever accepted. DNS is simulated with a fake resolver; HTTP with
httpx.MockTransport -- no network access.
"""
from __future__ import annotations

import asyncio
import socket

import httpx
import pytest

from v4.security.input_validator import InputValidator
from v4.tests.test_helpers import patch_all_db_modules  # noqa: F401
from v4.security.safe_http import UnsafeDestination, check_url_static, resolve_public, safe_request

BLOCKED_LITERALS = [
    "http://127.0.0.1/", "http://127.255.1.1:8080/", "http://0.0.0.0/",
    "http://10.1.2.3/", "http://172.16.0.1/", "http://192.168.1.1/",
    "http://169.254.169.254/latest/meta-data/", "http://100.64.0.1/", "http://100.100.100.200/",
    "http://198.18.0.1/", "http://224.0.0.1/", "http://255.255.255.255/",
    "http://[::1]/", "http://[::]/", "http://[fc00::1]/", "http://[fd12:3456::1]/", "http://[fe80::1]/",
    "http://[::ffff:127.0.0.1]/", "http://[::ffff:169.254.169.254]/",
    "http://[64:ff9b::a9fe:a9fe]/",        # NAT64 -> 169.254.169.254
    "http://[2002:7f00:1::]/",              # 6to4 -> 127.0.0.1
    "http://[fe80::1%25eth0]/",             # zone identifier
    "http://2130706433/", "http://0x7f000001/", "http://0177.0.0.1/", "http://127.1/",
    "http://localhost/", "http://LOCALHOST./", "http://api.localhost/",
    "http://metadata.google.internal./", "http://metadata/",
]

BAD_SYNTAX = [
    "file:///etc/passwd", "gopher://example.com/", "ftp://example.com/", "javascript:alert(1)",
    "http://user:pass@example.com/", "http://example.com@127.0.0.1/", "http:///nohost",
    "http://example.com:99999/", "example.com/no-scheme",
]


@pytest.mark.parametrize("url", BLOCKED_LITERALS + BAD_SYNTAX)
def test_static_check_blocks(url):
    with pytest.raises(UnsafeDestination):
        check_url_static(url)


@pytest.mark.parametrize("url", BLOCKED_LITERALS + BAD_SYNTAX)
def test_input_validator_blocks(url):
    assert not InputValidator.validate_url(url).is_safe, url


@pytest.mark.parametrize("url", [
    "https://hooks.example.com/path?q=1", "http://93.184.215.14/", "https://[2606:4700:4700::1111]/",
])
def test_public_destinations_allowed_statically(url):
    check_url_static(url)
    assert InputValidator.validate_url(url).is_safe


def _resolver(mapping):
    def fake(host, port, proto=0, **_):
        if host not in mapping:
            raise socket.gaierror("nxdomain")
        return [(socket.AF_INET6 if ":" in ip else socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port))
                for ip in mapping[host]]
    return fake


def test_dns_name_resolving_to_private_address_blocked():
    with pytest.raises(UnsafeDestination):
        resolve_public("https://internal.example.com/", _resolver({"internal.example.com": ["10.0.0.7"]}))


def test_any_private_address_in_answer_set_blocks():
    r = _resolver({"mixed.example.com": ["93.184.215.14", "127.0.0.1"]})
    with pytest.raises(UnsafeDestination):
        resolve_public("https://mixed.example.com/", r)


def test_unresolvable_host_blocked():
    with pytest.raises(UnsafeDestination):
        resolve_public("https://nope.example.com/", _resolver({}))


def test_connection_is_pinned_to_validated_ip_dns_rebinding():
    """A second DNS answer (rebinding to 127.0.0.1) can never be used: the request
    is sent to the IP validated in the first lookup, with the original Host."""
    answers = iter([["93.184.215.14"], ["127.0.0.1"]])

    def rebinding(host, port, proto=0, **_):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port)) for ip in next(answers)]

    seen = []

    def handler(request: httpx.Request):
        seen.append((request.url.host, request.headers["host"]))
        return httpx.Response(200, text="ok")

    resp = asyncio.run(safe_request("POST", "http://rebind.example.com/hook", content=b"{}",
                                    resolver=rebinding, transport=httpx.MockTransport(handler)))
    assert resp.status_code == 200
    assert seen == [("93.184.215.14", "rebind.example.com")]


def test_redirect_to_blocked_destination_is_rejected():
    r = _resolver({"public.example.com": ["93.184.215.14"], "evil.example.com": ["169.254.169.254"]})

    def handler(request: httpx.Request):
        return httpx.Response(302, headers={"location": "http://evil.example.com/latest/meta-data/"})

    with pytest.raises(UnsafeDestination):
        asyncio.run(safe_request("GET", "http://public.example.com/", resolver=r, max_redirects=3,
                                 transport=httpx.MockTransport(handler)))


def test_redirects_not_followed_by_default():
    r = _resolver({"public.example.com": ["93.184.215.14"]})

    def handler(request: httpx.Request):
        return httpx.Response(301, headers={"location": "http://public.example.com/other"})

    with pytest.raises(UnsafeDestination):
        asyncio.run(safe_request("POST", "http://public.example.com/", resolver=r,
                                 transport=httpx.MockTransport(handler)))


def test_safe_redirect_to_public_host_followed_and_revalidated():
    r = _resolver({"a.example.com": ["93.184.215.14"], "b.example.com": ["93.184.215.15"]})
    hosts = []

    def handler(request: httpx.Request):
        hosts.append(request.url.host)
        if request.url.host == "93.184.215.14":
            return httpx.Response(302, headers={"location": "http://b.example.com/final"})
        return httpx.Response(200)

    resp = asyncio.run(safe_request("GET", "http://a.example.com/", resolver=r, max_redirects=2,
                                    transport=httpx.MockTransport(handler)))
    assert resp.status_code == 200 and hosts == ["93.184.215.14", "93.184.215.15"]


@pytest.mark.usefixtures("patch_all_db_modules")
def test_webhook_registration_rejects_internal_targets():
    from fastapi.testclient import TestClient
    from v4.api.main import app
    from v4.api.middleware.auth import authenticate_user, create_access_token, register_user
    email = "ssrf-wh@orquanta.test"
    try:
        register_user(email=email, password="SsrfP@ssw0rd!", name="S")
    except Exception:
        pass
    u = authenticate_user(email, "SsrfP@ssw0rd!")
    h = {"Authorization": "Bearer " + create_access_token(u["id"], u["email"], "user", u.get("organization_id"))}
    with TestClient(app) as c:
        for url in ("http://127.0.0.1:8000/admin", "http://169.254.169.254/", "http://localhost/"):
            r = c.post("/api/v1/webhooks", headers=h, json={"url": url})
            assert r.status_code == 400, (url, r.status_code)
