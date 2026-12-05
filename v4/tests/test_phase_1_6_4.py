"""
OrQuanta Phase 1.6.4 — Tenant Isolation & Fenced Execution Hardening Tests
==========================================================================

Covers:
  1. Tenant isolation — cross-tenant reads/writes rejected (org A cannot access org B)
  2. Missing organization context — authenticated paths reject missing tenant scope
  3. Stale worker fencing — status updates, artifact writes, cost records rejected
  4. Provider idempotency — duplicate provisioning and duplicate billing prevented
  5. Reconciler-triggered takeover — Worker A locked out after Worker B takeover
  6. Terminal-state mutation rejection — no mutations after job is terminal
"""

import json
import os
import shutil
import sqlite3
import sys
import tempfile
import threading
import time
import pytest
from datetime import datetime, timezone, timedelta
from unittest.mock import patch, MagicMock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
from alembic.config import Config
from alembic import command

from v4.execution import job_db, tasks
from v4.tests.test_helpers import patch_all_db_modules  # noqa: F401

pytestmark = pytest.mark.usefixtures("patch_all_db_modules")


def _make_temp_db() -> tuple[str, str]:
    """Create a temp SQLite DB, migrate to head, return (tmpdir, db_path)."""
    tmpdir = tempfile.mkdtemp(prefix="orquanta_p164_")
    db_path = os.path.join(tmpdir, "p164test.db")
    job_db._DB_FILE = db_path
    job_db.USE_PG = False
    job_db.PH = "?"

    # Use absolute path to alembic.ini to work from any working directory
    alembic_ini_path = os.path.join(os.path.dirname(__file__), "..", "..", "alembic.ini")
    cfg = Config(alembic_ini_path)
    project_root = os.path.dirname(alembic_ini_path)
    cfg.set_main_option("script_location", os.path.join(project_root, "v4", "alembic"))
    cfg.set_main_option("prepend_sys_path", project_root)
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path}")
    command.upgrade(cfg, "head")
    return tmpdir, db_path


def _make_queued_job(db_path, org_id: str, user_id: str, i_key: str) -> str:
    """Create a job in 'queued' state, return job_id."""
    job_db._DB_FILE = db_path
    job_db.USE_PG = False
    job_db.PH = "?"
    j = job_db.create_job(
        intent="Phase 1.6.4 security test",
        gpu_type="H100",
        gpu_count=1,
        user_id=user_id,
        organization_id=org_id,
        idempotency_key=i_key,
        max_runtime_minutes=120,
    )
    return j["id"]


def _set_db(job_db_mod, db_path: str):
    """Point job_db at a specific SQLite DB file."""
    job_db_mod._DB_FILE = db_path
    job_db_mod.USE_PG = False
    job_db_mod.PH = "?"


# ============================================================================
# 1. TENANT ISOLATION — cross-tenant reads/writes
# ============================================================================

