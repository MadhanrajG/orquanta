"""Observability: GPU workload telemetry contract.

Verifies the metrics API surfaces real, bounded, honestly-labelled GPU workload
telemetry (no fabricated "live" data when running in mock mode).
"""
from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def client():
    from v4.api.main import app
    return TestClient(app)


def _auth(client):
    email = f"{uuid.uuid4().hex[:8]}@ex.com"
    client.post("/auth/register", json={"name": "S", "email": email, "password": "StrongPass123!", "organization": "Org"})
    tok = client.post("/auth/login", json={"email": email, "password": "StrongPass123!"}).json()["access_token"]
    return {"Authorization": f"Bearer {tok}"}


def test_metrics_requires_auth(client):
    assert client.get("/api/v1/metrics/").status_code == 401
    assert client.get("/api/v1/metrics/forecast/utilization").status_code == 401


def test_platform_utilization_is_bounded_and_honest(client):
    r = client.get("/api/v1/metrics/", headers=_auth(client))
    assert r.status_code == 200
    body = r.json()

    util = body["platform_utilization_pct"]
    assert isinstance(util, (int, float))
    assert 0.0 <= util <= 100.0, f"utilization must be bounded 0-100, got {util}"

    # Honest provider labelling — never claims "live" in mock/offline mode.
    assert body["provider_mode"] in {"real_providers", "offline_mock_or_local"}
    assert body.get("timestamp"), "telemetry must carry a timestamp"


def test_gpu_utilization_endpoint_is_dict(client):
    r = client.get("/api/v1/metrics/forecast/utilization", headers=_auth(client))
    assert r.status_code == 200
    assert isinstance(r.json(), dict)