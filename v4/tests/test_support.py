"""Tests for Help Center support ticket wiring."""
import time

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def client():
    from v4.api.main import app
    return TestClient(app)


def _auth(client):
    email = f"support_{int(time.time()*1000)}@example.com"
    password = "SupportTest123!"
    client.post("/auth/register", json={"name": "S", "email": email, "password": password, "organization": "Org"})
    tok = client.post("/auth/login", json={"email": email, "password": password}).json()["access_token"]
    return {"Authorization": f"Bearer {tok}"}


def test_create_requires_auth(client):
    r = client.post("/api/v1/support/tickets", json={"subject": "Help", "message": "I need help with billing."})
    assert r.status_code == 401


def test_create_and_list(client):
    h = _auth(client)
    r = client.post("/api/v1/support/tickets", headers=h, json={"subject": "GPU question", "message": "Which GPU should I pick for training?"})
    assert r.status_code == 201, r.text
    tid = r.json()["ticket_id"]
    assert tid.startswith("TKT-")
    r2 = client.get("/api/v1/support/tickets", headers=h)
    assert r2.status_code == 200
    assert any(t["ticket_id"] == tid for t in r2.json()["tickets"])


def test_idempotent_replay(client):
    h = _auth(client)
    key = "idem-abc-123"
    r1 = client.post("/api/v1/support/tickets", headers={**h, "Idempotency-Key": key}, json={"subject": "Retry me", "message": "This should be idempotent on retry."})
    r2 = client.post("/api/v1/support/tickets", headers={**h, "Idempotency-Key": key}, json={"subject": "Retry me", "message": "This should be idempotent on retry."})
    assert r1.status_code == 201 and r2.status_code == 201
    assert r1.json()["ticket_id"] == r2.json()["ticket_id"]
    assert r2.json()["replayed"] is True


def test_validation_rejects_short(client):
    h = _auth(client)
    r = client.post("/api/v1/support/tickets", headers=h, json={"subject": "Hi", "message": "short"})
    assert r.status_code == 422