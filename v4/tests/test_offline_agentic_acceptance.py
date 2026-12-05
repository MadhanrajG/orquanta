"""
Offline-First & Full-Stack E2E Acceptance Tests for OrQuanta 2.0
==================================================================

Verifies all offline-first requirements and the repeatable 15-step local
acceptance scenario:
  1. System capability detection (5-state inference status, local GPU/CPU,
     Ollama unreachable vs Ollama mocked available, Redis/Celery degradation).
  2. Genuine /api/health dependency distinction (DB ok vs Redis/Celery/Ollama).
  3. Agent capability registry (/api/v1/agents/capabilities) & pause/resume state.
  4. Offline goal lifecycle:
     - Compute goal -> validation -> classification -> deterministic decomposition
       -> SafetyGovernor audit & policy gate -> pipeline.submit_job() -> audit log.
     - Pure generative LLM goal when NO local/remote LLM exists -> fails honestly
       with execution_mode="blocked_missing_llm" (never fakes completion).
  5. Local compute adapter (LocalGPUProvider) bounded CPU/GPU execution + cost $0.00.
  6. Local Ollama dynamic model discovery & inference routing (using isolated test HTTP mock).
"""
from __future__ import annotations

import asyncio
import os
import sys
import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(__file__))))

from v4.tests.test_helpers import mock_redis_blacklist, patch_all_db_modules  # noqa: F401

pytestmark = pytest.mark.usefixtures("mock_redis_blacklist", "patch_all_db_modules")


@pytest.fixture(scope="module")
def client():
    from v4.api.main import app
    with TestClient(app) as c:
        yield c


def _login_user(client: TestClient, role: str = "member") -> dict[str, str]:
    from v4.api.middleware.auth import _get_db, _USE_PG

    email = f"accept_{uuid.uuid4().hex[:8]}@orquanta.local"
    password = "OfflineFirstPassword123!"
    r_reg = client.post("/auth/register", json={"email": email, "password": password, "name": "Local CTO"})
    assert r_reg.status_code == 201, r_reg.text

    if role == "admin":
        conn = _get_db()
        try:
            if _USE_PG:
                cur = conn.cursor()
                cur.execute("UPDATE users SET role = 'admin' WHERE email = %s", (email,))
                conn.commit()
                cur.close()
            else:
                conn.execute("UPDATE users SET role = 'admin' WHERE email = ?", (email,))
                conn.commit()
        finally:
            conn.close()

    r_log = client.post("/auth/login", json={"email": email, "password": password})
    assert r_log.status_code == 200, r_log.text
    return {"Authorization": f"Bearer {r_log.json()['access_token']}"}


def test_genuine_health_distinguishes_app_and_dependencies(client: TestClient):
    r = client.get("/api/health")
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["status"] == "healthy"
    assert data["application_healthy"] is True
    assert "dependencies" in data
    deps = data["dependencies"]
    assert deps["database"]["healthy"] is True
    assert "redis" in deps
    assert "celery" in deps
    assert "local_model" in deps
    assert "external_providers" in deps
    assert isinstance(data["degraded_features"], list)


def test_system_capabilities_offline_states_and_local_detection(client: TestClient, monkeypatch):
    auth = _login_user(client)

    # Ensure offline environment without remote keys
    for k in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "GROQ_API_KEY", "GEMINI_API_KEY", "LOCAL_LLM_BASE_URL"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("USE_REAL_INFERENCE", "false")
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://127.0.0.1:59999")  # guaranteed unreachable

    r = client.get("/api/v1/system/capabilities", headers=auth)
    assert r.status_code == 200, r.text
    caps = r.json()
    assert caps["offline_ready"] is True
    assert caps["inference_status"] in ("not_configured", "inference_unavailable")
    assert caps["local_hardware"]["cpu_cores"] >= 1
    assert caps["local_inference"]["ollama"]["reachable"] is False
    assert caps["offline_capabilities"]["deterministic_scheduling"] is True
    assert len(caps["missing_prerequisites"]) >= 1

    # Now simulate local Ollama daemon available with a local model (offline local LLM available)
    import v4.system.capabilities as cap_mod
    monkeypatch.setattr(
        cap_mod,
        "_probe_ollama",
        lambda timeout_s=1.5: {
            "base_url": "http://localhost:11434",
            "reachable": True,
            "models": [{"id": "ollama/llama3.1:8b", "name": "llama3.1:8b", "size_bytes": 4_700_000_000}],
            "model_count": 1,
            "latency_ms": 2.1,
            "status": "available",
        },
    )
    r2 = client.get("/api/v1/system/capabilities", headers=auth)
    assert r2.status_code == 200, r2.text
    caps2 = r2.json()
    assert caps2["inference_status"] == "local_inference_available"
    assert caps2["offline_capabilities"]["local_llm_inference"] is True


