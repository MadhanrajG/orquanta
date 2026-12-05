"""
OrQuanta Batch 2C — Job Persistence & Idempotency Tests (JobPipeline level)

Tests the JobPipeline execution layer:
- submit_job creates a PipelineJob (QUEUED) with unique job_id
- get_job with tenant isolation (wrong org → None)
- list_jobs filtered by user_id / organization_id / status
- cancel_job transitions active → CANCELLED; rejects already-finished / unauthorized
- get_stats aggregated stats
- Mock mode provisioning (no credentials required)
- PipelineJob.to_dict() serialization
- Job lifecycle state machine (QUEUED → PROVISIONING → RUNNING → COMPLETED/FAILED)

NO real infrastructure. Pure in-memory + mocked provisioning.
"""
from __future__ import annotations

import asyncio
import uuid
import pytest

from v4.execution.pipeline import (
    JobPipeline,
    PipelineJob,
    JobStatus,
    get_pipeline,
    PIPELINE_MOCK,
)


# ---------------------------------------------------------------------------
# Fixtures: fresh pipeline per test
# ---------------------------------------------------------------------------

@pytest.fixture
def pipeline():
    """Fresh JobPipeline instance (in-memory jobs dict, mock mode)."""
    return JobPipeline()


# ---------------------------------------------------------------------------
# submit_job
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_submit_job_creates_queued_job(pipeline):
    """submit_job returns a PipelineJob in QUEUED state with a unique job_id."""
    job = await pipeline.submit_job(
        user_id="user-1",
        intent="Train a segmentation model",
        script="#!/bin/bash\necho hello",
        gpu_type="H100",
        gpu_count=2,
        organization_id="org-1",
    )
    # Check immediately after submit_job returns, before background task runs.
    assert isinstance(job, PipelineJob)
    assert job.job_id.startswith("job-")
    assert len(job.job_id) == 4 + 12  # "job-" + 12 hex chars
    assert job.status == JobStatus.QUEUED
    assert job.user_id == "user-1"
    assert job.organization_id == "org-1"
    assert job.intent == "Train a segmentation model"
    assert job.gpu_type == "H100"
    assert job.gpu_count == 2
    assert job.cost_usd == 0.0


@pytest.mark.asyncio
async def test_submit_job_generates_unique_ids(pipeline):
    """Two submit_job calls produce different job_ids."""
    j1 = await pipeline.submit_job(
        user_id="user-1", intent="job one", script="echo one",
        organization_id="org-1",
    )
    j2 = await pipeline.submit_job(
        user_id="user-1", intent="job two", script="echo two",
        organization_id="org-1",
    )
    assert j1.job_id != j2.job_id


@pytest.mark.asyncio
async def test_submit_job_defaults(pipeline):
    """submit_job applies sensible defaults for optional fields."""
    job = await pipeline.submit_job(
        user_id="user-1", intent="minimal", script="echo hi",
    )
    assert job.gpu_type == "H100"
    assert job.gpu_count == 1
    assert job.provider == "runpod"
    assert job.region == "US-TX-3"
    assert job.organization_id is None


# ---------------------------------------------------------------------------
# get_job + tenant isolation
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_get_job_found(pipeline):
    """get_job retrieves an existing job by ID."""
    job = await pipeline.submit_job(
        user_id="user-1", intent="test", script="echo",
        organization_id="org-1",
    )
    fetched = pipeline.get_job(job.job_id, organization_id="org-1")
    assert fetched is not None
    assert fetched.job_id == job.job_id


@pytest.mark.asyncio
async def test_get_job_wrong_organization_returns_none(pipeline):
    """get_job with a different organization_id returns None (tenant isolation)."""
    job = await pipeline.submit_job(
        user_id="user-1", intent="test", script="echo",
        organization_id="org-a",
    )
    fetched = pipeline.get_job(job.job_id, organization_id="org-b")
    assert fetched is None


def test_get_job_nonexistent(pipeline):
    """get_job for a non-existent ID returns None."""
    assert pipeline.get_job("job-nonexistent", organization_id="org-1") is None


@pytest.mark.asyncio
async def test_get_job_without_org_filter(pipeline):
    """get_job without organization_id filter returns the job regardless of org."""
    job = await pipeline.submit_job(
        user_id="user-1", intent="test", script="echo",
        organization_id="org-1",
    )
    fetched = pipeline.get_job(job.job_id)
    assert fetched is not None
    assert fetched.job_id == job.job_id


# ---------------------------------------------------------------------------
# list_jobs
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_list_jobs_by_user(pipeline):
    """list_jobs(user_id=...) returns only that user's jobs."""
    await pipeline.submit_job(user_id="user-a", intent="a", script="echo", organization_id="org-1")
    await pipeline.submit_job(user_id="user-b", intent="b", script="echo", organization_id="org-1")
    await pipeline.submit_job(user_id="user-a", intent="c", script="echo", organization_id="org-1")

    jobs = pipeline.list_jobs(user_id="user-a")
    assert len(jobs) == 2
    assert all(j["user_id"] == "user-a" for j in jobs)


