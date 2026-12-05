# Copyright 2026 OrQuanta — Apache License 2.0
"""
OrQuanta Groq Provider Adapter — Phase 2B.1
============================================
Implements the ProviderAdapter contract for Groq's OpenAI-compatible API.

Design:
- Uses httpx directly (matches existing gateway pattern), not the groq SDK.
- Reads GROQ_API_KEY from environment at call time — missing credentials
  do not crash startup and do not block mock mode.
- Base URL: https://api.groq.com/openai/v1
- Never logs or returns API keys.
- No live network requests during unit tests (tests mock httpx).
"""
from __future__ import annotations

import json
import logging
import os
import time
from typing import Any, AsyncIterator, Dict, List, Optional

import httpx

from .adapters import (
    ChatCompletionRequest,
    ChatCompletionResult,
    HealthStatus,
    ModelCapabilities,
    ModelInfo,
    ProviderCredentials,
    ProviderError,
    ProviderErrorCategory,
    ResolvedCredentials,
    SSEChunk,
    TokenUsage,
    ProviderAdapter,
)

logger = logging.getLogger("orquanta.inference.groq_adapter")

GROQ_BASE_URL = "https://api.groq.com/openai/v1"
GROQ_API_KEY_ENV = "GROQ_API_KEY"


def _get_groq_api_key() -> str:
    """Read the Groq API key from the environment at call time.

    Missing credentials return an empty string — never crash startup.
    """
    return os.getenv(GROQ_API_KEY_ENV, "")


def _classify_http_error(status_code: int, message: str) -> ProviderErrorCategory:
    """Classify an HTTP status code into a retryable error category."""
    if status_code in (401, 403):
        return ProviderErrorCategory.AUTH
    if status_code in (400, 422):
        return ProviderErrorCategory.INVALID_REQUEST
    if status_code == 429:
        return ProviderErrorCategory.RATE_LIMIT
    if 500 <= status_code < 600:
        return ProviderErrorCategory.TRANSIENT
    return ProviderErrorCategory.UNKNOWN