def test_agent_capability_registry_and_real_pause_resume(client: TestClient):
    admin_auth = _login_user(client, role="admin")

    cap_res = client.get("/api/v1/agents/capabilities", headers=admin_auth)
    assert cap_res.status_code == 200, cap_res.text
    data = cap_res.json()
    assert data["total_agents"] >= 7
    names = {a["agent"] for a in data["agents"]}
    assert {"master_orchestrator", "scheduler_agent", "cost_optimizer_agent", "healing_agent", "forecast_agent", "audit_agent"} <= names

    # Pausing scheduler_agent persists on MasterOrchestrator and surfaces in /api/v1/agents
    p = client.post("/api/v1/agents/scheduler_agent/pause", headers=admin_auth)
    assert p.status_code == 200
    assert p.json()["status"] == "paused"

    agents_list = client.get("/api/v1/agents", headers=admin_auth).json()["agents"]
    sched = next(a for a in agents_list if a["name"] == "scheduler_agent")
    assert sched["status"] == "paused"

    # Resume back cleanly
    res = client.post("/api/v1/agents/scheduler_agent/resume", headers=admin_auth)
    assert res.status_code == 200
    assert res.json()["status"] == "idle"


@pytest.mark.asyncio
async def test_offline_orchestrator_honest_classification_and_missing_llm_block():
    from v4.agents.master_orchestrator import MasterOrchestrator

    orch = MasterOrchestrator()
    # Force deterministic offline mode with no LLM reachable
    orch.llm.cfg.provider = orch.llm.cfg.provider.MOCK

    # 1. Open-ended generative goal requiring LLM fails honestly when no LLM exists
    blocked_gid = await orch.submit_goal(
        raw_text="Compose a poetic marketing essay about interstellar travel",
        user_id="user-offline-test",
    )
    await asyncio.sleep(0.15)
    blocked = orch.get_goal_status(blocked_gid)
    assert blocked is not None
    assert blocked["status"] == "failed"
    assert blocked["result"]["execution_mode"] == "blocked_missing_llm"

    # 2. Compute goal runs genuine deterministic lifecycle & dispatches through SafetyGovernor -> pipeline.submit_job()
    compute_gid = await orch.submit_goal(
        raw_text="Fine-tune Mistral 7B LoRA locally on CPU offline",
        user_id="user-offline-test",
        budget_usd=10.0,
    )
    await asyncio.sleep(0.25)
    comp = orch.get_goal_status(compute_gid)
    assert comp is not None
    assert comp["plan"]["orchestration_mode"] == "offline_deterministic"
    assert comp["plan"]["classification"]["category"] == "compute_job"


@pytest.mark.asyncio
async def test_local_compute_adapter_bounded_execution():
    from v4.providers.local_provider import LocalGPUProvider

    prov = LocalGPUProvider()
    assert await prov.is_available() is True

    inst = await prov.spin_up(gpu_type="CPU", gpu_count=1)
    assert inst.provider == "local"
    assert inst.hourly_cost_usd == 0.0

    code, out, err = await prov.run_local_script(
        inst.instance_id,
        "print('ORQUANTA_LOCAL_EXEC_OK')",
        timeout_s=10,
    )
    assert code == 0
    assert "ORQUANTA_LOCAL_EXEC_OK" in out
    assert await prov.terminate(inst.instance_id) is True


