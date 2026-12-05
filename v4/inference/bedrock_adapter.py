# Copyright 2026 OrQuanta — Apache License 2.0
"""
OrQuanta Amazon Bedrock Provider Adapter — Amazon Ergo 1.0
==========================================================
Implements ProviderAdapter for Amazon Bedrock Runtime using the official
AWS Converse / ConverseStream APIs via boto3.

Key design guarantees:
- Authoritative Bedrock cross-region inference profile IDs:
  `global.amazon.ergo-1.0` (default) and `us.amazon.ergo-1.0`.
- Supports AWS credential chain (IAM roles / instance profile / ECS / SSO / env)
  as well as tenant-scoped encrypted BYOK credentials (JSON AWS keypair/STS or
  explicit IAM role marker). Zero hardcoded credentials; zero secrets logged.
- Maps OpenAI-style chat messages + tool schemas cleanly to Bedrock Converse
  messages + `toolConfig` and back (extracting structured `tool_calls`).
- Handles Bedrock throttling, transient failures, timeouts, and auth errors
  with bounded exponential backoff + jitter (no retries on auth/validation).
- Never fakes AWS responses when credentials are absent or calls fail.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import queue
import random
import threading
import time
from typing import Any, AsyncIterator, Dict, List, Optional, Tuple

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

logger = logging.getLogger("orquanta.inference.bedrock_adapter")

DEFAULT_BEDROCK_REGION = os.getenv("AWS_BEDROCK_REGION") or os.getenv("AWS_REGION") or os.getenv("AWS_DEFAULT_REGION") or "us-east-1"
DEFAULT_ERGO_PROFILE_ID = os.getenv("BEDROCK_ERGO_MODEL_ID", "global.amazon.ergo-1.0")
ERGO_CONTEXT_WINDOW = 1_048_576
ERGO_MAX_OUTPUT_TOKENS = 131_072

_ERGO_ALIASES: Dict[str, str] = {
    "amazon-ergo-1.0": DEFAULT_ERGO_PROFILE_ID,
    "global.amazon.ergo-1.0": "global.amazon.ergo-1.0",
    "us.amazon.ergo-1.0": "us.amazon.ergo-1.0",
    "bedrock/global.amazon.ergo-1.0": "global.amazon.ergo-1.0",
    "bedrock/us.amazon.ergo-1.0": "us.amazon.ergo-1.0",
}

_STOP_REASON_MAP = {
    "end_turn": "stop",
    "stop_sequence": "stop",
    "tool_use": "tool_calls",
    "max_tokens": "length",
    "content_filtered": "content_filter",
    "guardrail_intervened": "content_filter",
}


def resolve_bedrock_model_id(requested_model: str) -> str:
    """Resolve an OrQuanta model alias to an authoritative Bedrock inference profile ID."""
    cleaned = (requested_model or "").strip()
    if cleaned in _ERGO_ALIASES:
        if cleaned == "amazon-ergo-1.0":
            return os.getenv("BEDROCK_ERGO_MODEL_ID", "global.amazon.ergo-1.0")
        return _ERGO_ALIASES[cleaned]
    if cleaned.startswith("bedrock/") and len(cleaned) > len("bedrock/"):
        return cleaned[len("bedrock/"):]
    if cleaned == "amazon.ergo-1.0":
        # Base model ID must run through a cross-region inference profile on Bedrock.
        return os.getenv("BEDROCK_ERGO_MODEL_ID", "global.amazon.ergo-1.0")
    return cleaned


def _parse_byok_aws_secret(secret: str) -> Optional[Dict[str, str]]:
    """Parse structured BYOK AWS credential payload without logging secrets."""
    raw = (secret or "").strip()
    if not raw:
        return None
    if raw == "iam_credential_chain":
        return {"mode": "iam_chain"}
    if raw.startswith("{"):
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            return None
        if not isinstance(data, dict):
            return None
        ak = str(data.get("aws_access_key_id") or "").strip()
        sk = str(data.get("aws_secret_access_key") or "").strip()
        if not ak or not sk:
            return None
        out: Dict[str, str] = {
            "mode": "static_keys",
            "aws_access_key_id": ak,
            "aws_secret_access_key": sk,
        }
        if data.get("aws_session_token"):
            out["aws_session_token"] = str(data["aws_session_token"]).strip()
        if data.get("region"):
            out["region"] = str(data["region"]).strip()
        if data.get("inference_profile"):
            out["inference_profile"] = str(data["inference_profile"]).strip()
        return out
    return None


def _has_default_aws_chain() -> bool:
    """Detect non-interactive AWS SDK credential configuration cleanly (no network call)."""
    if os.getenv("AWS_ACCESS_KEY_ID", "").strip() and os.getenv("AWS_SECRET_ACCESS_KEY", "").strip():
        return True
    if any(
        os.getenv(k, "").strip()
        for k in (
            "AWS_WEB_IDENTITY_TOKEN_FILE",
            "AWS_CONTAINER_CREDENTIALS_RELATIVE_URI",
            "AWS_CONTAINER_CREDENTIALS_FULL_URI",
            "AWS_PROFILE",
        )
    ):
        return True
    if os.getenv("BEDROCK_USE_DEFAULT_CHAIN", "false").lower() == "true":
        return True
    return False


def _sanitize_aws_message(msg: str) -> str:
    """Ensure AWS error messages cannot leak access key fragments."""
    import re
    cleaned = re.sub(r"AKIA[0-9A-Z]{12,}", "AKIA***REDACTED***", msg or "")
    cleaned = re.sub(r"ASIA[0-9A-Z]{12,}", "ASIA***REDACTED***", cleaned)
    return cleaned[:400]


def _openai_messages_to_bedrock(
    messages: List[Dict[str, Any]],
) -> Tuple[List[Dict[str, str]], List[Dict[str, Any]]]:
    """Convert OpenAI-style chat messages (with optional tool calls/results) to Bedrock Converse format."""
    system_blocks: List[Dict[str, str]] = []
    converse_messages: List[Dict[str, Any]] = []

    for msg in messages:
        role = str(msg.get("role", "user")).lower()
        content = msg.get("content")
        if role == "system":
            text = content if isinstance(content, str) else json.dumps(content or "")
            if text.strip():
                system_blocks.append({"text": text})
            continue

        if role == "tool":
            tool_call_id = str(msg.get("tool_call_id") or "tool-call")
            tool_content = content if isinstance(content, str) else json.dumps(content or {})
            block = {
                "toolResult": {
                    "toolUseId": tool_call_id,
                    "content": [{"text": tool_content}],
                    "status": "error" if msg.get("is_error") else "success",
                }
            }
            if converse_messages and converse_messages[-1]["role"] == "user":
                converse_messages[-1]["content"].append(block)
            else:
                converse_messages.append({"role": "user", "content": [block]})
            continue

        target_role = "assistant" if role == "assistant" else "user"
        blocks: List[Dict[str, Any]] = []
        if isinstance(content, str) and content:
            blocks.append({"text": content})
        elif isinstance(content, list):
            for item in content:
                if isinstance(item, dict) and item.get("text"):
                    blocks.append({"text": str(item["text"])})
                elif isinstance(item, str) and item:
                    blocks.append({"text": item})

        if target_role == "assistant" and isinstance(msg.get("tool_calls"), list):
            for tc in msg["tool_calls"]:
                fn = tc.get("function") or {}
                raw_args = fn.get("arguments", "{}")
                if isinstance(raw_args, str):
                    try:
                        parsed_input = json.loads(raw_args) if raw_args.strip() else {}
                    except json.JSONDecodeError:
                        parsed_input = {"raw": raw_args}
                elif isinstance(raw_args, dict):
                    parsed_input = raw_args
                else:
                    parsed_input = {}
                blocks.append({
                    "toolUse": {
                        "toolUseId": str(tc.get("id") or f"call_{len(blocks)}"),
                        "name": str(fn.get("name") or ""),
                        "input": parsed_input,
                    }
                })

        if not blocks:
            blocks.append({"text": " "})

        if converse_messages and converse_messages[-1]["role"] == target_role:
            converse_messages[-1]["content"].extend(blocks)
        else:
            converse_messages.append({"role": target_role, "content": blocks})

    return system_blocks, converse_messages


def _openai_tools_to_bedrock_config(
    tools: Optional[List[Dict[str, Any]]],
    tool_choice: Optional[Any] = None,
) -> Optional[Dict[str, Any]]:
    """Translate OpenAI tool JSON schemas into Bedrock Converse toolConfig."""
    if not tools:
        return None
    specs: List[Dict[str, Any]] = []
    for t in tools:
        if t.get("type") != "function":
            continue
        fn = t.get("function") or {}
        name = str(fn.get("name") or "").strip()
        if not name:
            continue
        params = fn.get("parameters") or {"type": "object", "properties": {}}
        specs.append({
            "toolSpec": {
                "name": name,
                "description": str(fn.get("description") or name)[:1024],
                "inputSchema": {"json": params},
            }
        })
    if not specs:
        return None
    cfg: Dict[str, Any] = {"tools": specs}
    if tool_choice == "required" or tool_choice == "any":
        cfg["toolChoice"] = {"any": {}}
    elif isinstance(tool_choice, dict) and tool_choice.get("function", {}).get("name"):
        cfg["toolChoice"] = {"tool": {"name": str(tool_choice["function"]["name"])}}
    elif tool_choice in (None, "auto"):
        cfg["toolChoice"] = {"auto": {}}
    return cfg


class BedrockAdapter(ProviderAdapter):
    """Amazon Bedrock Runtime adapter supporting Amazon Ergo 1.0 (Converse & streaming)."""

    provider_id = "bedrock"
    display_name = "Amazon Bedrock"

    def __init__(
        self,
        region_name: Optional[str] = None,
        timeout_seconds: Optional[int] = None,
        max_retries: Optional[int] = None,
    ) -> None:
        self._region = region_name or DEFAULT_BEDROCK_REGION
        self._timeout = int(timeout_seconds or os.getenv("BEDROCK_TIMEOUT_SECONDS", "120"))
        self._max_retries = int(max_retries if max_retries is not None else os.getenv("BEDROCK_MAX_RETRIES", "3"))
        self._models: Dict[str, ModelInfo] = {
            "amazon-ergo-1.0": ModelInfo(
                provider_id="bedrock",
                model_id="amazon-ergo-1.0",
                display_name="Amazon Ergo 1.0 (Bedrock)",
                capabilities=ModelCapabilities(
                    streaming=True,
                    tools=True,
                    vision=False,
                    context_window=ERGO_CONTEXT_WINDOW,
                ),
                pricing_tier="paid",
                rate_limits={"converse_api": True, "max_output_tokens": ERGO_MAX_OUTPUT_TOKENS},
            ),
            "global.amazon.ergo-1.0": ModelInfo(
                provider_id="bedrock",
                model_id="global.amazon.ergo-1.0",
                display_name="Amazon Ergo 1.0 (Global Cross-Region)",
                capabilities=ModelCapabilities(
                    streaming=True,
                    tools=True,
                    vision=False,
                    context_window=ERGO_CONTEXT_WINDOW,
                ),
                pricing_tier="paid",
                rate_limits={"profile": "global", "max_output_tokens": ERGO_MAX_OUTPUT_TOKENS},
            ),
            "us.amazon.ergo-1.0": ModelInfo(
                provider_id="bedrock",
                model_id="us.amazon.ergo-1.0",
                display_name="Amazon Ergo 1.0 (US Cross-Region)",
                capabilities=ModelCapabilities(
                    streaming=True,
                    tools=True,
                    vision=False,
                    context_window=ERGO_CONTEXT_WINDOW,
                ),
                pricing_tier="paid",
                rate_limits={"profile": "us", "max_output_tokens": ERGO_MAX_OUTPUT_TOKENS},
            ),
        }

    def _build_clients(
        self,
        credentials: Optional[ResolvedCredentials],
        service: str = "bedrock-runtime",
    ):
        """Construct a boto3 client using scoped BYOK creds or standard AWS credential chain."""
        import boto3
        from botocore.config import Config

        region = os.getenv("AWS_BEDROCK_REGION") or os.getenv("AWS_REGION") or os.getenv("AWS_DEFAULT_REGION") or self._region
        parsed = _parse_byok_aws_secret(credentials.secret if credentials else "")
        session_kwargs: Dict[str, Any] = {}
        if parsed and parsed.get("mode") == "static_keys":
            session_kwargs["aws_access_key_id"] = parsed["aws_access_key_id"]
            session_kwargs["aws_secret_access_key"] = parsed["aws_secret_access_key"]
            if parsed.get("aws_session_token"):
                session_kwargs["aws_session_token"] = parsed["aws_session_token"]
            if parsed.get("region"):
                region = parsed["region"]

        session = boto3.Session(region_name=region, **session_kwargs)
        cfg = Config(
            read_timeout=self._timeout,
            connect_timeout=min(10, self._timeout),
            retries={"max_attempts": 1},  # Retries managed explicitly for telemetry & jitter
        )
        return session.client(service, config=cfg), parsed, region

    async def discover_models(
        self, credentials: Optional[ResolvedCredentials] = None
    ) -> List[ModelInfo]:
        return list(self._models.values())

    def get_capabilities(self, model: str) -> ModelCapabilities:
        if model in self._models:
            return self._models[model].capabilities
        if "ergo" in (model or "").lower():
            return self._models["amazon-ergo-1.0"].capabilities
        return ModelCapabilities()

    def resolve_credentials(
        self, user_id: str, org_id: str
    ) -> Optional[ResolvedCredentials]:
        if _has_default_aws_chain():
            return ResolvedCredentials(
                credential_id="env:bedrock_iam_chain",
                user_id=user_id,
                org_id=org_id,
                provider_id=self.provider_id,
                secret="iam_credential_chain",
            )
        return None

    def validate_credentials(self, credentials: ResolvedCredentials) -> bool:
        if not credentials or not credentials.secret:
            return False
        parsed = _parse_byok_aws_secret(credentials.secret)
        return parsed is not None

    def normalize_error(self, error: Exception) -> ProviderError:
        if isinstance(error, ProviderError):
            return error
        name = type(error).__name__
        code = ""
        status_code: Optional[int] = None
        response = getattr(error, "response", None)
        if isinstance(response, dict):
            err_meta = response.get("Error") or {}
            code = str(err_meta.get("Code") or "")
            status_code = response.get("ResponseMetadata", {}).get("HTTPStatusCode")

        msg = _sanitize_aws_message(str(error) or name)
        auth_codes = {
            "AccessDeniedException",
            "UnrecognizedClientException",
            "InvalidSignatureException",
            "ExpiredTokenException",
            "NoCredentialsError",
            "PartialCredentialsError",
        }
        invalid_codes = {"ValidationException", "ResourceNotFoundException"}
        throttle_codes = {"ThrottlingException", "ServiceQuotaExceededException", "TooManyRequestsException"}
        transient_codes = {"ServiceUnavailableException", "InternalServerException", "ModelTimeoutException", "ModelNotReadyException"}

        if code in auth_codes or name in auth_codes:
            return ProviderError(
                message=f"Bedrock authentication/authorization failed ({code or name}): {msg}",
                category=ProviderErrorCategory.AUTH,
                status_code=status_code or 403,
                provider=self.provider_id,
                retryable=False,
            )
        if code in invalid_codes or name in invalid_codes:
            return ProviderError(
                message=f"Bedrock rejected request ({code or name}): {msg}",
                category=ProviderErrorCategory.INVALID_REQUEST,
                status_code=status_code or 400,
                provider=self.provider_id,
                retryable=False,
            )
        if code in throttle_codes:
            return ProviderError(
                message=f"Bedrock throttled request ({code}): {msg}",
                category=ProviderErrorCategory.RATE_LIMIT,
                status_code=status_code or 429,
                provider=self.provider_id,
                retryable=True,
            )
        if code in transient_codes or "Timeout" in name or "EndpointConnectionError" in name:
            return ProviderError(
                message=f"Bedrock transient error ({code or name}): {msg}",
                category=ProviderErrorCategory.TRANSIENT,
                status_code=status_code or 503,
                provider=self.provider_id,
                retryable=True,
            )
        return ProviderError(
            message=f"Bedrock inference error ({code or name}): {msg}",
            category=ProviderErrorCategory.UNKNOWN,
            status_code=status_code,
            provider=self.provider_id,
            retryable=False,
        )

    def extract_usage(self, response: Dict[str, Any]) -> TokenUsage:
        usage = response.get("usage") if isinstance(response, dict) else None
        if not isinstance(usage, dict):
            return TokenUsage()
        inp = usage.get("inputTokens")
        out = usage.get("outputTokens")
        tot = usage.get("totalTokens")
        if tot is None and isinstance(inp, int) and isinstance(out, int):
            tot = inp + out
        return TokenUsage(prompt_tokens=inp, completion_tokens=out, total_tokens=tot)

    def _build_converse_kwargs(
        self,
        request: ChatCompletionRequest,
        profile_override: Optional[str] = None,
    ) -> Dict[str, Any]:
        model_id = profile_override or resolve_bedrock_model_id(request.model)
        system_blocks, converse_msgs = _openai_messages_to_bedrock(request.messages)
        max_tokens = min(int(request.max_tokens or 1024), ERGO_MAX_OUTPUT_TOKENS)

        kwargs: Dict[str, Any] = {
            "modelId": model_id,
            "messages": converse_msgs,
            "inferenceConfig": {
                "maxTokens": max_tokens,
                "temperature": float(request.temperature),
            },
        }
        if system_blocks:
            kwargs["system"] = system_blocks

        tools = request.tools or request.extra_params.get("tools")
        tool_choice = request.tool_choice if request.tool_choice is not None else request.extra_params.get("tool_choice")
        tool_cfg = _openai_tools_to_bedrock_config(tools, tool_choice=tool_choice)
        if tool_cfg:
            kwargs["toolConfig"] = tool_cfg
        return kwargs

    async def chat_completion(
        self,
        request: ChatCompletionRequest,
        credentials: Optional[ResolvedCredentials],
    ) -> ChatCompletionResult:
        if credentials is not None and not self.validate_credentials(credentials):
            raise ProviderError(
                message="Invalid AWS Bedrock credentials format.",
                category=ProviderErrorCategory.AUTH,
                status_code=401,
                provider=self.provider_id,
                retryable=False,
            )

        client, parsed, _region = self._build_clients(credentials, service="bedrock-runtime")
        profile_override = parsed.get("inference_profile") if parsed and request.model == "amazon-ergo-1.0" else None
        kwargs = self._build_converse_kwargs(request, profile_override=profile_override)

        last_err: Optional[ProviderError] = None
        t0 = time.monotonic()
        for attempt in range(max(1, self._max_retries)):
            try:
                raw = await asyncio.to_thread(client.converse, **kwargs)
                latency_ms = round((time.monotonic() - t0) * 1000)

                output_msg = (raw.get("output") or {}).get("message") or {}
                blocks = output_msg.get("content") or []
                text_parts: List[str] = []
                tool_calls: List[Dict[str, Any]] = []
                for idx, block in enumerate(blocks):
                    if "text" in block:
                        text_parts.append(str(block["text"]))
                    elif "toolUse" in block:
                        tu = block["toolUse"]
                        tool_calls.append({
                            "id": str(tu.get("toolUseId") or f"call_{idx}"),
                            "type": "function",
                            "function": {
                                "name": str(tu.get("name") or ""),
                                "arguments": json.dumps(tu.get("input") or {}),
                            },
                        })

                usage = self.extract_usage(raw)
                raw_usage = raw.get("usage") or {}
                usage_details = {
                    "usage_source": "provider_reported",
                    "cached_input_tokens": int(raw_usage.get("cacheReadInputTokens") or 0),
                    "cache_write_input_tokens": int(raw_usage.get("cacheWriteInputTokens") or 0),
                    "bedrock_profile_id": kwargs["modelId"],
                }
                stop_reason = str(raw.get("stopReason") or "end_turn")
                req_id = (raw.get("ResponseMetadata") or {}).get("RequestId")

                return ChatCompletionResult(
                    provider=self.provider_id,
                    model=kwargs["modelId"],
                    content="".join(text_parts),
                    finish_reason=_STOP_REASON_MAP.get(stop_reason, stop_reason),
                    usage=usage,
                    request_id=req_id,
                    latency_ms=latency_ms,
                    raw_response=raw,
                    tool_calls=tool_calls or None,
                    usage_details=usage_details,
                )
            except Exception as exc:
                norm = self.normalize_error(exc)
                last_err = norm
                if not norm.retryable or attempt >= max(1, self._max_retries) - 1:
                    raise norm from exc
                backoff = min(4.0, (0.4 * (2 ** attempt)) + random.uniform(0.0, 0.25))
                logger.warning(
                    "[bedrock] retryable failure attempt=%d category=%s; retrying in %.2fs",
                    attempt + 1, norm.category.value, backoff,
                )
                await asyncio.sleep(backoff)

        assert last_err is not None
        raise last_err

    async def chat_completion_stream(
        self,
        request: ChatCompletionRequest,
        credentials: Optional[ResolvedCredentials],
    ) -> AsyncIterator[SSEChunk]:
        if credentials is not None and not self.validate_credentials(credentials):
            raise ProviderError(
                message="Invalid AWS Bedrock credentials format.",
                category=ProviderErrorCategory.AUTH,
                status_code=401,
                provider=self.provider_id,
                retryable=False,
            )

        client, parsed, _region = self._build_clients(credentials, service="bedrock-runtime")
        profile_override = parsed.get("inference_profile") if parsed and request.model == "amazon-ergo-1.0" else None
        kwargs = self._build_converse_kwargs(request, profile_override=profile_override)

        try:
            resp = await asyncio.to_thread(client.converse_stream, **kwargs)
        except Exception as exc:
            raise self.normalize_error(exc) from exc

        stream = resp.get("stream")
        if stream is None:
            raise ProviderError(
                message="Bedrock converse_stream did not return an event stream.",
                category=ProviderErrorCategory.TRANSIENT,
                provider=self.provider_id,
                retryable=True,
            )

        q: queue.Queue = queue.Queue()
        sentinel = object()

        def _reader() -> None:
            try:
                for event in stream:
                    q.put(event)
            except Exception as exc:
                q.put(exc)
            finally:
                q.put(sentinel)

        thread = threading.Thread(target=_reader, daemon=True)
        thread.start()

        usage_summary: Dict[str, int] = {}
        while True:
            item = await asyncio.to_thread(q.get)
            if item is sentinel:
                break
            if isinstance(item, Exception):
                raise self.normalize_error(item) from item

            if "contentBlockDelta" in item:
                delta = item["contentBlockDelta"].get("delta") or {}
                if "text" in delta and delta["text"]:
                    yield SSEChunk(event_type="message", data=str(delta["text"]), is_done=False)
            elif "metadata" in item:
                u = item["metadata"].get("usage") or {}
                if isinstance(u, dict):
                    usage_summary = {
                        "prompt_tokens": int(u.get("inputTokens") or 0),
                        "completion_tokens": int(u.get("outputTokens") or 0),
                        "total_tokens": int(u.get("totalTokens") or ((u.get("inputTokens") or 0) + (u.get("outputTokens") or 0))),
                        "cached_input_tokens": int(u.get("cacheReadInputTokens") or 0),
                    }

        if usage_summary:
            yield SSEChunk(event_type="metadata", data=json.dumps({"usage": usage_summary}), is_done=True)
        else:
            yield SSEChunk(event_type="done", data="", is_done=True)

    async def health_check(
        self, credentials: Optional[ResolvedCredentials] = None
    ) -> HealthStatus:
        t0 = time.monotonic()
        if credentials is None:
            credentials = self.resolve_credentials("system", "system")
        if credentials is None or not self.validate_credentials(credentials):
            return HealthStatus(
                healthy=False,
                latency_ms=round((time.monotonic() - t0) * 1000),
                error="AWS Bedrock credentials not configured (set AWS IAM role / env / BYOK credentials).",
            )
        try:
            bedrock_ctl, _, region = self._build_clients(credentials, service="bedrock")
            profile_id = resolve_bedrock_model_id("amazon-ergo-1.0")
            await asyncio.to_thread(bedrock_ctl.get_inference_profile, inferenceProfileIdentifier=profile_id)
            return HealthStatus(healthy=True, latency_ms=round((time.monotonic() - t0) * 1000))
        except Exception as exc:
            norm = self.normalize_error(exc)
            return HealthStatus(
                healthy=False,
                latency_ms=round((time.monotonic() - t0) * 1000),
                error=norm.message,
            )
