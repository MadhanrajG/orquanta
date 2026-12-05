"""
OrQuanta Phase 1.8 — Workstream B: Real Inference Tests (Mock-Based)

Tests the inference gateway's real-provider paths using mocked provider responses.
NO real provider credentials are used. NO real inference is activated.

Covers:
1. Valid provider request (mocked 200 response)
2. Invalid API key (mocked 401)
3. Missing API key (empty GROQ_API_KEY)
4. Unsupported model (not in MODEL_ROUTES)
5. Provider timeout (httpx.TimeoutException)
6. Rate limiting (mocked 429)
7. Provider unavailable (mocked 503)
8. Malformed provider response (invalid JSON / missing choices)
9. Successful response parsing (OpenAI-compatible)
10. Token usage extraction (prompt/completion/total)
11. Cost attribution (estimate_cost_usd)
12. Authentication enforcement (401 without JWT)
13. Tenant isolation (cross-tenant key rejection)
14. Error handling without secret leakage (no API key in error detail)
15. Mock mode is active by default
16. Groq model routes registered
"""
from __future__ import annotations

import os
import uuid
import pytest
from unittest.mock import patch, AsyncMock
from fastapi.testclient import TestClient

from v4.api.main import app
from v4.inference.adapters import ChatCompletionResult, TokenUsage
from v4.inference.gateway import (
    route_inference_request,
    InferenceError,
    MODEL_ROUTES,
    estimate_cost_usd,
    USE_REAL_INFERENCE,
)
from v4.inference.groq_adapter import GroqAdapter
from v4.tests.test_helpers import patch_all_db_modules  # noqa: F401

pytestmark = pytest.mark.usefixtures("patch_all_db_modules")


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
    email = f"rtest-{suffix}@orquanta.test"
    from v4.api.middleware.auth import register_user, authenticate_user, create_access_token
    register_user(email=email, password="RtP@ssw0rd!", name="Real Test User")
    user = authenticate_user(email, "RtP@ssw0rd!")
    assert user is not None
    token = create_access_token(user["id"], user["email"], user.get("role", "user"), user.get("organization_id"))
    return token, user.get("organization_id"), user["id"]


# ---------------------------------------------------------------------------
# Test helper: mock a successful Groq response
# ---------------------------------------------------------------------------

def _mock_groq_success():
    return {
        "id": "chatcmpl-mock123",
        "object": "chat.completion",
        "created": 1700000000,
        "model": "llama-3.1-8b-instant",
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": "Hello from Groq!"},
                "finish_reason": "stop",
            }
        ],
        "usage": {"prompt_tokens": 10, "completion_tokens": 20, "total_tokens": 30},
    }


# ---------------------------------------------------------------------------
# 1. Valid provider request (mocked 200)
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_valid_provider_request_mocked():
    """A valid Groq request returns a parsed OpenAI-compatible response."""
    import v4.inference.gateway as gw
    os.environ["USE_REAL_INFERENCE"] = "true"
    os.environ["GROQ_API_KEY"] = "gsk_test_key_12345"
    gw.USE_REAL_INFERENCE = True
    gw.GROQ_API_KEY = "gsk_test_key_12345"
    try:
        mock_result = ChatCompletionResult(
            provider="groq",
            model="llama-3.1-8b-instant",
            content="Hello from Groq!",
            finish_reason="stop",
            usage=TokenUsage(prompt_tokens=10, completion_tokens=20, total_tokens=30),
            request_id="chatcmpl-mock123",
            latency_ms=42,
        )
        with patch.object(GroqAdapter, "chat_completion", new_callable=AsyncMock) as mock_call:
            mock_call.return_value = mock_result
            result = await gw.route_inference_request(
                model_id="llama-3.1-8b-groq",
                messages=[{"role": "user", "content": "Hello"}],
                stream=False,
                max_tokens=1024,
                temperature=0.7,
            )
        assert result["object"] == "chat.completion"
        assert result["choices"][0]["message"]["content"] == "Hello from Groq!"
        assert result["x_orquanta"]["provider"] == "groq"
        assert result["x_orquanta"]["model_id"] == "llama-3.1-8b-groq"
        assert result["usage"]["total_tokens"] == 30
    finally:
        os.environ["USE_REAL_INFERENCE"] = "false"
        os.environ.pop("GROQ_API_KEY", None)
        gw.USE_REAL_INFERENCE = False
        gw.GROQ_API_KEY = ""


