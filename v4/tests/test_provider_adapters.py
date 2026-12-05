"""
OrQuanta Phase 2B.1 — Provider Adapter Foundation Tests

Covers:
1. Adapter interface compliance (all abstract methods implemented)
2. Mock non-streaming completion
3. Mock streaming completion
4. Normalized response conversion
5. Token usage normalization
6. Provider error normalization
7. Missing credentials
8. Provider unavailable
9. Timeout handling
10. Rate-limit handling
11. Unsupported model handling
12. Gateway integration (adapter path)
13. Existing API compatibility (gateway-level, no HTTP server)
14. Existing usage recording compatibility (x_orquanta provider flag)
15. Regression tests for existing provider behavior

All tests run without real provider credentials or external network access.
"""
from __future__ import annotations

import json
import os
import asyncio
from unittest.mock import AsyncMock, patch

import httpx
import pytest

from v4.inference.adapters import (
    ChatCompletionRequest,
    ChatCompletionResult,
    HealthStatus,
    ModelCapabilities,
    ModelInfo,
    ProviderCredentials,
    ProviderError,
    ProviderErrorCategory,
    SSEChunk,
    TokenUsage,
    ProviderAdapter,
)
from v4.inference.gateway import (
    InferenceError,
    MODEL_ROUTES,
    USE_REAL_INFERENCE,
    _adapter_for_route,
    _result_to_openai_dict,
    route_inference_request,
    route_inference_stream,
)
from v4.inference.groq_adapter import GroqAdapter
from v4.inference.mock_adapter import MockAdapter
from v4.inference.provider_registry import get_registry, register_adapter, get_adapter
from v4.tests.test_helpers import patch_all_db_modules  # noqa: F401

pytestmark = pytest.mark.usefixtures("patch_all_db_modules")


# ---------------------------------------------------------------------------
# 1. Adapter interface compliance
# ---------------------------------------------------------------------------

def test_adapter_interface_is_abstract():
    """ProviderAdapter cannot be instantiated directly."""
    with pytest.raises(TypeError):
        ProviderAdapter()


def test_groq_adapter_implements_interface():
    """GroqAdapter implements all abstract methods of ProviderAdapter."""
    adapter = GroqAdapter()
    assert adapter.provider_id == "groq"
    assert adapter.display_name == "Groq"
    assert callable(adapter.discover_models)
    assert callable(adapter.get_capabilities)
    assert callable(adapter.resolve_credentials)
    assert callable(adapter.validate_credentials)
    assert callable(adapter.chat_completion)
    assert callable(adapter.chat_completion_stream)
    assert callable(adapter.normalize_error)
    assert callable(adapter.extract_usage)
    assert callable(adapter.health_check)


def test_mock_adapter_implements_interface():
    """MockAdapter implements all abstract methods of ProviderAdapter."""
    adapter = MockAdapter()
    assert adapter.provider_id == "mock"
    assert adapter.display_name == "Mock Provider"
    assert callable(adapter.discover_models)
    assert callable(adapter.get_capabilities)
    assert callable(adapter.resolve_credentials)
    assert callable(adapter.validate_credentials)
    assert callable(adapter.chat_completion)
    assert callable(adapter.chat_completion_stream)
    assert callable(adapter.normalize_error)
    assert callable(adapter.extract_usage)
    assert callable(adapter.health_check)


def test_provider_registry_register_and_lookup():
    """Adapter registry supports register/get/unregister operations."""
    registry = get_registry()
    adapter = MockAdapter()
    registry.register(adapter)
    assert adapter.provider_id in registry.list_providers()
    assert registry.get(adapter.provider_id) is adapter
    assert registry.unregister(adapter.provider_id) is True
    assert registry.get(adapter.provider_id) is None
    # Re-register mock so the global registry is not left in a broken state
    registry.register(MockAdapter())


