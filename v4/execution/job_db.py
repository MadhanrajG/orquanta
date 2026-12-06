"""
OrQuanta — Job Database Service
================================
Synchronous (psycopg2/sqlite) job persistence layer used by Celery workers.
Celery workers are synchronous processes — they cannot use asyncio/asyncpg.
This module provides the same operations as JobRepo but over a sync connection.

The FastAPI layer continues to use the async JobRepo (repositories.py).
Both read/write the same PostgreSQL table — PostgreSQL is the single source of truth.
"""
from __future__ import annotations

import json
import logging
import os

from ..database.dsn import libpq_dsn as _libpq_dsn
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

logger = logging.getLogger("orquanta.execution.job_db")

DATABASE_URL = os.getenv("DATABASE_URL", "")
USE_PG = DATABASE_URL.startswith((
    "postgresql://",
    "postgres://",
    "postgresql+asyncpg://",
    "postgresql+psycopg2://",
    "postgresql+psycopg://",
))
_DB_FILE = os.getenv("ORQUANTA_SQLITE_PATH", "./orquanta_local.db")


def _get_conn():
    if USE_PG:
        from ..database.pg_pool import get_pooled_connection
        return get_pooled_connection(DATABASE_URL)
    import sqlite3
    conn = sqlite3.connect(_DB_FILE)
    conn.row_factory = sqlite3.Row
    return conn


PH = "%s" if USE_PG else "?"


# ---------------------------------------------------------------------------
# Job state transitions (strict machine)
# ---------------------------------------------------------------------------

VALID_TRANSITIONS: dict[str, set[str]] = {
    "queued":           {"provisioning", "cancelled", "failed"},
    "provisioning":     {"booting", "running", "failed", "cancelled"},
    "booting":          {"running", "failed", "cancelled"},
    "running":          {"completing", "completed", "failed", "cancelled"},
    "completing":       {"completed", "failed"},
    "completed":        set(),   # Terminal — no further transitions
    "failed":           set(),   # Terminal — no further transitions
    "cancelled":        set(),   # Terminal — no further transitions
}

PENDING_APPROVAL_TRANSITIONS: set[str] = {"queued", "cancelled", "failed"}


def validate_transition(current: str, next_status: str) -> bool:
    if current == "pending_approval":
        return next_status in PENDING_APPROVAL_TRANSITIONS
    allowed = VALID_TRANSITIONS.get(current, set())
    return next_status in allowed


# ---------------------------------------------------------------------------
# Core operations
# ---------------------------------------------------------------------------


def daily_incurred_spend_usd(organization_id: str | None) -> float:
    """Sum of ``cost_incurred_usd`` for an org's jobs created today (UTC).

    This is ACTUAL incurred cost from the job ledger (real spend already
    recorded), distinct from the budget gate's forward projection. Returns 0.0
    on any error or when no org is supplied — never raises.
    """
    if not organization_id:
        return 0.0
    today = datetime.now(timezone.utc).date().isoformat()
    conn = None
    try:
        conn = _get_conn()
        cur = conn.cursor()
        if USE_PG:
            cur.execute(
                "SELECT COALESCE(SUM(cost_incurred_usd), 0) FROM jobs "
                "WHERE organization_id = %s AND created_at::date = %s",
                (organization_id, today),
            )
        else:
            cur.execute(
                "SELECT COALESCE(SUM(cost_incurred_usd), 0) FROM jobs "
                "WHERE organization_id = ? AND substr(created_at, 1, 10) = ?",
                (organization_id, today),
            )
        row = cur.fetchone()
        cur.close()
        return float(row[0] or 0.0)
    except Exception as exc:  # noqa: BLE001
        logger.warning("[JobDB] daily_incurred_spend_usd failed: %s", exc)
        return 0.0
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass

def get_job(job_id: str, organization_id: str | None = None) -> dict | None:
    """Fetch a job row by ID. Organization scope is mandatory for tenant isolation."""
    # ── Fail-closed: organization scope mandatory ─────────────────────────
    if organization_id is None:
        logger.warning(f"[JobDB] get_job: missing organization_id for job {job_id}")
        return None

    conn = _get_conn()
    try:
        cur = conn.cursor()
        cur.execute(f"SELECT * FROM jobs WHERE id = {PH} AND organization_id = {PH}", (job_id, organization_id))
        row = cur.fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def get_job_raw(job_id: str) -> dict | None:
    """
    Internal lookup: fetch a job row by ID without tenant scope.

    USE ONLY for initial lookups where organization_id is not yet known
    (e.g., worker task startup, reconciler). The returned org_id must be
    used for all subsequent mutations via get_job() / update_job_status().
    Not for tenant-isolated access — callers must verify organization_id
    against the authenticated context before mutating.
    """
    conn = _get_conn()
    try:
        cur = conn.cursor()
        cur.execute(f"SELECT * FROM jobs WHERE id = {PH}", (job_id,))
        row = cur.fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def create_job(
    intent: str,
    gpu_type: str,
    gpu_count: int,
    user_id: str,
    organization_id: str,
    script: str = "",
    provider: str | None = None,
    max_cost_usd: float = 50.0,
    max_runtime_minutes: int = 120,
    idempotency_key: str | None = None,
    metadata: dict | None = None,
    goal_id: str | None = None,
    initial_status: str = "queued",
) -> dict:
    """
    Insert a new job row with initial_status (default 'queued').
    Uses idempotency_key to prevent duplicate creation on retry.
    Returns the job dict (existing or newly created).
    """
    idem_key = idempotency_key or str(uuid.uuid4())
    job_id = str(uuid.uuid4())
    now = datetime.now(timezone.utc).isoformat()
    safe_status = initial_status if (initial_status == "pending_approval" or initial_status in VALID_TRANSITIONS) else "queued"

    conn = _get_conn()
    try:
        cur = conn.cursor()

        # Check idempotency — return existing job only within the SAME tenant.
        # Scoping by organization_id prevents a cross-org key collision from
        # returning another tenant's job.
        cur.execute(
            f"SELECT * FROM jobs WHERE idempotency_key = {PH} AND organization_id = {PH}",
            (idem_key, organization_id),
        )
        existing = cur.fetchone()
        if existing:
            logger.info(f"[JobDB] Idempotent create: job {dict(existing).get('id')} already exists for key {idem_key}")
            return dict(existing)

        meta_json = json.dumps(metadata or {})
        if USE_PG:
            cur.execute(
                """INSERT INTO jobs
                   (id, organization_id, user_id, goal_id, intent, gpu_type, gpu_count,
                    provider, max_cost_usd, max_runtime_minutes, priority_score, status, script,
                    idempotency_key, metadata, created_at, retry_count, cost_incurred_usd, artifacts)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,0.5,%s,%s,%s,%s::jsonb,%s,0,0,'[]'::jsonb)
                   RETURNING *""",
                (job_id, organization_id, user_id, goal_id, intent, gpu_type, gpu_count,
                 provider, max_cost_usd, max_runtime_minutes, safe_status, script,
                 idem_key, meta_json, now),
            )
            row = cur.fetchone()
        else:
            cur.execute(
                """INSERT INTO jobs
                   (id, organization_id, user_id, goal_id, intent, gpu_type, gpu_count,
                    provider, max_cost_usd, max_runtime_minutes, priority_score, status, script,
                    idempotency_key, metadata, created_at, retry_count, cost_incurred_usd, artifacts)
                   VALUES (?,?,?,?,?,?,?,?,?,?,0.5,?,?,?,?,?,0,0,'[]')""",
                (job_id, organization_id, user_id, goal_id, intent, gpu_type, gpu_count,
                 provider, max_cost_usd, max_runtime_minutes, safe_status, script,
                 idem_key, meta_json, now),
            )
            cur.execute("SELECT * FROM jobs WHERE id = ?", (job_id,))
            row = cur.fetchone()

        conn.commit()
        job = dict(row)
        logger.info(f"[JobDB] Created job {job_id} status={safe_status}")
        return job
    except Exception as exc:
        conn.rollback()
        logger.error(f"[JobDB] create_job failed: {exc}")
        raise
    finally:
        conn.close()