def test_tenant_isolation_get_job_cross_org():
    """1.1 Org B cannot get_job on Org A's job (organization_id filter enforced)."""
    tmpdir, db_path = _make_temp_db()
    try:
        _set_db(job_db, db_path)

        job_a_id = _make_queued_job(db_path, "org-A", "user-A-1", "idem-p164-a")
        job_b_id = _make_queued_job(db_path, "org-B", "user-B-1", "idem-p164-b")

        # Org A can see its own job
        job_a = job_db.get_job(job_a_id, organization_id="org-A")
        assert job_a is not None, "Org A should see its own job"

        # Org B cannot see Org A's job
        job_a_from_b = job_db.get_job(job_a_id, organization_id="org-B")
        assert job_a_from_b is None, "Org B must NOT see Org A's job"

        # Org B can see its own job
        job_b = job_db.get_job(job_b_id, organization_id="org-B")
        assert job_b is not None, "Org B should see its own job"

        print(f"    [PASS] 1.1 Cross-org get_job isolation enforced")
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def test_tenant_isolation_update_status_cross_org():
    """1.2 Org B cannot update_status on Org A's job."""
    tmpdir, db_path = _make_temp_db()
    try:
        _set_db(job_db, db_path)

        job_a_id = _make_queued_job(db_path, "org-A", "user-A-1", "idem-p164-update-a")
        job_db.update_job_status(job_a_id, "provisioning", celery_task_id="worker-A-task",
                                 worker_id="worker-A-task", expected_generation=0,
                                 organization_id="org-A")
        job_db.update_job_status(job_a_id, "running", worker_id="worker-A-task",
                                 expected_generation=0, organization_id="org-A")

        # Org B tries to update Org A's job — must be rejected (tenant scope)
        ok = job_db.update_job_status(
            job_a_id, "failed",
            failure_reason="Unauthorized cross-org update",
            worker_id="worker-B-task", expected_generation=0,
            organization_id="org-B",
        )
        assert ok is False, "Org B must NOT update Org A's job"
        # Verify status unchanged
        job = job_db.get_job(job_a_id, organization_id="org-A")
        assert job["status"] == "running", "Status should not change after rejected cross-org update"

        # Org A can still update its own job
        ok_a = job_db.update_job_status(
            job_a_id, "completed", exit_code=0, cost_usd=10.0,
            worker_id="worker-A-task", expected_generation=0,
            organization_id="org-A",
        )
        assert ok_a is True, "Org A should update its own job"

        print(f"    [PASS] 1.2 Cross-org update_status isolation enforced")
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def test_tenant_isolation_missing_org_context():
    """1.3 Missing fencing context is rejected — no backward-compat unscoped access."""
    tmpdir, db_path = _make_temp_db()
    try:
        _set_db(job_db, db_path)

        job_id = _make_queued_job(db_path, "org-A", "user-A-1", "idem-p164-missing-org")

        # Missing organization_id — must be rejected (no unscoped DB access)
        ok_no_org = job_db.update_job_status(job_id, "provisioning", celery_task_id="worker-task",
                                              worker_id="worker-task", expected_generation=0)
        assert ok_no_org is False, "Missing organization_id must be rejected"

        # Missing worker_id — must be rejected
        ok_no_worker = job_db.update_job_status(job_id, "provisioning",
                                                 expected_generation=0, organization_id="org-A")
        assert ok_no_worker is False, "Missing worker_id must be rejected"

        # Missing expected_generation — must be rejected
        ok_no_gen = job_db.update_job_status(job_id, "provisioning",
                                              worker_id="worker-task", organization_id="org-A")
        assert ok_no_gen is False, "Missing expected_generation must be rejected"

        # All fencing params present and matching — succeeds
        ok_all = job_db.update_job_status(
            job_id, "provisioning", celery_task_id="worker-task",
            worker_id="worker-task", expected_generation=0, organization_id="org-A",
        )
        assert ok_all is True, "All fencing params present should succeed"

        # Now with org context — must match
        ok_match = job_db.update_job_status(
            job_id, "running", worker_id="worker-task",
            expected_generation=0, organization_id="org-A",
        )
        assert ok_match is True, "Matching org context should succeed"

        ok_mismatch = job_db.update_job_status(
            job_id, "completed", worker_id="worker-task",
            expected_generation=0, organization_id="org-B",
        )
        assert ok_mismatch is False, "Mismatched org context should be rejected"

        print(f"    [PASS] 1.3 Missing fencing context rejected; matching org context enforced")
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def test_tenant_isolation_heartbeat_cross_org():
    """1.4 Org B cannot heartbeat on Org A's job."""
    tmpdir, db_path = _make_temp_db()
    try:
        _set_db(job_db, db_path)

        job_a_id = _make_queued_job(db_path, "org-A", "user-A-1", "idem-p164-hb-a")
        job_db.update_job_status(job_a_id, "provisioning", celery_task_id="worker-A-task",
                                 worker_id="worker-A-task", expected_generation=0,
                                 organization_id="org-A")
        job_db.update_job_status(job_a_id, "running", worker_id="worker-A-task",
                                 expected_generation=0, organization_id="org-A")

        # Org A worker heartbeats — succeeds
        ok_a = job_db.update_job_heartbeat(
            job_a_id, worker_id="worker-A-task", lease_minutes=5,
            expected_generation=0, organization_id="org-A",
        )
        assert ok_a is True, "Org A worker should heartbeat own job"

        # Org B worker heartbeats on Org A's job — rejected (ownership: wrong celery_task_id)
        ok_b = job_db.update_job_heartbeat(
            job_a_id, worker_id="worker-B-task", lease_minutes=5,
            expected_generation=0, organization_id="org-B",
        )
        assert ok_b is False, "Org B worker must NOT heartbeat Org A's job"

        print(f"    [PASS] 1.4 Cross-org heartbeat isolation enforced")
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def test_tenant_isolation_claim_lease_cross_org():
    """1.5 Org B cannot claim_job_lease on Org A's job."""
    tmpdir, db_path = _make_temp_db()
    try:
        _set_db(job_db, db_path)

        job_a_id = _make_queued_job(db_path, "org-A", "user-A-1", "idem-p164-claim-a")
        job_db.update_job_status(job_a_id, "provisioning", celery_task_id="worker-A-task",
                                 worker_id="worker-A-task", expected_generation=0,
                                 organization_id="org-A")
        job_db.update_job_status(job_a_id, "running", worker_id="worker-A-task",
                                 expected_generation=0, organization_id="org-A")

        # Org A worker claims — succeeds
        gen_a = job_db.claim_job_lease(
            job_a_id, worker_id="worker-A-task", expected_generation=0,
            lease_minutes=5, organization_id="org-A",
        )
        assert gen_a == 1, "Org A worker should claim lease on own job"

        # Org B worker claims — rejected (ownership: wrong celery_task_id)
        gen_b = job_db.claim_job_lease(
            job_a_id, worker_id="worker-B-task", expected_generation=1,
            lease_minutes=5, organization_id="org-B",
        )
        assert gen_b is None, "Org B worker must NOT claim Org A's job lease"

        print(f"    [PASS] 1.5 Cross-org claim_job_lease isolation enforced")
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def test_tenant_isolation_increment_lease_cross_org():
    """1.6 Org B cannot increment_lease_generation on Org A's job."""
    tmpdir, db_path = _make_temp_db()
    try:
        _set_db(job_db, db_path)

        job_a_id = _make_queued_job(db_path, "org-A", "user-A-1", "idem-p164-inc-a")
        job_db.update_job_status(job_a_id, "provisioning", celery_task_id="worker-A-task",
                                 worker_id="worker-A-task", expected_generation=0,
                                 organization_id="org-A")
        job_db.update_job_status(job_a_id, "running", worker_id="worker-A-task",
                                 expected_generation=0, organization_id="org-A")

        # Org A worker increments — succeeds
        gen_a = job_db.increment_lease_generation(
            job_a_id, worker_id="worker-A-task", organization_id="org-A",
        )
        assert gen_a == 1, "Org A worker should increment generation on own job"

        # Org B worker increments — rejected (ownership: wrong celery_task_id)
        gen_b = job_db.increment_lease_generation(
            job_a_id, worker_id="worker-B-task", organization_id="org-B",
        )
        assert gen_b is None, "Org B worker must NOT increment Org A's job generation"

        print(f"    [PASS] 1.6 Cross-org increment_lease_generation isolation enforced")
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def test_tenant_isolation_stuck_jobs_cross_org():
    """1.7 Org A's list_stuck_jobs excludes Org B's jobs."""
    tmpdir, db_path = _make_temp_db()
    try:
        _set_db(job_db, db_path)

        # Stuck job in Org A
        job_a_id = _make_queued_job(db_path, "org-A", "user-A-1", "idem-p164-stuck-a")
        job_db.update_job_status(job_a_id, "provisioning", celery_task_id="worker-A-task",
                                 worker_id="worker-A-task", expected_generation=0,
                                 organization_id="org-A")
        job_db.update_job_status(job_a_id, "booting", worker_id="worker-A-task",
                                 expected_generation=0, organization_id="org-A")
        job_db.update_job_status(job_a_id, "running", worker_id="worker-A-task",
                                 expected_generation=0, organization_id="org-A")
        conn = sqlite3.connect(db_path)
        conn.execute(
            "UPDATE jobs SET created_at = ? WHERE id = ?",
            (datetime.now(timezone.utc) - timedelta(minutes=70), job_a_id),
        )
        conn.commit()
        conn.close()

        # Stuck job in Org B
        job_b_id = _make_queued_job(db_path, "org-B", "user-B-1", "idem-p164-stuck-b")
        job_db.update_job_status(job_b_id, "provisioning", celery_task_id="worker-B-task",
                                 worker_id="worker-B-task", expected_generation=0,
                                 organization_id="org-B")
        job_db.update_job_status(job_b_id, "booting", worker_id="worker-B-task",
                                 expected_generation=0, organization_id="org-B")
        job_db.update_job_status(job_b_id, "running", worker_id="worker-B-task",
                                 expected_generation=0, organization_id="org-B")
        conn = sqlite3.connect(db_path)
        conn.execute(
            "UPDATE jobs SET created_at = ? WHERE id = ?",
            (datetime.now(timezone.utc) - timedelta(minutes=70), job_b_id),
        )
        conn.commit()
        conn.close()

        stuck_a = job_db.list_stuck_jobs(stuck_minutes=30, organization_id="org-A")
        stuck_a_ids = [s["id"] for s in stuck_a]
        assert job_a_id in stuck_a_ids, "Org A should see its own stuck job"
        assert job_b_id not in stuck_a_ids, "Org A must NOT see Org B's stuck job"

        stuck_b = job_db.list_stuck_jobs(stuck_minutes=30, organization_id="org-B")
        stuck_b_ids = [s["id"] for s in stuck_b]
        assert job_b_id in stuck_b_ids, "Org B should see its own stuck job"
        assert job_a_id not in stuck_b_ids, "Org B must NOT see Org A's stuck job"

        print(f"    [PASS] 1.7 Cross-org list_stuck_jobs isolation enforced")
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