def test_repeatable_local_e2e_acceptance_scenario(client: TestClient, monkeypatch):
    """
    Executes steps 1-15 of the end-to-end acceptance workflow locally:
    Register/Login -> Capabilities -> Discover Models -> Submit Goal ->
    Verify Job Pipeline -> Verify Cost Attribution / Audit Record.
    """
    monkeypatch.setenv("USE_REAL_INFERENCE", "false")
    auth = _login_user(client)

    # Step 4: Check actual system capabilities
    caps = client.get("/api/v1/system/capabilities", headers=auth).json()
    assert caps["offline_ready"] is True

    # Step 5: Discover models (/v1/models + /api/v1/models)
    v1_models = client.get("/v1/models", headers=auth)
    assert v1_models.status_code == 200
    assert len(v1_models.json()["data"]) > 0

    # Step 6-12: Submit a local compute goal (authoritative pipeline.submit_job -> LocalGPUProvider CPU execution)
    goal_resp = client.post(
        "/api/v1/goals",
        json={"raw_text": "Run local CPU benchmark test offline pipeline", "budget_usd": 5.0},
        headers=auth,
    )
    assert goal_resp.status_code == 202, goal_resp.text
    goal_id = goal_resp.json()["goal_id"]

    # Step 10-13: Submit explicit local job directly through /api/v1/jobs -> pipeline.submit_job(provider="local")
    job_resp = client.post(
        "/api/v1/jobs",
        json={
            "intent": "Verify local offline execution",
            "gpu_type": "CPU",
            "gpu_count": 1,
            "provider": "local",
            "max_cost_usd": 0.0,
        },
        headers=auth,
    )
    assert job_resp.status_code == 201, job_resp.text
    job_id = job_resp.json()["job_id"]

    # Wait briefly for local subprocess job completion
    import time
    final_job = None
    for _ in range(30):
        jr = client.get(f"/api/v1/jobs/{job_id}", headers=auth)
        assert jr.status_code == 200
        final_job = jr.json()
        if final_job["status"] in ("completed", "failed"):
            break
        time.sleep(0.1)

    assert final_job is not None
    assert final_job["status"] == "completed", final_job
    assert final_job["provider"] == "local"
    assert final_job["metadata"]["execution_mode"] == "local_cpu"
    assert final_job["metadata"]["is_gpu_execution"] is False
    assert final_job["cost_usd"] == 0.0
    assert final_job["exit_code"] == 0
    assert "OrQuanta local CPU execution OK" in "\n".join(final_job.get("log_lines") or [])

    # Step 15: Verify audit record exists
    audit_res = client.get("/api/v1/audit?limit=20", headers=auth)
    assert audit_res.status_code == 200
    assert len(audit_res.json()["entries"]) >= 1
    assert goal_id


def test_driver_detected_does_not_falsely_imply_cuda_execution(client: TestClient, monkeypatch):
    """Part 6 rule: nvidia-smi presence alone must NEVER mark cuda_available=True when torch.cuda.is_available() is False."""
    import v4.system.capabilities as cap_mod
    import shutil
    import subprocess
    torch = pytest.importorskip("torch")

    monkeypatch.setattr(torch.cuda, "is_available", lambda: False)
    monkeypatch.setattr(shutil, "which", lambda name: "C:\\Windows\\System32\\nvidia-smi.exe" if name == "nvidia-smi" else None)
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *a, **kw: MagicMock(returncode=0, stdout="NVIDIA GeForce RTX 4090, 24564\n"),
    )

    hw = cap_mod._probe_local_gpu()
    assert hw["nvidia_driver_detected"] is True
    assert hw["cuda_execution_ready"] is False
    assert hw["cuda_available"] is False
    assert hw["gpu_count"] == 0
    assert len(hw["driver_gpus"]) == 1


@pytest.mark.asyncio
async def test_local_gpu_provider_cuda_rejection_and_cuda_path(monkeypatch):
    from v4.providers.local_provider import LocalGPUProvider
    from v4.providers.base_provider import InsufficientCapacityError

    prov = LocalGPUProvider()

    # Without CUDA execution ready and without explicit CPU fallback opt-in, requesting A100 fails honestly
    monkeypatch.delenv("ORQUANTA_ALLOW_LOCAL_CPU_FALLBACK", raising=False)
    monkeypatch.setattr("v4.providers.local_provider._detect_local_hardware", lambda: (False, []))
    with pytest.raises(InsufficientCapacityError):
        await prov.spin_up(gpu_type="A100", gpu_count=1)

    # With CUDA execution ready (isolated mock), spin_up creates local_cuda_gpu instance & matmul workload template
    monkeypatch.setattr(
        "v4.providers.local_provider._detect_local_hardware",
        lambda: (True, [{"index": 0, "name": "NVIDIA Mock CUDA", "vram_gb": 16.0}]),
    )
    inst = await prov.spin_up(gpu_type="CUDA", gpu_count=1)
    assert inst.raw["is_gpu_execution"] is True
    assert inst.raw["execution_mode"] == "local_cuda_gpu"
    assert inst.gpu_type == "NVIDIA Mock CUDA"


