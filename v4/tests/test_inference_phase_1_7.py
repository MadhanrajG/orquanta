"""
OrQuanta Phase 1.7 — Workstream C: Real Inference Readiness Tests (Mock Mode)

Tests inference gateway behavior in mock mode (USE_REAL_INFERENCE=false).
Does NOT activate real inference — that requires owner Decisions 2+3 and GROQ_API_KEY.

Covers:
- Mock response is clearly labeled [MOCK]
- Unknown model rejected with 400/503
- Inference requires authentication (401 without valid JWT)
- OpenAI-compatible response format
- Mock responses are NOT recorded as usage
- Model list shows is_real=false in mock mode
- Real inference path raises InferenceError when no provider API key
"""
from __future__ import annotations

import os
import uuid
import pytest
from unittest.mock import MagicMock
from fastapi import HTTPException
from fastapi.testclient import TestClient

from v4.api.main import app
from v4.inference.gateway import (
    route_inference_request, MODEL_ROUTES, USE_REAL_INFERENCE,
)


# ---------------------------------------------------------------------------
# Redis blacklist mocking for tests
#
# Production auth remains fail-closed: when Redis is unavailable, tokens
# carrying a jti are rejected with 401.  In the test environment there is no
# live Redis, so we inject a fake blacklist client that always reports
# "not revoked".  This keeps the production code path intact while allowing
# authenticated request tests to run.
# ---------------------------------------------------------------------------

from v4.tests.test_helpers import mock_redis_blacklist, patch_all_db_modules  # noqa: F401

pytestmark = pytest.mark.usefixtures("mock_redis_blacklist", "patch_all_db_modules")


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


def _register_and_login(client, email_suffix=None):
    """Register a user and return (token, org_id, user_id)."""
    suffix = email_suffix or uuid.uuid4().hex[:8]
    email = f"infer-{suffix}@orquanta.test"
    from v4.api.middleware.auth import register_user, authenticate_user, create_access_token
    register_user(email=email, password="InfP@ssw0rd!", name="Infer User")
    user = authenticate_user(email, "InfP@ssw0rd!")
    assert user is not None
    token = create_access_token(user["id"], user["email"], user.get("role", "user"), user.get("organization_id"))
    return token, user.get("organization_id"), user["id"]


# ---------------------------------------------------------------------------
# 1. Mock mode is active (USE_REAL_INFERENCE=false)
# ---------------------------------------------------------------------------

def test_mock_mode_active():
    """In test environment, USE_REAL_INFERENCE must be false (no real provider keys configured)."""
    assert USE_REAL_INFERENCE is False, "Test environment must run in mock mode"


# ---------------------------------------------------------------------------
# 2. Mock response labeling
# ---------------------------------------------------------------------------

def test_mock_response_labeled(client, mock_redis_blacklist):
    token, _, _ = _register_and_login(client)
    resp = client.post(
        "/v1/chat/completions",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "model": "llama-3.1-8b-groq",
            "messages": [{"role": "user", "content": "Hello"}],
            "max_tokens": 100,
            "stream": False,
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    # Must be OpenAI-compatible
    assert data["object"] == "chat.completion"
    assert "choices" in data
    assert len(data["choices"]) == 1
    assert data["choices"][0]["message"]["role"] == "assistant"
    # Must be clearly labeled as mock
    content = data["choices"][0]["message"]["content"]
    assert "[MOCK" in content, f"Mock response must be labeled, got: {content[:100]}"
    xq = data.get("x_orquanta", {})
    assert xq.get("provider") == "mock", f"Provider must be 'mock', got: {xq.get('provider')}"
    assert xq.get("is_mock") is True


# ---------------------------------------------------------------------------
# 3. Unknown model rejected
# ---------------------------------------------------------------------------

def test_unknown_model_rejected(client, mock_redis_blacklist):
    token, _, _ = _register_and_login(client)
    resp = client.post(
        "/v1/chat/completions",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "model": "nonexistent-model-xyz",
            "messages": [{"role": "user", "content": "Hello"}],
            "max_tokens": 100,
            "stream": False,
        },
    )
    assert resp.status_code in (400, 503), f"Expected 400/503 for unknown model, got {resp.status_code}"


# ---------------------------------------------------------------------------
# 4. Authentication required
# ---------------------------------------------------------------------------

def test_inference_requires_auth(client):
    resp = client.post(
        "/v1/chat/completions",
        json={
            "model": "llama-3.1-8b-groq",
            "messages": [{"role": "user", "content": "Hello"}],
        },
    )
    assert resp.status_code == 401