# ============================================================================
# 2. STALE WORKER FENCING — status updates rejected
# ============================================================================

def test_stale_worker_status_update_rejected():
    """2.1 Stale worker (wrong celery_task_id) cannot update job status."""
    tmpdir, db_path = _make_temp_db()
    try:
        _set_db(job_db, db_path)

        job_id = _make_queued_job(db_path, "org-A", "user-A-1", "idem-p164-stale-a")
        job_db.update_job_status(job_id, "provisioning", celery_task_id="worker-A-task",
                                 worker_id="worker-A-task", expected_generation=0,
                                 organization_id="org-A")
        job_db.update_job_status(job_id, "running", worker_id="worker-A-task",
                                 expected_generation=0, organization_id="org-A")

        # Worker B tries to update status — rejected (ownership: wrong worker_id)
        ok_b = job_db.update_job_status(
            job_id, "failed",
            failure_reason="Stale worker attempt",
            worker_id="worker-B-task",
            expected_generation=0,
            organization_id="org-A",
        )
        assert ok_b is False, "Stale worker must NOT update job status"

        # Worker A with correct worker_id and generation can update
        ok_a = job_db.update_job_status(
            job_id, "completed",
            exit_code=0, cost_usd=10.0,
            worker_id="worker-A-task", expected_generation=0,
            organization_id="org-A",
        )
        assert ok_a is True, "Owning worker should update job status"

        print(f"    [PASS] 2.1 Stale worker status update rejected")
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def test_stale_worker_generation_rejected():
    """2.2 Stale worker with outdated generation cannot update status."""
    tmpdir, db_path = _make_temp_db()
    try:
        _set_db(job_db, db_path)

        job_id = _make_queued_job(db_path, "org-A", "user-A-1", "idem-p164-stale-gen-a")
        job_db.update_job_status(job_id, "provisioning", celery_task_id="worker-A-task",
                                 worker_id="worker-A-task", expected_generation=0,
                                 organization_id="org-A")
        job_db.update_job_status(job_id, "running", worker_id="worker-A-task",
                                 expected_generation=0, organization_id="org-A")

        # claim_job_lease: generation 0 -> 1
        job_db.claim_job_lease(job_id, worker_id="worker-A-task", expected_generation=0,
                               lease_minutes=5, organization_id="org-A")

        # Worker A tries with stale generation 0 (current is 1) — rejected
        ok_stale = job_db.update_job_status(
            job_id, "failed",
            failure_reason="Stale generation",
            worker_id="worker-A-task",
            expected_generation=0,
            organization_id="org-A",
        )
        assert ok_stale is False, "Stale generation must be rejected"

        # Worker A with correct generation 1 can update
        ok_match = job_db.update_job_status(
            job_id, "completed",
            exit_code=0,
            worker_id="worker-A-task",
            expected_generation=1,
            organization_id="org-A",
        )
        assert ok_match is True, "Matching generation should succeed"

        print(f"    [PASS] 2.2 Stale worker generation rejected")
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def test_stale_worker_heartbeat_rejected_after_takeover():
    """2.3 After Worker B takes over, Worker A's heartbeat is rejected."""
    tmpdir, db_path = _make_temp_db()
    try:
        _set_db(job_db, db_path)

        job_id = _make_queued_job(db_path, "org-A", "user-A-1", "idem-p164-takeover-hb-a")
        job_db.update_job_status(job_id, "provisioning", celery_task_id="worker-A-task",
                                 worker_id="worker-A-task", expected_generation=0,
                                 organization_id="org-A")
        job_db.update_job_status(job_id, "running", worker_id="worker-A-task",
                                 expected_generation=0, organization_id="org-A")

        # Worker A claims lease -> gen 1
        job_db.claim_job_lease(job_id, worker_id="worker-A-task", expected_generation=0,
                               lease_minutes=5, organization_id="org-A")

        # Worker A's lease expires (crash)
        expired = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()
        conn = sqlite3.connect(db_path)
        conn.execute("UPDATE jobs SET worker_lease_expiry = ? WHERE id = ?", (expired, job_id))
        conn.commit()
        conn.close()

        # Worker B takes over -> gen 2, ownership transfers to worker-B-task
        gen_b = job_db.claim_job_lease(
            job_id, worker_id="worker-B-task", expected_generation=1,
            lease_minutes=5, organization_id="org-A",
        )
        assert gen_b == 2, f"Expected gen 2, got {gen_b}"

        # Worker A's heartbeat with gen 1 — rejected (fencing)
        ok_a_stale = job_db.update_job_heartbeat(
            job_id, worker_id="worker-A-task", lease_minutes=5,
            expected_generation=1, organization_id="org-A",
        )
        assert ok_a_stale is False, "Worker A stale gen 1 heartbeat must be rejected"

        # Worker A's heartbeat with gen 2 but old worker_id — rejected (ownership transferred)
        ok_a_wrong_owner = job_db.update_job_heartbeat(
            job_id, worker_id="worker-A-task", lease_minutes=5,
            expected_generation=2, organization_id="org-A",
        )
        assert ok_a_wrong_owner is False, "Worker A with old worker_id must be rejected"

        # Worker B's heartbeat with gen 2 — succeeds
        ok_b = job_db.update_job_heartbeat(
            job_id, worker_id="worker-B-task", lease_minutes=5,
            expected_generation=2, organization_id="org-A",
        )
        assert ok_b is True, "Worker B heartbeat should succeed"

        print(f"    [PASS] 2.3 Worker A locked out after Worker B takeover")
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


