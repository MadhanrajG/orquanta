# Copyright 2026 OrQuanta — Apache License 2.0
"""
OrQuanta LiteLLM Inference Gateway
====================================
Unified OpenAI-compatible inference proxy with:
- Multi-provider routing (OrQuanta-hosted vLLM, Groq, OpenAI, Anthropic, etc.)
- Virtual API key authentication + tenant isolation
- Token accounting + budget limits
- Rate limiting per tenant
- Request/response logging with PII redaction
- Retry + fallback policies
- Streaming support

SECURITY: Provider credentials are NEVER returned in API responses.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import time
import uuid
from datetime import datetime, timezone
from typing import Any, AsyncIterator, Dict, List, Optional

import httpx

from . import gateway_db
from . import groq_adapter
from . import mock_adapter
from . import gemini_adapter
from . import openrouter_adapter
from . import ollama_adapter
from . import cloudflare_adapter
from . import bedrock_adapter
from . import ergo_self_hosted_adapter
from . import provider_registry
from .provider_registry import get_registry
from . import byok_manager
from .adapters import ChatCompletionRequest, ProviderCredentials, ProviderError, ResolvedCredentials, TokenUsage

logger = logging.getLogger("orquanta.inference.gateway")

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

LITELLM_BASE_URL = os.getenv("LITELLM_BASE_URL", "")          # External LiteLLM proxy if deployed separately
LITELLM_MASTER_KEY = os.getenv("LITELLM_MASTER_KEY", "")      # Never exposed to clients
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "")
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY", "")
CLOUDFLARE_API_TOKEN = os.getenv("CLOUDFLARE_API_TOKEN", "")
CLOUDFLARE_ACCOUNT_ID = os.getenv("CLOUDFLARE_ACCOUNT_ID", "")

# Whether to use real external providers or mock inference
_IMPORT_USE_REAL_INFERENCE = os.getenv("USE_REAL_INFERENCE", "false").lower() == "true"
USE_REAL_INFERENCE = _IMPORT_USE_REAL_INFERENCE


def _is_real_inference_enabled() -> bool:
    """Resolve real-inference mode dynamically while respecting test overrides."""
    if USE_REAL_INFERENCE != _IMPORT_USE_REAL_INFERENCE:
        return bool(USE_REAL_INFERENCE)
    return os.getenv("USE_REAL_INFERENCE", "false").lower() == "true"


def _enforce_safety_governor_for_inference(
    model_id: str,
    provider: str,
    tenant: Optional[Dict[str, Any]],
) -> None:
    """Enforce SafetyGovernor emergency stop and daily spend gates before inference."""
    from ..agents.safety_governor import get_governor

    gov = get_governor()
    if gov.is_stopped:
        raise InferenceError(
            f"Inference halted by SafetyGovernor emergency stop: {gov._stop_reason or 'admin stop active'}"
        )
    try:
        gov._check_daily_spend(0.0)
    except Exception as exc:
        raise InferenceError(f"SafetyGovernor daily spend policy blocked inference: {exc}") from exc


def _record_inference_audit(
    model_id: str,
    provider: str,
    tenant: Optional[Dict[str, Any]],
    cost_usd: float = 0.0,
    outcome: str = "success",
    stream: bool = False,
    total_tokens: int = 0,
    request_id: str | None = None,
) -> None:
    """Record inference execution in SafetyGovernor audit trail and metering ledger without leaking secrets."""
    try:
        from ..agents.safety_governor import get_governor

        gov = get_governor()
        if outcome == "success" and cost_usd > 0:
            gov._daily_spend += float(cost_usd)
        gov.record_audit(
            agent_name="inference_gateway",
            action="chat_completion_stream" if stream else "chat_completion",
            reasoning=f"Routed model '{model_id}' via provider '{provider}'",
            payload={
                "model_id": model_id,
                "provider": provider,
                "stream": stream,
                "credential_source": (tenant or {}).get("credential_source"),
            },
            cost_impact=round(float(cost_usd or 0.0), 6),
            approved=True,
            outcome=outcome,
            organization_id=(tenant or {}).get("org_id"),
        )
    except Exception:
        pass
    try:
        org_id = (tenant or {}).get("org_id")
        if org_id and outcome == "success":
            from ..database.persistence import record_metering_event
            idem = f"inf:{request_id or uuid.uuid4().hex}"
            record_metering_event(
                organization_id=org_id,
                user_id=(tenant or {}).get("user_id") or "",
                idempotency_key=idem,
                resource_type="inference_tokens",
                resource_id=request_id or model_id,
                provider=provider,
                quantity=float(total_tokens or 0),
                unit="tokens",
                provider_cost_usd=float(cost_usd or 0.0),
                customer_cost_usd=float(cost_usd or 0.0),
                metadata={"model_id": model_id, "stream": stream},
            )
    except Exception:
        pass

# Default inference timeout (seconds)
INFERENCE_TIMEOUT = int(os.getenv("INFERENCE_TIMEOUT_SECONDS", "120"))

# Budget guard: if a tenant's spend exceeds this, block inference
DEFAULT_BUDGET_USD = float(os.getenv("INFERENCE_DEFAULT_BUDGET_USD", "10.0"))


def _run_coroutine_sync(coro):
    """Run a coroutine to completion from synchronous code.

    Works whether or not an event loop is already running in the current
    thread. When a loop is running (the normal async request path), the
    coroutine is executed on a dedicated worker thread with its own loop,
    avoiding "Cannot run the event loop while another loop is running" and
    the "coroutine was never awaited" leak the previous implementation hit.
    """
    import asyncio
    import concurrent.futures

    try:
        asyncio.get_running_loop()
    except RuntimeError:
        # No running loop in this thread — safe to drive one directly.
        return asyncio.run(coro)

    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
        return executor.submit(asyncio.run, coro).result()

# ---------------------------------------------------------------------------
# Virtual key store (write-through cache backed by gateway_db / PostgreSQL).
#
# The in-process dict preserves the existing sliding-window rate limiter and
# avoids a DB round-trip on every request; budgets, spend and revocations are
# persisted to PostgreSQL so they survive API restarts (audit finding M-001).
# ---------------------------------------------------------------------------

_VIRTUAL_KEYS: Dict[str, Dict[str, Any]] = {}  # key_hash -> metadata (cache)


def _entry_from_row(key_hash: str, row: Dict[str, Any]) -> Dict[str, Any]:
    """Build an in-memory cache entry from a DB row."""
    return {
        "user_id": row.get("user_id", ""),
        "org_id": row.get("org_id", ""),
        "models": row.get("models", ["*"]),
        "budget_usd": float(row.get("budget_usd", 0.0)),
        "spent_usd": float(row.get("spent_usd", 0.0)),
        "rate_limit_rpm": int(row.get("rate_limit_rpm", 60)),
        "request_times": [],
        "revoked": bool(row.get("revoked", 0)),
        "_key_hash": key_hash,
    }


def register_virtual_key(
    key_hash: str,
    user_id: str,
    org_id: str,
    models: List[str],
    budget_usd: float = DEFAULT_BUDGET_USD,
    rate_limit_rpm: int = 60,
) -> None:
    """Register a virtual key (called by gateway_db.py on startup/creation).

    Persists the key (hash only) to PostgreSQL so it survives restarts.
    """
    _VIRTUAL_KEYS[key_hash] = {
        "user_id": user_id,
        "org_id": org_id,
        "models": models,          # ["*"] = all models
        "budget_usd": budget_usd,
        "spent_usd": 0.0,
        "rate_limit_rpm": rate_limit_rpm,
        "request_times": [],
        "revoked": False,
        "_key_hash": key_hash,
    }
    try:
        from datetime import datetime, timezone
        gateway_db.upsert_key(
            key_hash=key_hash,
            user_id=user_id,
            org_id=org_id,
            models=models,
            budget_usd=budget_usd,
            rate_limit_rpm=rate_limit_rpm,
            created_at=datetime.now(timezone.utc).isoformat(),
        )
    except Exception as exc:  # persistence is best-effort; never block key creation
        logger.warning("[gateway] persist register_virtual_key failed: %s", exc)


def restore_virtual_keys() -> int:
    """Load persisted virtual keys into the in-process cache on startup.

    Returns the number of keys restored. Safe to call once per process.
    """
    restored = 0
    try:
        for row in gateway_db.load_all():
            key_hash = row.get("key_hash")
            if not key_hash or key_hash in _VIRTUAL_KEYS:
                continue
            _VIRTUAL_KEYS[key_hash] = _entry_from_row(key_hash, row)
            restored += 1
    except Exception as exc:
        logger.warning("[gateway] restore_virtual_keys failed: %s", exc)
    return restored


def validate_virtual_key(api_key: str) -> Optional[Dict[str, Any]]:
    """Validate an inference API key. Returns tenant metadata or None."""
    if not api_key:
        return None
    key_hash = hashlib.sha256(api_key.encode()).hexdigest()
    entry = _VIRTUAL_KEYS.get(key_hash)

    if entry is None:
        # Cache miss — attempt a one-time hydrate from the persistent store
        # (e.g. after an API restart or on a different replica).
        row = gateway_db.get_key(key_hash)
        if not row:
            return None
        entry = _entry_from_row(key_hash, row)
        _VIRTUAL_KEYS[key_hash] = entry

    if entry.get("revoked"):
        logger.warning("[gateway] Revoked key used hash=%s…", key_hash[:12])
        return None

    # Budget check (spent persisted across restarts)
    if entry["spent_usd"] >= entry["budget_usd"]:
        logger.warning("[gateway] Budget exceeded for user=%s", entry["user_id"])
        return None
    return entry


def _rate_check(entry: Dict[str, Any]) -> bool:
    """Simple sliding-window rate limiter. Returns True if request is allowed."""
    now = time.time()
    window = 60  # 1 minute
    entry["request_times"] = [t for t in entry["request_times"] if now - t < window]
    if len(entry["request_times"]) >= entry["rate_limit_rpm"]:
        return False
    entry["request_times"].append(now)
    return True


# ---------------------------------------------------------------------------
# Provider routing
# ---------------------------------------------------------------------------

# Maps OrQuanta model IDs → provider + provider model name
MODEL_ROUTES: Dict[str, Dict[str, str]] = {
    # Groq-hosted (fast, free tier)
    "llama-3.1-70b-groq":    {"provider": "groq",      "model": "llama-3.1-70b-versatile"},
    "llama-3.1-8b-groq":     {"provider": "groq",      "model": "llama-3.1-8b-instant"},
    "mixtral-8x7b-groq":     {"provider": "groq",      "model": "mixtral-8x7b-32768"},
    # OpenAI
    "gpt-4o":                {"provider": "openai",    "model": "gpt-4o"},
    "gpt-4o-mini":           {"provider": "openai",    "model": "gpt-4o-mini"},
    # Anthropic
    "claude-3-5-sonnet":     {"provider": "anthropic", "model": "claude-3-5-sonnet-20241022"},
    "claude-3-haiku":        {"provider": "anthropic", "model": "claude-3-haiku-20240307"},
    # Gemini
    "gemini-1.5-pro":        {"provider": "gemini",    "model": "gemini-1.5-pro"},
    "gemini-1.5-flash":      {"provider": "gemini",    "model": "gemini-1.5-flash"},
    "gemini-1.0-pro":        {"provider": "gemini",    "model": "gemini-1.0-pro"},
    # OpenRouter
    "openrouter/llama-3.1-8b":     {"provider": "openrouter", "model": "openrouter/meta-llama/llama-3.1-8b-instruct"},
    "openrouter/llama-3.1-70b":    {"provider": "openrouter", "model": "openrouter/meta-llama/llama-3.1-70b-instruct"},
    "openrouter/claude-3.5-sonnet":{"provider": "openrouter", "model": "openrouter/anthropic/claude-3.5-sonnet"},
    "openrouter/gemini-1.5-pro":   {"provider": "openrouter", "model": "openrouter/google/gemini-1.5-pro"},
    "openrouter/mistral-7b":       {"provider": "openrouter", "model": "openrouter/mistralai/mistral-7b-instruct"},
    # Ollama (local)
    "ollama/llama3.1:8b":          {"provider": "ollama",    "model": "llama3.1:8b"},
    "ollama/llama3.1:70b":         {"provider": "ollama",    "model": "llama3.1:70b"},
    # Cloudflare Workers AI
    "cloudflare/llama-3.1-8b":     {"provider": "cloudflare", "model": "cloudflare/@cf/meta/llama-3.1-8b-instruct"},
    "cloudflare/llama-3.1-70b":    {"provider": "cloudflare", "model": "cloudflare/@cf/meta/llama-3.1-70b-instruct"},
    # Amazon Ergo 1.0 (Mode A: Amazon Bedrock Converse cross-region profiles; Mode B: self-hosted open weights)
    "amazon-ergo-1.0":             {"provider": "bedrock", "model": "global.amazon.ergo-1.0"},
    "bedrock/global.amazon.ergo-1.0": {"provider": "bedrock", "model": "global.amazon.ergo-1.0"},
    "bedrock/us.amazon.ergo-1.0":     {"provider": "bedrock", "model": "us.amazon.ergo-1.0"},
    "ergo/self-hosted":            {"provider": "ergo_self_hosted", "model": "Amazon-FMR/Ergo"},
}

# External provider fallback chain (tried in order if primary fails)
FALLBACK_CHAIN: Dict[str, List[str]] = {
    "llama-3.1-70b-groq": ["llama-3.1-70b-groq"],   # only 1 route for now
    "gpt-4o":             ["gpt-4o", "gpt-4o-mini"],
    "amazon-ergo-1.0":    ["bedrock/global.amazon.ergo-1.0", "bedrock/us.amazon.ergo-1.0"],
}


def _resolve_route(model_id: str) -> Optional[Dict[str, str]]:
    """Resolve a model_id from static MODEL_ROUTES or dynamic prefixes (ollama/, local/, hf/, bedrock/)."""
    if model_id in MODEL_ROUTES:
        route = dict(MODEL_ROUTES[model_id])
        if model_id == "amazon-ergo-1.0":
            route["model"] = os.getenv("BEDROCK_ERGO_MODEL_ID", route["model"])
        return route
    if model_id.startswith("bedrock/") and len(model_id) > len("bedrock/"):
        return {"provider": "bedrock", "model": model_id[len("bedrock/"):]}
    if model_id in ("global.amazon.ergo-1.0", "us.amazon.ergo-1.0"):
        return {"provider": "bedrock", "model": model_id}
    if model_id.startswith("ollama/") and len(model_id) > len("ollama/"):
        return {"provider": "ollama", "model": model_id[len("ollama/"):]}
    if model_id.startswith("local/") and len(model_id) > len("local/"):
        return {"provider": "local_openai", "model": model_id[len("local/"):]}
    if model_id.startswith("hf/") and len(model_id) > len("hf/"):
        return {"provider": "local_hf", "model": model_id[len("hf/"):]}
    return None


def _is_ollama_reachable(timeout_s: float = 0.6) -> bool:
    """Fast local probe to detect whether Ollama is running right now."""
    base_url = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434").rstrip("/")
    try:
        with httpx.Client(timeout=timeout_s) as client:
            resp = client.get(f"{base_url}/api/tags")
            return resp.status_code == 200
    except Exception:
        return False


# ---------------------------------------------------------------------------
# Phase 2: Model registry → gateway connection
# ---------------------------------------------------------------------------

def validate_model_registration(model_id: str) -> bool:
    """
    Validate that a model_id is registered end-to-end:
    1. Present in MODEL_ROUTES (routing table)
    2. Provider has a registered adapter in provider_registry, OR is a legacy
       provider (openai, anthropic) that uses the _call_openai_compat fallback.

    Returns True when the model can be routed; False otherwise.
    """
    route = MODEL_ROUTES.get(model_id)
    if not route:
        return False
    provider = route.get("provider", "")
    if provider in ("openai", "anthropic"):
        return True  # Legacy path — no dedicated adapter needed
    adapter = get_registry().get(provider)
    return adapter is not None


def list_provider_models() -> list[dict[str, Any]]:
    """
    List all models discoverable through registered provider adapters.

    Queries each registered adapter's discover_models() on a dedicated
    event loop (to avoid conflicts with any running loop in async contexts)
    and returns a consolidated list with provider attribution. Adapters that
    fail discovery are skipped (never raises).

    Returns:
        List of dicts with keys: provider_id, model_id, display_name,
        capabilities (streaming, tools, vision, context_window), pricing_tier.
    """
    models: list[dict[str, Any]] = []
    registry = get_registry()
    for provider_id in registry.list_providers():
        try:
            adapter = registry.get(provider_id)
            if adapter is None:
                continue
            discovered = _run_coroutine_sync(
                adapter.discover_models(credentials=None)
            )
        except Exception as exc:
            logger.debug("[gateway] provider %s discovery failed: %s", provider_id, exc)
            continue
        for m in discovered:
            models.append({
                "provider_id": m.provider_id,
                "model_id": m.model_id,
                "display_name": m.display_name,
                "capabilities": {
                    "streaming": m.capabilities.streaming,
                    "tools": m.capabilities.tools,
                    "vision": m.capabilities.vision,
                    "context_window": m.capabilities.context_window,
                },
                "pricing_tier": m.pricing_tier,
            })
    return models


def get_model_capabilities(model_id: str) -> dict[str, Any] | None:
    """
    Return capability metadata for a model from the provider registry.

    Looks up the model's route in MODEL_ROUTES, finds the provider's adapter
    in provider_registry, and calls get_capabilities(). Returns None when the
    model is unknown or has no adapter.

    Returns:
        Dict with keys: provider_id, model_id, streaming, tools, vision,
        context_window, pricing_tier — or None if not found.
    """
    route = MODEL_ROUTES.get(model_id)
    if not route:
        return None
    provider = route.get("provider", "")
    adapter = get_registry().get(provider)
    if adapter is None:
        return None
    caps = adapter.get_capabilities(model_id)
    return {
        "provider_id": provider,
        "model_id": model_id,
        "streaming": caps.streaming,
        "tools": caps.tools,
        "vision": caps.vision,
        "context_window": caps.context_window,
        "pricing_tier": "unknown",
    }


def _get_provider_key(provider: str) -> str:
    """Return provider API key. Never logged or returned in responses."""
    keys = {
        "openai":    OPENAI_API_KEY,
        "anthropic": ANTHROPIC_API_KEY,
        "groq":      GROQ_API_KEY,
        "gemini":    GEMINI_API_KEY,
        "openrouter": OPENROUTER_API_KEY,
        "cloudflare": CLOUDFLARE_API_TOKEN,
    }
    return keys.get(provider, "")


# ---------------------------------------------------------------------------
# Phase 5: BYOK credential resolution
# ---------------------------------------------------------------------------

ALLOW_PLATFORM_CREDENTIALS = os.getenv("INFERENCE_ALLOW_PLATFORM_CREDENTIALS", "true").lower() == "true"
PLATFORM_ORG_BUDGET_USD = float(os.getenv("INFERENCE_PLATFORM_ORG_BUDGET_USD", "10.0"))


def _platform_budget_key(org_id: str) -> str:
    return f"org-platform:{org_id}"


def _check_platform_budget(org_id: str) -> None:
    """Raise if the organisation exhausted its platform-credential budget."""
    row = gateway_db.get_key(_platform_budget_key(org_id))
    spent = float(row.get("spent_usd", 0.0)) if row else 0.0
    if spent >= PLATFORM_ORG_BUDGET_USD:
        raise InferenceError(
            "Platform inference budget exhausted for this organisation. Add your own provider key (BYOK)."
        )


def _record_platform_spend(org_id: str, cost: float) -> None:
    key = _platform_budget_key(org_id)
    if not gateway_db.get_key(key):
        gateway_db.upsert_key(key_hash=key, user_id="", org_id=org_id, models=["*"],
                              budget_usd=PLATFORM_ORG_BUDGET_USD, rate_limit_rpm=0,
                              created_at=datetime.now(timezone.utc).isoformat())
    gateway_db.add_spend(key, cost)


def _resolve_credentials(
    provider_id: str,
    tenant: Optional[Dict[str, Any]],
    adapter: ProviderAdapter,
) -> Optional[ProviderCredentials]:
    """Resolve provider credentials for a tenant (deterministic contract).

      1. Customer-owned (BYOK): the requesting user's newest active credential
         for this provider inside the tenant's organisation. Lookup is scoped
         by organization_id AND user_id, so another user's or organisation's
         key can never be selected.
      2. A BYOK lookup/decryption failure raises InferenceError -- it is never
         masked by silently switching to platform credentials.
      3. Platform-managed credentials (server env) only when the tenant has no
         BYOK credential, INFERENCE_ALLOW_PLATFORM_CREDENTIALS is true and the
         organisation's platform budget is not exhausted.

    Sets tenant["credential_source"] to "byok" or "platform".
    """
    org_id = (tenant or {}).get("org_id") or ""
    user_id = (tenant or {}).get("user_id") or ""

    if org_id and user_id:
        bm = byok_manager.get_byok_manager()
        try:
            creds = bm.list_credentials(
                organization_id=org_id, user_id=user_id, provider_id=provider_id,
                active_only=True, strict=True,
            )
        except Exception as exc:
            raise InferenceError("BYOK credential lookup failed; request not sent.") from exc
        if creds:
            cid = creds[0]["id"]
            plaintext = bm.get_decrypted_credential(cid, org_id)
            if not plaintext:
                raise InferenceError(
                    f"Your {provider_id} credential could not be decrypted; re-save it under Settings > Provider keys."
                )
            tenant["credential_source"] = "byok"
            tenant["credential_id"] = cid
            logger.info("[gateway] BYOK credential provider=%s org=%s", provider_id, org_id[:8])
            return ResolvedCredentials(
                credential_id=cid, user_id=user_id, org_id=org_id,
                provider_id=provider_id, secret=plaintext,
            )

    if not ALLOW_PLATFORM_CREDENTIALS:
        raise InferenceError(f"No {provider_id} credential configured. Add one under Settings > Provider keys.")
    if org_id:
        _check_platform_budget(org_id)
    if tenant is not None:
        tenant["credential_source"] = "platform"
    try:
        return adapter.resolve_credentials(user_id=user_id, org_id=org_id)
    except Exception as exc:
        logger.warning("[gateway] platform credential resolution failed provider=%s: %s", provider_id, type(exc).__name__)
        return None


# ---------------------------------------------------------------------------
# Provider adapter registry (Phase 2B.1)
# Register built-in adapters at module load. Future providers are registered
# by importing their adapter module and calling provider_registry.register_adapter().
# ---------------------------------------------------------------------------

provider_registry.register_adapter(groq_adapter.GroqAdapter())
provider_registry.register_adapter(mock_adapter.MockAdapter())
provider_registry.register_adapter(gemini_adapter.GeminiAdapter())
provider_registry.register_adapter(openrouter_adapter.OpenRouterAdapter())
provider_registry.register_adapter(ollama_adapter.OllamaAdapter())
provider_registry.register_adapter(cloudflare_adapter.CloudflareAdapter())
provider_registry.register_adapter(bedrock_adapter.BedrockAdapter())
provider_registry.register_adapter(ergo_self_hosted_adapter.ErgoSelfHostedAdapter())


def _adapter_for_route(route: Dict[str, str]):
    """Return the ProviderAdapter for a MODEL_ROUTES entry, or None."""
    provider = route.get("provider", "")
    return get_registry().get(provider)


def _result_to_openai_dict(
    result: ChatCompletionResult,
    model_id: str,
    provider: str,
    cost_usd: float,
    latency_ms: int,
    is_mock: bool = False,
) -> Dict[str, Any]:
    """Convert a ChatCompletionResult to an OpenAI-compatible response dict."""
    usage = result.usage or TokenUsage()
    assistant_msg: Dict[str, Any] = {
        "role": "assistant",
        "content": result.content,
    }
    if result.tool_calls:
        assistant_msg["tool_calls"] = result.tool_calls
    xq_meta: Dict[str, Any] = {
        "model_id": model_id,
        "provider": provider,
        "cost_usd": round(cost_usd, 6),
        "latency_ms": latency_ms,
        "is_mock": is_mock,
    }
    if result.usage_details:
        xq_meta["usage_details"] = result.usage_details
    return {
        "id": result.request_id or "mock-orq-00000000",
        "object": "chat.completion",
        "created": int(time.time()),
        "model": result.model,
        "choices": [{
            "index": 0,
            "message": assistant_msg,
            "finish_reason": result.finish_reason,
        }],
        "usage": {
            "prompt_tokens": usage.prompt_tokens or 0,
            "completion_tokens": usage.completion_tokens or 0,
            "total_tokens": usage.total_tokens or 0,
        },
        "x_orquanta": xq_meta,
    }


async def _route_via_adapter(
    model_id: str,
    messages: List[Dict],
    stream: bool,
    max_tokens: int,
    temperature: float,
    tenant: Optional[Dict[str, Any]],
    tools: Optional[List[Dict[str, Any]]] = None,
    tool_choice: Optional[Any] = None,
) -> Dict[str, Any]:
    """Route a non-streaming inference request through a provider adapter.

    Raises InferenceError on any failure. Caller retains responsibility for
    tenant permission checks, spend persistence, and x_orquanta metadata.
    """
    route = _resolve_route(model_id)
    if not route:
        raise InferenceError(f"Model '{model_id}' is not registered in OrQuanta routing table.")

    provider = route["provider"]
    if provider == "local_hf":
        from .local_hf_adapter import run_local_hf_inference
        try:
            res = await run_local_hf_inference(
                model_id=model_id,
                messages=messages,
                max_tokens=max_tokens,
                temperature=temperature,
                timeout_s=float(INFERENCE_TIMEOUT),
            )
            _record_inference_metrics(model_id, "local_hf", res.get("usage", {}), 0.0, "success")
            return res
        except asyncio.TimeoutError as exc:
            _record_inference_metrics(model_id, "local_hf", {}, 0.0, "timeout")
            raise InferenceError(f"Local HF model '{model_id}' timed out after {INFERENCE_TIMEOUT}s.") from exc
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            _record_inference_metrics(model_id, "local_hf", {}, 0.0, "error")
            raise InferenceError(f"Local HF inference failed for '{model_id}': {exc}") from exc

    if provider == "local_openai":
        base_url = os.getenv("LOCAL_LLM_BASE_URL", "").strip().rstrip("/")
        if not base_url:
            raise InferenceError("LOCAL_LLM_BASE_URL is not configured for local/ models.")
        t0 = time.time()
        try:
            raw = await _call_openai_compat(
                provider_url=f"{base_url}/v1" if not base_url.endswith("/v1") else base_url,
                api_key=os.getenv("LOCAL_LLM_API_KEY", "local"),
                model=route["model"],
                messages=messages,
                stream=False,
                max_tokens=max_tokens,
                temperature=temperature,
                timeout=INFERENCE_TIMEOUT,
            )
            raw["x_orquanta"] = {
                "model_id": model_id,
                "provider": "local_openai",
                "cost_usd": 0.0,
                "latency_ms": round((time.time() - t0) * 1000),
                "is_mock": False,
                "is_local": True,
                "execution_mode": "local_openai_compat",
            }
            return raw
        except Exception as exc:
            raise InferenceError(f"Local OpenAI-compatible inference failed: {exc}") from exc

    adapter = _adapter_for_route(route)
    if adapter is None:
        raise InferenceError(
            f"No adapter registered for provider '{provider}'."
        )

    # Resolve credentials — BYOK takes precedence, env fallback last
    credentials = _resolve_credentials(provider, tenant, adapter)
    if not credentials or not adapter.validate_credentials(credentials):
        if provider == "bedrock":
            raise InferenceError(
                "Amazon Bedrock credentials are not configured (configure IAM role, AWS env keys, or BYOK 'bedrock' credential)."
            )
        if provider == "ergo_self_hosted":
            raise InferenceError(
                "Self-hosted Amazon Ergo endpoint is not configured (set AMAZON_ERGO_SELF_HOSTED_URL or add BYOK 'ergo_self_hosted' credential)."
            )
        raise InferenceError(
            f"Provider '{provider}' is not configured. Set {provider.upper()}_API_KEY."
        )

    request = ChatCompletionRequest(
        model=route["model"],
        messages=messages,
        temperature=temperature,
        max_tokens=max_tokens,
        stream=False,
        tools=tools,
        tool_choice=tool_choice,
    )

    try:
        result = await adapter.chat_completion(request, credentials)
    except ProviderError as e:
        _record_inference_metrics(model_id, provider, {}, 0.0, "error")
        raise InferenceError(str(e)) from e
    except Exception as e:
        logger.error("[gateway] adapter inference failed model=%s provider=%s: %s",
                     model_id, provider, e)
        _record_inference_metrics(model_id, provider, {}, 0.0, "error")
        raise InferenceError(str(e)) from e

    usage_details = result.usage_details or {}
    cached_tokens = int(usage_details.get("cached_input_tokens", 0) or 0)
    prompt_tokens = result.usage.prompt_tokens if result.usage and result.usage.prompt_tokens is not None else 0
    completion_tokens = result.usage.completion_tokens if result.usage and result.usage.completion_tokens is not None else 0
    cost_usd = estimate_cost_usd(
        provider,
        route["model"],
        prompt_tokens,
        completion_tokens,
        cached_input_tokens=cached_tokens,
    )
    return _result_to_openai_dict(
        result=result,
        model_id=model_id,
        provider=provider,
        cost_usd=cost_usd,
        latency_ms=result.latency_ms or 0,
        is_mock=False,
    )


async def _route_via_adapter_stream(
    model_id: str,
    messages: List[Dict],
    max_tokens: int,
    temperature: float,
    tenant: Optional[Dict[str, Any]],
    tools: Optional[List[Dict[str, Any]]] = None,
    tool_choice: Optional[Any] = None,
):
    """Route a streaming inference request through a provider adapter.

    Yields SSE-formatted chunk strings. Raises InferenceError synchronously
    before streaming begins if the model/adapter/credentials are invalid.
    """
    route = _resolve_route(model_id)
    if not route:
        raise InferenceError(f"Model '{model_id}' is not registered in OrQuanta routing table.")

    provider = route["provider"]
    if provider == "local_openai":
        base_url = os.getenv("LOCAL_LLM_BASE_URL", "").strip().rstrip("/")
        if not base_url:
            raise InferenceError("LOCAL_LLM_BASE_URL is not configured for local/ models.")
        provider_url = base_url if base_url.endswith("/v1") else f"{base_url}/v1"
        async for chunk in stream_openai_compat(
            provider_url=provider_url,
            api_key=os.getenv("LOCAL_LLM_API_KEY", "local"),
            model=route["model"],
            messages=messages,
            max_tokens=max_tokens,
            temperature=temperature,
            timeout=INFERENCE_TIMEOUT,
        ):
            yield chunk
        return
    adapter = _adapter_for_route(route)
    if adapter is None:
        raise InferenceError(
            f"No adapter registered for provider '{provider}'."
        )

    # Resolve credentials — BYOK takes precedence, env fallback last
    credentials = _resolve_credentials(provider, tenant, adapter)
    if not credentials or not adapter.validate_credentials(credentials):
        if provider == "bedrock":
            raise InferenceError(
                "Amazon Bedrock credentials are not configured (configure IAM role, AWS env keys, or BYOK 'bedrock' credential)."
            )
        if provider == "ergo_self_hosted":
            raise InferenceError(
                "Self-hosted Amazon Ergo endpoint is not configured (set AMAZON_ERGO_SELF_HOSTED_URL or add BYOK 'ergo_self_hosted' credential)."
            )
        raise InferenceError(
            f"Provider '{provider}' is not configured. Set {provider.upper()}_API_KEY."
        )

    request = ChatCompletionRequest(
        model=route["model"],
        messages=messages,
        temperature=temperature,
        max_tokens=max_tokens,
        stream=True,
        tools=tools,
        tool_choice=tool_choice,
    )

    import uuid as _uuid
    stream_id = f"chatcmpl-{_uuid.uuid4().hex[:24]}"
    start = time.time()
    input_tokens = sum(len(str(m.get("content", "")).split()) for m in messages)
    output_tokens = 0
    cached_tokens = 0
    usage_source = "estimated"
    full_content = ""

    try:
        async for chunk in adapter.chat_completion_stream(request, credentials):
            if chunk.event_type == "error":
                raise InferenceError(chunk.data)
            if chunk.is_done:
                if chunk.data:
                    try:
                        usage_meta = json.loads(chunk.data)
                        u = usage_meta.get("usage") if isinstance(usage_meta, dict) else None
                        if isinstance(u, dict):
                            if u.get("prompt_tokens") is not None:
                                input_tokens = int(u["prompt_tokens"])
                                usage_source = "provider_reported"
                            if u.get("completion_tokens") is not None:
                                output_tokens = int(u["completion_tokens"])
                            if u.get("cached_input_tokens") is not None:
                                cached_tokens = int(u["cached_input_tokens"])
                    except (json.JSONDecodeError, TypeError, ValueError):
                        pass
                break
            if chunk.data:
                full_content += chunk.data
                output_tokens += len(chunk.data.split())
                chunk_dict = {
                    "id": stream_id,
                    "object": "chat.completion.chunk",
                    "model": model_id,
                    "choices": [{
                        "index": 0,
                        "delta": {"content": chunk.data},
                        "finish_reason": None,
                    }],
                }
                yield f"data: {json.dumps(chunk_dict)}\n\n"

        # Final finish_reason=stop chunk
        final = {
            "id": stream_id,
            "object": "chat.completion.chunk",
            "model": model_id,
            "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
        }
        yield f"data: {json.dumps(final)}\n\n"

        elapsed = time.time() - start
        total_tokens = input_tokens + output_tokens
        cost = estimate_cost_usd(
            provider,
            route["model"],
            input_tokens,
            output_tokens,
            cached_input_tokens=cached_tokens,
        )
        _record_inference_metrics(
            model_id,
            provider,
            {"prompt_tokens": input_tokens, "completion_tokens": output_tokens},
            cost,
            "success",
            latency_s=elapsed,
        )
        if tenant:
            tenant["spent_usd"] = tenant.get("spent_usd", 0.0) + cost
            if tenant.get("credential_source") == "platform" and tenant.get("org_id"):
                try:
                    _record_platform_spend(tenant["org_id"], cost)
                except Exception as exc:
                    logger.error("[gateway] platform spend persist failed: %s", type(exc).__name__)

        _record_inference_audit(model_id, provider, tenant, cost_usd=cost, outcome="success", stream=True)
        # Send usage metadata SSE event
        usage_event = {
            "object": "chat.completion.chunk",
            "model": model_id,
            "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
            "x_orquanta": {
                "model_id": model_id,
                "provider": provider,
                "credential_source": (tenant or {}).get("credential_source"),
                "usage_source": usage_source,
                "cost_usd": round(cost, 6),
                "latency_ms": round(elapsed * 1000),
                "usage": {
                    "prompt_tokens": input_tokens,
                    "completion_tokens": output_tokens,
                    "total_tokens": total_tokens,
                    "cached_input_tokens": cached_tokens,
                },
            },
        }
        yield f"data: {json.dumps(usage_event)}\n\n"
        yield "data: [DONE]\n\n"

    except InferenceError:
        raise
    except httpx.HTTPStatusError as e:
        logger.error("[gateway] adapter stream provider=%s HTTP %d: %s",
                     provider, e.response.status_code, e.response.text[:200])
        raise InferenceError(f"Provider returned HTTP {e.response.status_code}") from e
    except httpx.TimeoutException:
        raise InferenceError(f"Provider '{provider}' timed out after {INFERENCE_TIMEOUT}s")
    except Exception as e:
        logger.error("[gateway] adapter stream failed model=%s: %s", model_id, e)
        raise InferenceError(str(e)) from e


# ---------------------------------------------------------------------------
# Cost estimation (tokens → USD)
# ---------------------------------------------------------------------------

# Cost per 1M tokens (input, output, optional cached_input) in USD (configurable reference rates)
_ERGO_INPUT_COST = float(os.getenv("ERGO_INPUT_COST_PER_1M_USD", "1.00"))
_ERGO_CACHED_INPUT_COST = float(os.getenv("ERGO_CACHED_INPUT_COST_PER_1M_USD", "0.03"))
_ERGO_OUTPUT_COST = float(os.getenv("ERGO_OUTPUT_COST_PER_1M_USD", "3.00"))

_TOKEN_COSTS: Dict[str, Dict[str, float]] = {
    "groq/llama-3.1-70b-versatile": {"input": 0.59, "output": 0.79},
    "groq/llama-3.1-8b-instant":    {"input": 0.05, "output": 0.08},
    "groq/mixtral-8x7b-32768":      {"input": 0.24, "output": 0.24},
    "openai/gpt-4o":                {"input": 2.50, "output": 10.0},
    "openai/gpt-4o-mini":           {"input": 0.15, "output": 0.60},
    "anthropic/claude-3-5-sonnet-20241022": {"input": 3.00, "output": 15.0},
    "anthropic/claude-3-haiku-20240307":    {"input": 0.25, "output": 1.25},
    "bedrock/global.amazon.ergo-1.0":       {"input": _ERGO_INPUT_COST, "cached_input": _ERGO_CACHED_INPUT_COST, "output": _ERGO_OUTPUT_COST},
    "bedrock/us.amazon.ergo-1.0":           {"input": _ERGO_INPUT_COST, "cached_input": _ERGO_CACHED_INPUT_COST, "output": _ERGO_OUTPUT_COST},
    "bedrock/amazon-ergo-1.0":              {"input": _ERGO_INPUT_COST, "cached_input": _ERGO_CACHED_INPUT_COST, "output": _ERGO_OUTPUT_COST},
    "ergo_self_hosted/Amazon-FMR/Ergo":     {"input": 0.0, "output": 0.0},
}


def estimate_cost_usd(
    provider: str,
    model: str,
    input_tokens: int,
    output_tokens: int,
    cached_input_tokens: int = 0,
) -> float:
    """Estimate inference cost in USD from token counts (separates cached input rate when available)."""
    key = f"{provider}/{model}"
    costs = _TOKEN_COSTS.get(key, {"input": 0.001, "output": 0.002})
    cached = max(0, int(cached_input_tokens or 0))
    uncached = max(0, int(input_tokens or 0) - cached)
    cached_rate = costs.get("cached_input", costs["input"])
    return (uncached * costs["input"] + cached * cached_rate + int(output_tokens or 0) * costs["output"]) / 1_000_000


def _record_inference_metrics(
    model_id: str,
    provider: str,
    usage: Dict[str, Any],
    cost_usd: float,
    status: str = "success",
    latency_s: Optional[float] = None,
) -> None:
    """Emit Prometheus inference/token/cost metrics. Never raises."""
    try:
        from ..api.prometheus_metrics import (
            record_inference_request,
            record_inference_tokens,
            record_provider_latency,
        )
        record_inference_request(model=model_id, provider=provider, status=status)
        record_inference_tokens(
            model=model_id,
            input_tokens=int(usage.get("prompt_tokens", 0) or 0),
            output_tokens=int(usage.get("completion_tokens", 0) or 0),
            cost_usd=cost_usd,
            provider=provider,
        )
        if latency_s is not None:
            record_provider_latency(provider=provider, operation="inference", duration_s=latency_s)
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Inference request
# ---------------------------------------------------------------------------

class InferenceError(Exception):
    """Raised when inference fails after all retries/fallbacks."""


async def _call_openai_compat(
    provider_url: str,
    api_key: str,
    model: str,
    messages: List[Dict],
    stream: bool,
    max_tokens: int,
    temperature: float,
    timeout: int,
) -> Dict[str, Any]:
    """Call an OpenAI-compatible endpoint. Never logs api_key."""
    payload = {
        "model": model,
        "messages": messages,
        "stream": stream,
        "max_tokens": max_tokens,
        "temperature": temperature,
    }
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    async with httpx.AsyncClient(timeout=timeout) as client:
        resp = await client.post(
            f"{provider_url}/chat/completions",
            json=payload,
            headers=headers,
        )
        resp.raise_for_status()
        if stream:
            return resp  # return the streaming response object
        return resp.json()


async def stream_openai_compat(
    provider_url: str,
    api_key: str,
    model: str,
    messages: List[Dict],
    max_tokens: int,
    temperature: float,
    timeout: int,
) -> AsyncIterator[str]:
    """Yield SSE-formatted chunks from an OpenAI-compatible streaming endpoint.

    Each yielded string is a complete 'data: ...\n\n' SSE event.
    Never logs or yields api_key.
    """
    payload = {
        "model": model,
        "messages": messages,
        "stream": True,
        "max_tokens": max_tokens,
        "temperature": temperature,
    }
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    async with httpx.AsyncClient(timeout=timeout) as client:
        async with client.stream(
            "POST",
            f"{provider_url}/chat/completions",
            json=payload,
            headers=headers,
        ) as resp:
            resp.raise_for_status()
            async for line in resp.aiter_lines():
                if line.startswith("data: "):
                    data = line[len("data: "):]
                    if data.strip() == "[DONE]":
                        yield "data: [DONE]\n\n"
                    else:
                        yield f"data: {data}\n\n"


def _provider_base_url(provider: str) -> str:
    """Return the base URL for a provider's OpenAI-compatible API."""
    urls = {
        "openai":    "https://api.openai.com/v1",
        "anthropic": "https://api.anthropic.com/v1",  # via LiteLLM proxy
        "groq":      "https://api.groq.com/openai/v1",
    }
    # If LiteLLM proxy is deployed, route everything through it
    if LITELLM_BASE_URL:
        return LITELLM_BASE_URL
    return urls.get(provider, "https://api.openai.com/v1")


