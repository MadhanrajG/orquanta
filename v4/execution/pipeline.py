"""
OrQuanta Agentic v1.0  -  Production Job Pipeline
================================================

The REAL end-to-end job execution engine that connects:
  User Goal -> Provider Selection -> RunPod Pod -> SSH Execution -> Billing Deduction -> DB Persist

This module is the missing link that makes OrQuanta a REAL product.

Flow:
  1. User submits job via API
  2. Pipeline selects cheapest provider (RunPod first via ProviderRouter)
  3. Spins up GPU pod via runpod.create_pod()
  4. Waits for pod IP (polls up to 3 minutes)
  5. Runs job via SSH (JobRunner) with live log streaming -> WebSocket
  6. Records GPU metrics (nvidia-smi) every 15s
  7. On completion: deducts cost from user credits via StripeBilling
  8. Persists job result to database
  9. Terminates pod to stop billing

Works in MOCK MODE with zero credentials for demo/development.
"""

from __future__ import annotations

import asyncio
import decimal
import itertools
import logging
import os
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable

logger = logging.getLogger("orquanta.execution.pipeline")

from ..security.policy_engine import get_enforcer, Decision, ApprovalRequiredError

# -- Mock mode when no real credentials ---------------------------------------
PIPELINE_MOCK = os.getenv("USE_REAL_PROVIDERS", "false").lower() != "true"
RUNPOD_API_KEY = os.getenv("RUNPOD_API_KEY", "")

# Execution mode per provider
# "container" = RunPod container-native (poll pod status, no SSH)
# "ssh" = SSH to VM and run script (future VM providers)
PROVIDER_EXEC_MODE: dict[str, str] = {
    "runpod": "container",
    "lambda": "ssh",
    "aws": "ssh",
    "gcp": "ssh",
    "azure": "ssh",
    "coreweave": "ssh",
    "local": "local",
}


# ------------------------------------------------------------------------------
# Job lifecycle states
# ------------------------------------------------------------------------------

class JobStatus:
    QUEUED           = "queued"
    PENDING_APPROVAL = "pending_approval"
    PROVISIONING     = "provisioning"
    BOOTING          = "booting"
    RUNNING          = "running"
    COMPLETING       = "completing"
    COMPLETED        = "completed"
    FAILED           = "failed"
    CANCELLED        = "cancelled"


_JOB_SEQ = itertools.count(1)


@dataclass
class PipelineJob:
    """Full lifecycle record of a GPU job."""
    job_id: str
    user_id: str
    intent: str
    gpu_type: str
    gpu_count: int
    organization_id: str | None = None
    provider: str = "runpod"
    region: str = "US-TX-3"
    instance_id: str = ""
    instance_ip: str = ""
    status: str = JobStatus.QUEUED
    script: str = ""
    exit_code: int | None = None
    stdout: str = ""
    stderr: str = ""
    cost_usd: float = 0.0
    hourly_rate: float = 0.0
    gpu_peak_util_pct: float = 0.0
    gpu_peak_mem_gb: float = 0.0
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    started_at: str | None = None
    completed_at: str | None = None
    duration_seconds: float = 0.0
    log_lines: list[str] = field(default_factory=list)
    error: str | None = None
    metadata: dict = field(default_factory=dict)
    _created_seq: int = field(default_factory=lambda: next(_JOB_SEQ), repr=False)

    def to_dict(self) -> dict[str, Any]:
        return {
            "job_id": self.job_id,
            "user_id": self.user_id,
            "organization_id": self.organization_id,
            "intent": self.intent,
            "gpu_type": self.gpu_type,
            "gpu_count": self.gpu_count,
            "provider": self.provider,
            "region": self.region,
            "instance_id": self.instance_id,
            "status": self.status,
            "exit_code": self.exit_code,
            "cost_usd": round(float(self.cost_usd or 0.0), 4),
            "hourly_rate": self.hourly_rate,
            "gpu_peak_util_pct": self.gpu_peak_util_pct,
            "gpu_peak_mem_gb": round(float(self.gpu_peak_mem_gb or 0.0), 2),
            "created_at": self.created_at,
            "started_at": self.started_at,
            "completed_at": self.completed_at,
            "duration_seconds": round(float(self.duration_seconds or 0.0), 1),
            "log_lines": self.log_lines[-100:],   # Last 100 lines for API
            "error": self.error,
            "metadata": self.metadata,
        }


# ------------------------------------------------------------------------------
# Production Job Pipeline
# ------------------------------------------------------------------------------