def test_global_registry_has_groq_and_mock():
    """The global registry has groq and mock adapters pre-registered."""
    registry = get_registry()
    assert "groq" in registry.list_providers()
    assert "mock" in registry.list_providers()
    assert isinstance(registry.get("groq"), GroqAdapter)
    assert isinstance(registry.get("mock"), MockAdapter)


# ---------------------------------------------------------------------------
# 2. Mock non-streaming completion
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_mock_non_streaming_completion():
    """Mock adapter returns a deterministic non-streaming response."""
    adapter = MockAdapter()
    creds = adapter.resolve_credentials("user-1", "org-1")
    result = await adapter.chat_completion(
        request=ChatCompletionRequest(
            model="llama-3.1-8b-groq",
            messages=[{"role": "user", "content": "Hello"}],
            max_tokens=100,
            temperature=0.7,
        ),
        credentials=creds,
    )
    assert result.provider == "mock"
    assert result.model == "llama-3.1-8b-groq"
    assert result.content.startswith("[MOCK")
    assert result.finish_reason == "stop"
    assert result.request_id is not None
    assert result.latency_ms is not None
    assert result.latency_ms >= 0


# ---------------------------------------------------------------------------
# 3. Mock streaming completion
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_mock_streaming_completion():
    """Mock adapter yields streaming chunks and completes."""
    adapter = MockAdapter()
    creds = adapter.resolve_credentials("user-1", "org-1")
    chunks = []
    async for chunk in adapter.chat_completion_stream(
        request=ChatCompletionRequest(
            model="llama-3.1-8b-groq",
            messages=[{"role": "user", "content": "Hello"}],
            max_tokens=100,
            temperature=0.7,
            stream=True,
        ),
        credentials=creds,
    ):
        chunks.append(chunk)
    assert len(chunks) >= 2
    content_chunks = [c for c in chunks if not c.is_done]
    done_chunks = [c for c in chunks if c.is_done]
    assert len(content_chunks) > 0
    assert len(done_chunks) > 0
    full_text = "".join(c.data for c in content_chunks)
    assert "[MOCK" in full_text


# ---------------------------------------------------------------------------
# 4. Normalized response conversion
# ---------------------------------------------------------------------------

def test_result_to_openai_dict():
    """ChatCompletionResult converts to OpenAI-compatible dict."""
    result = ChatCompletionResult(
        provider="mock",
        model="llama-3.1-8b-groq",
        content="Hello world",
        finish_reason="stop",
        usage=TokenUsage(prompt_tokens=10, completion_tokens=5, total_tokens=15),
        request_id="req-123",
        latency_ms=42,
    )
    d = _result_to_openai_dict(
        result=result,
        model_id="llama-3.1-8b-groq",
        provider="mock",
        cost_usd=0.001,
        latency_ms=42,
        is_mock=False,
    )
    assert d["object"] == "chat.completion"
    assert d["model"] == "llama-3.1-8b-groq"
    assert d["choices"][0]["message"]["content"] == "Hello world"
    assert d["choices"][0]["finish_reason"] == "stop"
    assert d["usage"]["prompt_tokens"] == 10
    assert d["usage"]["completion_tokens"] == 5
    assert d["usage"]["total_tokens"] == 15
    assert d["x_orquanta"]["provider"] == "mock"
    assert d["x_orquanta"]["is_mock"] is False


# ---------------------------------------------------------------------------
# 5. Token usage normalization
# ---------------------------------------------------------------------------

def test_groq_extract_usage():
    """Groq adapter extracts usage from provider response."""
    adapter = GroqAdapter()
    usage = adapter.extract_usage({
        "usage": {"prompt_tokens": 10, "completion_tokens": 20, "total_tokens": 30}
    })
    assert usage.prompt_tokens == 10
    assert usage.completion_tokens == 20
    assert usage.total_tokens == 30


def test_groq_extract_usage_missing():
    """Groq adapter returns None fields when usage is missing."""
    adapter = GroqAdapter()
    usage = adapter.extract_usage({"object": "error"})
    assert usage.prompt_tokens is None
    assert usage.completion_tokens is None
    assert usage.total_tokens is None