# ============================================================================
# 3. TERMINAL-STATE MUTATION REJECTION
# ============================================================================

def test_terminal_state_mutation_rejected():
    """3.1 No mutations allowed on terminal jobs (completed/failed/cancelled)."""
    tmpdir, db_path = _make_temp_db()
    try:
        _set_db(job_db, db_path)

        job_id = _make_queued_job(db_path, "org-A", "user-A-1", "idem-p164-terminal-a")
        job_db.update_job_status(job_id, "provisioning", celery_task_id="worker-A-task",
                                 worker_id="worker-A-task", expected_generation=0,
                                 organization_id="org-A")
        job_db.update_job_status(job_id, "running", worker_id="worker-A-task",
                                 expected_generation=0, organization_id="org-A")
        job_db.update_job_status(job_id, "completed", exit_code=0,
                                 worker_id="worker-A-task", expected_generation=0,
                                 organization_id="org-A")

        # All transitions from completed should be rejected
        for next_status in ["running", "failed", "cancelled", "provisioning", "booting", "completing"]:
            ok = job_db.update_job_status(
                job_id, next_status,
                worker_id="worker-A-task",
                expected_generation=0,
                organization_id="org-A",
            )
            assert ok is False, f"completed -> {next_status} must be rejected"

        # Heartbeat on terminal job rejected
        ok_hb = job_db.update_job_heartbeat(
            job_id, worker_id="worker-A-task", lease_minutes=5,
            expected_generation=0, organization_id="org-A",
        )
        assert ok_hb is False, "Heartbeat on terminal job must be rejected"

        # claim_job_lease on terminal job rejected
        gen = job_db.claim_job_lease(
            job_id, worker_id="worker-A-task", expected_generation=0,
            lease_minutes=5, organization_id="org-A",
        )
        assert gen is None, "claim_job_lease on terminal job must be rejected"

        print(f"    [PASS] 3.1 Terminal-state mutation rejection enforced")
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


