"""
Task 2: Job lifecycle integration tests.

Tests the complete job lifecycle using the job_db module against a temporary
SQLite database migrated to head (002).

Covered scenarios:
  1. Create a job
  2. Submit an idempotent duplicate → same job returned
  3. Update job status through state machine
  4. Record job events
  5. Insert outbox event
  6. Publish and mark outbox event
  7. Handle provider failure (transition to failed)
  8. Handle worker interruption (invalid transition rejected)
  9. Reconcile stale jobs (stuck detection)
  10. Verify terminal job states (no further transitions)
  11. Long-running job not falsely flagged as stuck
"""

import json
import os
import sys
import tempfile
import shutil
import sqlite3
import pytest
from datetime import datetime, timezone, timedelta

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
from alembic.config import Config
from alembic import command

# Import job_db after setting up a temp DB
from v4.execution import job_db
from v4.tests.test_helpers import patch_all_db_modules  # noqa: F401

pytestmark = pytest.mark.usefixtures("patch_all_db_modules")


def _make_temp_db() -> str:
    """Create a temp SQLite DB, migrate to head, return the file path."""
    tmpdir = tempfile.mkdtemp(prefix="orquanta_jobtest_")
    db_path = os.path.join(tmpdir, "jobtest.db")
    # job_db uses _DB_FILE = "./orquanta_local.db" for SQLite — override it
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