class GroqAdapter(ProviderAdapter):
    """Groq provider adapter implementing the ProviderAdapter contract."""

    provider_id = "groq"
    display_name = "Groq"

    def __init__(self, base_url: Optional[str] = None, timeout_seconds: int = 120):
        self._base_url = base_url or GROQ_BASE_URL
        self._timeout = timeout_seconds
        # Curated model metadata for Groq-hosted models (offline fallback).
        self._models: Dict[str, ModelInfo] = {
            "llama-3.1-70b-versatile": ModelInfo(
                provider_id="groq",
                model_id="llama-3.1-70b-versatile",
                display_name="LLaMA 3.1 70B Versatile",
                capabilities=ModelCapabilities(
                    streaming=True, tools=False, vision=False, context_window=131072,
                ),
                pricing_tier="free",
                rate_limits={"rpm": 30},
            ),
            "llama-3.1-8b-instant": ModelInfo(
                provider_id="groq",
                model_id="llama-3.1-8b-instant",
                display_name="LLaMA 3.1 8B Instant",
                capabilities=ModelCapabilities(
                    streaming=True, tools=False, vision=False, context_window=131072,
                ),
                pricing_tier="free",
                rate_limits={"rpm": 30},
            ),
            "mixtral-8x7b-32768": ModelInfo(
                provider_id="groq",
                model_id="mixtral-8x7b-32768",
                display_name="Mixtral 8x7B 32K",
                capabilities=ModelCapabilities(
                    streaming=True, tools=False, vision=False, context_window=32768,
                ),
                pricing_tier="free",
                rate_limits={"rpm": 30},
            ),
        }

    # ── Contract: identification & discovery ──────────────────────────────

    async def discover_models(
        self, credentials: Optional[ResolvedCredentials] = None
    ) -> List[ModelInfo]:
        """Return the curated Groq model list (offline fallback)."""
        return list(self._models.values())

    def get_capabilities(self, model: str) -> ModelCapabilities:
        """Return capability metadata for a Groq model."""
        info = self._models.get(model)
        return info.capabilities if info else ModelCapabilities()

    # ── Contract: credentials ─────────────────────────────────────────────

    def resolve_credentials(
        self, user_id: str, org_id: str
    ) -> Optional[ResolvedCredentials]:
        """Resolve server-side Groq API key (no per-user BYOK in this phase)."""
        api_key = _get_groq_api_key()
        if not api_key:
            return None
        return ResolvedCredentials(
            credential_id="groq-server-key",
            user_id=user_id,
            org_id=org_id,
            provider_id=self.provider_id,
            secret=api_key,
        )

    def validate_credentials(self, credentials: ResolvedCredentials) -> bool:
        """Validate that a Groq API key is present and non-empty."""
        return bool(credentials and credentials.secret)

    # ── Contract: chat completion ─────────────────────────────────────────

    async def chat_completion(
        self,
        request: ChatCompletionRequest,
        credentials: Optional[ResolvedCredentials],
    ) -> ChatCompletionResult:
        """Non-streaming chat completion via Groq's OpenAI-compatible endpoint."""
        credentials = credentials or self.resolve_credentials("", "")
        if not credentials or not self.validate_credentials(credentials):
            raise ProviderError(
                "Groq API key is not configured. Set GROQ_API_KEY.",
                category=ProviderErrorCategory.AUTH,
                provider=self.provider_id,
                retryable=False,
            )

        start = time.time()
        try:
            result = await self._post_chat_completions(
                request=request,
                api_key=credentials.secret,
                stream=False,
            )
        except httpx.HTTPStatusError as e:
            raise self._normalize_http_error(e) from e
        except httpx.TimeoutException as e:
            raise ProviderError(
                f"Groq request timed out after {self._timeout}s",
                category=ProviderErrorCategory.TRANSIENT,
                provider=self.provider_id,
                retryable=True,
                raw=str(e),
            ) from e
        except ProviderError:
            raise
        except Exception as e:
            raise ProviderError(
                f"Groq inference failed: {e}",
                category=ProviderErrorCategory.UNKNOWN,
                provider=self.provider_id,
                retryable=False,
                raw=str(e),
            ) from e

        elapsed_ms = int((time.time() - start) * 1000)
        usage = self.extract_usage(result)
        content = self._extract_content(result)
        finish_reason = self._extract_finish_reason(result)
        request_id = result.get("id")

        return ChatCompletionResult(
            provider=self.provider_id,
            model=request.model,
            content=content,
            finish_reason=finish_reason,
            usage=usage,
            request_id=request_id,
            latency_ms=elapsed_ms,
            raw_response=result,
        )

    async def chat_completion_stream(
        self,
        request: ChatCompletionRequest,
        credentials: Optional[ResolvedCredentials],
    ) -> AsyncIterator[SSEChunk]:
        """Streaming chat completion via Groq's OpenAI-compatible endpoint."""
        credentials = credentials or self.resolve_credentials("", "")
        if not credentials or not self.validate_credentials(credentials):
            yield SSEChunk(
                event_type="error",
                data="Groq API key is not configured. Set GROQ_API_KEY.",
                is_done=True,
            )
            return

        start = time.time()
        full_content = ""
        try:
            async for raw_line in self._stream_chat_completions(
                request=request,
                api_key=credentials.secret,
            ):
                chunk = self._parse_sse_line(raw_line)
                if chunk.is_done:
                    break
                if chunk.data:
                    full_content += chunk.data
                yield chunk

            elapsed_ms = int((time.time() - start) * 1000)
            yield SSEChunk(
                event_type="usage",
                data=json.dumps({
                    "provider": self.provider_id,
                    "model": request.model,
                    "usage": {
                        "prompt_tokens": None,
                        "completion_tokens": None,
                        "total_tokens": None,
                    },
                    "latency_ms": elapsed_ms,
                }),
                is_done=True,
            )
        except httpx.HTTPStatusError as e:
            yield SSEChunk(
                event_type="error",
                data=str(self._normalize_http_error(e)),
                is_done=True,
            )
        except httpx.TimeoutException as e:
            yield SSEChunk(
                event_type="error",
                data=f"Groq stream timed out after {self._timeout}s",
                is_done=True,
            )
        except ProviderError as e:
            yield SSEChunk(event_type="error", data=str(e), is_done=True)
        except Exception as e:
            yield SSEChunk(
                event_type="error",
                data=f"Groq stream failed: {e}",
                is_done=True,
            )

    # ── Contract: error normalization & usage ─────────────────────────────

    def normalize_error(self, error: Exception) -> ProviderError:
        """Normalize any exception into a ProviderError without leaking keys."""
        if isinstance(error, ProviderError):
            return error
        if isinstance(error, httpx.HTTPStatusError):
            return self._normalize_http_error(error)
        if isinstance(error, httpx.TimeoutException):
            return ProviderError(
                f"Groq request timed out after {self._timeout}s",
                category=ProviderErrorCategory.TRANSIENT,
                provider=self.provider_id,
                retryable=True,
                raw=str(error),
            )
        return ProviderError(
            f"Groq error: {error}",
            category=ProviderErrorCategory.UNKNOWN,
            provider=self.provider_id,
            retryable=False,
            raw=str(error),
        )

    def extract_usage(self, response: Dict[str, Any]) -> TokenUsage:
        """Extract token usage from a Groq/OpenAI-compatible response."""
        usage = response.get("usage", {}) or {}
        return TokenUsage(
            prompt_tokens=_as_opt_int(usage.get("prompt_tokens")),
            completion_tokens=_as_opt_int(usage.get("completion_tokens")),
            total_tokens=_as_opt_int(usage.get("total_tokens")),
        )

    async def health_check(
        self, credentials: Optional[ResolvedCredentials] = None
    ) -> HealthStatus:
        """Check Groq connectivity by listing models (lightweight GET)."""
        credentials = credentials or self.resolve_credentials("", "")
        if not credentials or not self.validate_credentials(credentials):
            return HealthStatus(healthy=False, error="Groq API key not configured")
        start = time.time()
        try:
            async with httpx.AsyncClient(timeout=10) as client:
                resp = await client.get(
                    f"{self._base_url}/models",
                    headers={"Authorization": f"Bearer {credentials.secret}"},
                )
                elapsed_ms = int((time.time() - start) * 1000)
                if resp.status_code == 200:
                    return HealthStatus(healthy=True, latency_ms=elapsed_ms)
                return HealthStatus(
                    healthy=False,
                    latency_ms=elapsed_ms,
                    error=f"Groq health check HTTP {resp.status_code}",
                )
        except Exception as e:
            return HealthStatus(
                healthy=False,
                error=f"Groq health check failed: {e}",
            )

    # ── Internal HTTP helpers ─────────────────────────────────────────────

    async def _post_chat_completions(
        self,
        request: ChatCompletionRequest,
        api_key: str,
        stream: bool,
    ) -> Dict[str, Any]:
        """POST to Groq's /chat/completions endpoint. Returns parsed JSON."""
        payload: Dict[str, Any] = {
            "model": request.model,
            "messages": request.messages,
            "stream": stream,
            "max_tokens": request.max_tokens,
            "temperature": request.temperature,
        }
        # Only forward known-supported extra params; unknown ones are dropped.
        for key in ("top_p", "stop"):
            if key in request.extra_params:
                payload[key] = request.extra_params[key]

        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }

        async with httpx.AsyncClient(timeout=self._timeout) as client:
            resp = await client.post(
                f"{self._base_url}/chat/completions",
                json=payload,
                headers=headers,
            )
            resp.raise_for_status()
            return resp.json()

    async def _stream_chat_completions(
        self,
        request: ChatCompletionRequest,
        api_key: str,
    ) -> AsyncIterator[str]:
        """Yield raw SSE 'data:' lines from Groq's streaming endpoint."""
        payload: Dict[str, Any] = {
            "model": request.model,
            "messages": request.messages,
            "stream": True,
            "max_tokens": request.max_tokens,
            "temperature": request.temperature,
        }
        for key in ("top_p", "stop"):
            if key in request.extra_params:
                payload[key] = request.extra_params[key]

        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }

        async with httpx.AsyncClient(timeout=self._timeout) as client:
            async with client.stream(
                "POST",
                f"{self._base_url}/chat/completions",
                json=payload,
                headers=headers,
            ) as resp:
                resp.raise_for_status()
                async for line in resp.aiter_lines():
                    if line.startswith("data: "):
                        yield line[len("data: "):]

    # ── SSE parsing & response extraction ─────────────────────────────────

    def _parse_sse_line(self, data: str) -> SSEChunk:
        """Parse a single SSE data line into a normalized chunk."""
        stripped = data.strip()
        if stripped == "[DONE]":
            return SSEChunk(event_type="done", data="", is_done=True)
        try:
            payload = json.loads(stripped)
        except json.JSONDecodeError:
            return SSEChunk(event_type="message", data="", is_done=False)
        choices = payload.get("choices", [])
        if choices:
            delta = choices[0].get("delta", {})
            content = delta.get("content", "")
            finish_reason = choices[0].get("finish_reason")
            if finish_reason:
                return SSEChunk(
                    event_type="done",
                    data=content,
                    is_done=True,
                )
            return SSEChunk(
                event_type="message",
                data=content,
                is_done=False,
            )
        return SSEChunk(event_type="message", data="", is_done=False)

    def _extract_content(self, response: Dict[str, Any]) -> str:
        """Extract assistant content from a non-streaming response."""
        choices = response.get("choices", [])
        if not choices:
            return ""
        message = choices[0].get("message", {})
        return message.get("content", "")

    def _extract_finish_reason(self, response: Dict[str, Any]) -> Optional[str]:
        choices = response.get("choices", [])
        if not choices:
            return None
        return choices[0].get("finish_reason")

    def _normalize_http_error(self, error: httpx.HTTPStatusError) -> ProviderError:
        """Normalize an httpx HTTPStatusError into a ProviderError.

        The raw body is stored in .raw for debugging but never included
        in the error message to avoid leaking credentials.
        """
        status = error.response.status_code
        body = error.response.text[:200]
        category = _classify_http_error(status, body)
        retryable = category in (
            ProviderErrorCategory.RATE_LIMIT,
            ProviderErrorCategory.TRANSIENT,
        )
        return ProviderError(
            message=f"Groq HTTP {status}",
            category=category,
            status_code=status,
            provider=self.provider_id,
            retryable=retryable,
            raw=body,
        )


def _as_opt_int(value: Any) -> Optional[int]:
    """Coerce a value to Optional[int], returning None on failure."""
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None
