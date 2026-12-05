# Copyright 2026 OrQuanta — Apache License 2.0
"""
OrQuanta Gemini Provider Adapter — Phase 4
==========================================
Implements the ProviderAdapter contract for Google's Gemini API.

Design:
- Uses httpx directly (no google-generativeai dependency).
- Base URL: https://generativelanguage.googleapis.com/v1beta
- Reads GEMINI_API_KEY from environment at call time.
- Models: gemini-1.5-pro, gemini-1.5-flash, gemini-1.0-pro
- Supports streaming via streamGenerateContent.
- Never logs or returns API keys.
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
    ResolvedCredentials,
    ProviderError,
    SSEChunk,
    TokenUsage,
    ProviderAdapter,
)

logger = logging.getLogger("orquanta.inference.gemini_adapter")

GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"
GEMINI_API_KEY_ENV = "GEMINI_API_KEY"

# Model name mapping: OrQuanta model id -> Gemini model name
_GEMINI_MODELS: Dict[str, ModelInfo] = {
    "gemini-1.5-pro": ModelInfo(
        provider_id="gemini",
        model_id="gemini-1.5-pro",
        display_name="Gemini 1.5 Pro",
        capabilities=ModelCapabilities(streaming=True, tools=True, vision=True, context_window=2097152),
        pricing_tier="paid",
        rate_limits={"rpm": 1000},
    ),
    "gemini-1.5-flash": ModelInfo(
        provider_id="gemini",
        model_id="gemini-1.5-flash",
        display_name="Gemini 1.5 Flash",
        capabilities=ModelCapabilities(streaming=True, tools=True, vision=True, context_window=1048576),
        pricing_tier="paid",
        rate_limits={"rpm": 1000},
    ),
    "gemini-1.0-pro": ModelInfo(
        provider_id="gemini",
        model_id="gemini-1.0-pro",
        display_name="Gemini 1.0 Pro",
        capabilities=ModelCapabilities(streaming=True, tools=False, vision=False, context_window=30720),
        pricing_tier="paid",
        rate_limits={"rpm": 60},
    ),
}


def _get_gemini_api_key() -> str:
    return os.getenv(GEMINI_API_KEY_ENV, "")


def _classify_http_error(status_code: int, message: str) -> ProviderErrorCategory:
    if status_code in (401, 403):
        return ProviderErrorCategory.AUTH
    if status_code in (400, 422):
        return ProviderErrorCategory.INVALID_REQUEST
    if status_code == 429:
        return ProviderErrorCategory.RATE_LIMIT
    if 500 <= status_code < 600:
        return ProviderErrorCategory.TRANSIENT
    return ProviderErrorCategory.UNKNOWN


class GeminiAdapter(ProviderAdapter):
    provider_id = "gemini"
    display_name = "Google Gemini"

    def __init__(self, base_url: Optional[str] = None, timeout_seconds: int = 120):
        self._base_url = base_url or GEMINI_BASE_URL
        self._timeout = timeout_seconds

    # ── Identification & discovery ────────────────────────────────────────

    async def discover_models(
        self, credentials: Optional[ResolvedCredentials] = None
    ) -> List[ModelInfo]:
        return list(_GEMINI_MODELS.values())

    def get_capabilities(self, model: str) -> ModelCapabilities:
        info = _GEMINI_MODELS.get(model)
        return info.capabilities if info else ModelCapabilities()

    # ── Credentials ──────────────────────────────────────────────────────

    def resolve_credentials(
        self, user_id: str, org_id: str
    ) -> Optional[ResolvedCredentials]:
        api_key = _get_gemini_api_key()
        if not api_key:
            return None
        return ResolvedCredentials(
            credential_id="gemini-server-key",
            user_id=user_id,
            org_id=org_id,
            provider_id=self.provider_id,
            secret=api_key,
            created_at="",
            last_validated=None,
            is_valid=None,
        )

    def validate_credentials(self, credentials: ResolvedCredentials) -> bool:
        return bool(credentials and credentials.secret)

    # ── Chat completion ─────────────────────────────────────────────────

    async def chat_completion(
        self,
        request: ChatCompletionRequest,
        credentials: Optional[ResolvedCredentials],
    ) -> ChatCompletionResult:
        credentials = credentials or self.resolve_credentials("", "")
        if not credentials or not self.validate_credentials(credentials):
            raise ProviderError(
                "Gemini API key is not configured. Set GEMINI_API_KEY.",
                category=ProviderErrorCategory.AUTH,
                provider=self.provider_id,
                retryable=False,
            )

        start = time.time()
        try:
            result = await self._post_generate_content(
                request=request,
                api_key=credentials.secret,
                stream=False,
            )
        except httpx.HTTPStatusError as e:
            raise self._normalize_http_error(e) from e
        except httpx.TimeoutException as e:
            raise ProviderError(
                f"Gemini request timed out after {self._timeout}s",
                category=ProviderErrorCategory.TRANSIENT,
                provider=self.provider_id,
                retryable=True,
                raw=str(e),
            ) from e
        except ProviderError:
            raise
        except Exception as e:
            raise ProviderError(
                f"Gemini inference failed: {e}",
                category=ProviderErrorCategory.UNKNOWN,
                provider=self.provider_id,
                retryable=False,
                raw=str(e),
            ) from e

        elapsed_ms = int((time.time() - start) * 1000)
        usage = self.extract_usage(result)
        content = self._extract_content(result)
        finish_reason = self._extract_finish_reason(result)
        request_id = result.get("candidates", [{}])[0].get("message", {}).get("message_id")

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
        credentials = credentials or self.resolve_credentials("", "")
        if not credentials or not self.validate_credentials(credentials):
            yield SSEChunk(
                event_type="error",
                data="Gemini API key is not configured. Set GEMINI_API_KEY.",
                is_done=True,
            )
            return

        start = time.time()
        full_content = ""
        try:
            async for chunk in self._stream_generate_content(
                request=request,
                api_key=credentials.secret,
            ):
                if chunk.is_done:
                    break
                if chunk.data:
                    full_content += chunk.data
                    yield chunk

            elapsed_ms = int((time.time() - start) * 1000)
            usage = self._estimate_usage(request, full_content)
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
                    "latency_ms": elapsed_ms,
                }),
                is_done=True,
            )
        except httpx.HTTPStatusError as e:
            yield SSEChunk(event_type="error", data=str(self._normalize_http_error(e)), is_done=True)
        except httpx.TimeoutException as e:
            yield SSEChunk(event_type="error", data=f"Gemini stream timed out after {self._timeout}s", is_done=True)
        except ProviderError as e:
            yield SSEChunk(event_type="error", data=str(e), is_done=True)
        except Exception as e:
            yield SSEChunk(event_type="error", data=f"Gemini stream failed: {e}", is_done=True)

    # ── Error normalization & usage ─────────────────────────────────────

    def normalize_error(self, error: Exception) -> ProviderError:
        if isinstance(error, ProviderError):
            return error
        if isinstance(error, httpx.HTTPStatusError):
            return self._normalize_http_error(error)
        if isinstance(error, httpx.TimeoutException):
            return ProviderError(
                f"Gemini request timed out after {self._timeout}s",
                category=ProviderErrorCategory.TRANSIENT,
                provider=self.provider_id,
                retryable=True,
                raw=str(error),
            )
        return ProviderError(
            f"Gemini error: {error}",
            category=ProviderErrorCategory.UNKNOWN,
            provider=self.provider_id,
            retryable=False,
            raw=str(error),
        )

    def extract_usage(self, response: Dict[str, Any]) -> TokenUsage:
        usage_meta = response.get("usageMetadata", {}) or {}
        return TokenUsage(
            prompt_tokens=_as_opt_int(usage_meta.get("promptTokenCount")),
            completion_tokens=_as_opt_int(usage_meta.get("candidatesTokenCount")),
            total_tokens=_as_opt_int(usage_meta.get("totalTokenCount")),
        )

    async def health_check(
        self, credentials: Optional[ResolvedCredentials] = None
    ) -> HealthStatus:
        credentials = credentials or self.resolve_credentials("", "")
        if not credentials or not self.validate_credentials(credentials):
            return HealthStatus(healthy=False, error="Gemini API key not configured")
        start = time.time()
        try:
            async with httpx.AsyncClient(timeout=10) as client:
                resp = await client.get(
                    f"{self._base_url}/models",
                    params={"key": credentials.secret},
                )
                elapsed_ms = int((time.time() - start) * 1000)
                if resp.status_code == 200:
                    return HealthStatus(healthy=True, latency_ms=elapsed_ms)
                return HealthStatus(
                    healthy=False,
                    latency_ms=elapsed_ms,
                    error=f"Gemini health check HTTP {resp.status_code}",
                )
        except Exception as e:
            return HealthStatus(healthy=False, error=f"Gemini health check failed: {e}")

    # ── Internal HTTP helpers ───────────────────────────────────────────

    def _gemini_model_name(self, model_id: str) -> str:
        """Map OrQuanta model id to Gemini model name."""
        info = _GEMINI_MODELS.get(model_id)
        if info:
            return info.model_id
        return model_id

    def _convert_messages(self, messages: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Convert OpenAI-style messages to Gemini content format."""
        gemini_messages = []
        for m in messages:
            role = m.get("role", "user")
            # Gemini uses 'user' and 'model' roles
            gemini_role = "model" if role == "assistant" else "user"
            gemini_messages.append({
                "role": gemini_role,
                "parts": [{"text": m.get("content", "")}],
            })
        return gemini_messages

    async def _post_generate_content(
        self,
        request: ChatCompletionRequest,
        api_key: str,
        stream: bool,
    ) -> Dict[str, Any]:
        model_name = self._gemini_model_name(request.model)
        endpoint = "streamGenerateContent" if stream else "generateContent"
        url = f"{self._base_url}/models/{model_name}:{endpoint}?key={api_key}"

        contents = self._convert_messages(request.messages)
        payload: Dict[str, Any] = {
            "contents": contents,
            "generationConfig": {
                "temperature": request.temperature,
                "maxOutputTokens": request.max_tokens,
            },
        }
        for key in ("top_p", "stop"):
            if key in request.extra_params:
                payload["generationConfig"][key] = request.extra_params[key]

        headers = {"Content-Type": "application/json"}

        async with httpx.AsyncClient(timeout=self._timeout) as client:
            resp = await client.post(url, json=payload, headers=headers)
            resp.raise_for_status()
            if stream:
                # SSE streaming handled separately
                return {}
            return resp.json()

    async def _stream_generate_content(
        self,
        request: ChatCompletionRequest,
        api_key: str,
    ) -> AsyncIterator[SSEChunk]:
        model_name = self._gemini_model_name(request.model)
        url = f"{self._base_url}/models/{model_name}:streamGenerateContent?key={api_key}"

        contents = self._convert_messages(request.messages)
        payload: Dict[str, Any] = {
            "contents": contents,
            "generationConfig": {
                "temperature": request.temperature,
                "maxOutputTokens": request.max_tokens,
            },
        }
        for key in ("top_p", "stop"):
            if key in request.extra_params:
                payload["generationConfig"][key] = request.extra_params[key]

        headers = {"Content-Type": "application/json"}

        async with httpx.AsyncClient(timeout=self._timeout) as client:
            async with client.stream("POST", url, json=payload, headers=headers) as resp:
                resp.raise_for_status()
                async for line in resp.aiter_lines():
                    if line.startswith("data: "):
                        data = line[len("data: "):]
                        try:
                            payload = json.loads(data)
                        except json.JSONDecodeError:
                            continue
                        candidates = payload.get("candidates", [])
                        if candidates:
                            content = candidates[0].get("content", {})
                            parts = content.get("parts", [])
                            if parts:
                                text = parts[0].get("text", "")
                                finish_reason = candidates[0].get("finishReason")
                                if finish_reason:
                                    yield SSEChunk(event_type="done", data=text, is_done=True)
                                else:
                                    yield SSEChunk(event_type="message", data=text, is_done=False)

    def _extract_content(self, response: Dict[str, Any]) -> str:
        candidates = response.get("candidates", [])
        if not candidates:
            return ""
        content = candidates[0].get("content", {})
        parts = content.get("parts", [])
        if parts:
            return parts[0].get("text", "")
        return ""

    def _extract_finish_reason(self, response: Dict[str, Any]) -> Optional[str]:
        candidates = response.get("candidates", [])
        if not candidates:
            return None
        return candidates[0].get("finishReason")

    def _normalize_http_error(self, error: httpx.HTTPStatusError) -> ProviderError:
        status = error.response.status_code
        body = error.response.text[:200]
        category = _classify_http_error(status, body)
        retryable = category in (ProviderErrorCategory.RATE_LIMIT, ProviderErrorCategory.TRANSIENT)
        return ProviderError(
            message=f"Gemini HTTP {status}",
            category=category,
            status_code=status,
            provider=self.provider_id,
            retryable=retryable,
            raw=body,
        )

    def _estimate_usage(self, request: ChatCompletionRequest, content: str) -> TokenUsage:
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