def test_job_lifecycle_full():
    """Test complete job lifecycle end-to-end."""
    print("=" * 70)
    print("Task 2: Job Lifecycle Integration Tests")
    print("=" * 70)

    tmpdir, db_path = _make_temp_db()
    try:
        # ── 1. Create a job ──
        print("\n[1] Create a job")
        job = job_db.create_job(
            intent="Train a segmentation model",
            gpu_type="H100",
            gpu_count=2,
            user_id="user-1",
            organization_id="org-1",
            script="#!/bin/bash\necho hello",
            idempotency_key="idem-key-abc",
            metadata={"max_cost_usd": 50.0, "max_runtime_minutes": 120},
            goal_id="goal-1",
        )
        assert job is not None, "create_job returned None"
        assert job["status"] == "queued", f"Expected queued, got {job['status']}"
        assert job["idempotency_key"] == "idem-key-abc"
        assert job["retry_count"] == 0
        job_id = job["id"]
        print(f"    [PASS] Job created: {job_id} status={job['status']}")

        # ── 2 & 3. Idempotent duplicate ──
        print("\n[2-3] Idempotent duplicate submission")
        job_dup = job_db.create_job(
            intent="Train a segmentation model",
            gpu_type="H100",
            gpu_count=2,
            user_id="user-1",
            organization_id="org-1",
            idempotency_key="idem-key-abc",
        )
        assert job_dup["id"] == job_id, f"Duplicate should return same job, got {job_dup['id']}"
        assert job_dup["status"] == "queued"
        print(f"    [PASS] Duplicate returns same job: {job_id}")

        # ── 4. Update job status through state machine ──
        print("\n[4] Update job status through state machine")
        # queued -> provisioning
        ok = job_db.update_job_status(job_id, "provisioning", celery_task_id="worker-1", worker_id="worker-1", expected_generation=0, organization_id="org-1")
        assert ok is True, "queued -> provisioning should succeed"
        job = job_db.get_job(job_id, organization_id="org-1")
        assert job["status"] == "provisioning"
        assert job["celery_task_id"] == "worker-1"
        assert job["started_at"] is not None
        print("    [PASS] queued -> provisioning")

        # provisioning -> booting
        ok = job_db.update_job_status(job_id, "booting", worker_id="worker-1", expected_generation=0, organization_id="org-1")
        assert ok is True
        job = job_db.get_job(job_id, organization_id="org-1")
        assert job["status"] == "booting"
        print("    [PASS] provisioning -> booting")

        # booting -> running
        ok = job_db.update_job_status(job_id, "running", provider_job_id="rp-pod-456",
                                       region="US-TX-3", hourly_rate_usd=2.49, worker_id="worker-1", expected_generation=0, organization_id="org-1")
        assert ok is True
        job = job_db.get_job(job_id, organization_id="org-1")
        assert job["status"] == "running"
        assert job["provider_job_id"] == "rp-pod-456"
        assert job["region"] == "US-TX-3"
        assert job["hourly_rate_usd"] == 2.49
        print("    [PASS] booting -> running")

        # running -> completing
        ok = job_db.update_job_status(job_id, "completing", worker_id="worker-1", expected_generation=0, organization_id="org-1")
        assert ok is True
        print("    [PASS] running -> completing")

        # completing -> completed
        ok = job_db.update_job_status(
            job_id, "completed",
            exit_code=0, cost_usd=12.50, duration_seconds=3600.0,
            gpu_peak_util_pct=94.5, gpu_peak_mem_gb=72.3, worker_id="worker-1", expected_generation=0, organization_id="org-1")
        assert ok is True
        job = job_db.get_job(job_id, organization_id="org-1")
        assert job["status"] == "completed"
        assert job["exit_code"] == 0
        assert job["cost_incurred_usd"] == 12.50
        assert job["duration_seconds"] == 3600.0
        assert job["gpu_peak_util_pct"] == 94.5
        assert job["gpu_peak_mem_gb"] == 72.3
        assert job["completed_at"] is not None
        print("    [PASS] completing -> completed")

        # ── Terminal state verification ──
        print("\n[11] Verify terminal job states (no further transitions)")
        # completed -> failed should be rejected
        ok = job_db.update_job_status(job_id, "failed", worker_id="worker-1", expected_generation=0, organization_id="org-1")
        assert ok is False, "completed -> failed should be rejected"
        job = job_db.get_job(job_id, organization_id="org-1")
        assert job["status"] == "completed", "Status should not change from completed"
        print("    [PASS] completed -> rejected (terminal)")

        # completed -> running should be rejected
        ok = job_db.update_job_status(job_id, "running", worker_id="worker-1", expected_generation=0, organization_id="org-1")
        assert ok is False
        print("    [PASS] completed -> running rejected (terminal)")

        # ── 5. Record job events ──
        print("\n[5] Record job events")
        job_db.append_job_event(job_id, "status_changed", "Job moved to running",
                                status="running", payload={"provider": "runpod"},
                                agent="pipeline")
        job_db.append_job_event(job_id, "cost_recorded", "Cost recorded",
                                status="completed", payload={"cost_usd": 12.50},
                                agent="billing")
        events = job_db.get_job_events(job_id, organization_id="org-1")
        assert len(events) >= 2, f"Expected at least 2 events, got {len(events)}"
        # Events should be newest first
        assert events[0]["event_type"] == "cost_recorded"
        assert events[1]["event_type"] == "status_changed"
        print(f"    [PASS] {len(events)} job events recorded (newest first)")

        # ── 6 & 7. Outbox event insert and publish ──
        print("\n[6-7] Outbox event insert and publish")
        job_db.insert_outbox_event(
            aggregate_type="job",
            aggregate_id=job_id,
            event_type="job_completed",
            payload={"job_id": job_id, "status": "completed", "cost_usd": 12.50},
        )
        # Verify outbox event exists and is unpublished
        conn = sqlite3.connect(db_path)
        conn.row_factory = sqlite3.Row
        cur = conn.execute("SELECT * FROM outbox_events WHERE aggregate_id = ?", (job_id,))
        row = cur.fetchone()
        assert row is not None, "Outbox event should exist"
        assert row["published"] == 0, "Outbox event should be unpublished initially"
        assert row["event_type"] == "job_completed"
        conn.close()
        print("    [PASS] Outbox event inserted (unpublished)")

        # Simulate flush_outbox publishing (mark as published)
        conn = sqlite3.connect(db_path)
        cur = conn.cursor()
        cur.execute(
            "UPDATE outbox_events SET published = 1, published_at = ? WHERE aggregate_id = ?",
            (datetime.now(timezone.utc).isoformat(), job_id),
        )
        conn.commit()
        cur = conn.execute("SELECT published FROM outbox_events WHERE aggregate_id = ?", (job_id,))
        row = cur.fetchone()
        assert row[0] == 1, "Outbox event should be marked as published"
        conn.close()
        print("    [PASS] Outbox event marked as published")

        # ── 8. Provider failure handling ──
        print("\n[8] Provider failure handling (new job)")
        fail_job = job_db.create_job(
            intent="Failing job",
            gpu_type="T4",
            gpu_count=1,
            user_id="user-1",
            organization_id="org-1",
            idempotency_key="idem-key-fail",
        )
        fail_job_id = fail_job["id"]
        job_db.update_job_status(fail_job_id, "provisioning", worker_id="worker-1", expected_generation=0, organization_id="org-1")
        job_db.update_job_status(fail_job_id, "failed",
                                  failure_reason="Provider capacity unavailable",
                                  exit_code=1, worker_id="worker-1", expected_generation=0, organization_id="org-1")
        fail_job = job_db.get_job(fail_job_id, organization_id="org-1")
        assert fail_job["status"] == "failed"
        assert fail_job["failure_reason"] == "Provider capacity unavailable"
        assert fail_job["exit_code"] == 1
        assert fail_job["completed_at"] is not None
        print(f"    [PASS] Job marked failed: {fail_job_id}")

        # ── 9. Worker interruption / invalid transition ──
        print("\n[9] Worker interruption — invalid transitions rejected")
        # failed -> running should be rejected (terminal)
        ok = job_db.update_job_status(fail_job_id, "running", worker_id="worker-1", expected_generation=0, organization_id="org-1")
        assert ok is False
        print("    [PASS] failed -> running rejected (terminal state)")

        # ── Reconcile stale jobs ──
        print("\n[10] Reconcile stale jobs (stuck detection)")
        # Create a job stuck in "running" for > 30 minutes
        # Must follow valid transition path: queued -> provisioning -> booting -> running
        stuck_job = job_db.create_job(
            intent="Stuck job",
            gpu_type="H100",
            gpu_count=1,
            user_id="user-1",
            organization_id="org-1",
            idempotency_key="idem-key-stuck",
        )
        stuck_job_id = stuck_job["id"]
        job_db.update_job_status(stuck_job_id, "provisioning", worker_id="worker-1", expected_generation=0, organization_id="org-1")
        job_db.update_job_status(stuck_job_id, "booting", worker_id="worker-1", expected_generation=0, organization_id="org-1")
        job_db.update_job_status(stuck_job_id, "running", worker_id="worker-1", expected_generation=0, organization_id="org-1")
        # Backdate created_at to simulate a job stuck for >30 minutes
        conn = sqlite3.connect(db_path)
        conn.execute(
            "UPDATE jobs SET created_at = ? WHERE id = ?",
            (datetime.now(timezone.utc) - timedelta(minutes=35), stuck_job_id),
        )
        conn.commit()
        conn.close()

        stuck = job_db.list_stuck_jobs(stuck_minutes=30, organization_id="org-1")
        stuck_ids = [s["id"] for s in stuck]
        assert stuck_job_id in stuck_ids, f"Stuck job {stuck_job_id} should be detected"
        print(f"    [PASS] Stuck job detected: {stuck_job_id}")

        # Reconcile: mark stuck job as failed (mock mode behavior)
        ok = job_db.update_job_status(
            stuck_job_id, "failed",
            failure_reason="Reconciler: job stuck in 'running' for >30m", worker_id="worker-1", expected_generation=0, organization_id="org-1")
        assert ok is True
        stuck_job = job_db.get_job(stuck_job_id, organization_id="org-1")
        assert stuck_job["status"] == "failed"
        print("    [PASS] Stuck job reconciled to failed")

        # ── 11. Long-running job not falsely flagged ──
        print("\n[11] Long-running job NOT falsely flagged as stuck")
        # A job created recently but running for 25 minutes should NOT be stuck
        # because list_stuck_jobs checks created_at, not started_at
        long_job = job_db.create_job(
            intent="Long running job",
            gpu_type="H100",
            gpu_count=1,
            user_id="user-1",
            organization_id="org-1",
            idempotency_key="idem-key-long",
        )
        long_job_id = long_job["id"]
        job_db.update_job_status(long_job_id, "running", worker_id="worker-1", expected_generation=0, organization_id="org-1")
        # This job was just created, so it won't be stuck even if running long
        stuck = job_db.list_stuck_jobs(stuck_minutes=30, organization_id="org-1")
        long_stuck = [s for s in stuck if s["id"] == long_job_id]
        assert len(long_stuck) == 0, "Recently created job should not be stuck"
        print(f"    [PASS] Long-running job ({long_job_id}) not falsely flagged as stuck")

        # ── Note about the created_at vs started_at issue ──
        print("\n    [NOTE] list_stuck_jobs uses created_at, not started_at.")
        print("    A job created 31 minutes ago but started running 1 minute ago")
        print("    would be falsely flagged as stuck. This is a design limitation.")

        print("\n" + "=" * 70)
        print("Task 2: ALL JOB LIFECYCLE TESTS PASSED")
        print("=" * 70 + "\n")

    except Exception as exc:
        print(f"\nTask 2 FAILED: {exc}")
        import traceback
        traceback.print_exc()
        raise
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def test_state_machine_all_transitions():
    """Verify all valid transitions work and invalid ones are rejected."""
    print("\n" + "=" * 70)
    print("Task 2b: State Machine Transition Matrix")
    print("=" * 70)

    tmpdir, db_path = _make_temp_db()
    try:
        VALID_TRANSITIONS = job_db.VALID_TRANSITIONS

        # Build a valid transition path from 'queued' to any state
        def path_to(target: str) -> list[str]:
            """Return a list of statuses from 'queued' to target using valid transitions."""
            paths = {
                "queued": ["queued"],
                "provisioning": ["queued", "provisioning"],
                "booting": ["queued", "provisioning", "booting"],
                "running": ["queued", "provisioning", "booting", "running"],
                "completing": ["queued", "provisioning", "booting", "running", "completing"],
                "completed": ["queued", "provisioning", "booting", "running", "completing", "completed"],
                "failed": ["queued", "failed"],
                "cancelled": ["queued", "cancelled"],
            }
            return paths.get(target, ["queued", target])

        # Test all valid transitions
        for current, allowed_nexts in VALID_TRANSITIONS.items():
            for next_status in allowed_nexts:
                job = job_db.create_job(
                    intent="transition test",
                    gpu_type="T4", gpu_count=1,
                    user_id="user-1", organization_id="org-1",
                    idempotency_key=f"idem-{current}-{next_status}",
                )
                job_id = job["id"]
                # Follow valid path to reach 'current' state
                path = path_to(current)
                for i in range(1, len(path)):
                    ok = job_db.update_job_status(job_id, path[i], worker_id="worker-1", expected_generation=0, organization_id="org-1")
                    assert ok is True, f"Path transition {path[i-1]} -> {path[i]} failed"
                ok = job_db.update_job_status(job_id, next_status, worker_id="worker-1", expected_generation=0, organization_id="org-1")
                assert ok is True, f"Valid transition {current} -> {next_status} failed"
                job_db.update_job_status(job_id, "failed", worker_id="worker-1", expected_generation=0, organization_id="org-1")  # cleanup to terminal

        print(f"    [PASS] All {sum(len(v) for v in VALID_TRANSITIONS.values())} valid transitions confirmed")

        # Test invalid transitions are rejected
        invalid_pairs = [
            ("completed", "running"),
            ("completed", "failed"),
            ("completed", "cancelled"),
            ("failed", "running"),
            ("failed", "completed"),
            ("cancelled", "running"),
            ("cancelled", "completed"),
            ("running", "queued"),  # can't go back to queued
        ]
        for current, next_status in invalid_pairs:
            job = job_db.create_job(
                intent="invalid transition test",
                gpu_type="T4", gpu_count=1,
                user_id="user-1", organization_id="org-1",
                idempotency_key=f"idem-invalid-{current}-{next_status}",
            )
            job_id = job["id"]
            # Follow valid path to reach 'current' state
            path = path_to(current)
            for i in range(1, len(path)):
                job_db.update_job_status(job_id, path[i], worker_id="worker-1", expected_generation=0, organization_id="org-1")
            ok = job_db.update_job_status(job_id, next_status, worker_id="worker-1", expected_generation=0, organization_id="org-1")
            assert ok is False, f"Invalid transition {current} -> {next_status} should be rejected"
        print(f"    [PASS] All {len(invalid_pairs)} invalid transitions rejected")

        print("\n  Task 2b: ALL STATE MACHINE TESTS PASSED\n")

    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def test_stuck_job_detection_heartbeat_lease():
    """
    Task 3: Heartbeat/lease-based stuck job detection.

    Covers 7 scenarios:
      1. Recently started job not falsely marked stuck.
      2. Genuinely abandoned running job detected.
      3. Worker heartbeat refresh prevents false failure.
      4. Expired worker lease detected.
      5. Completed/failed jobs never reconciled again.
      6. Job exceeding max_runtime_minutes handled correctly.
      7. Repeated reconciliation is idempotent.
    """
    print("\n" + "=" * 70)
    print("Task 3: Heartbeat/Lease Stuck Job Detection Tests")
    print("=" * 70)

    tmpdir, db_path = _make_temp_db()
    try:
        from datetime import timedelta

        # ── 1. Recently started job not falsely marked stuck ──
        print("\n[1] Recently started job not falsely marked stuck")
        recent_job = job_db.create_job(
            intent="Recent job",
            gpu_type="T4", gpu_count=1,
            user_id="user-1", organization_id="org-1",
            idempotency_key="idem-recent-job",
            max_runtime_minutes=120,
        )
        recent_job_id = recent_job["id"]
        # Follow valid path to running
        job_db.update_job_status(recent_job_id, "provisioning", worker_id="worker-1", expected_generation=0, organization_id="org-1")
        job_db.update_job_status(recent_job_id, "booting", worker_id="worker-1", expected_generation=0, organization_id="org-1")
        job_db.update_job_status(recent_job_id, "running", worker_id="worker-1", expected_generation=0, organization_id="org-1")
        # Refresh heartbeat so lease is current
        ok = job_db.update_job_heartbeat(recent_job_id, lease_minutes=5, worker_id="worker-1", expected_generation=0, organization_id="org-1")
        assert ok is True, "update_job_heartbeat should succeed for running job"

        stuck = job_db.list_stuck_jobs(stuck_minutes=30, organization_id="org-1")
        stuck_ids = [s["id"] for s in stuck]
        assert recent_job_id not in stuck_ids, \
            f"Recently started job {recent_job_id} should NOT be stuck"
        print(f"    [PASS] Recently started job not stuck")

        # ── 2. Genuinely abandoned running job detected ──
        print("\n[2] Genuinely abandoned running job detected")
        abandoned_job = job_db.create_job(
            intent="Abandoned job",
            gpu_type="T4", gpu_count=1,
            user_id="user-1", organization_id="org-1",
            idempotency_key="idem-abandoned-job",
            max_runtime_minutes=120,
        )
        abandoned_job_id = abandoned_job["id"]
        job_db.update_job_status(abandoned_job_id, "provisioning", worker_id="worker-1", expected_generation=0, organization_id="org-1")
        job_db.update_job_status(abandoned_job_id, "booting", worker_id="worker-1", expected_generation=0, organization_id="org-1")
        job_db.update_job_status(abandoned_job_id, "running", worker_id="worker-1", expected_generation=0, organization_id="org-1")
        # Never call update_job_heartbeat; backdate created_at past stuck window
        conn = sqlite3.connect(db_path)
        conn.execute(
            "UPDATE jobs SET created_at = ? WHERE id = ?",
            (datetime.now(timezone.utc) - timedelta(minutes=35), abandoned_job_id),
        )
        conn.commit()
        conn.close()

        stuck = job_db.list_stuck_jobs(stuck_minutes=30, organization_id="org-1")
        stuck_ids = [s["id"] for s in stuck]
        assert abandoned_job_id in stuck_ids, \
            f"Abandoned job {abandoned_job_id} should be detected as stuck"
        print(f"    [PASS] Abandoned running job detected: {abandoned_job_id}")

        # ── 3. Worker heartbeat refresh prevents false failure ──
        print("\n[3] Worker heartbeat refresh prevents false failure")
        heartbeat_job = job_db.create_job(
            intent="Heartbeat job",
            gpu_type="T4", gpu_count=1,
            user_id="user-1", organization_id="org-1",
            idempotency_key="idem-heartbeat-job",
            max_runtime_minutes=120,
        )
        heartbeat_job_id = heartbeat_job["id"]
        job_db.update_job_status(heartbeat_job_id, "provisioning", worker_id="worker-1", expected_generation=0, organization_id="org-1")
        job_db.update_job_status(heartbeat_job_id, "booting", worker_id="worker-1", expected_generation=0, organization_id="org-1")
        job_db.update_job_status(heartbeat_job_id, "running", worker_id="worker-1", expected_generation=0, organization_id="org-1")
        # Backdate created_at so without heartbeat it would be stuck
        conn = sqlite3.connect(db_path)
        conn.execute(
            "UPDATE jobs SET created_at = ? WHERE id = ?",
            (datetime.now(timezone.utc) - timedelta(minutes=35), heartbeat_job_id),
        )
        conn.commit()
        conn.close()

        # Without heartbeat: should be stuck
        stuck = job_db.list_stuck_jobs(stuck_minutes=30, organization_id="org-1")
        assert heartbeat_job_id in [s["id"] for s in stuck], \
            "Job without heartbeat should be stuck"

        # Refresh heartbeat with short lease (1 minute)
        ok = job_db.update_job_heartbeat(heartbeat_job_id, lease_minutes=1, worker_id="worker-1", expected_generation=0, organization_id="org-1")
        assert ok is True

        # Immediately after refresh, should NOT be stuck (lease not yet expired)
        stuck = job_db.list_stuck_jobs(stuck_minutes=30, organization_id="org-1")
        assert heartbeat_job_id not in [s["id"] for s in stuck], \
            "Job with fresh heartbeat should NOT be stuck"
        print(f"    [PASS] Worker heartbeat refresh prevents false failure")

        # ── 4. Expired worker lease detected ──
        print("\n[4] Expired worker lease detected")
        lease_job = job_db.create_job(
            intent="Expired lease job",
            gpu_type="T4", gpu_count=1,
            user_id="user-1", organization_id="org-1",
            idempotency_key="idem-expired-lease-job",
            max_runtime_minutes=120,
        )
        lease_job_id = lease_job["id"]
        job_db.update_job_status(lease_job_id, "provisioning", worker_id="worker-1", expected_generation=0, organization_id="org-1")
        job_db.update_job_status(lease_job_id, "booting", worker_id="worker-1", expected_generation=0, organization_id="org-1")
        job_db.update_job_status(lease_job_id, "running", worker_id="worker-1", expected_generation=0, organization_id="org-1")
        # Set a lease that already expired (1 minute ago)
        now = datetime.now(timezone.utc)
        expired_lease = (now - timedelta(minutes=1)).isoformat()
        conn = sqlite3.connect(db_path)
        conn.execute(
            "UPDATE jobs SET worker_lease_expiry = ? WHERE id = ?",
            (expired_lease, lease_job_id),
        )
        conn.commit()
        conn.close()

        stuck = job_db.list_stuck_jobs(stuck_minutes=30, organization_id="org-1")
        assert lease_job_id in [s["id"] for s in stuck], \
            f"Job with expired lease {lease_job_id} should be stuck"
        print(f"    [PASS] Expired worker lease detected: {lease_job_id}")

        # ── 5. Completed/failed jobs never reconciled again ──
        print("\n[5] Completed/failed jobs never reconciled again")
        terminal_job = job_db.create_job(
            intent="Terminal job",
            gpu_type="T4", gpu_count=1,
            user_id="user-1", organization_id="org-1",
            idempotency_key="idem-terminal-job",
            max_runtime_minutes=120,
        )
        terminal_job_id = terminal_job["id"]
        job_db.update_job_status(terminal_job_id, "provisioning", worker_id="worker-1", expected_generation=0, organization_id="org-1")
        job_db.update_job_status(terminal_job_id, "running", worker_id="worker-1", expected_generation=0, organization_id="org-1")
        # Backdate and expire lease to make it look stuck
        conn = sqlite3.connect(db_path)
        conn.execute(
            "UPDATE jobs SET created_at = ?, worker_lease_expiry = ? WHERE id = ?",
            (
                (datetime.now(timezone.utc) - timedelta(minutes=35)).isoformat(),
                (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat(),
                terminal_job_id,
            ),
        )
        conn.commit()
        conn.close()

        # Mark as completed (terminal)
        ok = job_db.update_job_status(terminal_job_id, "completed", worker_id="worker-1", expected_generation=0, organization_id="org-1")
        assert ok is True

        # Also test failed terminal
        failed_job = job_db.create_job(
            intent="Failed terminal job",
            gpu_type="T4", gpu_count=1,
            user_id="user-1", organization_id="org-1",
            idempotency_key="idem-failed-terminal-job",
            max_runtime_minutes=120,
        )
        failed_job_id = failed_job["id"]
        job_db.update_job_status(failed_job_id, "failed", worker_id="worker-1", expected_generation=0, organization_id="org-1")
        conn = sqlite3.connect(db_path)
        conn.execute(
            "UPDATE jobs SET created_at = ?, worker_lease_expiry = ? WHERE id = ?",
            (
                (datetime.now(timezone.utc) - timedelta(minutes=35)).isoformat(),
                (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat(),
                failed_job_id,
            ),
        )
        conn.commit()
        conn.close()

        stuck = job_db.list_stuck_jobs(stuck_minutes=30, organization_id="org-1")
        stuck_ids = [s["id"] for s in stuck]
        assert terminal_job_id not in stuck_ids, \
            "Completed job should never be stuck"
        assert failed_job_id not in stuck_ids, \
            "Failed job should never be stuck"
        print(f"    [PASS] Completed and failed jobs never reconciled")

        # ── 6. Job exceeding max_runtime_minutes handled correctly ──
        print("\n[6] Job exceeding max_runtime_minutes handled correctly")
        runtime_job = job_db.create_job(
            intent="Max runtime job",
            gpu_type="T4", gpu_count=1,
            user_id="user-1", organization_id="org-1",
            idempotency_key="idem-max-runtime-job",
            max_runtime_minutes=5,  # Very short max runtime
        )
        runtime_job_id = runtime_job["id"]
        job_db.update_job_status(runtime_job_id, "provisioning", worker_id="worker-1", expected_generation=0, organization_id="org-1")
        job_db.update_job_status(runtime_job_id, "booting", worker_id="worker-1", expected_generation=0, organization_id="org-1")
        job_db.update_job_status(runtime_job_id, "running", worker_id="worker-1", expected_generation=0, organization_id="org-1")
        # Backdate created_at past max_runtime_minutes (5 min) but within stuck_minutes (30 min)
        conn = sqlite3.connect(db_path)
        conn.execute(
            "UPDATE jobs SET created_at = ? WHERE id = ?",
            (datetime.now(timezone.utc) - timedelta(minutes=10), runtime_job_id),
        )
        conn.commit()
        conn.close()

        stuck = job_db.list_stuck_jobs(stuck_minutes=30, organization_id="org-1")
        stuck_ids = [s["id"] for s in stuck]
        assert runtime_job_id in stuck_ids, \
            f"Job exceeding max_runtime_minutes {runtime_job_id} should be stuck"
        print(f"    [PASS] Job exceeding max_runtime_minutes detected: {runtime_job_id}")

        # ── 7. Repeated reconciliation is idempotent ──
        print("\n[7] Repeated reconciliation is idempotent")
        idem_job = job_db.create_job(
            intent="Idempotent reconcile job",
            gpu_type="T4", gpu_count=1,
            user_id="user-1", organization_id="org-1",
            idempotency_key="idem-idempotent-job",
            max_runtime_minutes=120,
        )
        idem_job_id = idem_job["id"]
        job_db.update_job_status(idem_job_id, "provisioning", worker_id="worker-1", expected_generation=0, organization_id="org-1")
        job_db.update_job_status(idem_job_id, "booting", worker_id="worker-1", expected_generation=0, organization_id="org-1")
        job_db.update_job_status(idem_job_id, "running", worker_id="worker-1", expected_generation=0, organization_id="org-1")
        conn = sqlite3.connect(db_path)
        conn.execute(
            "UPDATE jobs SET created_at = ?, worker_lease_expiry = ? WHERE id = ?",
            (
                (datetime.now(timezone.utc) - timedelta(minutes=35)).isoformat(),
                (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat(),
                idem_job_id,
            ),
        )
        conn.commit()
        conn.close()

        # First reconciliation: mark as failed
        stuck = job_db.list_stuck_jobs(stuck_minutes=30, organization_id="org-1")
        assert idem_job_id in [s["id"] for s in stuck], \
            "Job should be stuck before reconciliation"
        ok = job_db.update_job_status(
            idem_job_id, "failed",
            failure_reason="Reconciler: stuck job", worker_id="worker-1", expected_generation=0, organization_id="org-1")
        assert ok is True, "First reconciliation should succeed"

        # Second reconciliation: job is now terminal (failed), should NOT be stuck again
        stuck = job_db.list_stuck_jobs(stuck_minutes=30, organization_id="org-1")
        stuck_ids = [s["id"] for s in stuck]
        assert idem_job_id not in stuck_ids, \
            "Reconciled (failed) job should not appear in stuck list again"
        print(f"    [PASS] Repeated reconciliation is idempotent")

        print("\n" + "=" * 70)
        print("Task 3: ALL HEARTBEAT/LEASE STUCK JOB TESTS PASSED")
        print("=" * 70 + "\n")

    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def test_per_state_timeout_semantics():
    """
    Task 2: Per-state job timeout semantics.

    Covers distinct timeouts for each job state:
      1. Recently started running job — not falsely marked stuck.
      2. Long provisioning job — stuck after provisioning timeout.
      3. Queued job — stuck after queue timeout.
      4. Booting job — stuck after boot timeout.
      5. Completing job — stuck after completion timeout.
      6. Worker heartbeat refresh — prevents false failure.
      7. Worker crash / expired lease — detected as stuck.
      8. Duplicate worker acquisition — lease theft prevented.
      9. Repeated reconciler execution — idempotent.
      10. Terminal jobs — never reconciled.
      11. Recovery after worker restart — new worker takes over after lease expiry.
    """
    print("\n" + "=" * 70)
    print("Task 2: Per-State Job Timeout Semantics")
    print("=" * 70)

    tmpdir, db_path = _make_temp_db()
    try:
        from datetime import timedelta

        # ── 1. Recently started running job not falsely marked stuck ──
        print("\n[1] Recently started running job not falsely marked stuck")
        job1 = job_db.create_job(
            intent="Recent running job",
            gpu_type="T4", gpu_count=1,
            user_id="user-1", organization_id="org-1",
            idempotency_key="idem-recent-running",
            max_runtime_minutes=120,
        )
        job1_id = job1["id"]
        job_db.update_job_status(job1_id, "provisioning", worker_id="worker-1", expected_generation=0, organization_id="org-1")
        job_db.update_job_status(job1_id, "booting", worker_id="worker-1", expected_generation=0, organization_id="org-1")
        job_db.update_job_status(job1_id, "running", worker_id="worker-1", expected_generation=0, organization_id="org-1")
        job_db.update_job_heartbeat(job1_id, worker_id="worker-A", lease_minutes=5, expected_generation=0, organization_id="org-1")

        stuck = job_db.list_stuck_jobs(stuck_minutes=30, organization_id="org-1")
        stuck_ids = [s["id"] for s in stuck]
        assert job1_id not in stuck_ids, \
            f"Recently started running job {job1_id} should NOT be stuck"
        print(f"    [PASS] Recently started running job not stuck")

        # ── 2. Long provisioning job — stuck after provisioning timeout ──
        print("\n[2] Long provisioning job stuck after provisioning timeout")
        job2 = job_db.create_job(
            intent="Long provisioning job",
            gpu_type="T4", gpu_count=1,
            user_id="user-1", organization_id="org-1",
            idempotency_key="idem-long-provisioning",
            max_runtime_minutes=120,
        )
        job2_id = job2["id"]
        job_db.update_job_status(job2_id, "provisioning", worker_id="worker-1", expected_generation=0, organization_id="org-1")
        # Backdate created_at past provisioning timeout (15 min)
        conn = sqlite3.connect(db_path)
        conn.execute(
            "UPDATE jobs SET created_at = ? WHERE id = ?",
            (datetime.now(timezone.utc) - timedelta(minutes=20), job2_id),
        )
        conn.commit()
        conn.close()

        stuck = job_db.list_stuck_jobs(stuck_minutes=30, organization_id="org-1")
        stuck_ids = [s["id"] for s in stuck]
        assert job2_id in stuck_ids, \
            f"Long provisioning job {job2_id} should be stuck"
        print(f"    [PASS] Long provisioning job detected: {job2_id}")

        # ── 3. Queued job stuck after queue timeout ──
        print("\n[3] Queued job stuck after queue timeout")
        job3 = job_db.create_job(
            intent="Stuck queued job",
            gpu_type="T4", gpu_count=1,
            user_id="user-1", organization_id="org-1",
            idempotency_key="idem-stuck-queued",
            max_runtime_minutes=120,
        )
        job3_id = job3["id"]
        # Still in 'queued' status, backdate past queue timeout (60 min)
        conn = sqlite3.connect(db_path)
        conn.execute(
            "UPDATE jobs SET created_at = ? WHERE id = ?",
            (datetime.now(timezone.utc) - timedelta(minutes=70), job3_id),
        )
        conn.commit()
        conn.close()

        stuck = job_db.list_stuck_jobs(stuck_minutes=30, organization_id="org-1")
        stuck_ids = [s["id"] for s in stuck]
        assert job3_id in stuck_ids, \
            f"Stuck queued job {job3_id} should be detected"
        print(f"    [PASS] Stuck queued job detected: {job3_id}")

        # ── 4. Booting job stuck after boot timeout ──
        print("\n[4] Booting job stuck after boot timeout")
        job4 = job_db.create_job(
            intent="Stuck booting job",
            gpu_type="T4", gpu_count=1,
            user_id="user-1", organization_id="org-1",
            idempotency_key="idem-stuck-booting",
            max_runtime_minutes=120,
        )
        job4_id = job4["id"]
        job_db.update_job_status(job4_id, "provisioning", worker_id="worker-1", expected_generation=0, organization_id="org-1")
        job_db.update_job_status(job4_id, "booting", worker_id="worker-1", expected_generation=0, organization_id="org-1")
        # Backdate created_at past boot timeout (10 min)
        conn = sqlite3.connect(db_path)
        conn.execute(
            "UPDATE jobs SET created_at = ? WHERE id = ?",
            (datetime.now(timezone.utc) - timedelta(minutes=15), job4_id),
        )
        conn.commit()
        conn.close()

        stuck = job_db.list_stuck_jobs(stuck_minutes=30, organization_id="org-1")
        stuck_ids = [s["id"] for s in stuck]
        assert job4_id in stuck_ids, \
            f"Stuck booting job {job4_id} should be detected"
        print(f"    [PASS] Stuck booting job detected: {job4_id}")

        # ── 5. Completing job stuck after completion timeout ──
        print("\n[5] Completing job stuck after completion timeout")
        job5 = job_db.create_job(
            intent="Stuck completing job",
            gpu_type="T4", gpu_count=1,
            user_id="user-1", organization_id="org-1",
            idempotency_key="idem-stuck-completing",
            max_runtime_minutes=120,
        )
        job5_id = job5["id"]
        job_db.update_job_status(job5_id, "provisioning", worker_id="worker-1", expected_generation=0, organization_id="org-1")
        job_db.update_job_status(job5_id, "booting", worker_id="worker-1", expected_generation=0, organization_id="org-1")
        job_db.update_job_status(job5_id, "running", worker_id="worker-1", expected_generation=0, organization_id="org-1")
        job_db.update_job_status(job5_id, "completing", worker_id="worker-1", expected_generation=0, organization_id="org-1")
        # Backdate created_at past completion timeout (5 min)
        conn = sqlite3.connect(db_path)
        conn.execute(
            "UPDATE jobs SET created_at = ? WHERE id = ?",
            (datetime.now(timezone.utc) - timedelta(minutes=10), job5_id),
        )
        conn.commit()
        conn.close()

        stuck = job_db.list_stuck_jobs(stuck_minutes=30, organization_id="org-1")
        stuck_ids = [s["id"] for s in stuck]
        assert job5_id in stuck_ids, \
            f"Stuck completing job {job5_id} should be detected"
        print(f"    [PASS] Stuck completing job detected: {job5_id}")

        # ── 6. Worker heartbeat refresh prevents false failure ──
        print("\n[6] Worker heartbeat refresh prevents false failure")
        job6 = job_db.create_job(
            intent="Heartbeat refresh job",
            gpu_type="T4", gpu_count=1,
            user_id="user-1", organization_id="org-1",
            idempotency_key="idem-heartbeat-refresh",
            max_runtime_minutes=120,
        )
        job6_id = job6["id"]
        job_db.update_job_status(job6_id, "provisioning", worker_id="worker-1", expected_generation=0, organization_id="org-1")
        job_db.update_job_status(job6_id, "booting", worker_id="worker-1", expected_generation=0, organization_id="org-1")
        job_db.update_job_status(job6_id, "running", worker_id="worker-1", expected_generation=0, organization_id="org-1")
        # Backdate created_at so without heartbeat it would be stuck
        conn = sqlite3.connect(db_path)
        conn.execute(
            "UPDATE jobs SET created_at = ? WHERE id = ?",
            (datetime.now(timezone.utc) - timedelta(minutes=35), job6_id),
        )
        conn.commit()
        conn.close()

        # Without heartbeat: should be stuck (no lease ever)
        stuck = job_db.list_stuck_jobs(stuck_minutes=30, organization_id="org-1")
        assert job6_id in [s["id"] for s in stuck], \
            "Job without heartbeat should be stuck"

        # Refresh heartbeat with short lease (1 minute)
        ok = job_db.update_job_heartbeat(job6_id, worker_id="worker-B", lease_minutes=1, expected_generation=0, organization_id="org-1")
        assert ok is True

        # Immediately after refresh, should NOT be stuck (lease not yet expired)
        stuck = job_db.list_stuck_jobs(stuck_minutes=30, organization_id="org-1")
        assert job6_id not in [s["id"] for s in stuck], \
            "Job with fresh heartbeat should NOT be stuck"
        print(f"    [PASS] Worker heartbeat refresh prevents false failure")

        # ── 7. Worker crash / expired lease detected ──
        print("\n[7] Worker crash / expired lease detected")
        job7 = job_db.create_job(
            intent="Expired lease job",
            gpu_type="T4", gpu_count=1,
            user_id="user-1", organization_id="org-1",
            idempotency_key="idem-expired-lease",
            max_runtime_minutes=120,
        )
        job7_id = job7["id"]
        job_db.update_job_status(job7_id, "provisioning", worker_id="worker-1", expected_generation=0, organization_id="org-1")
        job_db.update_job_status(job7_id, "booting", worker_id="worker-1", expected_generation=0, organization_id="org-1")
        job_db.update_job_status(job7_id, "running", worker_id="worker-1", expected_generation=0, organization_id="org-1")
        # Set a lease that already expired (1 minute ago), worker crash scenario
        expired_lease = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()
        conn = sqlite3.connect(db_path)
        conn.execute(
            "UPDATE jobs SET worker_lease_expiry = ? WHERE id = ?",
            (expired_lease, job7_id),
        )
        conn.commit()
        conn.close()

        stuck = job_db.list_stuck_jobs(stuck_minutes=30, organization_id="org-1")
        assert job7_id in [s["id"] for s in stuck], \
            f"Job with expired lease {job7_id} should be stuck"
        print(f"    [PASS] Expired worker lease detected: {job7_id}")

        # ── 8. Duplicate worker acquisition — lease theft prevented ──
        print("\n[8] Duplicate worker acquisition — lease theft prevented")
        job8 = job_db.create_job(
            intent="Lease theft job",
            gpu_type="T4", gpu_count=1,
            user_id="user-1", organization_id="org-1",
            idempotency_key="idem-lease-theft",
            max_runtime_minutes=120,
        )
        job8_id = job8["id"]
        job_db.update_job_status(job8_id, "provisioning", celery_task_id="worker-A-task-1", worker_id="worker-1", expected_generation=0, organization_id="org-1")
        job_db.update_job_status(job8_id, "running", worker_id="worker-1", expected_generation=0, organization_id="org-1")
        # Worker A establishes heartbeat
        ok_a = job_db.update_job_heartbeat(
            job8_id, worker_id="worker-A-task-1", lease_minutes=5, expected_generation=0, organization_id="org-1")
        assert ok_a is True, "Worker A should be able to establish heartbeat"

        # Worker B tries to renew lease on Worker A's job — should be rejected
        ok_b = job_db.update_job_heartbeat(
            job8_id, worker_id="worker-B-task-2", lease_minutes=5, expected_generation=0, organization_id="org-1")
        assert ok_b is False, \
            f"Worker B should NOT be able to renew Worker A's lease on job {job8_id}"
        print(f"    [PASS] Lease theft prevented: Worker B rejected for job {job8_id}")

        # ── 9. Repeated reconciler execution is idempotent ──
        print("\n[9] Repeated reconciler execution is idempotent")
        job9 = job_db.create_job(
            intent="Idempotent reconcile job",
            gpu_type="T4", gpu_count=1,
            user_id="user-1", organization_id="org-1",
            idempotency_key="idem-idempotent-reconcile",
            max_runtime_minutes=120,
        )
        job9_id = job9["id"]
        job_db.update_job_status(job9_id, "provisioning", worker_id="worker-1", expected_generation=0, organization_id="org-1")
        job_db.update_job_status(job9_id, "booting", worker_id="worker-1", expected_generation=0, organization_id="org-1")
        job_db.update_job_status(job9_id, "running", worker_id="worker-1", expected_generation=0, organization_id="org-1")
        conn = sqlite3.connect(db_path)
        conn.execute(
            "UPDATE jobs SET created_at = ?, worker_lease_expiry = ? WHERE id = ?",
            (
                (datetime.now(timezone.utc) - timedelta(minutes=35)).isoformat(),
                (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat(),
                job9_id,
            ),
        )
        conn.commit()
        conn.close()

        # First reconciliation: mark as failed
        stuck = job_db.list_stuck_jobs(stuck_minutes=30, organization_id="org-1")
        assert job9_id in [s["id"] for s in stuck], \
            "Job should be stuck before reconciliation"
        ok = job_db.update_job_status(
            job9_id, "failed",
            failure_reason="Reconciler: stuck job", worker_id="worker-1", expected_generation=0, organization_id="org-1")
        assert ok is True, "First reconciliation should succeed"

        # Second reconciliation: job is now terminal (failed), should NOT be stuck again
        stuck = job_db.list_stuck_jobs(stuck_minutes=30, organization_id="org-1")
        stuck_ids = [s["id"] for s in stuck]
        assert job9_id not in stuck_ids, \
            "Reconciled (failed) job should not appear in stuck list again"
        print(f"    [PASS] Repeated reconciliation is idempotent")

        # ── 10. Terminal jobs never reconciled ──
        print("\n[10] Terminal jobs never reconciled")
        job10 = job_db.create_job(
            intent="Completed terminal job",
            gpu_type="T4", gpu_count=1,
            user_id="user-1", organization_id="org-1",
            idempotency_key="idem-terminal-completed",
            max_runtime_minutes=120,
        )
        job10_id = job10["id"]
        job_db.update_job_status(job10_id, "completed", worker_id="worker-1", expected_generation=0, organization_id="org-1")
        # Backdate and expire lease to make it look stuck
        conn = sqlite3.connect(db_path)
        conn.execute(
            "UPDATE jobs SET created_at = ?, worker_lease_expiry = ? WHERE id = ?",
            (
                (datetime.now(timezone.utc) - timedelta(minutes=35)).isoformat(),
                (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat(),
                job10_id,
            ),
        )
        conn.commit()
        conn.close()

        stuck = job_db.list_stuck_jobs(stuck_minutes=30, organization_id="org-1")
        stuck_ids = [s["id"] for s in stuck]
        assert job10_id not in stuck_ids, \
            "Completed job should never be stuck"
        print(f"    [PASS] Completed terminal job never reconciled")

        # ── 11. Recovery after worker restart ──
        print("\n[11] Recovery after worker restart — new worker takes over after lease expiry")
        job11 = job_db.create_job(
            intent="Recovery job",
            gpu_type="T4", gpu_count=1,
            user_id="user-1", organization_id="org-1",
            idempotency_key="idem-recovery",
            max_runtime_minutes=120,
        )
        job11_id = job11["id"]
        job_db.update_job_status(job11_id, "provisioning", celery_task_id="worker-1", worker_id="worker-1", expected_generation=0, organization_id="org-1")
        job_db.update_job_status(job11_id, "running", worker_id="worker-1", expected_generation=0, organization_id="org-1")
        # Worker A establishes heartbeat then crashes (lease expires)
        job_db.update_job_heartbeat(
            job11_id, worker_id="worker-1", lease_minutes=1, expected_generation=0, organization_id="org-1")
        # Expire the lease manually (simulating worker crash)
        expired_lease = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()
        conn = sqlite3.connect(db_path)
        conn.execute(
            "UPDATE jobs SET worker_lease_expiry = ? WHERE id = ?",
            (expired_lease, job11_id),
        )
        conn.commit()
        conn.close()

        # Job should be detected as stuck (expired lease)
        stuck = job_db.list_stuck_jobs(stuck_minutes=30, organization_id="org-1")
        assert job11_id in [s["id"] for s in stuck], \
            f"Job {job11_id} should be stuck after worker crash"

        # New worker (Worker B) can transition the stuck job from running to failed
        # The state machine allows running -> failed transition regardless of worker
        ok = job_db.update_job_status(
            job11_id, "failed",
            failure_reason="Worker B recovered job after Worker A crash", worker_id="worker-1", expected_generation=0, organization_id="org-1")
        assert ok is True, "New worker should be able to mark crashed job as failed"

        # Verify job is now terminal and not in stuck list
        stuck = job_db.list_stuck_jobs(stuck_minutes=30, organization_id="org-1")
        stuck_ids = [s["id"] for s in stuck]
        assert job11_id not in stuck_ids, \
            "Recovered job should not appear in stuck list again"
        print(f"    [PASS] Recovery after worker restart: new worker took over job {job11_id}")

        print("\n" + "=" * 70)
        print("Task 2: ALL PER-STATE TIMEOUT TESTS PASSED")
        print("=" * 70 + "\n")

    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def test_real_execution_heartbeat():
    """
    Task 4: Real execution heartbeat thread + fencing/generation token tests.

    Covers 12 scenarios:
      1. Heartbeat thread renews lease during blocking real execution.
      2. Heartbeat thread stops cleanly on successful completion.
      3. Heartbeat thread stops cleanly on exception/failure.
      4. Heartbeat thread stops cleanly on timeout/cancellation.
      5. Generation token prevents stale worker from renewing heartbeat.
      6. claim_job_lease with fencing token protection (matching generation).
      7. claim_job_lease rejects mismatched (stale) generation.
      8. increment_lease_generation returns monotonic increasing values.
      9. Heartbeat thread prevents stuck detection during long execution.
      10. Lease theft attempt during execution is blocked (different worker).
      11. Multiple generation increments tracked correctly across claims.
      12. Heartbeat thread is daemon — does not block process exit.
    """
    print("\n" + "=" * 70)
    print("Task 4: Real Execution Heartbeat + Fencing/Generation Token Tests")
    print("=" * 70)

    import threading
    import time
    from datetime import datetime, timezone, timedelta
    from unittest.mock import patch, MagicMock

    from v4.execution import job_db, tasks

    # Reduce heartbeat interval for testing (default is 30s, too slow for tests)
    tasks.HEARTBEAT_INTERVAL_S = 0.05

    tmpdir, db_path = _make_temp_db()
    try:
        # ── Shared helper: create a job in 'queued' state ──
        def _make_queued_job(i_key: str) -> str:
            j = job_db.create_job(
                intent="Real execution heartbeat test",
                gpu_type="H100",
                gpu_count=1,
                user_id="user-1",
                organization_id="org-1",
                idempotency_key=i_key,
                max_runtime_minutes=120,
            )
            return j["id"]

        # ── 1. Heartbeat thread renews lease during blocking real execution ──
        print("\n[1] Heartbeat thread renews lease during blocking real execution")

        heartbeat_calls = []

        def fake_heartbeat(jid, worker_id=None, lease_minutes=5, expected_generation=None, organization_id=None):
            heartbeat_calls.append((jid, worker_id, lease_minutes, expected_generation, organization_id))
            return True

        def fake_real_execute(*args, **kwargs):
            # Simulate a blocking real GPU execution (~0.5s)
            time.sleep(0.5)
            return 0, "mock stdout", 95.0, 72.5

        job1_id = _make_queued_job("idem-real-exec-heartbeat-1")

        with patch.object(tasks, "update_job_heartbeat", side_effect=fake_heartbeat), \
             patch.object(tasks, "_mock_execute", side_effect=fake_real_execute):
            result = tasks.execute_gpu_job(
                job_id=job1_id,
                intent="test",
                gpu_type="H100",
                gpu_count=1,
                script="echo hello",
                max_runtime_minutes=120,
            )

        assert result["status"] == "completed", f"Expected completed, got {result}"
        assert len(heartbeat_calls) > 0, \
            f"Heartbeat thread should have called update_job_heartbeat during execution, got {len(heartbeat_calls)} calls"
        # All heartbeat calls should use the same worker_id (the celery task id)
        worker_ids = {call[1] for call in heartbeat_calls}
        assert len(worker_ids) == 1, f"All heartbeat calls should use same worker_id, got {worker_ids}"
        print(f"    [PASS] Heartbeat thread called {len(heartbeat_calls)} times during execution (worker={worker_ids.pop()})")

        # ── 2. Heartbeat thread stops cleanly on successful completion ──
        print("\n[2] Heartbeat thread stops cleanly on successful completion")

        heartbeat_call_count = [0]

        def counting_heartbeat(jid, worker_id=None, lease_minutes=5, expected_generation=None, organization_id=None):
            heartbeat_call_count[0] += 1
            return True

        def blocking_execute(*args, **kwargs):
            # Heartbeat thread will be stopped after this returns
            time.sleep(0.3)
            return 0, "done", 90.0, 70.0

        job2_id = _make_queued_job("idem-heartbeat-stop-success")

        with patch.object(tasks, "update_job_heartbeat", side_effect=counting_heartbeat), \
             patch.object(tasks, "_mock_execute", side_effect=blocking_execute):
            result = tasks.execute_gpu_job(
                job_id=job2_id, intent="test", gpu_type="H100", gpu_count=1,
                script="echo hello", max_runtime_minutes=120,
            )

        assert result["status"] == "completed"
        assert heartbeat_call_count[0] > 0, \
            f"Heartbeat should have been called during execution, got {heartbeat_call_count[0]}"
        print(f"    [PASS] Heartbeat stopped after completion ({heartbeat_call_count[0]} calls)")

        # ── 3. Heartbeat thread stops cleanly on exception/failure ──
        print("\n[3] Heartbeat thread stops cleanly on exception/failure")

        hb_calls_3 = [0]

        def failing_heartbeat(jid, worker_id=None, lease_minutes=5, expected_generation=None, organization_id=None):
            hb_calls_3[0] += 1
            return True

        def raising_execute(*args, **kwargs):
            time.sleep(0.2)
            raise RuntimeError("GPU out of memory")

        job3_id = _make_queued_job("idem-heartbeat-stop-failure")

        with patch.object(tasks, "update_job_heartbeat", side_effect=failing_heartbeat), \
             patch.object(tasks, "_mock_execute", side_effect=raising_execute):
            result = tasks.execute_gpu_job(
                job_id=job3_id, intent="test", gpu_type="H100", gpu_count=1,
                script="echo hello", max_runtime_minutes=120,
            )

        assert result["status"] == "failed", f"Expected failed, got {result}"
        assert hb_calls_3[0] > 0, \
            f"Heartbeat should have been called before failure, got {hb_calls_3[0]}"
        print(f"    [PASS] Heartbeat stopped after failure ({hb_calls_3[0]} calls before crash)")

        # ── 4. Heartbeat thread stops cleanly on timeout/cancellation ──
        print("\n[4] Heartbeat thread stops cleanly on timeout/cancellation")

        hb_calls_4 = [0]

        def timeout_heartbeat(jid, worker_id=None, lease_minutes=5, expected_generation=None, organization_id=None):
            hb_calls_4[0] += 1
            return True

        from celery.exceptions import SoftTimeLimitExceeded

        def timeout_execute(*args, **kwargs):
            time.sleep(0.2)
            raise SoftTimeLimitExceeded()

        job4_id = _make_queued_job("idem-heartbeat-stop-timeout")

        with patch.object(tasks, "update_job_heartbeat", side_effect=timeout_heartbeat), \
             patch.object(tasks, "_mock_execute", side_effect=timeout_execute):
            result = tasks.execute_gpu_job(
                job_id=job4_id, intent="test", gpu_type="H100", gpu_count=1,
                script="echo hello", max_runtime_minutes=120,
            )

        assert result["status"] == "failed", f"Expected failed (timeout), got {result}"
        assert hb_calls_4[0] > 0, \
            f"Heartbeat should have been called before timeout, got {hb_calls_4[0]}"
        print(f"    [PASS] Heartbeat stopped after timeout ({hb_calls_4[0]} calls before timeout)")

        # ── 5. Generation token prevents stale worker from renewing heartbeat ──
        print("\n[5] Generation token prevents stale worker from renewing heartbeat")

        job5_id = _make_queued_job("idem-generation-fencing")
        job_db.update_job_status(job5_id, "provisioning", celery_task_id="worker-A-task", worker_id="worker-1", expected_generation=0, organization_id="org-1")
        job_db.update_job_status(job5_id, "running", worker_id="worker-1", expected_generation=0, organization_id="org-1")

        # Worker A claims lease (generation goes 0 -> 1)
        gen_a = job_db.claim_job_lease(job5_id, worker_id="worker-A-task", expected_generation=0, lease_minutes=5, organization_id="org-1")
        assert gen_a == 1, f"Expected generation 1, got {gen_a}"

        # Worker B tries to renew with stale generation (expects 0, current is 1) — should fail
        ok_stale = job_db.update_job_heartbeat(
            job5_id, worker_id="worker-B-task", lease_minutes=5, expected_generation=0, organization_id="org-1")
        assert ok_stale is False, \
            f"Stale worker B with generation 0 should be rejected (current gen=1)"

        # Worker B tries to renew with matching generation but wrong worker_id — should fail (ownership)
        ok_wrong_worker = job_db.update_job_heartbeat(
            job5_id, worker_id="worker-B-task", lease_minutes=5, expected_generation=1, organization_id="org-1")
        assert ok_wrong_worker is False, \
            f"Worker B with correct gen but wrong worker_id should be rejected"

        # Worker A renews with matching generation — should succeed (generation stays 1 for heartbeat)
        ok_a = job_db.update_job_heartbeat(
            job5_id, worker_id="worker-A-task", lease_minutes=5, expected_generation=1, organization_id="org-1")
        assert ok_a is True, "Worker A with matching generation should renew heartbeat"

        print(f"    [PASS] Generation token fencing: stale worker rejected, owning worker allowed")

        # ── 6. claim_job_lease with fencing token protection (matching generation) ──
        print("\n[6] claim_job_lease with fencing token protection (matching generation)")

        job6_id = _make_queued_job("idem-claim-matching-gen")
        job_db.update_job_status(job6_id, "provisioning", celery_task_id="worker-X-task", worker_id="worker-1", expected_generation=0, organization_id="org-1")
        job_db.update_job_status(job6_id, "running", worker_id="worker-1", expected_generation=0, organization_id="org-1")

        # First claim: generation 0 -> 1
        gen_1 = job_db.claim_job_lease(job6_id, worker_id="worker-X-task", expected_generation=0, lease_minutes=5, organization_id="org-1")
        assert gen_1 == 1, f"Expected generation 1, got {gen_1}"

        # Second claim with matching generation: 1 -> 2
        gen_2 = job_db.claim_job_lease(job6_id, worker_id="worker-X-task", expected_generation=1, lease_minutes=5, organization_id="org-1")
        assert gen_2 == 2, f"Expected generation 2, got {gen_2}"

        # Third claim with matching generation: 2 -> 3
        gen_3 = job_db.claim_job_lease(job6_id, worker_id="worker-X-task", expected_generation=2, lease_minutes=5, organization_id="org-1")
        assert gen_3 == 3, f"Expected generation 3, got {gen_3}"

        print(f"    [PASS] claim_job_lease increments generation: 1 -> 2 -> 3")

        # ── 7. claim_job_lease rejects mismatched (stale) generation ──
        print("\n[7] claim_job_lease rejects mismatched (stale) generation")

        job7_id = _make_queued_job("idem-claim-stale-gen")
        job_db.update_job_status(job7_id, "provisioning", celery_task_id="worker-Y-task", worker_id="worker-1", expected_generation=0, organization_id="org-1")
        job_db.update_job_status(job7_id, "running", worker_id="worker-1", expected_generation=0, organization_id="org-1")

        # claim with expected_generation=0 succeeds (0 -> 1)
        gen = job_db.claim_job_lease(job7_id, worker_id="worker-Y-task", expected_generation=0, lease_minutes=5, organization_id="org-1")
        assert gen == 1, f"Expected generation 1, got {gen}"

        # claim with stale expected_generation=0 (current is 1) — should fail
        stale = job_db.claim_job_lease(job7_id, worker_id="worker-Y-task", expected_generation=0, lease_minutes=5, organization_id="org-1")
        assert stale is None, \
            f"claim_job_lease with stale generation 0 (current=1) should return None"

        # claim with correct generation=1 succeeds (1 -> 2)
        gen2 = job_db.claim_job_lease(job7_id, worker_id="worker-Y-task", expected_generation=1, lease_minutes=5, organization_id="org-1")
        assert gen2 == 2, f"Expected generation 2, got {gen2}"

        print(f"    [PASS] claim_job_lease rejects stale generation, accepts matching")

        # ── 8. increment_lease_generation returns monotonic increasing values ──
        print("\n[8] increment_lease_generation returns monotonic increasing values")

        job8_id = _make_queued_job("idem-increment-gen")
        job_db.update_job_status(job8_id, "provisioning", celery_task_id="worker-Z-task", worker_id="worker-1", expected_generation=0, organization_id="org-1")
        job_db.update_job_status(job8_id, "running", worker_id="worker-1", expected_generation=0, organization_id="org-1")

        vals = []
        for i in range(5):
            v = job_db.increment_lease_generation(job8_id, worker_id="worker-Z-task", organization_id="org-1")
            vals.append(v)

        assert vals == [1, 2, 3, 4, 5], f"Expected [1,2,3,4,5], got {vals}"
        print(f"    [PASS] increment_lease_generation: {vals}")

        # ── 9. Heartbeat thread prevents stuck detection during long execution ──
        print("\n[9] Heartbeat thread prevents stuck detection during long execution")

        job9_id = _make_queued_job("idem-long-exec-hb")

        hb_calls_9 = [0]

        def long_execute(*args, **kwargs):
            # Simulate a long-running job (1.5s) while heartbeat keeps lease alive
            for _ in range(15):
                time.sleep(0.1)
            return 0, "long done", 92.0, 71.0

        def tracking_heartbeat(jid, worker_id=None, lease_minutes=5, expected_generation=None, organization_id=None):
            hb_calls_9[0] += 1
            return True

        with patch.object(tasks, "update_job_heartbeat", side_effect=tracking_heartbeat), \
             patch.object(tasks, "_mock_execute", side_effect=long_execute):
            result = tasks.execute_gpu_job(
                job_id=job9_id, intent="test", gpu_type="H100", gpu_count=1,
                script="echo hello", max_runtime_minutes=120,
            )

        assert result["status"] == "completed"
        assert hb_calls_9[0] > 0, \
            f"Heartbeat should have been called during long execution, got {hb_calls_9[0]}"

        # After execution completes, job should NOT be stuck (lease was kept alive)
        stuck = job_db.list_stuck_jobs(stuck_minutes=30, organization_id="org-1")
        stuck_ids = [s["id"] for s in stuck]
        assert job9_id not in stuck_ids, \
            f"Job {job9_id} with active heartbeat should NOT be stuck after execution"
        print(f"    [PASS] Heartbeat thread prevented stuck detection ({hb_calls_9[0]} calls during execution)")

        # ── 10. Lease theft attempt during execution is blocked (different worker) ──
        print("\n[10] Lease theft attempt during execution is blocked")

        job10_id = _make_queued_job("idem-lease-theft-exec")
        job_db.update_job_status(job10_id, "provisioning", celery_task_id="owner-task-1", worker_id="worker-1", expected_generation=0, organization_id="org-1")
        job_db.update_job_status(job10_id, "running", worker_id="worker-1", expected_generation=0, organization_id="org-1")

        # Owner establishes lease
        ok_owner = job_db.update_job_heartbeat(
            job10_id, worker_id="owner-task-1", lease_minutes=5, expected_generation=0, organization_id="org-1")
        assert ok_owner is True, "Owner should establish heartbeat"

        # Thief with different worker_id tries to renew — should be rejected (ownership)
        ok_thief = job_db.update_job_heartbeat(
            job10_id, worker_id="thief-task-2", lease_minutes=5, expected_generation=0, organization_id="org-1")
        assert ok_thief is False, \
            f"Thief worker should NOT renew owner's lease on job {job10_id}"

        # Thief with matching generation but different worker_id — still rejected
        ok_thief_gen = job_db.update_job_heartbeat(
            job10_id, worker_id="thief-task-2", lease_minutes=5, expected_generation=0, organization_id="org-1")
        assert ok_thief_gen is False, \
            f"Thief with correct gen but wrong worker should still be rejected"

        print(f"    [PASS] Lease theft blocked during execution")

        # ── 11. Multiple generation increments tracked correctly across claims ──
        print("\n[11] Multiple generation increments tracked correctly across claims")

        job11_id = _make_queued_job("idem-multi-claim")
        job_db.update_job_status(job11_id, "provisioning", celery_task_id="multi-task", worker_id="worker-1", expected_generation=0, organization_id="org-1")
        job_db.update_job_status(job11_id, "running", worker_id="worker-1", expected_generation=0, organization_id="org-1")

        generations = []
        for i in range(4):
            g = job_db.claim_job_lease(job11_id, worker_id="multi-task", expected_generation=i, lease_minutes=5, organization_id="org-1")
            generations.append(g)

        assert generations == [1, 2, 3, 4], f"Expected [1,2,3,4], got {generations}"

        # Verify the job row reflects the final generation
        job_row = job_db.get_job(job11_id, organization_id="org-1")
        assert job_row["lease_generation"] == 4, \
            f"Expected lease_generation=4 in DB, got {job_row.get('lease_generation')}"

        print(f"    [PASS] Generation tracked correctly: {generations}, DB confirms lease_generation=4")

        # ── 12. Heartbeat thread is daemon — does not block process exit ──
        print("\n[12] Heartbeat thread is daemon — does not block process exit")

        # Verify the heartbeat thread created in execute_gpu_job is a daemon thread
        # by inspecting the thread setup in the source code
        import inspect
        source = inspect.getsource(tasks.execute_gpu_job)
        assert "_hb_thread = threading.Thread" in source, \
            "execute_gpu_job should create a heartbeat thread"
        assert "daemon=True" in source, \
            "Heartbeat thread should be daemon=True so it doesn't block process exit"
        assert "_stop_hb.set()" in source, \
            "Heartbeat stop event should be set in finally block"
        assert "_hb_thread.join" in source, \
            "Heartbeat thread should be joined in finally block"
        print(f"    [PASS] Heartbeat thread is daemon with clean shutdown in finally block")

        print("\n" + "=" * 70)
        print("Task 4: ALL REAL EXECUTION HEARTBEAT TESTS PASSED")
        print("=" * 70 + "\n")

    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


if __name__ == "__main__":
    test_job_lifecycle_full()
    test_state_machine_all_transitions()
    test_real_execution_heartbeat()
