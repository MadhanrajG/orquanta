# Copyright 2026 OrQuanta — Apache License 2.0
"""
OrQuanta OpenRouter Provider Adapter — Phase 4
==============================================
Implements the ProviderAdapter contract for OpenRouter (model aggregator).

Design:
- OpenAI-compatible chat/completions endpoint.
- Base URL: https://openrouter.ai/api/v1
- Reads OPENROUTER_API_KEY from environment at call time.
- Requires HTTP-Referer and X-Title headers (OpenRouter policy).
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

logger = logging.getLogger("orquanta.inference.openrouter_adapter")

OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
OPENROUTER_API_KEY_ENV = "OPENROUTER_API_KEY"

# Curated OpenRouter model list (offline fallback when API key absent)
_OPENROUTER_MODELS: Dict[str, ModelInfo] = {
    "openrouter/meta-llama/llama-3.1-8b-instruct": ModelInfo(
        provider_id="openrouter",
        model_id="openrouter/meta-llama/llama-3.1-8b-instruct",
        display_name="LLaMA 3.1 8B Instruct (OpenRouter)",
        capabilities=ModelCapabilities(streaming=True, tools=True, context_window=131072),
        pricing_tier="free",
    ),
    "openrouter/meta-llama/llama-3.1-70b-instruct": ModelInfo(
        provider_id="openrouter",
        model_id="openrouter/meta-llama/llama-3.1-70b-instruct",
        display_name="LLaMA 3.1 70B Instruct (OpenRouter)",
        capabilities=ModelCapabilities(streaming=True, tools=True, context_window=131072),
        pricing_tier="paid",
    ),
    "openrouter/anthropic/claude-3.5-sonnet": ModelInfo(
        provider_id="openrouter",
        model_id="openrouter/anthropic/claude-3.5-sonnet",
        display_name="Claude 3.5 Sonnet (OpenRouter)",
        capabilities=ModelCapabilities(streaming=True, tools=True, vision=True, context_window=200000),
        pricing_tier="paid",
    ),
    "openrouter/google/gemini-1.5-pro": ModelInfo(
        provider_id="openrouter",
        model_id="openrouter/google/gemini-1.5-pro",
        display_name="Gemini 1.5 Pro (OpenRouter)",
        capabilities=ModelCapabilities(streaming=True, tools=True, vision=True, context_window=2097152),
        pricing_tier="paid",
    ),
    "openrouter/mistralai/mistral-7b-instruct": ModelInfo(
        provider_id="openrouter",
        model_id="openrouter/mistralai/mistral-7b-instruct",
        display_name="Mistral 7B Instruct (OpenRouter)",
        capabilities=ModelCapabilities(streaming=True, tools=False, context_window=32768),
        pricing_tier="free",
    ),
}


def _get_openrouter_api_key() -> str:
    return os.getenv(OPENROUTER_API_KEY_ENV, "")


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


class OpenRouterAdapter(ProviderAdapter):
    provider_id = "openrouter"
    display_name = "OpenRouter"

    def __init__(self, base_url: Optional[str] = None, timeout_seconds: int = 120):
        self._base_url = base_url or OPENROUTER_BASE_URL
        self._timeout = timeout_seconds

    async def discover_models(
        self, credentials: Optional[ResolvedCredentials] = None
    ) -> List[ModelInfo]:
        # Try live listing when credentials available; otherwise curated fallback.
        if credentials and credentials.secret:
            try:
                async with httpx.AsyncClient(timeout=10) as client:
                    resp = await client.get(
                        f"{self._base_url}/models",
                        headers={"Authorization": f"Bearer {credentials.secret}"},
                    )
                    if resp.status_code == 200:
                        data = resp.json()
                        models = []
                        for m in data.get("data", []):
                            mid = m.get("id", "")
                            models.append(ModelInfo(
                                provider_id="openrouter",
                                model_id=mid,
                                display_name=m.get("name", mid),
                                capabilities=ModelCapabilities(
                                    streaming=m.get("architecture", {}).get("input_modalities", []) and True or False,
                                    tools=m.get("architecture", {}).get("input_modalities", []) and True or False,
                                    context_window=m.get("context_length", 4096),
                                ),
                                pricing_tier="paid" if m.get("pricing", {}).get("prompt", 0) > 0 else "free",
                            ))
                        return models
            except Exception:
                pass
        return list(_OPENROUTER_MODELS.values())

    def get_capabilities(self, model: str) -> ModelCapabilities:
        info = _OPENROUTER_MODELS.get(model)
        return info.capabilities if info else ModelCapabilities(streaming=True)

    def resolve_credentials(
        self, user_id: str, org_id: str
    ) -> Optional[ResolvedCredentials]:
        api_key = _get_openrouter_api_key()
        if not api_key:
            return None
        return ResolvedCredentials(
            credential_id="openrouter-server-key",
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

    async def chat_completion(
        self,
        request: ChatCompletionRequest,
        credentials: Optional[ResolvedCredentials],
    ) -> ChatCompletionResult:
        credentials = credentials or self.resolve_credentials("", "")
        if not credentials or not self.validate_credentials(credentials):
            raise ProviderError(
                "OpenRouter API key is not configured. Set OPENROUTER_API_KEY.",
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
                f"OpenRouter request timed out after {self._timeout}s",
                category=ProviderErrorCategory.TRANSIENT,
                provider=self.provider_id,
                retryable=True,
                raw=str(e),
            ) from e
        except ProviderError:
            raise
        except Exception as e:
            raise ProviderError(
                f"OpenRouter inference failed: {e}",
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
        credentials = credentials or self.resolve_credentials("", "")
        if not credentials or not self.validate_credentials(credentials):
            yield SSEChunk(
                event_type="error",
                data="OpenRouter API key is not configured. Set OPENROUTER_API_KEY.",
                is_done=True,
            )
            return

        start = time.time()
        full_content = ""
        try:
            async for chunk in self._stream_chat_completions(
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
            yield SSEChunk(event_type="error", data=f"OpenRouter stream timed out after {self._timeout}s", is_done=True)
        except ProviderError as e:
            yield SSEChunk(event_type="error", data=str(e), is_done=True)
        except Exception as e:
            yield SSEChunk(event_type="error", data=f"OpenRouter stream failed: {e}", is_done=True)

    def normalize_error(self, error: Exception) -> ProviderError:
        if isinstance(error, ProviderError):
            return error
        if isinstance(error, httpx.HTTPStatusError):
            return self._normalize_http_error(error)
        if isinstance(error, httpx.TimeoutException):
            return ProviderError(
                f"OpenRouter request timed out after {self._timeout}s",
                category=ProviderErrorCategory.TRANSIENT,
                provider=self.provider_id,
                retryable=True,
                raw=str(error),
            )
        return ProviderError(
            f"OpenRouter error: {error}",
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
        credentials = credentials or self.resolve_credentials("", "")
        if not credentials or not self.validate_credentials(credentials):
            return HealthStatus(healthy=False, error="OpenRouter API key not configured")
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
                    error=f"OpenRouter health check HTTP {resp.status_code}",
                )
        except Exception as e:
            return HealthStatus(healthy=False, error=f"OpenRouter health check failed: {e}")

    async def _post_chat_completions(
        self,
        request: ChatCompletionRequest,
        api_key: str,
        stream: bool,
    ) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "model": request.model,
            "messages": request.messages,
            "stream": stream,
            "max_tokens": request.max_tokens,
            "temperature": request.temperature,
        }
        for key in ("top_p", "stop"):
            if key in request.extra_params:
                payload[key] = request.extra_params[key]

        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "HTTP-Referer": "https://orquanta.ai",
            "X-Title": "OrQuanta",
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
    ) -> AsyncIterator[SSEChunk]:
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
            "HTTP-Referer": "https://orquanta.ai",
            "X-Title": "OrQuanta",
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
                        data = line[len("data: "):].strip()
                        if data == "[DONE]":
                            yield SSEChunk(event_type="done", data="", is_done=True)
                            return
                        try:
                            payload = json.loads(data)
                        except json.JSONDecodeError:
                            continue
                        choices = payload.get("choices", [])
                        if choices:
                            delta = choices[0].get("delta", {})
                            content = delta.get("content", "")
                            finish_reason = choices[0].get("finish_reason")
                            if finish_reason:
                                yield SSEChunk(event_type="done", data=content, is_done=True)
                            elif content:
                                yield SSEChunk(event_type="message", data=content, is_done=False)

    def _extract_content(self, response: Dict[str, Any]) -> str:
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
        status = error.response.status_code
        body = error.response.text[:200]
        category = _classify_http_error(status, body)
        retryable = category in (ProviderErrorCategory.RATE_LIMIT, ProviderErrorCategory.TRANSIENT)
        return ProviderError(
            message=f"OpenRouter HTTP {status}",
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
