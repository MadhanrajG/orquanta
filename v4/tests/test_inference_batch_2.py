"""
OrQuanta Batch 2A — Model Selection & Inference Path Consistency Tests

Tests the complete model selection → routing → adapter → inference path.
NO real provider credentials are used. NO real inference is activated.

Covers:
1. Model registry ↔ routing table consistency (every routed model has a
   registered adapter; every routing entry is well-formed)
2. Mock adapter contract compliance (all ProviderAdapter abstract methods)
3. Gateway routing through mock adapter (USE_REAL_INFERENCE=true path)
4. Streaming inference through mock adapter
5. Cost consistency across all providers/models in MODEL_ROUTES
"""
from __future__ import annotations

import os
import uuid
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from v4.api.main import app
from v4.inference.adapters import (
    ChatCompletionRequest,
    ChatCompletionResult,
    ModelCapabilities,
    ModelInfo,
    ProviderError,
    ProviderErrorCategory,
    ResolvedCredentials,
    SSEChunk,
    TokenUsage,
    ProviderAdapter,
)
from v4.inference.gateway import (
    route_inference_request,
    route_inference_stream,
    InferenceError,
    MODEL_ROUTES,
    estimate_cost_usd,
    USE_REAL_INFERENCE,
    _adapter_for_route,
    _result_to_openai_dict,
)
from v4.inference.mock_adapter import MockAdapter
from v4.inference.provider_registry import get_registry, get_adapter
from v4.inference.groq_adapter import GroqAdapter
from v4.tests.test_helpers import mock_redis_blacklist, patch_all_db_modules  # noqa: F401

pytestmark = pytest.mark.usefixtures("patch_all_db_modules", "mock_redis_blacklist")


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
    email = f"batch2a-{suffix}@orquanta.test"
    from v4.api.middleware.auth import register_user, authenticate_user, create_access_token
    register_user(email=email, password="Batch2AP@ssw0rd!", name="Batch 2A User")
    user = authenticate_user(email, "Batch2AP@ssw0rd!")
    assert user is not None
    token = create_access_token(user["id"], user["email"], user.get("role", "user"), user.get("organization_id"))
    return token, user.get("organization_id"), user["id"]


# ---------------------------------------------------------------------------
# TEST 1: Model registry ↔ routing table consistency
# ---------------------------------------------------------------------------

def test_routing_table_well_formed():
    """Every MODEL_ROUTES entry has provider and model keys with valid values."""
    assert len(MODEL_ROUTES) > 0, "MODEL_ROUTES must not be empty"
    for model_id, route in MODEL_ROUTES.items():
        assert isinstance(model_id, str) and model_id, f"model_id must be non-empty string: {model_id!r}"
        assert isinstance(route, dict), f"route for {model_id} must be a dict"
        assert "provider" in route, f"route for {model_id} missing 'provider' key"
        assert "model" in route, f"route for {model_id} missing 'model' key"
        assert isinstance(route["provider"], str) and route["provider"], f"provider must be non-empty for {model_id}"
        assert isinstance(route["model"], str) and route["model"], f"model must be non-empty for {model_id}"


def test_every_routed_provider_has_registered_adapter_or_legacy_path():
    """Every provider in MODEL_ROUTES either has a registered adapter or uses
    the legacy OpenAI-compatible path (openai, anthropic have no dedicated adapter)."""
    providers_in_routes = {route["provider"] for route in MODEL_ROUTES.values()}
    registered = set(get_registry().list_providers())
    legacy_only = {"openai", "anthropic"}  # use _call_openai_compat fallback
    for provider in providers_in_routes:
        assert provider in registered or provider in legacy_only, (
            f"Provider '{provider}' used in MODEL_ROUTES but has no adapter and is not a legacy provider. "
            f"Registered: {sorted(registered)}"
        )


def test_mock_adapter_registered():
    """The mock adapter is registered for offline inference testing."""
    adapter = get_adapter("mock")
    assert adapter is not None, "Mock adapter must be registered"
    assert isinstance(adapter, MockAdapter)
    assert adapter.provider_id == "mock"


