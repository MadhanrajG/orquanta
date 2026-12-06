"""Tests for the admin-only SOC 2 evidence endpoint (GET /api/v1/audit/soc2)."""
from __future__ import annotations

import sqlite3
import uuid

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def client():
    from v4.api.main import app
    return TestClient(app)


def _register(client, email):
    client.post("/auth/register", json={"name": "S", "email": email, "password": "StrongPass123!", "organization": "Org"})


def _login(client, email):
    return client.post("/auth/login", json={"email": email, "password": "StrongPass123!"}).json()["access_token"]


def _promote_to_admin(email):
    from v4.api.middleware import auth as auth_mod
    conn = sqlite3.connect(auth_mod._DB_FILE)
    try:
        conn.execute("UPDATE users SET role = 'admin' WHERE email = ?", (email,))
        conn.commit()
    finally:
        conn.close()


def test_soc2_requires_auth(client):
    assert client.get("/api/v1/audit/soc2").status_code == 401


def test_soc2_forbidden_for_non_admin(client):
    email = f"{uuid.uuid4().hex[:8]}@ex.com"
    _register(client, email)
    h = {"Authorization": f"Bearer {_login(client, email)}"}
    assert client.get("/api/v1/audit/soc2", headers=h).status_code == 403


def test_soc2_admin_returns_evidence_report(client):
    email = f"{uuid.uuid4().hex[:8]}@ex.com"
    _register(client, email)
    _promote_to_admin(email)
    h = {"Authorization": f"Bearer {_login(client, email)}"}

    r = client.get("/api/v1/audit/soc2", headers=h)
    assert r.status_code == 200
    body = r.json()
    assert body["framework"].startswith("SOC 2")
    assert body["total"] == len(body["results"])
    for c in body["results"]:
        assert c["status"] in {"pass", "not_implemented"}
        assert c["evidence"], "every control must carry evidence"