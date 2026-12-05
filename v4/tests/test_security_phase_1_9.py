"""
OrQuanta Phase 1.9 — Security and Tenant Isolation Regression Tests

Tests:
- Cross-tenant project access (404)
- Cross-tenant conversation access (404)
- Cross-tenant message access (404)
- Cross-tenant usage access (isolation)
- JWT expiry rejection
- Invalid JWT signature rejection
- Missing authentication on all protected endpoints
- API key validation (sk-orq- prefix)
- Inactive user rejection
- Error message leakage (no secrets in errors)
"""
from __future__ import annotations

import uuid
import jwt
import time
import pytest
from unittest.mock import MagicMock
from fastapi.testclient import TestClient

from v4.api.main import app
from v4.api.middleware.auth import (
    JWT_SECRET, JWT_ALGORITHM, create_access_token, decode_token,
    register_user, authenticate_user, _get_db, _ph, _USE_PG,
)
from v4.tests.test_helpers import patch_all_db_modules  # noqa: F401

pytestmark = pytest.mark.usefixtures("patch_all_db_modules")


def pytest_configure(config):
    """Ensure Redis blacklist is mocked for all tests in this module.

    decode_token() consults Redis for tokens with a jti. The test environment
    has no live Redis, so we provide a mock client. This runs before any test
    in this module and is re-applied by the autouse fixture before each test.
    """
    import v4.api.middleware.auth as auth_mod
    _mock = MagicMock()
    _mock.get.return_value = None
    auth_mod._redis_blacklist_client = _mock


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def mock_redis_blacklist_p19(monkeypatch):
    """Mock Redis blacklist as available with no tokens blacklisted.

    decode_token() consults Redis for tokens with a jti. The test environment
    has no live Redis. We patch using monkeypatch for safe state restoration.
    Patching auth_mod is sufficient because get_current_user.__globals__ is
    the same module dict.
    """
    import v4.api.middleware.auth as auth_mod

    _mock = MagicMock()
    _mock.get.return_value = None
    monkeypatch.setattr(auth_mod, "_redis_blacklist_client", None)
    monkeypatch.setattr(auth_mod, "_redis_blacklist_client", _mock)


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


def _register_unique_user(client, email_suffix=None):
    """Register a user and return the user dict."""
    suffix = email_suffix or uuid.uuid4().hex[:8]
    email = f"secuser-{suffix}@orquanta.test"
    register_user(email=email, password="SecP@ssw0rd!", name="Sec User")
    user = authenticate_user(email, "SecP@ssw0rd!")
    assert user is not None
    return user


def _auth_headers_for_user(user):
    """Build Bearer headers for a user."""
    token = create_access_token(user["id"], user["email"], user.get("role", "user"), user.get("organization_id"))
    return {"Authorization": f"Bearer {token}"}, user


# ---------------------------------------------------------------------------
# Cross-tenant isolation
# ---------------------------------------------------------------------------

def test_cross_tenant_project_access_rejected(client):
    """User B cannot access User A's project."""
    user_a = _register_unique_user(client)
    user_b = _register_unique_user(client)
    assert user_a.get("organization_id") != user_b.get("organization_id")

    headers_a, _ = _auth_headers_for_user(user_a)
    resp = client.post("/api/v1/projects", headers=headers_a, json={"name": "Project A"})
    assert resp.status_code == 201
    project_id = resp.json()["id"]

    headers_b, _ = _auth_headers_for_user(user_b)
    resp = client.get(f"/api/v1/projects/{project_id}", headers=headers_b)
    assert resp.status_code == 404, f"Cross-tenant project access must be 404, got {resp.status_code}"


