"""
Real-PostgreSQL coverage for BYOK, RAG and workspace persistence + migration 007.

Runs against POSTGRES_TEST_URL in a disposable database created per module
(the existing PostgreSQL suite's database is untouched). Skips locally when
PostgreSQL is unreachable; with ORQUANTA_REQUIRE_INTEGRATION=1 (CI) an
unreachable server is a failure.
"""
from __future__ import annotations

import json
import os
import uuid

import pytest

from v4.tests.test_helpers import alembic_config, integration_required, redact_url

POSTGRES_TEST_URL = os.getenv(
    "POSTGRES_TEST_URL", "postgresql://orquanta:orquanta-dev-change-me@localhost:5432/orquanta_test"
)
_BASE = POSTGRES_TEST_URL.replace("postgresql+psycopg2://", "postgresql://").replace("postgresql+asyncpg://", "postgresql://")

try:
    import psycopg2
    import psycopg2.extras

    psycopg2.connect(_BASE, connect_timeout=2).close()
    PG_UP = True
except Exception:
    PG_UP = False

pytestmark = pytest.mark.skipif(
    not PG_UP and not integration_required(),
    reason=f"PostgreSQL not available at {redact_url(POSTGRES_TEST_URL)}",
)


@pytest.fixture(scope="module")
def pg_url():
    from alembic import command

    name = "orq_byok_" + uuid.uuid4().hex[:10]
    admin = psycopg2.connect(_BASE)
    admin.autocommit = True
    admin.cursor().execute(f'CREATE DATABASE "{name}"')
    url = _BASE.rsplit("/", 1)[0] + "/" + name
    try:
        cfg = alembic_config(url)
        command.upgrade(cfg, "head")
        yield url
    finally:
        admin.cursor().execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
        admin.close()


@pytest.fixture
def pg_modules(pg_url, monkeypatch):
    from v4.database import rag_persistence, workspace_persistence
    from v4.inference import byok_encryption, byok_manager

    for mod in (byok_manager, rag_persistence, workspace_persistence):
        monkeypatch.setattr(mod, "_USE_PG", True)
        monkeypatch.setattr(mod, "_DATABASE_URL", pg_url)
        monkeypatch.setattr(mod, "psycopg2", psycopg2, raising=False)
    from cryptography.fernet import Fernet
    monkeypatch.setenv("ORQUANTA_ENCRYPTION_KEY", Fernet.generate_key().decode())
    monkeypatch.setattr(byok_encryption, "_encryption", None)
    monkeypatch.setattr(byok_encryption, "_encryption_error", None)
    return pg_url


def _query(url, sql, params=()):
    conn = psycopg2.connect(url, cursor_factory=psycopg2.extras.RealDictCursor)
    try:
        cur = conn.cursor()
        cur.execute(sql, params)
        rows = cur.fetchall() if cur.description else []
        conn.commit()
        return rows
    finally:
        conn.close()


def _org(url):
    org = str(uuid.uuid4())
    _query(url, "INSERT INTO organizations (id, name, slug, plan, is_active, created_at, updated_at) "
                "VALUES (%s, %s, %s, 'free', true, now(), now())", (org, "Org", "org-" + org[:8]))
    return org


def _user(url, org=None):
    user = str(uuid.uuid4())
    _query(url, "INSERT INTO users (id, organization_id, email, hashed_password, role, is_active, created_at, updated_at) "
                "VALUES (%s, %s, %s, 'x', 'user', true, now(), now())",
           (user, org, "user-" + user[:8] + "@example.com"))
    return user


def test_migration_chain_reaches_single_head_and_is_idempotent(pg_url):
    from alembic import command
    from alembic.script import ScriptDirectory

    cfg = alembic_config(pg_url)
    head = ScriptDirectory.from_config(cfg).get_heads()
    assert len(head) == 1
    assert _query(pg_url, "SELECT version_num FROM alembic_version")[0]["version_num"] == head[0]
    command.upgrade(cfg, "head")                       # repeat: no-op, no drift
    command.downgrade(cfg, "006_rag_documents")        # 007 is reversible
    command.upgrade(cfg, "head")
    tables = {r["tablename"] for r in _query(pg_url, "SELECT tablename FROM pg_tables WHERE schemaname='public'")}
    assert {"projects", "conversations", "messages", "usage_records", "deployments",
            "virtual_api_keys", "provider_credentials", "rag_documents", "rag_document_chunks"} <= tables
    col = _query(pg_url, "SELECT data_type FROM information_schema.columns "
                         "WHERE table_name='provider_credentials' AND column_name='is_active'")
    assert col[0]["data_type"] == "boolean"


def test_byok_lifecycle_on_postgresql_booleans(pg_modules):
    from v4.inference.byok_manager import BYOKCredentialManager

    url = pg_modules
    org = _org(url)
    user = _user(url, org)
    m = BYOKCredentialManager()
    cred = m.add_credential(org, user, "groq", "prod", "gsk_secret_value_123")
    assert [c["id"] for c in m.list_credentials(org, user_id=user, provider_id="groq", strict=True)] == [cred["id"]]
    assert m.get_decrypted_credential(cred["id"], org) == "gsk_secret_value_123"
    assert m.list_credentials(str(uuid.uuid4()), strict=True) == []          # other org sees nothing
    assert m.revoke_credential(cred["id"], org, user)
    assert m.list_credentials(org, user_id=user, strict=True) == []
    assert m.get_decrypted_credential(cred["id"], org) is None
    stored = _query(url, "SELECT encrypted_credential, is_active FROM provider_credentials WHERE id=%s", (cred["id"],))[0]
    assert stored["is_active"] is False and "gsk_secret_value_123" not in stored["encrypted_credential"]
    audit = _query(url, "SELECT action, payload FROM audit_log WHERE organization_id=%s ORDER BY created_at", (org,))
    assert [a["action"] for a in audit] == ["byok_credential_added", "byok_credential_revoked"]
    assert "gsk_secret_value_123" not in json.dumps([a["payload"] for a in audit], default=str)


def test_rag_persistence_scoped_delete_on_postgresql(pg_modules):
    from v4.database import rag_persistence as rp

    url = pg_modules
    org_a = str(uuid.uuid4())
    org_b = _org(url)
    user = _user(url, org_b)
    doc = str(uuid.uuid4())
    rp.create_document(document_id=doc, organization_id=org_b, user_id=user, filename="b.txt",
                       content_type="text/plain", size_bytes=10, chunk_count=1)
    rp.add_chunk(chunk_id=str(uuid.uuid4()), document_id=doc, organization_id=org_b, user_id=user,
                 chunk_index=0, content="secret", content_hash="h", embedding_key=None)
    assert not rp.delete_document(doc, org_a)
    assert len(rp.get_chunks_for_document(doc, org_b)) == 1
    assert rp.delete_document(doc, org_b)
    assert _query(url, "SELECT count(*) AS n FROM rag_document_chunks WHERE document_id=%s", (doc,))[0]["n"] == 0


def test_workspace_tables_from_migration_work_on_postgresql(pg_modules):
    from v4.database import workspace_persistence as wp

    url = pg_modules
    org = _org(url)
    user = _user(url, org)
    p = wp.create_project(organization_id=org, user_id=user, name="P")
    assert [x["id"] for x in wp.list_projects(user, organization_id=org)] == [p["id"]]
    wp.create_usage_record(user_id=user, organization_id=org, provider="groq", model="m",
                           input_tokens=1, output_tokens=2, total_tokens=3, cost_usd=0.01,
                           duration_ms=5, status="success")