def update_job_status(
    job_id: str,
    new_status: str,
    *,
    celery_task_id: str | None = None,
    provider_job_id: str | None = None,
    region: str | None = None,
    hourly_rate_usd: float | None = None,
    exit_code: int | None = None,
    cost_usd: float | None = None,
    duration_seconds: float | None = None,
    failure_reason: str | None = None,
    gpu_peak_util_pct: float | None = None,
    gpu_peak_mem_gb: float | None = None,
    increment_retry: bool = False,
    allow_retry_requeue: bool = False,
    worker_id: str | None = None,
    expected_generation: int | None = None,
    organization_id: str | None = None,
) -> bool:
    """
    Atomic status update with state machine validation and fencing.

    Returns True if the update was applied, False if rejected
    (invalid transition, not found, tenant mismatch, ownership violation,
    or generation/stale-worker rejection).
    """
    # ── Fail-closed: all fencing context is mandatory ─────────────────────
    # Missing worker identity, generation token, or organization scope means
    # the caller cannot prove authorization. Reject rather than proceed
    # with unscoped or unfenced database access.
    if worker_id is None or expected_generation is None or organization_id is None:
        logger.warning(
            f"[JobDB] update_status: missing fencing context for job {job_id} "
            f"(worker_id={worker_id is not None}, expected_generation={expected_generation is not None}, "
            f"organization_id={organization_id is not None})"
        )
        return False

    conn = _get_conn()
    try:
        cur = conn.cursor()

        # Read current row under lock with tenant scope.
        if USE_PG:
            if organization_id is not None:
                cur.execute(
                    "SELECT status, retry_count, celery_task_id, lease_generation, organization_id "
                    "FROM jobs WHERE id = %s AND organization_id = %s FOR UPDATE",
                    (job_id, organization_id),
                )
            else:
                cur.execute(
                    "SELECT status, retry_count, celery_task_id, lease_generation, organization_id "
                    "FROM jobs WHERE id = %s FOR UPDATE",
                    (job_id,),
                )
        else:
            if organization_id is not None:
                cur.execute(
                    "SELECT status, retry_count, celery_task_id, lease_generation, organization_id "
                    "FROM jobs WHERE id = ? AND organization_id = ?",
                    (job_id, organization_id),
                )
            else:
                cur.execute(
                    "SELECT status, retry_count, celery_task_id, lease_generation, organization_id "
                    "FROM jobs WHERE id = ?",
                    (job_id,),
                )
        row = cur.fetchone()
        if not row:
            logger.warning(f"[JobDB] update_status: job {job_id} not found (tenant scope applied)")
            return False

        current = dict(row)
        current_status = current["status"]

        # ── Tenant isolation ──
        if organization_id is not None and current.get("organization_id") != organization_id:
            logger.warning(
                f"[JobDB] Cross-tenant update blocked: job={job_id} "
                f"job_org={current.get('organization_id')} requester_org={organization_id}"
            )
            return False

        # ── State machine validation ──
        requeue_allowed = (
            allow_retry_requeue
            and current_status == "provisioning"
            and new_status == "queued"
        )
        if not requeue_allowed and not validate_transition(current_status, new_status):
            logger.warning(
                f"[JobDB] Invalid transition {current_status} → {new_status} for job {job_id}. Skipping."
            )
            return False

        # ── Ownership (worker identity) enforcement ──
        if worker_id is not None:
            recorded_task_id = current.get("celery_task_id")
            if recorded_task_id is not None and recorded_task_id != worker_id:
                logger.warning(
                    f"[JobDB] Stale worker mutation blocked: job={job_id} "
                    f"recorded_worker={recorded_task_id} requesting_worker={worker_id}"
                )
                return False

        # ── Fencing: generation token validation ──
        if expected_generation is not None:
            current_gen = current.get("lease_generation") or 0
            if current_gen != expected_generation:
                logger.warning(
                    f"[JobDB] Stale generation mutation blocked: job={job_id} "
                    f"expected={expected_generation} current={current_gen}"
                )
                return False

        now = datetime.now(timezone.utc).isoformat()
        updates: dict[str, Any] = {"status": new_status}

        if celery_task_id:
            updates["celery_task_id"] = celery_task_id
        if provider_job_id:
            updates["provider_job_id"] = provider_job_id
        if region:
            updates["region"] = region
        if hourly_rate_usd is not None:
            updates["hourly_rate_usd"] = hourly_rate_usd
        if exit_code is not None:
            updates["exit_code"] = exit_code
        if cost_usd is not None:
            updates["cost_incurred_usd"] = cost_usd
        if duration_seconds is not None:
            updates["duration_seconds"] = duration_seconds
        if failure_reason:
            updates["failure_reason"] = failure_reason
        if gpu_peak_util_pct is not None:
            updates["gpu_peak_util_pct"] = gpu_peak_util_pct
        if gpu_peak_mem_gb is not None:
            updates["gpu_peak_mem_gb"] = gpu_peak_mem_gb
        if increment_retry:
            updates["retry_count"] = (current.get("retry_count") or 0) + 1
        if new_status in ("provisioning", "running") and "started_at" not in updates:
            updates["started_at"] = now
        if new_status in ("completed", "failed", "cancelled"):
            updates["completed_at"] = now

        set_clause = ", ".join(f"{k} = {PH}" for k in updates)
        values = list(updates.values()) + [job_id]

        if USE_PG:
            cur.execute(f"UPDATE jobs SET {set_clause} WHERE id = %s", values)
        else:
            cur.execute(f"UPDATE jobs SET {set_clause} WHERE id = ?", values)

        conn.commit()
        logger.info(f"[JobDB] Job {job_id}: {current_status} → {new_status}")
        return True
    except Exception as exc:
        conn.rollback()
        logger.error(f"[JobDB] update_status failed for {job_id}: {exc}")
        raise
    finally:
        conn.close()


