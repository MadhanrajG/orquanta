"""Tests for enterprise OIDC SSO router (fail-closed behaviour + PKCE store)."""
import asyncio
import importlib


def _reload_oidc(monkeypatch, issuer="", cid="", secret=""):
    monkeypatch.setenv("OIDC_ISSUER", issuer)
    monkeypatch.setenv("OIDC_CLIENT_ID", cid)
    monkeypatch.setenv("OIDC_CLIENT_SECRET", secret)
    monkeypatch.setenv("APP_URL", "https://orquanta.com")
    import v4.api.routers.oidc_sso as mod
    return importlib.reload(mod)


def test_oidc_login_fails_closed_when_unconfigured(monkeypatch):
    mod = _reload_oidc(monkeypatch)
    resp = asyncio.run(mod.oidc_login())
    assert resp.status_code == 302
    assert "error=oidc_not_configured" in resp.headers["location"]


def test_oidc_configured_flag(monkeypatch):
    mod = _reload_oidc(monkeypatch)
    assert mod._configured() is False
    mod = _reload_oidc(monkeypatch, issuer="https://idp.example.com", cid="abc", secret="xyz")
    assert mod._configured() is True


def test_pkce_store_roundtrip_single_use(monkeypatch):
    mod = _reload_oidc(monkeypatch)
    mod._pkce_store("nonce-1", "verifier-1")
    assert mod._pkce_pop("nonce-1") == "verifier-1"
    assert mod._pkce_pop("nonce-1") is None  # single use


def test_oidc_callback_rejects_bad_state(monkeypatch):
    import types
    mod = _reload_oidc(monkeypatch)
    req = types.SimpleNamespace(cookies={})
    resp = asyncio.run(mod.oidc_callback(req, code="x", state="garbage", error=""))
    assert resp.status_code == 302
    assert "error=invalid_state" in resp.headers["location"]