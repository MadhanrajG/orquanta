"""
OrQuanta Phase 1.9 — SSE Streaming Reliability and Regression Tests

Tests the SSE streaming endpoint at the HTTP level, including:
- Correct SSE event formatting and content type
- Mock streaming detection (is_mock flag)
- Provider error propagation via SSE
- Authentication enforcement on streaming endpoint
- Tenant isolation (via mock gateway)
- Frontend state cleanup (no fake completed response on error)

NO real provider credentials are used. NO real inference is activated.
"""
from __future__ import annotations

import json
import uuid
import asyncio
import os
import pytest
from unittest.mock import patch, AsyncMock, MagicMock
from fastapi.testclient import TestClient

from v4.api.main import app
from v4.inference.gateway import (
    route_inference_stream,
    InferenceError,
    MODEL_ROUTES,
    USE_REAL_INFERENCE,
)


# ---------------------------------------------------------------------------
# Redis blacklist mocking for tests
#
# Production auth remains fail-closed: when Redis is unavailable, tokens
# carrying a jti are rejected with 401.  In the test environment there is no
# live Redis, so we inject a fake blacklist client that always reports
# "not revoked".  This keeps the production code path intact while allowing
# authenticated request tests to run.
# ---------------------------------------------------------------------------

from v4.tests.test_helpers import mock_redis_blacklist, patch_all_db_modules  # noqa: F401

pytestmark = pytest.mark.usefixtures("mock_redis_blacklist", "patch_all_db_modules")


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


def _register_and_login(client, email_suffix=None):
    """Register a user and return (token, org_id, user_id)."""
    suffix = email_suffix or uuid.uuid4().hex[:8]
    email = f"sse-{suffix}@orquanta.test"
    from v4.api.middleware.auth import register_user, authenticate_user, create_access_token
    register_user(email=email, password="SseP@ssw0rd!", name="SSE Test User")
    user = authenticate_user(email, "SseP@ssw0rd!")
    assert user is not None
    token = create_access_token(user["id"], user["email"], user.get("role", "user"), user.get("organization_id"))
    return token, user.get("organization_id"), user["id"]


# ---------------------------------------------------------------------------
# SSE Endpoint: HTTP-level tests
# ---------------------------------------------------------------------------

def test_stream_endpoint_requires_auth(client):
    """The SSE streaming endpoint requires authentication."""
    resp = client.post(
        "/v1/chat/completions/stream",
        json={
            "model": "llama-3.1-8b-groq",
            "messages": [{"role": "user", "content": "Hello"}],
        },
    )
    assert resp.status_code == 401


def test_stream_endpoint_content_type(client):
    """The SSE endpoint returns text/event-stream content type."""
    token, _, _ = _register_and_login(client)
    # In mock mode (USE_REAL_INFERENCE=false), the endpoint still works
    # and returns SSE-formatted data
    resp = client.post(
        "/v1/chat/completions/stream",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "model": "llama-3.1-8b-groq",
            "messages": [{"role": "user", "content": "Hello"}],
        },
    )
    assert resp.status_code == 200
    assert "text/event-stream" in resp.headers.get("content-type", "")


def test_stream_endpoint_sse_formatting(client):
    """SSE events are properly formatted with 'data: ' prefix and '\\n\\n' terminator."""
    token, _, _ = _register_and_login(client)
    resp = client.post(
        "/v1/chat/completions/stream",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "model": "llama-3.1-8b-groq",
            "messages": [{"role": "user", "content": "Hello"}],
        },
    )
    assert resp.status_code == 200
    body = resp.text
    # SSE events must start with 'data: ' and end with '\\n\\n'
    assert body.startswith("data: "), f"SSE body must start with 'data: ', got: {body[:80]}"
    assert body.endswith("\n\n"), f"SSE body must end with '\\n\\n', got: {body[-20:]}"
    # Must contain [DONE] terminator
    assert "[DONE]" in body, "SSE stream must contain [DONE] terminator"