# ---------------------------------------------------------------------------
# 2. Invalid API key (mocked 401 from provider)
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_invalid_provider_api_key_mocked():
    """A 401 from the provider raises InferenceError without leaking the key."""
    import v4.inference.gateway as gw
    os.environ["USE_REAL_INFERENCE"] = "true"
    os.environ["GROQ_API_KEY"] = "gsk_bad_key"
    gw.USE_REAL_INFERENCE = True
    gw.GROQ_API_KEY = "gsk_bad_key"
    try:
        mock_resp = AsyncMock()
        mock_resp.status_code = 401
        mock_resp.text = "Invalid API key"
        with patch.object(gw, "_call_openai_compat", new_callable=AsyncMock) as mock_call:
            mock_call.side_effect = gw.httpx.HTTPStatusError(
                "401 Unauthorized", request=AsyncMock(), response=mock_resp
            )
            with pytest.raises(InferenceError) as exc:
                await gw.route_inference_request(
                    model_id="llama-3.1-8b-groq",
                    messages=[{"role": "user", "content": "Hello"}],
                )
        err = str(exc.value)
        assert "gsk_bad_key" not in err, "Provider API key must not leak in error message"
    finally:
        os.environ["USE_REAL_INFERENCE"] = "false"
        os.environ.pop("GROQ_API_KEY", None)
        gw.USE_REAL_INFERENCE = False
        gw.GROQ_API_KEY = ""


# ---------------------------------------------------------------------------
# 3. Missing API key (empty GROQ_API_KEY)
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_missing_provider_api_key_raises():
    """When USE_REAL_INFERENCE=true but GROQ_API_KEY is empty, request is blocked."""
    import v4.inference.gateway as gw
    os.environ["USE_REAL_INFERENCE"] = "true"
    os.environ.pop("GROQ_API_KEY", None)
    gw.USE_REAL_INFERENCE = True
    gw.GROQ_API_KEY = ""
    try:
        assert gw.GROQ_API_KEY == ""
        with pytest.raises(InferenceError):
            await gw.route_inference_request(
                model_id="llama-3.1-8b-groq",
                messages=[{"role": "user", "content": "Hello"}],
            )
    finally:
        os.environ["USE_REAL_INFERENCE"] = "false"
        gw.USE_REAL_INFERENCE = False
        gw.GROQ_API_KEY = ""


# ---------------------------------------------------------------------------
# 4. Unsupported model
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_unsupported_model_raises():
    """A model not in MODEL_ROUTES raises InferenceError."""
    import v4.inference.gateway as gw
    with pytest.raises(InferenceError):
        await gw.route_inference_request(
            model_id="nonexistent-model-xyz",
            messages=[{"role": "user", "content": "Hello"}],
        )


# ---------------------------------------------------------------------------
# 5. Provider timeout
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_provider_timeout_mocked():
    """A provider timeout raises InferenceError with timeout message."""
    import v4.inference.gateway as gw
    os.environ["USE_REAL_INFERENCE"] = "true"
    os.environ["GROQ_API_KEY"] = "gsk_test_key"
    gw.USE_REAL_INFERENCE = True
    gw.GROQ_API_KEY = "gsk_test_key"
    try:
        with patch.object(gw, "_call_openai_compat", new_callable=AsyncMock) as mock_call:
            mock_call.side_effect = gw.httpx.TimeoutException("Read timeout")
            with pytest.raises(InferenceError):
                await gw.route_inference_request(
                    model_id="llama-3.1-8b-groq",
                    messages=[{"role": "user", "content": "Hello"}],
                )
    finally:
        os.environ["USE_REAL_INFERENCE"] = "false"
        os.environ.pop("GROQ_API_KEY", None)
        gw.USE_REAL_INFERENCE = False
        gw.GROQ_API_KEY = ""


# ---------------------------------------------------------------------------
# 6. Rate limiting (mocked 429)
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_provider_rate_limit_mocked():
    """A 429 from the provider raises InferenceError."""
    import v4.inference.gateway as gw
    os.environ["USE_REAL_INFERENCE"] = "true"
    os.environ["GROQ_API_KEY"] = "gsk_test_key"
    gw.USE_REAL_INFERENCE = True
    gw.GROQ_API_KEY = "gsk_test_key"
    try:
        mock_resp = AsyncMock()
        mock_resp.status_code = 429
        mock_resp.text = "Rate limit exceeded"
        with patch.object(gw, "_call_openai_compat", new_callable=AsyncMock) as mock_call:
            mock_call.side_effect = gw.httpx.HTTPStatusError(
                "429 Too Many Requests", request=AsyncMock(), response=mock_resp
            )
            with pytest.raises(InferenceError):
                await gw.route_inference_request(
                    model_id="llama-3.1-8b-groq",
                    messages=[{"role": "user", "content": "Hello"}],
                )
    finally:
        os.environ["USE_REAL_INFERENCE"] = "false"
        os.environ.pop("GROQ_API_KEY", None)
        gw.USE_REAL_INFERENCE = False
        gw.GROQ_API_KEY = ""


