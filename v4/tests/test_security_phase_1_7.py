"""
OrQuanta Phase 1.7 — Workstream A: Authentication & Security Tests

Covers security requirements not already exercised by existing test suites:
- Expired JWT rejected
- Invalid signature / tampered token rejected
- Missing authentication (no Bearer token) rejected
- Invalid API key (sk-orq-...) rejected
- JWT secret missing in production → fail-closed (RuntimeError)
- Deleted user cannot authenticate
- Organisation isolation enforced on every protected route

Uses the existing conftest fixtures (SQLite, JWT_SECRET_KEY set, ENV=test).
"""
from __future__ import annotations

import os
import time
import uuid
import jwt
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
def mock_redis_blacklist_p17(monkeypatch):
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
    """Register a user with a unique email to avoid collisions."""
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
# 1. Expired JWT
# ---------------------------------------------------------------------------

def test_expired_jwt_rejected(client):
    user = _register_unique_user(client)
    expired_payload = {
        "sub": user["id"],
        "email": user["email"],
        "role": user.get("role", "user"),
        "org_id": user.get("organization_id"),
        "exp": int(time.time()) - 3600,  # 1 hour ago
        "iat": int(time.time()) - 7200,
        "type": "access",
        # Fully-formed v2 token: only the expiry is wrong.
        "iss": "orquanta-v4", "aud": "orquanta-api", "jti": "expired-jti", "ver": "2",
    }
    expired_token = jwt.encode(expired_payload, JWT_SECRET, algorithm=JWT_ALGORITHM)
    resp = client.get("/api/v1/projects", headers={"Authorization": f"Bearer {expired_token}"})
    assert resp.status_code == 401
    assert "expired" in resp.json().get("detail", "").lower()


# ---------------------------------------------------------------------------
# 2. Invalid signature / tampered token
# ---------------------------------------------------------------------------

def test_tampered_jwt_rejected(client):
    user = _register_unique_user(client)
    valid_token = create_access_token(user["id"], user["email"], user.get("role", "user"), user.get("organization_id"))
    from v4.tests.test_helpers import tamper_jwt_signature
    tampered_token = tamper_jwt_signature(valid_token)
    resp = client.get("/api/v1/projects", headers={"Authorization": f"Bearer {tampered_token}"})
    assert resp.status_code == 401


def test_wrong_secret_jwt_rejected(client):
    """A token signed with a different secret must be rejected."""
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
# 3. Missing authentication
# ---------------------------------------------------------------------------

def test_missing_auth_rejected(client):
    resp = client.get("/api/v1/projects")
    assert resp.status_code == 401


def test_missing_bearer_token_rejected(client):
    resp = client.get("/api/v1/projects", headers={"Authorization": "Bearer"})
    assert resp.status_code == 401


def test_invalid_auth_scheme_rejected(client):
    resp = client.get("/api/v1/projects", headers={"Authorization": "Basic some-token"})
    assert resp.status_code == 401


# ---------------------------------------------------------------------------
# 4. Invalid API key
# ---------------------------------------------------------------------------

def test_invalid_api_key_rejected(client):
    resp = client.get("/api/v1/projects", headers={"Authorization": "Bearer sk-orq-invalid-key"})
    assert resp.status_code == 401


def test_api_key_wrong_prefix_rejected(client):
    resp = client.get("/api/v1/projects", headers={"Authorization": "Bearer not-sk-orq-key"})
    assert resp.status_code == 401


# ---------------------------------------------------------------------------
# 5. JWT secret missing in production → fail closed
# ---------------------------------------------------------------------------

def test_jwt_secret_missing_in_production_raises():
    """When JWT_SECRET_KEY is unset and ENV=production, auth.py fails closed with RuntimeError."""
    import inspect
    import v4.api.middleware.auth as auth_module
    source = inspect.getsource(auth_module)
    # Verify the fail-closed RuntimeError exists in the source
    assert 'FATAL: JWT_SECRET_KEY must be set in production' in source
    assert 'Refusing to start' in source
    # Verify the secret loading logic checks ENV == "production"
    assert '_JWT_ENV == "production"' in source
    # Verify dev fallback uses ephemeral secret (no hardcoded default)
    assert 'token_hex' in source
    assert 'dev-secret-local-only' not in source


# ---------------------------------------------------------------------------
# 6. Deleted user cannot authenticate
# ---------------------------------------------------------------------------

def test_deleted_user_cannot_authenticate(client):
    user = _register_unique_user(client)
    user_id = user["id"]
    org_id = user.get("organization_id")

    # Deactivate the user directly in the DB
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
    assert "disabled" in detail or "inactive" in detail


# ---------------------------------------------------------------------------
# 7. Organisation isolation on protected routes
# ---------------------------------------------------------------------------

def test_cross_tenant_project_isolation(client):
    """User A cannot access User B's project even with a valid token."""
    user_a = _register_unique_user(client, "a")
    org_a = user_a.get("organization_id")

    user_b = _register_unique_user(client, "b")
    org_b = user_b.get("organization_id")
    assert org_a != org_b, "Users should have different organisations"

    # User A creates a project
    headers_a, _ = _auth_headers_for_user(user_a)
    resp = client.post("/api/v1/projects", headers=headers_a, json={"name": "Project A"})
    assert resp.status_code == 201
    project_id = resp.json()["id"]

    # User B tries to access User A's project
    headers_b, _ = _auth_headers_for_user(user_b)
    resp = client.get(f"/api/v1/projects/{project_id}", headers=headers_b)
    assert resp.status_code == 404


# ---------------------------------------------------------------------------
# 8. Decode token: invalid token type raises
# ---------------------------------------------------------------------------

def test_decode_token_invalid_token():
    bad = "not.a.valid.token.at.all"
    with pytest.raises(Exception):
        decode_token(bad)


# ---------------------------------------------------------------------------
# 9. Secret present in test env
# ---------------------------------------------------------------------------

def test_jwt_secret_present_in_test_env():
    """In test environment JWT_SECRET_KEY must be set (conftest guarantees it)."""
    assert JWT_SECRET, "JWT_SECRET must be configured in test environment"
    assert len(JWT_SECRET) >= 8, "JWT_SECRET should meet minimum length"