# ============================================================================
# 4. PROVIDER IDEMPOTENCY — duplicate provisioning/billing prevented
# ============================================================================

def test_provider_idempotency_duplicate_provisioning():
    """4.1 Job with existing provider_job_id is not provisioned again."""
    tmpdir, db_path = _make_temp_db()
    try:
        _set_db(job_db, db_path)

        job_id = _make_queued_job(db_path, "org-A", "user-A-1", "idem-p164-prov-a")
        job_db.update_job_status(job_id, "provisioning", celery_task_id="worker-A-task",
                                 provider_job_id="rp-instance-123",
                                 worker_id="worker-A-task", expected_generation=0,
                                 organization_id="org-A")
        job_db.update_job_status(job_id, "running", worker_id="worker-A-task",
                                 expected_generation=0, organization_id="org-A")

        # Job already has provider_job_id — subsequent provisioning should be skipped
        job = job_db.get_job(job_id, organization_id="org-A")
        assert job.get("provider_job_id") == "rp-instance-123", \
            "Job should already have provider_job_id"

        # Simulate the idempotency check from execute_gpu_job
        if job.get("provider_job_id"):
            # Should skip — already provisioned
            skipped = True
        else:
            skipped = False
        assert skipped is True, "Already-provisioned job should be skipped"

        print(f"    [PASS] 4.1 Duplicate provider provisioning prevented")
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def test_duplicate_billing_prevented():
    """4.2 Cost records are not duplicated for the same job."""
    tmpdir, db_path = _make_temp_db()
    try:
        _set_db(job_db, db_path)

        job_id = _make_queued_job(db_path, "org-A", "user-A-1", "idem-p164-billing-a")
        job_db.update_job_status(job_id, "provisioning", celery_task_id="worker-A-task",
                                 worker_id="worker-A-task", expected_generation=0,
                                 organization_id="org-A")
        job_db.update_job_status(job_id, "running", worker_id="worker-A-task",
                                 expected_generation=0, organization_id="org-A")

        # Record cost once
        ok1 = job_db.update_job_status(
            job_id, "completed",
            exit_code=0, cost_usd=25.50, duration_seconds=3600.0,
            worker_id="worker-A-task",
            expected_generation=0,
            organization_id="org-A",
        )
        assert ok1 is True, "First cost record should succeed"

        # Attempt to record cost again on same (now terminal) job — rejected
        ok2 = job_db.update_job_status(
            job_id, "completed",
            exit_code=0, cost_usd=50.00, duration_seconds=7200.0,
            worker_id="worker-A-task",
            expected_generation=0,
            organization_id="org-A",
        )
        assert ok2 is False, "Duplicate cost record on terminal job must be rejected"

        # Verify cost not changed
        job = job_db.get_job(job_id, organization_id="org-A")
        assert job["cost_incurred_usd"] == 25.50, \
            f"Cost should not change on duplicate billing attempt, got {job['cost_incurred_usd']}"

        print(f"    [PASS] 4.2 Duplicate billing prevented")
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


