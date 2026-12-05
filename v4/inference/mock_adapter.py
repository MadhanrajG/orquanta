# Copyright 2026 OrQuanta — Apache License 2.0
"""
OrQuanta Mock Provider Adapter — Phase 2B.1
============================================
Deterministic mock adapter implementing the ProviderAdapter contract.

Used to test the entire gateway without external API access or real
provider credentials. Simulates:
- Non-streaming and streaming completions
- Normalized usage metadata
- Timeout, rate-limit, authentication, and provider errors
- Unsupported model handling

All behavior is deterministic and configurable via constructor flags.
No credentials required. No network access.
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Any, AsyncIterator, Dict, List, Optional

from .adapters import (
    ChatCompletionRequest,
    ChatCompletionResult,
    HealthStatus,
    ModelCapabilities,
    ModelInfo,
    ResolvedCredentials,
    ProviderError,
    ProviderErrorCategory,
    SSEChunk,
    TokenUsage,
    ProviderAdapter,
)

logger = logging.getLogger("orquanta.inference.mock_adapter")


class MockAdapter(ProviderAdapter):
    """Deterministic mock provider for offline testing."""

    provider_id = "mock"
    display_name = "Mock Provider"

    def __init__(
        self,
        simulate_error: Optional[ProviderErrorCategory] = None,
        simulate_latency_ms: int = 0,
        simulate_usage: Optional[TokenUsage] = None,
        fail_credentials: bool = False,
    ):
        """
        Args:
            simulate_error: If set, every chat_completion call raises this error category.
            simulate_latency_ms: Artificial delay (ms) added to every call.
            simulate_usage: Fixed usage to return; None generates deterministic estimates.
            fail_credentials: If True, resolve_credentials returns None.
        """
        self._simulate_error = simulate_error
        self._simulate_latency_ms = simulate_latency_ms
        self._simulate_usage = simulate_usage
        self._fail_credentials = fail_credentials

        self._models: Dict[str, ModelInfo] = {
            "llama-3.1-8b-groq": ModelInfo(
                provider_id="mock",
                model_id="llama-3.1-8b-groq",
                display_name="LLaMA 3.1 8B (Mock)",
                capabilities=ModelCapabilities(streaming=True, context_window=131072),
                pricing_tier="free",
            ),
            "llama-3.1-70b-groq": ModelInfo(
                provider_id="mock",
                model_id="llama-3.1-70b-groq",
                display_name="LLaMA 3.1 70B (Mock)",
                capabilities=ModelCapabilities(streaming=True, context_window=131072),
                pricing_tier="free",
            ),
            "mixtral-8x7b-groq": ModelInfo(
                provider_id="mock",
                model_id="mixtral-8x7b-groq",
                display_name="Mixtral 8x7B (Mock)",
                capabilities=ModelCapabilities(streaming=True, context_window=32768),
                pricing_tier="free",
            ),
            "gpt-4o": ModelInfo(
                provider_id="mock",
                model_id="gpt-4o",
                display_name="GPT-4o (Mock)",
                capabilities=ModelCapabilities(streaming=True, tools=True, context_window=128000),
                pricing_tier="paid",
            ),
            "claude-3-5-sonnet": ModelInfo(
                provider_id="mock",
                model_id="claude-3-5-sonnet",
                display_name="Claude 3.5 Sonnet (Mock)",
                capabilities=ModelCapabilities(streaming=True, vision=True, context_window=200000),
                pricing_tier="paid",
            ),
        }

    # ── Contract: identification & discovery ──────────────────────────────

    async def discover_models(
        self, credentials: Optional[ResolvedCredentials] = None
    ) -> List[ModelInfo]:
        return list(self._models.values())

    def get_capabilities(self, model: str) -> ModelCapabilities:
        info = self._models.get(model)
        return info.capabilities if info else ModelCapabilities()

    # ── Contract: credentials ─────────────────────────────────────────────

    def resolve_credentials(
        self, user_id: str, org_id: str
    ) -> Optional[ResolvedCredentials]:
        if self._fail_credentials:
            return None
        return ResolvedCredentials(
            credential_id="mock-credential",
            user_id=user_id,
            org_id=org_id,
            provider_id=self.provider_id,
            secret="mock-key",
        )

    def validate_credentials(self, credentials: ResolvedCredentials) -> bool:
        return bool(credentials and credentials.secret)

    # ── Contract: chat completion ─────────────────────────────────────────

    async def chat_completion(
        self,
        request: ChatCompletionRequest,
        credentials: Optional[ResolvedCredentials],
    ) -> ChatCompletionResult:
        if self._simulate_latency_ms > 0:
            await asyncio.sleep(self._simulate_latency_ms / 1000.0)

        if self._simulate_error is not None:
            raise self._build_error(self._simulate_error, "Simulated mock error")

        model_info = self._models.get(request.model)
        if model_info is None:
            raise ProviderError(
                f"Model '{request.model}' is not available from mock provider.",
                category=ProviderErrorCategory.INVALID_REQUEST,
                provider=self.provider_id,
                retryable=False,
            )

        last_user_msg = next(
            (m.get("content", "") for m in reversed(request.messages) if m.get("role") == "user"),
            "",
        )
        content = (
            f"[MOCK — mock provider] Deterministic response for model '{request.model}'. "
            f"Received: '{last_user_msg[:100]}'."
        )

        usage = self._simulate_usage or self._estimate_usage(request, content)
        start = time.time()
        # Deterministic latency based on content length
        elapsed_ms = max(1, int(len(content) * 0.1))

        return ChatCompletionResult(
            provider=self.provider_id,
            model=request.model,
            content=content,
            finish_reason="stop",
            usage=usage,
            request_id="mock-req-00000000",
            latency_ms=elapsed_ms,
            raw_response=None,
        )

    async def chat_completion_stream(
        self,
        request: ChatCompletionRequest,
        credentials: Optional[ResolvedCredentials],
    ) -> AsyncIterator[SSEChunk]:
        if self._simulate_latency_ms > 0:
            await asyncio.sleep(self._simulate_latency_ms / 1000.0)

        if self._simulate_error is not None:
            yield SSEChunk(
                event_type="error",
                data=str(self._build_error(self._simulate_error, "Simulated mock stream error")),
                is_done=True,
            )
            return

        model_info = self._models.get(request.model)
        if model_info is None:
            yield SSEChunk(
                event_type="error",
                data=f"Model '{request.model}' is not available from mock provider.",
                is_done=True,
            )
            return

        last_user_msg = next(
            (m.get("content", "") for m in reversed(request.messages) if m.get("role") == "user"),
            "",
        )
        content = (
            f"[MOCK — mock provider] Streaming response for model '{request.model}'. "
            f"Received: '{last_user_msg[:100]}'."
        )
        words = content.split(" ")

        for i, word in enumerate(words):
            if self._simulate_latency_ms > 0:
                await asyncio.sleep(0.01)
            yield SSEChunk(
                event_type="message",
                data=word + (" " if i < len(words) - 1 else ""),
                is_done=False,
            )

        usage = self._simulate_usage or self._estimate_usage(request, content)
        yield SSEChunk(
            event_type="usage",
            data=json.dumps({
                "provider": self.provider_id,
                "model": request.model,
                "usage": {
                    "prompt_tokens": usage.prompt_tokens,
                    "completion_tokens": usage.completion_tokens,
                    "total_tokens": usage.total_tokens,
                },
            }),
            is_done=True,
        )

    # ── Contract: error normalization & usage ─────────────────────────────

    def normalize_error(self, error: Exception) -> ProviderError:
        if isinstance(error, ProviderError):
            return error
        return ProviderError(
            message=f"Mock error: {error}",
            category=ProviderErrorCategory.UNKNOWN,
            provider=self.provider_id,
            retryable=False,
            raw=str(error),
        )

    def extract_usage(self, response: Dict[str, Any]) -> TokenUsage:
        usage = response.get("usage", {}) or {}
        return TokenUsage(
            prompt_tokens=_as_opt_int(usage.get("prompt_tokens")),
            completion_tokens=_as_opt_int(usage.get("completion_tokens")),
            total_tokens=_as_opt_int(usage.get("total_tokens")),
        )

    async def health_check(
        self, credentials: Optional[ResolvedCredentials] = None
    ) -> HealthStatus:
        if self._fail_credentials:
            return HealthStatus(healthy=False, error="Mock credentials not configured")
        return HealthStatus(healthy=True, latency_ms=1)

    # ── Internal helpers ──────────────────────────────────────────────────

    def _build_error(self, category: ProviderErrorCategory, message: str) -> ProviderError:
        retryable = category in (ProviderErrorCategory.RATE_LIMIT, ProviderErrorCategory.TRANSIENT)
        return ProviderError(
            message=message,
            category=category,
            provider=self.provider_id,
            retryable=retryable,
        )

    def _estimate_usage(
        self, request: ChatCompletionRequest, content: str
    ) -> TokenUsage:
        prompt_tokens = sum(len(str(m.get("content", "")).split()) for m in request.messages)
        completion_tokens = len(content.split())
        return TokenUsage(
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=prompt_tokens + completion_tokens,
        )


def _as_opt_int(value: Any) -> Optional[int]:
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None
