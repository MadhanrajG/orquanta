"""
OrQuanta Phase 1.7 — Workstream B: Database Reliability Tests

Verifies existing SQLite persistence behavior without modifying production code.
Covers:
- Project CRUD persistence
- Conversation CRUD persistence
- Message CRUD persistence
- Usage record persistence
- Tenant isolation at the persistence layer
- Soft delete behaviour
- Workspace table initialization (ensure_workspace_tables)

Uses the existing conftest fixtures (SQLite test DB, Alembic-migrated).
"""
from __future__ import annotations

import uuid
import pytest
from unittest.mock import MagicMock
from fastapi.testclient import TestClient

from v4.api.main import app
from v4.database.workspace_persistence import (
    ensure_workspace_tables,
    create_project, list_projects, get_project, rename_project, delete_project,
    create_conversation, list_conversations, get_conversation,
    create_message, list_messages,
    create_usage_record, list_usage_records, get_usage_summary,
)


# ---------------------------------------------------------------------------
# Redis blacklist mocking for tests
#
# Production auth remains fail-closed: when Redis is unavailable, tokens
# carrying a jti are rejected with 401.  In the test environment there is no
# live Redis, so we inject a fake blacklist client that always reports
# "not revoked".  This keeps the production code path intact while allowing
# authenticated request tests to run.
# ---------------------------------------------------------------------------

from v4.tests.test_helpers import mock_redis_blacklist, patch_all_db_modules  # noqa: F401

pytestmark = pytest.mark.usefixtures("mock_redis_blacklist", "patch_all_db_modules")


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


# ---------------------------------------------------------------------------
# 1. Workspace table initialization
# ---------------------------------------------------------------------------

def test_ensure_workspace_tables_creates_all_tables():
    """ensure_workspace_tables() must create projects, conversations, messages, usage_records."""
    ensure_workspace_tables()
    # Verify each table is queryable
    from v4.database.workspace_persistence import _get_db, _ph, _USE_PG
    conn = _get_db()
    ph = _ph()
    try:
        for table in ("projects", "conversations", "messages", "usage_records"):
            if _USE_PG:
                cur = conn.cursor()
                cur.execute(f"SELECT COUNT(*) FROM {table}")
                count = cur.fetchone()[0]
                cur.close()
            else:
                cur = conn.execute(f"SELECT COUNT(*) FROM {table}")
                count = cur.fetchone()[0]
            assert count >= 0, f"Table {table} should be queryable"
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 2. Project CRUD persistence
# ---------------------------------------------------------------------------

def test_project_crud_persistence():
    """Create, read, update, delete a project — all persisted."""
    org_id = f"org-{uuid.uuid4().hex[:8]}"
    user_id = f"user-{uuid.uuid4().hex[:8]}"

    # Create
    project = create_project(organization_id=org_id, user_id=user_id, name="Test Project")
    assert project["id"]
    assert project["name"] == "Test Project"
    assert project["organization_id"] == org_id
    assert project["user_id"] == user_id
    assert project["is_active"] is True

    # Read
    fetched = get_project(project_id=project["id"], user_id=user_id)
    assert fetched is not None
    assert fetched["name"] == "Test Project"

    # List
    projects = list_projects(user_id=user_id, organization_id=org_id)
    assert len(projects) >= 1
    assert any(p["id"] == project["id"] for p in projects)

    # Update
    renamed = rename_project(project_id=project["id"], user_id=user_id, name="Renamed Project")
    assert renamed is True
    fetched = get_project(project_id=project["id"], user_id=user_id)
    assert fetched["name"] == "Renamed Project"

    # Delete (soft)
    deleted = delete_project(project_id=project["id"], user_id=user_id)
    assert deleted is True
    fetched = get_project(project_id=project["id"], user_id=user_id)
    assert fetched is None  # Soft-deleted (is_active = 0)


def test_project_ownership_enforced():
    """User B cannot access User A's project."""
    org_id = f"org-{uuid.uuid4().hex[:8]}"
    user_a = f"user-a-{uuid.uuid4().hex[:8]}"
    user_b = f"user-b-{uuid.uuid4().hex[:8]}"

    project = create_project(organization_id=org_id, user_id=user_a, name="Project A")
    # User B tries to read
    fetched = get_project(project_id=project["id"], user_id=user_b)
    assert fetched is None


# ---------------------------------------------------------------------------
# 3. Conversation CRUD persistence
# ---------------------------------------------------------------------------

def test_conversation_crud_persistence():
    """Create, read, list, update, delete a conversation."""
    org_id = f"org-{uuid.uuid4().hex[:8]}"
    user_id = f"user-{uuid.uuid4().hex[:8]}"
    project = create_project(organization_id=org_id, user_id=user_id, name="Project for Conv")

    # Create
    conv = create_conversation(
        project_id=project["id"],
        user_id=user_id,
        organization_id=org_id,
        title="My Conversation",
    )
    assert conv["id"]
    assert conv["title"] == "My Conversation"
    assert conv["project_id"] == project["id"]

    # Read
    fetched = get_conversation(conversation_id=conv["id"], user_id=user_id)
    assert fetched is not None
    assert fetched["title"] == "My Conversation"

    # List
    convs = list_conversations(project_id=project["id"], user_id=user_id)
    assert len(convs) >= 1
    assert any(c["id"] == conv["id"] for c in convs)

    # Update title
    updated = get_conversation(conversation_id=conv["id"], user_id=user_id)
    # Use the update function directly
    from v4.database.workspace_persistence import update_conversation_title
    success = update_conversation_title(conversation_id=conv["id"], user_id=user_id, title="Updated Title")
    assert success is True
    fetched = get_conversation(conversation_id=conv["id"], user_id=user_id)
    assert fetched["title"] == "Updated Title"

    # Delete
    deleted = get_conversation(conversation_id=conv["id"], user_id=user_id)
    from v4.database.workspace_persistence import delete_conversation
    success = delete_conversation(conversation_id=conv["id"], user_id=user_id)
    assert success is True
    fetched = get_conversation(conversation_id=conv["id"], user_id=user_id)
    assert fetched is None