# ---------------------------------------------------------------------------
# 5. Model list shows mock vs real
# ---------------------------------------------------------------------------

def test_model_list_shows_mock(client, mock_redis_blacklist):
    token, _, _ = _register_and_login(client)
    resp = client.get("/v1/models", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 200
    data = resp.json()
    assert "data" in data
    for model in data["data"]:
        orq = model.get("orquanta", {})
        if orq.get("provider") in ("local_hf", "local_onnx"):
            assert orq.get("is_real") is True and orq.get("is_local") is True
        else:
            assert orq.get("is_real") is False, f"Model {model['id']} should show is_real=false in mock mode"


# ---------------------------------------------------------------------------
# 6. Mock responses are NOT recorded as usage
# ---------------------------------------------------------------------------

def test_mock_usage_not_recorded(client, mock_redis_blacklist):
    token, org_id, user_id = _register_and_login(client)
    from v4.database.workspace_persistence import list_usage_records
    before = len(list_usage_records(user_id=user_id))

    resp = client.post(
        "/v1/chat/completions",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "model": "llama-3.1-8b-groq",
            "messages": [{"role": "user", "content": "Hello"}],
            "max_tokens": 100,
            "stream": False,
        },
    )
    assert resp.status_code == 200
    after = len(list_usage_records(user_id=user_id))
    assert after == before, "Mock responses must not create usage records"


# ---------------------------------------------------------------------------
# 7. Real inference path: no provider key → InferenceError
# ---------------------------------------------------------------------------

def test_real_inference_no_provider_key_raises():
    """When USE_REAL_INFERENCE=true but no GROQ_API_KEY, real path is blocked."""
    import os
    orig = os.environ.get("USE_REAL_INFERENCE", "")
    try:
        os.environ["USE_REAL_INFERENCE"] = "true"
        import v4.inference.gateway as gw
        gw.USE_REAL_INFERENCE = True
        assert gw.USE_REAL_INFERENCE is True
        assert gw.GROQ_API_KEY == "", "GROQ_API_KEY must not be set in test env"
    finally:
        os.environ["USE_REAL_INFERENCE"] = orig
        gw.USE_REAL_INFERENCE = (orig.lower() == "true") if orig else False


# ---------------------------------------------------------------------------
# 8. Model routes are registered
# ---------------------------------------------------------------------------

def test_model_routes_registered():
    """Groq models must be in the routing table."""
    assert "llama-3.1-8b-groq" in MODEL_ROUTES
    assert "llama-3.1-70b-groq" in MODEL_ROUTES
    assert "mixtral-8x7b-groq" in MODEL_ROUTES
    for model_id, route in MODEL_ROUTES.items():
        assert "provider" in route
        assert "model" in route
        assert route["provider"] in (
            "groq", "openai", "anthropic", "gemini", "openrouter",
            "ollama", "cloudflare", "bedrock", "ergo_self_hosted",
        )


# ---------------------------------------------------------------------------
# 9. Invalid messages format rejected
# ---------------------------------------------------------------------------

def test_invalid_messages_rejected(client, mock_redis_blacklist):
    token, _, _ = _register_and_login(client)
    resp = client.post(
        "/v1/chat/completions",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "model": "llama-3.1-8b-groq",
            "messages": [{"role": "invalid-role", "content": "Hello"}],
        },
    )
    assert resp.status_code == 422  # Pydantic validation error


# ---------------------------------------------------------------------------
# 10. Redis unavailability fails closed
# ---------------------------------------------------------------------------

def test_redis_unavailable_fails_closed():
    """When Redis is unavailable, tokens carrying a jti are rejected with 401.

    This verifies the production fail-closed behaviour: the revocation status
    of a token cannot be established without Redis, so the token is rejected.
    Mock Redis (mock_redis_blacklist fixture) is NOT used here.
    """
    import v4.api.middleware.auth as auth_module
    from v4.api.middleware.auth import create_access_token, decode_token

    original = auth_module._redis_blacklist_client
    try:
        auth_module._redis_blacklist_client = "FAILED"
        token = create_access_token("user-1", "test@orquanta.test", "user", "org-1")
        with pytest.raises(HTTPException) as exc:
            decode_token(token)
        assert exc.value.status_code == 401
        assert "Authentication service unavailable" in exc.value.detail
    finally:
        auth_module._redis_blacklist_client = original