def test_cross_tenant_conversation_access_rejected(client):
    """User B cannot access User A's conversation messages."""
    user_a = _register_unique_user(client)
    user_b = _register_unique_user(client)

    headers_a, _ = _auth_headers_for_user(user_a)
    resp = client.post("/api/v1/projects", headers=headers_a, json={"name": "Project A"})
    project_id = resp.json()["id"]

    resp = client.post(
        "/api/v1/conversations", headers=headers_a,
        json={"project_id": project_id, "title": "Conversation A"},
    )
    assert resp.status_code == 201
    conversation_id = resp.json()["id"]

    headers_b, _ = _auth_headers_for_user(user_b)
    # User B accessing User A's conversation messages should get 404 (not found for this user)
    resp = client.get(f"/api/v1/messages?conversation_id={conversation_id}", headers=headers_b)
    assert resp.status_code == 404, f"Cross-tenant message access must be 404, got {resp.status_code}"


def test_cross_tenant_usage_isolation(client):
    """User B cannot see User A's usage records."""
    user_a = _register_unique_user(client)
    user_b = _register_unique_user(client)

    # Directly create a usage record for user_a via the database layer
    from v4.database.workspace_persistence import create_usage_record
    create_usage_record(
        user_id=user_a["id"],
        organization_id=user_a.get("organization_id"),
        provider="mock",
        model="llama-3.1-8b-groq",
        input_tokens=10,
        output_tokens=20,
        total_tokens=30,
        cost_usd=0.001,
    )

    headers_b, _ = _auth_headers_for_user(user_b)
    resp = client.get("/api/v1/usage/summary", headers=headers_b)
    assert resp.status_code == 200
    summary = resp.json()
    assert summary.get("record_count", 0) == 0, \
        f"User B should have 0 usage records, got {summary.get('record_count')}"
    assert summary.get("total_cost_usd", 0) == 0.0


# ---------------------------------------------------------------------------
# JWT validation
# ---------------------------------------------------------------------------

def test_expired_jwt_rejected(client):
    """Expired JWT must be rejected."""
    user = _register_unique_user(client)
    expired_payload = {
        "sub": user["id"],
        "email": user["email"],
        "role": user.get("role", "user"),
        "org_id": user.get("organization_id"),
        "exp": int(time.time()) - 3600,
        "iat": int(time.time()) - 7200,
        "type": "access",
        # Fully-formed v2 token: only the expiry is wrong.
        "iss": "orquanta-v4", "aud": "orquanta-api", "jti": "expired-jti", "ver": "2",
    }
    expired_token = jwt.encode(expired_payload, JWT_SECRET, algorithm=JWT_ALGORITHM)
    resp = client.get("/api/v1/projects", headers={"Authorization": f"Bearer {expired_token}"})
    assert resp.status_code == 401
    assert "expired" in resp.json().get("detail", "").lower()


def test_tampered_jwt_rejected(client):
    """Tampered JWT signature must be rejected."""
    user = _register_unique_user(client)
    valid_token = create_access_token(user["id"], user["email"], user.get("role", "user"), user.get("organization_id"))
    from v4.tests.test_helpers import tamper_jwt_signature
    tampered_token = tamper_jwt_signature(valid_token)
    resp = client.get("/api/v1/projects", headers={"Authorization": f"Bearer {tampered_token}"})
    assert resp.status_code == 401


