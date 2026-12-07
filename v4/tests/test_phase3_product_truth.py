"""OrQuanta 2.0 — Phase 3 Product Truth, Capabilities, Routing & SDK Verification Tests."""
from __future__ import annotations

import json
import urllib.request
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def client():
    from v4.api.main import app
    return TestClient(app)


def test_pricing_capabilities_lists_all_six_providers_truthfully(client, monkeypatch):
    for key in (
        "RUNPOD_API_KEY",
        "LAMBDA_LABS_API_KEY",
        "COREWEAVE_API_KEY",
        "AWS_ACCESS_KEY_ID",
        "AWS_SECRET_ACCESS_KEY",
        "GOOGLE_APPLICATION_CREDENTIALS",
        "GCP_PROJECT_ID",
        "AZURE_SUBSCRIPTION_ID",
    ):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("USE_REAL_PROVIDERS", "false")

    resp = client.get("/api/v1/pricing/capabilities")
    assert resp.status_code == 200
    body = resp.json()
    assert body["use_real_providers"] is False
    by_id = {p["id"]: p for p in body["providers"]}
    assert {"aws", "gcp", "azure", "coreweave", "runpod", "lambda"} <= set(by_id.keys())

    expected_flags = {
        "IMPLEMENTED",
        "CONFIGURED",
        "AUTHENTICATED",
        "INVENTORY AVAILABLE",
        "PRICING AVAILABLE",
        "PROVISIONING VERIFIED",
        "TERMINATION VERIFIED",
        "UNAVAILABLE",
    }
    for pid, entry in by_id.items():
        caps = entry["capabilities"]
        assert expected_flags <= set(caps.keys()), f"Missing flags on {pid}"
        assert caps["IMPLEMENTED"] is True
        assert caps["CONFIGURED"] is False
        assert caps["AUTHENTICATED"] is False
        assert caps["PROVISIONING VERIFIED"] is False
        assert caps["UNAVAILABLE"] is True

    # GCP/Azure/CoreWeave have no fallback reference catalog in pricing.py
    assert by_id["gcp"]["pricing_source"] == "unavailable"
    assert by_id["gcp"]["pricing_label"] == "Pricing unavailable"
    assert by_id["azure"]["pricing_source"] == "unavailable"
    assert by_id["coreweave"]["pricing_source"] == "unavailable"


def test_pricing_feed_exposes_model_currency_availability_and_freshness(client):
    resp = client.get("/api/v1/pricing?limit=5")
    assert resp.status_code == 200
    body = resp.json()
    assert "updated_at" in body
    assert "is_stale" in body
    assert "has_live_pricing" in body
    assert len(body["listings"]) > 0
    first = body["listings"][0]
    assert first.get("gpu_model")
    assert first.get("currency") == "USD"
    assert "availability" in first
    assert "data_source" in first
    assert "last_updated" in first


def test_v1_models_separates_categories_and_does_not_overclaim_availability(client, monkeypatch):
    monkeypatch.setenv("USE_REAL_INFERENCE", "false")
    for key in (
        "OPENAI_API_KEY",
        "GROQ_API_KEY",
        "ANTHROPIC_API_KEY",
        "GEMINI_API_KEY",
        "OPENROUTER_API_KEY",
        "CLOUDFLARE_API_TOKEN",
        "AMAZON_ERGO_SELF_HOSTED_URL",
    ):
        monkeypatch.delenv(key, raising=False)

    resp = client.get("/v1/models")
    assert resp.status_code == 200
    body = resp.json()
    summary = body["summary"]
    assert summary["use_real_inference"] is False
    assert summary["categories"]["reranking"] == 0
    assert summary["categories"]["cloud_inference"] > 0
    assert summary["categories"]["catalog_deployment_target"] > 0

    by_id = {m["id"]: m for m in body["data"]}
    # Catalog-only model must never claim inference_available=True
    bge = by_id["BAAI/bge-m3"]["orquanta"]
    assert bge["model_type"] == "embedding"
    assert bge["category"] == "embedding"
    assert bge["inference_available"] is False
    assert bge["connection_status"] == "catalog_only"

    # Unconfigured cloud route must mark credentials_missing and inference_available=False
    ergo = by_id["amazon-ergo-1.0"]["orquanta"]
    assert ergo["in_routing_table"] is True
    assert ergo["requires_credentials"] is True
    assert ergo["inference_available"] is False
    assert ergo["limitations"]


def test_python_sdk_uses_canonical_routes_and_configurable_base_url(monkeypatch):
    from v4.sdk.orquanta_sdk import OrQuanta

    monkeypatch.setenv("OQ_API_URL", "https://staging.orquanta.example")
    sdk = OrQuanta(api_key="sk-orq-test-key")
    assert sdk.base_url == "https://staging.orquanta.example"
    assert OrQuanta.DEFAULT_BASE_URL == "https://orquanta.com"

    captured = []

    class FakeResp:
        def __init__(self, payload):
            self._payload = json.dumps(payload).encode()

        def read(self):
            return self._payload

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    def fake_urlopen(req, timeout=30.0):
        captured.append((req.get_method(), req.full_url, json.loads(req.data.decode()) if req.data else None))
        return FakeResp({"job_id": "goal-123", "status": "accepted"})

    with patch.object(urllib.request, "urlopen", side_effect=fake_urlopen):
        job = sdk.run("Benchmark Llama 3 8B on A100", budget=25.0)
        assert job.job_id == "goal-123"
        sdk.health()
        sdk.agents()

    assert captured[0][0] == "POST"
    assert captured[0][1] == "https://staging.orquanta.example/api/v1/goals"
    assert captured[0][2]["raw_text"] == "Benchmark Llama 3 8B on A100"
    assert captured[0][2]["budget_usd"] == 25.0
    assert captured[1][1] == "https://staging.orquanta.example/api/health"
    assert captured[2][1] == "https://staging.orquanta.example/api/v1/agents"


def test_canonical_public_and_console_routes(client):
    docs = client.get("/docs")
    assert docs.status_code == 200, f"Expected 200 for /docs, got {docs.status_code}"
    assert "text/html" in docs.headers.get("content-type", "")

    h = client.get("/api/health")
    assert h.status_code == 200
    assert "application/json" in h.headers.get("content-type", "")

    dist_index = Path(__file__).resolve().parents[2] / "v4" / "frontend" / "dist" / "index.html"
    if not dist_index.is_file():
        pytest.skip("frontend dist not built; SPA route check requires v4/frontend/dist/index.html")

    for route in ("/", "/app/", "/app/login", "/app/dashboard"):
        r = client.get(route)
        assert r.status_code == 200, f"Expected 200 for {route}, got {r.status_code}"
        assert "text/html" in r.headers.get("content-type", "")