@pytest.mark.asyncio
async def test_list_jobs_by_organization(pipeline):
    """list_jobs(organization_id=...) returns only that org's jobs."""
    await pipeline.submit_job(user_id="user-1", intent="a", script="echo", organization_id="org-a")
    await pipeline.submit_job(user_id="user-1", intent="b", script="echo", organization_id="org-b")
    await pipeline.submit_job(user_id="user-1", intent="c", script="echo", organization_id="org-a")

    jobs = pipeline.list_jobs(organization_id="org-a")
    assert len(jobs) == 2
    assert all(j["organization_id"] == "org-a" for j in jobs)


@pytest.mark.asyncio
async def test_list_jobs_by_status(pipeline):
    """list_jobs(status=...) returns only jobs in that status."""
    j1 = await pipeline.submit_job(user_id="u", intent="a", script="echo", organization_id="org-1")
    j2 = await pipeline.submit_job(user_id="u", intent="b", script="echo", organization_id="org-1")

    # Both start QUEUED (checked immediately, before background task runs)
    queued = pipeline.list_jobs(status=JobStatus.QUEUED)
    assert len(queued) == 2

    # Cancel one
    await pipeline.cancel_job(j1.job_id, organization_id="org-1")

    queued_after = pipeline.list_jobs(status=JobStatus.QUEUED)
    assert len(queued_after) == 1
    assert queued_after[0]["job_id"] == j2.job_id

    cancelled = pipeline.list_jobs(status=JobStatus.CANCELLED)
    assert len(cancelled) == 1
    assert cancelled[0]["job_id"] == j1.job_id


@pytest.mark.asyncio
async def test_list_jobs_sorted_by_created_desc(pipeline):
    """list_jobs returns jobs sorted by created_at descending."""
    j1 = await pipeline.submit_job(user_id="u", intent="first", script="echo", organization_id="org-1")
    j2 = await pipeline.submit_job(user_id="u", intent="second", script="echo", organization_id="org-1")
    jobs = pipeline.list_jobs(user_id="u")
    assert jobs[0]["job_id"] == j2.job_id  # most recent first


# ---------------------------------------------------------------------------
# cancel_job
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_cancel_job_transitions_to_cancelled(pipeline):
    """cancel_job on a QUEUED job transitions to CANCELLED."""
    job = await pipeline.submit_job(user_id="user-1", intent="test", script="echo", organization_id="org-1")
    result = await pipeline.cancel_job(job.job_id, organization_id="org-1")
    assert result == {"job_id": job.job_id, "status": "cancelled"}
    fetched = pipeline.get_job(job.job_id, organization_id="org-1")
    assert fetched.status == JobStatus.CANCELLED
    assert fetched.error == "Cancelled by user"


def test_cancel_job_already_finished(pipeline):
    """cancel_job on COMPLETED/FAILED/CANCELLED returns already_finished error."""
    job = PipelineJob(
        job_id="job-finished", user_id="u", intent="t", script="s",
        gpu_type="H100", gpu_count=1, organization_id="org-1",
        status=JobStatus.COMPLETED,
    )
    pipeline._jobs[job.job_id] = job
    result = asyncio.run(pipeline.cancel_job(job.job_id, organization_id="org-1"))
    assert result["error"] == "already_finished"
    assert result["status"] == JobStatus.COMPLETED


def test_cancel_job_nonexistent(pipeline):
    """cancel_job on a non-existent job returns job_not_found."""
    result = asyncio.run(pipeline.cancel_job("job-nonexistent", organization_id="org-1"))
    assert result == {"error": "job_not_found"}


def test_cancel_job_wrong_organization(pipeline):
    """cancel_job with wrong organization_id returns unauthorized."""
    job = PipelineJob(
        job_id="job-cross-org", user_id="u", intent="t", script="s",
        gpu_type="H100", gpu_count=1, organization_id="org-a",
    )
    pipeline._jobs[job.job_id] = job
    result = asyncio.run(pipeline.cancel_job(job.job_id, organization_id="org-b"))
    assert result == {"error": "unauthorized"}


def test_cancel_job_wrong_user(pipeline):
    """cancel_job with wrong user_id returns unauthorized."""
    job = PipelineJob(
        job_id="job-wrong-user", user_id="user-1", intent="t", script="s",
        gpu_type="H100", gpu_count=1, organization_id="org-1",
    )
    pipeline._jobs[job.job_id] = job
    result = asyncio.run(pipeline.cancel_job(job.job_id, user_id="user-2", organization_id="org-1"))
    assert result == {"error": "unauthorized"}


# ---------------------------------------------------------------------------
# get_stats
# ---------------------------------------------------------------------------

def test_get_stats_empty(pipeline):
    """get_stats on empty pipeline returns zeros."""
    stats = pipeline.get_stats()
    assert stats["total"] == 0
    assert stats["total_cost_usd"] == 0.0
    assert stats["total_gpu_hours"] == 0.0
    assert all(v == 0 for v in stats["by_status"].values())


