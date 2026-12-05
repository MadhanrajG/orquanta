"""
OrQuanta Local HuggingFace & ONNX Offline Inference Adapter
============================================================

Zero-network, offline-strict inference & embedding runtime for models already
cached on disk:
  1. Cached Hugging Face Hub snapshots (~/.cache/huggingface/hub/models--*)
     - Supports text-generation (CausalLM), text2text-generation (Seq2SeqLM),
       text-classification (SequenceClassification), and feature-extraction.
     - Explicit model loading / unloading with CUDA vs CPU detection.
  2. Cached Chroma ONNX MiniLM-L6-v2 embedding model
     (~/.cache/chroma/onnx_models/all-MiniLM-L6-v2/onnx/model.onnx).

Never downloads models automatically. Always sets local_files_only=True.
"""
from __future__ import annotations

import asyncio
import gc
import json
import logging
import os
import threading
import time
from datetime import datetime, timezone
from typing import Any

logger = logging.getLogger("orquanta.inference.local_hf")

_MODEL_LOCK = threading.Lock()
_LOADED_MODELS: dict[str, dict[str, Any]] = {}
_ONNX_EF: Any = None


def _hf_hub_dir() -> str:
    hf_home = os.getenv("HF_HOME") or os.path.join(os.path.expanduser("~"), ".cache", "huggingface")
    return os.path.join(hf_home, "hub")


def _chroma_onnx_dir() -> str:
    base = os.getenv("CHROMA_ONNX_CACHE_DIR") or os.path.join(
        os.path.expanduser("~"), ".cache", "chroma", "onnx_models", "all-MiniLM-L6-v2", "onnx"
    )
    return base


def _classify_hf_config(config_data: dict[str, Any]) -> tuple[str, bool]:
    """Return (task, chat_generation_capable) from config.json architectures."""
    archs = [str(a) for a in (config_data.get("architectures") or [])]
    arch_str = " ".join(archs)
    if any(k in arch_str for k in ("CausalLM", "LMHeadModel", "ForConditionalGeneration")):
        return "text-generation", True
    if "Seq2SeqLM" in arch_str:
        return "text2text-generation", True
    if "SequenceClassification" in arch_str:
        return "text-classification", False
    if "QuestionAnswering" in arch_str:
        return "question-answering", False
    return "feature-extraction", False


def _resolve_snapshot_dir(repo_dir: str) -> str | None:
    """Resolve the active local snapshot directory inside a HF models--* folder."""
    snaps_root = os.path.join(repo_dir, "snapshots")
    if not os.path.isdir(snaps_root):
        return None
    ref_main = os.path.join(repo_dir, "refs", "main")
    if os.path.isfile(ref_main):
        try:
            rev = open(ref_main, encoding="utf-8").read().strip()
            cand = os.path.join(snaps_root, rev)
            if os.path.isdir(cand):
                return cand
        except OSError:
            pass
    try:
        entries = [
            os.path.join(snaps_root, d)
            for d in os.listdir(snaps_root)
            if os.path.isdir(os.path.join(snaps_root, d))
        ]
        return entries[0] if entries else None
    except OSError:
        return None


def discover_local_hf_models() -> list[dict[str, Any]]:
    """Discover cached HuggingFace models and inspect their real capabilities offline."""
    hub_dir = _hf_hub_dir()
    if not os.path.isdir(hub_dir):
        return []

    found: list[dict[str, Any]] = []
    try:
        entries = sorted(os.listdir(hub_dir))
    except OSError:
        return []

    for entry in entries:
        if not entry.startswith("models--"):
            continue
        repo_id = entry[len("models--"):].replace("--", "/", 1)
        repo_dir = os.path.join(hub_dir, entry)
        snap = _resolve_snapshot_dir(repo_dir)
        if not snap:
            continue

        cfg_path = os.path.join(snap, "config.json")
        config_data: dict[str, Any] = {}
        if os.path.isfile(cfg_path):
            try:
                config_data = json.load(open(cfg_path, encoding="utf-8"))
            except Exception:
                config_data = {}

        task, chat_ok = _classify_hf_config(config_data)
        try:
            files = os.listdir(snap)
        except OSError:
            files = []
        weights_present = any(
            f.endswith(".safetensors") or f == "pytorch_model.bin" or f.startswith("pytorch_model-")
            for f in files
        )
        size_bytes = 0
        for f in files:
            fp = os.path.join(snap, f)
            if os.path.isfile(fp):
                try:
                    size_bytes += os.path.getsize(fp)
                except OSError:
                    pass

        loaded_info = _LOADED_MODELS.get(repo_id)
        found.append({
            "id": f"hf/{repo_id}",
            "repo_id": repo_id,
            "snapshot_dir": snap,
            "task": task,
            "chat_generation_capable": chat_ok,
            "architectures": config_data.get("architectures") or [],
            "model_type": config_data.get("model_type"),
            "weights_present": weights_present,
            "size_bytes": size_bytes,
            "loaded": loaded_info is not None,
            "device": loaded_info["device"] if loaded_info else None,
            "source": "local_hf_cache",
            "offline_ready": weights_present,
        })
    return found