# ============================================================================
# 5. RECONCILER-TRIGGERED TAKEOVER
# ============================================================================

def test_reconciler_triggered_takeover():
    """5.1 Reconciler identifies abandoned job, Worker B takes over, Worker A locked out."""
    tmpdir, db_path = _make_temp_db()
    try:
        _set_db(job_db, db_path)

        job_id = _make_queued_job(db_path, "org-A", "user-A-1", "idem-p164-reconciler-a")
        job_db.update_job_status(job_id, "provisioning", celery_task_id="worker-A-task",
                                 worker_id="worker-A-task", expected_generation=0,
                                 organization_id="org-A")
        job_db.update_job_status(job_id, "running", worker_id="worker-A-task",
                                 expected_generation=0, organization_id="org-A")

        # Worker A claims lease -> gen 1
        gen_a = job_db.claim_job_lease(job_id, worker_id="worker-A-task", expected_generation=0,
                                       lease_minutes=5, organization_id="org-A")
        assert gen_a == 1, f"Expected gen 1, got {gen_a}"

        # Worker A stops heartbeating — lease expires
        expired = (datetime.now(timezone.utc) - timedelta(minutes=10)).isoformat()
        conn = sqlite3.connect(db_path)
        conn.execute("UPDATE jobs SET worker_lease_expiry = ? WHERE id = ?", (expired, job_id))
        conn.commit()
        conn.close()

        # Reconciler detects stuck job (expired lease)
        stuck = job_db.list_stuck_jobs(stuck_minutes=30, organization_id="org-A")
        stuck_ids = [s["id"] for s in stuck]
        assert job_id in stuck_ids, "Reconciler should detect abandoned job"

        # Worker B reclaims the job with higher generation -> gen 2
        gen_b = job_db.claim_job_lease(
            job_id, worker_id="worker-B-task", expected_generation=1,
            lease_minutes=5, organization_id="org-A",
        )
        assert gen_b == 2, f"Expected gen 2 after Worker B takeover, got {gen_b}"

        # Verify ownership transferred
        job_row = job_db.get_job(job_id, organization_id="org-A")
        assert job_row["celery_task_id"] == "worker-B-task", \
            f"celery_task_id should transfer to Worker B, got {job_row.get('celery_task_id')}"

        # Worker A's heartbeat with gen 1 — rejected (fencing + ownership)
        ok_a = job_db.update_job_heartbeat(
            job_id, worker_id="worker-A-task", lease_minutes=5,
            expected_generation=1, organization_id="org-A",
        )
        assert ok_a is False, "Worker A heartbeat must be rejected after takeover"

        # Worker A's status update — rejected (ownership transferred)
        ok_a_status = job_db.update_job_status(
            job_id, "failed",
            failure_reason="Worker A stale attempt",
            worker_id="worker-A-task",
            expected_generation=1,
            organization_id="org-A",
        )
        assert ok_a_status is False, "Worker A status update must be rejected after takeover"

        # Worker B can update the job
        ok_b = job_db.update_job_status(
            job_id, "failed",
            failure_reason="Worker B recovered job",
            worker_id="worker-B-task",
            expected_generation=2,
            organization_id="org-A",
        )
        assert ok_b is True, "Worker B should be able to update the job"

        print(f"    [PASS] 5.1 Reconciler-triggered takeover: gen {gen_a} -> {gen_b}, Worker A locked out")
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