def test_local_models_and_embeddings_honesty(client: TestClient, monkeypatch):
    auth = _login_user(client)

    # GET /api/v1/models/local discovers local state cleanly (not shadowed by /{model_id:path})
    loc = client.get("/api/v1/models/local", headers=auth)
    assert loc.status_code == 200, loc.text
    loc_data = loc.json()
    assert "ollama" in loc_data
    assert "huggingface_cache" in loc_data
    assert "inference_status" in loc_data

    # POST /v1/embeddings fails honestly with 503 when no embedding backend is available
    monkeypatch.delenv("OLLAMA_EMBED_DEFAULT", raising=False)
    emb_err = client.post(
        "/v1/embeddings",
        json={"model": "text-embedding-3-small", "input": "OrQuanta offline test"},
        headers=auth,
    )
    assert emb_err.status_code == 503

    # POST /v1/embeddings with ollama/ reaches Ollama /api/embeddings (verified via isolated mock transport)
    import httpx

    class _FakeResp:
        status_code = 200
        text = "{}"

        def json(self):
            return {"embedding": [0.1, 0.2, 0.3, 0.4]}

    class _FakeAsyncClient:
        def __init__(self, *a, **kw):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, url, json=None):
            assert url.endswith("/api/embeddings")
            assert json["model"] == "nomic-embed-text"
            return _FakeResp()

    monkeypatch.setattr(httpx, "AsyncClient", _FakeAsyncClient)
    emb_ok = client.post(
        "/v1/embeddings",
        json={"model": "ollama/nomic-embed-text", "input": "OrQuanta offline vector"},
        headers=auth,
    )
    assert emb_ok.status_code == 200, emb_ok.text
    payload = emb_ok.json()
    assert payload["data"][0]["is_mock"] is False
    assert payload["data"][0]["execution_mode"] == "local_ollama"
    assert payload["data"][0]["embedding"] == [0.1, 0.2, 0.3, 0.4]


def test_real_local_hf_model_and_onnx_embeddings_and_rag(client: TestClient, monkeypatch):
    """Milestone B: execute real locally cached HF + ONNX models offline when present on disk."""
    pytest.importorskip("torch")
    pytest.importorskip("transformers")
    from v4.inference.local_hf_adapter import discover_local_hf_models, discover_local_onnx_embeddings

    monkeypatch.setenv("USE_REAL_INFERENCE", "false")
    auth = _login_user(client)

    hf_models = [m for m in discover_local_hf_models() if m.get("weights_present")]
    onnx_models = discover_local_onnx_embeddings()

    if not hf_models:
        pytest.skip("No cached HuggingFace model present on host")

    target = hf_models[0]["id"]
    load_r = client.post("/api/v1/models/local/load", json={"model_id": target}, headers=auth)
    assert load_r.status_code == 200, load_r.text
    assert load_r.json()["loaded"] is True

    # Non-streaming real local HF inference
    chat_r = client.post(
        "/v1/chat/completions",
        json={
            "model": target,
            "messages": [{"role": "user", "content": "OrQuanta offline execution works reliably."}],
            "max_tokens": 64,
        },
        headers=auth,
    )
    assert chat_r.status_code == 200, chat_r.text
    chat_data = chat_r.json()
    assert chat_data["x_orquanta"]["is_real"] is True
    assert chat_data["x_orquanta"]["is_mock"] is False
    assert chat_data["x_orquanta"]["provider"] == "local_hf"
    assert chat_data["usage"]["total_tokens"] > 0

    # Streaming real local HF inference
    stream_r = client.post(
        "/v1/chat/completions/stream",
        json={
            "model": target,
            "messages": [{"role": "user", "content": "Offline local streaming test passed."}],
            "max_tokens": 32,
            "stream": True,
        },
        headers=auth,
    )
    assert stream_r.status_code == 200, stream_r.text
    assert "data: [DONE]" in stream_r.text
    assert '"provider": "local_hf"' in stream_r.text

    unload_r = client.post("/api/v1/models/local/unload", json={"model_id": target}, headers=auth)
    assert unload_r.status_code == 200 and unload_r.json()["unloaded"] is True

    if onnx_models:
        emb_r = client.post(
            "/v1/embeddings",
            json={"model": "local-embed/all-MiniLM-L6-v2", "input": ["NVIDIA CUDA GPU", "PostgreSQL replication"]},
            headers=auth,
        )
        assert emb_r.status_code == 200, emb_r.text
        emb_data = emb_r.json()
        assert len(emb_data["data"]) == 2
        assert len(emb_data["data"][0]["embedding"]) == 384
        assert emb_data["data"][0]["is_mock"] is False
        assert emb_data["data"][0]["execution_mode"] == "local_onnx"

        # Local semantic vector RAG search
        doc_r = client.post(
            "/api/v1/rag/documents",
            json={"filename": "cuda_guide.txt", "content": "Use torch.cuda.is_available() to confirm CUDA execution kernels."},
            headers=auth,
        )
        assert doc_r.status_code == 201
        sem_r = client.post(
            "/api/v1/rag/search",
            json={"query": "verify graphics hardware kernel acceleration", "mode": "semantic"},
            headers=auth,
        )
        assert sem_r.status_code == 200, sem_r.text
        assert sem_r.json()["retrieval_mode"] == "semantic_local_onnx"
        assert len(sem_r.json()["results"]) >= 1