def discover_local_onnx_embeddings() -> list[dict[str, Any]]:
    """Report locally cached ONNX MiniLM-L6-v2 embeddings ONLY when files already exist on disk."""
    onnx_dir = _chroma_onnx_dir()
    model_file = os.path.join(onnx_dir, "model.onnx")
    tok_file = os.path.join(onnx_dir, "tokenizer.json")
    if os.path.isfile(model_file) and os.path.isfile(tok_file):
        try:
            size_bytes = os.path.getsize(model_file)
        except OSError:
            size_bytes = 0
        return [{
            "id": "local-embed/all-MiniLM-L6-v2",
            "name": "all-MiniLM-L6-v2",
            "provider": "local_onnx",
            "task": "embeddings",
            "dimensions": 384,
            "size_bytes": size_bytes,
            "model_path": onnx_dir,
            "is_local": True,
            "offline_ready": True,
        }]
    return []


def list_loaded_models() -> list[dict[str, Any]]:
    """Return metadata for local HF models currently resident in memory."""
    with _MODEL_LOCK:
        return [
            {
                "id": f"hf/{repo_id}",
                "repo_id": repo_id,
                "task": info["task"],
                "chat_generation_capable": info["chat_generation_capable"],
                "device": info["device"],
                "loaded_at": info["loaded_at"],
                "load_ms": info["load_ms"],
            }
            for repo_id, info in _LOADED_MODELS.items()
        ]


def _normalize_repo_id(model_id: str) -> str:
    return model_id[3:] if model_id.startswith("hf/") else model_id


def _load_sync(model_id: str) -> dict[str, Any]:
    repo_id = _normalize_repo_id(model_id)
    with _MODEL_LOCK:
        if repo_id in _LOADED_MODELS:
            return _LOADED_MODELS[repo_id]

        discovered = {m["repo_id"]: m for m in discover_local_hf_models()}
        meta = discovered.get(repo_id)
        if not meta or not meta["weights_present"]:
            raise RuntimeError(
                f"Local HuggingFace model '{repo_id}' is not completely cached in {_hf_hub_dir()}."
            )

        snap = meta["snapshot_dir"]
        task = meta["task"]
        chat_ok = meta["chat_generation_capable"]

        try:
            import torch  # type: ignore
            from transformers import (  # type: ignore
                AutoModel,
                AutoModelForCausalLM,
                AutoModelForSeq2SeqLM,
                AutoModelForSequenceClassification,
                AutoTokenizer,
            )
        except ImportError as exc:
            raise RuntimeError(f"transformers/torch dependency missing for local HF inference: {exc}") from exc

        t0 = time.perf_counter()
        device = "cuda" if torch.cuda.is_available() else "cpu"
        tokenizer = AutoTokenizer.from_pretrained(snap, local_files_only=True)
        if task == "text-generation":
            model = AutoModelForCausalLM.from_pretrained(snap, local_files_only=True)
        elif task == "text2text-generation":
            model = AutoModelForSeq2SeqLM.from_pretrained(snap, local_files_only=True)
        elif task == "text-classification":
            model = AutoModelForSequenceClassification.from_pretrained(snap, local_files_only=True)
        else:
            model = AutoModel.from_pretrained(snap, local_files_only=True)

        model = model.to(device)
        model.eval()
        load_ms = round((time.perf_counter() - t0) * 1000, 1)

        entry = {
            "repo_id": repo_id,
            "snapshot_dir": snap,
            "task": task,
            "chat_generation_capable": chat_ok,
            "device": device,
            "tokenizer": tokenizer,
            "model": model,
            "load_ms": load_ms,
            "loaded_at": datetime.now(timezone.utc).isoformat(),
        }
        _LOADED_MODELS[repo_id] = entry
        logger.info("[local_hf] Loaded '%s' (%s) on %s in %.1fms", repo_id, task, device, load_ms)
        return entry


