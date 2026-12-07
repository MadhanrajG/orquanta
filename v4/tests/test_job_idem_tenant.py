"""Job idempotency is tenant-scoped (no cross-org job return / key collision)."""
from __future__ import annotations

import uuid

from v4.execution import job_db


def _create(org, idem):
    return job_db.create_job(
        intent="train", gpu_type="H100", gpu_count=1,
        user_id=f"u-{uuid.uuid4().hex[:6]}", organization_id=org,
        idempotency_key=idem,
    )


def test_same_key_different_orgs_create_separate_jobs():
    key = f"idem-{uuid.uuid4().hex[:8]}"
    a = _create("orgA", key)
    b = _create("orgB", key)
    assert a["id"] != b["id"], "cross-org key collision must not return the same job"
    assert a["organization_id"] == "orgA"
    assert b["organization_id"] == "orgB"


def test_same_org_same_key_is_idempotent():
    key = f"idem-{uuid.uuid4().hex[:8]}"
    a1 = _create("orgA", key)
    a2 = _create("orgA", key)
    assert a1["id"] == a2["id"], "same tenant + key must be idempotent"


def test_get_job_scoped_by_org():
    key = f"idem-{uuid.uuid4().hex[:8]}"
    a = _create("orgA", key)
    assert job_db.get_job(a["id"], organization_id="orgA") is not None
    assert job_db.get_job(a["id"], organization_id="orgB") is None