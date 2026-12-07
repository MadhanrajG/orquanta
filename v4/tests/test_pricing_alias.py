"""Pricing list endpoint resolves with and without a trailing slash."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def client():
    from v4.api.main import app
    return TestClient(app)


def test_pricing_no_trailing_slash_ok(client):
    # GpuCloudPage historically called /api/v1/pricing (no slash) -> 404.
    r = client.get("/api/v1/pricing?limit=12")
    assert r.status_code == 200, r.text[:200]
    body = r.json()
    assert "listings" in body


def test_pricing_trailing_slash_ok(client):
    r = client.get("/api/v1/pricing/?limit=12")
    assert r.status_code == 200, r.text[:200]
    assert "listings" in r.json()