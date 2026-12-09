"""Comprehensive regression tests for Phase 1-3 authentication lifecycle hardening."""
from __future__ import annotations

import sqlite3
import uuid

from fastapi.testclient import TestClient


def test_register_rejects_malformed_email_and_validates_verification_gate(monkeypatch):
    from v4.api.main import app, _issue_verification_token

    with TestClient(app) as client:
        bad = client.post(
            "/auth/register",
            json={"email": "not-an-email", "password": "StrongPass#123", "name": "Bad Email"},
        )
        assert bad.status_code == 422

        bad_login = client.post("/auth/login", json={"email": "", "password": ""})
        assert bad_login.status_code == 422

        monkeypatch.setenv("REQUIRE_EMAIL_VERIFICATION", "true")
        email = f"strict-{uuid.uuid4().hex[:8]}@orquanta.test"
        reg = client.post(
            "/auth/register",
            json={"email": email, "password": "StrongPass#123", "name": "Strict User"},
        )
        assert reg.status_code == 201
        reg_json = reg.json()
        assert reg_json["verification_required"] is True
        assert reg_json["access_token"] is None

        blocked = client.post("/auth/login", json={"email": email, "password": "StrongPass#123"})
        assert blocked.status_code == 403
        assert blocked.json()["code"] == "EMAIL_NOT_VERIFIED"

        tok = _issue_verification_token(email, reg_json["user_id"])
        v1 = client.post("/auth/verify-email", json={"token": tok})
        assert v1.status_code == 200
        assert v1.json()["verified"] is True
        assert v1.json()["already_verified"] is False
        first_at = v1.json()["verified_at"]

        v2 = client.post("/auth/verify-email", json={"token": tok})
        assert v2.status_code == 200
        assert v2.json()["verified"] is True
        assert v2.json()["already_verified"] is True
        assert v2.json()["verified_at"] == first_at


def test_disabled_account_rejected_at_login_and_oauth():
    import pytest
    from v4.api.main import app
    from v4.api.middleware import auth as auth_mod
    from v4.api.routers.oauth import _get_or_create_oauth_user

    email = f"disabled-{uuid.uuid4().hex[:8]}@orquanta.test"
    auth_mod.register_user(email=email, password="StrongPass#123", name="Disabled User")

    conn = sqlite3.connect(auth_mod._DB_FILE)
    try:
        conn.execute("UPDATE users SET is_active = 0 WHERE email = ?", (email,))
        conn.commit()
    finally:
        conn.close()

    with TestClient(app) as client:
        r = client.post("/auth/login", json={"email": email, "password": "StrongPass#123"})
        assert r.status_code == 403
        assert "disabled" in r.json()["error"].lower()

    with pytest.raises(PermissionError):
        _get_or_create_oauth_user(email, "Disabled User", "google")


def test_bearer_login_updates_last_login_and_logout_revokes_statelessly():
    from v4.api.main import app
    from v4.api.middleware import auth as auth_mod

    email = f"bearer-{uuid.uuid4().hex[:8]}@orquanta.test"
    with TestClient(app) as client:
        reg = client.post(
            "/auth/register",
            json={"email": email, "password": "StrongPass#123", "name": "Bearer User"},
        )
        assert reg.status_code == 201

        login_res = client.post("/auth/login", json={"email": email, "password": "StrongPass#123"})
        assert login_res.status_code == 200
        tok = login_res.json()["access_token"]

        # Unauthenticated calls remain strictly 401 (no implicit cookie auth / CSRF surface)
        assert client.get("/api/v1/auth/me").status_code == 401

        # Authenticated Bearer call succeeds
        me = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {tok}"})
        assert me.status_code == 200
        assert me.json()["email"] == email

        conn = sqlite3.connect(auth_mod._DB_FILE)
        try:
            row = conn.execute("SELECT last_login_at FROM users WHERE email = ?", (email,)).fetchone()
            assert row is not None and row[0] is not None
        finally:
            conn.close()

        out = client.post("/auth/logout", headers={"Authorization": f"Bearer {tok}"})
        assert out.status_code == 200
        assert out.json()["success"] is True


def test_oauth_user_token_includes_org_id():
    from v4.api.middleware import auth as auth_mod
    from v4.api.routers.oauth import _get_or_create_oauth_user

    email = f"oauth-{uuid.uuid4().hex[:8]}@orquanta.test"
    tok = _get_or_create_oauth_user(email, "OAuth User", "github")
    claims = auth_mod.decode_token(tok)
    assert claims["email"] == email
    assert claims.get("org_id")
    assert claims.get("role") == "owner"