async def load_local_hf_model(model_id: str, timeout_s: float = 60.0) -> dict[str, Any]:
    """Load a locally cached HuggingFace model into memory without network access."""
    entry = await asyncio.wait_for(asyncio.to_thread(_load_sync, model_id), timeout=timeout_s)
    return {
        "id": f"hf/{entry['repo_id']}",
        "repo_id": entry["repo_id"],
        "task": entry["task"],
        "chat_generation_capable": entry["chat_generation_capable"],
        "device": entry["device"],
        "loaded_at": entry["loaded_at"],
        "load_ms": entry["load_ms"],
        "loaded": True,
    }


def unload_local_hf_model(model_id: str) -> bool:
    """Unload a locally loaded HuggingFace model from memory."""
    repo_id = _normalize_repo_id(model_id)
    with _MODEL_LOCK:
        existed = _LOADED_MODELS.pop(repo_id, None) is not None
    if existed:
        gc.collect()
        try:
            import torch  # type: ignore
            if torch.cuda.is_available():
                torch.cuda.empty_cache()
        except Exception:
            pass
        logger.info("[local_hf] Unloaded '%s'", repo_id)
    return existed


def _build_chat_prompt(tokenizer: Any, messages: list[dict[str, str]]) -> str:
    """Format chat messages cleanly using tokenizer.chat_template when available."""
    if getattr(tokenizer, "chat_template", None):
        try:
            rendered = tokenizer.apply_chat_template(
                messages, tokenize=False, add_generation_prompt=True
            )
            if isinstance(rendered, str) and rendered.strip():
                return rendered
        except Exception:
            pass
    return "\n".join(f"{m.get('role', 'user')}: {m.get('content', '')}" for m in messages) + "\nassistant:"


def _infer_sync(
    model_id: str,
    messages: list[dict[str, str]],
    max_tokens: int,
    temperature: float,
    cancel_event: threading.Event | None = None,
) -> dict[str, Any]:
    import torch  # type: ignore

    entry = _load_sync(model_id)
    tokenizer = entry["tokenizer"]
    model = entry["model"]
    task = entry["task"]
    device = entry["device"]
    repo_id = entry["repo_id"]

    t0 = time.perf_counter()
    prompt_text = next(
        (m.get("content", "") for m in reversed(messages) if m.get("role") == "user"),
        "",
    ) or "\n".join(m.get("content", "") for m in messages)

    if task in ("text-generation", "text2text-generation"):
        rendered = _build_chat_prompt(tokenizer, messages)
        inputs = tokenizer(rendered, return_tensors="pt", truncation=True, max_length=2048).to(device)
        prompt_tokens = int(inputs["input_ids"].shape[-1])
        pad_id = getattr(tokenizer, "pad_token_id", None)
        if pad_id is None:
            pad_id = getattr(tokenizer, "eos_token_id", None)
        gen_kwargs: dict[str, Any] = {
            "max_new_tokens": max(1, min(int(max_tokens), 1024)),
            "do_sample": temperature > 0.05,
        }
        if pad_id is not None:
            gen_kwargs["pad_token_id"] = pad_id
        if temperature > 0.05:
            gen_kwargs["temperature"] = float(temperature)
        if cancel_event is not None:
            from transformers import StoppingCriteria, StoppingCriteriaList  # type: ignore

            class _CancelCriteria(StoppingCriteria):
                def __call__(self, input_ids, scores, **kwargs) -> bool:
                    return cancel_event.is_set()

            gen_kwargs["stopping_criteria"] = StoppingCriteriaList([_CancelCriteria()])
        with torch.no_grad():
            out_ids = model.generate(**inputs, **gen_kwargs)
        if task == "text-generation":
            new_ids = out_ids[0][prompt_tokens:]
        else:
            new_ids = out_ids[0]
        completion_tokens = int(new_ids.shape[-1])
        content = tokenizer.decode(new_ids, skip_special_tokens=True).strip()
        extra_meta = {"task": task, "chat_generation_capable": True}
    elif task == "text-classification":
        inputs = tokenizer(prompt_text, return_tensors="pt", truncation=True, max_length=512).to(device)
        prompt_tokens = int(inputs["input_ids"].shape[-1])
        with torch.no_grad():
            outputs = model(**inputs)
        probs = torch.softmax(outputs.logits, dim=-1)[0].tolist()
        id2label = getattr(model.config, "id2label", None) or {i: str(i) for i in range(len(probs))}
        scores = {str(id2label.get(i, id2label.get(str(i), i))): round(float(p), 4) for i, p in enumerate(probs)}
        best_label, best_score = max(scores.items(), key=lambda kv: kv[1])
        payload = {
            "task": "text-classification",
            "model": repo_id,
            "device": device,
            "chat_generation_capable": False,
            "classification_notice": "This local HuggingFace model is a sequence classifier, not an autoregressive chat generator.",
            "label": best_label,
            "confidence": best_score,
            "scores": scores,
        }
        content = json.dumps(payload, indent=2)
        completion_tokens = max(1, len(tokenizer.encode(content, add_special_tokens=False)))
        extra_meta = payload
    else:
        inputs = tokenizer(prompt_text, return_tensors="pt", truncation=True, max_length=512).to(device)
        prompt_tokens = int(inputs["input_ids"].shape[-1])
        with torch.no_grad():
            outputs = model(**inputs)
        hidden = outputs.last_hidden_state.mean(dim=1)[0]
        vec = hidden.tolist()
        payload = {
            "task": "feature-extraction",
            "model": repo_id,
            "device": device,
            "chat_generation_capable": False,
            "dimensions": len(vec),
            "l2_norm": round(float(hidden.norm().item()), 4),
        }
        content = json.dumps(payload)
        completion_tokens = len(content.split())
        extra_meta = payload

    latency_ms = round((time.perf_counter() - t0) * 1000)
    total_tokens = prompt_tokens + completion_tokens
    return {
        "id": f"localhf-{int(time.time() * 1000)}",
        "object": "chat.completion",
        "created": int(time.time()),
        "model": f"hf/{repo_id}",
        "choices": [{
            "index": 0,
            "message": {"role": "assistant", "content": content},
            "finish_reason": "cancelled" if (cancel_event and cancel_event.is_set()) else "stop",
        }],
        "usage": {
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": total_tokens,
        },
        "x_orquanta": {
            "model_id": f"hf/{repo_id}",
            "provider": "local_hf",
            "cost_usd": 0.0,
            "latency_ms": latency_ms,
            "is_mock": False,
            "is_real": True,
            "is_local": True,
            "execution_mode": f"local_hf_{device}",
            "device": device,
            "task": task,
            "chat_generation_capable": bool(entry["chat_generation_capable"]),
            "details": extra_meta,
        },
    }