def test_mock_extract_usage():
    """Mock adapter extracts usage from response dict."""
    adapter = MockAdapter()
    usage = adapter.extract_usage({
        "usage": {"prompt_tokens": 5, "completion_tokens": 10, "total_tokens": 15}
    })
    assert usage.prompt_tokens == 5
    assert usage.completion_tokens == 10
    assert usage.total_tokens == 15


# ---------------------------------------------------------------------------
# 6. Provider error normalization
# ---------------------------------------------------------------------------

def test_groq_normalize_http_401_is_auth_error():
    """401 from Groq is classified as AUTH (non-retryable)."""
    adapter = GroqAdapter()
    mock_resp = AsyncMock()
    mock_resp.status_code = 401
    mock_resp.text = "Invalid API key"
    err = httpx.HTTPStatusError("401", request=AsyncMock(), response=mock_resp)
    provider_err = adapter.normalize_error(err)
    assert provider_err.category == ProviderErrorCategory.AUTH
    assert provider_err.retryable is False
    assert "sk-" not in str(provider_err)


def test_groq_normalize_http_429_is_rate_limit():
    """429 from Groq is classified as RATE_LIMIT (retryable)."""
    adapter = GroqAdapter()
    mock_resp = AsyncMock()
    mock_resp.status_code = 429
    mock_resp.text = "Rate limit exceeded"
    err = httpx.HTTPStatusError("429", request=AsyncMock(), response=mock_resp)
    provider_err = adapter.normalize_error(err)
    assert provider_err.category == ProviderErrorCategory.RATE_LIMIT
    assert provider_err.retryable is True


def test_groq_normalize_http_503_is_transient():
    """503 from Groq is classified as TRANSIENT (retryable)."""
    adapter = GroqAdapter()
    mock_resp = AsyncMock()
    mock_resp.status_code = 503
    mock_resp.text = "Service unavailable"
    err = httpx.HTTPStatusError("503", request=AsyncMock(), response=mock_resp)
    provider_err = adapter.normalize_error(err)
    assert provider_err.category == ProviderErrorCategory.TRANSIENT
    assert provider_err.retryable is True


def test_mock_normalize_error():
    """Mock adapter normalizes arbitrary exceptions."""
    adapter = MockAdapter()
    err = adapter.normalize_error(ValueError("boom"))
    assert isinstance(err, ProviderError)
    assert err.category == ProviderErrorCategory.UNKNOWN
    assert err.retryable is False


# ---------------------------------------------------------------------------
# 7. Missing credentials
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_mock_adapter_missing_credentials():
    """Mock adapter with fail_credentials returns None from resolve_credentials."""
    adapter = MockAdapter(fail_credentials=True)
    creds = adapter.resolve_credentials("user-1", "org-1")
    assert creds is None
    assert adapter.validate_credentials(creds) is False


@pytest.mark.asyncio
async def test_groq_adapter_missing_api_key_raises():
    """Groq adapter raises ProviderError when API key is missing."""
    orig = os.environ.get("GROQ_API_KEY", "")
    os.environ.pop("GROQ_API_KEY", None)
    try:
        adapter = GroqAdapter()
        creds = adapter.resolve_credentials("user-1", "org-1")
        assert creds is None
        with pytest.raises(ProviderError) as exc:
            await adapter.chat_completion(
                request=ChatCompletionRequest(
                    model="llama-3.1-8b-groq",
                    messages=[{"role": "user", "content": "Hello"}],
                ),
                credentials=None,
            )
        assert exc.value.category == ProviderErrorCategory.AUTH
        assert exc.value.retryable is False
    finally:
        if orig:
            os.environ["GROQ_API_KEY"] = orig
        else:
            os.environ.pop("GROQ_API_KEY", None)