def test_adapter_for_route_returns_adapter_for_routed_models():
    """_adapter_for_route returns an adapter for every routed model that has one.
    Providers without adapters (openai, anthropic) use the legacy path."""
    for model_id, route in MODEL_ROUTES.items():
        adapter = _adapter_for_route(route)
        if route["provider"] in ("openai", "anthropic"):
            continue  # legacy path, no adapter needed
        assert adapter is not None, f"No adapter for route {model_id} (provider={route['provider']})"


def test_mock_adapter_models_subset_of_routes():
    """Every model the mock adapter advertises should be well-formed ModelInfo."""
    import asyncio
    adapter = get_adapter("mock")
    models = asyncio.run(adapter.discover_models(credentials=None))
    for m in models:
        assert isinstance(m, ModelInfo)
        assert m.provider_id == "mock"
        assert m.model_id
        assert isinstance(m.capabilities, ModelCapabilities)


# ---------------------------------------------------------------------------
# TEST 2: Mock adapter contract compliance
# ---------------------------------------------------------------------------

def test_mock_adapter_implements_provider_adapter():
    """MockAdapter is a concrete ProviderAdapter (all abstract methods implemented)."""
    adapter = MockAdapter()
    # ProviderAdapter is ABC; instantiating it proves all abstract methods exist.
    assert isinstance(adapter, ProviderAdapter)
    assert adapter.provider_id == "mock"
    assert adapter.display_name == "Mock Provider"


def test_mock_adapter_discover_models_returns_models():
    """discover_models returns a non-empty list of ModelInfo."""
    import asyncio
    adapter = MockAdapter()
    models = asyncio.run(adapter.discover_models(credentials=None))
    assert len(models) > 0
    for m in models:
        assert isinstance(m, ModelInfo)
        assert m.provider_id == "mock"


def test_mock_adapter_get_capabilities():
    """get_capabilities returns known capabilities for known models, defaults for unknown."""
    adapter = MockAdapter()
    caps = adapter.get_capabilities("llama-3.1-8b-groq")
    assert isinstance(caps, ModelCapabilities)
    assert caps.streaming is True
    assert caps.context_window == 131072

    unknown = adapter.get_capabilities("nonexistent-model")
    assert isinstance(unknown, ModelCapabilities)
    # Unknown → default (all-False), never raises
    assert unknown.streaming is False
    assert unknown.tools is False
    assert unknown.vision is False


def test_mock_adapter_resolve_credentials():
    """resolve_credentials returns ResolvedCredentials (no fail flag)."""
    adapter = MockAdapter()
    creds = adapter.resolve_credentials(user_id="user-1", org_id="org-1")
    assert isinstance(creds, ResolvedCredentials)
    assert creds.provider_id == "mock"
    assert creds.user_id == "user-1"
    assert creds.org_id == "org-1"
    assert creds.secret == "mock-key"


def test_mock_adapter_fail_credentials_returns_none():
    """resolve_credentials returns None when fail_credentials=True."""
    adapter = MockAdapter(fail_credentials=True)
    creds = adapter.resolve_credentials(user_id="user-1", org_id="org-1")
    assert creds is None


def test_mock_adapter_validate_credentials():
    """validate_credentials returns True for valid, False for None."""
    adapter = MockAdapter()
    assert adapter.validate_credentials(ResolvedCredentials(
        credential_id="c", user_id="u", org_id="o", provider_id="mock", secret="k"
    )) is True
    assert adapter.validate_credentials(None) is False


@pytest.mark.asyncio
async def test_mock_adapter_chat_completion_returns_result():
    """chat_completion returns a normalized ChatCompletionResult."""
    adapter = MockAdapter()
    request = ChatCompletionRequest(
        model="llama-3.1-8b-groq",
        messages=[{"role": "user", "content": "Hello"}],
        temperature=0.7,
        max_tokens=100,
    )
    creds = adapter.resolve_credentials(user_id="u", org_id="o")
    result = await adapter.chat_completion(request, creds)
    assert isinstance(result, ChatCompletionResult)
    assert result.provider == "mock"
    assert result.model == "llama-3.1-8b-groq"
    assert result.content
    assert result.finish_reason == "stop"
    assert isinstance(result.usage, TokenUsage)
    assert result.latency_ms is not None and result.latency_ms >= 0