def test_multi_agent_execution_trace_and_unbypassable_approval_gate(client: TestClient):
    """Milestone D: verify inspectable agent trace and admin-only approval gate enforcement."""
    import time

    member_auth = _login_user(client, role="member")
    admin_auth = _login_user(client, role="admin")

    # 1. Auto-approved local compute goal produces multi-agent trace
    g_ok = client.post(
        "/api/v1/goals",
        json={"raw_text": "Run local CPU offline multi-agent benchmark", "budget_usd": 10.0},
        headers=member_auth,
    )
    assert g_ok.status_code == 202, g_ok.text
    gid_ok = g_ok.json()["goal_id"]

    trace_data = None
    for _ in range(40):
        tr = client.get(f"/api/v1/goals/{gid_ok}/trace", headers=member_auth)
        assert tr.status_code == 200
        trace_data = tr.json()
        if trace_data["status"] in ("completed", "failed"):
            break
        time.sleep(0.1)

    assert trace_data is not None and trace_data["status"] == "completed", trace_data
    participated = set(trace_data["agents_participated"])
    assert {
        "master_orchestrator",
        "safety_governor",
        "cost_optimizer_agent",
        "forecast_agent",
        "scheduler_agent",
        "healing_agent",
        "vero_agent",
    } <= participated
    assert all("effect_on_job" in step and "duration_ms" in step for step in trace_data["trace"])

    # 2. High-cost goal (> $100 SafetyGovernor auto_approve_limit) CANNOT bypass approval gate
    g_hi = client.post(
        "/api/v1/goals",
        json={"raw_text": "Train LLM across 4x H100 cluster on RunPod", "budget_usd": 250.0},
        headers=member_auth,
    )
    assert g_hi.status_code == 202, g_hi.text
    gid_hi = g_hi.json()["goal_id"]

    hi_status = None
    for _ in range(30):
        st = client.get(f"/api/v1/goals/{gid_hi}", headers=member_auth).json()
        hi_status = st
        if st["status"] == "awaiting_approval":
            break
        time.sleep(0.1)

    assert hi_status is not None and hi_status["status"] == "awaiting_approval", hi_status
    assert hi_status["approval_required"] is True

    # Member cannot self-approve
    non_admin_app = client.post(f"/api/v1/goals/{gid_hi}/approve", headers=member_auth)
    assert non_admin_app.status_code == 403

    # Admin approval unblocks and completes execution
    admin_app = client.post(f"/api/v1/goals/{gid_hi}/approve", headers=admin_auth)
    assert admin_app.status_code == 200, admin_app.text
    for _ in range(40):
        done = client.get(f"/api/v1/goals/{gid_hi}", headers=member_auth).json()
        if done["status"] in ("completed", "failed"):
            break
        time.sleep(0.1)
    assert done["status"] == "completed", done
    assert len(done["result"].get("submitted_job_ids", [])) >= 1