def append_job_event(
    job_id: str,
    event_type: str,
    message: str = "",
    status: str | None = None,
    payload: dict | None = None,
    agent: str = "pipeline",
) -> None:
    """Append an immutable event to the job_events audit log."""
    conn = _get_conn()
    try:
        cur = conn.cursor()
        payload_json = json.dumps(payload or {})
        now = datetime.now(timezone.utc).isoformat()
        if USE_PG:
            cur.execute(
                """INSERT INTO job_events (job_id, event_type, status, message, payload, agent, created_at)
                   VALUES (%s, %s, %s, %s, %s::jsonb, %s, %s)""",
                (job_id, event_type, status, message, payload_json, agent, now),
            )
        else:
            cur.execute(
                """INSERT INTO job_events (job_id, event_type, status, message, payload, agent, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (job_id, event_type, status, message, payload_json, agent, now),
            )
        conn.commit()
    except Exception as exc:
        logger.warning(f"[JobDB] append_job_event failed (non-fatal): {exc}")
    finally:
        conn.close()


def insert_outbox_event(
    aggregate_type: str,
    aggregate_id: str,
    event_type: str,
    payload: dict,
) -> None:
    """
    Insert a transactional outbox event.
    Call this in the same DB transaction as the job state change to ensure
    the Celery task is eventually published even if the process crashes.
    """
    conn = _get_conn()
    try:
        cur = conn.cursor()
        payload_json = json.dumps(payload)
        now = datetime.now(timezone.utc).isoformat()
        if USE_PG:
            cur.execute(
                """INSERT INTO outbox_events (aggregate_type, aggregate_id, event_type, payload, created_at)
                   VALUES (%s, %s, %s, %s::jsonb, %s)""",
                (aggregate_type, aggregate_id, event_type, payload_json, now),
            )
        else:
            cur.execute(
                """INSERT INTO outbox_events (aggregate_type, aggregate_id, event_type, payload, created_at)
                   VALUES (?, ?, ?, ?, ?)""",
                (aggregate_type, aggregate_id, event_type, payload_json, now),
            )
        conn.commit()
    except Exception as exc:
        logger.warning(f"[JobDB] insert_outbox_event failed (non-fatal): {exc}")
    finally:
        conn.close()


def update_job_heartbeat(
    job_id: str,
    worker_id: str | None = None,
    lease_minutes: int = 5,
    expected_generation: int | None = None,
    organization_id: str | None = None,
) -> bool:
    """
    Renew the worker lease on a running job.

    Sets last_heartbeat = now and worker_lease_expiry = now + lease_minutes.
    Requires worker identity, expected generation, and organization scope.
    Rejects if any fencing context is missing.

    Returns True if the lease was renewed, False if the job is missing,
    terminal, owned by a different worker, or generation mismatch.
    """
    # ── Fail-closed: all fencing context is mandatory ─────────────────────
    if worker_id is None or expected_generation is None or organization_id is None:
        logger.warning(
            f"[JobDB] update_job_heartbeat: missing fencing context for job {job_id}"
        )
        return False

    conn = _get_conn()
    try:
        cur = conn.cursor()

        if USE_PG:
            if organization_id is not None:
                cur.execute(
                    "SELECT status, celery_task_id, lease_generation FROM jobs WHERE id = %s AND organization_id = %s FOR UPDATE",
                    (job_id, organization_id),
                )
            else:
                cur.execute(
                    "SELECT status, celery_task_id, lease_generation FROM jobs WHERE id = %s FOR UPDATE",
                    (job_id,),
                )
        else:
            if organization_id is not None:
                cur.execute(
                    "SELECT status, celery_task_id, lease_generation FROM jobs WHERE id = ? AND organization_id = ?",
                    (job_id, organization_id),
                )
            else:
                cur.execute(
                    "SELECT status, celery_task_id, lease_generation FROM jobs WHERE id = ?",
                    (job_id,),
                )
        row = cur.fetchone()
        if not row:
            return False

        current = dict(row)
        if current["status"] in ("completed", "failed", "cancelled"):
            return False

        # Guard against lease theft: only the worker that provisioned the job
        # (recorded as celery_task_id) may renew its lease.
        if worker_id is not None:
            recorded_task_id = current.get("celery_task_id")
            if recorded_task_id is not None and recorded_task_id != worker_id:
                logger.warning(
                    f"[JobDB] Heartbeat lease theft attempt: job={job_id} "
                    f"recorded_worker={recorded_task_id} requesting_worker={worker_id}"
                )
                return False

        # Fencing: reject stale workers holding an outdated generation token.
        if expected_generation is not None:
            current_gen = current.get("lease_generation") or 0
            if current_gen != expected_generation:
                logger.warning(
                    f"[JobDB] Stale generation heartbeat rejected: job={job_id} "
                    f"expected={expected_generation} current={current_gen}"
                )
                return False

        now = datetime.now(timezone.utc)
        expiry = now + timedelta(minutes=lease_minutes)
        now_iso = now.isoformat()
        expiry_iso = expiry.isoformat()

        if USE_PG:
            cur.execute(
                """UPDATE jobs
                   SET last_heartbeat = %s, worker_lease_expiry = %s
                   WHERE id = %s""",
                (now_iso, expiry_iso, job_id),
            )
        else:
            cur.execute(
                """UPDATE jobs
                   SET last_heartbeat = ?, worker_lease_expiry = ?
                   WHERE id = ?""",
                (now_iso, expiry_iso, job_id),
            )

        conn.commit()
        return True
    except Exception as exc:
        conn.rollback()
        logger.warning(f"[JobDB] update_job_heartbeat failed for {job_id}: {exc}")
        return False
    finally:
        conn.close()


def increment_lease_generation(
    job_id: str,
    worker_id: str | None = None,
    organization_id: str | None = None,
) -> int | None:
    """
    Atomically increment the lease_generation fencing token on a job.

    Only the worker that owns the job (celery_task_id matches worker_id) may
    increment the generation. Returns the new generation value, or None if the
    job is missing, terminal, or owned by a different worker (lease theft).
    """
    # ── Fail-closed: worker identity and organization scope mandatory ─────
    if worker_id is None or organization_id is None:
        logger.warning(
            f"[JobDB] increment_lease_generation: missing fencing context for job {job_id}"
        )
        return None

    conn = _get_conn()
    try:
        cur = conn.cursor()

        if USE_PG:
            if organization_id is not None:
                cur.execute(
                    "SELECT status, celery_task_id, lease_generation FROM jobs WHERE id = %s AND organization_id = %s FOR UPDATE",
                    (job_id, organization_id),
                )
            else:
                cur.execute(
                    "SELECT status, celery_task_id, lease_generation FROM jobs WHERE id = %s FOR UPDATE",
                    (job_id,),
                )
        else:
            if organization_id is not None:
                cur.execute(
                    "SELECT status, celery_task_id, lease_generation FROM jobs WHERE id = ? AND organization_id = ?",
                    (job_id, organization_id),
                )
            else:
                cur.execute(
                    "SELECT status, celery_task_id, lease_generation FROM jobs WHERE id = ?",
                    (job_id,),
                )
        row = cur.fetchone()
        if not row:
            return None

        current = dict(row)
        if current["status"] in ("completed", "failed", "cancelled"):
            return None

        if worker_id is not None:
            recorded_task_id = current.get("celery_task_id")
            if recorded_task_id is not None and recorded_task_id != worker_id:
                logger.warning(
                    f"[JobDB] Lease generation theft attempt: job={job_id} "
                    f"recorded_worker={recorded_task_id} requesting_worker={worker_id}"
                )
                return None

        current_gen = current.get("lease_generation") or 0
        new_gen = current_gen + 1

        if USE_PG:
            cur.execute(
                "UPDATE jobs SET lease_generation = %s WHERE id = %s",
                (new_gen, job_id),
            )
        else:
            cur.execute(
                "UPDATE jobs SET lease_generation = ? WHERE id = ?",
                (new_gen, job_id),
            )

        conn.commit()
        return new_gen
    except Exception as exc:
        conn.rollback()
        logger.warning(f"[JobDB] increment_lease_generation failed for {job_id}: {exc}")
        return None
    finally:
        conn.close()


def claim_job_lease(
    job_id: str,
    worker_id: str | None = None,
    expected_generation: int | None = None,
    lease_minutes: int = 5,
    organization_id: str | None = None,
) -> int | None:
    """
    Claim or renew a worker lease with fencing-token protection.

    Atomically:
      1. Validates the job exists and is non-terminal.
      2. If the lease is still active (worker_lease_expiry is set and not expired),
         validates worker_id matches celery_task_id (ownership) — a different
         worker cannot steal an active lease.
      3. If the lease is expired (worker_lease_expiry is NULL or < now), allows
         any worker to claim — updates celery_task_id to the new worker_id.
         This enables safe worker takeover after a crash/lease expiry.
      4. Validates expected_generation matches current lease_generation (fencing)
         — always enforced, regardless of lease expiry.
      5. Increments lease_generation by 1.
      6. Sets last_heartbeat and worker_lease_expiry.

    Returns the new generation value, or None if rejected.
    """
    # ── Fail-closed: all fencing context is mandatory ─────────────────────
    if worker_id is None or expected_generation is None or organization_id is None:
        logger.warning(
            f"[JobDB] claim_job_lease: missing fencing context for job {job_id}"
        )
        return None

    conn = _get_conn()
    try:
        cur = conn.cursor()

        if USE_PG:
            if organization_id is not None:
                cur.execute(
                    "SELECT status, celery_task_id, lease_generation, worker_lease_expiry FROM jobs WHERE id = %s AND organization_id = %s FOR UPDATE",
                    (job_id, organization_id),
                )
            else:
                cur.execute(
                    "SELECT status, celery_task_id, lease_generation, worker_lease_expiry FROM jobs WHERE id = %s FOR UPDATE",
                    (job_id,),
                )
        else:
            if organization_id is not None:
                cur.execute(
                    "SELECT status, celery_task_id, lease_generation, worker_lease_expiry FROM jobs WHERE id = ? AND organization_id = ?",
                    (job_id, organization_id),
                )
            else:
                cur.execute(
                    "SELECT status, celery_task_id, lease_generation, worker_lease_expiry FROM jobs WHERE id = ?",
                    (job_id,),
                )
        row = cur.fetchone()
        if not row:
            return None

        current = dict(row)
        if current["status"] in ("completed", "failed", "cancelled"):
            return None

        # ── Ownership / takeover logic ─────────────────────────────────────
        # Determine if the current lease is expired (or never established).
        lease_expiry_raw = current.get("worker_lease_expiry")
        lease_expired = True
        if lease_expiry_raw is not None:
            # Parse the expiry timestamp for comparison.
            try:
                expiry_dt = datetime.fromisoformat(str(lease_expiry_raw).replace("Z", "+00:00"))
                if expiry_dt.tzinfo is None:
                    expiry_dt = expiry_dt.replace(tzinfo=timezone.utc)
                lease_expired = expiry_dt < datetime.now(timezone.utc)
            except Exception:
                # If we can't parse the expiry, treat as expired (safe fallback).
                lease_expired = True

        if worker_id is not None and not lease_expired:
            # Lease is active — only the owning worker may renew.
            recorded_task_id = current.get("celery_task_id")
            if recorded_task_id is not None and recorded_task_id != worker_id:
                logger.warning(
                    f"[JobDB] Lease claim theft attempt: job={job_id} "
                    f"recorded_worker={recorded_task_id} requesting_worker={worker_id}"
                )
                return None
        elif worker_id is not None and lease_expired:
            # Lease expired — takeover permitted: transfer ownership to new worker.
            # Update celery_task_id so the new worker becomes the recorded owner.
            pass  # ownership transfer handled in the UPDATE below

        # ── Fencing: always enforce expected_generation ────────────────────
        current_gen = current.get("lease_generation") or 0
        if current_gen != expected_generation:
            logger.warning(
                f"[JobDB] Stale generation on job={job_id}: "
                f"expected={expected_generation} current={current_gen}"
            )
            return None

        new_gen = current_gen + 1
        now = datetime.now(timezone.utc)
        expiry = now + timedelta(minutes=lease_minutes)
        now_iso = now.isoformat()
        expiry_iso = expiry.isoformat()

        if USE_PG:
            if worker_id is not None and lease_expired:
                # Takeover: transfer celery_task_id to the new worker.
                cur.execute(
                    """UPDATE jobs
                       SET lease_generation = %s, last_heartbeat = %s,
                           worker_lease_expiry = %s, celery_task_id = %s
                       WHERE id = %s""",
                    (new_gen, now_iso, expiry_iso, worker_id, job_id),
                )
            else:
                cur.execute(
                    """UPDATE jobs
                       SET lease_generation = %s, last_heartbeat = %s,
                           worker_lease_expiry = %s
                       WHERE id = %s""",
                    (new_gen, now_iso, expiry_iso, job_id),
                )
        else:
            if worker_id is not None and lease_expired:
                cur.execute(
                    """UPDATE jobs
                       SET lease_generation = ?, last_heartbeat = ?,
                           worker_lease_expiry = ?, celery_task_id = ?
                       WHERE id = ?""",
                    (new_gen, now_iso, expiry_iso, worker_id, job_id),
                )
            else:
                cur.execute(
                    """UPDATE jobs
                       SET lease_generation = ?, last_heartbeat = ?,
                           worker_lease_expiry = ?
                       WHERE id = ?""",
                    (new_gen, now_iso, expiry_iso, job_id),
                )

        conn.commit()
        return new_gen
    except Exception as exc:
        conn.rollback()
        logger.warning(f"[JobDB] claim_job_lease failed for {job_id}: {exc}")
        return None
    finally:
        conn.close()


def _iso_now() -> str:
    return datetime.now(timezone.utc).isoformat()


# ---------------------------------------------------------------------------
# Per-state stuck thresholds (minutes)
# Queued jobs wait in the queue; provisioning/booting/completing have
# explicit timeouts; running/completing jobs use worker lease + max runtime.
# ---------------------------------------------------------------------------

STUCK_THRESHOLDS: dict[str, int] = {
    "queued":        60,   # queue waiting timeout
    "provisioning":  15,   # provisioning timeout
    "booting":       10,   # boot timeout
    "running":       0,    # governed by worker lease + max_runtime_minutes
    "completing":    5,    # completion timeout
}

DEFAULT_STUCK_MINUTES = 30


def _stuck_threshold(status: str) -> int:
    return STUCK_THRESHOLDS.get(status, DEFAULT_STUCK_MINUTES)


def _list_stuck_jobs_pg(
    cur,
    stuck_minutes: int,
) -> list[dict]:
    """
    PostgreSQL: detect stuck jobs using per-state timeouts.

    - provisioning/booting: stuck if created_at older than state-specific timeout
    - running/completing: stuck if worker lease expired OR max runtime exceeded
    - queued: stuck if created_at older than queue timeout
    - terminal states: never returned
    """
    q_timeout = _stuck_threshold("queued")
    p_timeout = _stuck_threshold("provisioning")
    b_timeout = _stuck_threshold("booting")
    c_timeout = _stuck_threshold("completing")

    cur.execute(
        """SELECT id, status, provider_job_id, provider, celery_task_id,
                  lease_generation, created_at, started_at, last_heartbeat,
                  worker_lease_expiry, max_runtime_minutes, organization_id
             FROM jobs
            WHERE status IN ('queued', 'provisioning', 'booting', 'running', 'completing')
              AND (
                    -- Queued: stuck if waiting too long
                    (status = 'queued'
                     AND created_at < NOW() - INTERVAL %s)
                    OR
                    -- Provisioning: stuck if provisioning took too long
                    (status = 'provisioning'
                     AND created_at < NOW() - INTERVAL %s)
                    OR
                    -- Booting: stuck if boot took too long
                    (status = 'booting'
                     AND created_at < NOW() - INTERVAL %s)
                    OR
                    -- Running/completing: stuck if worker lease expired
                    (status IN ('running', 'completing')
                     AND worker_lease_expiry IS NOT NULL
                     AND worker_lease_expiry < NOW())
                    OR
                    -- Running/completing: stuck if no heartbeat ever and too old
                    (status IN ('running', 'completing')
                     AND worker_lease_expiry IS NULL
                     AND created_at < NOW() - INTERVAL %s)
                    OR
                    -- Running/completing: stuck if max runtime exceeded
                    (status IN ('running', 'completing')
                     AND max_runtime_minutes IS NOT NULL
                     AND created_at + (max_runtime_minutes || ' minutes')::interval < NOW())
                    OR
                    -- Completing: stuck if taking too long to complete
                    (status = 'completing'
                     AND created_at < NOW() - INTERVAL %s)
                  )
            ORDER BY created_at ASC
            LIMIT 100""",
        (
            f"{q_timeout} minutes",
            f"{p_timeout} minutes",
            f"{b_timeout} minutes",
            f"{stuck_minutes} minutes",
            f"{c_timeout} minutes",
        ),
    )
    return [dict(r) for r in cur.fetchall()]


def _list_stuck_jobs_sqlite(
    cur,
    stuck_minutes: int,
) -> list[dict]:
    """
    SQLite: detect stuck jobs using per-state timeouts.

    SQLite stores timestamps as ISO-8601 strings with 'T' separator.
    datetime('now') uses a space separator, so we normalise with REPLACE.
    """
    q_timeout = _stuck_threshold("queued")
    p_timeout = _stuck_threshold("provisioning")
    b_timeout = _stuck_threshold("booting")
    c_timeout = _stuck_threshold("completing")

    cur.execute(
        """SELECT id, status, provider_job_id, provider, celery_task_id,
                  lease_generation, created_at, started_at, last_heartbeat,
                  worker_lease_expiry, max_runtime_minutes, organization_id
             FROM jobs
            WHERE status IN ('queued', 'provisioning', 'booting', 'running', 'completing')
              AND (
                    -- Queued: stuck if waiting too long
                    (status = 'queued'
                     AND substr(REPLACE(created_at, 'T', ' '), 1, 19)
                        < datetime('now', ?))
                    OR
                    -- Provisioning: stuck if provisioning took too long
                    (status = 'provisioning'
                     AND substr(REPLACE(created_at, 'T', ' '), 1, 19)
                        < datetime('now', ?))
                    OR
                    -- Booting: stuck if boot took too long
                    (status = 'booting'
                     AND substr(REPLACE(created_at, 'T', ' '), 1, 19)
                        < datetime('now', ?))
                    OR
                    -- Running/completing: stuck if worker lease expired
                    (status IN ('running', 'completing')
                     AND worker_lease_expiry IS NOT NULL
                     AND substr(REPLACE(worker_lease_expiry, 'T', ' '), 1, 19)
                        < datetime('now'))
                    OR
                    -- Running/completing: stuck if no heartbeat ever and too old
                    (status IN ('running', 'completing')
                     AND worker_lease_expiry IS NULL
                     AND substr(REPLACE(created_at, 'T', ' '), 1, 19)
                        < datetime('now', ?))
                    OR
                    -- Running/completing: stuck if max runtime exceeded
                    (status IN ('running', 'completing')
                     AND max_runtime_minutes IS NOT NULL
                     AND datetime(substr(REPLACE(created_at, 'T', ' '), 1, 19),
                                   max_runtime_minutes || ' minutes') < datetime('now'))
                    OR
                    -- Completing: stuck if taking too long to complete
                    (status = 'completing'
                     AND substr(REPLACE(created_at, 'T', ' '), 1, 19)
                        < datetime('now', ?))
                  )
            ORDER BY created_at ASC
            LIMIT 100""",
        (
            f"-{q_timeout} minutes",
            f"-{p_timeout} minutes",
            f"-{b_timeout} minutes",
            f"-{stuck_minutes} minutes",
            f"-{c_timeout} minutes",
        ),
    )
    return [dict(r) for r in cur.fetchall()]


def list_stuck_jobs(stuck_minutes: int = 30, organization_id: str | None = None) -> list[dict]:
    """
    Return jobs that are stuck based on per-state timeouts, worker lease expiry,
    and max runtime — not merely creation time.

    Detection rules by status:
    - queued:             stuck if created_at is older than queue timeout (60 min)
    - provisioning:       stuck if created_at is older than provisioning timeout (15 min)
    - booting:            stuck if created_at is older than boot timeout (10 min)
    - running/completing: stuck if worker_lease_expiry < now (expired heartbeat)
                          OR created_at + max_runtime_minutes < now (max runtime exceeded)
                          OR (completing only) created_at older than completion timeout (5 min)
    - completed/failed/cancelled: never returned (terminal)

    The stuck_minutes parameter governs the "no heartbeat ever" fallback for
    running/completing jobs that never established a lease.
    """
    conn = _get_conn()
    try:
        cur = conn.cursor()
        if USE_PG:
            rows = _list_stuck_jobs_pg(cur, stuck_minutes)
        else:
            rows = _list_stuck_jobs_sqlite(cur, stuck_minutes)
        if organization_id is not None:
            rows = [r for r in rows if r.get("organization_id") == organization_id]
        return rows
    except Exception as exc:
        logger.warning(f"[JobDB] list_stuck_jobs failed: {exc}")
        return []
    finally:
        conn.close()


def get_job_events(
    job_id: str,
    limit: int = 200,
    organization_id: str | None = None,
) -> list[dict]:
    """
    Return the event history for a job, newest first.

    Tenant isolation: organization_id is mandatory; returns empty list if not provided.
    """
    # ── Fail-closed: organization scope mandatory ─────────────────────────
    if organization_id is None:
        logger.warning(f"[JobDB] get_job_events: missing organization_id for job {job_id}")
        return []

    conn = _get_conn()
    try:
        cur = conn.cursor()
        if USE_PG:
            cur.execute(
                """SELECT je.* FROM job_events je
                   JOIN jobs j ON je.job_id = j.id
                   WHERE je.job_id = %s AND j.organization_id = %s
                   ORDER BY je.id DESC LIMIT %s""",
                (job_id, organization_id, limit),
            )
        else:
            cur.execute(
                """SELECT je.* FROM job_events je
                   JOIN jobs j ON je.job_id = j.id
                   WHERE je.job_id = ? AND j.organization_id = ?
                   ORDER BY je.id DESC LIMIT ?""",
                (job_id, organization_id, limit),
            )
        rows = cur.fetchall()
        events = []
        for r in rows:
            d = dict(r)
            raw = d.get("payload")
            if isinstance(raw, (dict, list)):
                # psycopg2 returns jsonb columns already deserialized.
                d["payload"] = raw
            else:
                try:
                    d["payload"] = json.loads(raw or "{}")
                except Exception:
                    d["payload"] = {}
            events.append(d)
        return events
    except Exception as exc:
        logger.warning(f"[JobDB] get_job_events failed: {exc}")
        return []
    finally:
        conn.close()


def write_audit_entry(
    *,
    organization_id: str | None,
    job_id: str | None = None,
    goal_id: str | None = None,
    agent_name: str,
    action: str,
    reasoning: str = "",
    payload: dict | None = None,
    outcome: str = "success",
    cost_impact_usd: float = 0.0,
    duration_ms: float | None = None,
    safety_approved: bool = True,
) -> str | None:
    """Persist an immutable row in ``audit_log`` across SQLite and PostgreSQL.

    Also appends to SafetyGovernor's in-process audit list when available.
    Returns the audit entry UUID on DB write success, or None if suppressed.
    """
    audit_id = str(uuid.uuid4())
    now = datetime.now(timezone.utc).isoformat()
    payload_dict = payload or {}

    try:
        from ..agents.safety_governor import AuditEntry, get_governor
        gov = get_governor()
        gov._audit_log.append(
            AuditEntry(
                id=audit_id,
                agent_name=agent_name,
                action=action,
                reasoning=reasoning or action,
                payload={"job_id": job_id, "organization_id": organization_id, **payload_dict},
                outcome=outcome,
                cost_impact=float(cost_impact_usd or 0.0),
                approved=bool(safety_approved),
                created_at=now,
            )
        )
    except Exception:
        pass

    conn = _get_conn()
    try:
        cur = conn.cursor()
        payload_json = json.dumps(payload_dict)
        if USE_PG:
            cur.execute(
                """INSERT INTO audit_log
                   (id, organization_id, goal_id, job_id, agent_name, action, reasoning,
                    payload, outcome, cost_impact_usd, duration_ms, safety_approved, created_at)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s::jsonb,%s,%s,%s,%s,%s)""",
                (
                    audit_id,
                    organization_id,
                    goal_id,
                    job_id,
                    agent_name,
                    action,
                    reasoning,
                    payload_json,
                    outcome,
                    float(cost_impact_usd or 0.0),
                    duration_ms,
                    bool(safety_approved),
                    now,
                ),
            )
        else:
            cur.execute(
                """INSERT INTO audit_log
                   (id, organization_id, goal_id, job_id, agent_name, action, reasoning,
                    payload, outcome, cost_impact_usd, duration_ms, safety_approved, created_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    audit_id,
                    organization_id,
                    goal_id,
                    job_id,
                    agent_name,
                    action,
                    reasoning,
                    payload_json,
                    outcome,
                    float(cost_impact_usd or 0.0),
                    duration_ms,
                    1 if safety_approved else 0,
                    now,
                ),
            )
        conn.commit()
        return audit_id
    except Exception as exc:
        try:
            conn.rollback()
        except Exception:
            pass
        logger.warning(f"[JobDB] write_audit_entry failed (non-fatal): {exc}")
        return None
    finally:
        conn.close()