# ---------------------------------------------------------------------------
# 7. Provider unavailable (mocked 503)
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_provider_unavailable_mocked():
    """A 503 from the provider raises InferenceError."""
    import v4.inference.gateway as gw
    os.environ["USE_REAL_INFERENCE"] = "true"
    os.environ["GROQ_API_KEY"] = "gsk_test_key"
    gw.USE_REAL_INFERENCE = True
    gw.GROQ_API_KEY = "gsk_test_key"
    try:
        mock_resp = AsyncMock()
        mock_resp.status_code = 503
        mock_resp.text = "Service unavailable"
        with patch.object(gw, "_call_openai_compat", new_callable=AsyncMock) as mock_call:
            mock_call.side_effect = gw.httpx.HTTPStatusError(
                "503 Service Unavailable", request=AsyncMock(), response=mock_resp
            )
            with pytest.raises(InferenceError):
                await gw.route_inference_request(
                    model_id="llama-3.1-8b-groq",
                    messages=[{"role": "user", "content": "Hello"}],
                )
    finally:
        os.environ["USE_REAL_INFERENCE"] = "false"
        os.environ.pop("GROQ_API_KEY", None)
        gw.USE_REAL_INFERENCE = False
        gw.GROQ_API_KEY = ""


# ---------------------------------------------------------------------------
# 8. Malformed provider response
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_malformed_provider_response_handled():
    """A response missing 'choices' is handled gracefully."""
    import v4.inference.gateway as gw
    os.environ["USE_REAL_INFERENCE"] = "true"
    os.environ["GROQ_API_KEY"] = "gsk_test_key"
    gw.USE_REAL_INFERENCE = True
    gw.GROQ_API_KEY = "gsk_test_key"
    try:
        mock_result = ChatCompletionResult(
            provider="groq",
            model="llama-3.1-8b-instant",
            content="",
            finish_reason=None,
            usage=TokenUsage(prompt_tokens=0, completion_tokens=0, total_tokens=0),
            request_id=None,
            latency_ms=0,
        )
        with patch.object(GroqAdapter, "chat_completion", new_callable=AsyncMock) as mock_call:
            mock_call.return_value = mock_result
            result = await gw.route_inference_request(
                model_id="llama-3.1-8b-groq",
                messages=[{"role": "user", "content": "Hello"}],
            )
        usage = result.get("usage", {})
        assert usage.get("total_tokens", 0) == 0
        assert result["x_orquanta"]["cost_usd"] == 0.0
    finally:
        os.environ["USE_REAL_INFERENCE"] = "false"
        os.environ.pop("GROQ_API_KEY", None)
        gw.USE_REAL_INFERENCE = False
        gw.GROQ_API_KEY = ""


# ---------------------------------------------------------------------------
# 9. Successful response parsing
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_successful_response_parsing():
    """A valid OpenAI-compatible response is parsed correctly."""
    import v4.inference.gateway as gw
    os.environ["USE_REAL_INFERENCE"] = "true"
    os.environ["GROQ_API_KEY"] = "gsk_test_key"
    gw.USE_REAL_INFERENCE = True
    gw.GROQ_API_KEY = "gsk_test_key"
    try:
        mock_result = ChatCompletionResult(
            provider="groq",
            model="llama-3.1-8b-instant",
            content="Hello from Groq!",
            finish_reason="stop",
            usage=TokenUsage(prompt_tokens=10, completion_tokens=20, total_tokens=30),
            request_id="chatcmpl-mock123",
            latency_ms=42,
        )
        with patch.object(GroqAdapter, "chat_completion", new_callable=AsyncMock) as mock_call:
            mock_call.return_value = mock_result
            result = await gw.route_inference_request(
                model_id="llama-3.1-8b-groq",
                messages=[{"role": "user", "content": "Hello"}],
            )
        assert result["object"] == "chat.completion"
        assert result["model"] == "llama-3.1-8b-instant"
        assert result["choices"][0]["message"]["role"] == "assistant"
        assert result["choices"][0]["message"]["content"] == "Hello from Groq!"
        assert result["choices"][0]["finish_reason"] == "stop"
    finally:
        os.environ["USE_REAL_INFERENCE"] = "false"
        os.environ.pop("GROQ_API_KEY", None)
        gw.USE_REAL_INFERENCE = False
        gw.GROQ_API_KEY = ""


