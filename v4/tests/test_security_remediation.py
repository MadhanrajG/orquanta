"""
Regression tests for the staging-remediation security fixes.

JWT contract, Redis fail-closed recovery, logout revocation, login rate
limiting (spoofed X-Forwarded-For), OAuth browser-bound state + one-time
handoff, API-key lifecycle (disabled user, expiry, scopes), WebSocket token
contract + tenant-scoped broadcast, single-use password reset.
"""
from __future__ import annotations

import asyncio
import time
import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

import jwt
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

import v4.api.middleware.auth as auth
from v4.api.main import app
from v4.tests.test_helpers import patch_all_db_modules, tamper_jwt_signature  # noqa: F401

pytestmark = pytest.mark.usefixtures("patch_all_db_modules")


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


def _claims(**over):
    now = datetime.now(timezone.utc)
    c = {"sub": "user-1", "email": "u@x.test", "role": "user", "iss": auth.JWT_ISSUER,
         "aud": auth.JWT_AUDIENCE, "jti": uuid.uuid4().hex, "iat": now,
         "exp": now + timedelta(minutes=5), "type": "access", "ver": "2"}
    c.update(over)
    return {k: v for k, v in c.items() if v is not None}


def _sign(claims, key=None, alg="HS256"):
    return jwt.encode(claims, key or auth.JWT_SECRET, algorithm=alg)


def _user(email=None, password="RemedP@ssw0rd!"):
    email = email or f"rem-{uuid.uuid4().hex[:10]}@orquanta.test"
    auth.register_user(email=email, password=password, name="Rem")
    return auth.authenticate_user(email, password)


def _bearer(u):
    t = auth.create_access_token(u["id"], u["email"], u.get("role", "user"), u.get("organization_id"))
    return {"Authorization": f"Bearer {t}"}


# ── JWT contract ────────────────────────────────────────────────────────────

def test_valid_token_accepted():
    assert auth.decode_token(_sign(_claims()))["sub"] == "user-1"


def test_bit_flipped_signature_rejected_every_time():
    for _ in range(200):  # the old last-character mutation failed ~6% of runs
        with pytest.raises(HTTPException):
            auth.decode_token(tamper_jwt_signature(_sign(_claims()), byte_index=0))


@pytest.mark.parametrize("token", [
    "", "not-a-jwt", "a.b", "a.b.c", "....",
])
def test_malformed_tokens_rejected(token):
    with pytest.raises(HTTPException):
        auth.decode_token(token)


def test_alg_none_and_wrong_key_rejected():
    unsigned = jwt.encode(_claims(), key=None, algorithm="none")
    for tok in (unsigned, _sign(_claims(), key="x" * 40)):
        with pytest.raises(HTTPException):
            auth.decode_token(tok)


def test_expired_and_not_yet_valid_rejected():
    past = datetime.now(timezone.utc) - timedelta(hours=1)
    with pytest.raises(HTTPException) as e:
        auth.decode_token(_sign(_claims(exp=past)))
    assert "expired" in e.value.detail.lower()
    future = datetime.now(timezone.utc) + timedelta(hours=1)
    with pytest.raises(HTTPException):
        auth.decode_token(_sign(_claims(nbf=future)))


@pytest.mark.parametrize("override", [
    {"type": "reset"}, {"type": "refresh"}, {"type": None},
    {"ver": None}, {"ver": "1"},
    {"jti": None}, {"sub": None}, {"iat": None},
    {"iss": "someone-else"}, {"aud": "another-api"}, {"aud": None},
])
def test_token_contract_violations_rejected(override):
    with pytest.raises(HTTPException):
        auth.decode_token(_sign(_claims(**override)))


def test_legacy_token_without_version_rejected():
    legacy = _sign({"sub": "user-1", "exp": datetime.now(timezone.utc) + timedelta(hours=1)})
    with pytest.raises(HTTPException):
        auth.decode_token(legacy)


