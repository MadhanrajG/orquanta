# Copyright 2026 OrQuanta — Apache License 2.0
"""
OrQuanta Phase 3 — FastAPI Routers
=====================================
OpenAI-compatible Inference API    POST /v1/chat/completions, GET /v1/models, POST /v1/embeddings
Model Registry API                 GET  /api/v1/models, GET /api/v1/models/{id}
HF Search API                      GET  /api/v1/models/search/hf
GPU Compatibility API              POST /api/v1/models/check-compatibility
Model Deployment API               POST /api/v1/deployments, GET/DELETE /api/v1/deployments/{id}

Security:
- /v1/* routes require sk-orq-... inference API key OR user JWT
- Provider credentials never returned
- Licence permissions reported accurately; unknown = flagged
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import secrets
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from ..middleware.auth import get_current_user
from ..middleware.rate_limit import rate_limit_dependency
from ...inference.gateway import (
    route_inference_request,
    route_inference_stream,
    _rate_check,
    InferenceError,
    MODEL_ROUTES,
    USE_REAL_INFERENCE,
    validate_model_registration,
    list_provider_models,
    get_model_capabilities,
)
from ...inference.model_registry import (
    list_models,
    get_model,
    search_hf_models,
    fetch_hf_metadata,
    get_licence_info,
)
from ...inference.gpu_compatibility import (
    check_compatibility,
    recommend_gpus_for_model,
    GPU_DB,
)
from ...inference.vllm_adapter import (
    build_deployment_spec,
    mock_deploy_response,
    _DEPLOYMENTS,
    DeploymentRecord,
)
from ...inference import deployment_store

logger = logging.getLogger("orquanta.api.inference")

# ─── OpenAI-Compatible Inference Router ──────────────────────────────────────

v1_router = APIRouter(prefix="/v1", tags=["Inference API (OpenAI-compatible)"])

# ─── Model Hub Router ─────────────────────────────────────────────────────────

hub_router = APIRouter(prefix="/api/v1/models", tags=["Model Hub"])

# ─── Deployment Router ────────────────────────────────────────────────────────

deploy_router = APIRouter(prefix="/api/v1/deployments", tags=["Model Deployments"])


# ---------------------------------------------------------------------------
# Auth helpers
# ---------------------------------------------------------------------------

_USER_RATE: Dict[str, Dict[str, Any]] = {}
INFERENCE_USER_RPM = int(os.getenv("INFERENCE_USER_RPM", "60"))


async def _get_inference_tenant(
    current_user: dict = Depends(get_current_user),
) -> Dict[str, Any]:
    """Build the inference tenant from the authenticated identity.

    Single contract for JWT and user API keys (sk-orq-, api_keys table): the
    tenant is always the caller's own user_id + organisation, which is what
    BYOK credential resolution, budgets and usage accounting key on. Tenant
    fields never come from the request body.
    """
    org_id = current_user.get("org_id")
    user_id = current_user.get("sub")
    if not org_id or not user_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Organisation context required.")
    entry = _USER_RATE.setdefault(user_id, {"request_times": [], "rate_limit_rpm": INFERENCE_USER_RPM})
    if not _rate_check(entry):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Rate limit exceeded. Limit: {entry['rate_limit_rpm']} rpm",
            headers={"Retry-After": "60"},
        )
    return {
        "user_id": user_id,
        "org_id": org_id,
        "auth_method": current_user.get("auth_method", "jwt"),
        "key_id": current_user.get("key_id"),
        "models": ["*"],
        "spent_usd": 0.0,
    }


def _record_usage(current_user: dict, model: str, xq: Dict[str, Any], usage: Dict[str, Any]) -> None:
    """Persist a usage record for real (non-mock) inference. Never raises."""
    if not xq or xq.get("provider") == "mock":
        return
    try:
        from ...database.workspace_persistence import create_usage_record
        create_usage_record(
            user_id=current_user.get("sub", ""),
            organization_id=current_user.get("org_id", ""),
            provider=xq.get("provider", "unknown"),
            model=xq.get("model_id", model),
            input_tokens=usage.get("prompt_tokens", 0) or 0,
            output_tokens=usage.get("completion_tokens", 0) or 0,
            total_tokens=usage.get("total_tokens", 0) or 0,
            cost_usd=xq.get("cost_usd", 0.0) or 0.0,
            duration_ms=xq.get("latency_ms"),
            status="success",
        )
    except Exception as exc:
        logger.error(f"[Inference] usage record failed: {type(exc).__name__}")


# ---------------------------------------------------------------------------
# Pydantic schemas
# ---------------------------------------------------------------------------

class ChatMessage(BaseModel):
    role: str = Field(..., pattern="^(system|user|assistant|tool)$")
    content: Optional[str] = ""
    tool_calls: Optional[List[Dict[str, Any]]] = None
    tool_call_id: Optional[str] = None


class ChatCompletionRequest(BaseModel):
    model: str
    messages: List[ChatMessage]
    max_tokens: int = Field(default=1024, ge=1, le=131072)
    temperature: float = Field(default=0.7, ge=0.0, le=2.0)
    stream: bool = False
    tools: Optional[List[Dict[str, Any]]] = None
    tool_choice: Optional[Any] = None


class EmbeddingRequest(BaseModel):
    model: str
    input: Any   # str | list[str]


class CompatibilityRequest(BaseModel):
    model_id: str
    gpu_model: str
    gpu_count: int = Field(default=1, ge=1, le=16)
    quantisation: str = "int8"
    engine: str = "vllm"
    context_length: Optional[int] = None


class DeploymentRequest(BaseModel):
    model_id: str
    engine: str = "vllm"
    quantisation: str = "int8"
    gpu_model: str
    gpu_count: int = Field(default=1, ge=1, le=16)
    provider: str = "runpod"
    region: str = "us-east-1"
    max_model_len: Optional[int] = None


# ---------------------------------------------------------------------------
# POST /v1/chat/completions — OpenAI-compatible inference
# ---------------------------------------------------------------------------

def _build_chat_messages(raw_messages: List[ChatMessage]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for m in raw_messages:
        item: Dict[str, Any] = {"role": m.role, "content": m.content or ""}
        if m.tool_calls is not None:
            item["tool_calls"] = m.tool_calls
        if m.tool_call_id is not None:
            item["tool_call_id"] = m.tool_call_id
        out.append(item)
    return out


@v1_router.post("/chat/completions", summary="Chat completions (OpenAI-compatible)")
async def chat_completions(
    body: ChatCompletionRequest,
    current_user: dict = Depends(get_current_user),
    tenant: Dict[str, Any] = Depends(_get_inference_tenant),
    request: Request = None,
):
    """
    OpenAI-compatible chat completions endpoint.

    Requires authentication: user JWT or OrQuanta inference API key (sk-orq-...).
    Unauthenticated inference is rejected to prevent uncontrolled provider costs.
    Real inference requires USE_REAL_INFERENCE=true and provider keys.
    Mock responses are labelled [MOCK] in the content.
    """
    # current_user is populated by get_current_user (JWT or sk-orq- API key).
    # tenant provides additional metadata (rate limits, budgets) for sk-orq- keys.
    if body.stream:
        return await chat_completions_stream(
            body=body,
            current_user=current_user,
            tenant=tenant,
            request=request,
        )

    messages = _build_chat_messages(body.messages)
    try:
        result = await route_inference_request(
            model_id=body.model,
            messages=messages,
            stream=False,
            max_tokens=body.max_tokens,
            temperature=body.temperature,
            tenant=tenant,
            tools=body.tools,
            tool_choice=body.tool_choice,
        )
    except InferenceError as e:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(e))

    # Usage is attributed to the authenticated identity, never the request body.
    _record_usage(current_user, body.model, result.get("x_orquanta", {}), result.get("usage", {}))
    return result


# ---------------------------------------------------------------------------
# POST /v1/chat/completions/stream — Server-Sent Events streaming
# ---------------------------------------------------------------------------

@v1_router.post("/chat/completions/stream", summary="Chat completions with SSE streaming")
async def chat_completions_stream(
    body: ChatCompletionRequest,
    current_user: dict = Depends(get_current_user),
    tenant: Dict[str, Any] = Depends(_get_inference_tenant),
    request: Request = None,
):
    """
    Server-Sent Events streaming chat completions.

    Requires authentication: user JWT or OrQuanta inference API key (sk-orq-...).
    Real streaming requires USE_REAL_INFERENCE=true and provider keys.
    Mock responses are clearly labelled.
    """
    messages = _build_chat_messages(body.messages)

    async def event_generator():
        try:
            async for chunk in route_inference_stream(
                model_id=body.model,
                messages=messages,
                max_tokens=body.max_tokens,
                temperature=body.temperature,
                tenant=tenant,
                tools=body.tools,
                tool_choice=body.tool_choice,
            ):
                if chunk.startswith("data: ") and '"x_orquanta"' in chunk:
                    try:
                        import json as _json
                        xq = _json.loads(chunk[6:]).get("x_orquanta", {})
                        _record_usage(current_user, body.model, xq, xq.get("usage", {}))
                    except ValueError:
                        pass
                yield chunk
        except InferenceError as e:
            import json as _json
            err = {"error": str(e), "object": "error"}
            yield f"data: {_json.dumps(err)}\n\n"
        except Exception as e:
            logger.error("[stream] unexpected error: %s", e)
            import json as _json
            err = {"error": "Inference stream failed", "object": "error"}
            yield f"data: {_json.dumps(err)}\n\n"

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


# ---------------------------------------------------------------------------
# GET /v1/models — list available models
# ---------------------------------------------------------------------------

_LOCAL_MODELS_CACHE_TTL_S = float(os.getenv("ORQUANTA_LOCAL_MODELS_CACHE_TTL_S", "10.0"))
_local_models_cache_ts: float = 0.0
_local_models_cache_val: tuple[dict, dict, list, list] | None = None
_local_models_cache_lock: asyncio.Lock | None = None
_local_models_cache_loop: asyncio.AbstractEventLoop | None = None


def _probe_local_models_sync() -> tuple[dict, dict, list, list, list]:
    from ...system.capabilities import _probe_ollama, _probe_local_openai_server
    ollama_info = _probe_ollama(0.35)
    local_srv = _probe_local_openai_server(0.35)
    hf_models = []
    onnx_models = []
    try:
        from ...inference.local_hf_adapter import discover_local_hf_models, discover_local_onnx_embeddings
        hf_models = discover_local_hf_models()
        onnx_models = discover_local_onnx_embeddings()
    except Exception:
        pass
    prov_models = list_provider_models()
    return (ollama_info, local_srv, hf_models, onnx_models, prov_models)


async def _get_local_models_cached() -> tuple[dict, dict, list, list, list]:
    global _local_models_cache_ts, _local_models_cache_val, _local_models_cache_lock, _local_models_cache_loop
    now = time.monotonic()
    if _local_models_cache_val is not None and (now - _local_models_cache_ts) < _LOCAL_MODELS_CACHE_TTL_S:
        return _local_models_cache_val
    loop = asyncio.get_running_loop()
    if _local_models_cache_lock is None or _local_models_cache_loop is not loop:
        _local_models_cache_lock = asyncio.Lock()
        _local_models_cache_loop = loop
    async with _local_models_cache_lock:
        now = time.monotonic()
        if _local_models_cache_val is not None and (now - _local_models_cache_ts) < _LOCAL_MODELS_CACHE_TTL_S:
            return _local_models_cache_val
        val = await asyncio.to_thread(_probe_local_models_sync)
        _local_models_cache_val = val
        _local_models_cache_ts = time.monotonic()
        return val


@v1_router.get("/models", summary="List available inference models")
async def list_inference_models():
    """List models available for inference through OrQuanta.

    Includes locally discovered Ollama models and LOCAL_LLM_BASE_URL models
    (always available offline when running), Model Registry catalog entries,
    and configured gateway MODEL_ROUTES.
    """
    models = list_models()
    data: List[Dict[str, Any]] = []
    seen: set[str] = set()

    # 1. Dynamically discovered local & adapter models (cached 10s with single-flight lock off event loop)
    ollama_info, local_srv, hf_models, onnx_models, prov_models_list = await _get_local_models_cached()
    provider_models = {m["model_id"]: m for m in prov_models_list}
    for lm in ollama_info.get("models", []):
        mid = lm["id"]
        if mid not in seen:
            seen.add(mid)
            data.append({
                "id": mid,
                "object": "model",
                "created": 0,
                "owned_by": "ollama-local",
                "orquanta": {
                    "engines": ["ollama"],
                    "licence": "local",
                    "commercial_ok": True,
                    "in_routing_table": True,
                    "is_real": True,
                    "is_local": True,
                    "provider_registered": True,
                    "provider": "ollama",
                    "model_type": "chat",
                    "category": "local",
                    "requires_credentials": False,
                    "inference_available": True,
                    "connection_status": "available_local",
                    "limitations": "Runs locally via Ollama daemon.",
                    "capabilities": {"streaming": True, "tools": False, "vision": False, "context_window": 4096},
                },
            })

    for m_name in local_srv.get("models", []):
        mid = f"local/{m_name}"
        if mid not in seen:
            seen.add(mid)
            data.append({
                "id": mid,
                "object": "model",
                "created": 0,
                "owned_by": "local-openai",
                "orquanta": {
                    "engines": ["openai-compat"],
                    "licence": "local",
                    "commercial_ok": True,
                    "in_routing_table": True,
                    "is_real": True,
                    "is_local": True,
                    "provider_registered": True,
                    "provider": "local_openai",
                    "model_type": "chat",
                    "category": "local",
                    "requires_credentials": False,
                    "inference_available": True,
                    "connection_status": "available_local",
                    "limitations": "Runs on configured LOCAL_LLM_BASE_URL server.",
                    "capabilities": {"streaming": True},
                },
            })

    try:
        for hfm in hf_models:
            mid = hfm["id"]
            if mid not in seen and hfm.get("weights_present"):
                seen.add(mid)
                data.append({
                    "id": mid,
                    "object": "model",
                    "created": 0,
                    "owned_by": "local-huggingface-cache",
                    "orquanta": {
                        "engines": ["transformers"],
                        "licence": "local",
                        "commercial_ok": True,
                        "in_routing_table": True,
                        "is_real": True,
                        "is_local": True,
                        "provider_registered": True,
                        "provider": "local_hf",
                        "task": hfm.get("task"),
                        "chat_generation_capable": bool(hfm.get("chat_generation_capable")),
                        "loaded": bool(hfm.get("loaded")),
                        "device": hfm.get("device"),
                        "model_type": "chat" if hfm.get("chat_generation_capable") else (hfm.get("task") or "task"),
                        "category": "local",
                        "requires_credentials": False,
                        "inference_available": True,
                        "connection_status": "available_local",
                        "limitations": "Local HF cache only" if hfm.get("chat_generation_capable") else f"Non-generative task model ({hfm.get('task') or 'task'}) — not for chat completions.",
                        "capabilities": {
                            "streaming": True,
                            "tools": False,
                            "vision": False,
                            "context_window": 2048 if hfm.get("chat_generation_capable") else 512,
                        },
                    },
                })
        for em in onnx_models:
            mid = em["id"]
            if mid not in seen:
                seen.add(mid)
                data.append({
                    "id": mid,
                    "object": "model",
                    "created": 0,
                    "owned_by": "local-onnx",
                    "orquanta": {
                        "engines": ["onnxruntime"],
                        "licence": "local",
                        "commercial_ok": True,
                        "in_routing_table": True,
                        "is_real": True,
                        "is_local": True,
                        "provider_registered": True,
                        "provider": "local_onnx",
                        "task": "embeddings",
                        "dimensions": em.get("dimensions", 384),
                        "chat_generation_capable": False,
                        "model_type": "embedding",
                        "category": "embedding",
                        "requires_credentials": False,
                        "inference_available": True,
                        "connection_status": "available_local",
                        "limitations": "Embeddings only (/v1/embeddings) — does not serve /v1/chat/completions.",
                        "capabilities": {"embeddings": True, "dimensions": em.get("dimensions", 384)},
                    },
                })
    except Exception:
        pass

    use_real_inf = os.getenv("USE_REAL_INFERENCE", "false").lower() == "true"

    # 2. Gateway routed models (Groq/OpenAI/Anthropic/Gemini/OpenRouter/Ollama/Cloudflare/Bedrock/Ergo)
    for mid, route in MODEL_ROUTES.items():
        if mid in seen:
            continue
        seen.add(mid)
        prov = route.get("provider", "")
        is_local = prov == "ollama"
        env_key_map = {
            "groq": "GROQ_API_KEY",
            "openai": "OPENAI_API_KEY",
            "anthropic": "ANTHROPIC_API_KEY",
            "gemini": "GEMINI_API_KEY",
            "openrouter": "OPENROUTER_API_KEY",
            "cloudflare": "CLOUDFLARE_API_TOKEN",
        }
        has_key = False
        if prov == "bedrock":
            try:
                from ...inference.bedrock_adapter import _has_default_aws_chain
                has_key = _has_default_aws_chain()
            except Exception:
                has_key = False
        elif prov == "ergo_self_hosted":
            has_key = bool(os.getenv("AMAZON_ERGO_SELF_HOSTED_URL", "").strip())
        elif prov in env_key_map:
            has_key = bool(os.getenv(env_key_map[prov], "").strip())
        is_real_route = (is_local and ollama_info.get("model_count", 0) > 0) or (use_real_inf and has_key)
        if is_real_route:
            conn_status = "available_local" if is_local else "available_cloud"
            limitation = "Available for inference." if not is_local else "Local Ollama model ready."
        elif is_local:
            conn_status = "local_model_not_pulled"
            limitation = "Requires local Ollama daemon with model pulled (e.g. ollama pull ...)."
        elif has_key and not use_real_inf:
            conn_status = "credentials_configured_inference_disabled"
            limitation = "Provider credentials present, but USE_REAL_INFERENCE=false prevents external API calls."
        else:
            req_env = env_key_map.get(prov) or ("AWS_ACCESS_KEY_ID / IAM role" if prov == "bedrock" else "AMAZON_ERGO_SELF_HOSTED_URL")
            conn_status = "credentials_missing"
            limitation = f"Requires {req_env} (or tenant BYOK key) and USE_REAL_INFERENCE=true."
        data.append({
            "id": mid,
            "object": "model",
            "created": 0,
            "owned_by": prov or "orquanta",
            "orquanta": {
                "engines": [prov],
                "licence": "provider-hosted" if not is_local else "local",
                "commercial_ok": True,
                "in_routing_table": True,
                "is_real": is_real_route,
                "is_local": is_local,
                "provider_registered": validate_model_registration(mid),
                "provider": prov,
                "model_type": "chat",
                "category": "local" if is_local else "cloud_inference",
                "requires_credentials": not is_local,
                "inference_available": is_real_route,
                "connection_status": conn_status,
                "limitations": limitation,
                "capabilities": provider_models.get(mid, {}).get("capabilities", {}),
            },
        })

    # 3. Registry catalog models (deployment targets; not inference-routable unless routed/deployed)
    for m in models:
        if m.model_id in seen:
            continue
        seen.add(m.model_id)
        tags_l = {str(t).lower() for t in (m.tags or [])}
        is_embed = "embeddings" in tags_l or "embed" in m.model_id.lower()
        is_rerank = "rerank" in tags_l or "reranker" in m.model_id.lower()
        m_type = "embedding" if is_embed else ("reranking" if is_rerank else "chat")
        m_cat = "embedding" if is_embed else ("reranking" if is_rerank else "catalog_deployment_target")
        in_route = m.model_id in MODEL_ROUTES
        avail = use_real_inf and in_route
        data.append({
            "id": m.model_id,
            "object": "model",
            "created": 0,
            "owned_by": m.publisher,
            "orquanta": {
                "engines": m.supported_engines,
                "licence": m.licence,
                "commercial_ok": m.commercial_ok,
                "in_routing_table": in_route,
                "is_real": avail,
                "is_local": False,
                "provider_registered": validate_model_registration(m.model_id) if in_route else False,
                "provider": MODEL_ROUTES[m.model_id]["provider"] if in_route else None,
                "model_type": m_type,
                "category": m_cat,
                "requires_credentials": True,
                "inference_available": avail,
                "connection_status": "available_cloud" if avail else "catalog_only",
                "limitations": (
                    f"Registry catalog specification ({m.gpu_min or 'GPU deployment required'}); "
                    "not currently in active inference routing table — deploy to a GPU cluster or configure route."
                ),
                "capabilities": (
                    provider_models.get(m.model_id, {}).get("capabilities", {})
                    if m.model_id in provider_models else None
                ),
            },
        })

    summary = {
        "total": len(data),
        "use_real_inference": use_real_inf,
        "inference_available_count": sum(1 for item in data if item["orquanta"].get("inference_available")),
        "credentials_required_count": sum(1 for item in data if item["orquanta"].get("requires_credentials")),
        "categories": {
            "local": sum(1 for item in data if item["orquanta"].get("category") == "local"),
            "cloud_inference": sum(1 for item in data if item["orquanta"].get("category") == "cloud_inference"),
            "embedding": sum(1 for item in data if item["orquanta"].get("category") == "embedding"),
            "reranking": sum(1 for item in data if item["orquanta"].get("category") == "reranking"),
            "catalog_deployment_target": sum(1 for item in data if item["orquanta"].get("category") == "catalog_deployment_target"),
        },
    }
    return {"object": "list", "data": data, "summary": summary}


# ---------------------------------------------------------------------------
# POST /v1/embeddings — embedding endpoint (placeholder with mock)
# ---------------------------------------------------------------------------

@v1_router.post("/embeddings", summary="Text embeddings (OpenAI-compatible)")
async def create_embeddings(
    body: EmbeddingRequest,
    tenant: Dict[str, Any] = Depends(_get_inference_tenant),
):
    """
    Generate real text embeddings using local Ollama (when model starts with
    'ollama/') or fail honestly with HTTP 503 when no embedding runtime is available.
    """
    import httpx

    texts = [str(t) for t in (body.input if isinstance(body.input, list) else [body.input])]
    model_name = body.model.strip()

    if model_name in ("local-embed/all-MiniLM-L6-v2", "local-embed", "default") or model_name.startswith("local-embed/"):
        from ...inference.local_hf_adapter import discover_local_onnx_embeddings, generate_local_onnx_embeddings
        if not discover_local_onnx_embeddings():
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Local ONNX embedding model (all-MiniLM-L6-v2) is not cached on disk.",
            )
        try:
            vectors = await generate_local_onnx_embeddings(texts, timeout_s=30.0)
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=f"Local ONNX embedding inference failed: {exc}",
            )
        prompt_toks = sum(len(t.split()) for t in texts)
        return {
            "object": "list",
            "model": "local-embed/all-MiniLM-L6-v2",
            "data": [
                {
                    "object": "embedding",
                    "index": i,
                    "embedding": vec,
                    "is_mock": False,
                    "execution_mode": "local_onnx",
                }
                for i, vec in enumerate(vectors)
            ],
            "usage": {"prompt_tokens": prompt_toks, "total_tokens": prompt_toks},
        }

    if model_name.startswith("ollama/") or os.getenv("OLLAMA_EMBED_DEFAULT", ""):
        raw_model = model_name[len("ollama/"):] if model_name.startswith("ollama/") else model_name
        base_url = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434").rstrip("/")
        vectors: List[List[float]] = []
        try:
            async with httpx.AsyncClient(timeout=30.0) as client:
                for text in texts:
                    resp = await client.post(
                        f"{base_url}/api/embeddings",
                        json={"model": raw_model, "prompt": text},
                    )
                    if resp.status_code != 200:
                        raise HTTPException(
                            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                            detail=f"Ollama embeddings failed (HTTP {resp.status_code}): {resp.text[:200]}",
                        )
                    emb = resp.json().get("embedding")
                    if not isinstance(emb, list) or not emb:
                        raise HTTPException(
                            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                            detail=f"Ollama returned no embedding vector for model '{raw_model}'.",
                        )
                    vectors.append(emb)
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=f"Local Ollama embedding endpoint unreachable at {base_url}: {exc}",
            )

        prompt_toks = sum(len(t.split()) for t in texts)
        return {
            "object": "list",
            "model": body.model,
            "data": [
                {
                    "object": "embedding",
                    "index": i,
                    "embedding": vec,
                    "is_mock": False,
                    "execution_mode": "local_ollama",
                }
                for i, vec in enumerate(vectors)
            ],
            "usage": {"prompt_tokens": prompt_toks, "total_tokens": prompt_toks},
        }

    raise HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail=(
            f"No embedding model backend available for '{body.model}'. "
            "Start Ollama locally, pull an embedding model (`ollama pull nomic-embed-text`), "
            "and pass model='ollama/nomic-embed-text', or deploy an embedding server."
        ),
    )


# ---------------------------------------------------------------------------
# GET /api/v1/models — Model Hub listing
# ---------------------------------------------------------------------------

@hub_router.get("", summary="List OrQuanta model registry")
async def api_list_models(
    family: Optional[str] = Query(default=None),
    commercial_ok: Optional[bool] = Query(default=None),
    engine: Optional[str] = Query(default=None),
    search: Optional[str] = Query(default=None),
    current_user: Dict = Depends(get_current_user),
):
    models = list_models(
        family=family,
        licence_commercial_ok=commercial_ok,
        engine=engine,
        search=search,
    )
    return {
        "models": [m.to_dict() for m in models],
        "total": len(models),
        "source": "orquanta_registry",
    }


# ---------------------------------------------------------------------------
# GET /api/v1/models/search/hf — HF Hub search
# ---------------------------------------------------------------------------

@hub_router.get("/search/hf", summary="Search Hugging Face Hub")
async def api_search_hf(
    q: str = Query(..., min_length=1),
    limit: int = Query(default=20, ge=1, le=50),
    current_user: Dict = Depends(get_current_user),
):
    results = await search_hf_models(query=q, limit=limit)
    return {
        "query": q,
        "results": results,
        "total": len(results),
        "source": "huggingface_hub",
        "note": "Results include real HF metadata. Licence permissions marked unknown when not in OrQuanta licence database.",
    }


# ---------------------------------------------------------------------------
# GET /api/v1/models/fetch/hf — Fetch single HF model metadata
# ---------------------------------------------------------------------------

@hub_router.get("/fetch/hf", summary="Fetch HF model metadata by ID")
async def api_fetch_hf_model(
    hf_id: str = Query(...),
    current_user: Dict = Depends(get_current_user),
):
    metadata = await fetch_hf_metadata(hf_id)
    if not metadata:
        raise HTTPException(status_code=404, detail=f"Could not fetch metadata for '{hf_id}' from HF Hub.")

    metadata["licence_info"] = get_licence_info(metadata.get("licence", "other"))
    metadata["in_registry"] = hf_id in {m.hf_id for m in list_models()}
    return metadata


# ---------------------------------------------------------------------------
# POST /api/v1/models/check-compatibility — GPU compatibility check
# ---------------------------------------------------------------------------

@hub_router.post("/check-compatibility", summary="Check GPU compatibility for a model")
async def api_check_compatibility(
    body: CompatibilityRequest,
    current_user: Dict = Depends(get_current_user),
):
    model = get_model(body.model_id)
    vram_fp16 = model.vram_fp16_gb if model else None
    param_count = model.param_count if model else None

    result = check_compatibility(
        model_id=body.model_id,
        gpu_model=body.gpu_model,
        gpu_count=body.gpu_count,
        quantisation=body.quantisation,
        engine=body.engine,
        context_length=body.context_length,
        vram_fp16_gb=vram_fp16,
        param_count_str=param_count,
    )

    from dataclasses import asdict
    r = asdict(result)
    r["known_gpus"] = list(GPU_DB.keys())
    return r


# ---------------------------------------------------------------------------
# GET /api/v1/models/gpus — GPU database
# ---------------------------------------------------------------------------

@hub_router.get("/gpus", summary="List known GPU hardware specs")
async def api_list_gpus(current_user: Dict = Depends(get_current_user)):
    return {"gpus": GPU_DB, "total": len(GPU_DB)}


@hub_router.get("/local", summary="Discover locally available offline models (Ollama, local server, HF cache, ONNX)")
async def api_list_local_models(current_user: Dict = Depends(get_current_user)):
    """Discover genuinely available local models without downloading anything."""
    import asyncio
    from ...system.capabilities import (
        _probe_ollama,
        _probe_local_openai_server,
        _scan_local_hf_cache,
        get_system_capabilities,
    )
    from ...inference.local_hf_adapter import discover_local_onnx_embeddings, list_loaded_models

    ollama, local_openai, hf_cache, caps = await asyncio.gather(
        asyncio.to_thread(_probe_ollama, 0.5),
        asyncio.to_thread(_probe_local_openai_server, 0.5),
        asyncio.to_thread(_scan_local_hf_cache),
        asyncio.to_thread(get_system_capabilities),
    )
    onnx_embeds = discover_local_onnx_embeddings()
    return {
        "inference_status": caps["inference_status"],
        "inference_summary": caps["inference_summary"],
        "generative_llm_available": caps["generative_llm_available"],
        "local_embedding_available": caps["local_embedding_available"],
        "ollama": ollama,
        "local_openai": local_openai,
        "huggingface_cache": hf_cache,
        "onnx_embeddings": onnx_embeds,
        "loaded_models": list_loaded_models(),
        "available_inference_models": caps["local_inference"]["available_models"],
    }


class LocalModelActionRequest(BaseModel):
    model_id: str


@hub_router.post("/local/load", summary="Load a locally cached HuggingFace model into memory")
async def api_load_local_model(
    body: LocalModelActionRequest,
    current_user: Dict = Depends(get_current_user),
):
    from ...inference.local_hf_adapter import load_local_hf_model
    try:
        return await load_local_hf_model(body.model_id, timeout_s=60.0)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@hub_router.post("/local/unload", summary="Unload a local HuggingFace model from memory")
async def api_unload_local_model(
    body: LocalModelActionRequest,
    current_user: Dict = Depends(get_current_user),
):
    from ...inference.local_hf_adapter import unload_local_hf_model
    unloaded = unload_local_hf_model(body.model_id)
    return {"model_id": body.model_id, "unloaded": unloaded}


_ERGO_ORG_PREFS: Dict[str, Dict[str, Any]] = {}


class ErgoConfigRequest(BaseModel):
    deployment_mode: str = Field(default="bedrock", pattern="^(bedrock|self_hosted)$")
    bedrock_region: str = Field(default="us-east-1", min_length=2, max_length=40)
    bedrock_profile_id: str = Field(
        default="global.amazon.ergo-1.0",
        pattern="^(global\\.amazon\\.ergo-1\\.0|us\\.amazon\\.ergo-1\\.0)$",
    )
    self_hosted_endpoint: Optional[str] = Field(default=None, max_length=512)
    self_hosted_engine: str = Field(default="vllm", pattern="^(vllm|sglang)$")


@hub_router.get("/ergo/status", summary="Inspect Amazon Ergo 1.0 integration status & modes")
async def api_ergo_status(
    probe: bool = Query(default=False, description="Optionally run a control-plane health probe (no billable tokens)"),
    current_user: Dict = Depends(get_current_user),
):
    from ...inference.bedrock_adapter import (
        DEFAULT_BEDROCK_REGION,
        DEFAULT_ERGO_PROFILE_ID,
        BedrockAdapter,
        _has_default_aws_chain,
    )
    from ...inference.ergo_self_hosted_adapter import (
        ErgoSelfHostedAdapter,
        describe_self_hosted_requirements,
    )
    from ...inference.byok_manager import get_byok_manager

    org_id = current_user.get("org_id") or ""
    user_id = current_user.get("sub") or ""
    prefs = _ERGO_ORG_PREFS.get(org_id, {})

    bm = get_byok_manager()
    bedrock_byok = []
    self_hosted_byok = []
    if org_id and user_id:
        try:
            bedrock_byok = bm.list_credentials(organization_id=org_id, user_id=user_id, provider_id="bedrock", active_only=True)
            self_hosted_byok = bm.list_credentials(organization_id=org_id, user_id=user_id, provider_id="ergo_self_hosted", active_only=True)
        except Exception:
            pass

    bedrock_adapter = BedrockAdapter()
    self_hosted_adapter = ErgoSelfHostedAdapter()
    bedrock_probe = None
    self_hosted_probe = None
    if probe:
        bedrock_probe = await bedrock_adapter.health_check()
        self_hosted_probe = await self_hosted_adapter.health_check()

    model_record = get_model("amazon-ergo-1.0")
    use_real_inf = os.getenv("USE_REAL_INFERENCE", "false").lower() == "true"
    return {
        "model": model_record.to_dict() if model_record else None,
        "use_real_inference": use_real_inf,
        "active_preferences": {
            "deployment_mode": prefs.get("deployment_mode", "bedrock"),
            "bedrock_region": prefs.get("bedrock_region", DEFAULT_BEDROCK_REGION),
            "bedrock_profile_id": prefs.get("bedrock_profile_id", os.getenv("BEDROCK_ERGO_MODEL_ID", DEFAULT_ERGO_PROFILE_ID)),
            "self_hosted_engine": prefs.get("self_hosted_engine", "vllm"),
            "self_hosted_endpoint_configured": bool(prefs.get("self_hosted_endpoint") or os.getenv("AMAZON_ERGO_SELF_HOSTED_URL") or self_hosted_byok),
        },
        "bedrock": {
            "configured": _has_default_aws_chain() or bool(bedrock_byok),
            "credential_source": "byok" if bedrock_byok else ("aws_credential_chain" if _has_default_aws_chain() else "none"),
            "byok_count": len(bedrock_byok),
            "region": prefs.get("bedrock_region", DEFAULT_BEDROCK_REGION),
            "supported_profiles": ["global.amazon.ergo-1.0", "us.amazon.ergo-1.0"],
            "health": {"healthy": bedrock_probe.healthy, "latency_ms": bedrock_probe.latency_ms, "error": bedrock_probe.error} if bedrock_probe else None,
        },
        "self_hosted": {
            "configured": bool(os.getenv("AMAZON_ERGO_SELF_HOSTED_URL", "").strip() or self_hosted_byok),
            "byok_count": len(self_hosted_byok),
            "requirements": describe_self_hosted_requirements(),
            "health": {"healthy": self_hosted_probe.healthy, "latency_ms": self_hosted_probe.latency_ms, "error": self_hosted_probe.error} if self_hosted_probe else None,
        },
    }


@hub_router.post("/ergo/config", summary="Configure org-level Amazon Ergo 1.0 deployment mode & non-secret settings")
async def api_ergo_configure(
    body: ErgoConfigRequest,
    current_user: Dict = Depends(get_current_user),
):
    from ...inference.ergo_self_hosted_adapter import _validate_endpoint_url
    from ...inference.adapters import ProviderError

    org_id = current_user.get("org_id") or ""
    if not org_id:
        raise HTTPException(status_code=403, detail="Organisation context required.")

    cleaned_url = None
    if body.self_hosted_endpoint:
        try:
            cleaned_url = _validate_endpoint_url(body.self_hosted_endpoint)
        except ProviderError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    _ERGO_ORG_PREFS[org_id] = {
        "deployment_mode": body.deployment_mode,
        "bedrock_region": body.bedrock_region,
        "bedrock_profile_id": body.bedrock_profile_id,
        "self_hosted_endpoint": cleaned_url,
        "self_hosted_engine": body.self_hosted_engine,
        "updated_by": current_user.get("sub"),
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    return {"status": "saved", "config": _ERGO_ORG_PREFS[org_id]}


# ---------------------------------------------------------------------------
# GET /api/v1/models/{model_id:path} — Model detail (MUST stay last on hub_router)
# ---------------------------------------------------------------------------

@hub_router.get("/{model_id:path}", summary="Get model details")
async def api_get_model(
    model_id: str,
    current_user: Dict = Depends(get_current_user),
):
    model = get_model(model_id)
    if not model:
        raise HTTPException(status_code=404, detail=f"Model '{model_id}' not found in OrQuanta registry.")

    result = model.to_dict()
    result["gpu_recommendations"] = recommend_gpus_for_model(
        vram_fp16_gb=model.vram_fp16_gb or 0.0,
        quant="int8",
        engine="vllm",
    )[:5] if model.vram_fp16_gb else []

    return result


# ---------------------------------------------------------------------------
# POST /api/v1/deployments — One-click model deployment
# ---------------------------------------------------------------------------

def create_model_deployment(
    *,
    model_id: str,
    engine: str = "vllm",
    quantisation: str = "int8",
    gpu_model: str,
    gpu_count: int = 1,
    provider: str = "runpod",
    region: str = "us-east-1",
    max_model_len: Optional[int] = None,
    user_id: str,
    org_id: str = "default",
) -> Dict[str, Any]:
    """Shared validated deployment creator used by /api/v1/deployments and the deployment wizard."""
    model = get_model(model_id)
    if not model:
        raise HTTPException(status_code=404, detail=f"Model '{model_id}' not in registry.")

    if engine not in model.supported_engines:
        raise HTTPException(
            status_code=400,
            detail=f"Engine '{engine}' not supported by this model. Supported: {model.supported_engines}",
        )

    # Compatibility pre-check
    compat = check_compatibility(
        model_id=model_id,
        gpu_model=gpu_model,
        gpu_count=gpu_count,
        quantisation=quantisation,
        engine=engine,
        vram_fp16_gb=model.vram_fp16_gb,
        param_count_str=model.param_count,
    )
    if compat.status == "incompatible":
        raise HTTPException(
            status_code=400,
            detail={
                "error": "incompatible_hardware",
                "reasons": compat.reasons,
                "constraints": compat.constraints,
            },
        )

    # Licence check
    licence_info = get_licence_info(model.licence)
    if licence_info.get("commercial") is False:
        raise HTTPException(
            status_code=403,
            detail={
                "error": "licence_violation",
                "message": f"Model '{model_id}' has a non-commercial licence ({model.licence}). Commercial deployment is not permitted.",
                "licence": model.licence,
            },
        )

    deployment_id = str(uuid.uuid4())
    hourly_rate = 2.50 * gpu_count  # Estimated fallback; real pricing from provider

    # Per-tenant budget gate — evaluated BEFORE any provider resource is created.
    from ...inference.budget import BudgetExceeded, enforce_org_budget

    org_deployments = [
        d for d in _DEPLOYMENTS.values()
        if (getattr(d, "organization_id", "") or "") == org_id
    ]
    try:
        from ...execution.job_db import daily_incurred_spend_usd
        incurred = daily_incurred_spend_usd(org_id)
    except Exception:
        incurred = 0.0
    try:
        budget = enforce_org_budget(
            org_id, org_deployments, extra_hourly_usd=hourly_rate, incurred_usd=incurred
        )
    except BudgetExceeded as exc:
        raise HTTPException(
            status_code=402,
            detail={
                "error": "budget_exceeded",
                "message": "Projected daily spend exceeds the organization budget cap.",
                "projected_daily_cost_usd": round(exc.projected_usd, 4),
                "daily_cap_usd": round(exc.cap_usd, 4),
                "basis": "incurred_plus_projected_committed_burn",
            },
        )

    spec = build_deployment_spec(
        deployment_id=deployment_id,
        model_id=model_id,
        hf_id=model.hf_id,
        engine=engine,
        quantisation=quantisation,
        gpu_model=gpu_model,
        gpu_count=gpu_count,
        provider=provider,
        region=region,
        hourly_rate_usd=hourly_rate,
        max_model_len=max_model_len,
    )

    is_real = os.getenv("USE_REAL_PROVIDERS", "false").lower() == "true"
    deploy_job_id = None

    if is_real:
        try:
            from ...execution.durable_pipeline import submit_durable_job
            job = submit_durable_job(
                intent=f"deploy:{deployment_id}",
                gpu_type=gpu_model,
                gpu_count=gpu_count,
                user_id=user_id,
                organization_id=org_id,
                script=f"deploy:{deployment_id}",
                provider_preference=provider,
                tags={"deployment_spec": spec, "region": region},
                idempotency_key=f"deploy-{deployment_id}",
            )
            deploy_job_id = job.get("id")
        except Exception as e:
            logger.error("[deploy] Failed to submit durable job: %s", e)
            raise HTTPException(status_code=503, detail=f"Failed to submit deployment job: {e}")
    else:
        mock = mock_deploy_response(spec)
        spec.update(mock)

    record = DeploymentRecord(
        deployment_id=deployment_id,
        model_id=model_id,
        hf_id=model.hf_id,
        engine=engine,
        quantisation=quantisation,
        gpu_model=gpu_model,
        gpu_count=gpu_count,
        provider=provider,
        region=region,
        status="provisioning" if is_real else "mock",
        organization_id=org_id,
        hourly_rate_usd=hourly_rate,
        deploy_job_id=deploy_job_id,
        created_at=datetime.now(timezone.utc).isoformat(),
        is_real=is_real,
        instance_id=None if is_real else spec.get("instance_id"),
        inference_endpoint=spec.get("inference_endpoint") if not is_real else None,
    )
    _DEPLOYMENTS[deployment_id] = record
    try:
        deployment_store.ensure_table()
        deployment_store.save(record.to_dict())
    except Exception as exc:
        logger.warning("[deploy] persist deployment failed: %s", exc)

    response = record.to_dict()
    response["compatibility"] = {
        "status": compat.status,
        "constraints": compat.constraints,
        "warnings": compat.warnings,
    }
    response["estimated_hourly_cost_usd"] = hourly_rate
    if budget is not None:
        response["budget"] = budget

    if not is_real:
        response["mock_note"] = spec.get("note", "")

    return response


@deploy_router.post("", summary="Deploy an inference model", status_code=201)
async def api_deploy_model(
    body: DeploymentRequest,
    current_user: Dict = Depends(get_current_user),
):
    """
    Initiate a one-click model deployment.

    Workflow:
    1. Validate model and GPU compatibility.
    2. Build deployment spec.
    3. Submit durable Celery job.
    4. Return deployment record (status=provisioning).

    The deployment transitions to 'ready' only after the inference /health check passes.
    """
    return create_model_deployment(
        model_id=body.model_id,
        engine=body.engine,
        quantisation=body.quantisation,
        gpu_model=body.gpu_model,
        gpu_count=body.gpu_count,
        provider=body.provider,
        region=body.region,
        max_model_len=body.max_model_len,
        user_id=current_user.get("sub", ""),
        org_id=current_user.get("org_id") or current_user.get("sub", "default"),
    )


# ---------------------------------------------------------------------------
# GET /api/v1/deployments — List deployments
# ---------------------------------------------------------------------------

@deploy_router.get("", summary="List model deployments")
async def api_list_deployments(current_user: Dict = Depends(get_current_user)):
    org_id = current_user.get("org_id") or ""
    if not org_id:
        return {"deployments": [], "total": 0}
    try:
        for row in deployment_store.load_all(organization_id=org_id):
            did = row.get("deployment_id")
            if did and did not in _DEPLOYMENTS:
                _DEPLOYMENTS[did] = DeploymentRecord(**{
                    k: row[k] for k in DeploymentRecord.__dataclass_fields__ if k in row
                })
    except Exception:
        pass
    mine = [d for d in _DEPLOYMENTS.values() if (getattr(d, "organization_id", "") or "") == org_id]
    return {
        "deployments": [d.to_dict() for d in mine],
        "total": len(mine),
    }


# ---------------------------------------------------------------------------
# GET /api/v1/deployments/{id} — Get deployment
# ---------------------------------------------------------------------------

@deploy_router.get("/{deployment_id}", summary="Get deployment detail")
async def api_get_deployment(
    deployment_id: str,
    current_user: Dict = Depends(get_current_user),
):
    org_id = current_user.get("org_id") or ""
    d = _DEPLOYMENTS.get(deployment_id)
    if not d and org_id:
        try:
            row = deployment_store.get(deployment_id, organization_id=org_id)
            if row:
                d = DeploymentRecord(**{
                    k: row[k] for k in DeploymentRecord.__dataclass_fields__ if k in row
                })
                _DEPLOYMENTS[deployment_id] = d
        except Exception:
            d = None
    if not d or not org_id or (getattr(d, "organization_id", "") or "") != org_id:
        raise HTTPException(status_code=404, detail="Deployment not found.")
    return d.to_dict()


# ---------------------------------------------------------------------------
# DELETE /api/v1/deployments/{id} — Stop and clean up deployment
# ---------------------------------------------------------------------------

@deploy_router.delete("/{deployment_id}", summary="Stop a deployment and clean up resources")
async def api_delete_deployment(
    deployment_id: str,
    current_user: Dict = Depends(get_current_user),
):
    org_id = current_user.get("org_id") or ""
    d = _DEPLOYMENTS.get(deployment_id)
    if not d and org_id:
        try:
            row = deployment_store.get(deployment_id, organization_id=org_id)
            if row:
                d = DeploymentRecord(**{
                    k: row[k] for k in DeploymentRecord.__dataclass_fields__ if k in row
                })
                _DEPLOYMENTS[deployment_id] = d
        except Exception:
            d = None
    if not d or not org_id or (getattr(d, "organization_id", "") or "") != org_id:
        raise HTTPException(status_code=404, detail="Deployment not found.")

    if d.status in ("stopped", "failed"):
        return {"message": "Deployment already stopped.", "deployment_id": deployment_id}

    # Real deployments must terminate the backing GPU via the durable job
    # (which calls _safe_terminate on the provider instance). We never claim a
    # confirmed termination unless the cancel flow succeeded; otherwise we
    # report "pending" and leave the record in a non-terminal "stopping" state
    # so the reconciler can retry. Mock deployments have no provider resource.
    if getattr(d, "is_real", False) and getattr(d, "deploy_job_id", None):
        try:
            from ...execution.durable_pipeline import cancel_durable_job

            res = cancel_durable_job(
                d.deploy_job_id,
                user_id=current_user.get("sub"),
                organization_id=org_id,
            )
        except Exception as exc:
            logger.error("[deploy] cancel_durable_job raised for %s: %s", deployment_id, exc)
            res = {"error": f"cancel_exception: {exc}"}

        if res.get("error"):
            d.status = "stopping"
            try:
                deployment_store.set_status(
                    deployment_id, "stopping", failure_reason=f"cancel:{res.get('error')}"
                )
            except Exception as exc:
                logger.warning("[deploy] persist stopping failed: %s", exc)
            return {
                "message": "GPU termination requested but not confirmed; will retry.",
                "termination": "pending",
                "detail": res,
                "deployment_id": deployment_id,
            }

        d.status = "stopped"
        try:
            deployment_store.set_status(deployment_id, "stopped", failure_reason="stopped by user")
        except Exception as exc:
            logger.warning("[deploy] persist stop failed: %s", exc)
        verified = bool(res.get("termination_verified"))
        logger.info(
            "[deploy] Deployment %s stopped (verified=%s) by user=%s",
            deployment_id, verified, current_user.get("sub"),
        )
        return {
            "message": "Deployment stopped; GPU termination verified." if verified else "Deployment stopped; GPU termination requested.",
            "termination": "verified" if verified else "requested",
            "termination_detail": res.get("termination"),
            "deployment_id": deployment_id,
        }

    # Mock / no real provider job — nothing to terminate on the provider side.
    d.status = "stopped"
    try:
        deployment_store.set_status(deployment_id, "stopped", failure_reason="stopped by user")
    except Exception as exc:
        logger.warning("[deploy] persist stop failed: %s", exc)
    logger.info("[deploy] Deployment %s stopped by user=%s", deployment_id, current_user.get("sub"))

    return {"message": "Deployment stopped.", "termination": "not_applicable", "deployment_id": deployment_id}
