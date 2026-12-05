# Copyright 2026 OrQuanta — Apache License 2.0
"""
OrQuanta Cloudflare Workers AI Provider Adapter — Phase 4
=========================================================
Implements the ProviderAdapter contract for Cloudflare Workers AI.

Design:
- Base URL: https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/run/
- Reads CLOUDFLARE_API_TOKEN and CLOUDFLARE_ACCOUNT_ID from environment.
- Never logs or returns API tokens.
- Models: @cf/meta/llama-3.1-8b-instruct, etc.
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

logger = logging.getLogger("orquanta.inference.cloudflare_adapter")

CLOUDFLARE_BASE_URL_ENV = "CLOUDFLARE_BASE_URL"
CLOUDFLARE_ACCOUNT_ID_ENV = "CLOUDFLARE_ACCOUNT_ID"
CLOUDFLARE_API_TOKEN_ENV = "CLOUDFLARE_API_TOKEN"

_CLOUDFLARE_MODELS: Dict[str, ModelInfo] = {
    "cloudflare/@cf/meta/llama-3.1-8b-instruct": ModelInfo(
        provider_id="cloudflare",
        model_id="cloudflare/@cf/meta/llama-3.1-8b-instruct",
        display_name="Llama-3.1-8B-Instruct (Cloudflare Workers AI)",
        capabilities=ModelCapabilities(streaming=True, tools=False, vision=False, context_window=131072),
        pricing_tier="free",
        rate_limits={"rpm": 100},
    ),
    "cloudflare/@cf/meta/llama-3.1-70b-instruct": ModelInfo(
        provider_id="cloudflare",
        model_id="cloudflare/@cf/meta/llama-3.1-70b-instruct",
        display_name="Llama-3.1-70B-Instruct (Cloudflare Workers AI)",
        capabilities=ModelCapabilities(streaming=True, tools=True, vision=False, context_window=131072),
        pricing_tier="paid",
        rate_limits={"rpm": 50},
    ),
}


def _get_cloudflare_config() -> tuple[Optional[str], Optional[str], Optional[str]]:
    base_url = os.getenv(CLOUDFLARE_BASE_URL_ENV)
    account_id = os.getenv(CLOUDFLARE_ACCOUNT_ID_ENV)
    api_token = os.getenv(CLOUDFLARE_API_TOKEN_ENV)
    return base_url, account_id, api_token


def _build_model_url(model_id: str, account_id: str) -> str:
    # model_id is like "cloudflare/@cf/meta/llama-3.1-8b-instruct"
    # Strip the "cloudflare/" prefix to get the Workers AI model slug
    slug = model_id
    if slug.startswith("cloudflare/"):
        slug = slug[len("cloudflare/"):]
    return f"https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/run/{slug}"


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


class CloudflareAdapter(ProviderAdapter):
    provider_id = "cloudflare"
    display_name = "Cloudflare Workers AI"

    def __init__(self, base_url: Optional[str] = None, timeout_seconds: int = 120):
        self._base_url = base_url
        self._timeout = timeout_seconds

    # ── Identification & discovery ────────────────────────────────────────

    async def discover_models(
        self, credentials: Optional[ResolvedCredentials] = None
    ) -> List[ModelInfo]:
        _, account_id, api_token = _get_cloudflare_config()
        if not account_id or not api_token:
            return list(_CLOUDFLARE_MODELS.values())
        # Optionally query Cloudflare for available models — curated fallback is safer.
        return list(_CLOUDFLARE_MODELS.values())

    def get_capabilities(self, model: str) -> ModelCapabilities:
        info = _CLOUDFLARE_MODELS.get(model)
        return info.capabilities if info else ModelCapabilities(streaming=True)

    # ── Credentials ──────────────────────────────────────────────────────

    def resolve_credentials(
        self, user_id: str, org_id: str
    ) -> Optional[ResolvedCredentials]:
        _, account_id, api_token = _get_cloudflare_config()
        if not account_id or not api_token:
            return None
        return ResolvedCredentials(
            credential_id="cloudflare-server-key",
            user_id=user_id,
            org_id=org_id,
            provider_id=self.provider_id,
            secret=api_token,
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
                "Cloudflare Workers AI is not configured. Set CLOUDFLARE_API_TOKEN and CLOUDFLARE_ACCOUNT_ID.",
                category=ProviderErrorCategory.AUTH,
                provider=self.provider_id,
                retryable=False,
            )

        _, account_id, _ = _get_cloudflare_config()
        url = _build_model_url(request.model, account_id or "")

        start = time.time()
        try:
            result = await self._post_workers_ai(
                url=url,
                request=request,
                api_token=credentials.secret,
                stream=False,
            )
        except httpx.HTTPStatusError as e:
            raise self._normalize_http_error(e) from e
        except httpx.TimeoutException as e:
            raise ProviderError(
                f"Cloudflare request timed out after {self._timeout}s",
                category=ProviderErrorCategory.TRANSIENT,
                provider=self.provider_id,
                retryable=True,
                raw=str(e),
            ) from e
        except ProviderError:
            raise
        except Exception as e:
            raise ProviderError(
                f"Cloudflare inference failed: {e}",
                category=ProviderErrorCategory.UNKNOWN,
                provider=self.provider_id,
                retryable=False,
                raw=str(e),
            ) from e

        elapsed_ms = int((time.time() - start) * 1000)
        usage = self.extract_usage(result)
        content = self._extract_content(result)
        finish_reason = self._extract_finish_reason(result)

        return ChatCompletionResult(
            provider=self.provider_id,
            model=request.model,
            content=content,
            finish_reason=finish_reason,
            usage=usage,
            request_id=result.get("request_id"),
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
                data="Cloudflare Workers AI is not configured.",
                is_done=True,
            )
            return

        _, account_id, _ = _get_cloudflare_config()
        url = _build_model_url(request.model, account_id or "")

        start = time.time()
        full_content = ""
        try:
            async for chunk in self._stream_workers_ai(
                url=url,
                request=request,
                api_token=credentials.secret,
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
            yield SSEChunk(event_type="error", data=f"Cloudflare stream timed out after {self._timeout}s", is_done=True)
        except ProviderError as e:
            yield SSEChunk(event_type="error", data=str(e), is_done=True)
        except Exception as e:
            yield SSEChunk(event_type="error", data=f"Cloudflare stream failed: {e}", is_done=True)

    # ── Error normalization & usage ─────────────────────────────────────

    def normalize_error(self, error: Exception) -> ProviderError:
        if isinstance(error, ProviderError):
            return error
        if isinstance(error, httpx.HTTPStatusError):
            return self._normalize_http_error(error)
        if isinstance(error, httpx.TimeoutException):
            return ProviderError(
                f"Cloudflare request timed out after {self._timeout}s",
                category=ProviderErrorCategory.TRANSIENT,
                provider=self.provider_id,
                retryable=True,
                raw=str(error),
            )
        return ProviderError(
            f"Cloudflare error: {error}",
            category=ProviderErrorCategory.UNKNOWN,
            provider=self.provider_id,
            retryable=False,
            raw=str(error),
        )

    def extract_usage(self, response: Dict[str, Any]) -> TokenUsage:
        # Cloudflare returns usage in response.result.usage
        result = response.get("result", {}) or {}
        usage = result.get("usage", {}) or {}
        return TokenUsage(
            prompt_tokens=_as_opt_int(usage.get("prompt_tokens")),
            completion_tokens=_as_opt_int(usage.get("completion_tokens")),
            total_tokens=_as_opt_int(usage.get("total_tokens")),
        )

    async def health_check(
        self, credentials: Optional[ResolvedCredentials] = None
    ) -> HealthStatus:
        _, account_id, api_token = _get_cloudflare_config()
        if not account_id or not api_token:
            return HealthStatus(healthy=False, error="Cloudflare Workers AI not configured")
        start = time.time()
        try:
            async with httpx.AsyncClient(timeout=10) as client:
                resp = await client.get(
                    f"https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/models",
                    headers={"Authorization": f"Bearer {api_token}"},
                )
                elapsed_ms = int((time.time() - start) * 1000)
                if resp.status_code == 200:
                    return HealthStatus(healthy=True, latency_ms=elapsed_ms)
                return HealthStatus(
                    healthy=False,
                    latency_ms=elapsed_ms,
                    error=f"Cloudflare health check HTTP {resp.status_code}",
                )
        except Exception as e:
            return HealthStatus(healthy=False, error=f"Cloudflare health check failed: {e}")

    # ── Internal HTTP helpers ───────────────────────────────────────────

    async def _post_workers_ai(
        self,
        url: str,
        request: ChatCompletionRequest,
        api_token: str,
        stream: bool,
    ) -> Dict[str, Any]:
        messages = [
            {"role": m.get("role", "user"), "content": m.get("content", "")}
            for m in request.messages
        ]
        payload: Dict[str, Any] = {
            "messages": messages,
            "max_tokens": request.max_tokens,
            "temperature": request.temperature,
            "stream": stream,
        }
        for key in ("top_p", "stop"):
            if key in request.extra_params:
                payload[key] = request.extra_params[key]

        headers = {
            "Authorization": f"Bearer {api_token}",
            "Content-Type": "application/json",
        }

        async with httpx.AsyncClient(timeout=self._timeout) as client:
            resp = await client.post(url, json=payload, headers=headers)
            resp.raise_for_status()
            return resp.json()

    async def _stream_workers_ai(
        self,
        url: str,
        request: ChatCompletionRequest,
        api_token: str,
    ) -> AsyncIterator[SSEChunk]:
        messages = [
            {"role": m.get("role", "user"), "content": m.get("content", "")}
            for m in request.messages
        ]
        payload: Dict[str, Any] = {
            "messages": messages,
            "max_tokens": request.max_tokens,
            "temperature": request.temperature,
            "stream": True,
        }

        headers = {
            "Authorization": f"Bearer {api_token}",
            "Content-Type": "application/json",
        }

        async with httpx.AsyncClient(timeout=self._timeout) as client:
            async with client.stream("POST", url, json=payload, headers=headers) as resp:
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
                        result = payload.get("result", {}) or {}
                        content = result.get("response", "")
                        if content:
                            yield SSEChunk(event_type="message", data=content, is_done=False)

    def _extract_content(self, response: Dict[str, Any]) -> str:
        result = response.get("result", {}) or {}
        return result.get("response", "")

    def _extract_finish_reason(self, response: Dict[str, Any]) -> Optional[str]:
        result = response.get("result", {}) or {}
        return result.get("finish_reason")

    def _normalize_http_error(self, error: httpx.HTTPStatusError) -> ProviderError:
        status = error.response.status_code
        body = error.response.text[:200]
        category = _classify_http_error(status, body)
        retryable = category in (ProviderErrorCategory.RATE_LIMIT, ProviderErrorCategory.TRANSIENT)
        return ProviderError(
            message=f"Cloudflare HTTP {status}",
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