# ── Redis revocation: fail closed, but recover without restart ──────────────

def test_redis_failure_fails_closed_then_recovers(monkeypatch):
    import redis
    monkeypatch.setattr(auth, "_redis_blacklist_client", "FAILED")
    monkeypatch.setattr(auth, "_redis_blacklist_failed_at", time.monotonic())
    calls = []
    monkeypatch.setattr(redis, "from_url", lambda *a, **k: calls.append(1) or MagicMock(get=MagicMock(return_value=None)))
    with pytest.raises(HTTPException) as e:
        auth.decode_token(_sign(_claims()))
    assert e.value.status_code == 401 and calls == []        # within retry window: no reconnect storm
    monkeypatch.setattr(auth, "_redis_blacklist_failed_at", time.monotonic() - auth._REDIS_RETRY_SECONDS - 1)
    assert auth.decode_token(_sign(_claims()))["sub"] == "user-1"   # recovered
    assert calls == [1]


def test_redis_still_down_after_window_stays_closed(monkeypatch):
    import redis
    monkeypatch.setattr(auth, "_redis_blacklist_client", "FAILED")
    monkeypatch.setattr(auth, "_redis_blacklist_failed_at", time.monotonic() - 999)

    def down(*a, **k):
        raise ConnectionError("down")

    monkeypatch.setattr(redis, "from_url", down)
    with pytest.raises(HTTPException):
        auth.decode_token(_sign(_claims()))
    assert auth._redis_blacklist_client == "FAILED"


def test_logout_revokes_token(client, monkeypatch):
    store = {}
    fake = MagicMock()
    fake.get.side_effect = store.get
    fake.setex.side_effect = lambda k, ttl, v: store.__setitem__(k, v)
    monkeypatch.setattr(auth, "_redis_blacklist_client", fake)
    h = _bearer(_user())
    assert client.get("/api/v1/projects", headers=h).status_code == 200
    assert client.post("/auth/logout", headers=h).status_code == 200
    assert client.get("/api/v1/projects", headers=h).status_code == 401


def test_logout_reports_failure_when_revocation_store_down(client, monkeypatch):
    fake = MagicMock()
    fake.get.return_value = None
    fake.setex.side_effect = ConnectionError("down")
    monkeypatch.setattr(auth, "_redis_blacklist_client", fake)
    assert client.post("/auth/logout", headers=_bearer(_user())).status_code == 503


# ── Login rate limiting ─────────────────────────────────────────────────────

def test_client_ip_ignores_forwarded_for_from_untrusted_peer():
    from v4.security.login_limiter import client_ip
    assert client_ip("203.0.113.9", "1.2.3.4", trusted=[]) == "203.0.113.9"


def test_client_ip_walks_trusted_proxy_chain_from_the_right():
    import ipaddress
    from v4.security.login_limiter import client_ip
    trusted = [ipaddress.ip_network("10.0.0.0/8")]
    # attacker-supplied leftmost value must not win
    assert client_ip("10.0.0.5", "6.6.6.6, 198.51.100.7, 10.0.0.9", trusted=trusted) == "198.51.100.7"
    assert client_ip("10.0.0.5", "garbage", trusted=trusted) == "10.0.0.5"


def test_account_limit_holds_across_ips_and_ip_limit_across_accounts():
    from v4.security.login_limiter import LoginLimiter, SOFT_LIMIT
    lim = LoginLimiter()
    for i in range(SOFT_LIMIT):
        lim.record_failure(f"198.51.100.{i}", "victim@x.test")
    assert lim.check("198.51.100.250", "victim@x.test") > 0
    lim2 = LoginLimiter()
    for i in range(SOFT_LIMIT):
        lim2.record_failure("198.51.100.1", f"user{i}@x.test")
    assert lim2.check("198.51.100.1", "fresh@x.test") > 0