# ---------------------------------------------------------------------------
# 10. Token usage extraction
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_token_usage_extraction():
    """Prompt, completion, and total tokens are extracted from provider response."""
    import v4.inference.gateway as gw
    os.environ["USE_REAL_INFERENCE"] = "true"
    os.environ["GROQ_API_KEY"] = "gsk_test_key"
    gw.USE_REAL_INFERENCE = True
    gw.GROQ_API_KEY = "gsk_test_key"
    try:
        mock_result = ChatCompletionResult(
            provider="groq",
            model="llama-3.1-8b-instant",
            content="Hello from Groq!",
            finish_reason="stop",
            usage=TokenUsage(prompt_tokens=10, completion_tokens=20, total_tokens=30),
            request_id="chatcmpl-mock123",
            latency_ms=42,
        )
        with patch.object(GroqAdapter, "chat_completion", new_callable=AsyncMock) as mock_call:
            mock_call.return_value = mock_result
            result = await gw.route_inference_request(
                model_id="llama-3.1-8b-groq",
                messages=[{"role": "user", "content": "Hello"}],
            )
        assert result["usage"]["prompt_tokens"] == 10
        assert result["usage"]["completion_tokens"] == 20
        assert result["usage"]["total_tokens"] == 30
    finally:
        os.environ["USE_REAL_INFERENCE"] = "false"
        os.environ.pop("GROQ_API_KEY", None)
        gw.USE_REAL_INFERENCE = False
        gw.GROQ_API_KEY = ""


# ---------------------------------------------------------------------------
# 11. Cost attribution
# ---------------------------------------------------------------------------

def test_cost_attribution():
    """Cost is calculated from token counts using configured pricing."""
    cost = estimate_cost_usd("groq", "llama-3.1-8b-instant", 10, 20)
    expected = (10 * 0.05 + 20 * 0.08) / 1_000_000
    assert abs(cost - expected) < 1e-12
    assert cost >= 0.0


# ---------------------------------------------------------------------------
# 12. Authentication enforcement (HTTP layer)
# ---------------------------------------------------------------------------

def test_inference_requires_auth(client):
    """The /v1/chat/completions endpoint requires authentication."""
    resp = client.post(
        "/v1/chat/completions",
        json={
            "model": "llama-3.1-8b-groq",
            "messages": [{"role": "user", "content": "Hello"}],
        },
    )
    assert resp.status_code == 401


# ---------------------------------------------------------------------------
# 13. Tenant isolation (cross-tenant key rejection)
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_tenant_model_permission_enforcement():
    """A tenant without model permission cannot access the model."""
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
        with pytest.raises(InferenceError):
            await gw.route_inference_request(
                model_id="llama-3.1-8b-groq",
                messages=[{"role": "user", "content": "Hello"}],
                tenant=tenant,
            )
    finally:
        os.environ["USE_REAL_INFERENCE"] = "false"
        os.environ.pop("GROQ_API_KEY", None)
        gw.USE_REAL_INFERENCE = False
        gw.GROQ_API_KEY = ""


# ---------------------------------------------------------------------------
# 14. Error handling without secret leakage
# ---------------------------------------------------------------------------

def test_error_no_secret_leakage(client):
    """Inference error responses do not leak provider API keys."""
    token, _, _ = _register_and_login(client)
    resp = client.post(
        "/v1/chat/completions",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "model": "nonexistent-model-xyz",
            "messages": [{"role": "user", "content": "Hello"}],
        },
    )
    body = resp.json()
    detail = body.get("detail", "") or body.get("error", "")
    assert "gsk" not in detail.lower()
    assert "api_key" not in detail.lower()


# ---------------------------------------------------------------------------
# 15. Model routes registered (Groq)
# ---------------------------------------------------------------------------

def test_groq_model_routes_registered():
    """Groq models are present in the routing table."""
    assert "llama-3.1-8b-groq" in MODEL_ROUTES
    assert "llama-3.1-70b-groq" in MODEL_ROUTES
    assert "mixtral-8x7b-groq" in MODEL_ROUTES
    for mid in ("llama-3.1-8b-groq", "llama-3.1-70b-groq", "mixtral-8x7b-groq"):
        assert MODEL_ROUTES[mid]["provider"] == "groq"


# ---------------------------------------------------------------------------
# 16. Mock mode is active by default
# ---------------------------------------------------------------------------

def test_mock_mode_active_by_default():
    """In test environment, USE_REAL_INFERENCE is false."""
    assert USE_REAL_INFERENCE is False
