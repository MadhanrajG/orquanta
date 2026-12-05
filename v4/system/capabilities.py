"""
OrQuanta Offline-First System Capability Detection
==================================================

Probes actual local hardware, local inference engines (Ollama, OpenAI-compatible
servers, local HuggingFace cache, ChromaDB), remote provider credentials,
database connectivity, and Redis/Celery health using bounded non-blocking
timeouts so startup and API calls never hang offline.
"""
from __future__ import annotations

import importlib.util
import logging
import os
import shutil
import socket
import subprocess
import time
from typing import Any

import httpx

logger = logging.getLogger("orquanta.system.capabilities")

# 5 canonical inference availability states
INFERENCE_LOCAL_AVAILABLE = "local_inference_available"
INFERENCE_REMOTE_AVAILABLE = "remote_inference_available"
INFERENCE_CONFIGURED_UNREACHABLE = "configured_but_unreachable"
INFERENCE_NOT_CONFIGURED = "not_configured"
INFERENCE_UNAVAILABLE = "inference_unavailable"


_GPU_PROBE_CACHE: dict[str, Any] = {"ts": 0.0, "data": None}
_GPU_PROBE_TTL_S = float(os.getenv("CAPABILITIES_GPU_CACHE_TTL_S", "60"))


def _probe_local_gpu() -> dict[str, Any]:
    """Inspect local NVIDIA driver, PyTorch CUDA runtime, and CPU capabilities honestly.

    Never marks CUDA execution ready merely because `nvidia-smi` is present:
    PyTorch (`torch.cuda.is_available()`) must actually initialize CUDA.
    Cached for CAPABILITIES_GPU_CACHE_TTL_S (default 60s) so /health stays sub-second.
    """
    now = time.monotonic()
    cached = _GPU_PROBE_CACHE.get("data")
    if cached is not None and (now - float(_GPU_PROBE_CACHE.get("ts", 0.0))) < _GPU_PROBE_TTL_S:
        return cached
    has_torch = importlib.util.find_spec("torch") is not None
    has_transformers = importlib.util.find_spec("transformers") is not None
    has_chromadb = importlib.util.find_spec("chromadb") is not None

    torch_version: str | None = None
    torch_cuda_build: str | None = None
    cuda_execution_ready = False
    gpu_count = 0
    gpus: list[dict[str, Any]] = []

    if has_torch:
        try:
            import torch  # type: ignore
            torch_version = getattr(torch, "__version__", None)
            torch_cuda_build = getattr(getattr(torch, "version", None), "cuda", None)
            cuda_execution_ready = bool(torch.cuda.is_available())
            if cuda_execution_ready:
                gpu_count = int(torch.cuda.device_count())
                for idx in range(gpu_count):
                    props = torch.cuda.get_device_properties(idx)
                    gpus.append({
                        "index": idx,
                        "name": props.name,
                        "vram_gb": round(props.total_memory / (1024 ** 3), 2),
                    })
        except Exception as exc:
            logger.debug(f"[Capabilities] torch.cuda check failed: {exc}")

    driver_detected = False
    driver_gpus: list[dict[str, Any]] = []
    if shutil.which("nvidia-smi"):
        try:
            proc = subprocess.run(
                ["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
                capture_output=True,
                text=True,
                timeout=2.0,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                for idx, line in enumerate(proc.stdout.strip().splitlines()):
                    parts = [p.strip() for p in line.split(",")]
                    name = parts[0] if parts else f"GPU-{idx}"
                    vram_mb = float(parts[1]) if len(parts) > 1 and parts[1].replace(".", "").isdigit() else 0.0
                    driver_gpus.append({"index": idx, "name": name, "vram_gb": round(vram_mb / 1024.0, 2)})
                driver_detected = len(driver_gpus) > 0
        except Exception as exc:
            logger.debug(f"[Capabilities] nvidia-smi probe skipped: {exc}")

    result = {
        "cpu_cores": os.cpu_count() or 1,
        "nvidia_driver_detected": driver_detected,
        "driver_gpus": driver_gpus,
        "cuda_execution_ready": cuda_execution_ready,
        # Strict alias: cuda_available is True ONLY when CUDA tensors can execute
        "cuda_available": cuda_execution_ready,
        "gpu_count": gpu_count if cuda_execution_ready else 0,
        "gpus": gpus if cuda_execution_ready else [],
        "torch_version": torch_version,
        "torch_cuda_build": torch_cuda_build,
        "libraries": {
            "torch": has_torch,
            "transformers": has_transformers,
            "chromadb": has_chromadb,
        },
        "cpu_fallback_available": True,
    }
    _GPU_PROBE_CACHE["ts"] = time.monotonic()
    _GPU_PROBE_CACHE["data"] = result
    return result


def _scan_local_hf_cache() -> dict[str, Any]:
    """List locally cached HuggingFace model directories and inspect capabilities without network calls."""
    hf_home = os.getenv("HF_HOME") or os.path.join(os.path.expanduser("~"), ".cache", "huggingface")
    hub_dir = os.path.join(hf_home, "hub")
    details: list[dict[str, Any]] = []
    loaded_models: list[dict[str, Any]] = []
    try:
        from ..inference.local_hf_adapter import discover_local_hf_models, list_loaded_models
        details = discover_local_hf_models()
        loaded_models = list_loaded_models()
    except Exception:
        pass

    cached_models: list[str] = [d["repo_id"] for d in details]
    if not cached_models and os.path.isdir(hub_dir):
        try:
            for entry in sorted(os.listdir(hub_dir)):
                if entry.startswith("models--"):
                    model_name = entry[len("models--"):].replace("--", "/", 1)
                    cached_models.append(model_name)
        except OSError:
            pass
    return {
        "cache_dir": hub_dir,
        "exists": os.path.isdir(hub_dir),
        "cached_models": cached_models[:50],
        "count": len(cached_models),
        "details": details[:50],
        "loaded_models": loaded_models,
    }


def _probe_ollama(timeout_s: float = 1.5) -> dict[str, Any]:
    """Probe local Ollama daemon at OLLAMA_BASE_URL."""
    base_url = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434").rstrip("/")
    t0 = time.monotonic()
    try:
        with httpx.Client(timeout=timeout_s) as client:
            resp = client.get(f"{base_url}/api/tags")
            latency_ms = round((time.monotonic() - t0) * 1000, 1)
            if resp.status_code == 200:
                payload = resp.json()
                models = [
                    {
                        "id": f"ollama/{m['name']}" if not str(m.get("name", "")).startswith("ollama/") else m["name"],
                        "name": m.get("name", ""),
                        "size_bytes": m.get("size"),
                        "modified_at": m.get("modified_at"),
                    }
                    for m in payload.get("models", [])
                    if m.get("name")
                ]
                return {
                    "base_url": base_url,
                    "reachable": True,
                    "models": models,
                    "model_count": len(models),
                    "latency_ms": latency_ms,
                    "status": "available" if models else "reachable_no_models",
                }
            return {
                "base_url": base_url,
                "reachable": True,
                "models": [],
                "model_count": 0,
                "latency_ms": latency_ms,
                "status": f"http_{resp.status_code}",
            }
    except Exception as exc:
        return {
            "base_url": base_url,
            "reachable": False,
            "models": [],
            "model_count": 0,
            "latency_ms": None,
            "status": "unreachable",
            "error": type(exc).__name__,
        }


def _probe_local_openai_server(timeout_s: float = 1.5) -> dict[str, Any]:
    """Probe optional LOCAL_LLM_BASE_URL OpenAI-compatible inference server (vLLM/LM Studio/llama.cpp)."""
    base_url = os.getenv("LOCAL_LLM_BASE_URL", "").strip().rstrip("/")
    if not base_url:
        return {"configured": False, "reachable": False, "models": [], "status": "not_configured"}

    try:
        with httpx.Client(timeout=timeout_s) as client:
            resp = client.get(f"{base_url}/v1/models")
            if resp.status_code == 200:
                data = resp.json().get("data", [])
                models = [m.get("id") for m in data if isinstance(m, dict) and m.get("id")]
                return {
                    "configured": True,
                    "base_url": base_url,
                    "reachable": True,
                    "models": models,
                    "status": "available" if models else "reachable_no_models",
                }
            return {
                "configured": True,
                "base_url": base_url,
                "reachable": True,
                "models": [],
                "status": f"http_{resp.status_code}",
            }
    except Exception as exc:
        return {
            "configured": True,
            "base_url": base_url,
            "reachable": False,
            "models": [],
            "status": "configured_but_unreachable",
            "error": type(exc).__name__,
        }


def probe_dependencies_fast() -> dict[str, Any]:
    """Check DB, Redis, and Celery status with tight timeouts."""
    # Database check
    db_ok = False
    db_backend = "unknown"
    db_error = None
    try:
        from ..api.middleware.auth import _get_db, _USE_PG
        db_backend = "postgresql" if _USE_PG else "sqlite"
        conn = _get_db()
        try:
            if _USE_PG:
                cur = conn.cursor()
                cur.execute("SELECT 1")
                cur.fetchone()
                cur.close()
            else:
                conn.execute("SELECT 1").fetchone()
            db_ok = True
        finally:
            conn.close()
    except Exception as exc:
        db_error = str(exc)[:160]

    # Redis TCP check (0.4s max)
    redis_url = os.getenv("REDIS_URL", "redis://localhost:6379")
    redis_ok = False
    redis_detail = "not_configured"
    if redis_url:
        try:
            from urllib.parse import urlparse
            parsed = urlparse(redis_url)
            host = parsed.hostname or "localhost"
            port = parsed.port or 6379
            with socket.create_connection((host, port), timeout=0.4):
                redis_ok = True
                redis_detail = f"reachable ({host}:{port})"
        except Exception:
            redis_ok = False
            redis_detail = f"unreachable ({redis_url})"

    # Celery status (requires Redis/broker in this architecture)
    celery_status = "available" if (redis_ok and importlib.util.find_spec("celery") is not None) else (
        "degraded_no_broker" if importlib.util.find_spec("celery") is not None else "not_installed"
    )

    return {
        "database": {"healthy": db_ok, "backend": db_backend, "error": db_error},
        "redis": {"healthy": redis_ok, "detail": redis_detail},
        "celery": {"healthy": redis_ok, "status": celery_status},
    }


def _classify_remote_llm_providers() -> dict[str, dict[str, Any]]:
    """Inspect configured remote inference API keys without sending paid calls."""
    env_map = {
        "groq": "GROQ_API_KEY",
        "openai": "OPENAI_API_KEY",
        "anthropic": "ANTHROPIC_API_KEY",
        "gemini": "GEMINI_API_KEY",
        "openrouter": "OPENROUTER_API_KEY",
        "cloudflare": "CLOUDFLARE_API_TOKEN",
    }
    use_real_inf = os.getenv("USE_REAL_INFERENCE", "false").lower() == "true"
    out: dict[str, dict[str, Any]] = {}
    for name, env_var in env_map.items():
        has_key = bool(os.getenv(env_var, "").strip())
        if not has_key:
            out[name] = {"configured": False, "status": INFERENCE_NOT_CONFIGURED, "env_var": env_var}
        elif not use_real_inf:
            out[name] = {
                "configured": True,
                "status": "configured_disabled_by_flag",
                "env_var": env_var,
                "note": "API key set, but USE_REAL_INFERENCE=false prevents remote calls.",
            }
        else:
            out[name] = {"configured": True, "status": "configured", "env_var": env_var}

    try:
        from ..inference.bedrock_adapter import _has_default_aws_chain
        has_aws = _has_default_aws_chain()
    except Exception:
        has_aws = False
    if not has_aws:
        out["bedrock"] = {"configured": False, "status": INFERENCE_NOT_CONFIGURED, "env_var": "AWS_ACCESS_KEY_ID / IAM_ROLE"}
    elif not use_real_inf:
        out["bedrock"] = {
            "configured": True,
            "status": "configured_disabled_by_flag",
            "env_var": "AWS_ACCESS_KEY_ID / IAM_ROLE",
            "note": "AWS credentials detected, but USE_REAL_INFERENCE=false prevents Bedrock calls.",
        }
    else:
        out["bedrock"] = {"configured": True, "status": "configured", "env_var": "AWS_ACCESS_KEY_ID / IAM_ROLE"}

    ergo_url = bool(os.getenv("AMAZON_ERGO_SELF_HOSTED_URL", "").strip())
    if not ergo_url:
        out["ergo_self_hosted"] = {"configured": False, "status": INFERENCE_NOT_CONFIGURED, "env_var": "AMAZON_ERGO_SELF_HOSTED_URL"}
    elif not use_real_inf:
        out["ergo_self_hosted"] = {
            "configured": True,
            "status": "configured_disabled_by_flag",
            "env_var": "AMAZON_ERGO_SELF_HOSTED_URL",
            "note": "Self-hosted endpoint configured, but USE_REAL_INFERENCE=false prevents remote calls.",
        }
    else:
        out["ergo_self_hosted"] = {"configured": True, "status": "configured", "env_var": "AMAZON_ERGO_SELF_HOSTED_URL"}
    return out


def _classify_gpu_providers() -> dict[str, dict[str, Any]]:
    """Inspect GPU cloud providers & local hardware status honestly."""
    use_real = os.getenv("USE_REAL_PROVIDERS", "false").lower() == "true"
    provider_envs = {
        "runpod": "RUNPOD_API_KEY",
        "lambda": "LAMBDA_LABS_API_KEY",
        "coreweave": "COREWEAVE_API_KEY",
        "aws": "AWS_ACCESS_KEY_ID",
        "gcp": "GOOGLE_APPLICATION_CREDENTIALS",
        "azure": "AZURE_SUBSCRIPTION_ID",
    }
    res: dict[str, dict[str, Any]] = {}
    for name, env_var in provider_envs.items():
        configured = bool(os.getenv(env_var, "").strip())
        res[name] = {
            "configured": configured,
            "real_execution_enabled": use_real and configured,
            "status": (
                "configured_and_enabled" if (use_real and configured)
                else "configured_but_mock_mode" if configured
                else INFERENCE_NOT_CONFIGURED
            ),
        }
    return res


def get_system_capabilities(probe_network_llm: bool = False) -> dict[str, Any]:
    """
    Build the authoritative system capability report for OrQuanta 2.0.

    Returns explicit status across:
    - Inference availability (5-state classification)
    - Local hardware (CUDA GPUs, CPU, installed ML packages, HF cache)
    - Local inference engines (Ollama, LOCAL_LLM_BASE_URL)
    - Remote inference providers
    - GPU cloud providers
    - Core infrastructure dependencies (DB, Redis, Celery)
    """
    hardware = _probe_local_gpu()
    hf_cache = _scan_local_hf_cache()
    ollama = _probe_ollama(timeout_s=1.5)
    local_openai = _probe_local_openai_server(timeout_s=1.5)
    remote_llms = _classify_remote_llm_providers()
    gpu_providers = _classify_gpu_providers()
    deps = probe_dependencies_fast()

    local_onnx_embeddings: list[dict[str, Any]] = []
    try:
        from ..inference.local_hf_adapter import discover_local_onnx_embeddings
        local_onnx_embeddings = discover_local_onnx_embeddings()
    except Exception:
        pass

    local_hf_details = hf_cache.get("details") or []
    local_hf_generative = [m for m in local_hf_details if m.get("chat_generation_capable") and m.get("weights_present")]

    local_models = list(ollama.get("models", []))
    for m in local_openai.get("models", []):
        local_models.append({"id": f"local/{m}", "name": m, "source": "local_openai", "task": "text-generation", "chat_generation_capable": True})
    for m in local_hf_details:
        local_models.append({
            "id": m["id"],
            "name": m["repo_id"],
            "source": "local_hf_cache",
            "task": m.get("task"),
            "chat_generation_capable": bool(m.get("chat_generation_capable")),
            "loaded": bool(m.get("loaded")),
            "device": m.get("device"),
            "size_bytes": m.get("size_bytes"),
        })
    for em in local_onnx_embeddings:
        local_models.append({
            "id": em["id"],
            "name": em["name"],
            "source": "local_onnx",
            "task": "embeddings",
            "dimensions": em.get("dimensions", 384),
            "chat_generation_capable": False,
        })

    has_local_generative = bool(
        ollama.get("model_count", 0) > 0
        or len(local_openai.get("models", [])) > 0
        or len(local_hf_generative) > 0
    )
    has_local_task_or_embed = bool(local_hf_details or local_onnx_embeddings)
    use_real_inf = os.getenv("USE_REAL_INFERENCE", "false").lower() == "true"
    has_remote_key = any(v["configured"] for v in remote_llms.values())
    remote_active = use_real_inf and has_remote_key

    any_local_configured_unreachable = (
        local_openai.get("configured") and not local_openai.get("reachable")
    )

    if has_local_generative:
        inference_state = INFERENCE_LOCAL_AVAILABLE
        inference_summary = (
            f"Local generative inference available ({len(local_models)} local model(s) ready without internet)."
        )
    elif remote_active:
        inference_state = INFERENCE_REMOTE_AVAILABLE
        inference_summary = "Remote LLM inference providers configured and enabled."
    elif any_local_configured_unreachable:
        inference_state = INFERENCE_CONFIGURED_UNREACHABLE
        inference_summary = "Local OpenAI-compatible server configured via LOCAL_LLM_BASE_URL but unreachable."
    elif has_remote_key and not use_real_inf:
        inference_state = INFERENCE_UNAVAILABLE
        inference_summary = (
            "Remote keys configured, but USE_REAL_INFERENCE=false and no local Ollama/CausalLM chat model is running. "
            "Install a local Ollama model (e.g., `ollama pull llama3.1:8b`) or set USE_REAL_INFERENCE=true."
        )
    elif not has_remote_key:
        inference_state = INFERENCE_NOT_CONFIGURED if not ollama.get("reachable") else INFERENCE_UNAVAILABLE
        extra_local = (
            f" ({len(local_hf_details)} local HF task model(s) and {len(local_onnx_embeddings)} local ONNX embedding model(s) available offline)."
            if has_local_task_or_embed else ""
        )
        inference_summary = (
            "No local generative chat LLM (Ollama/CausalLM) or remote LLM API keys configured"
            f"{extra_local}. Pull a chat model with `ollama pull llama3.1:8b` when online, or use local hf/ or local-embed/ models."
        )
    else:
        inference_state = INFERENCE_UNAVAILABLE
        inference_summary = "No active inference backend available."

    if ollama.get("reachable") and ollama.get("model_count", 0) == 0 and not local_hf_generative:
        inference_state = INFERENCE_UNAVAILABLE
        inference_summary = (
            "Ollama daemon is reachable, but 0 models are pulled locally. "
            "Run `ollama pull llama3.1:8b` when online to enable offline LLM reasoning."
        )

    offline_mode_features = {
        "auth_jwt_rbac": deps["database"]["healthy"],
        "projects_conversations": deps["database"]["healthy"],
        "rag_chunking_and_search": deps["database"]["healthy"],
        "deterministic_scheduling": True,
        "deterministic_cost_forecast": True,
        "policy_and_governance": True,
        "audit_trail": True,
        "local_gpu_execution": hardware["cuda_available"],
        "local_cpu_execution": hardware["cpu_fallback_available"],
        "local_llm_inference": has_local_generative,
        "local_hf_task_models": bool(local_hf_details),
        "local_onnx_embeddings": bool(local_onnx_embeddings),
        "cloud_gpu_provisioning": any(v["real_execution_enabled"] for v in gpu_providers.values()),
        "stripe_billing": bool(os.getenv("STRIPE_SECRET_KEY", "").strip()),
        "distributed_celery_queue": deps["celery"]["healthy"],
    }

    missing_prerequisites: list[str] = []
    if not has_local_generative:
        missing_prerequisites.append(
            "No local generative chat LLM available (install/start Ollama and pull a model, e.g. `ollama pull llama3.1:8b`, or set LOCAL_LLM_BASE_URL)."
        )
    if not hardware["cuda_execution_ready"]:
        if hardware.get("nvidia_driver_detected"):
            missing_prerequisites.append(
                f"NVIDIA driver detected via nvidia-smi, but PyTorch is {hardware.get('torch_version') or 'missing CUDA'} "
                "(cuda_execution_ready=false). Install a CUDA-enabled PyTorch wheel to run local GPU workloads."
            )
        else:
            missing_prerequisites.append(
                "No local CUDA GPU runtime detected; local CPU execution works, while GPU workloads require CUDA hardware or cloud provider keys."
            )
    if not deps["redis"]["healthy"]:
        missing_prerequisites.append(
            "Redis unavailable — running in single-process mode without distributed Celery task queue or cross-worker token blacklist."
        )
    if not os.getenv("STRIPE_SECRET_KEY", "").strip():
        missing_prerequisites.append("STRIPE_SECRET_KEY unset — checkout/billing portal disabled (usage ledger still works).")

    return {
        "inference_status": inference_state,
        "inference_summary": inference_summary,
        "generative_llm_available": bool(has_local_generative or remote_active),
        "local_embedding_available": bool(local_onnx_embeddings or ollama.get("model_count", 0) > 0),
        "local_task_models_available": bool(local_hf_details),
        "offline_ready": bool(deps["database"]["healthy"]),
        "local_hardware": hardware,
        "local_hf_cache": hf_cache,
        "local_inference": {
            "ollama": ollama,
            "local_openai": local_openai,
            "local_hf_models": local_hf_details,
            "local_onnx_embeddings": local_onnx_embeddings,
            "available_models": local_models,
        },
        "remote_inference": remote_llms,
        "gpu_providers": gpu_providers,
        "dependencies": deps,
        "offline_capabilities": offline_mode_features,
        "missing_prerequisites": missing_prerequisites,
        "flags": {
            "USE_REAL_INFERENCE": use_real_inf,
            "USE_REAL_PROVIDERS": os.getenv("USE_REAL_PROVIDERS", "false").lower() == "true",
            "DEMO_MODE": os.getenv("DEMO_MODE", "false").lower() == "true",
        },
    }
