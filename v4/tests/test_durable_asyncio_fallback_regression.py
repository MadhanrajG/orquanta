"""Regression: durable job asyncio fallback must run to completion.

Root cause (fixed): the fallback previously used ``asyncio.create_task`` on the
request-scoped loop. When the HTTP response returned, the loop was torn down and
the job task was cancelled, so ``Pipeline._execute`` mapped CancelledError to
CANCELLED and the job was left CANCELLED with only a ``job_created`` event.

The fallback now runs the canonical ``execute_gpu_job`` task in a detached
daemon thread, so the full lifecycle (provisioning_started -> job_running ->
job_completed) and billing are persisted regardless of the request lifecycle.

These tests fail on the old code and pass on the fix.
"""
import time
import uuid

import pytest
from fastapi.testclient import TestClient

from v4.tests.test_helpers import mock_redis_blacklist, patch_all_db_modules  # noqa: F401

pytestmark = pytest.mark.usefixtures("mock_redis_blacklist", "patch_all_db_modules")


@pytest.fixture(scope="module")
def client():
    from v4.api.main import app

    with TestClient(app) as c:
        yield c


@pytest.fixture(scope="module")
def auth_headers(client):
    email = f"fallback-{uuid.uuid4().hex[:8]}@orquanta-test.ai"
    password = "Fallback_Secure_Pass_123!"
    r = client.post("/auth/register", json={"email": email, "password": password, "name": "Fallback"})
    assert r.status_code == 201, r.text
    r = client.post("/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def _submit_durable(client, headers):
    return client.post(
        "/api/v1/jobs/durable",
        headers={**headers, "X-Request-ID": f"fallback-{uuid.uuid4().hex[:8]}"},
        json={
            "intent": "Asyncio fallback regression CPU job",
            "gpu_type": "CPU",
            "gpu_count": 1,
            "provider": "local",
            "script": "print('FALLBACK_REGRESSION_OK')",
            "max_cost_usd": 0.0,
            "max_runtime_minutes": 5,
        },
    )


def _poll_terminal(client, headers, job_id, attempts=30, delay=0.5):
    last = None
    for _ in range(attempts):
        r = client.get(f"/api/v1/jobs/{job_id}/status", headers=headers)
        if r.status_code == 200:
            last = r.json()
            if str(last.get("status")) in ("completed", "failed", "cancelled"):
                return last
        time.sleep(delay)
    return last


def test_asyncio_fallback_job_completes_not_cancelled(client, auth_headers):
    r = _submit_durable(client, auth_headers)
    assert r.status_code == 201, r.text
    body = r.json()
    job_id = body["id"]
    assert str(body.get("dispatch_via", "")).startswith("asyncio"), body

    final = _poll_terminal(client, auth_headers, job_id)
    assert final is not None, "job status never became readable"
    assert final["status"] == "completed", f"expected completed, got {final}"


def test_asyncio_fallback_persists_completion_event(client, auth_headers):
    r = _submit_durable(client, auth_headers)
    assert r.status_code == 201, r.text
    job_id = r.json()["id"]
    _poll_terminal(client, auth_headers, job_id)

    ev = client.get(f"/api/v1/jobs/{job_id}/events", headers=auth_headers)
    assert ev.status_code == 200, ev.text
    types = {e.get("event_type") for e in ev.json().get("events", [])}
    assert "job_created" in types, types
    assert "job_completed" in types, f"missing job_completed event: {types}"