# ---------------------------------------------------------------------------
# 8. Provider unavailable
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_groq_adapter_provider_unavailable_mocked():
    """Groq adapter raises ProviderError when provider is unavailable (503)."""
    os.environ["GROQ_API_KEY"] = "gsk_test_key"
    try:
        adapter = GroqAdapter()
        creds = adapter.resolve_credentials("user-1", "org-1")
        with patch.object(adapter, "_post_chat_completions", new_callable=AsyncMock) as m:
            mock_resp = AsyncMock()
            mock_resp.status_code = 503
            mock_resp.text = "Service unavailable"
            m.side_effect = httpx.HTTPStatusError(
                "503", request=AsyncMock(), response=mock_resp
            )
            with pytest.raises(ProviderError) as exc:
                await adapter.chat_completion(
                    request=ChatCompletionRequest(
                        model="llama-3.1-8b-groq",
                        messages=[{"role": "user", "content": "Hello"}],
                    ),
                    credentials=creds,
                )
        assert exc.value.category == ProviderErrorCategory.TRANSIENT
        assert exc.value.retryable is True
    finally:
        os.environ.pop("GROQ_API_KEY", None)


# ---------------------------------------------------------------------------
# 9. Timeout handling
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_groq_adapter_timeout_mocked():
    """Groq adapter raises ProviderError on timeout (retryable)."""
    os.environ["GROQ_API_KEY"] = "gsk_test_key"
    try:
        adapter = GroqAdapter()
        creds = adapter.resolve_credentials("user-1", "org-1")
        with patch.object(adapter, "_post_chat_completions", new_callable=AsyncMock) as m:
            m.side_effect = httpx.TimeoutException("Read timeout")
            with pytest.raises(ProviderError) as exc:
                await adapter.chat_completion(
                    request=ChatCompletionRequest(
                        model="llama-3.1-8b-groq",
                        messages=[{"role": "user", "content": "Hello"}],
                    ),
                    credentials=creds,
                )
        assert exc.value.category == ProviderErrorCategory.TRANSIENT
        assert exc.value.retryable is True
    finally:
        os.environ.pop("GROQ_API_KEY", None)


# ---------------------------------------------------------------------------
# 10. Rate-limit handling
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_groq_adapter_rate_limit_mocked():
    """Groq adapter raises ProviderError on 429 (retryable)."""
    os.environ["GROQ_API_KEY"] = "gsk_test_key"
    try:
        adapter = GroqAdapter()
        creds = adapter.resolve_credentials("user-1", "org-1")
        with patch.object(adapter, "_post_chat_completions", new_callable=AsyncMock) as m:
            mock_resp = AsyncMock()
            mock_resp.status_code = 429
            mock_resp.text = "Rate limit exceeded"
            m.side_effect = httpx.HTTPStatusError(
                "429", request=AsyncMock(), response=mock_resp
            )
            with pytest.raises(ProviderError) as exc:
                await adapter.chat_completion(
                    request=ChatCompletionRequest(
                        model="llama-3.1-8b-groq",
                        messages=[{"role": "user", "content": "Hello"}],
                    ),
                    credentials=creds,
                )
        assert exc.value.category == ProviderErrorCategory.RATE_LIMIT
        assert exc.value.retryable is True
    finally:
        os.environ.pop("GROQ_API_KEY", None)


# ---------------------------------------------------------------------------
# 11. Unsupported model handling
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_mock_adapter_unsupported_model_raises():
    """Mock adapter raises ProviderError for unknown model."""
    adapter = MockAdapter()
    creds = adapter.resolve_credentials("user-1", "org-1")
    with pytest.raises(ProviderError) as exc:
        await adapter.chat_completion(
            request=ChatCompletionRequest(
                model="nonexistent-model-xyz",
                messages=[{"role": "user", "content": "Hello"}],
            ),
            credentials=creds,
        )
    assert exc.value.category == ProviderErrorCategory.INVALID_REQUEST
    assert exc.value.retryable is False