def test_spoofed_forwarded_for_cannot_bypass_login_limit(client, monkeypatch):
    from v4.security import login_limiter as ll
    monkeypatch.setattr(ll, "login_limiter", ll.LoginLimiter())
    email = f"rl-{uuid.uuid4().hex[:8]}@orquanta.test"
    codes = []
    for i in range(8):
        r = client.post("/auth/login", json={"email": email, "password": "wrong-password"},
                        headers={"X-Forwarded-For": f"203.0.113.{i}"})
        codes.append(r.status_code)
    assert 429 in codes, codes
    assert "Retry-After" in r.headers


# ── OAuth: browser-bound single-use state, JWT never in URL ────────────────

def test_oauth_state_requires_matching_cookie_and_is_single_use():
    from v4.api.routers import oauth
    nonce = "n-" + uuid.uuid4().hex
    state = oauth._make_state("google", nonce)
    assert not oauth._verify_state(state, "google", None)          # login CSRF: no cookie
    assert not oauth._verify_state(state, "google", "other")       # foreign browser
    assert not oauth._verify_state(state, "github", nonce)         # wrong provider
    assert oauth._verify_state(state, "google", nonce)
    assert not oauth._verify_state(state, "google", nonce)         # replay


def test_oauth_handoff_keeps_jwt_out_of_url_and_is_single_use(client):
    from v4.api.routers import oauth
    resp = oauth._success_redirect("header.payload.signature")
    location = resp.headers["location"]
    assert "header.payload.signature" not in location and "oauth_code=" in location
    code = location.split("oauth_code=")[1]
    binding = [c for c in resp.headers.getlist("set-cookie") if c.startswith("oq_oauth_handoff=")][0]
    binding_value = binding.split(";")[0].split("=", 1)[1]
    # Without the binding cookie a code is useless -- and it is burned on use.
    other = oauth._success_redirect("x.y.z").headers["location"].split("oauth_code=")[1]
    assert client.post("/auth/oauth/exchange", json={"code": other}).status_code == 400
    client.cookies.set("oq_oauth_handoff", binding_value, path="/auth")
    r = client.post("/auth/oauth/exchange", json={"code": code})
    assert r.status_code == 200 and r.json()["access_token"] == "header.payload.signature"
    assert client.post("/auth/oauth/exchange", json={"code": code}).status_code == 400   # replay


# ── API keys ────────────────────────────────────────────────────────────────

def _api_key(client, headers, scopes):
    r = client.post("/api/v1/api-keys", headers=headers, json={"name": "t", "scopes": scopes})
    assert r.status_code == 201, r.text
    return r.json()


def _set_db(sql, params):
    conn = auth._get_db()
    conn.execute(sql, params)
    conn.commit()
    conn.close()


def test_disabled_user_api_key_rejected(client):
    u = _user()
    key = _api_key(client, _bearer(u), ["read"])["key"]
    kh = {"Authorization": f"Bearer {key}"}
    assert client.get("/api/v1/projects", headers=kh).status_code == 200
    _set_db("UPDATE users SET is_active = 0 WHERE id = ?", (u["id"],))
    assert client.get("/api/v1/projects", headers=kh).status_code == 401