async def route_inference_request(
    model_id: str,
    messages: List[Dict],
    stream: bool = False,
    max_tokens: int = 1024,
    temperature: float = 0.7,
    tenant: Optional[Dict[str, Any]] = None,
    tools: Optional[List[Dict[str, Any]]] = None,
    tool_choice: Optional[Any] = None,
) -> Dict[str, Any]:
    """
    Route an inference request to the appropriate provider.

    Args:
        model_id: OrQuanta model identifier (e.g. 'llama-3.1-70b-groq')
        messages: OpenAI-format message list
        stream: Whether to stream the response
        max_tokens: Maximum output tokens
        temperature: Sampling temperature
        tenant: Tenant metadata from virtual key validation

    Returns:
        OpenAI-compatible response dict

    Raises:
        InferenceError: If all providers fail
    """
    route = _resolve_route(model_id)
    if not route:
        raise InferenceError(f"Model '{model_id}' is not registered in OrQuanta routing table.")

    is_local_route = route["provider"] in ("ollama", "local_openai", "local_hf")
    _enforce_safety_governor_for_inference(model_id, route["provider"], tenant)
    if not _is_real_inference_enabled():
        if route["provider"] == "local_hf":
            pass
        elif route["provider"] == "ollama" and _is_ollama_reachable():
            pass
        elif route["provider"] == "local_openai" and os.getenv("LOCAL_LLM_BASE_URL", "").strip():
            pass
        elif model_id not in MODEL_ROUTES and is_local_route:
            raise InferenceError(
                f"Local model '{model_id}' selected, but local runtime ({route['provider']}) is unreachable."
            )
        else:
            logger.info("[gateway] Mock inference for model=%s (USE_REAL_INFERENCE=false)", model_id)
            _record_inference_audit(model_id, "mock", tenant, cost_usd=0.0, outcome="success", stream=False)
            return _mock_response(model_id, messages, max_tokens)

    # Tenant model permission check (applies to both adapter and legacy paths)
    if tenant and tenant.get("models") and tenant["models"] != ["*"]:
        if model_id not in tenant["models"]:
            raise InferenceError(f"Model '{model_id}' is not permitted for this API key.")

    # Policy enforcement at the execution boundary — model inference
    if tenant:
        try:
            from ..security.policy_engine import get_enforcer
            enforcer = get_enforcer()
            policy_result = enforcer.enforce(
                actor_id=tenant.get("user_id", "unknown"),
                actor_type="human",
                tenant_id=tenant.get("org_id", "default"),
                resource_type="model",
                resource_id=model_id,
                action="infer",
                context={
                    "estimated_cost_usd": 0.0,
                    "model_id": model_id,
                    "provider": route["provider"],
                },
                raise_on_deny=True,
            )
        except InferenceError:
            raise
        except Exception as exc:
            # Policy enforcement failure → fail closed
            raise InferenceError(f"Policy enforcement failed: {exc}") from exc

    # Phase 2B.1: route real inference through the provider adapter layer.
    # Falls through to the legacy _call_openai_compat path only if no adapter
    # is registered for the provider (backward compatibility).
    provider = route["provider"]
    if provider in ("local_hf", "local_openai"):
        return await _route_via_adapter(
            model_id=model_id,
            messages=messages,
            stream=False,
            max_tokens=max_tokens,
            temperature=temperature,
            tenant=tenant,
        )
    adapter = _adapter_for_route(route)
    if adapter is not None:
        result = await _route_via_adapter(
            model_id=model_id,
            messages=messages,
            stream=False,
            max_tokens=max_tokens,
            temperature=temperature,
            tenant=tenant,
            tools=tools,
            tool_choice=tool_choice,
        )
        # Token accounting + spend persistence (same as legacy path)
        usage = result.get("usage", {})
        usage_details = result.get("x_orquanta", {}).get("usage_details") or {}
        input_tokens = usage.get("prompt_tokens", 0)
        output_tokens = usage.get("completion_tokens", 0)
        cached_tokens = int(usage_details.get("cached_input_tokens", 0) or 0)
        cost = estimate_cost_usd(
            provider,
            route["model"],
            input_tokens,
            output_tokens,
            cached_input_tokens=cached_tokens,
        )
        elapsed_ms = result.get("x_orquanta", {}).get("latency_ms", 0)

        if tenant:
            tenant["spent_usd"] = tenant.get("spent_usd", 0.0) + cost
            result.setdefault("x_orquanta", {})["credential_source"] = tenant.get("credential_source")
            if tenant.get("credential_source") == "platform" and tenant.get("org_id"):
                try:
                    _record_platform_spend(tenant["org_id"], cost)
                except Exception as exc:
                    logger.error("[gateway] platform spend persist failed: %s", type(exc).__name__)
            _kh = tenant.get("_key_hash")
            if _kh:
                try:
                    gateway_db.add_spend(_kh, cost)
                except Exception as exc:
                    logger.warning("[gateway] persist spend failed: %s", exc)

        logger.info(
            "[gateway] adapter inference ok model=%s provider=%s input_tok=%d output_tok=%d cost=$%.6f elapsed=%.2fms",
            model_id, provider, input_tokens, output_tokens, cost, elapsed_ms,
        )
        _record_inference_metrics(
            model_id,
            provider,
            usage,
            cost,
            "success",
            latency_s=(elapsed_ms / 1000.0) if elapsed_ms else None,
        )
        _record_inference_audit(
            model_id,
            provider,
            tenant,
            cost_usd=cost,
            outcome="success",
            stream=False,
            total_tokens=int(usage.get("total_tokens", input_tokens + output_tokens) or 0),
            request_id=result.get("id"),
        )
        return result

    # Legacy path: direct _call_openai_compat (no adapter registered for provider)
    provider_model = route["model"]
    api_key = _get_provider_key(provider)

    if not api_key:
        raise InferenceError(
            f"Provider '{provider}' is not configured. Set {provider.upper()}_API_KEY."
        )

    base_url = _provider_base_url(provider)

    start = time.time()
    try:
        result = await _call_openai_compat(
            provider_url=base_url,
            api_key=api_key,
            model=provider_model,
            messages=messages,
            stream=False,  # streaming handled by SSE layer
            max_tokens=max_tokens,
            temperature=temperature,
            timeout=INFERENCE_TIMEOUT,
        )
        elapsed = time.time() - start

        # Token accounting
        usage = result.get("usage", {})
        input_tokens = usage.get("prompt_tokens", 0)
        output_tokens = usage.get("completion_tokens", 0)
        cost = estimate_cost_usd(provider, provider_model, input_tokens, output_tokens)

        if tenant:
            tenant["spent_usd"] = tenant.get("spent_usd", 0.0) + cost
            # Persist spend so the budget survives restarts (atomic DB increment)
            _kh = tenant.get("_key_hash")
            if _kh:
                try:
                    gateway_db.add_spend(_kh, cost)
                except Exception as exc:
                    logger.warning("[gateway] persist spend failed: %s", exc)

        logger.info(
            "[gateway] inference ok model=%s provider=%s input_tok=%d output_tok=%d cost=$%.6f elapsed=%.2fs",
            model_id, provider, input_tokens, output_tokens, cost, elapsed,
        )
        # Inject OrQuanta metadata without exposing provider credentials
        result["x_orquanta"] = {
            "model_id": model_id,
            "provider": provider,
            "cost_usd": round(cost, 6),
            "latency_ms": round(elapsed * 1000),
        }
        _record_inference_metrics(model_id, provider, usage, cost, "success")
        return result

    except httpx.HTTPStatusError as e:
        logger.error("[gateway] provider=%s HTTP %d: %s", provider, e.response.status_code, e.response.text[:200])
        _record_inference_metrics(model_id, provider, {}, 0.0, "error")
        raise InferenceError(f"Provider returned HTTP {e.response.status_code}") from e
    except httpx.TimeoutException:
        _record_inference_metrics(model_id, provider, {}, 0.0, "error")
        raise InferenceError(f"Provider '{provider}' timed out after {INFERENCE_TIMEOUT}s")
    except Exception as e:
        logger.error("[gateway] inference failed model=%s: %s", model_id, e)
        _record_inference_metrics(model_id, provider, {}, 0.0, "error")
        raise InferenceError(str(e)) from e


