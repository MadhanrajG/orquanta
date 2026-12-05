"""
OrQuanta Webhook Regression Tests
=================================

Tests the webhook management API endpoints:
- Create, list, update, enable, disable, delete
- SSRF protection on webhook URLs
- Cross-tenant isolation
- Signing secret returned only at creation
- Delivery logging
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from v4.tests.test_helpers import mock_redis_blacklist, patch_all_db_modules  # noqa: F401
from v4.api.main import app
from v4.api.middleware.auth import authenticate_user, create_access_token, register_user

pytestmark = pytest.mark.usefixtures("mock_redis_blacklist", "patch_all_db_modules")


def _auth_header(email: str = "wh-user@orquanta.test", password: str = "WhP@ssw0rd!") -> dict:
    try:
        register_user(email=email, password=password, name="W")
    except Exception:
        pass
    u = authenticate_user(email, password)
    org_id = u.get("organization_id")
    return {"Authorization": "Bearer " + create_access_token(u["id"], u["email"], "user", org_id)}


def _create_wh(client: TestClient, h: dict, url: str = "https://93.184.215.14/orquanta", secret: str | None = None) -> dict:
    payload: dict = {"url": url, "events": ["job_completed"]}
    if secret:
        payload["secret"] = secret
    r = client.post("/api/v1/webhooks", headers=h, json=payload)
    assert r.status_code == 201, (r.status_code, r.text)
    return r.json()


def test_create_webhook_returns_signing_secret_once():
    """Signing secret is returned at creation and not on subsequent reads."""
    with TestClient(app) as c:
        h = _auth_header()
        out = _create_wh(c, h, secret="my-secret-123")
        assert out["signing_secret"] == "my-secret-123", "Secret should be returned at creation"

        # List should NOT include signing_secret
        r = c.get("/api/v1/webhooks", headers=h)
        assert r.status_code == 200
        listed = r.json()
        found = next((w for w in listed if w["id"] == out["id"]), None)
        assert found is not None
        assert found.get("signing_secret") is None, "Secret must not be revealed on list"


def test_create_webhook_rejects_ssrf_targets():
    """Webhook URLs resolving to private/internal addresses are rejected."""
    with TestClient(app) as c:
        h = _auth_header()
        for url in ("http://127.0.0.1:8000/admin", "http://169.254.169.254/", "http://localhost/"):
            r = c.post("/api/v1/webhooks", headers=h, json={"url": url})
            assert r.status_code == 400, (url, r.status_code, r.text)


def test_list_webhooks_tenant_isolation():
    """User A cannot see User B's webhooks."""
    with TestClient(app) as c:
        h_a = _auth_header("wh-a@orquanta.test", "WhP@ssw0rd!")
        h_b = _auth_header("wh-b@orquanta.test", "WhP@ssw0rd!")

        _create_wh(c, h_a)
        _create_wh(c, h_b)

        r_a = c.get("/api/v1/webhooks", headers=h_a)
        assert r_a.status_code == 200
        assert len(r_a.json()) == 1, f"User A should see exactly 1 webhook, got {len(r_a.json())}"

        r_b = c.get("/api/v1/webhooks", headers=h_b)
        assert r_b.status_code == 200
        assert len(r_b.json()) == 1, f"User B should see exactly 1 webhook, got {len(r_b.json())}"


def test_update_webhook():
    """PATCH /api/v1/webhooks/{id} updates URL, events, description."""
    with TestClient(app) as c:
        h = _auth_header()
        out = _create_wh(c, h)

        r = c.patch(f"/api/v1/webhooks/{out['id']}", headers=h, json={
            "url": "https://93.184.215.14/updated",
            "events": ["job_failed", "cost_alert"],
            "description": "Updated webhook",
        })
        assert r.status_code == 200, (r.status_code, r.text)
        data = r.json()
        assert data["url"] == "https://93.184.215.14/updated"
        assert data["events"] == ["job_failed", "cost_alert"]
        assert data["description"] == "Updated webhook"


