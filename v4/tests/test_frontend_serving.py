"""Frontend serving: FastAPI serves the REAL built SPA assets (not mocked HTML).

Skips cleanly if v4/frontend/dist has not been built. Verifies cwd-independent,
module-location-based resolution by importing the app and serving real files.
"""
from __future__ import annotations

import os
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
DIST = ROOT / "v4" / "frontend" / "dist"
INDEX = DIST / "index.html"

pytestmark = pytest.mark.skipif(not INDEX.is_file(), reason="frontend dist not built")


@pytest.fixture()
def client():
    from v4.api.main import app
    return TestClient(app)


def test_index_served_at_root_and_app(client):
    for path in ("/", "/app/", "/app/dashboard"):
        r = client.get(path)
        assert r.status_code == 200, f"{path} -> {r.status_code}"
        assert "text/html" in r.headers["content-type"]
        assert "<!DOCTYPE html>" in r.text or "<html" in r.text.lower()


def test_real_bundled_asset_is_served(client):
    html = INDEX.read_text(encoding="utf-8")
    m = re.search(r'src="(/app/assets/[^"]+\.js)"', html) or re.search(
        r'src="(/assets/[^"]+\.js)"', html
    )
    assert m, "index.html must reference a bundled JS asset"
    asset_path = m.group(1)
    r = client.get(asset_path)
    assert r.status_code == 200, f"asset {asset_path} -> {r.status_code}"
    assert "javascript" in r.headers["content-type"]
    assert len(r.content) > 100, "bundled asset must be non-trivial"


def test_unknown_api_path_is_404_not_index(client):
    r = client.get("/api/v1/definitely-not-real-xyz")
    assert r.status_code == 404
    assert "text/html" not in r.headers.get("content-type", "")
    assert "<!DOCTYPE" not in r.text


def test_openapi_json_available(client):
    r = client.get("/openapi.json")
    assert r.status_code == 200
    assert "application/json" in r.headers["content-type"]