def test_expired_api_key_rejected(client):
    u = _user()
    created = _api_key(client, _bearer(u), ["read"])
    _set_db("UPDATE api_keys SET expires_at = ? WHERE id = ?",
            ((datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat(), created["id"]))
    assert client.get("/api/v1/projects", headers={"Authorization": f"Bearer {created['key']}"}).status_code == 401


def test_read_scope_cannot_write(client):
    u = _user()
    kh = {"Authorization": f"Bearer {_api_key(client, _bearer(u), ['read'])['key']}"}
    assert client.get("/api/v1/projects", headers=kh).status_code == 200
    assert client.post("/api/v1/projects", headers=kh, json={"name": "p"}).status_code == 403


# ── WebSocket ───────────────────────────────────────────────────────────────

def test_ws_rejects_non_access_tokens_and_unknown_users():
    from v4.api.websocket.agent_stream import _verify_ws_token
    u = _user()
    reset_like = _sign(_claims(sub=u["id"], type="reset"))
    assert _verify_ws_token(reset_like) is None
    assert _verify_ws_token(_sign(_claims(sub="no-such-user"))) is None
    ok = _verify_ws_token(_bearer(u)["Authorization"].split()[1])
    assert ok and ok["org_id"] == u["organization_id"]


def test_ws_job_events_only_reach_owning_org():
    from v4.api.websocket.agent_stream import ConnectionManager

    class FakeWS:
        def __init__(self):
            self.sent = []

        async def accept(self):
            pass

        async def send_text(self, data):
            self.sent.append(data)

    async def run():
        m = ConnectionManager()
        a, b = FakeWS(), FakeWS()
        await m.connect(a, org_id="org-a")
        await m.connect(b, org_id="org-b")
        await m.broadcast({"type": "job_event", "organization_id": "org-a", "log": "secret"})
        await m.broadcast({"type": "agent_status"})
        return a.sent, b.sent

    a_sent, b_sent = asyncio.run(run())
    assert len(a_sent) == 2 and len(b_sent) == 1 and "secret" not in b_sent[0]


# ── Password reset ──────────────────────────────────────────────────────────

def _reset_token(client, email):
    from v4.api import main
    captured = {}
    orig = jwt.encode

    def spy(payload, *a, **k):
        tok = orig(payload, *a, **k)
        if payload.get("type") == "reset":
            captured["t"] = tok
        return tok

    import unittest.mock as um
    with um.patch.object(jwt, "encode", spy):
        assert client.post("/auth/forgot-password", json={"email": email}).status_code == 200
    return captured["t"]


def test_password_reset_is_single_use_and_not_an_access_token(client):
    u = _user()
    token = _reset_token(client, u["email"])
    with pytest.raises(HTTPException):
        auth.decode_token(token)
    r1 = client.post("/auth/reset-password", json={"token": token, "new_password": "NewP@ssw0rd-1"})
    assert r1.status_code == 200, r1.text
    r2 = client.post("/auth/reset-password", json={"token": token, "new_password": "NewP@ssw0rd-2"})
    assert r2.status_code == 400
    assert auth.authenticate_user(u["email"], "NewP@ssw0rd-1")


def test_login_expires_in_matches_token_lifetime(client):
    email = f"exp-{uuid.uuid4().hex[:8]}@orquanta.test"
    auth.register_user(email=email, password="ExpP@ssw0rd!", name="E")
    r = client.post("/auth/login", json={"email": email, "password": "ExpP@ssw0rd!"})
    assert r.status_code == 200
    assert r.json()["expires_in"] == auth.JWT_ACCESS_EXPIRE_MINUTES * 60


# ── Production configuration fail-fast ──────────────────────────────────────

def test_production_config_fails_fast_and_never_echoes_values():
    from cryptography.fernet import Fernet
    from v4.startup_validator import require_production_config
    secret_db = "postgresql://u:very-secret-pw@db.internal:5432/x"
    bad = require_production_config({"DATABASE_URL": "sqlite:///x.db", "JWT_SECRET_KEY": "short",
                                      "CORS_ORIGINS": "*"})
    assert len(bad) == 5
    good = {"DATABASE_URL": secret_db, "REDIS_URL": "redis://r:6379/0",
            "JWT_SECRET_KEY": "k" * 48, "ORQUANTA_ENCRYPTION_KEY": Fernet.generate_key().decode(),
            "CORS_ORIGINS": "https://orquanta.com"}
    assert require_production_config(good) == []
    leaky = require_production_config({**good, "ORQUANTA_ENCRYPTION_KEY": "not-a-key"})
    assert leaky and all("very-secret-pw" not in p and "not-a-key" not in p for p in leaky)