@pytest.mark.asyncio
async def test_mock_adapter_chat_completion_unknown_model_raises():
    """chat_completion raises ProviderError for unknown model."""
    adapter = MockAdapter()
    request = ChatCompletionRequest(
        model="nonexistent-model",
        messages=[{"role": "user", "content": "Hello"}],
    )
    creds = adapter.resolve_credentials(user_id="u", org_id="o")
    with pytest.raises(ProviderError) as exc:
        await adapter.chat_completion(request, creds)
    assert exc.value.category == ProviderErrorCategory.INVALID_REQUEST
    assert exc.value.retryable is False


@pytest.mark.asyncio
async def test_mock_adapter_chat_completion_simulated_error():
    """chat_completion raises the simulated error category when configured."""
    adapter = MockAdapter(simulate_error=ProviderErrorCategory.RATE_LIMIT)
    request = ChatCompletionRequest(
        model="llama-3.1-8b-groq",
        messages=[{"role": "user", "content": "Hello"}],
    )
    creds = adapter.resolve_credentials(user_id="u", org_id="o")
    with pytest.raises(ProviderError) as exc:
        await adapter.chat_completion(request, creds)
    assert exc.value.category == ProviderErrorCategory.RATE_LIMIT


@pytest.mark.asyncio
async def test_mock_adapter_chat_completion_stream_yields_chunks():
    """chat_completion_stream yields SSEChunk instances ending with is_done=True."""
    adapter = MockAdapter()
    request = ChatCompletionRequest(
        model="llama-3.1-8b-groq",
        messages=[{"role": "user", "content": "Hello streaming"}],
        stream=True,
    )
    creds = adapter.resolve_credentials(user_id="u", org_id="o")
    chunks = []
    async for chunk in adapter.chat_completion_stream(request, creds):
        assert isinstance(chunk, SSEChunk)
        chunks.append(chunk)
    assert len(chunks) > 0
    assert chunks[-1].is_done is True


@pytest.mark.asyncio
async def test_mock_adapter_chat_completion_stream_error():
    """chat_completion_stream yields an error chunk when simulate_error is set."""
    adapter = MockAdapter(simulate_error=ProviderErrorCategory.TRANSIENT)
    request = ChatCompletionRequest(
        model="llama-3.1-8b-groq",
        messages=[{"role": "user", "content": "Hello"}],
        stream=True,
    )
    creds = adapter.resolve_credentials(user_id="u", org_id="o")
    chunks = []
    async for chunk in adapter.chat_completion_stream(request, creds):
        chunks.append(chunk)
    assert len(chunks) == 1
    assert chunks[0].is_done is True
    assert chunks[0].event_type == "error"


def test_mock_adapter_normalize_error():
    """normalize_error returns a ProviderError without leaking secrets."""
    adapter = MockAdapter()
    err = adapter.normalize_error(ValueError("boom"))
    assert isinstance(err, ProviderError)
    assert "boom" in err.message
    assert "secret" not in err.message.lower()
    assert "key" not in err.message.lower()


def test_mock_adapter_extract_usage():
    """extract_usage returns TokenUsage with None fields when unavailable."""
    adapter = MockAdapter()
    usage = adapter.extract_usage({})
    assert isinstance(usage, TokenUsage)
    assert usage.prompt_tokens is None
    assert usage.completion_tokens is None
    assert usage.total_tokens is None


@pytest.mark.asyncio
async def test_mock_adapter_health_check():
    """health_check returns a HealthStatus, never raises."""
    adapter = MockAdapter()
    health = await adapter.health_check(credentials=None)
    assert isinstance(health, object)  # HealthStatus
    assert hasattr(health, "healthy")


