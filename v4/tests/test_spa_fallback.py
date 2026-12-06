"""Regression: the SPA catch-all must never serve index.html for API routes.

Guards the e01a5cc fix (first-path-segment exclusion). A fall-through here
would return 200 text/html for an unknown API path, breaking clients and
masking real 404s.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def client():
    from v4.api.main import app
    return TestClient(app)


# First path segments that must be treated as API/infra, never the SPA.
_API_SEGMENTS = ["api", "auth", "ws", "v1", "providers"]


@pytest.mark.parametrize("seg", _API_SEGMENTS)
def test_unknown_api_paths_return_404_not_html(client, seg):
    r = client.get(f"/{seg}/nonexistent-xyz")
    assert r.status_code == 404, f"/{seg}/... must 404, got {r.status_code}"
    ctype = r.headers.get("content-type", "")
    assert "text/html" not in ctype, f"/{seg}/... must not serve HTML (ctype={ctype})"
    assert "<!DOCTYPE" not in r.text and "<html" not in r.text.lower()


def test_openapi_json_not_shadowed_by_spa(client):
    r = client.get("/openapi.json")
    # Either the real schema (200) or an explicit 404 — never index.html HTML.
    if r.status_code == 200:
        assert "application/json" in r.headers.get("content-type", "")
    else:
        assert r.status_code == 404


def test_real_api_health_is_json(client):
    r = client.get("/api/health")
    assert r.status_code == 200
    assert "application/json" in r.headers.get("content-type", "")
    assert "<!DOCTYPE" not in r.text