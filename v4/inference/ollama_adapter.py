# Copyright 2026 OrQuanta — Apache License 2.0
"""
OrQuanta Ollama Provider Adapter — Phase 4
==========================================
Implements the ProviderAdapter contract for Ollama (local LLM inference).

Design:
- Connects to a local Ollama instance (default http://localhost:11434).
- No API key required — Ollama runs locally without authentication.
- Base URL configurable via OLLAMA_BASE_URL env var.
- Models discovered from the local Ollama instance.
- Supports streaming via /api/chat.
- Never logs or returns sensitive data.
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

logger = logging.getLogger("orquanta.inference.ollama_adapter")

OLLAMA_BASE_URL_ENV = "OLLAMA_BASE_URL"
OLLAMA_DEFAULT_BASE_URL = "http://localhost:11434"


def _get_ollama_base_url() -> str:
    return os.getenv(OLLAMA_BASE_URL_ENV, OLLAMA_DEFAULT_BASE_URL).rstrip("/")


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


class OllamaAdapter(ProviderAdapter):
    provider_id = "ollama"
    display_name = "Ollama (Local)"

    def __init__(self, base_url: Optional[str] = None, timeout_seconds: int = 120):
        self._base_url = base_url or _get_ollama_base_url()
        self._timeout = timeout_seconds
        self._models: Dict[str, ModelInfo] = {}

    # ── Identification & discovery ────────────────────────────────────────

    async def discover_models(
        self, credentials: Optional[ResolvedCredentials] = None
    ) -> List[ModelInfo]:
        """Discover models from the local Ollama instance.

        Falls back to an empty list if Ollama is not running — never raises.
        """
        try:
            async with httpx.AsyncClient(timeout=10) as client:
                resp = await client.get(f"{self._base_url}/api/tags")
                if resp.status_code == 200:
                    data = resp.json()
                    models = []
                    for m in data.get("models", []):
                        name = m.get("name", "")
                        if not name:
                            continue
                        models.append(ModelInfo(
                            provider_id="ollama",
                            model_id=name,
                            display_name=name,
                            capabilities=ModelCapabilities(
                                streaming=True,
                                tools=False,
                                vision=False,
                                context_window=_as_opt_int(m.get("context_length")) or 4096,
                            ),
                            pricing_tier="free",
                        ))
                    self._models = {m.model_id: m for m in models}
                    return models
        except Exception as exc:
            logger.debug("[Ollama] Could not discover models: %s", exc)
        return list(self._models.values())

    def get_capabilities(self, model: str) -> ModelCapabilities:
        info = self._models.get(model)
        return info.capabilities if info else ModelCapabilities(streaming=True)

    # ── Credentials ──────────────────────────────────────────────────────

    def resolve_credentials(
        self, user_id: str, org_id: str
    ) -> Optional[ResolvedCredentials]:
        # Ollama requires no credentials for local use.
        return ResolvedCredentials(
            credential_id="ollama-local",
            user_id=user_id,
            org_id=org_id,
            provider_id=self.provider_id,
            secret="",
            created_at="",
            last_validated=None,
            is_valid=True,
        )

    def validate_credentials(self, credentials: ResolvedCredentials) -> bool:
        # Ollama is local — credentials are always "valid" if the instance is reachable.
        return bool(credentials)

    # ── Chat completion ─────────────────────────────────────────────────

    async def chat_completion(
        self,
        request: ChatCompletionRequest,
        credentials: Optional[ResolvedCredentials],
    ) -> ChatCompletionResult:
        if not credentials or not self.validate_credentials(credentials):
            raise ProviderError(
                "Ollama instance is not available.",
                category=ProviderErrorCategory.TRANSIENT,
                provider=self.provider_id,
                retryable=True,
            )

        start = time.time()
        try:
            result = await self._post_chat(
                request=request,
                stream=False,
            )
        except httpx.HTTPStatusError as e:
            raise self._normalize_http_error(e) from e
        except httpx.TimeoutException as e:
            raise ProviderError(
                f"Ollama request timed out after {self._timeout}s",
                category=ProviderErrorCategory.TRANSIENT,
                provider=self.provider_id,
                retryable=True,
                raw=str(e),
            ) from e
        except ProviderError:
            raise
        except Exception as e:
            raise ProviderError(
                f"Ollama inference failed: {e}",
                category=ProviderErrorCategory.UNKNOWN,
                provider=self.provider_id,
                retryable=False,
                raw=str(e),
            ) from e

        elapsed_ms = int((time.time() - start) * 1000)
        usage = self.extract_usage(result)
        content = result.get("message", {}).get("content", "")
        finish_reason = result.get("done_reason")

        return ChatCompletionResult(
            provider=self.provider_id,
            model=request.model,
            content=content,
            finish_reason=finish_reason,
            usage=usage,
            request_id=result.get("id"),
            latency_ms=elapsed_ms,
            raw_response=result,
        )

    async def chat_completion_stream(
        self,
        request: ChatCompletionRequest,
        credentials: Optional[ResolvedCredentials],
    ) -> AsyncIterator[SSEChunk]:
        if not credentials or not self.validate_credentials(credentials):
            yield SSEChunk(
                event_type="error",
                data="Ollama instance is not available.",
                is_done=True,
            )
            return

        start = time.time()
        full_content = ""
        try:
            async for chunk in self._stream_chat(
                request=request,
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
            yield SSEChunk(event_type="error", data=f"Ollama stream timed out after {self._timeout}s", is_done=True)
        except ProviderError as e:
            yield SSEChunk(event_type="error", data=str(e), is_done=True)
        except Exception as e:
            yield SSEChunk(event_type="error", data=f"Ollama stream failed: {e}", is_done=True)

    # ── Error normalization & usage ─────────────────────────────────────

    def normalize_error(self, error: Exception) -> ProviderError:
        if isinstance(error, ProviderError):
            return error
        if isinstance(error, httpx.HTTPStatusError):
            return self._normalize_http_error(error)
        if isinstance(error, httpx.TimeoutException):
            return ProviderError(
                f"Ollama request timed out after {self._timeout}s",
                category=ProviderErrorCategory.TRANSIENT,
                provider=self.provider_id,
                retryable=True,
                raw=str(error),
            )
        return ProviderError(
            f"Ollama error: {error}",
            category=ProviderErrorCategory.UNKNOWN,
            provider=self.provider_id,
            retryable=False,
            raw=str(error),
        )

    def extract_usage(self, response: Dict[str, Any]) -> TokenUsage:
        # Ollama returns prompt_eval_count and eval_count
        return TokenUsage(
            prompt_tokens=_as_opt_int(response.get("prompt_eval_count")),
            completion_tokens=_as_opt_int(response.get("eval_count")),
            total_tokens=(
                (_as_opt_int(response.get("prompt_eval_count")) or 0)
                + (_as_opt_int(response.get("eval_count")) or 0)
            ) or None,
        )

    async def health_check(
        self, credentials: Optional[ResolvedCredentials] = None
    ) -> HealthStatus:
        start = time.time()
        try:
            async with httpx.AsyncClient(timeout=10) as client:
                resp = await client.get(f"{self._base_url}/api/tags")
                elapsed_ms = int((time.time() - start) * 1000)
                if resp.status_code == 200:
                    return HealthStatus(healthy=True, latency_ms=elapsed_ms)
                return HealthStatus(
                    healthy=False,
                    latency_ms=elapsed_ms,
                    error=f"Ollama health check HTTP {resp.status_code}",
                )
        except Exception as e:
            return HealthStatus(healthy=False, error=f"Ollama health check failed: {e}")

    # ── Internal HTTP helpers ───────────────────────────────────────────

    async def _post_chat(
        self,
        request: ChatCompletionRequest,
        stream: bool,
    ) -> Dict[str, Any]:
        messages = [
            {"role": m.get("role", "user"), "content": m.get("content", "")}
            for m in request.messages
        ]
        payload: Dict[str, Any] = {
            "model": request.model,
            "messages": messages,
            "stream": stream,
            "options": {
                "temperature": request.temperature,
                "num_predict": request.max_tokens,
            },
        }
        for key in ("top_p", "stop"):
            if key in request.extra_params:
                payload["options"][key] = request.extra_params[key]

        headers = {"Content-Type": "application/json"}

        async with httpx.AsyncClient(timeout=self._timeout) as client:
            resp = await client.post(
                f"{self._base_url}/api/chat",
                json=payload,
                headers=headers,
            )
            resp.raise_for_status()
            return resp.json()

    async def _stream_chat(
        self,
        request: ChatCompletionRequest,
    ) -> AsyncIterator[SSEChunk]:
        messages = [
            {"role": m.get("role", "user"), "content": m.get("content", "")}
            for m in request.messages
        ]
        payload: Dict[str, Any] = {
            "model": request.model,
            "messages": messages,
            "stream": True,
            "options": {
                "temperature": request.temperature,
                "num_predict": request.max_tokens,
            },
        }

        headers = {"Content-Type": "application/json"}

        async with httpx.AsyncClient(timeout=self._timeout) as client:
            async with client.stream(
                "POST",
                f"{self._base_url}/api/chat",
                json=payload,
                headers=headers,
            ) as resp:
                resp.raise_for_status()
                async for line in resp.aiter_lines():
                    if not line.strip():
                        continue
                    try:
                        payload = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    message = payload.get("message", {})
                    content = message.get("content", "")
                    if content:
                        yield SSEChunk(event_type="message", data=content, is_done=False)
                    if payload.get("done"):
                        yield SSEChunk(event_type="done", data="", is_done=True)
                        return

    def _normalize_http_error(self, error: httpx.HTTPStatusError) -> ProviderError:
        status = error.response.status_code
        body = error.response.text[:200]
        category = _classify_http_error(status, body)
        retryable = category in (ProviderErrorCategory.RATE_LIMIT, ProviderErrorCategory.TRANSIENT)
        return ProviderError(
            message=f"Ollama HTTP {status}",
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