async def run_local_hf_inference(
    model_id: str,
    messages: list[dict[str, str]],
    max_tokens: int = 256,
    temperature: float = 0.7,
    timeout_s: float = 30.0,
) -> dict[str, Any]:
    """Run local HuggingFace inference with bounded timeout and cooperative cancellation."""
    cancel_event = threading.Event()
    try:
        return await asyncio.wait_for(
            asyncio.to_thread(_infer_sync, model_id, messages, max_tokens, temperature, cancel_event),
            timeout=timeout_s,
        )
    except (asyncio.TimeoutError, asyncio.CancelledError):
        cancel_event.set()
        raise


async def stream_local_hf_inference(
    model_id: str,
    messages: list[dict[str, str]],
    max_tokens: int = 256,
    temperature: float = 0.7,
    timeout_s: float = 30.0,
):
    """Stream real generated tokens via TextIteratorStreamer (with cancellation & timeout).

    Yields dicts:
      - ``{"type": "delta", "content": str, "id": str, "model": str}``
      - ``{"type": "done", "id": str, "model": str, "usage": dict, "x_orquanta": dict, "finish_reason": str}``
    """
    entry = await asyncio.wait_for(asyncio.to_thread(_load_sync, model_id), timeout=timeout_s)
    task = entry["task"]
    repo_id = entry["repo_id"]
    full_model_id = f"hf/{repo_id}"
    req_id = f"localhf-{int(time.time() * 1000)}"

    # Classification / feature extraction runs non-autoregressively; emit bounded result cleanly
    if task not in ("text-generation", "text2text-generation"):
        res = await run_local_hf_inference(model_id, messages, max_tokens, temperature, timeout_s=timeout_s)
        content = res["choices"][0]["message"]["content"]
        if content:
            yield {"type": "delta", "content": content, "id": res["id"], "model": full_model_id}
        yield {
            "type": "done",
            "id": res["id"],
            "model": full_model_id,
            "finish_reason": res["choices"][0].get("finish_reason", "stop"),
            "usage": res["usage"],
            "x_orquanta": res["x_orquanta"],
        }
        return

    import torch  # type: ignore
    from transformers import StoppingCriteria, StoppingCriteriaList, TextIteratorStreamer  # type: ignore

    tokenizer = entry["tokenizer"]
    model = entry["model"]
    device = entry["device"]
    cancel_event = threading.Event()
    queue: asyncio.Queue[tuple[str, Any]] = asyncio.Queue()
    loop = asyncio.get_running_loop()

    rendered = _build_chat_prompt(tokenizer, messages)
    inputs = tokenizer(rendered, return_tensors="pt", truncation=True, max_length=2048).to(device)
    prompt_tokens = int(inputs["input_ids"].shape[-1])
    pad_id = getattr(tokenizer, "pad_token_id", None)
    if pad_id is None:
        pad_id = getattr(tokenizer, "eos_token_id", None)

    streamer = TextIteratorStreamer(tokenizer, skip_prompt=True, skip_special_tokens=True)

    class _CancelCriteria(StoppingCriteria):
        def __call__(self, input_ids, scores, **kwargs) -> bool:
            return cancel_event.is_set()

    gen_kwargs: dict[str, Any] = {
        **inputs,
        "max_new_tokens": max(1, min(int(max_tokens), 1024)),
        "do_sample": temperature > 0.05,
        "streamer": streamer,
        "stopping_criteria": StoppingCriteriaList([_CancelCriteria()]),
    }
    if pad_id is not None:
        gen_kwargs["pad_token_id"] = pad_id
    if temperature > 0.05:
        gen_kwargs["temperature"] = float(temperature)

    t0 = time.perf_counter()

    def _safe_enqueue(kind: str, payload: Any) -> None:
        if loop.is_closed():
            return
        try:
            loop.call_soon_threadsafe(queue.put_nowait, (kind, payload))
        except RuntimeError:
            pass

    def _produce() -> None:
        try:
            with torch.no_grad():
                model.generate(**gen_kwargs)
        except Exception as exc:
            _safe_enqueue("error", str(exc))

    def _consume_streamer() -> None:
        try:
            for chunk in streamer:
                if cancel_event.is_set():
                    break
                if chunk:
                    _safe_enqueue("delta", chunk)
        except Exception as exc:
            _safe_enqueue("error", str(exc))
        finally:
            _safe_enqueue("eof", None)

    gen_thread = threading.Thread(target=_produce, daemon=True)
    stream_thread = threading.Thread(target=_consume_streamer, daemon=True)
    gen_thread.start()
    stream_thread.start()

    completion_text = ""
    deadline = time.monotonic() + float(timeout_s)
    try:
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                cancel_event.set()
                raise asyncio.TimeoutError(f"Local HF streaming exceeded {timeout_s}s timeout")
            kind, payload = await asyncio.wait_for(queue.get(), timeout=remaining)
            if kind == "delta":
                completion_text += payload
                yield {"type": "delta", "content": payload, "id": req_id, "model": full_model_id}
            elif kind == "error":
                cancel_event.set()
                raise RuntimeError(str(payload))
            elif kind == "eof":
                break
    except (asyncio.TimeoutError, asyncio.CancelledError, GeneratorExit):
        cancel_event.set()
        raise

    latency_ms = round((time.perf_counter() - t0) * 1000)
    try:
        completion_tokens = max(0, len(tokenizer.encode(completion_text, add_special_tokens=False)))
    except Exception:
        completion_tokens = len(completion_text.split())
    usage = {
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "total_tokens": prompt_tokens + completion_tokens,
    }
    yield {
        "type": "done",
        "id": req_id,
        "model": full_model_id,
        "finish_reason": "cancelled" if cancel_event.is_set() else "stop",
        "usage": usage,
        "x_orquanta": {
            "model_id": full_model_id,
            "provider": "local_hf",
            "cost_usd": 0.0,
            "latency_ms": latency_ms,
            "is_mock": False,
            "is_real": True,
            "is_local": True,
            "execution_mode": f"local_hf_{device}",
            "device": device,
            "task": task,
            "chat_generation_capable": True,
        },
    }


def _embed_onnx_sync(texts: list[str]) -> list[list[float]]:
    global _ONNX_EF
    models = discover_local_onnx_embeddings()
    if not models:
        raise RuntimeError(
            "Local ONNX MiniLM-L6-v2 model is not cached on disk (missing ~/.cache/chroma/onnx_models/all-MiniLM-L6-v2/onnx/model.onnx)."
        )
    with _MODEL_LOCK:
        if _ONNX_EF is None:
            from chromadb.utils.embedding_functions import ONNXMiniLM_L6_V2  # type: ignore
            _ONNX_EF = ONNXMiniLM_L6_V2()
        ef = _ONNX_EF
    raw_vecs = ef(texts)
    return [[float(x) for x in v] for v in raw_vecs]


async def generate_local_onnx_embeddings(texts: list[str], timeout_s: float = 20.0) -> list[list[float]]:
    """Compute real 384-d embeddings offline using locally cached ONNX MiniLM-L6-v2."""
    return await asyncio.wait_for(asyncio.to_thread(_embed_onnx_sync, texts), timeout=timeout_s)