async def route_inference_stream(
    model_id: str,
    messages: List[Dict],
    max_tokens: int = 1024,
    temperature: float = 0.7,
    tenant: Optional[Dict[str, Any]] = None,
    tools: Optional[List[Dict[str, Any]]] = None,
    tool_choice: Optional[Any] = None,
) -> AsyncIterator[str]:
    """Stream an inference request as SSE-formatted chunks.

    Yields SSE event strings ('data: ...\n\n'). Raises InferenceError
    (synchronously, before streaming begins) if the model is unknown,
    the provider is unconfigured, or tenant permissions fail.
    """
    route = _resolve_route(model_id)
    if not route:
        raise InferenceError(f"Model '{model_id}' is not registered in OrQuanta routing table.")

    allow_local_stream = (
        route["provider"] == "local_hf"
        or (route["provider"] == "ollama" and _is_ollama_reachable())
        or (route["provider"] == "local_openai" and bool(os.getenv("LOCAL_LLM_BASE_URL", "").strip()))
    )
    _enforce_safety_governor_for_inference(model_id, route["provider"], tenant)
    if not _is_real_inference_enabled() and not allow_local_stream:
        # Mock streaming: yield the mock response in chunks, then [DONE]
        mock = _mock_response(model_id, messages, max_tokens)
        content = mock["choices"][0]["message"]["content"]
        words = content.split(" ")
        for i, word in enumerate(words):
            chunk = {
                "id": mock["id"],
                "object": "chat.completion.chunk",
                "model": model_id,
                "choices": [{
                    "index": 0,
                    "delta": {"content": word + (" " if i < len(words) - 1 else "")},
                    "finish_reason": None,
                }],
            }
            import json as _json
            yield f"data: {_json.dumps(chunk)}\n\n"
        final = {
            "id": mock["id"],
            "object": "chat.completion.chunk",
            "model": model_id,
            "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
        }
        import json as _json
        yield f"data: {_json.dumps(final)}\n\n"
        yield "data: [DONE]\n\n"
        return

    # Tenant model permission check (applies to both adapter and legacy paths)
    if tenant and tenant.get("models") and tenant["models"] != ["*"]:
        if model_id not in tenant["models"]:
            raise InferenceError(f"Model '{model_id}' is not permitted for this API key.")

    # Phase 2B.1: route real streaming inference through the provider adapter layer.
    provider = route["provider"]
    if provider == "local_hf":
        import asyncio as _asyncio
        from .local_hf_adapter import stream_local_hf_inference
        try:
            async for evt in stream_local_hf_inference(
                model_id=model_id,
                messages=messages,
                max_tokens=max_tokens,
                temperature=temperature,
                timeout_s=float(INFERENCE_TIMEOUT),
            ):
                if evt["type"] == "delta":
                    chunk = {
                        "id": evt["id"],
                        "object": "chat.completion.chunk",
                        "model": model_id,
                        "choices": [{"index": 0, "delta": {"content": evt["content"]}, "finish_reason": None}],
                    }
                    yield f"data: {json.dumps(chunk)}\n\n"
                elif evt["type"] == "done":
                    xq = evt.get("x_orquanta", {})
                    usage = evt.get("usage", {})
                    _record_inference_metrics(model_id, "local_hf", usage, 0.0, "success")
                    usage_event = {
                        "id": evt["id"],
                        "object": "chat.completion.chunk",
                        "model": model_id,
                        "choices": [{"index": 0, "delta": {}, "finish_reason": evt.get("finish_reason", "stop")}],
                        "x_orquanta": {**xq, "usage": usage},
                    }
                    yield f"data: {json.dumps(usage_event)}\n\n"
                    yield "data: [DONE]\n\n"
        except _asyncio.TimeoutError as exc:
            _record_inference_metrics(model_id, "local_hf", {}, 0.0, "timeout")
            raise InferenceError(f"Local HF streaming '{model_id}' timed out after {INFERENCE_TIMEOUT}s.") from exc
        except _asyncio.CancelledError:
            raise
        except Exception as exc:
            _record_inference_metrics(model_id, "local_hf", {}, 0.0, "error")
            raise InferenceError(f"Local HF streaming failed for '{model_id}': {exc}") from exc
        return
    if provider == "local_openai":
        base_url = os.getenv("LOCAL_LLM_BASE_URL", "").strip().rstrip("/")
        if not base_url:
            raise InferenceError("LOCAL_LLM_BASE_URL is not configured for local/ models.")
        provider_url = base_url if base_url.endswith("/v1") else f"{base_url}/v1"
        async for chunk in stream_openai_compat(
            provider_url=provider_url,
            api_key=os.getenv("LOCAL_LLM_API_KEY", "local"),
            model=route["model"],
            messages=messages,
            max_tokens=max_tokens,
            temperature=temperature,
            timeout=INFERENCE_TIMEOUT,
        ):
            yield chunk
        return
    adapter = _adapter_for_route(route)
    if adapter is not None:
        async for chunk in _route_via_adapter_stream(
            model_id=model_id,
            messages=messages,
            max_tokens=max_tokens,
            temperature=temperature,
            tenant=tenant,
            tools=tools,
            tool_choice=tool_choice,
        ):
            yield chunk
        return

    # Legacy path: direct stream_openai_compat (no adapter registered for provider)
    provider_model = route["model"]
    api_key = _get_provider_key(provider)

    if not api_key:
        raise InferenceError(
            f"Provider '{provider}' is not configured. Set {provider.upper()}_API_KEY."
        )

    base_url = _provider_base_url(provider)

    start = time.time()
    input_tokens = 0
    output_tokens = 0
    full_content = ""

    async for chunk in stream_openai_compat(
        provider_url=base_url,
        api_key=api_key,
        model=provider_model,
        messages=messages,
        max_tokens=max_tokens,
        temperature=temperature,
        timeout=INFERENCE_TIMEOUT,
    ):
        yield chunk
        # Accumulate content for token accounting (best-effort from delta chunks)
        if chunk.startswith("data: ") and "[DONE]" not in chunk:
            try:
                import json as _json
                payload = _json.loads(chunk[len("data: "):].strip())
                delta = payload.get("choices", [{}])[0].get("delta", {})
                if delta.get("content"):
                    full_content += delta["content"]
                    output_tokens += len(delta["content"].split())
            except Exception:
                pass

    # Rough input token estimate from messages
    input_tokens = sum(len(m.get("content", "").split()) for m in messages)
    total_tokens = input_tokens + output_tokens
    cost = estimate_cost_usd(provider, provider_model, input_tokens, output_tokens)

    if tenant:
        tenant["spent_usd"] = tenant.get("spent_usd", 0.0) + cost
        _kh = tenant.get("_key_hash")
        if _kh:
            try:
                gateway_db.add_spend(_kh, cost)
            except Exception as exc:
                logger.warning("[gateway] persist spend failed: %s", exc)

    elapsed = time.time() - start
    logger.info(
        "[gateway] stream ok model=%s provider=%s input_tok≈%d output_tok≈%d cost=$%.6f elapsed=%.2fs",
        model_id, provider, input_tokens, output_tokens, cost, elapsed,
    )

    # Send final usage metadata as an SSE event
    import json as _json
    usage_event = {
        "object": "chat.completion.chunk",
        "model": model_id,
        "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
        "x_orquanta": {
            "model_id": model_id,
            "provider": provider,
            "cost_usd": round(cost, 6),
            "latency_ms": round(elapsed * 1000),
            "usage": {"prompt_tokens": input_tokens, "completion_tokens": output_tokens, "total_tokens": total_tokens},
        },
    }
    yield f"data: {_json.dumps(usage_event)}\n\n"
    yield "data: [DONE]\n\n"


def _mock_response(model_id: str, messages: List[Dict], max_tokens: int) -> Dict[str, Any]:
    """Return a clearly-labelled mock response for testing."""
    last_user_msg = next(
        (m["content"] for m in reversed(messages) if m.get("role") == "user"),
        "Hello"
    )
    return {
        "id": "mock-orq-00000000",
        "object": "chat.completion",
        "model": model_id,
        "choices": [{
            "index": 0,
            "message": {
                "role": "assistant",
                "content": (
                    f"[MOCK — USE_REAL_INFERENCE=false] "
                    f"This is a demonstration response for model '{model_id}'. "
                    f"Your message was: '{last_user_msg[:100]}'. "
                    f"Set USE_REAL_INFERENCE=true and configure provider API keys to run real inference."
                ),
            },
            "finish_reason": "stop",
        }],
        "usage": {"prompt_tokens": 20, "completion_tokens": 60, "total_tokens": 80},
        "x_orquanta": {
            "model_id": model_id,
            "provider": "mock",
            "cost_usd": 0.0,
            "latency_ms": 0,
            "is_mock": True,
        },
    }