def test_stream_endpoint_mock_labeled(client):
    """Mock streaming responses are clearly labeled as mock."""
    token, _, _ = _register_and_login(client)
    resp = client.post(
        "/v1/chat/completions/stream",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "model": "llama-3.1-8b-groq",
            "messages": [{"role": "user", "content": "Hello"}],
        },
    )
    assert resp.status_code == 200
    body = resp.text
    # Mock content should be labeled
    assert "[MOCK" in body, "Mock streaming response must be labeled [MOCK]"


def test_stream_unknown_model_rejected(client):
    """An unknown model on the streaming endpoint returns an SSE error."""
    token, _, _ = _register_and_login(client)
    resp = client.post(
        "/v1/chat/completions/stream",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "model": "nonexistent-model-xyz",
            "messages": [{"role": "user", "content": "Hello"}],
        },
    )
    assert resp.status_code == 200  # SSE endpoint returns 200 with error event
    body = resp.text
    assert "error" in body.lower() or "not registered" in body.lower(), \
        f"SSE error event should contain error info, got: {body[:200]}"


def test_stream_invalid_messages_rejected(client):
    """Invalid message format returns 422 on streaming endpoint."""
    token, _, _ = _register_and_login(client)
    resp = client.post(
        "/v1/chat/completions/stream",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "model": "llama-3.1-8b-groq",
            "messages": [{"role": "invalid-role", "content": "Hello"}],
        },
    )
    assert resp.status_code == 422


# ---------------------------------------------------------------------------
# SSE Gateway: route_inference_stream direct tests
# ---------------------------------------------------------------------------

import asyncio


@pytest.mark.asyncio
async def test_stream_gateway_mock_yields_done():
    """Mock streaming gateway yields properly formatted SSE chunks ending with [DONE]."""
    import v4.inference.gateway as gw
    chunks = []
    async for chunk in gw.route_inference_stream(
        model_id="llama-3.1-8b-groq",
        messages=[{"role": "user", "content": "Hello"}],
    ):
        chunks.append(chunk)
    assert len(chunks) > 0, "Mock streaming should yield at least one chunk"
    assert chunks[-1] == "data: [DONE]\n\n", f"Last chunk must be [DONE], got: {chunks[-1]}"
    # All chunks except [DONE] should start with 'data: '
    for chunk in chunks[:-1]:
        assert chunk.startswith("data: "), f"Chunk must start with 'data: ', got: {chunk[:80]}"


@pytest.mark.asyncio
async def test_stream_gateway_unknown_model_raises():
    """Unknown model raises InferenceError before any chunks yielded."""
    import v4.inference.gateway as gw
    with pytest.raises(InferenceError) as exc:
        async for _ in gw.route_inference_stream(
            model_id="nonexistent-model-xyz",
            messages=[{"role": "user", "content": "Hello"}],
        ):
            pass
    assert "not registered" in str(exc.value).lower()


@pytest.mark.asyncio
async def test_stream_gateway_missing_api_key_raises():
    """Missing provider API key raises InferenceError."""
    import v4.inference.gateway as gw
    os.environ["USE_REAL_INFERENCE"] = "true"
    os.environ.pop("GROQ_API_KEY", None)
    gw.USE_REAL_INFERENCE = True
    gw.GROQ_API_KEY = ""
    try:
        with pytest.raises(InferenceError) as exc:
            async for _ in gw.route_inference_stream(
                model_id="llama-3.1-8b-groq",
                messages=[{"role": "user", "content": "Hello"}],
            ):
                pass
        assert "not configured" in str(exc.value).lower()
    finally:
        os.environ["USE_REAL_INFERENCE"] = "false"
        gw.USE_REAL_INFERENCE = False
        gw.GROQ_API_KEY = ""


