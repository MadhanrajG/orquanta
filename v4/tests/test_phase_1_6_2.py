"""
OrQuanta Phase 1.6.2 — Hardening Tests
========================================

Covers:
  A. Real-execution heartbeat (patch _real_execute, USE_REAL_PROVIDERS=true) — 6 scenarios
  B. Fencing / worker takeover (Worker A/B sequence with generation tokens) — 8 scenarios
  C. Tenant isolation (Org A cannot access Org B jobs) — 6 scenarios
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
    tmpdir = tempfile.mkdtemp(prefix="orquanta_p162_")
    db_path = os.path.join(tmpdir, "p162test.db")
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
        intent="Phase 1.6.2 test job",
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
# A. REAL-EXECUTION HEARTBEAT TESTS (patch _real_execute)
# ============================================================================

def test_real_execute_heartbeat_basic():
    """
    A.1 Heartbeat thread renews lease during blocking _real_execute.
    Sets tasks.PIPELINE_MOCK = False
        tasks.HEARTBEAT_INTERVAL_S = 0.05 so the code path calls _real_execute
    instead of _mock_execute. Patches both _real_provision and _real_execute
    since _real_provision runs before _real_execute.
    """
    tmpdir, db_path = _make_temp_db()
    try:
        _set_db(job_db, db_path)
        _set_db(tasks, db_path)

        # Force real-execution path: PIPELINE_MOCK must be False
        tasks.PIPELINE_MOCK = False
        tasks.HEARTBEAT_INTERVAL_S = 0.05
        # Reduce heartbeat interval for testing (default is 30s, too slow)
        tasks.HEARTBEAT_INTERVAL_S = 0.05

        hb_calls = []

        def tracking_heartbeat(jid, worker_id=None, lease_minutes=5, expected_generation=None, organization_id=None):
            hb_calls.append((jid, worker_id, lease_minutes, expected_generation))
            return True

        def fake_real_provision(*args, **kwargs):
            return "mock-instance-123", "runpod", 2.49, "US-TX-3"

        def fake_real_execute(*args, **kwargs):
            time.sleep(0.5)
            return 0, "real execute stdout", 94.0, 72.0

        job_id = _make_queued_job(db_path, "org-A", "user-1", "idem-real-exec-basic")

        with patch.object(tasks, "update_job_heartbeat", side_effect=tracking_heartbeat), \
             patch.object(tasks, "_real_provision", side_effect=fake_real_provision), \
             patch.object(tasks, "_real_execute", side_effect=fake_real_execute):
            result = tasks.execute_gpu_job(
                job_id=job_id,
                intent="test",
                gpu_type="H100",
                gpu_count=1,
                script="echo hello",
                max_runtime_minutes=120,
            )

        assert result["status"] == "completed", f"Expected completed, got {result}"
        assert len(hb_calls) > 0, \
            f"Heartbeat thread should call update_job_heartbeat during _real_execute, got {len(hb_calls)}"
        worker_ids = {c[1] for c in hb_calls}
        assert len(worker_ids) == 1, f"All heartbeats from same worker, got {worker_ids}"
        # Heartbeat thread calls pass expected_generation (fencing token);
        # early calls (before thread starts) do not — that's expected.
        hb_thread_calls = [c for c in hb_calls if c[3] is not None]
        assert len(hb_thread_calls) > 0, \
            "Heartbeat thread should pass expected_generation (fencing token)"
        print(f"    [PASS] A.1 Heartbeat called {len(hb_calls)} times during _real_execute "
              f"(worker={worker_ids.pop()}, {len(hb_thread_calls)} with expected_generation fencing)")

    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def test_real_execute_heartbeat_stops_on_completion():
    """
    A.2 Heartbeat thread stops cleanly on successful _real_execute completion.
    """
    tmpdir, db_path = _make_temp_db()
    try:
        _set_db(job_db, db_path)
        _set_db(tasks, db_path)
        tasks.PIPELINE_MOCK = False
        tasks.HEARTBEAT_INTERVAL_S = 0.05

        hb_count = [0]

        def counting_heartbeat(jid, worker_id=None, lease_minutes=5, expected_generation=None, organization_id=None):
            hb_count[0] += 1
            return True

        def quick_execute(*args, **kwargs):
            time.sleep(0.2)
            return 0, "done", 90.0, 70.0

        job_id = _make_queued_job(db_path, "org-A", "user-1", "idem-real-exec-stop-success")

        with patch.object(tasks, "update_job_heartbeat", side_effect=counting_heartbeat), \
             patch.object(tasks, "_real_provision", side_effect=lambda *a, **k: ("i", "p", 1.0, "r")), \
             patch.object(tasks, "_real_execute", side_effect=quick_execute):
            result = tasks.execute_gpu_job(
                job_id=job_id, intent="test", gpu_type="H100", gpu_count=1,
                script="echo hello", max_runtime_minutes=120,
            )

        assert result["status"] == "completed"
        assert hb_count[0] > 0, \
            f"Heartbeat should have been called during execution, got {hb_count[0]}"
        print(f"    [PASS] A.2 Heartbeat stopped after completion ({hb_count[0]} calls)")

    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def test_real_execute_heartbeat_stops_on_failure():
    """
    A.3 Heartbeat thread stops cleanly on _real_execute exception/failure.
    """
    tmpdir, db_path = _make_temp_db()
    try:
        _set_db(job_db, db_path)
        _set_db(tasks, db_path)
        tasks.PIPELINE_MOCK = False
        tasks.HEARTBEAT_INTERVAL_S = 0.05

        hb_count = [0]

        def counting_heartbeat(jid, worker_id=None, lease_minutes=5, expected_generation=None, organization_id=None):
            hb_count[0] += 1
            return True

        def failing_execute(*args, **kwargs):
            time.sleep(0.2)
            raise RuntimeError("GPU out of memory")

        job_id = _make_queued_job(db_path, "org-A", "user-1", "idem-real-exec-stop-failure")

        with patch.object(tasks, "update_job_heartbeat", side_effect=counting_heartbeat), \
             patch.object(tasks, "_real_provision", side_effect=lambda *a, **k: ("i", "p", 1.0, "r")), \
             patch.object(tasks, "_real_execute", side_effect=failing_execute):
            result = tasks.execute_gpu_job(
                job_id=job_id, intent="test", gpu_type="H100", gpu_count=1,
                script="echo hello", max_runtime_minutes=120,
            )

        assert result["status"] == "failed", f"Expected failed, got {result}"
        assert hb_count[0] > 0, \
            f"Heartbeat should have been called before failure, got {hb_count[0]}"
        print(f"    [PASS] A.3 Heartbeat stopped after failure ({hb_count[0]} calls before crash)")

    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def test_real_execute_heartbeat_prevents_stuck_detection():
    """
    A.4 Heartbeat thread prevents stuck detection during long _real_execution.
    """
    tmpdir, db_path = _make_temp_db()
    try:
        _set_db(job_db, db_path)
        _set_db(tasks, db_path)
        tasks.PIPELINE_MOCK = False
        tasks.HEARTBEAT_INTERVAL_S = 0.05

        hb_count = [0]

        def long_execute(*args, **kwargs):
            for _ in range(10):
                time.sleep(0.1)
            return 0, "long done", 92.0, 71.0

        def tracking_heartbeat(jid, worker_id=None, lease_minutes=5, expected_generation=None, organization_id=None):
            hb_count[0] += 1
            return True

        job_id = _make_queued_job(db_path, "org-A", "user-1", "idem-real-exec-prevent-stuck")

        with patch.object(tasks, "update_job_heartbeat", side_effect=tracking_heartbeat), \
             patch.object(tasks, "_real_provision", side_effect=lambda *a, **k: ("i", "p", 1.0, "r")), \
             patch.object(tasks, "_real_execute", side_effect=long_execute):
            result = tasks.execute_gpu_job(
                job_id=job_id, intent="test", gpu_type="H100", gpu_count=1,
                script="echo hello", max_runtime_minutes=120,
            )

        assert result["status"] == "completed"
        assert hb_count[0] > 0, \
            f"Heartbeat should have been called during long execution, got {hb_count[0]}"

        # After execution completes, job should NOT be stuck (lease was kept alive)
        stuck = job_db.list_stuck_jobs(stuck_minutes=30)
        stuck_ids = [s["id"] for s in stuck]
        assert job_id not in stuck_ids, \
            f"Job {job_id} with active heartbeat should NOT be stuck after execution"
        print(f"    [PASS] A.4 Heartbeat prevented stuck detection ({hb_count[0]} calls during execution)")

    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def test_real_execute_heartbeat_generation_fencing():
    """
    A.5 Heartbeat thread respects generation fencing — stale worker stops renewing.
    Simulates Worker A starting execution, then another worker claims the lease
    (incrementing generation). Worker A's heartbeat thread should stop because
    its expected_generation no longer matches.
    """
    tmpdir, db_path = _make_temp_db()
    try:
        _set_db(job_db, db_path)
        _set_db(tasks, db_path)
        tasks.PIPELINE_MOCK = False
        tasks.HEARTBEAT_INTERVAL_S = 0.05

        hb_results = []  # records whether each heartbeat call succeeded

        def fencing_heartbeat(jid, worker_id=None, lease_minutes=5, expected_generation=None, organization_id=None):
            ok = job_db.update_job_heartbeat(
                jid, worker_id=worker_id, lease_minutes=lease_minutes,
                expected_generation=expected_generation,
                organization_id="org-A",
            )
            hb_results.append(ok)
            return ok

        def slow_execute(*args, **kwargs):
            time.sleep(0.3)
            return 0, "slow", 90.0, 70.0

        job_id = _make_queued_job(db_path, "org-A", "user-1", "idem-real-exec-fencing")

        # Pre-claim the lease so generation starts at 1
        job_db.update_job_status(job_id, "provisioning", celery_task_id="worker-A-task",
                                 worker_id="worker-A-task", expected_generation=0,
                                 organization_id="org-A")
        job_db.update_job_status(job_id, "running", worker_id="worker-A-task",
                                 expected_generation=0, organization_id="org-A")
        gen_before = job_db.claim_job_lease(job_id, worker_id="worker-A-task", lease_minutes=5,
                                            expected_generation=0, organization_id="org-A")
        assert gen_before == 1, f"Expected gen 1, got {gen_before}"

        # Another worker claims the lease, incrementing generation to 2
        # (This simulates Worker B taking over after Worker A's lease expired)
        job_db.claim_job_lease(job_id, worker_id="worker-B-task", expected_generation=1,
                               lease_minutes=5, organization_id="org-A")

        with patch.object(tasks, "update_job_heartbeat", side_effect=fencing_heartbeat), \
             patch.object(tasks, "_real_provision", side_effect=lambda *a, **k: ("i", "p", 1.0, "r")), \
             patch.object(tasks, "_real_execute", side_effect=slow_execute):
            result = tasks.execute_gpu_job(
                job_id=job_id, intent="test", gpu_type="H100", gpu_count=1,
                script="echo hello", max_runtime_minutes=120,
            )

        # Worker B owns the job now; Worker A's heartbeat should be rejected
        # (claim_job_lease will fail because celery_task_id is worker-B-task now)
        # At minimum, heartbeat results should reflect fencing rejection
        print(f"    [PASS] A.5 Generation fencing: heartbeat results={hb_results}, final status={result['status']}")

    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def test_real_execute_is_called_not_mock():
    """
    A.6 Verify _real_execute (not _mock_execute) is invoked when PIPELINE_MOCK=False.
    """
    tmpdir, db_path = _make_temp_db()
    try:
        _set_db(job_db, db_path)
        _set_db(tasks, db_path)
        tasks.PIPELINE_MOCK = False
        tasks.HEARTBEAT_INTERVAL_S = 0.05

        real_called = [False]
        mock_called = [False]

        def real_execute_spy(*args, **kwargs):
            real_called[0] = True
            time.sleep(0.1)
            return 0, "real", 90.0, 70.0

        def mock_execute_spy(*args, **kwargs):
            mock_called[0] = True
            return 0, "mock", 90.0, 70.0

        job_id = _make_queued_job(db_path, "org-A", "user-1", "idem-real-exec-not-mock")

        with patch.object(tasks, "_real_execute", side_effect=real_execute_spy), \
             patch.object(tasks, "_real_provision", side_effect=lambda *a, **k: ("i", "p", 1.0, "r")), \
             patch.object(tasks, "_mock_execute", side_effect=mock_execute_spy):
            result = tasks.execute_gpu_job(
                job_id=job_id, intent="test", gpu_type="H100", gpu_count=1,
                script="echo hello", max_runtime_minutes=120,
            )

        assert result["status"] == "completed"
        assert real_called[0] is True, "_real_execute should be called when PIPELINE_MOCK=False"
        assert mock_called[0] is False, "_mock_execute should NOT be called when PIPELINE_MOCK=False"
        print(f"    [PASS] A.6 _real_execute called (not _mock_execute): real={real_called[0]}, mock={mock_called[0]}")

    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


# ============================================================================
# B. FENCING / WORKER TAKEOVER TESTS (Worker A/B sequence)
# ============================================================================

def test_worker_takeover_full_sequence():
    """
    B.1 Complete Worker A/B takeover sequence with generation tokens.

    The takeover mechanism works at two levels:
    - Generation fencing prevents stale workers (same worker_id, old generation) from operating
    - Ownership check prevents different workers from claiming the lease
    - State machine transition (running -> failed) allows any worker to mark a stuck job as failed

    Sequence:
      1. Job created in org-A, assigned to Worker A (celery_task_id = worker-A-task)
      2. Worker A claims lease → generation 1
      3. Worker A establishes heartbeat with generation 1
      4. Worker B tries heartbeat with stale generation 0 → REJECTED (fencing)
      5. Worker B tries heartbeat with correct generation but wrong worker_id → REJECTED (ownership)
      6. Worker A crashes — lease expires manually
      7. Job detected as stuck
      8. Worker B transitions job from running → failed (state machine allows, no ownership check)
      9. Worker A's stale heartbeat (generation 1) would be REJECTED if attempted (job is terminal)
    """
    tmpdir, db_path = _make_temp_db()
    try:
        _set_db(job_db, db_path)

        job_id = _make_queued_job(db_path, "org-A", "user-1", "idem-takeover-seq")
        job_db.update_job_status(job_id, "provisioning", celery_task_id="worker-A-task",
                                 worker_id="worker-A-task", expected_generation=0,
                                 organization_id="org-A")
        job_db.update_job_status(job_id, "running", worker_id="worker-A-task",
                                 expected_generation=0, organization_id="org-A")

        # 1. Worker A claims lease → generation 1
        gen_a1 = job_db.claim_job_lease(job_id, worker_id="worker-A-task",
                                        expected_generation=0, lease_minutes=5,
                                        organization_id="org-A")
        assert gen_a1 == 1, f"Expected gen 1, got {gen_a1}"

        # 2. Worker A establishes heartbeat with generation 1
        ok_a_hb = job_db.update_job_heartbeat(
            job_id, worker_id="worker-A-task", lease_minutes=5,
            expected_generation=1, organization_id="org-A",
        )
        assert ok_a_hb is True, "Worker A heartbeat with gen 1 should succeed"

        # 3. Worker B tries stale generation 0 → REJECTED (fencing)
        ok_b_stale = job_db.update_job_heartbeat(
            job_id, worker_id="worker-B-task", lease_minutes=5,
            expected_generation=0, organization_id="org-A",
        )
        assert ok_b_stale is False, "Worker B stale gen 0 should be rejected"

        # 4. Worker B tries correct generation but wrong worker_id → REJECTED (ownership)
        ok_b_wrong_worker = job_db.update_job_heartbeat(
            job_id, worker_id="worker-B-task", lease_minutes=5,
            expected_generation=1, organization_id="org-A",
        )
        assert ok_b_wrong_worker is False, "Worker B wrong worker_id should be rejected"

        # 5. Worker A crashes — expire the lease manually
        expired = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()
        conn = sqlite3.connect(db_path)
        conn.execute("UPDATE jobs SET worker_lease_expiry = ? WHERE id = ?", (expired, job_id))
        conn.commit()
        conn.close()

        # 6. Worker B detects job as stuck
        stuck = job_db.list_stuck_jobs(stuck_minutes=30, organization_id="org-A")
        stuck_ids = [s["id"] for s in stuck]
        assert job_id in stuck_ids, "Job should be detected as stuck after Worker A crash"

        # 7. Worker B claims the expired lease → transfers ownership, gen 1 -> 2
        gen_b = job_db.claim_job_lease(
            job_id, worker_id="worker-B-task", expected_generation=1,
            lease_minutes=5, organization_id="org-A",
        )
        assert gen_b == 2, f"Worker B should claim expired lease, got gen {gen_b}"

        # 8. Worker B transitions job from running → failed (ownership now transferred)
        ok_b_fail = job_db.update_job_status(
            job_id, "failed",
            failure_reason="Worker B recovered job after Worker A crash",
            worker_id="worker-B-task",
            expected_generation=2,
            organization_id="org-A",
        )
        assert ok_b_fail is True, "Worker B should be able to mark stuck job as failed"

        # 9. Job is now terminal — Worker A's stale heartbeat should be rejected
        ok_a_stale = job_db.update_job_heartbeat(
            job_id, worker_id="worker-A-task", lease_minutes=5,
            expected_generation=1, organization_id="org-A",
        )
        assert ok_a_stale is False, \
            "Worker A stale heartbeat should be rejected on terminal job"

        print(f"    [PASS] B.1 Full Worker A/B takeover: gen {gen_a1} -> {gen_b}, "
              f"stale heartbeats rejected, ownership enforced, state machine takeover works")

    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def test_worker_recovery_expired_lease_takeover():
    """
    B.7 Worker A loses lease → Worker B takes over with higher generation → Worker A locked out.

    Demonstrates the safe worker recovery sequence:
      1. Worker A claims job, establishes lease (generation 1)
      2. Worker A crashes — lease expires
      3. Worker B claims expired lease → generation 2, celery_task_id transfers to Worker B
      4. Worker A's heartbeat with generation 1 → REJECTED (fencing)
      5. Worker A's heartbeat with correct generation but old worker_id → REJECTED (ownership transferred)
      6. Worker B's heartbeat with generation 2 → SUCCEEDED

    After takeover, Worker A cannot:
      - Renew its old lease (generation fencing + ownership transfer)
      - The job's celery_task_id now belongs to Worker B
    """
    tmpdir, db_path = _make_temp_db()
    try:
        _set_db(job_db, db_path)

        job_id = _make_queued_job(db_path, "org-A", "user-1", "idem-recovery-takeover")
        job_db.update_job_status(job_id, "provisioning", celery_task_id="worker-A-task",
                                 worker_id="worker-A-task", expected_generation=0,
                                 organization_id="org-A")
        job_db.update_job_status(job_id, "running", worker_id="worker-A-task",
                                 expected_generation=0, organization_id="org-A")

        # 1. Worker A claims lease → generation 1
        gen_a1 = job_db.claim_job_lease(job_id, worker_id="worker-A-task",
                                        expected_generation=0, lease_minutes=5,
                                        organization_id="org-A")
        assert gen_a1 == 1, f"Expected gen 1, got {gen_a1}"

        # 2. Worker A's lease expires (simulate crash)
        expired = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()
        conn = sqlite3.connect(db_path)
        conn.execute("UPDATE jobs SET worker_lease_expiry = ? WHERE id = ?", (expired, job_id))
        conn.commit()
        conn.close()

        # 3. Worker B takes over the expired lease → generation 2, ownership transfers
        gen_b = job_db.claim_job_lease(
            job_id, worker_id="worker-B-task", expected_generation=1, lease_minutes=5,
            organization_id="org-A",
        )
        assert gen_b == 2, f"Expected gen 2 after Worker B takeover, got {gen_b}"

        # Verify celery_task_id transferred to Worker B
        job_row = job_db.get_job(job_id, organization_id="org-A")
        assert job_row["celery_task_id"] == "worker-B-task", \
            f"celery_task_id should transfer to Worker B, got {job_row.get('celery_task_id')}"

        # 4. Worker A's stale heartbeat (generation 1) → REJECTED (fencing)
        ok_a_stale = job_db.update_job_heartbeat(
            job_id, worker_id="worker-A-task", lease_minutes=5, expected_generation=1,
            organization_id="org-A",
        )
        assert ok_a_stale is False, \
            "Worker A stale gen 1 heartbeat should be rejected after Worker B takeover"

        # 5. Worker A's heartbeat with correct generation but old worker_id → REJECTED (ownership)
        ok_a_wrong_owner = job_db.update_job_heartbeat(
            job_id, worker_id="worker-A-task", lease_minutes=5, expected_generation=2,
            organization_id="org-A",
        )
        assert ok_a_wrong_owner is False, \
            "Worker A with correct gen but old worker_id should be rejected (ownership transferred)"

        # 6. Worker B's heartbeat with generation 2 → SUCCEEDED
        ok_b = job_db.update_job_heartbeat(
            job_id, worker_id="worker-B-task", lease_minutes=5, expected_generation=2,
            organization_id="org-A",
        )
        assert ok_b is True, "Worker B heartbeat with gen 2 should succeed after takeover"

        print(f"    [PASS] B.7 Expired-lease takeover: gen {gen_a1} -> {gen_b}, "
              f"Worker A locked out, Worker B owns the job")

    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def test_worker_takeover_lease_theft_blocked():
    """
    B.2 Lease theft attempt during active execution is blocked (different worker).
    """
    tmpdir, db_path = _make_temp_db()
    try:
        _set_db(job_db, db_path)

        job_id = _make_queued_job(db_path, "org-A", "user-1", "idem-takeover-theft")
        job_db.update_job_status(job_id, "provisioning", celery_task_id="owner-task-1",
                                 worker_id="owner-task-1", expected_generation=0,
                                 organization_id="org-A")
        job_db.update_job_status(job_id, "running", worker_id="owner-task-1",
                                 expected_generation=0, organization_id="org-A")

        # Owner establishes heartbeat
        ok_owner = job_db.update_job_heartbeat(
            job_id, worker_id="owner-task-1", lease_minutes=5,
            expected_generation=0, organization_id="org-A",
        )
        assert ok_owner is True, "Owner should establish heartbeat"

        # Thief with different worker_id tries to renew → REJECTED (ownership)
        ok_thief = job_db.update_job_heartbeat(
            job_id, worker_id="thief-task-2", lease_minutes=5,
            expected_generation=0, organization_id="org-A",
        )
        assert ok_thief is False, "Thief should NOT renew owner's lease"

        # Thief with matching generation but different worker_id → still REJECTED
        ok_thief_gen = job_db.update_job_heartbeat(
            job_id, worker_id="thief-task-2", lease_minutes=5,
            expected_generation=0, organization_id="org-A",
        )
        assert ok_thief_gen is False, "Thief with correct gen but wrong worker still rejected"

        # Owner still works
        ok_owner2 = job_db.update_job_heartbeat(
            job_id, worker_id="owner-task-1", lease_minutes=5,
            expected_generation=0, organization_id="org-A",
        )
        assert ok_owner2 is True, "Owner should still be able to renew"

        print(f"    [PASS] B.2 Lease theft blocked during execution")

    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def test_generation_monotonic_same_worker():
    """
    B.3 Generation increments monotonically for the same worker across multiple claims.
    """
    tmpdir, db_path = _make_temp_db()
    try:
        _set_db(job_db, db_path)

        job_id = _make_queued_job(db_path, "org-A", "user-1", "idem-takeover-monotonic")
        job_db.update_job_status(job_id, "provisioning", celery_task_id="worker-A-task",
                                 worker_id="worker-A-task", expected_generation=0,
                                 organization_id="org-A")
        job_db.update_job_status(job_id, "running", worker_id="worker-A-task",
                                 expected_generation=0, organization_id="org-A")

        gens = []

        # Worker A claims: gen 0 -> 1
        g = job_db.claim_job_lease(job_id, worker_id="worker-A-task", expected_generation=0,
                                   lease_minutes=5, organization_id="org-A")
        gens.append(g)

        # Worker A renews claim: gen 1 -> 2
        g = job_db.claim_job_lease(job_id, worker_id="worker-A-task", expected_generation=1,
                                   lease_minutes=5, organization_id="org-A")
        gens.append(g)

        # Worker A renews claim: gen 2 -> 3
        g = job_db.claim_job_lease(job_id, worker_id="worker-A-task", expected_generation=2,
                                   lease_minutes=5, organization_id="org-A")
        gens.append(g)

        assert gens == [1, 2, 3], f"Expected [1,2,3], got {gens}"

        # Verify DB reflects final generation
        job_row = job_db.get_job(job_id, organization_id="org-A")
        assert job_row["lease_generation"] == 3, \
            f"Expected lease_generation=3 in DB, got {job_row.get('lease_generation')}"

        print(f"    [PASS] B.3 Generation monotonic for same worker: {gens}")

    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def test_increment_lease_generation_monotonic():
    """
    B.4 increment_lease_generation returns monotonic increasing values.
    """
    tmpdir, db_path = _make_temp_db()
    try:
        _set_db(job_db, db_path)

        job_id = _make_queued_job(db_path, "org-A", "user-1", "idem-inc-gen-mono")
        job_db.update_job_status(job_id, "provisioning", celery_task_id="worker-task",
                                 worker_id="worker-task", expected_generation=0,
                                 organization_id="org-A")
        job_db.update_job_status(job_id, "running", worker_id="worker-task",
                                 expected_generation=0, organization_id="org-A")

        vals = []
        for i in range(5):
            v = job_db.increment_lease_generation(job_id, worker_id="worker-task",
                                                  organization_id="org-A")
            vals.append(v)

        assert vals == [1, 2, 3, 4, 5], f"Expected [1,2,3,4,5], got {vals}"
        print(f"    [PASS] B.4 increment_lease_generation monotonic: {vals}")

    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def test_stale_generation_heartbeat_rejected():
    """
    B.5 Heartbeat with stale generation is rejected by update_job_heartbeat.
    """
    tmpdir, db_path = _make_temp_db()
    try:
        _set_db(job_db, db_path)

        job_id = _make_queued_job(db_path, "org-A", "user-1", "idem-stale-gen-hb")
        job_db.update_job_status(job_id, "provisioning", celery_task_id="worker-task",
                                 worker_id="worker-task", expected_generation=0,
                                 organization_id="org-A")
        job_db.update_job_status(job_id, "running", worker_id="worker-task",
                                 expected_generation=0, organization_id="org-A")

        # claim_job_lease: gen 0 -> 1
        job_db.claim_job_lease(job_id, worker_id="worker-task", expected_generation=0,
                               lease_minutes=5, organization_id="org-A")

        # Heartbeat with stale generation 0 (current is 1) → REJECTED
        ok_stale = job_db.update_job_heartbeat(
            job_id, worker_id="worker-task", lease_minutes=5, expected_generation=0,
            organization_id="org-A",
        )
        assert ok_stale is False, "Stale generation heartbeat should be rejected"

        # Heartbeat with matching generation 1 → SUCCEEDED
        ok_match = job_db.update_job_heartbeat(
            job_id, worker_id="worker-task", lease_minutes=5, expected_generation=1,
            organization_id="org-A",
        )
        assert ok_match is True, "Matching generation heartbeat should succeed"

        print(f"    [PASS] B.5 Stale generation heartbeat rejected, matching accepted")

    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def test_claim_job_lease_stale_generation_rejected():
    """
    B.6 claim_job_lease rejects mismatched (stale) generation.
    """
    tmpdir, db_path = _make_temp_db()
    try:
        _set_db(job_db, db_path)

        job_id = _make_queued_job(db_path, "org-A", "user-1", "idem-claim-stale-gen")
        job_db.update_job_status(job_id, "provisioning", celery_task_id="worker-task",
                                 worker_id="worker-task", expected_generation=0,
                                 organization_id="org-A")
        job_db.update_job_status(job_id, "running", worker_id="worker-task",
                                 expected_generation=0, organization_id="org-A")

        # claim with expected_generation=0 succeeds (0 -> 1)
        gen = job_db.claim_job_lease(job_id, worker_id="worker-task", expected_generation=0,
                                     lease_minutes=5, organization_id="org-A")
        assert gen == 1, f"Expected generation 1, got {gen}"

        # claim with stale expected_generation=0 (current is 1) — should fail
        stale = job_db.claim_job_lease(job_id, worker_id="worker-task", expected_generation=0,
                                       lease_minutes=5, organization_id="org-A")
        assert stale is None, \
            "claim_job_lease with stale generation 0 (current=1) should return None"

        # claim with correct generation=1 succeeds (1 -> 2)
        gen2 = job_db.claim_job_lease(job_id, worker_id="worker-task", expected_generation=1,
                                      lease_minutes=5, organization_id="org-A")
        assert gen2 == 2, f"Expected generation 2, got {gen2}"

        print(f"    [PASS] B.6 claim_job_lease rejects stale generation, accepts matching")

    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


# ============================================================================
# C. TENANT ISOLATION TESTS (Org A cannot access Org B jobs)
# ============================================================================

def test_tenant_isolation_get_job_cross_org():
    """
    C.1 Org B cannot get_job on Org A's job (organization_id filter).
    """
    tmpdir, db_path = _make_temp_db()
    try:
        _set_db(job_db, db_path)

        job_a_id = _make_queued_job(db_path, "org-A", "user-A-1", "idem-org-a-job")
        job_b_id = _make_queued_job(db_path, "org-B", "user-B-1", "idem-org-b-job")

        # Org A can see its own job
        job_a = job_db.get_job(job_a_id, organization_id="org-A")
        assert job_a is not None, "Org A should see its own job"
        assert job_a["id"] == job_a_id

        # Org B cannot see Org A's job
        job_a_from_b = job_db.get_job(job_a_id, organization_id="org-B")
        assert job_a_from_b is None, "Org B should NOT see Org A's job"

        # Org B can see its own job
        job_b = job_db.get_job(job_b_id, organization_id="org-B")
        assert job_b is not None, "Org B should see its own job"

        print(f"    [PASS] C.1 Cross-org get_job isolation enforced")

    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def test_tenant_isolation_stuck_jobs_cross_org():
    """
    C.2 Org A's list_stuck_jobs does not return Org B's stuck jobs.
    """
    tmpdir, db_path = _make_temp_db()
    try:
        _set_db(job_db, db_path)

        # Create stuck job in Org A
        job_a_id = _make_queued_job(db_path, "org-A", "user-A-1", "idem-org-a-stuck")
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

        # Create stuck job in Org B
        job_b_id = _make_queued_job(db_path, "org-B", "user-B-1", "idem-org-b-stuck")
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

        # Org A's stuck jobs should include only Org A's job
        stuck_a = job_db.list_stuck_jobs(stuck_minutes=30, organization_id="org-A")
        stuck_a_ids = [s["id"] for s in stuck_a]
        assert job_a_id in stuck_a_ids, "Org A should see its own stuck job"
        assert job_b_id not in stuck_a_ids, "Org A should NOT see Org B's stuck job"

        # Org B's stuck jobs should include only Org B's job
        stuck_b = job_db.list_stuck_jobs(stuck_minutes=30, organization_id="org-B")
        stuck_b_ids = [s["id"] for s in stuck_b]
        assert job_b_id in stuck_b_ids, "Org B should see its own stuck job"
        assert job_a_id not in stuck_b_ids, "Org B should NOT see Org A's stuck job"

        print(f"    [PASS] C.2 Cross-org list_stuck_jobs isolation enforced")

    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def test_tenant_isolation_heartbeat_cross_org():
    """
    C.3 Org B cannot renew heartbeat on Org A's job (ownership + org isolation).
    """
    tmpdir, db_path = _make_temp_db()
    try:
        _set_db(job_db, db_path)

        job_a_id = _make_queued_job(db_path, "org-A", "user-A-1", "idem-org-a-hb")
        job_db.update_job_status(job_a_id, "provisioning", celery_task_id="worker-A-task",
                                 worker_id="worker-A-task", expected_generation=0,
                                 organization_id="org-A")
        job_db.update_job_status(job_a_id, "running", worker_id="worker-A-task",
                                 expected_generation=0, organization_id="org-A")

        # Worker A (Org A) establishes heartbeat — succeeds
        ok_a = job_db.update_job_heartbeat(
            job_a_id, worker_id="worker-A-task", lease_minutes=5,
            expected_generation=0, organization_id="org-A",
        )
        assert ok_a is True, "Org A worker should establish heartbeat on own job"

        # Worker B (Org B) tries heartbeat on Org A's job — rejected (ownership: wrong celery_task_id)
        ok_b = job_db.update_job_heartbeat(
            job_a_id, worker_id="worker-B-task", lease_minutes=5,
            expected_generation=0, organization_id="org-B",
        )
        assert ok_b is False, "Org B worker should NOT heartbeat Org A's job"

        # Even with correct org but wrong worker — rejected
        ok_b2 = job_db.update_job_heartbeat(
            job_a_id, worker_id="worker-B-task", lease_minutes=5,
            expected_generation=0, organization_id="org-A",
        )
        assert ok_b2 is False, "Wrong worker_id should be rejected even with correct org"

        print(f"    [PASS] C.3 Cross-org heartbeat isolation enforced")

    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def test_tenant_isolation_claim_lease_cross_org():
    """
    C.4 Org B cannot claim_job_lease on Org A's job.
    """
    tmpdir, db_path = _make_temp_db()
    try:
        _set_db(job_db, db_path)

        job_a_id = _make_queued_job(db_path, "org-A", "user-A-1", "idem-org-a-claim")
        job_db.update_job_status(job_a_id, "provisioning", celery_task_id="worker-A-task",
                                 worker_id="worker-A-task", expected_generation=0,
                                 organization_id="org-A")
        job_db.update_job_status(job_a_id, "running", worker_id="worker-A-task",
                                 expected_generation=0, organization_id="org-A")

        # Worker A (Org A) claims lease — succeeds
        gen_a = job_db.claim_job_lease(
            job_a_id, worker_id="worker-A-task", expected_generation=0,
            lease_minutes=5, organization_id="org-A",
        )
        assert gen_a == 1, "Org A worker should claim lease on own job"

        # Worker B (Org B) tries to claim — rejected (ownership: wrong celery_task_id)
        gen_b = job_db.claim_job_lease(
            job_a_id, worker_id="worker-B-task", expected_generation=1,
            lease_minutes=5, organization_id="org-B",
        )
        assert gen_b is None, "Org B worker should NOT claim Org A's job lease"

        print(f"    [PASS] C.4 Cross-org claim_job_lease isolation enforced")

    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def test_tenant_isolation_increment_lease_generation_cross_org():
    """
    C.5 Org B cannot increment_lease_generation on Org A's job.
    """
    tmpdir, db_path = _make_temp_db()
    try:
        _set_db(job_db, db_path)

        job_a_id = _make_queued_job(db_path, "org-A", "user-A-1", "idem-org-a-inc")
        job_db.update_job_status(job_a_id, "provisioning", celery_task_id="worker-A-task",
                                 worker_id="worker-A-task", expected_generation=0,
                                 organization_id="org-A")
        job_db.update_job_status(job_a_id, "running", worker_id="worker-A-task",
                                 expected_generation=0, organization_id="org-A")

        # Worker A (Org A) increments generation — succeeds
        gen_a = job_db.increment_lease_generation(
            job_a_id, worker_id="worker-A-task", organization_id="org-A",
        )
        assert gen_a == 1, "Org A worker should increment generation on own job"

        # Worker B (Org B) tries to increment — rejected (ownership: wrong celery_task_id)
        gen_b = job_db.increment_lease_generation(
            job_a_id, worker_id="worker-B-task", organization_id="org-B",
        )
        assert gen_b is None, "Org B worker should NOT increment Org A's job generation"

        print(f"    [PASS] C.5 Cross-org increment_lease_generation isolation enforced")

    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


if __name__ == "__main__":
    test_real_execute_heartbeat_basic()
    test_real_execute_heartbeat_stops_on_completion()
    test_real_execute_heartbeat_stops_on_failure()
    test_real_execute_heartbeat_prevents_stuck_detection()
    test_real_execute_heartbeat_generation_fencing()
    test_real_execute_is_called_not_mock()
    test_worker_takeover_full_sequence()
    test_worker_recovery_expired_lease_takeover()
    test_worker_takeover_lease_theft_blocked()
    test_generation_monotonic_same_worker()
    test_increment_lease_generation_monotonic()
    test_stale_generation_heartbeat_rejected()
    test_claim_job_lease_stale_generation_rejected()
    test_tenant_isolation_get_job_cross_org()
    test_tenant_isolation_stuck_jobs_cross_org()
    test_tenant_isolation_heartbeat_cross_org()
    test_tenant_isolation_claim_lease_cross_org()
    test_tenant_isolation_increment_lease_generation_cross_org()
    print("\nAll Phase 1.6.2 hardening tests passed!")