def test_wrong_secret_jwt_rejected(client):
    """JWT signed with wrong secret must be rejected."""
    user = _register_unique_user(client)
    wrong_secret = "completely-different-wrong-secret-key-123456789012"
    token = jwt.encode(
        {"sub": user["id"], "email": user["email"], "exp": int(time.time()) + 3600, "type": "access"},
        wrong_secret,
        algorithm=JWT_ALGORITHM,
    )
    resp = client.get("/api/v1/projects", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 401


# ---------------------------------------------------------------------------
# Missing authentication
# ---------------------------------------------------------------------------

def test_missing_auth_all_protected_endpoints(client):
    """Protected endpoints reject missing authentication."""
    # Endpoints that require authentication (have Depends(get_current_user))
    protected_endpoints = [
        ("GET", "/api/v1/projects"),
        ("POST", "/api/v1/projects"),
        ("GET", "/api/v1/conversations?project_id=xyz"),
        ("POST", "/api/v1/conversations"),
        ("GET", "/api/v1/messages?conversation_id=xyz"),
        ("POST", "/api/v1/messages"),
        ("GET", "/api/v1/usage/summary"),
        ("POST", "/v1/chat/completions"),
        ("POST", "/v1/chat/completions/stream"),
    ]
    for method, path in protected_endpoints:
        if method == "GET":
            resp = client.get(path)
        else:
            resp = client.post(path, json={})
        assert resp.status_code == 401, \
            f"{method} {path} should return 401 without auth, got {resp.status_code}"


def test_models_endpoint_public(client):
    """GET /v1/models is publicly accessible (no auth required)."""
    resp = client.get("/v1/models")
    assert resp.status_code == 200, f"/v1/models should be public, got {resp.status_code}"


# ---------------------------------------------------------------------------
# API key validation
# ---------------------------------------------------------------------------

def test_invalid_api_key_rejected(client):
    """Invalid sk-orq- API key must be rejected."""
    resp = client.get("/api/v1/projects", headers={"Authorization": "Bearer sk-orq-invalid-key"})
    assert resp.status_code == 401


def test_api_key_wrong_prefix_rejected(client):
    """Non-sk-orq- API key prefix must be rejected."""
    resp = client.get("/api/v1/projects", headers={"Authorization": "Bearer not-sk-orq-key"})
    assert resp.status_code == 401


# ---------------------------------------------------------------------------
# Inactive user
# ---------------------------------------------------------------------------

def test_inactive_user_cannot_authenticate(client):
    """Deactivated user cannot authenticate with valid JWT."""
    user = _register_unique_user(client)
    user_id = user["id"]
    org_id = user.get("organization_id")

    conn = _get_db()
    ph = _ph()
    try:
        if _USE_PG:
            cur = conn.cursor()
            cur.execute(f"UPDATE users SET is_active = 0 WHERE id = {ph}", (user_id,))
            conn.commit()
            cur.close()
        else:
            conn.execute(f"UPDATE users SET is_active = 0 WHERE id = {ph}", (user_id,))
            conn.commit()
    finally:
        conn.close()

    token = create_access_token(user_id, user["email"], user.get("role", "user"), org_id)
    resp = client.get("/api/v1/projects", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 401
    detail = resp.json().get("detail", "").lower()
    assert "disabled" in detail or "inactive" in detail, \
        f"Inactive user error should mention disabled/inactive, got: {detail}"


# ---------------------------------------------------------------------------
# Error message leakage
# ---------------------------------------------------------------------------

def test_error_no_secret_leakage(client):
    """Error responses must not leak secrets or internal details."""
    user = _register_unique_user(client)
    token = create_access_token(user["id"], user["email"], user.get("role", "user"), user.get("organization_id"))
    resp = client.post(
        "/v1/chat/completions",
        headers={"Authorization": f"Bearer {token}"},
        json={"model": "nonexistent-model-xyz", "messages": [{"role": "user", "content": "Hello"}]},
    )
    body = resp.json()
    detail = body.get("detail", "") or body.get("error", "")
    assert "gsk" not in detail.lower(), f"Error must not leak provider key: {detail}"
    assert "api_key" not in detail.lower(), f"Error must not mention api_key: {detail}"
    assert "secret" not in detail.lower(), f"Error must not mention secret: {detail}"


# ---------------------------------------------------------------------------
# Decode token: invalid token type
# ---------------------------------------------------------------------------

def test_decode_token_invalid_token():
    """decode_token must raise on invalid token."""
    bad = "not.a.valid.token.at.all"
    with pytest.raises(Exception):
        decode_token(bad)


# ---------------------------------------------------------------------------
# JWT secret present in test env
# ---------------------------------------------------------------------------

def test_jwt_secret_present_in_test_env():
    """JWT_SECRET must be configured in test environment."""
    assert JWT_SECRET, "JWT_SECRET must be configured in test environment"
    assert len(JWT_SECRET) >= 8, "JWT_SECRET should meet minimum length"