# ---------------------------------------------------------------------------
# 4. Message CRUD persistence
# ---------------------------------------------------------------------------

def test_message_crud_persistence():
    """Create and list messages in a conversation."""
    org_id = f"org-{uuid.uuid4().hex[:8]}"
    user_id = f"user-{uuid.uuid4().hex[:8]}"
    project = create_project(organization_id=org_id, user_id=user_id, name="Project for Msg")
    conv = create_conversation(
        project_id=project["id"],
        user_id=user_id,
        organization_id=org_id,
        title="Msg Conversation",
    )

    # Create user message
    msg1 = create_message(
        conversation_id=conv["id"],
        user_id=user_id,
        role="user",
        content="Hello, AI!",
        model="llama-3.1-8b-groq",
        provider="mock",
        input_tokens=10,
        output_tokens=0,
        total_tokens=10,
        cost_usd=0.0,
    )
    assert msg1["id"]
    assert msg1["content"] == "Hello, AI!"

    # Create assistant message
    msg2 = create_message(
        conversation_id=conv["id"],
        user_id=user_id,
        role="assistant",
        content="Hello! How can I help?",
        model="llama-3.1-8b-groq",
        provider="mock",
        input_tokens=0,
        output_tokens=15,
        total_tokens=15,
        cost_usd=0.001,
    )
    assert msg2["id"]
    assert msg2["content"] == "Hello! How can I help?"

    # List messages
    messages = list_messages(conversation_id=conv["id"], user_id=user_id)
    assert len(messages) == 2
    assert messages[0]["role"] == "user"
    assert messages[1]["role"] == "assistant"

    # Message ownership enforced
    other_user = f"user-other-{uuid.uuid4().hex[:8]}"
    messages_other = list_messages(conversation_id=conv["id"], user_id=other_user)
    assert len(messages_other) == 0


# ---------------------------------------------------------------------------
# 5. Usage record persistence
# ---------------------------------------------------------------------------

def test_usage_record_persistence():
    """Create and list usage records; verify summary aggregation."""
    org_id = f"org-{uuid.uuid4().hex[:8]}"
    user_id = f"user-{uuid.uuid4().hex[:8]}"

    record1 = create_usage_record(
        user_id=user_id,
        organization_id=org_id,
        provider="groq",
        model="llama-3.1-8b-groq",
        input_tokens=100,
        output_tokens=50,
        total_tokens=150,
        cost_usd=0.0075,
        duration_ms=500,
        status="success",
    )
    assert record1["id"]
    assert record1["cost_usd"] == 0.0075

    record2 = create_usage_record(
        user_id=user_id,
        organization_id=org_id,
        provider="groq",
        model="llama-3.1-8b-groq",
        input_tokens=200,
        output_tokens=100,
        total_tokens=300,
        cost_usd=0.015,
        duration_ms=800,
        status="success",
    )
    assert record2["id"]

    # List
    records = list_usage_records(user_id=user_id, organization_id=org_id)
    assert len(records) >= 2

    # Summary
    summary = get_usage_summary(user_id=user_id, organization_id=org_id)
    assert summary["record_count"] >= 2
    assert summary["total_input_tokens"] >= 300
    assert summary["total_output_tokens"] >= 150
    assert summary["total_tokens"] >= 450
    assert summary["total_cost_usd"] >= 0.0225

    # Tenant isolation: different org sees no records
    records_other = list_usage_records(user_id=user_id, organization_id="org-other")
    assert len(records_other) == 0


# ---------------------------------------------------------------------------
# 6. API-level persistence via HTTP
# ---------------------------------------------------------------------------

def test_api_project_persistence(client):
    """Projects created via API persist and are retrievable."""
    # Register user via API
    email = f"db-{uuid.uuid4().hex[:8]}@orquanta.test"
    from v4.api.middleware.auth import register_user, authenticate_user, create_access_token
    register_user(email=email, password="DbP@ssw0rd!", name="DB User")
    user = authenticate_user(email, "DbP@ssw0rd!")
    token = create_access_token(user["id"], user["email"], user.get("role", "user"), user.get("organization_id"))
    headers = {"Authorization": f"Bearer {token}"}

    # Create project via API
    resp = client.post("/api/v1/projects", headers=headers, json={"name": "API Project"})
    assert resp.status_code == 201
    project_id = resp.json()["id"]

    # List via API
    resp = client.get("/api/v1/projects", headers=headers)
    assert resp.status_code == 200
    projects = resp.json()
    assert any(p["id"] == project_id for p in projects)

    # Get via API
    resp = client.get(f"/api/v1/projects/{project_id}", headers=headers)
    assert resp.status_code == 200
    assert resp.json()["name"] == "API Project"

    # Delete via API
    resp = client.delete(f"/api/v1/projects/{project_id}", headers=headers)
    assert resp.status_code == 204

    # Verify deleted
    resp = client.get(f"/api/v1/projects/{project_id}", headers=headers)
    assert resp.status_code == 404