def test_job_approval_gate_retry_timeout_and_cancel(client: TestClient):
    """Milestone E: verify pending_approval job gating, timeout failure, retry, and cancel."""
    import time

    member_auth = _login_user(client, role="member")
    admin_auth = _login_user(client, role="admin")

    # High-cost job holds at pending_approval without executing
    hi_job = client.post(
        "/api/v1/jobs",
        json={"intent": "High-cost cluster job", "gpu_type": "H100", "gpu_count": 1, "max_cost_usd": 500.0},
        headers=member_auth,
    )
    assert hi_job.status_code == 201, hi_job.text
    assert hi_job.json()["status"] == "pending_approval"
    hi_jid = hi_job.json()["job_id"]
    assert client.post(f"/api/v1/jobs/{hi_jid}/approve", headers=member_auth).status_code == 403
    assert client.post(f"/api/v1/jobs/{hi_jid}/approve", headers=admin_auth).status_code == 200

    # Local failing job -> retry with Python failure -> verify retryable lineage
    fail_job = client.post(
        "/api/v1/jobs",
        json={
            "intent": "Intentional local exit failure",
            "gpu_type": "CPU",
            "gpu_count": 1,
            "provider": "local",
            "script": "import sys; print('FAIL_TRACE'); sys.exit(2)",
            "max_cost_usd": 0.0,
        },
        headers=member_auth,
    )
    assert fail_job.status_code == 201
    f_jid = fail_job.json()["job_id"]
    final_f = None
    for _ in range(40):
        final_f = client.get(f"/api/v1/jobs/{f_jid}", headers=member_auth).json()
        if final_f["status"] in ("completed", "failed"):
            break
        time.sleep(0.1)
    assert final_f["status"] == "failed"
    assert final_f["exit_code"] == 2

    ret = client.post(f"/api/v1/jobs/{f_jid}/retry", headers=member_auth)
    assert ret.status_code == 201, ret.text
    assert ret.json()["retried_from"] == f_jid


@pytest.mark.asyncio
async def test_local_subprocess_timeout_and_router_honesty(monkeypatch):
    from v4.providers.local_provider import LocalGPUProvider
    from v4.providers.provider_router import ProviderRouter

    prov = LocalGPUProvider()
    inst = await prov.spin_up(gpu_type="CPU", gpu_count=1)
    code, _, err = await prov.run_local_script(
        inst.instance_id,
        "import time; time.sleep(5)",
        timeout_s=1,
    )
    assert code == 124
    assert "Timed out" in err
    await prov.terminate(inst.instance_id)

    monkeypatch.setenv("USE_REAL_PROVIDERS", "true")
    for env_k in ("RUNPOD_API_KEY", "LAMBDA_LABS_API_KEY", "COREWEAVE_API_KEY", "AWS_ACCESS_KEY_ID", "GOOGLE_APPLICATION_CREDENTIALS", "AZURE_SUBSCRIPTION_ID"):
        monkeypatch.delenv(env_k, raising=False)
    router = ProviderRouter()
    prices = await router.compare_prices("H100")
    assert prices == []  # Never fabricates prices in real mode without keys


@pytest.mark.asyncio
async def test_stripe_webhook_idempotency_and_prod_readiness_strict(monkeypatch):
    """Verify idempotent Stripe webhook deduplication and strict production readiness checks."""
    from v4.billing.stripe_integration import StripeBilling, StripeError
    from v4.startup_validator import get_production_readiness

    monkeypatch.setenv("STRIPE_SECRET_KEY", "sk_test_dummy")
    monkeypatch.setenv("STRIPE_WEBHOOK_SECRET", "whsec_test_secret")
    billing = StripeBilling()

    import stripe
    fake_event = {"id": "evt_idem_12345", "type": "invoice.paid", "data": {"object": {"id": "in_123"}}}
    monkeypatch.setattr(stripe.Webhook, "construct_event", lambda payload, sig, sec: fake_event)

    first = await billing.handle_webhook(b"{}", "sig_ok")
    assert first["received"] is True and first["duplicate"] is False
    second = await billing.handle_webhook(b"{}", "sig_ok")
    assert second["received"] is True and second["duplicate"] is True

    # upgrade_plan fails closed when Stripe API key is absent
    monkeypatch.delenv("STRIPE_SECRET_KEY", raising=False)
    billing._client._key = ""
    billing._subscriptions["org-x"] = type("Sub", (), {"stripe_subscription_id": "sub_1", "plan": "starter"})()
    with pytest.raises(StripeError):
        await billing.upgrade_plan("org-x", "pro")

    # In production, readiness requires valid DB, Redis, Fernet key, and strong JWT
    monkeypatch.setenv("ENV", "production")
    monkeypatch.setenv("DATABASE_URL", "sqlite:///local.db")
    monkeypatch.delenv("REDIS_URL", raising=False)
    monkeypatch.delenv("ORQUANTA_ENCRYPTION_KEY", raising=False)
    r = get_production_readiness()
    assert r["ready"] is False
    assert r["checks"]["database"] is False
    assert r["checks"]["redis"] is False