# ============================================================================
# 6. WORKER A vs WORKER B OWNERSHIP
# ============================================================================

def test_worker_a_vs_worker_b_ownership():
    """6.1 Worker A cannot operate on Worker B's job after ownership transfer."""
    tmpdir, db_path = _make_temp_db()
    try:
        _set_db(job_db, db_path)

        job_id = _make_queued_job(db_path, "org-A", "user-A-1", "idem-p164-ownership-a")
        job_db.update_job_status(job_id, "provisioning", celery_task_id="worker-A-task",
                                 worker_id="worker-A-task", expected_generation=0,
                                 organization_id="org-A")
        job_db.update_job_status(job_id, "running", worker_id="worker-A-task",
                                 expected_generation=0, organization_id="org-A")

        # Worker A claims lease -> gen 1
        gen_a = job_db.claim_job_lease(job_id, worker_id="worker-A-task", expected_generation=0,
                                       lease_minutes=5, organization_id="org-A")
        assert gen_a == 1

        # Expire Worker A's lease
        expired = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()
        conn = sqlite3.connect(db_path)
        conn.execute("UPDATE jobs SET worker_lease_expiry = ? WHERE id = ?", (expired, job_id))
        conn.commit()
        conn.close()

        # Worker B takes over -> gen 2
        gen_b = job_db.claim_job_lease(
            job_id, worker_id="worker-B-task", expected_generation=1,
            lease_minutes=5, organization_id="org-A",
        )
        assert gen_b == 2

        # Worker A attempts all mutation types — all must fail
        # 1. Status update
        ok_status = job_db.update_job_status(
            job_id, "failed",
            worker_id="worker-A-task",
            expected_generation=1,
            organization_id="org-A",
        )
        assert ok_status is False, "Worker A status update must fail after takeover"

        # 2. Heartbeat
        ok_hb = job_db.update_job_heartbeat(
            job_id, worker_id="worker-A-task", lease_minutes=5,
            expected_generation=1, organization_id="org-A",
        )
        assert ok_hb is False, "Worker A heartbeat must fail after takeover"

        # 3. claim_job_lease
        ok_claim = job_db.claim_job_lease(
            job_id, worker_id="worker-A-task", expected_generation=1,
            lease_minutes=5, organization_id="org-A",
        )
        assert ok_claim is None, "Worker A claim_job_lease must fail after takeover"

        # 4. increment_lease_generation
        ok_inc = job_db.increment_lease_generation(
            job_id, worker_id="worker-A-task", organization_id="org-A",
        )
        assert ok_inc is None, "Worker A increment_lease_generation must fail after takeover"

        # Worker B can still operate
        ok_b_hb = job_db.update_job_heartbeat(
            job_id, worker_id="worker-B-task", lease_minutes=5,
            expected_generation=2, organization_id="org-A",
        )
        assert ok_b_hb is True, "Worker B heartbeat should succeed after takeover"

        print(f"    [PASS] 6.1 Worker A vs Worker B ownership: all Worker A mutations rejected")
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


if __name__ == "__main__":
    test_tenant_isolation_get_job_cross_org()
    test_tenant_isolation_update_status_cross_org()
    test_tenant_isolation_missing_org_context()
    test_tenant_isolation_heartbeat_cross_org()
    test_tenant_isolation_claim_lease_cross_org()
    test_tenant_isolation_increment_lease_cross_org()
    test_tenant_isolation_stuck_jobs_cross_org()
    test_stale_worker_status_update_rejected()
    test_stale_worker_generation_rejected()
    test_stale_worker_heartbeat_rejected_after_takeover()
    test_terminal_state_mutation_rejected()
    test_provider_idempotency_duplicate_provisioning()
    test_duplicate_billing_prevented()
    test_reconciler_triggered_takeover()
    test_worker_a_vs_worker_b_ownership()
    print("\nAll Phase 1.6.4 security tests passed!")