@pytest.mark.asyncio
async def test_mock_streaming_unsupported_model():
    """Mock adapter streaming yields error for unknown model."""
    adapter = MockAdapter()
    creds = adapter.resolve_credentials("user-1", "org-1")
    chunks = []
    async for chunk in adapter.chat_completion_stream(
        request=ChatCompletionRequest(
            model="nonexistent-model-xyz",
            messages=[{"role": "user", "content": "Hello"}],
            stream=True,
        ),
        credentials=creds,
    ):
        chunks.append(chunk)
    assert len(chunks) == 1
    assert chunks[0].is_done
    assert chunks[0].event_type == "error"


# ---------------------------------------------------------------------------
# 12. Gateway integration (adapter path)
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_gateway_route_via_mock_adapter():
    """Gateway route_inference_request uses mock adapter when USE_REAL_INFERENCE=true."""
    import v4.inference.gateway as gw
    os.environ["USE_REAL_INFERENCE"] = "true"
    gw.USE_REAL_INFERENCE = True
    try:
        registry = get_registry()
        register_adapter(MockAdapter())  # registered as "mock" provider
        # Add a temporary route pointing to the "mock" provider
        MODEL_ROUTES["test-mock-model"] = {"provider": "mock", "model": "llama-3.1-8b-groq"}
        try:
            result = await route_inference_request(
                model_id="test-mock-model",
                messages=[{"role": "user", "content": "Hello"}],
                stream=False,
                max_tokens=100,
                temperature=0.7,
            )
        finally:
            del MODEL_ROUTES["test-mock-model"]
            register_adapter(GroqAdapter())  # restore groq adapter
        assert result["object"] == "chat.completion"
        assert result["x_orquanta"]["provider"] == "mock"
        assert result["x_orquanta"]["is_mock"] is False
        assert "[MOCK" in result["choices"][0]["message"]["content"]
    finally:
        os.environ["USE_REAL_INFERENCE"] = "false"
        gw.USE_REAL_INFERENCE = False


@pytest.mark.asyncio
async def test_gateway_stream_via_mock_adapter():
    """Gateway route_inference_stream uses mock adapter when USE_REAL_INFERENCE=true."""
    import v4.inference.gateway as gw
    os.environ["USE_REAL_INFERENCE"] = "true"
    gw.USE_REAL_INFERENCE = True
    try:
        registry = get_registry()
        register_adapter(MockAdapter())
        MODEL_ROUTES["test-mock-model"] = {"provider": "mock", "model": "llama-3.1-8b-groq"}
        try:
            chunks = []
            async for chunk in route_inference_stream(
                model_id="test-mock-model",
                messages=[{"role": "user", "content": "Hello"}],
                max_tokens=100,
                temperature=0.7,
            ):
                chunks.append(chunk)
        finally:
            del MODEL_ROUTES["test-mock-model"]
            register_adapter(GroqAdapter())
        assert len(chunks) > 0
        assert any("[DONE]" in c for c in chunks)
    finally:
        os.environ["USE_REAL_INFERENCE"] = "false"
        gw.USE_REAL_INFERENCE = False


# ---------------------------------------------------------------------------
# 13. Existing API compatibility (gateway-level)
# ---------------------------------------------------------------------------

def test_gateway_mock_mode_returns_legacy_mock():
    """route_inference_request returns legacy mock when USE_REAL_INFERENCE=false."""
    import v4.inference.gateway as gw
    orig = os.environ.get("USE_REAL_INFERENCE", "")
    os.environ["USE_REAL_INFERENCE"] = "false"
    gw.USE_REAL_INFERENCE = False
    try:
        loop = asyncio.new_event_loop()
        try:
            result = loop.run_until_complete(
                route_inference_request(
                    model_id="llama-3.1-8b-groq",
                    messages=[{"role": "user", "content": "Hello"}],
                    stream=False,
                    max_tokens=100,
                    temperature=0.7,
                )
            )
        finally:
            loop.close()
        assert result["x_orquanta"]["provider"] == "mock"
        assert result["x_orquanta"]["is_mock"] is True
        assert "[MOCK — USE_REAL_INFERENCE=false]" in result["choices"][0]["message"]["content"]
    finally:
        if orig:
            os.environ["USE_REAL_INFERENCE"] = orig
        else:
            os.environ.pop("USE_REAL_INFERENCE", None)
        gw.USE_REAL_INFERENCE = (orig.lower() == "true") if orig else False