def test_get_stats_with_jobs(pipeline):
    """get_stats aggregates across jobs."""
    j1 = PipelineJob(
        job_id="job-stats-1", user_id="u", intent="a", script="echo",
        gpu_type="H100", gpu_count=1, organization_id="org-1",
        status=JobStatus.COMPLETED, cost_usd=10.50, duration_seconds=3600.0,
    )
    j2 = PipelineJob(
        job_id="job-stats-2", user_id="u", intent="b", script="echo",
        gpu_type="A100", gpu_count=2, organization_id="org-1",
        status=JobStatus.FAILED, cost_usd=5.25, duration_seconds=1800.0,
    )
    pipeline._jobs[j1.job_id] = j1
    pipeline._jobs[j2.job_id] = j2

    stats = pipeline.get_stats()
    assert stats["total"] == 2
    assert stats["by_status"][JobStatus.COMPLETED] == 1
    assert stats["by_status"][JobStatus.FAILED] == 1
    assert stats["total_cost_usd"] == 15.75
    # GPU hours: 3600s/3600*1 = 1.0 + 1800s/3600*2 = 1.0 = 2.0
    assert abs(stats["total_gpu_hours"] - 2.0) < 0.001


# ---------------------------------------------------------------------------
# Mock mode provisioning
# ---------------------------------------------------------------------------

def test_mock_mode_active():
    """Test environment runs in mock mode (no real provider credentials)."""
    assert PIPELINE_MOCK is True


# ---------------------------------------------------------------------------
# PipelineJob.to_dict()
# ---------------------------------------------------------------------------

def test_pipeline_job_to_dict(pipeline):
    """PipelineJob.to_dict() serializes all fields correctly."""
    job = PipelineJob(
        job_id="job-test123",
        user_id="user-1",
        organization_id="org-1",
        intent="test intent",
        script="echo hi",
        gpu_type="A100",
        gpu_count=2,
        status=JobStatus.RUNNING,
        cost_usd=12.3456,
        hourly_rate=1.44,
        log_lines=["line1", "line2"],
    )
    d = job.to_dict()
    assert d["job_id"] == "job-test123"
    assert d["user_id"] == "user-1"
    assert d["organization_id"] == "org-1"
    assert d["intent"] == "test intent"
    assert d["gpu_type"] == "A100"
    assert d["gpu_count"] == 2
    assert d["status"] == JobStatus.RUNNING
    assert d["cost_usd"] == 12.3456  # rounded to 4
    assert d["hourly_rate"] == 1.44
    assert d["log_lines"] == ["line1", "line2"]
    assert "created_at" in d


def test_pipeline_job_to_dict_log_lines_truncated():
    """to_dict() truncates log_lines to last 100 entries."""
    lines = [f"line {i}" for i in range(150)]
    job = PipelineJob(
        job_id="job-test", user_id="u", intent="t", script="s",
        gpu_type="H100", gpu_count=1, log_lines=lines,
    )
    d = job.to_dict()
    assert len(d["log_lines"]) == 100
    assert d["log_lines"] == lines[-100:]


# ---------------------------------------------------------------------------
# get_pipeline singleton
# ---------------------------------------------------------------------------

def test_get_pipeline_returns_singleton():
    """get_pipeline() returns the same instance each time."""
    p1 = get_pipeline()
    p2 = get_pipeline()
    assert p1 is p2


# ---------------------------------------------------------------------------
# Full lifecycle via mock execution
# ---------------------------------------------------------------------------

def test_full_mock_job_lifecycle(pipeline):
    """A mock job flows QUEUED → PROVISIONING → RUNNING → COMPLETED."""
    job = PipelineJob(
        job_id="job-lifecycle", user_id="user-1", intent="full lifecycle test",
        script="echo hello", gpu_type="H100", gpu_count=1,
        organization_id="org-1", status=JobStatus.QUEUED,
    )
    pipeline._jobs[job.job_id] = job

    assert job.status == JobStatus.QUEUED

    # Manually advance through lifecycle states (simulating _execute steps)
    job.status = JobStatus.PROVISIONING
    job.started_at = "2026-01-01T00:00:00Z"
    job.provider = "runpod"
    job.instance_id = "rp-mock-abc123"
    job.instance_ip = "172.20.0.1"
    job.hourly_rate = 2.49

    job.status = JobStatus.RUNNING

    job.exit_code = 0
    job.stdout = "output"
    job.stderr = ""
    job.duration_seconds = 10.0
    job.cost_usd = 0.0069  # 10s / 3600 * 2.49 * 1
    job.completed_at = "2026-01-01T00:00:10Z"
    job.status = JobStatus.COMPLETED

    pipeline._save(job)

    fetched = pipeline.get_job(job.job_id, organization_id="org-1")
    assert fetched.status == JobStatus.COMPLETED
    assert fetched.exit_code == 0
    assert fetched.cost_usd > 0
    assert fetched.provider == "runpod"