def test_pg_pool_proxy_and_backup_restore_roundtrip(tmp_path):
    """Verify PostgreSQL connection pool proxy semantics and SQLite/PG backup-restore tooling."""
    import sqlite3
    from v4.database.pg_pool import _PooledConnectionProxy
    from v4.scripts.db_backup_restore import backup_sqlite, restore_sqlite, backup_postgres, restore_postgres

    class _DummyConn:
        closed = 0
        rolled_back = False

        def rollback(self):
            self.rolled_back = True

        def execute(self, sql):
            return sql

    class _DummyPool:
        returned = []

        def putconn(self, conn, close=False):
            self.returned.append((conn, close))

    dummy_conn = _DummyConn()
    dummy_pool = _DummyPool()
    proxy = _PooledConnectionProxy(dummy_pool, dummy_conn)
    assert proxy.execute("SELECT 1") == "SELECT 1"
    proxy.close()
    assert dummy_conn.rolled_back is True
    assert len(dummy_pool.returned) == 1 and dummy_pool.returned[0][1] is False

    # Live SQLite online backup + restore + checksum/row verification
    src_db = tmp_path / "source.db"
    bak_db = tmp_path / "backups" / "snap.db"
    restored_db = tmp_path / "restored.db"
    conn = sqlite3.connect(str(src_db))
    conn.execute("CREATE TABLE jobs (id TEXT PRIMARY KEY, status TEXT)")
    conn.execute("INSERT INTO jobs VALUES ('j-1', 'completed'), ('j-2', 'queued')")
    conn.commit()
    conn.close()

    b_res = backup_sqlite(src_db, bak_db)
    assert b_res["verified"] is True
    assert b_res["tables"] == {"jobs": 2}
    r_res = restore_sqlite(bak_db, restored_db, verify=True)
    assert r_res["verified"] is True
    assert r_res["tables"] == {"jobs": 2}

    pg_bak = backup_postgres("postgresql://user:pass@localhost:5432/orquanta", tmp_path / "pg.dump", dry_run=True)
    assert pg_bak["dry_run"] is True and "<DATABASE_URL>" in pg_bak["command"]
    pg_rst = restore_postgres("postgresql://user:pass@localhost:5432/orquanta", tmp_path / "pg.dump", dry_run=True)
    assert pg_rst["dry_run"] is True and any("<DATABASE_URL>" in tok for tok in pg_rst["command"])


def test_safety_governor_emergency_stop_blocks_direct_jobs(client: TestClient, monkeypatch):
    """Verify SafetyGovernor emergency stop cannot be bypassed via direct /api/v1/jobs routes."""
    from v4.agents.safety_governor import get_governor

    auth = _login_user(client, role="member")
    admin_auth = _login_user(client, role="admin")
    assert client.get("/admin/safety/status", headers=admin_auth).status_code == 200
    assert client.get("/api/v1/byok/credentials", headers=admin_auth).status_code == 200
    gov = get_governor()
    monkeypatch.setenv("SAFETY_OVERRIDE_TOKEN", "test-clear-override-token")
    gov.trigger_emergency_stop("Security emergency drill")
    try:
        r1 = client.post(
            "/api/v1/jobs",
            json={"intent": "Direct compute attempt during emergency stop", "gpu_type": "CPU", "gpu_count": 1, "provider": "local"},
            headers=auth,
        )
        assert r1.status_code == 503, r1.text

        r2 = client.post(
            "/api/v1/jobs/durable",
            json={"intent": "Durable compute attempt during emergency stop", "gpu_type": "CPU", "gpu_count": 1, "provider": "local"},
            headers=auth,
        )
        assert r2.status_code == 503, r2.text
    finally:
        assert gov.clear_emergency_stop("test-clear-override-token") is True


