# Copyright 2026 OrQuanta — Apache License 2.0
"""
OrQuanta Amazon Ergo 1.0 Self-Hosted Open-Weights Adapter (Mode B)
==================================================================
Supports connecting an enterprise-operated self-hosted Amazon Ergo 1.0 endpoint
running OpenAI-compatible serving software (vLLM or SGLang).

Important operational truth:
- Amazon Ergo 1.0 open weights (`Amazon-FMR/Ergo`) are 1.1T total / 55B active
  MoE parameters (~626 GB MXFP4, ~1.17 TB MXFP8, ~2.22 TB BF16) requiring
  multi-GPU datacenter clusters (e.g., 8xH200 141GB or multi-node B300/GB200).
- OrQuanta does NOT silently download multi-hundred-GB weights or auto-provision
  expensive GPU clusters. Instead, this adapter connects securely to an
  explicitly configured customer/org vLLM or SGLang endpoint (`ergo/self-hosted`).
- Enforces SSRF safety via `v4/security/safe_http.py` unless
  `AMAZON_ERGO_ALLOW_PRIVATE_ENDPOINT=true` is explicitly enabled for internal VPC serving.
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
    ProviderAdapter,
    ProviderError,
    ProviderErrorCategory,
    ResolvedCredentials,
    SSEChunk,
    TokenUsage,
)
from ..security.safe_http import UnsafeDestination, check_url_static

logger = logging.getLogger("orquanta.inference.ergo_self_hosted")

ERGO_SELF_HOSTED_MODEL_ID = "ergo/self-hosted"
ERGO_HF_REPO = "Amazon-FMR/Ergo"
ERGO_CONTEXT_WINDOW = 1_048_576
ERGO_MAX_OUTPUT_TOKENS = 131_072


def describe_self_hosted_requirements() -> Dict[str, Any]:
    """Return authoritative hardware and serving requirements for Amazon Ergo 1.0 open weights."""
    return {
        "model_id": "amazon-ergo-1.0",
        "hf_repositories": {
            "mxfp4": {"repo": "Amazon-FMR/Ergo", "approx_weights_gb": 626},
            "mxfp8": {"repo": "Amazon-FMR/Ergo-mxfp8", "approx_weights_gb": 1170},
            "bf16": {"repo": "Amazon-FMR/Ergo-bf16", "approx_weights_gb": 2220},
            "speculative_dspark": {"repo": "Amazon-FMR/Ergo-dspark"},
        },
        "recommended_hardware": [
            "8x NVIDIA H200 141GB (MXFP4 with Tensor Parallel + Expert Parallel)",
            "Multi-node NVIDIA B300 / GB200 / GB300 datacenter clusters",
        ],
        "recommended_engines": ["vllm", "sglang"],
        "vllm_required_flags": ["--tool-call-parser ergo", "--reasoning-parser ergo"],
        "licence": "Amazon Ergo Open-Weights License (Acceptable Use Policy applies)",
        "auto_download_weights": False,
        "auto_provision_gpus": False,
    }


def _parse_endpoint_secret(secret: str) -> Optional[Dict[str, str]]:
    raw = (secret or "").strip()
    if not raw:
        return None
    if raw.startswith("{"):
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            return None
        url = str(data.get("endpoint_url") or data.get("base_url") or "").strip().rstrip("/")
        if not url:
            return None
        return {
            "endpoint_url": url,
            "api_key": str(data.get("api_key") or "ergo-local"),
            "served_model": str(data.get("model") or ERGO_HF_REPO),
        }
    if raw.startswith(("http://", "https://")):
        return {
            "endpoint_url": raw.rstrip("/"),
            "api_key": os.getenv("AMAZON_ERGO_SELF_HOSTED_API_KEY", "ergo-local"),
            "served_model": os.getenv("AMAZON_ERGO_SERVED_MODEL", ERGO_HF_REPO),
        }
    return None


def _validate_endpoint_url(url: str) -> str:
    cleaned = (url or "").strip().rstrip("/")
    allow_private = os.getenv("AMAZON_ERGO_ALLOW_PRIVATE_ENDPOINT", "false").lower() == "true"
    if allow_private:
        if not cleaned.startswith(("http://", "https://")):
            raise ProviderError(
                message="Self-hosted Ergo endpoint URL must start with http:// or https://.",
                category=ProviderErrorCategory.INVALID_REQUEST,
                provider="ergo_self_hosted",
                retryable=False,
            )
        return cleaned
    try:
        check_url_static(cleaned)
    except UnsafeDestination as exc:
        raise ProviderError(
            message=(
                f"Blocked unsafe self-hosted Ergo endpoint ({exc}). "
                "Set AMAZON_ERGO_ALLOW_PRIVATE_ENDPOINT=true only for verified internal VPC endpoints."
            ),
            category=ProviderErrorCategory.INVALID_REQUEST,
            provider="ergo_self_hosted",
            retryable=False,
        ) from exc
    return cleaned


class ErgoSelfHostedAdapter(ProviderAdapter):
    """Mode B adapter for self-hosted Amazon Ergo 1.0 open-weights endpoints (vLLM / SGLang)."""

    provider_id = "ergo_self_hosted"
    display_name = "Amazon Ergo (Self-Hosted Open Weights)"

    def __init__(self, timeout_seconds: int = 120) -> None:
        self._timeout = timeout_seconds
        self._models: Dict[str, ModelInfo] = {
            ERGO_SELF_HOSTED_MODEL_ID: ModelInfo(
                provider_id=self.provider_id,
                model_id=ERGO_SELF_HOSTED_MODEL_ID,
                display_name="Amazon Ergo 1.0 (Self-Hosted vLLM/SGLang)",
                capabilities=ModelCapabilities(
                    streaming=True,
                    tools=True,
                    vision=False,
                    context_window=ERGO_CONTEXT_WINDOW,
                ),
                pricing_tier="self_hosted",
                rate_limits={"max_output_tokens": ERGO_MAX_OUTPUT_TOKENS},
            ),
        }

    async def discover_models(
        self, credentials: Optional[ResolvedCredentials] = None
    ) -> List[ModelInfo]:
        return list(self._models.values())

    def get_capabilities(self, model: str) -> ModelCapabilities:
        if model in self._models or "ergo" in (model or "").lower():
            return self._models[ERGO_SELF_HOSTED_MODEL_ID].capabilities
        return ModelCapabilities()

    def resolve_credentials(
        self, user_id: str, org_id: str
    ) -> Optional[ResolvedCredentials]:
        url = os.getenv("AMAZON_ERGO_SELF_HOSTED_URL", "").strip().rstrip("/")
        if not url:
            return None
        return ResolvedCredentials(
            credential_id="env:ergo_self_hosted",
            user_id=user_id,
            org_id=org_id,
            provider_id=self.provider_id,
            secret=url,
        )

    def validate_credentials(self, credentials: ResolvedCredentials) -> bool:
        if not credentials or not credentials.secret:
            return False
        parsed = _parse_endpoint_secret(credentials.secret)
        if not parsed:
            return False
        try:
            _validate_endpoint_url(parsed["endpoint_url"])
        except ProviderError:
            return False
        return True

    def normalize_error(self, error: Exception) -> ProviderError:
        if isinstance(error, ProviderError):
            return error
        if isinstance(error, httpx.HTTPStatusError):
            sc = error.response.status_code
            cat = (
                ProviderErrorCategory.AUTH if sc in (401, 403)
                else ProviderErrorCategory.RATE_LIMIT if sc == 429
                else ProviderErrorCategory.INVALID_REQUEST if sc in (400, 422)
                else ProviderErrorCategory.TRANSIENT if sc >= 500
                else ProviderErrorCategory.UNKNOWN
            )
            return ProviderError(
                message=f"Self-hosted Ergo HTTP {sc}",
                category=cat,
                status_code=sc,
                provider=self.provider_id,
                retryable=cat in (ProviderErrorCategory.RATE_LIMIT, ProviderErrorCategory.TRANSIENT),
            )
        if isinstance(error, httpx.TimeoutException):
            return ProviderError(
                message=f"Self-hosted Ergo endpoint timed out after {self._timeout}s",
                category=ProviderErrorCategory.TRANSIENT,
                status_code=504,
                provider=self.provider_id,
                retryable=True,
            )
        return ProviderError(
            message=f"Self-hosted Ergo error: {type(error).__name__}",
            category=ProviderErrorCategory.TRANSIENT,
            provider=self.provider_id,
            retryable=True,
        )

    def extract_usage(self, response: Dict[str, Any]) -> TokenUsage:
        usage = response.get("usage") if isinstance(response, dict) else None
        if not isinstance(usage, dict):
            return TokenUsage()
        return TokenUsage(
            prompt_tokens=usage.get("prompt_tokens"),
            completion_tokens=usage.get("completion_tokens"),
            total_tokens=usage.get("total_tokens"),
        )

    async def chat_completion(
        self,
        request: ChatCompletionRequest,
        credentials: Optional[ResolvedCredentials],
    ) -> ChatCompletionResult:
        parsed = _parse_endpoint_secret(credentials.secret if credentials else "")
        if not parsed:
            raise ProviderError(
                message="Self-hosted Amazon Ergo endpoint is not configured (set AMAZON_ERGO_SELF_HOSTED_URL or add BYOK endpoint).",
                category=ProviderErrorCategory.AUTH,
                status_code=401,
                provider=self.provider_id,
                retryable=False,
            )
        base_url = _validate_endpoint_url(parsed["endpoint_url"])
        v1_url = base_url if base_url.endswith("/v1") else f"{base_url}/v1"
        payload: Dict[str, Any] = {
            "model": parsed["served_model"],
            "messages": request.messages,
            "temperature": request.temperature,
            "max_tokens": min(int(request.max_tokens or 1024), ERGO_MAX_OUTPUT_TOKENS),
            "stream": False,
        }
        tools = request.tools or request.extra_params.get("tools")
        if tools:
            payload["tools"] = tools
        if request.tool_choice is not None:
            payload["tool_choice"] = request.tool_choice

        t0 = time.monotonic()
        try:
            async with httpx.AsyncClient(timeout=self._timeout) as client:
                resp = await client.post(
                    f"{v1_url}/chat/completions",
                    json=payload,
                    headers={"Authorization": f"Bearer {parsed['api_key']}", "Content-Type": "application/json"},
                )
                resp.raise_for_status()
                raw = resp.json()
        except Exception as exc:
            raise self.normalize_error(exc) from exc

        choice = (raw.get("choices") or [{}])[0]
        msg = choice.get("message") or {}
        usage = self.extract_usage(raw)
        return ChatCompletionResult(
            provider=self.provider_id,
            model=str(raw.get("model") or parsed["served_model"]),
            content=str(msg.get("content") or ""),
            finish_reason=choice.get("finish_reason"),
            usage=usage,
            request_id=raw.get("id"),
            latency_ms=round((time.monotonic() - t0) * 1000),
            raw_response=raw,
            tool_calls=msg.get("tool_calls"),
            usage_details={"usage_source": "self_hosted_endpoint", "deployment_mode": "self_hosted"},
        )

    async def chat_completion_stream(
        self,
        request: ChatCompletionRequest,
        credentials: Optional[ResolvedCredentials],
    ) -> AsyncIterator[SSEChunk]:
        parsed = _parse_endpoint_secret(credentials.secret if credentials else "")
        if not parsed:
            raise ProviderError(
                message="Self-hosted Amazon Ergo endpoint is not configured.",
                category=ProviderErrorCategory.AUTH,
                status_code=401,
                provider=self.provider_id,
                retryable=False,
            )
        base_url = _validate_endpoint_url(parsed["endpoint_url"])
        v1_url = base_url if base_url.endswith("/v1") else f"{base_url}/v1"
        payload: Dict[str, Any] = {
            "model": parsed["served_model"],
            "messages": request.messages,
            "temperature": request.temperature,
            "max_tokens": min(int(request.max_tokens or 1024), ERGO_MAX_OUTPUT_TOKENS),
            "stream": True,
        }
        try:
            async with httpx.AsyncClient(timeout=self._timeout) as client:
                async with client.stream(
                    "POST",
                    f"{v1_url}/chat/completions",
                    json=payload,
                    headers={"Authorization": f"Bearer {parsed['api_key']}", "Content-Type": "application/json"},
                ) as resp:
                    resp.raise_for_status()
                    async for line in resp.aiter_lines():
                        if not line.startswith("data: "):
                            continue
                        raw_data = line[len("data: "):].strip()
                        if raw_data == "[DONE]":
                            yield SSEChunk(event_type="done", data="", is_done=True)
                            return
                        try:
                            chunk = json.loads(raw_data)
                            delta = (chunk.get("choices") or [{}])[0].get("delta", {}).get("content")
                            if delta:
                                yield SSEChunk(event_type="message", data=str(delta), is_done=False)
                        except json.JSONDecodeError:
                            continue
        except Exception as exc:
            raise self.normalize_error(exc) from exc

    async def health_check(
        self, credentials: Optional[ResolvedCredentials] = None
    ) -> HealthStatus:
        t0 = time.monotonic()
        if credentials is None:
            credentials = self.resolve_credentials("system", "system")
        parsed = _parse_endpoint_secret(credentials.secret if credentials else "")
        if not parsed:
            return HealthStatus(
                healthy=False,
                latency_ms=round((time.monotonic() - t0) * 1000),
                error="Self-hosted Amazon Ergo endpoint URL not configured.",
            )
        try:
            base_url = _validate_endpoint_url(parsed["endpoint_url"])
            async with httpx.AsyncClient(timeout=5.0) as client:
                r = await client.get(f"{base_url}/health")
                return HealthStatus(
                    healthy=(r.status_code == 200),
                    latency_ms=round((time.monotonic() - t0) * 1000),
                    error=None if r.status_code == 200 else f"HTTP {r.status_code}",
                )
        except Exception as exc:
            return HealthStatus(
                healthy=False,
                latency_ms=round((time.monotonic() - t0) * 1000),
                error=str(exc)[:200],
            )