@pytest.mark.asyncio
async def test_gateway_unknown_model_rejected():
    """Gateway rejects unknown model with InferenceError."""
    with pytest.raises(InferenceError):
        await route_inference_request(
            model_id="nonexistent-model-xyz",
            messages=[{"role": "user", "content": "Hello"}],
            stream=False,
            max_tokens=100,
            temperature=0.7,
        )


@pytest.mark.asyncio
async def test_gateway_stream_unknown_model_rejected():
    """Gateway stream rejects unknown model with InferenceError."""
    with pytest.raises(InferenceError):
        async for _ in route_inference_stream(
            model_id="nonexistent-model-xyz",
            messages=[{"role": "user", "content": "Hello"}],
            max_tokens=100,
            temperature=0.7,
        ):
            pass


# ---------------------------------------------------------------------------
# 14. Existing usage recording compatibility (x_orquanta provider flag)
# ---------------------------------------------------------------------------

def test_mock_response_has_provider_mock_flag():
    """Legacy mock response has x_orquanta.provider == 'mock' so router skips usage."""
    import v4.inference.gateway as gw
    loop = asyncio.new_event_loop()
    try:
        result = loop.run_until_complete(
            gw.route_inference_request(
                model_id="llama-3.1-8b-groq",
                messages=[{"role": "user", "content": "Hello"}],
                stream=False,
                max_tokens=100,
                temperature=0.7,
            )
        )
    finally:
        loop.close()
    assert result.get("x_orquanta", {}).get("provider") == "mock"
    assert result.get("x_orquanta", {}).get("is_mock") is True


# ---------------------------------------------------------------------------
# 15. Regression tests for existing provider behavior
# ---------------------------------------------------------------------------

def test_model_routes_unchanged():
    """MODEL_ROUTES still contains all original entries."""
    assert "llama-3.1-70b-groq" in MODEL_ROUTES
    assert "llama-3.1-8b-groq" in MODEL_ROUTES
    assert "mixtral-8x7b-groq" in MODEL_ROUTES
    assert "gpt-4o" in MODEL_ROUTES
    assert "gpt-4o-mini" in MODEL_ROUTES
    assert "claude-3-5-sonnet" in MODEL_ROUTES
    assert "claude-3-haiku" in MODEL_ROUTES
    for model_id, route in MODEL_ROUTES.items():
        assert "provider" in route
        assert "model" in route


def test_adapter_for_route_returns_groq():
    """_adapter_for_route returns GroqAdapter for grope routes."""
    adapter = _adapter_for_route(MODEL_ROUTES["llama-3.1-8b-groq"])
    assert adapter is not None
    assert adapter.provider_id == "groq"


def test_adapter_for_route_returns_none_for_openai():
    """_adapter_for_route returns None for openai routes (no adapter registered)."""
    adapter = _adapter_for_route(MODEL_ROUTES["gpt-4o"])
    assert adapter is None


def test_mock_mode_active_by_default():
    """Test environment runs in mock mode."""
    assert USE_REAL_INFERENCE is False


def test_no_api_keys_in_normalized_errors():
    """ProviderError messages never contain API key patterns."""
    adapter = GroqAdapter()
    mock_resp = AsyncMock()
    mock_resp.status_code = 401
    mock_resp.text = "Invalid API key: gsk_abc123secret"
    err = httpx.HTTPStatusError("401", request=AsyncMock(), response=mock_resp)
    provider_err = adapter.normalize_error(err)
    msg = str(provider_err)
    assert "gsk_" not in msg
    assert "abc123secret" not in msg