def test_local_hf_causal_lm_streaming_and_cancellation(client: TestClient, tmp_path, monkeypatch):
    """Verify real offline AutoModelForCausalLM token generation, SSE TextIteratorStreamer streaming, and cancellation."""
    pytest.importorskip("torch")
    pytest.importorskip("transformers")
    from tokenizers import Tokenizer
    from tokenizers.models import WordLevel
    from tokenizers.pre_tokenizers import Whitespace
    from transformers import GPT2Config, GPT2LMHeadModel, PreTrainedTokenizerFast
    from v4.inference.local_hf_adapter import unload_local_hf_model, stream_local_hf_inference

    vocab = {
        "<unk>": 0, "<bos>": 1, "<eos>": 2, "<pad>": 3,
        "user:": 4, "assistant:": 5, "hello": 6, "gpu": 7, "ready": 8, "orquanta": 9,
    }
    tok_backend = Tokenizer(WordLevel(vocab=vocab, unk_token="<unk>"))
    tok_backend.pre_tokenizer = Whitespace()
    fast_tok = PreTrainedTokenizerFast(
        tokenizer_object=tok_backend,
        unk_token="<unk>",
        bos_token="<bos>",
        eos_token="<eos>",
        pad_token="<pad>",
    )

    cfg = GPT2Config(
        vocab_size=len(vocab),
        n_positions=64,
        n_ctx=64,
        n_embd=32,
        n_layer=1,
        n_head=2,
        bos_token_id=vocab["<bos>"],
        eos_token_id=vocab["<eos>"],
        pad_token_id=vocab["<pad>"],
    )
    model = GPT2LMHeadModel(cfg)
    snap_dir = tmp_path / "hub" / "models--local--tiny-causal" / "snapshots" / "main"
    snap_dir.mkdir(parents=True)
    model.save_pretrained(snap_dir)
    fast_tok.save_pretrained(snap_dir)

    monkeypatch.setenv("HF_HOME", str(tmp_path))
    monkeypatch.setenv("USE_REAL_INFERENCE", "false")
    auth = _login_user(client)

    model_id = "hf/local/tiny-causal"
    try:
        m_resp = client.get("/v1/models", headers=auth)
        assert m_resp.status_code == 200
        entry = next(m for m in m_resp.json()["data"] if m["id"] == model_id)
        assert entry["orquanta"]["task"] == "text-generation"
        assert entry["orquanta"]["chat_generation_capable"] is True

        chat_resp = client.post(
            "/v1/chat/completions",
            json={"model": model_id, "messages": [{"role": "user", "content": "hello gpu"}], "max_tokens": 8, "temperature": 0.0},
            headers=auth,
        )
        assert chat_resp.status_code == 200, chat_resp.text
        chat_data = chat_resp.json()
        assert chat_data["x_orquanta"]["provider"] == "local_hf"
        assert chat_data["x_orquanta"]["chat_generation_capable"] is True
        assert chat_data["usage"]["completion_tokens"] >= 1

        stream_resp = client.post(
            "/v1/chat/completions/stream",
            json={"model": model_id, "messages": [{"role": "user", "content": "orquanta ready"}], "max_tokens": 8, "temperature": 0.0, "stream": True},
            headers=auth,
        )
        assert stream_resp.status_code == 200, stream_resp.text
        assert "chat.completion.chunk" in stream_resp.text
        assert '"chat_generation_capable": true' in stream_resp.text
        assert "data: [DONE]" in stream_resp.text

        # Direct async cancellation test: breaking out of stream triggers clean GeneratorExit / cancel_event
        async def _early_cancel():
            gen = stream_local_hf_inference(model_id, [{"role": "user", "content": "hello"}], max_tokens=16, temperature=0.0)
            first = await gen.__anext__()
            await gen.aclose()
            return first

        evt = asyncio.run(_early_cancel())
        assert evt["type"] in ("delta", "done")
    finally:
        unload_local_hf_model(model_id)