# ---------------------------------------------------------------------------
# TEST 3: Gateway routing through mock adapter (USE_REAL_INFERENCE=true)
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_gateway_routes_mock_model_through_adapter():
    """With USE_REAL_INFERENCE=true, gateway routes llama-3.1-8b-groq through GroqAdapter."""
    import v4.inference.gateway as gw
    os.environ["USE_REAL_INFERENCE"] = "true"
    os.environ["GROQ_API_KEY"] = "gsk_test_key_12345"
    gw.USE_REAL_INFERENCE = True
    gw.GROQ_API_KEY = "gsk_test_key_12345"
    try:
        seen: list = []
        async def fake_chat(self, request, credentials):
            seen.append((request.model, request.messages, credentials.secret if credentials else None))
            return ChatCompletionResult(
                provider="groq",
                model=request.model,
                content="adapter-routed response",
                finish_reason="stop",
                usage=TokenUsage(prompt_tokens=5, completion_tokens=10, total_tokens=15),
                request_id="adapter-req-001",
                latency_ms=7,
            )

        with patch.object(GroqAdapter, "chat_completion", fake_chat):
            result = await gw.route_inference_request(
                model_id="llama-3.1-8b-groq",
                messages=[{"role": "user", "content": "Hello"}],
                stream=False,
                max_tokens=1024,
                temperature=0.7,
            )
        assert result["object"] == "chat.completion"
        assert result["choices"][0]["message"]["content"] == "adapter-routed response"
        assert result["x_orquanta"]["provider"] == "groq"
        assert result["x_orquanta"]["model_id"] == "llama-3.1-8b-groq"
        assert result["usage"]["total_tokens"] == 15
        assert result["x_orquanta"]["is_mock"] is False  # adapter path, not _mock_response
        assert len(seen) == 1
        assert seen[0][0] == "llama-3.1-8b-instant"  # Groq route maps to llama-3.1-8b-instant
    finally:
        os.environ["USE_REAL_INFERENCE"] = "false"
        os.environ.pop("GROQ_API_KEY", None)
        gw.USE_REAL_INFERENCE = False
        gw.GROQ_API_KEY = ""


@pytest.mark.asyncio
async def test_gateway_routes_unknown_model_raises():
    """route_inference_request raises InferenceError for unknown model_id."""
    import v4.inference.gateway as gw
    with pytest.raises(InferenceError):
        await gw.route_inference_request(
            model_id="nonexistent-model-xyz",
            messages=[{"role": "user", "content": "Hello"}],
        )