def test_update_webhook_rejects_ssrf():
    """PATCH webhook URL is also validated against SSRF."""
    with TestClient(app) as c:
        h = _auth_header()
        out = _create_wh(c, h)
        r = c.patch(f"/api/v1/webhooks/{out['id']}", headers=h, json={"url": "http://127.0.0.1:9999/"})
        assert r.status_code == 400, (r.status_code, r.text)


def test_enable_disable_webhook():
    """POST /enable and /disable toggle webhook active state."""
    with TestClient(app) as c:
        h = _auth_header()
        out = _create_wh(c, h)

        # Disable
        r = c.post(f"/api/v1/webhooks/{out['id']}/disable", headers=h)
        assert r.status_code == 204, (r.status_code, r.text)

        # List should show disabled
        r = c.get("/api/v1/webhooks", headers=h)
        listed = r.json()
        found = next((w for w in listed if w["id"] == out["id"]), None)
        assert found is not None and found["disabled"] is True

        # Enable
        r = c.post(f"/api/v1/webhooks/{out['id']}/enable", headers=h)
        assert r.status_code == 204, (r.status_code, r.text)

        r = c.get("/api/v1/webhooks", headers=h)
        listed = r.json()
        found = next((w for w in listed if w["id"] == out["id"]), None)
        assert found is not None and found["disabled"] is False


def test_delete_webhook():
    """DELETE /api/v1/webhooks/{id} removes the webhook."""
    with TestClient(app) as c:
        h = _auth_header()
        out = _create_wh(c, h)

        r = c.delete(f"/api/v1/webhooks/{out['id']}", headers=h)
        assert r.status_code == 204, (r.status_code, r.text)

        r = c.get("/api/v1/webhooks", headers=h)
        assert out["id"] not in [w["id"] for w in r.json()]


def test_delete_webhook_cross_org_denied():
    """User B cannot delete User A's webhook."""
    with TestClient(app) as c:
        h_a = _auth_header("wh-del-a@orquanta.test", "WhP@ssw0rd!")
        h_b = _auth_header("wh-del-b@orquanta.test", "WhP@ssw0rd!")

        out = _create_wh(c, h_a)
        r = c.delete(f"/api/v1/webhooks/{out['id']}", headers=h_b)
        assert r.status_code == 404, (r.status_code, r.text)


def test_test_webhook_endpoint():
    """POST /test fires a test event and returns result."""
    with TestClient(app) as c:
        h = _auth_header()
        out = _create_wh(c, h)

        r = c.post(f"/api/v1/webhooks/{out['id']}/test", headers=h)
        assert r.status_code == 200, (r.status_code, r.text)
        data = r.json()
        assert "success" in data
        assert "http_status" in data


def test_get_deliveries():
    """GET /deliveries returns delivery log."""
    with TestClient(app) as c:
        h = _auth_header()
        out = _create_wh(c, h)

        r = c.get(f"/api/v1/webhooks/{out['id']}/deliveries", headers=h)
        assert r.status_code == 200, (r.status_code, r.text)
        assert isinstance(r.json(), list)


def test_cross_org_access_denied():
    """User B cannot access User A's webhook endpoints."""
    with TestClient(app) as c:
        h_a = _auth_header("wh-x-a@orquanta.test", "WhP@ssw0rd!")
        h_b = _auth_header("wh-x-b@orquanta.test", "WhP@ssw0rd!")

        out = _create_wh(c, h_a)

        # Update cross-org
        r = c.patch(f"/api/v1/webhooks/{out['id']}", headers=h_b, json={"url": "https://evil.example.com/"})
        assert r.status_code == 404, (r.status_code, r.text)

        # Disable cross-org
        r = c.post(f"/api/v1/webhooks/{out['id']}/disable", headers=h_b)
        assert r.status_code == 404, (r.status_code, r.text)

        # Test cross-org
        r = c.post(f"/api/v1/webhooks/{out['id']}/test", headers=h_b)
        assert r.status_code == 404, (r.status_code, r.text)

        # Deliveries cross-org
        r = c.get(f"/api/v1/webhooks/{out['id']}/deliveries", headers=h_b)
        assert r.status_code == 404, (r.status_code, r.text)