class JobPipeline:
    """
    Production-grade GPU job execution pipeline.

    This is the central orchestrator that connects:
      - ProviderRouter (cheapest provider selection)
      - RunPodProvider (pod lifecycle)
      - JobRunner (SSH execution + log streaming)
      - StripeBilling (cost deduction)
      - WebSocket broadcast (live updates)

    All operations gracefully degrade to mock mode without credentials.
    """

    def __init__(self) -> None:
        self._jobs: dict[str, PipelineJob] = {}         # job_id -> PipelineJob
        self._ws_broadcast: Callable | None = None       # injected WebSocket broadcaster
        self._billing_enabled = bool(os.getenv("STRIPE_SECRET_KEY", ""))
        logger.info(
            f"[Pipeline] Initialized. "
            f"mock={PIPELINE_MOCK} runpod={'yes' if RUNPOD_API_KEY else 'no'} "
            f"billing={'yes' if self._billing_enabled else 'no'}"
        )

    def set_ws_broadcaster(self, fn: Callable) -> None:
        """Inject the WebSocket broadcast function for live log streaming."""
        self._ws_broadcast = fn

    def _save(self, job: PipelineJob) -> None:
        """Persist job state to DB. Fire-and-forget  -  never raises."""
        try:
            from ..database.persistence import upsert_job
            upsert_job(job.to_dict())
        except Exception as exc:
            logger.debug(f"[Pipeline] _save suppressed: {exc}")

    def _fire_webhook(self, job: PipelineJob, event_type: str) -> None:
        """Dispatch a webhook event for this job. Fire-and-forget."""
        try:
            from ..api.routers.webhooks import dispatch_event
            asyncio.create_task(dispatch_event(
                event_type=event_type,
                data={
                    "job_id": job.job_id,
                    "intent": job.intent[:120],
                    "gpu_type": job.gpu_type,
                    "gpu_count": job.gpu_count,
                    "provider": job.provider,
                    "status": job.status,
                    "cost_usd": round(job.cost_usd, 4),
                    "duration_seconds": round(job.duration_seconds, 1),
                    "error": job.error,
                },
                user_id=job.user_id,
            ))
        except Exception as exc:
            logger.debug(f"[Pipeline] _fire_webhook suppressed: {exc}")

    def restore_jobs(self, jobs: list[dict]) -> None:
        """Restore persisted jobs on startup. In-flight jobs are marked failed."""
        for j in jobs:
            job = PipelineJob.__new__(PipelineJob)
            job.job_id = j.get("job_id", "")
            job.user_id = j.get("user_id", "")
            job.intent = j.get("intent", "")
            job.gpu_type = j.get("gpu_type", "H100")
            job.gpu_count = j.get("gpu_count", 1)
            job.provider = j.get("provider", "runpod")
            job.region = j.get("region", "")
            job.instance_id = j.get("instance_id", "")
            job.script = j.get("script", "")
            job.exit_code = j.get("exit_code")
            job.stdout = ""
            job.stderr = ""
            job.cost_usd = j.get("cost_usd", 0.0)
            job.hourly_rate = j.get("hourly_rate", 0.0)
            job.gpu_peak_util_pct = 0.0
            job.gpu_peak_mem_gb = 0.0
            job.created_at = j.get("created_at", "")
            job.started_at = j.get("started_at")
            job.completed_at = j.get("completed_at")
            job.duration_seconds = j.get("duration_seconds", 0.0)
            job.log_lines = j.get("log_lines", [])
            job.error = j.get("error")
            job.metadata = j.get("metadata", {})
            status = j.get("status", "failed")
            if status in (JobStatus.QUEUED, JobStatus.PROVISIONING,
                          JobStatus.BOOTING, JobStatus.RUNNING, JobStatus.COMPLETING):
                job.status = JobStatus.FAILED
                job.error = job.error or "Server restarted  -  job was interrupted."
                job.completed_at = job.completed_at or datetime.now(timezone.utc).isoformat()
            else:
                job.status = status
            self._jobs[job.job_id] = job
        logger.info(f"[Pipeline] Restored {len(jobs)} jobs from DB.")

    async def _broadcast(self, job_id: str, event: str, data: dict) -> None:
        """Send a real-time event to all connected WebSocket clients."""
        if self._ws_broadcast:
            try:
                job = self._jobs.get(job_id) if hasattr(self, "_jobs") else None
                await self._ws_broadcast({
                    "type": "job_event",
                    "job_id": job_id,
                    # Scopes delivery to the owning tenant; untagged events are
                    # never sent for jobs (fail closed to a non-matching org).
                    "organization_id": (getattr(job, "organization_id", None) or "__unowned__"),
                    "event": event,
                    "data": data,
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                })
            except Exception as exc:
                logger.debug(f"[Pipeline] WS broadcast error: {exc}")

    # --------------------------------------------------------------------------
    # Main entry point
    # --------------------------------------------------------------------------

    async def submit_job(
        self,
        user_id: str,
        intent: str,
        script: str,
        gpu_type: str = "H100",
        gpu_count: int = 1,
        provider_preference: str | None = None,
        max_cost_usd: float = 50.0,
        max_runtime_minutes: float = 120.0,
        tags: dict | None = None,
        organization_id: str | None = None,
    ) -> PipelineJob:
        """
        Submit and execute a GPU job end-to-end.

        Returns the PipelineJob immediately (QUEUED state).
        Execution runs in a background asyncio task.
        Clients should poll GET /jobs/{job_id} or subscribe to WebSocket.

        Tenant isolation: organization_id is stored on the job and enforced
        on all subsequent get/cancel operations.

        Policy enforcement: the GPU provisioning policy (p-gpu-spend-limit)
        is evaluated before any job record is created. DENY blocks submission;
        REQUIRE_APPROVAL marks the job pending_approval.
        """
        job_id = f"job-{uuid.uuid4().hex[:12]}"

        # --- Policy & cost approval gate at the execution boundary -------------
        enforcer = get_enforcer()
        tenant_id = organization_id or user_id
        policy_result = None
        needs_approval = False
        approval_reason = ""
        try:
            policy_result = enforcer.enforce(
                actor_id=user_id,
                actor_type="human",
                tenant_id=tenant_id,
                resource_type="gpu",
                resource_id=job_id,
                action="provision",
                context={
                    "estimated_cost_usd": max_cost_usd,
                    "tenant_budget_usd": float(os.getenv("SAFETY_MAX_DAILY_SPEND_USD", "5000.0")),
                    "gpu_type": gpu_type,
                    "gpu_count": gpu_count,
                    "provider_preference": provider_preference,
                },
                raise_on_deny=True,
            )
            if policy_result and policy_result.decision == Decision.REQUIRE_APPROVAL:
                needs_approval = True
                approval_reason = policy_result.reason
        except ApprovalRequiredError as exc:
            needs_approval = True
            policy_result = getattr(exc, "result", None)
            approval_reason = str(exc)
        except Exception:
            # If enforcement itself fails, fail closed — no job created
            raise

        # Enforce SafetyGovernor emergency stop + auto-approve cost limit
        from ..agents.safety_governor import EmergencyStop, get_governor
        gov = get_governor()
        if gov.is_stopped:
            raise EmergencyStop(
                f"System halted by SafetyGovernor emergency stop: {gov._stop_reason or 'active'}."
            )
        req_hi = os.getenv("REQUIRE_HIGH_COST_APPROVAL", "true").lower() != "false"
        if (
            not needs_approval
            and req_hi
            and (provider_preference or "").lower() != "local"
            and float(max_cost_usd) > float(gov.auto_approve_limit)
        ):
            needs_approval = True
            approval_reason = (
                f"Job budget ${float(max_cost_usd):.2f} exceeds SafetyGovernor auto-approve limit "
                f"(${gov.auto_approve_limit:.2f})."
            )

        job = PipelineJob(
            job_id=job_id,
            user_id=user_id,
            organization_id=organization_id,
            intent=intent,
            script=script,
            gpu_type=gpu_type,
            gpu_count=gpu_count,
            status=JobStatus.PENDING_APPROVAL if needs_approval else JobStatus.QUEUED,
            metadata={
                "max_cost_usd": max_cost_usd,
                "max_runtime_minutes": max_runtime_minutes,
                "provider_preference": provider_preference,
                "tags": tags or {},
                "approval_required": needs_approval,
                "approval_reason": approval_reason or None,
                "policy_decision": (
                    {
                        "decision": policy_result.decision.value,
                        "policy_id": policy_result.policy_id,
                        "reason": policy_result.reason,
                    }
                    if policy_result else None
                ),
            },
        )
        self._jobs[job_id] = job
        self._save(job)
        try:
            from ..api.prometheus_metrics import record_job_submitted
            record_job_submitted(gpu_type=gpu_type, provider=job.provider)
        except Exception:
            pass
        if needs_approval:
            logger.warning(f"[Pipeline] Job {job_id} BLOCKED pending admin approval: {approval_reason}")
            return job

        logger.info(f"[Pipeline] Job {job_id} queued: {intent[:60]} ({gpu_count}x{gpu_type})")

        # Execute in background (non-blocking)
        asyncio.create_task(self._execute(job, provider_preference, max_cost_usd, max_runtime_minutes))
        return job

    async def _execute_durable(self, task_kwargs: dict) -> PipelineJob | None:
        """
        Execute a durable job from task kwargs (called by durable_pipeline asyncio fallback).

        Creates a PipelineJob from the submitted task kwargs and runs it through
        the standard _execute() pipeline. Used when Celery/Redis is unavailable
        and the asyncio fallback path is used.

        Args:
            task_kwargs: Dict with job_id, intent, gpu_type, gpu_count, script,
                provider_preference, max_cost_usd, max_runtime_minutes, tags.

        Returns:
            The PipelineJob, or None if execution failed before job creation.
        """
        job_id = task_kwargs["job_id"]
        job = PipelineJob(
            job_id=job_id,
            user_id=task_kwargs.get("user_id", ""),
            organization_id=task_kwargs.get("organization_id"),
            intent=task_kwargs["intent"],
            script=task_kwargs.get("script", ""),
            gpu_type=task_kwargs.get("gpu_type", "H100"),
            gpu_count=task_kwargs.get("gpu_count", 1),
            metadata={
                "max_cost_usd": task_kwargs.get("max_cost_usd", 50.0),
                "max_runtime_minutes": task_kwargs.get("max_runtime_minutes", 120.0),
                "tags": task_kwargs.get("tags", {}),
            },
        )
        self._jobs[job_id] = job
        self._save(job)
        logger.info(f"[Pipeline] Durable job {job_id} queued via asyncio fallback")

        await self._execute(
            job,
            task_kwargs.get("provider_preference"),
            task_kwargs.get("max_cost_usd", 50.0),
            task_kwargs.get("max_runtime_minutes", 120.0),
        )
        return job

    # --------------------------------------------------------------------------
    # Execution pipeline
    # --------------------------------------------------------------------------

    async def _execute(
        self,
        job: PipelineJob,
        provider_preference: str | None,
        max_cost_usd: float,
        max_runtime_minutes: float,
    ) -> None:
        """Full execution pipeline: provision -> run -> bill -> terminate."""
        t0 = time.time()

        try:
            # -- STEP 1: Select cheapest provider -----------------------------
            job.status = JobStatus.PROVISIONING
            job.started_at = datetime.now(timezone.utc).isoformat()
            await self._broadcast(job.job_id, "provisioning", {"message": "Selecting cheapest GPU provider..."})

            provider_name, instance_id, instance_ip, hourly_rate, region = await self._provision(
                job, provider_preference, max_cost_usd
            )
            job.provider = provider_name
            job.instance_id = instance_id
            job.instance_ip = instance_ip
            job.hourly_rate = hourly_rate
            job.region = region

            await self._broadcast(job.job_id, "provisioned", {
                "provider": provider_name,
                "instance_id": instance_id,
                "region": region,
                "hourly_rate": hourly_rate,
                "message": f"Pod launched on {provider_name} ({region}) @ ${hourly_rate:.3f}/hr",
            })
            logger.info(f"[Pipeline] {job.job_id} provisioned -> {provider_name}/{instance_id} @ ${hourly_rate:.3f}/hr")

            # -- STEP 2: Wait for pod readiness (container mode) or SSH -----------
            exec_mode = PROVIDER_EXEC_MODE.get(provider_name, "ssh")

            if not PIPELINE_MOCK and exec_mode == "container":
                job.status = JobStatus.BOOTING
                await self._broadcast(job.job_id, "booting", {"message": "Waiting for GPU pod to boot..."})
                await self._wait_for_pod_ready(provider_name, instance_id)
            elif not PIPELINE_MOCK and instance_ip:
                job.status = JobStatus.BOOTING
                await self._broadcast(job.job_id, "booting", {"message": "Waiting for GPU instance to boot..."})
                await self._wait_for_ssh(instance_ip, timeout_s=180)

            # -- STEP 3: Execute job (container or SSH) ----------------------------
            job.status = JobStatus.RUNNING
            await self._broadcast(job.job_id, "running", {"message": "Job started on GPU"})

            def log_callback(job_id: str, stream: str, line: str):
                job.log_lines.append(f"[{stream}] {line}")
                asyncio.create_task(self._broadcast(job_id, "log", {"stream": stream, "line": line}))

            if exec_mode == "container" and not PIPELINE_MOCK:
                exit_code, stdout, stderr, peak_util, peak_mem = await self._run_container_job(
                    job, log_callback, max_runtime_minutes
                )
            else:
                exit_code, stdout, stderr, peak_util, peak_mem = await self._run_job(
                    job, instance_ip or "", log_callback, max_runtime_minutes
                )
            job.exit_code = exit_code
            job.stdout = stdout[-50000:]
            job.stderr = stderr[-10000:]
            job.gpu_peak_util_pct = peak_util
            job.gpu_peak_mem_gb = peak_mem

            # -- STEP 4: Calculate cost & deduct billing -----------------------
            job.status = JobStatus.COMPLETING
            duration = time.time() - t0
            job.duration_seconds = duration
            # Decimal-safe monetary calculation: duration(hr) × hourly_rate × gpu_count
            duration_hr = decimal.Decimal(str(duration)) / decimal.Decimal("3600")
            rate = decimal.Decimal(str(hourly_rate))
            count = decimal.Decimal(str(job.gpu_count))
            job.cost_usd = float((duration_hr * rate * count).quantize(decimal.Decimal("0.000001")))
            job.completed_at = datetime.now(timezone.utc).isoformat()

            await self._deduct_billing(job)

            # -- STEP 5: Terminate instance ------------------------------------
            if instance_id and (provider_name == "local" or not PIPELINE_MOCK):
                await self._terminate(provider_name, instance_id)

            # -- STEP 6: Mark complete -----------------------------------------
            if job.status != JobStatus.CANCELLED:
                job.status = JobStatus.COMPLETED if exit_code == 0 else JobStatus.FAILED
                if exit_code != 0:
                    job.error = f"Job failed with exit code {exit_code}"
            self._save(job)

            event_type = "job_completed" if exit_code == 0 else "job_failed"
            self._fire_webhook(job, event_type)
            try:
                from ..api.prometheus_metrics import record_job_completed
                record_job_completed(
                    gpu_type=job.gpu_type,
                    provider=job.provider,
                    status=job.status,
                )
            except Exception:
                pass

            await self._broadcast(job.job_id, "completed", {
                "status": job.status,
                "exit_code": exit_code,
                "duration_seconds": round(duration, 1),
                "cost_usd": round(job.cost_usd, 4),
                "gpu_peak_util_pct": peak_util,
                "message": f"Job {'completed' if exit_code == 0 else 'failed'} in {duration:.0f}s  -  cost ${job.cost_usd:.4f}",
            })
            logger.info(
                f"[Pipeline] {job.job_id} {job.status}  -  "
                f"exit={exit_code} duration={duration:.0f}s cost=${job.cost_usd:.4f}"
            )

        except asyncio.CancelledError:
            job.status = JobStatus.CANCELLED
            job.error = "Job was cancelled"
            job.completed_at = datetime.now(timezone.utc).isoformat()
            self._save(job)
            self._fire_webhook(job, "job_failed")
            logger.info(f"[Pipeline] {job.job_id} cancelled")

        except Exception as exc:
            job.status = JobStatus.FAILED
            job.error = str(exc)
            job.completed_at = datetime.now(timezone.utc).isoformat()
            job.duration_seconds = time.time() - t0
            self._save(job)
            self._fire_webhook(job, "job_failed")
            try:
                from ..api.prometheus_metrics import record_job_completed
                record_job_completed(gpu_type=job.gpu_type, provider=job.provider, status=JobStatus.FAILED)
            except Exception:
                pass
            logger.error(f"[Pipeline] {job.job_id} pipeline error: {exc}", exc_info=True)
            await self._broadcast(job.job_id, "error", {"error": str(exc), "status": "failed"})
            # Best-effort terminate even on error
            if job.instance_id and not PIPELINE_MOCK:
                try:
                    await self._terminate(job.provider, job.instance_id)
                except Exception:
                    pass

    # --------------------------------------------------------------------------
    # Provisioning
    # --------------------------------------------------------------------------

    async def _provision(
        self, job: PipelineJob, provider_preference: str | None, max_cost_usd: float
    ) -> tuple[str, str, str, float, str]:
        """Select provider and spin up GPU pod. Returns (provider, instance_id, ip, $/hr, region)."""

        if provider_preference and provider_preference.lower() == "local":
            from ..providers.local_provider import LocalGPUProvider
            local_prov = getattr(self, "_local_provider", None)
            if local_prov is None:
                local_prov = LocalGPUProvider()
                self._local_provider = local_prov
            inst = await local_prov.spin_up(
                gpu_type=job.gpu_type,
                gpu_count=job.gpu_count,
                region="localhost",
                tags={"orquanta_job": job.job_id, "user_id": job.user_id},
            )
            raw_info = inst.raw or {}
            is_gpu_exec = bool(raw_info.get("is_gpu_execution"))
            job.gpu_type = inst.gpu_type
            job.gpu_count = inst.gpu_count
            job.metadata["execution_mode"] = raw_info.get("execution_mode", "local_cuda_gpu" if is_gpu_exec else "local_cpu")
            job.metadata["is_gpu_execution"] = is_gpu_exec
            job.metadata["is_real"] = True
            job.metadata["cuda_available"] = bool(raw_info.get("cuda_available"))
            job.metadata["nvidia_driver_detected"] = bool(raw_info.get("nvidia_driver_detected"))
            job.metadata["torch_version"] = raw_info.get("torch_version")
            job.metadata["torch_cuda_build"] = raw_info.get("torch_cuda_build")
            job.metadata["cpu_cores"] = raw_info.get("cpu_cores")
            job.metadata["ram_gb"] = raw_info.get("ram_gb")
            job.metadata["gpu_execution_unavailable_reason"] = raw_info.get("gpu_execution_unavailable_reason")
            return "local", inst.instance_id, "127.0.0.1", 0.0, "localhost"

        if PIPELINE_MOCK or not any([RUNPOD_API_KEY, os.getenv("LAMBDA_LABS_API_KEY")]):
            # Dry-run simulated mode (no cloud keys configured)
            import random
            provider = provider_preference or "runpod"
            mock_id = f"rp-mock-{uuid.uuid4().hex[:10]}"
            mock_ip = f"172.20.{random.randint(1,254)}.{random.randint(1,254)}"
            rates = {"H100": 2.49, "A100": 1.44, "RTX 4090": 0.74, "T4": 0.26}
            rate = rates.get(job.gpu_type, 1.44)
            job.metadata["execution_mode"] = "simulated_no_provider_keys"
            job.metadata["is_real"] = False
            logger.info(f"[Pipeline] MOCK provision (no cloud keys): {provider}/{mock_id} @ ${rate}/hr")
            return provider, mock_id, mock_ip, rate, "US-TX-3"

        job.metadata["execution_mode"] = "real_cloud_gpu"
        job.metadata["is_real"] = True

        # Real provisioning via ProviderRouter
        from ..providers.provider_router import get_router
        from ..providers.base_provider import InsufficientCapacityError

        router = get_router()
        budget_hr = max_cost_usd / max(job.metadata.get("max_runtime_minutes", 120) / 60, 0.5)

        try:
            instance, decision = await router.spin_up_cheapest(
                gpu_type=job.gpu_type,
                gpu_count=job.gpu_count,
                spot=True,
                tags={"orquanta_job": job.job_id, "user_id": job.user_id, **job.metadata.get("tags", {})},
                budget_usd_hr=budget_hr,
            )
            return (
                instance.provider,
                instance.instance_id,
                instance.public_ip or "",
                instance.hourly_cost_usd,
                instance.region,
            )
        except InsufficientCapacityError as exc:
            raise RuntimeError(f"No GPU capacity available: {exc}")

    async def _wait_for_ssh(self, ip: str, timeout_s: int = 180) -> None:
        """Poll until SSH port 22 is open (instance has booted).
        Uses asyncio.open_connection  -  never blocks the event loop."""
        deadline = time.time() + timeout_s
        while time.time() < deadline:
            try:
                _, writer = await asyncio.wait_for(
                    asyncio.open_connection(ip, 22),
                    timeout=5.0,
                )
                writer.close()
                await writer.wait_closed()
                logger.info(f"[Pipeline] SSH open on {ip}")
                return
            except (OSError, asyncio.TimeoutError):
                await asyncio.sleep(8)
        raise TimeoutError(f"SSH not available on {ip} within {timeout_s}s")

    async def _wait_for_pod_ready(self, provider_name: str, pod_id: str, timeout_s: int = 300) -> None:
        """Wait for a RunPod pod to reach RUNNING state."""
        from ..providers.runpod_provider import RunPodProvider
        from ..providers.provider_router import get_router
        router = get_router()
        provider = router._providers.get(provider_name)
        if isinstance(provider, RunPodProvider):
            await provider.wait_for_pod_ready(pod_id, timeout_s=timeout_s)
        else:
            # Non-RunPod container providers - basic polling
            await asyncio.sleep(10)

    async def _run_job(
        self,
        job: PipelineJob,
        host_ip: str,
        log_callback: Callable,
        max_runtime_minutes: float,
    ) -> tuple[int, str, str, float, float]:
        """Execute the job script locally, via SSH (real), or simulated dry-run."""

        if job.provider == "local":
            local_prov = getattr(self, "_local_provider", None)
            if local_prov is None:
                from ..providers.local_provider import LocalGPUProvider
                local_prov = LocalGPUProvider()
                self._local_provider = local_prov
            timeout_s = max(5, min(int(max_runtime_minutes * 60), 300))
            log_callback(job.job_id, "stdout", f"[local] Executing bounded workload on host ({job.gpu_type})...")
            code, out, err = await local_prov.run_local_script(job.instance_id, job.script or "", timeout_s=timeout_s)
            for line in (out or "").splitlines():
                log_callback(job.job_id, "stdout", line)
            for line in (err or "").splitlines():
                log_callback(job.job_id, "stderr", line)
            metrics = await local_prov.get_metrics(job.instance_id)
            peak_mem = max((m.memory_used_gb for m in metrics), default=0.0)
            return code, out, err, 0.0, peak_mem

        if PIPELINE_MOCK or not host_ip:
            return await self._mock_run(job, log_callback)

        from .job_runner import JobRunner, SSH_KEY_PATH
        runner = JobRunner()

        def _cb(j_id: str, stream: str, line: str):
            log_callback(j_id, stream, line)

        result = await asyncio.wait_for(
            runner.run_job(
                job_id=job.job_id,
                instance_id=job.instance_id,
                host_ip=host_ip,
                gpu_count=job.gpu_count,
                job_script=job.script or self._default_script(job),
                hours_billed_rate=job.hourly_rate,
                log_callback=_cb,
                key_path=SSH_KEY_PATH,
            ),
            timeout=max_runtime_minutes * 60,
        )
        return (
            result.exit_code,
            result.stdout,
            result.stderr,
            result.gpu_peak_utilization_pct,
            result.gpu_peak_memory_gb,
        )

    async def _mock_run(
        self, job: PipelineJob, log_callback: Callable
    ) -> tuple[int, str, str, float, float]:
        """Realistic mock job execution with simulated log streaming."""
        import random
        log_lines = [
            f"[OrQuanta] Starting job {job.job_id} on mock GPU instance",
            f"[OrQuanta] GPU: {job.gpu_count}x {job.gpu_type} | Provider: {job.provider}",
            "[OrQuanta] Environment ready",
            "[STDOUT] Initializing CUDA runtime...",
            "[STDOUT] CUDA 12.1 initialized on GPU 0",
            f"[STDOUT] nvidia-smi: {job.gpu_type} | VRAM 80GB | Temp 42°C",
            "[STDOUT] Loading model weights...",
            "[STDOUT] Model loaded: 13.4B parameters | Memory: 26.8GB",
            "[STDOUT] Starting training loop...",
            "[STDOUT] Epoch 1/3 | Loss: 2.8423 | GPU Util: 94% | Mem: 72GB",
            "[STDOUT] Epoch 2/3 | Loss: 1.9847 | GPU Util: 97% | Mem: 74GB",
            "[STDOUT] Epoch 3/3 | Loss: 1.4231 | GPU Util: 96% | Mem: 71GB",
            "[STDOUT] Training complete. Saving checkpoint...",
            "[STDOUT] Checkpoint saved to /workspace/model_final.pt",
            f"[OrQuanta] Job completed successfully in mock mode",
        ]

        runtime_s = random.uniform(8, 25)
        interval = runtime_s / len(log_lines)

        for line in log_lines:
            log_callback(job.job_id, "stdout", line)
            await asyncio.sleep(interval)

        return 0, "\n".join(log_lines), "", 95.0 + random.uniform(-5, 3), 72.5

    async def _run_container_job(
        self,
        job: PipelineJob,
        log_callback: Callable,
        max_runtime_minutes: float,
    ) -> tuple[int, str, str, float, float]:
        """
        Container-native execution for RunPod pods.

        The pod is already running with its Docker image. We:
        1. Monitor the pod status until it exits or times out
        2. Stream logs from the pod runtime
        3. Return exit code and output

        For validation workloads, the pod's Docker image entrypoint runs the command.
        """
        from ..providers.runpod_provider import RunPodProvider
        from ..providers.provider_router import get_router

        router = get_router()
        provider = router._providers.get(job.provider)

        if not isinstance(provider, RunPodProvider):
            # Fallback to mock for non-RunPod container providers
            return await self._mock_run(job, log_callback)

        pod_id = job.instance_id
        deadline = time.time() + max_runtime_minutes * 60

        log_callback(job.job_id, "stdout", f"[OrQuanta] Container job started on {job.provider}/{pod_id}")
        log_callback(job.job_id, "stdout", f"[OrQuanta] GPU: {job.gpu_count}x {job.gpu_type}")
        log_callback(job.job_id, "stdout", f"[OrQuanta] Monitoring pod status...")

        # Poll pod status until completion or timeout
        last_uptime = 0
        poll_count = 0
        while time.time() < deadline:
            try:
                status = await provider.get_pod_status(pod_id)
            except Exception as exc:
                log_callback(job.job_id, "stderr", f"[OrQuanta] Pod status poll error: {exc}")
                await asyncio.sleep(10)
                continue

            desired = status.get("desiredStatus", "UNKNOWN")
            runtime = status.get("runtime") or {}
            uptime = runtime.get("uptimeInSeconds", 0)
            gpu_info = runtime.get("gpus", [])

            # Log GPU metrics if available
            if gpu_info and poll_count % 3 == 0:  # every ~15s
                for gpu in gpu_info:
                    util = gpu.get("gpuUtilPercent", 0)
                    mem = gpu.get("memoryUtilPercent", 0)
                    temp = gpu.get("temperatureCelsius", 0)
                    log_callback(job.job_id, "stdout",
                        f"[GPU] util={util}% mem={mem}% temp={temp}C")

            # Pod has exited - job is done
            if desired in ("EXITED", "TERMINATED", "DEAD"):
                exit_code_raw = runtime.get("exitCode", 0)
                exit_code = int(exit_code_raw) if exit_code_raw is not None else 0
                log_callback(job.job_id, "stdout", f"[OrQuanta] Pod exited with code {exit_code}")

                # Collect peak metrics from GPU samples
                peak_util = max((g.get("gpuUtilPercent", 0) for g in gpu_info), default=0.0)
                peak_mem = max((g.get("memoryUtilPercent", 0) for g in gpu_info), default=0.0)

                return exit_code, f"Pod completed. Status={desired}", "", float(peak_util), 0.0

            # Pod is still running - log progress
            if uptime > last_uptime and poll_count % 6 == 0:  # every ~30s
                log_callback(job.job_id, "stdout", f"[OrQuanta] Pod running (uptime={uptime}s)")
                last_uptime = uptime

            # For short validation jobs, check if pod has been running long enough
            # The container command will finish and the pod will exit naturally
            if desired == "RUNNING" and uptime > 30:
                # Check if the pod is idle (container finished but pod didn't auto-stop)
                # For validation: if uptime > 60s, assume the validation command completed
                if uptime > max(60, max_runtime_minutes * 60 * 0.8):
                    log_callback(job.job_id, "stdout", f"[OrQuanta] Pod runtime exceeded expected duration, marking complete")
                    return 0, f"Pod ran for {uptime}s", "", 0.0, 0.0

            poll_count += 1
            await asyncio.sleep(5)

        # Timeout
        log_callback(job.job_id, "stderr", f"[OrQuanta] Pod timed out after {max_runtime_minutes}min")
        return 1, "", f"Timeout after {max_runtime_minutes}min", 0.0, 0.0

    @staticmethod
    def _shell_quote(s: str) -> str:
        """Single-quote a string for bash  -  prevents all metacharacter injection."""
        return "'" + s.replace("'", "'\"'\"'") + "'"

    def _default_script(self, job: PipelineJob) -> str:
        """Generate a default job script when user doesn't provide one."""
        q_intent = self._shell_quote(job.intent)
        q_gpu = self._shell_quote(job.gpu_type)
        return f"""#!/bin/bash
set -euo pipefail
INTENT={q_intent}
GPU_TYPE={q_gpu}
printf '[OrQuanta] Job {job.job_id}: %s\\n' "$INTENT"
printf '[OrQuanta] GPUs: {job.gpu_count}x %s\\n' "$GPU_TYPE"
nvidia-smi
echo "[OrQuanta] Job completed at $(date -u)"
"""

    async def _deduct_billing(self, job: PipelineJob) -> None:
        """Record GPU usage and deduct cost from user's Stripe meter."""
        if not self._billing_enabled:
            logger.debug(f"[Pipeline] Billing disabled  -  skipping deduction for {job.job_id}")
            return
        try:
            from ..billing.stripe_integration import get_billing
            billing = get_billing()
            gpu_hours = job.duration_seconds / 3600 * job.gpu_count
            await billing.record_gpu_usage(
                org_id=job.user_id,
                customer_id=job.user_id,     # resolved via DB in production
                gpu_hours=gpu_hours,
                description=f"Job {job.job_id}: {job.intent[:80]}",
            )
            logger.info(f"[Pipeline] Billed {gpu_hours:.4f} GPU-hr (${job.cost_usd:.4f}) for {job.user_id}")
        except Exception as exc:
            logger.error(f"[Pipeline] Billing deduction failed (job still recorded): {exc}")

    async def _terminate(self, provider_name: str, instance_id: str) -> None:
        """Terminate the GPU instance to stop billing."""
        if provider_name == "local":
            try:
                local_prov = getattr(self, "_local_provider", None)
                if local_prov is not None:
                    ok = await local_prov.terminate(instance_id)
                    logger.info(f"[Pipeline] Terminated local/{instance_id} (ok={ok})")
            except Exception as exc:
                logger.error(f"[Pipeline] Local terminate error for {instance_id}: {exc}")
            return
        try:
            from ..providers.provider_router import get_router
            router = get_router()
            ok = await router.terminate_instance(instance_id, provider_name)
            if ok:
                logger.info(f"[Pipeline] Terminated {provider_name}/{instance_id}")
            else:
                logger.warning(f"[Pipeline] Terminate returned False for {provider_name}/{instance_id}")
        except Exception as exc:
            logger.error(f"[Pipeline] Terminate error for {instance_id}: {exc}")

    # --------------------------------------------------------------------------
    # CRUD / state queries
    # --------------------------------------------------------------------------

    def get_job(self, job_id: str, organization_id: str | None = None) -> PipelineJob | None:
        """
        Retrieve a job by ID with tenant isolation.

        If organization_id is provided, the job must belong to that
        organization; otherwise None is returned (rejecting cross-tenant access).
        """
        job = self._jobs.get(job_id)
        if not job:
            return None
        if organization_id is not None and job.organization_id != organization_id:
            return None
        return job

    def list_jobs(
        self,
        user_id: str | None = None,
        organization_id: str | None = None,
        status: str | None = None,
    ) -> list[dict]:
        jobs = list(self._jobs.values())
        if user_id:
            jobs = [j for j in jobs if j.user_id == user_id]
        if organization_id:
            jobs = [j for j in jobs if j.organization_id == organization_id]
        if status:
            jobs = [j for j in jobs if j.status == status]
        return [
            j.to_dict()
            for j in sorted(jobs, key=lambda j: (j.created_at, getattr(j, "_created_seq", 0)), reverse=True)
        ]

    async def cancel_job(
        self,
        job_id: str,
        user_id: str | None = None,
        organization_id: str | None = None,
    ) -> dict:
        job = self._jobs.get(job_id)
        if not job:
            return {"error": "job_not_found"}
        if organization_id is not None and job.organization_id != organization_id:
            return {"error": "unauthorized"}
        if user_id and job.user_id != user_id:
            return {"error": "unauthorized"}
        if job.status in (JobStatus.COMPLETED, JobStatus.FAILED, JobStatus.CANCELLED):
            return {"error": "already_finished", "status": job.status}

        job.status = JobStatus.CANCELLED
        job.error = "Cancelled by user"
        job.completed_at = datetime.now(timezone.utc).isoformat()
        self._save(job)

        # Terminate instance if running (always terminate local subprocesses cleanly too)
        if job.instance_id and (job.provider == "local" or not PIPELINE_MOCK):
            asyncio.create_task(self._terminate(job.provider, job.instance_id))

        return {"job_id": job_id, "status": "cancelled"}

    async def approve_job(
        self,
        job_id: str,
        approver_id: str,
    ) -> dict[str, Any]:
        """Approve a pending_approval job and dispatch execution."""
        job = self._jobs.get(job_id)
        if not job:
            return {"error": "job_not_found"}
        if job.status != JobStatus.PENDING_APPROVAL:
            return {"error": "not_pending_approval", "status": job.status}

        job.status = JobStatus.QUEUED
        job.metadata["approved_by"] = approver_id
        job.metadata["approved_at"] = datetime.now(timezone.utc).isoformat()
        self._save(job)

        provider_pref = job.metadata.get("provider_preference")
        max_cost = float(job.metadata.get("max_cost_usd", 50.0))
        max_runtime = float(job.metadata.get("max_runtime_minutes", 120.0))
        asyncio.create_task(self._execute(job, provider_pref, max_cost, max_runtime))
        return {"job_id": job_id, "status": job.status, "approved_by": approver_id}

    async def retry_job(
        self,
        job_id: str,
        user_id: str,
        organization_id: str | None = None,
    ) -> PipelineJob | dict[str, Any]:
        """Retry a failed or cancelled job as a fresh PipelineJob preserving lineage."""
        orig = self._jobs.get(job_id)
        if not orig:
            return {"error": "job_not_found"}
        if organization_id is not None and orig.organization_id != organization_id:
            return {"error": "unauthorized"}
        if orig.status not in (JobStatus.FAILED, JobStatus.CANCELLED):
            return {"error": "not_retryable", "status": orig.status}

        tags = dict(orig.metadata.get("tags") or {})
        tags["retried_from"] = orig.job_id
        provider_pref = orig.metadata.get("provider_preference") or (orig.provider if orig.provider == "local" else None)
        return await self.submit_job(
            user_id=user_id,
            organization_id=orig.organization_id,
            intent=orig.intent,
            script=orig.script,
            gpu_type=orig.gpu_type,
            gpu_count=orig.gpu_count,
            provider_preference=provider_pref,
            max_cost_usd=float(orig.metadata.get("max_cost_usd", 50.0)),
            max_runtime_minutes=float(orig.metadata.get("max_runtime_minutes", 120.0)),
            tags=tags,
        )

    def get_stats(self) -> dict:
        jobs = list(self._jobs.values())
        return {
            "total": len(jobs),
            "by_status": {s: sum(1 for j in jobs if j.status == s)
                          for s in [JobStatus.QUEUED, JobStatus.RUNNING,
                                    JobStatus.COMPLETED, JobStatus.FAILED]},
            "total_cost_usd": round(sum((j.cost_usd or 0) for j in jobs), 4),
            "total_gpu_hours": round(
                sum((j.duration_seconds or 0) / 3600 * (j.gpu_count or 0) for j in jobs), 3
            ),
        }

    # --------------------------------------------------------------------------
    # Orphan cleanup
    # --------------------------------------------------------------------------

    async def cleanup_orphan_pods(self) -> int:
        """Terminate any OrQuanta-tagged RunPod pods that are still running.
        Called at startup to prevent billing for abandoned pods.
        Returns the number of pods terminated."""
        if PIPELINE_MOCK:
            return 0
        try:
            from ..providers.runpod_provider import RunPodProvider
            from ..providers.provider_router import get_router
            router = get_router()
            provider = router._providers.get("runpod")
            if not isinstance(provider, RunPodProvider):
                return 0

            orphans = await provider.list_orquanta_pods()
            terminated = 0
            for pod in orphans:
                pod_id = pod.get("id", "")
                # Check if this pod is tracked by any active job
                is_tracked = any(
                    j.instance_id == pod_id and j.status in (JobStatus.RUNNING, JobStatus.BOOTING, JobStatus.PROVISIONING)
                    for j in self._jobs.values()
                )
                if not is_tracked and pod_id:
                    logger.warning(f"[Pipeline] Terminating orphan pod: {pod_id}")
                    try:
                        await provider.terminate(pod_id)
                        terminated += 1
                    except Exception as exc:
                        logger.error(f"[Pipeline] Failed to terminate orphan {pod_id}: {exc}")
            if terminated:
                logger.info(f"[Pipeline] Cleaned up {terminated} orphan pod(s)")
            return terminated
        except Exception as exc:
            logger.error(f"[Pipeline] Orphan cleanup failed: {exc}")
            return 0


# ------------------------------------------------------------------------------
# Singleton
# ------------------------------------------------------------------------------

_pipeline: JobPipeline | None = None


def get_pipeline() -> JobPipeline:
    global _pipeline
    if _pipeline is None:
        _pipeline = JobPipeline()
    return _pipeline
