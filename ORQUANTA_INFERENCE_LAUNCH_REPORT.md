# ORQUANTA 2.0 — INFERENCE & AMAZON ERGO 1.0 LAUNCH REPORT

**Date:** 2026-12-07  
**Modules Audited:** `v4/inference/gateway.py`, `v4/inference/model_registry.py`, `v4/inference/bedrock_adapter.py`, `v4/inference/ergo_self_hosted_adapter.py`, `v4/inference/local_hf_adapter.py`, `v4/api/routers/inference.py`, `v4/api/routers/deployment_wizard.py`

---

## 1. OpenAI-Compatible API & Model Classification

- **Endpoints Verified (`LOCALLY VERIFIED`):** `GET /v1/models`, `POST /v1/chat/completions` (non-streaming & SSE `stream=true`), `POST /v1/embeddings`, `GET /api/v1/models`, `GET /api/v1/models/local`, `POST /api/v1/models/check-compatibility`, `POST/GET/DELETE /api/v1/deployments`.
- **Category & Readiness Separation (`GET /v1/models`):**
  - `local`: Ollama (`ollama/*`), `LOCAL_LLM_BASE_URL` (`local/*`), cached HF weights (`local_hf`) — runnable only when local daemon/weights exist (`0` locally if absent; workstation `transformers` hits `ResolvedRevision` mismatch).
  - `cloud_inference`: `MODEL_ROUTES` across Groq, OpenAI, Anthropic, Gemini, OpenRouter, Cloudflare, Amazon Bedrock (`amazon-ergo-1.0`), `ergo/self-hosted` — marked `inference_available=False` and `credentials_missing` until API key/BYOK + `USE_REAL_INFERENCE=true`.
  - `embedding`: `local-embed/all-MiniLM-L6-v2` (local ONNX when cached) and catalog target `BAAI/bge-m3` (`inference_available=False`).
  - `reranking`: `0` registered (`summary.categories.reranking: 0`).
  - `catalog_deployment_target`: Registry models (`Llama-3.1-405B/70B/8B`, `DeepSeek-V3/R1`, `Qwen2.5-72B`, `Mixtral-8x7B`, `gemma-2-27b`, `phi-4`) — explicitly labeled `catalog_only` (`inference_available=False`).
- **Metering & Safety:** `_record_inference_audit()` writes idempotent `inf:{request_id}:tokens` events to `metering_ledger`; `SafetyGovernor.is_stopped()` halts inference calls when emergency stop is active.

---

## 2. Amazon Ergo 1.0 Launch Readiness

- **Installed & Integrated (`IMPLEMENTED` / `LOCALLY VERIFIED`):** `BedrockAdapter` (`global.amazon.ergo-1.0`, `us.amazon.ergo-1.0` via Bedrock `Converse`/`ConverseStream`), `ErgoSelfHostedAdapter` (vLLM/SGLang with SSRF URL guard), `ErgoAgentRuntime`, `GET /api/v1/models/ergo/status`, `POST /api/v1/models/ergo/config`, `POST /api/v1/agents/ergo/execute`. Tested with mocked Bedrock & SSRF suites (`test_amazon_ergo_integration.py`).
- **Blocker for Live Execution (`REQUIRES EXTERNAL ACCESS`):** Live AWS credentials / IAM role or self-hosted vLLM/SGLang endpoint URL + `USE_REAL_INFERENCE=true` are required before serving live Ergo completions.