@pytest.mark.asyncio
async def test_stream_gateway_tenant_permission_enforced():
    """Tenant without model permission cannot stream."""
    import v4.inference.gateway as gw
    os.environ["USE_REAL_INFERENCE"] = "true"
    os.environ["GROQ_API_KEY"] = "gsk_test_key"
    gw.USE_REAL_INFERENCE = True
    gw.GROQ_API_KEY = "gsk_test_key"
    try:
        tenant = {
            "user_id": "user-1",
            "org_id": "org-a",
            "models": ["gpt-4o"],
            "budget_usd": 10.0,
            "spent_usd": 0.0,
            "rate_limit_rpm": 60,
            "_key_hash": "abc",
        }
        with pytest.raises(InferenceError) as exc:
            async for _ in gw.route_inference_stream(
                model_id="llama-3.1-8b-groq",
                messages=[{"role": "user", "content": "Hello"}],
                tenant=tenant,
            ):
                pass
        assert "not permitted" in str(exc.value).lower()
    finally:
        os.environ["USE_REAL_INFERENCE"] = "false"
        os.environ.pop("GROQ_API_KEY", None)
        gw.USE_REAL_INFERENCE = False
        gw.GROQ_API_KEY = ""


# ---------------------------------------------------------------------------
# Mock vs Real distinction (streaming)
# ---------------------------------------------------------------------------

def test_stream_mock_mode_is_mock(client):
    """In mock mode, streaming response provider is 'mock'."""
    import v4.inference.gateway as gw
    import asyncio

    async def _collect():
        chunks = []
        async for chunk in gw.route_inference_stream(
            model_id="llama-3.1-8b-groq",
            messages=[{"role": "user", "content": "Hello"}],
        ):
            chunks.append(chunk)
        return chunks

    chunks = asyncio.run(_collect())
    full = "".join(chunks)
    assert "[MOCK" in full, "Mock streaming content must be labeled [MOCK]"


# ---------------------------------------------------------------------------
# No fake completed response on provider failure
# ---------------------------------------------------------------------------

def test_stream_provider_error_no_fake_response(client):
    """When provider fails, no fake assistant content should be yielded."""
    import v4.inference.gateway as gw
    os.environ["USE_REAL_INFERENCE"] = "true"
    os.environ["GROQ_API_KEY"] = "gsk_test_key"
    gw.USE_REAL_INFERENCE = True
    gw.GROQ_API_KEY = "gsk_test_key"
    try:
        with patch.object(gw, "_call_openai_compat", new_callable=AsyncMock) as mock_call:
            mock_call.side_effect = gw.httpx.HTTPStatusError(
                "503 Service Unavailable", request=AsyncMock(), response=AsyncMock(status_code=503)
            )

            async def _collect():
                chunks = []
                try:
                    async for chunk in gw.route_inference_stream(
                        model_id="llama-3.1-8b-groq",
                        messages=[{"role": "user", "content": "Hello"}],
                    ):
                        chunks.append(chunk)
                except Exception:
                    pass  # Provider errors propagate as exceptions
                return chunks

            chunks = asyncio.run(_collect())
            # The key assertion: no fake assistant content should be yielded
            for chunk in chunks:
                if chunk.startswith("data: "):
                    try:
                        payload = json.loads(chunk[len("data: "):].strip())
                        delta = payload.get("choices", [{}])[0].get("delta", {})
                        assert not delta.get("content"), \
                            f"Provider failure must not yield fake content, got: {delta.get('content')}"
                    except (json.JSONDecodeError, KeyError):
                        pass
    finally:
        os.environ["USE_REAL_INFERENCE"] = "false"
        os.environ.pop("GROQ_API_KEY", None)
        gw.USE_REAL_INFERENCE = False
        gw.GROQ_API_KEY = ""


# ---------------------------------------------------------------------------
# Mock mode is active by default
# ---------------------------------------------------------------------------

def test_stream_mock_mode_active():
    """In test environment, USE_REAL_INFERENCE is false."""
    assert USE_REAL_INFERENCE is False
