"""Cross-tenant job isolation: events + durable cancel enforce organization scope."""
from __future__ import annotations

import uuid

from v4.execution import job_db
from v4.execution.durable_pipeline import cancel_durable_job


def _create(org):
    return job_db.create_job(
        intent="train", gpu_type="H100", gpu_count=1,
        user_id=f"u-{uuid.uuid4().hex[:6]}", organization_id=org,
        idempotency_key=f"idem-{uuid.uuid4().hex[:8]}",
    )


def test_events_scoped_by_org():
    job = _create("orgA")
    assert job_db.get_job_events(job["id"], organization_id="orgA") is not None
    # Wrong tenant sees no events (fail-closed, empty list — not an error leak).
    assert job_db.get_job_events(job["id"], organization_id="orgB") == []
    # Missing org is fail-closed too.
    assert job_db.get_job_events(job["id"], organization_id=None) == []


def test_cancel_rejects_cross_tenant():
    job = _create("orgA")
    res = cancel_durable_job(job["id"], user_id="someone", organization_id="orgB")
    assert res.get("error") == "unauthorized"
    # Job remains queued (not cancelled by the other tenant).
    assert job_db.get_job(job["id"], organization_id="orgA")["status"] == "queued"


def test_cancel_same_tenant_succeeds():
    job = _create("orgA")
    res = cancel_durable_job(job["id"], user_id="owner", organization_id="orgA")
    assert res.get("status") == "cancelled"
    assert job_db.get_job(job["id"], organization_id="orgA")["status"] == "cancelled"