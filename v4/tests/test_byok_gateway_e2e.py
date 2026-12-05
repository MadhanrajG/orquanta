"""
End-to-end BYOK -> inference gateway contract (mocked provider, no paid calls).

Covers: credential creation via the public API, JWT and user-API-key callers
resolving their *own* organisation-scoped credential, cross-org isolation,
no silent platform fallback on BYOK failure, platform fallback switch,
usage accounting, and that secrets never appear in responses.
"""
from __future__ import annotations

import uuid
from unittest.mock import patch

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from v4.api.main import app
from v4.api.middleware.auth import authenticate_user, create_access_token, register_user
from v4.inference import byok_encryption, gateway as gw
from v4.inference.adapters import ChatCompletionResult, TokenUsage
from v4.inference.groq_adapter import GroqAdapter
from v4.tests.test_helpers import patch_all_db_modules  # noqa: F401

pytestmark = pytest.mark.usefixtures("patch_all_db_modules")

MODEL = "llama-3.1-8b-groq"


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture
def real_gateway(monkeypatch):
    """Real gateway path with a captured, mocked Groq provider call."""
    monkeypatch.setenv("ORQUANTA_ENCRYPTION_KEY", Fernet.generate_key().decode())
    monkeypatch.setattr(byok_encryption, "_encryption", None)
    monkeypatch.setattr(byok_encryption, "_encryption_error", None)
    monkeypatch.setattr(gw, "USE_REAL_INFERENCE", True)
    monkeypatch.setattr(gw, "ALLOW_PLATFORM_CREDENTIALS", False)
    seen: list[str] = []

    async def fake_chat(self, request, credentials):
        seen.append(credentials.secret)
        return ChatCompletionResult(
            provider="groq", model=request.model, content="grounded answer",
            finish_reason="stop", usage=TokenUsage(10, 5, 15), latency_ms=12,
        )

    with patch.object(GroqAdapter, "chat_completion", fake_chat):
        yield seen


def _user():
    email = f"byok-{uuid.uuid4().hex[:10]}@orquanta.test"
    register_user(email=email, password="ByokP@ssw0rd!", name="BYOK User")
    u = authenticate_user(email, "ByokP@ssw0rd!")
    token = create_access_token(u["id"], u["email"], u.get("role", "user"), u.get("organization_id"))
    return u, {"Authorization": f"Bearer {token}"}


def _add_key(client, headers, secret, provider="groq"):
    r = client.post("/api/v1/byok/credentials", headers=headers, json={
        "provider_id": provider, "credential_name": "k", "plaintext_credential": secret,
    })
    assert r.status_code == 201, r.text
    assert secret not in r.text
    return r.json()


def _chat(client, headers):
    return client.post("/v1/chat/completions", headers=headers, json={
        "model": MODEL, "messages": [{"role": "user", "content": "hi"}],
    })


def test_jwt_user_inference_uses_own_byok_credential(client, real_gateway):
    _, h = _user()
    secret = "gsk_test_" + uuid.uuid4().hex
    _add_key(client, h, secret)
    r = _chat(client, h)
    assert r.status_code == 200, r.text
    assert real_gateway == [secret]
    assert r.json()["x_orquanta"]["credential_source"] == "byok"
    assert secret not in r.text


def test_cross_org_users_never_share_credentials(client, real_gateway):
    _, ha = _user()
    _, hb = _user()
    sa, sb = "gsk_a_" + uuid.uuid4().hex, "gsk_b_" + uuid.uuid4().hex
    _add_key(client, ha, sa)
    _add_key(client, hb, sb)
    assert _chat(client, ha).status_code == 200
    assert _chat(client, hb).status_code == 200
    assert real_gateway == [sa, sb]


def test_newest_credential_is_selected_deterministically(client, real_gateway):
    _, h = _user()
    _add_key(client, h, "gsk_old_" + uuid.uuid4().hex)
    newest = "gsk_new_" + uuid.uuid4().hex
    _add_key(client, h, newest)
    assert _chat(client, h).status_code == 200
    assert real_gateway[-1] == newest


def test_no_byok_and_platform_disabled_fails_clearly(client, real_gateway):
    _, h = _user()
    r = _chat(client, h)
    assert r.status_code == 503
    assert "credential" in r.json()["detail"].lower()
    assert real_gateway == []


def test_byok_lookup_failure_does_not_fall_back_to_platform(client, real_gateway, monkeypatch):
    monkeypatch.setattr(gw, "ALLOW_PLATFORM_CREDENTIALS", True)
    _, h = _user()
    from v4.inference import byok_manager

    def boom(*a, **k):
        raise RuntimeError("db down")

    monkeypatch.setattr(byok_manager.BYOKCredentialManager, "list_credentials", boom)
    r = _chat(client, h)
    assert r.status_code == 503
    assert real_gateway == []


def test_undecryptable_credential_is_an_error_not_a_fallback(client, real_gateway, monkeypatch):
    monkeypatch.setattr(gw, "ALLOW_PLATFORM_CREDENTIALS", True)
    _, h = _user()
    _add_key(client, h, "gsk_" + uuid.uuid4().hex)
    # Rotate the master key without re-encrypting: stored value no longer decrypts.
    monkeypatch.setenv("ORQUANTA_ENCRYPTION_KEY", Fernet.generate_key().decode())
    monkeypatch.setattr(byok_encryption, "_encryption", None)
    r = _chat(client, h)
    assert r.status_code == 503
    assert real_gateway == []


def test_user_api_key_authenticates_inference_with_byok(client, real_gateway):
    _, h = _user()
    secret = "gsk_k_" + uuid.uuid4().hex
    _add_key(client, h, secret)
    created = client.post("/api/v1/api-keys", headers=h, json={"name": "ci", "scopes": ["write"]})
    assert created.status_code == 201, created.text
    key_headers = {"Authorization": f"Bearer {created.json()['key']}"}
    r = _chat(client, key_headers)
    assert r.status_code == 200, r.text
    assert real_gateway == [secret]


def test_read_only_api_key_cannot_call_inference(client, real_gateway):
    _, h = _user()
    created = client.post("/api/v1/api-keys", headers=h, json={"name": "ro", "scopes": ["read"]})
    key_headers = {"Authorization": f"Bearer {created.json()['key']}"}
    assert _chat(client, key_headers).status_code == 403
    assert client.get("/api/v1/byok/credentials", headers=key_headers).status_code == 200


def test_usage_recorded_for_authenticated_identity(client, real_gateway):
    u, h = _user()
    _add_key(client, h, "gsk_u_" + uuid.uuid4().hex)
    assert _chat(client, h).status_code == 200
    summary = client.get("/api/v1/usage", headers=h)
    assert summary.status_code == 200, summary.text
    rows = summary.json()
    assert any(r.get("total_tokens") == 15 and r.get("provider") == "groq" for r in rows)


def test_platform_budget_exhaustion_blocks_platform_credentials(client, monkeypatch):
    monkeypatch.setattr(gw, "USE_REAL_INFERENCE", True)
    monkeypatch.setattr(gw, "ALLOW_PLATFORM_CREDENTIALS", True)
    monkeypatch.setattr(gw, "PLATFORM_ORG_BUDGET_USD", 0.0)
    _, h = _user()
    r = _chat(client, h)
    assert r.status_code == 503
    assert "budget" in r.json()["detail"].lower()