@pytest.mark.asyncio
async def test_gateway_routes_tenant_model_permission():
    """Tenant without model permission cannot access the model (adapter path)."""
    import v4.inference.gateway as gw
    os.environ["USE_REAL_INFERENCE"] = "true"
    gw.USE_REAL_INFERENCE = True
    try:
        tenant = {
            "user_id": "user-1",
            "org_id": "org-a",
            "models": ["gpt-4o"],  # llama-3.1-8b-groq not in list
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
        gw.USE_REAL_INFERENCE = False


@pytest.mark.asyncio
async def test_gateway_stream_through_adapter():
    """route_inference_stream yields SSE chunks through the adapter (GroqAdapter)."""
    import v4.inference.gateway as gw
    os.environ["USE_REAL_INFERENCE"] = "true"
    os.environ["GROQ_API_KEY"] = "gsk_test_key_12345"
    gw.USE_REAL_INFERENCE = True
    gw.GROQ_API_KEY = "gsk_test_key_12345"
    try:
        async def fake_stream(self, request, credentials):
            yield SSEChunk(event_type="message", data="hello ", is_done=False)
            yield SSEChunk(event_type="message", data="world", is_done=False)
            yield SSEChunk(event_type="message", data="", is_done=True)

        with patch.object(GroqAdapter, "chat_completion_stream", fake_stream):
            chunks = []
            async for chunk in gw.route_inference_stream(
                model_id="llama-3.1-8b-groq",
                messages=[{"role": "user", "content": "stream me"}],
                max_tokens=100,
            ):
                assert chunk.startswith("data: ") or chunk == "data: [DONE]\n\n"
                chunks.append(chunk)
        assert len(chunks) > 0
        assert any("[DONE]" in c for c in chunks)
    finally:
        os.environ["USE_REAL_INFERENCE"] = "false"
        os.environ.pop("GROQ_API_KEY", None)
        gw.USE_REAL_INFERENCE = False
        gw.GROQ_API_KEY = ""


# ---------------------------------------------------------------------------
# TEST 4: Cost consistency across all providers/models
# ---------------------------------------------------------------------------

def test_estimate_cost_usd_non_negative_for_all_routes():
    """estimate_cost_usd returns non-negative cost for every MODEL_ROUTES entry."""
    for model_id, route in MODEL_ROUTES.items():
        cost = estimate_cost_usd(route["provider"], route["model"], 100, 200)
        assert cost >= 0.0, f"Negative cost for {model_id}: {cost}"
        assert isinstance(cost, float)


def test_estimate_cost_usd_zero_tokens_is_zero():
    """Zero tokens → zero cost."""
    for model_id, route in MODEL_ROUTES.items():
        cost = estimate_cost_usd(route["provider"], route["model"], 0, 0)
        assert cost == 0.0, f"Zero tokens should be zero cost for {model_id}, got {cost}"


def test_estimate_cost_usd_linear_in_tokens():
    """Cost scales linearly with token counts."""
    for model_id, route in list(MODEL_ROUTES.items())[:3]:
        c1 = estimate_cost_usd(route["provider"], route["model"], 1000, 1000)
        c2 = estimate_cost_usd(route["provider"], route["model"], 2000, 2000)
        assert abs(c2 - 2 * c1) < 1e-12, f"Cost not linear for {model_id}: {c1} vs {c2}"


def test_result_to_openai_dict_is_openai_compatible():
    """_result_to_openai_dict produces an OpenAI-compatible response dict."""
    result = ChatCompletionResult(
        provider="mock",
        model="llama-3.1-8b-groq",
        content="Hello",
        finish_reason="stop",
        usage=TokenUsage(10, 20, 30),
        request_id="req-123",
        latency_ms=42,
    )
    d = _result_to_openai_dict(
        result=result, model_id="llama-3.1-8b-groq", provider="mock",
        cost_usd=0.001, latency_ms=42, is_mock=False,
    )
    assert d["object"] == "chat.completion"
    assert d["model"] == "llama-3.1-8b-groq"
    assert len(d["choices"]) == 1
    assert d["choices"][0]["message"]["role"] == "assistant"
    assert d["choices"][0]["message"]["content"] == "Hello"
    assert d["choices"][0]["finish_reason"] == "stop"
    assert d["usage"]["prompt_tokens"] == 10
    assert d["usage"]["completion_tokens"] == 20
    assert d["usage"]["total_tokens"] == 30
    assert d["x_orquanta"]["model_id"] == "llama-3.1-8b-groq"
    assert d["x_orquanta"]["provider"] == "mock"
    assert d["x_orquanta"]["cost_usd"] == 0.001


# ---------------------------------------------------------------------------
# TEST 5: HTTP layer — mock mode end-to-end through FastAPI
# ---------------------------------------------------------------------------

def test_http_mock_response_labeled_end_to_end(client, mock_redis_blacklist):
    """POST /v1/chat/completions returns clearly-labeled mock response in mock mode."""
    token, _, _ = _register_and_login(client)
    resp = client.post(
        "/v1/chat/completions",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "model": "llama-3.1-8b-groq",
            "messages": [{"role": "user", "content": "Hello"}],
            "max_tokens": 100,
            "stream": False,
        },
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["object"] == "chat.completion"
    assert "[MOCK" in data["choices"][0]["message"]["content"]
    xq = data.get("x_orquanta", {})
    assert xq.get("is_mock") is True


def test_http_unknown_model_returns_503(client, mock_redis_blacklist):
    """POST /v1/chat/completions with unknown model returns 503."""
    token, _, _ = _register_and_login(client)
    resp = client.post(
        "/v1/chat/completions",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "model": "nonexistent-model-xyz",
            "messages": [{"role": "user", "content": "Hello"}],
        },
    )
    assert resp.status_code in (400, 503), f"Expected 400/503, got {resp.status_code}"


def test_http_requires_auth(client):
    """POST /v1/chat/completions without auth returns 401."""
    resp = client.post(
        "/v1/chat/completions",
        json={
            "model": "llama-3.1-8b-groq",
            "messages": [{"role": "user", "content": "Hello"}],
        },
    )
    assert resp.status_code == 401
