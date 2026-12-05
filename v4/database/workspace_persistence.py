"""
OrQuanta Phase 1 — AI Studio Workspace Persistence

Raw SQL persistence layer for Projects, Conversations, Messages, and UsageRecords.
Follows the same psycopg2/SQLite pattern as v4/api/middleware/auth.py and
v4/database/persistence.py — no new dependencies, no Alembic dependency.

Tables are created idempotently via CREATE TABLE IF NOT EXISTS. Existing
tables and data are never modified or dropped.
"""

from __future__ import annotations

import json
import logging
import os

from .dsn import libpq_dsn as _libpq_dsn
import sqlite3
from datetime import datetime, timezone
from typing import Any

logger = logging.getLogger("orquanta.database.workspace_persistence")

_DATABASE_URL = os.getenv("DATABASE_URL", "")
_USE_PG = _DATABASE_URL.startswith((
    "postgresql://",
    "postgres://",
    "postgresql+asyncpg://",
    "postgresql+psycopg2://",
    "postgresql+psycopg://",
))

if _USE_PG:
    try:
        import psycopg2
        import psycopg2.extras
        logger.info("WorkspacePersistence: PostgreSQL mode (DATABASE_URL detected)")
    except ImportError as exc:
        raise RuntimeError(
            "DATABASE_URL is configured for PostgreSQL but psycopg2-binary "
            "is not installed. Refusing to start to avoid silent SQLite fallback."
        ) from exc

_DB_FILE = os.getenv("ORQUANTA_SQLITE_PATH", "./orquanta_local.db")


def _ph() -> str:
    return "%s" if _USE_PG else "?"


def _get_db():
    if _USE_PG:
        conn = psycopg2.connect(
            _libpq_dsn(_DATABASE_URL),
            cursor_factory=psycopg2.extras.RealDictCursor,
            connect_timeout=10,
        )
        conn.autocommit = False
        return conn
    conn = sqlite3.connect(_DB_FILE)
    conn.row_factory = sqlite3.Row
    return conn


# ---------------------------------------------------------------------------
# Table DDL (idempotent — CREATE TABLE IF NOT EXISTS)
# ---------------------------------------------------------------------------

_DDL_STATEMENTS = [
    """
    CREATE TABLE IF NOT EXISTS projects (
        id            TEXT PRIMARY KEY,
        organization_id TEXT NOT NULL,
        user_id       TEXT NOT NULL,
        name          TEXT NOT NULL,
        description   TEXT,
        is_active     INTEGER NOT NULL DEFAULT 1,
        created_at    TEXT NOT NULL,
        updated_at    TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS conversations (
        id             TEXT PRIMARY KEY,
        project_id     TEXT NOT NULL,
        user_id        TEXT NOT NULL,
        organization_id TEXT NOT NULL,
        title          TEXT NOT NULL DEFAULT 'New Conversation',
        created_at     TEXT NOT NULL,
        updated_at     TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS messages (
        id             TEXT PRIMARY KEY,
        conversation_id TEXT NOT NULL,
        user_id        TEXT NOT NULL,
        role           TEXT NOT NULL,
        content        TEXT NOT NULL,
        model          TEXT,
        provider       TEXT,
        input_tokens   INTEGER,
        output_tokens  INTEGER,
        total_tokens   INTEGER,
        cost_usd       REAL DEFAULT 0,
        created_at     TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS usage_records (
        id              TEXT PRIMARY KEY,
        user_id         TEXT NOT NULL,
        organization_id TEXT NOT NULL,
        project_id      TEXT,
        conversation_id TEXT,
        provider        TEXT NOT NULL,
        model           TEXT NOT NULL,
        input_tokens    INTEGER DEFAULT 0,
        output_tokens   INTEGER DEFAULT 0,
        total_tokens    INTEGER DEFAULT 0,
        cost_usd        REAL DEFAULT 0,
        duration_ms     INTEGER,
        status          TEXT DEFAULT 'success',
        created_at      TEXT NOT NULL
    )
    """,
]

_INDEX_STATEMENTS = [
    "CREATE INDEX IF NOT EXISTS ix_projects_org_user ON projects(organization_id, user_id)",
    "CREATE INDEX IF NOT EXISTS ix_projects_user ON projects(user_id)",
    "CREATE INDEX IF NOT EXISTS ix_conversations_project ON conversations(project_id)",
    "CREATE INDEX IF NOT EXISTS ix_conversations_user ON conversations(user_id)",
    "CREATE INDEX IF NOT EXISTS ix_conversations_org ON conversations(organization_id)",
    "CREATE INDEX IF NOT EXISTS ix_messages_conversation ON messages(conversation_id)",
    "CREATE INDEX IF NOT EXISTS ix_messages_user ON messages(user_id)",
    "CREATE INDEX IF NOT EXISTS ix_usage_user_created ON usage_records(user_id, created_at)",
    "CREATE INDEX IF NOT EXISTS ix_usage_org_created ON usage_records(organization_id, created_at)",
    "CREATE INDEX IF NOT EXISTS ix_usage_project_created ON usage_records(project_id, created_at)",
]


def ensure_workspace_tables() -> None:
    """Create Phase 1 workspace tables if they do not exist.

    Idempotent: existing tables and data are never modified or dropped.
    Never raises — errors are logged only.
    """
    # PostgreSQL schema is owned by Alembic (migrations 001-007); runtime DDL
    # is a SQLite dev/test convenience only and must not create drifting tables.
    if _USE_PG:
        return
    try:
        conn = _get_db()
        try:
            for ddl in _DDL_STATEMENTS:
                if _USE_PG:
                    cur = conn.cursor()
                    cur.execute(ddl)
                    cur.close()
                else:
                    conn.execute(ddl)
            for idx in _INDEX_STATEMENTS:
                if _USE_PG:
                    cur = conn.cursor()
                    cur.execute(idx)
                    cur.close()
                else:
                    conn.execute(idx)
            conn.commit()
        finally:
            conn.close()
        logger.info("[WorkspacePersistence] Tables ensured.")
    except Exception as exc:
        logger.warning(f"[WorkspacePersistence] ensure_workspace_tables failed: {exc}")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _generate_id() -> str:
    import uuid
    return str(uuid.uuid4())


# ---------------------------------------------------------------------------
# Projects
# ---------------------------------------------------------------------------

def create_project(
    organization_id: str,
    user_id: str,
    name: str,
    description: str | None = None,
) -> dict[str, Any]:
    """Create a new project. Returns the project dict."""
    project_id = _generate_id()
    now = _now_iso()
    ph = _ph()
    sql = (
        f"INSERT INTO projects (id, organization_id, user_id, name, description, is_active, created_at, updated_at) "
        f"VALUES ({ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph})"
    )
    params = (project_id, organization_id, user_id, name, description, 1, now, now)
    try:
        conn = _get_db()
        if _USE_PG:
            cur = conn.cursor()
            cur.execute(sql, params)
            conn.commit()
            cur.close()
        else:
            conn.execute(sql, params)
            conn.commit()
        conn.close()
    except Exception as exc:
        logger.warning(f"[WorkspacePersistence] create_project failed: {exc}")
        raise
    return {
        "id": project_id,
        "organization_id": organization_id,
        "user_id": user_id,
        "name": name,
        "description": description,
        "is_active": True,
        "created_at": now,
        "updated_at": now,
    }


def list_projects(user_id: str, organization_id: str | None = None) -> list[dict[str, Any]]:
    """List projects for a user, optionally scoped to an organization."""
    ph = _ph()
    if organization_id:
        sql = (
            f"SELECT * FROM projects WHERE user_id = {ph} AND organization_id = {ph} AND is_active = 1 "
            f"ORDER BY updated_at DESC"
        )
        params = (user_id, organization_id)
    else:
        sql = f"SELECT * FROM projects WHERE user_id = {ph} AND is_active = 1 ORDER BY updated_at DESC"
        params = (user_id,)
    try:
        conn = _get_db()
        if _USE_PG:
            cur = conn.cursor()
            cur.execute(sql, params)
            rows = [dict(r) for r in cur.fetchall()]
            cur.close()
        else:
            rows = [dict(r) for r in conn.execute(sql, params).fetchall()]
        conn.close()
    except Exception as exc:
        logger.warning(f"[WorkspacePersistence] list_projects failed: {exc}")
        return []
    return rows


def get_project(
    project_id: str,
    user_id: str,
    organization_id: str | None = None,
) -> dict[str, Any] | None:
    """Get a project by ID, enforcing user and organization ownership."""
    ph = _ph()
    conditions = [f"id = {ph}", f"user_id = {ph}", "is_active = 1"]
    params: list[Any] = [project_id, user_id]
    if organization_id:
        conditions.append(f"organization_id = {ph}")
        params.append(organization_id)
    sql = f"SELECT * FROM projects WHERE {' AND '.join(conditions)}"
    try:
        conn = _get_db()
        if _USE_PG:
            cur = conn.cursor()
            cur.execute(sql, tuple(params))
            row = cur.fetchone()
            cur.close()
        else:
            row = conn.execute(sql, tuple(params)).fetchone()
        conn.close()
    except Exception as exc:
        logger.warning(f"[WorkspacePersistence] get_project failed: {exc}")
        return None
    return dict(row) if row else None


def rename_project(
    project_id: str,
    user_id: str,
    name: str,
    organization_id: str | None = None,
) -> bool:
    """Rename a project, enforcing user and organization ownership."""
    ph = _ph()
    now = _now_iso()
    conditions = [f"id = {ph}", f"user_id = {ph}", "is_active = 1"]
    params: list[Any] = [name, now, project_id, user_id]
    if organization_id:
        conditions.append(f"organization_id = {ph}")
        params.append(organization_id)
    sql = f"UPDATE projects SET name = {ph}, updated_at = {ph} WHERE {' AND '.join(conditions)}"
    try:
        conn = _get_db()
        if _USE_PG:
            cur = conn.cursor()
            cur.execute(sql, tuple(params))
            affected = cur.rowcount
            conn.commit()
            cur.close()
        else:
            cur = conn.execute(sql, tuple(params))
            affected = cur.rowcount
            conn.commit()
        conn.close()
    except Exception as exc:
        logger.warning(f"[WorkspacePersistence] rename_project failed: {exc}")
        return False
    return affected > 0


def delete_project(
    project_id: str,
    user_id: str,
    organization_id: str | None = None,
) -> bool:
    """Soft-delete a project (set is_active = 0), enforcing user and organization ownership."""
    ph = _ph()
    now = _now_iso()
    conditions = [f"id = {ph}", f"user_id = {ph}"]
    params: list[Any] = [now, project_id, user_id]
    if organization_id:
        conditions.append(f"organization_id = {ph}")
        params.append(organization_id)
    sql = f"UPDATE projects SET is_active = 0, updated_at = {ph} WHERE {' AND '.join(conditions)}"
    try:
        conn = _get_db()
        if _USE_PG:
            cur = conn.cursor()
            cur.execute(sql, tuple(params))
            affected = cur.rowcount
            conn.commit()
            cur.close()
        else:
            cur = conn.execute(sql, tuple(params))
            affected = cur.rowcount
            conn.commit()
        conn.close()
    except Exception as exc:
        logger.warning(f"[WorkspacePersistence] delete_project failed: {exc}")
        return False
    return affected > 0


# ---------------------------------------------------------------------------
# Conversations
# ---------------------------------------------------------------------------

def create_conversation(
    project_id: str,
    user_id: str,
    organization_id: str,
    title: str = "New Conversation",
) -> dict[str, Any]:
    """Create a new conversation within a project."""
    conversation_id = _generate_id()
    now = _now_iso()
    ph = _ph()
    sql = (
        f"INSERT INTO conversations (id, project_id, user_id, organization_id, title, created_at, updated_at) "
        f"VALUES ({ph},{ph},{ph},{ph},{ph},{ph},{ph})"
    )
    params = (conversation_id, project_id, user_id, organization_id, title, now, now)
    try:
        conn = _get_db()
        if _USE_PG:
            cur = conn.cursor()
            cur.execute(sql, params)
            conn.commit()
            cur.close()
        else:
            conn.execute(sql, params)
            conn.commit()
        conn.close()
    except Exception as exc:
        logger.warning(f"[WorkspacePersistence] create_conversation failed: {exc}")
        raise
    return {
        "id": conversation_id,
        "project_id": project_id,
        "user_id": user_id,
        "organization_id": organization_id,
        "title": title,
        "created_at": now,
        "updated_at": now,
    }


def list_conversations(project_id: str, user_id: str) -> list[dict[str, Any]]:
    """List conversations for a project, enforcing project/user ownership."""
    ph = _ph()
    sql = (
        f"SELECT * FROM conversations WHERE project_id = {ph} AND user_id = {ph} "
        f"ORDER BY updated_at DESC"
    )
    try:
        conn = _get_db()
        if _USE_PG:
            cur = conn.cursor()
            cur.execute(sql, (project_id, user_id))
            rows = [dict(r) for r in cur.fetchall()]
            cur.close()
        else:
            rows = [dict(r) for r in conn.execute(sql, (project_id, user_id)).fetchall()]
        conn.close()
    except Exception as exc:
        logger.warning(f"[WorkspacePersistence] list_conversations failed: {exc}")
        return []
    return rows


def get_conversation(
    conversation_id: str,
    user_id: str,
    organization_id: str | None = None,
) -> dict[str, Any] | None:
    """Get a conversation by ID, enforcing user and organization ownership."""
    ph = _ph()
    conditions = [f"id = {ph}", f"user_id = {ph}"]
    params: list[Any] = [conversation_id, user_id]
    if organization_id:
        conditions.append(f"organization_id = {ph}")
        params.append(organization_id)
    sql = f"SELECT * FROM conversations WHERE {' AND '.join(conditions)}"
    try:
        conn = _get_db()
        if _USE_PG:
            cur = conn.cursor()
            cur.execute(sql, tuple(params))
            row = cur.fetchone()
            cur.close()
        else:
            row = conn.execute(sql, tuple(params)).fetchone()
        conn.close()
    except Exception as exc:
        logger.warning(f"[WorkspacePersistence] get_conversation failed: {exc}")
        return None
    return dict(row) if row else None


def update_conversation_title(
    conversation_id: str,
    user_id: str,
    title: str,
    organization_id: str | None = None,
) -> bool:
    """Update conversation title, enforcing user and organization ownership."""
    ph = _ph()
    now = _now_iso()
    conditions = [f"id = {ph}", f"user_id = {ph}"]
    params: list[Any] = [title, now, conversation_id, user_id]
    if organization_id:
        conditions.append(f"organization_id = {ph}")
        params.append(organization_id)
    sql = f"UPDATE conversations SET title = {ph}, updated_at = {ph} WHERE {' AND '.join(conditions)}"
    try:
        conn = _get_db()
        if _USE_PG:
            cur = conn.cursor()
            cur.execute(sql, tuple(params))
            affected = cur.rowcount
            conn.commit()
            cur.close()
        else:
            cur = conn.execute(sql, tuple(params))
            affected = cur.rowcount
            conn.commit()
        conn.close()
    except Exception as exc:
        logger.warning(f"[WorkspacePersistence] update_conversation_title failed: {exc}")
        return False
    return affected > 0


def delete_conversation(
    conversation_id: str,
    user_id: str,
    organization_id: str | None = None,
) -> bool:
    """Delete a conversation and its messages, enforcing user and organization ownership."""
    ph = _ph()
    conditions = [f"id = {ph}", f"user_id = {ph}"]
    params: list[Any] = [conversation_id, user_id]
    if organization_id:
        conditions.append(f"organization_id = {ph}")
        params.append(organization_id)
    try:
        conn = _get_db()
        if _USE_PG:
            cur = conn.cursor()
            cur.execute(f"DELETE FROM messages WHERE conversation_id = {ph}", (conversation_id,))
            cur.execute(
                f"DELETE FROM conversations WHERE {' AND '.join(conditions)}",
                tuple(params),
            )
            affected = cur.rowcount
            conn.commit()
            cur.close()
        else:
            conn.execute(f"DELETE FROM messages WHERE conversation_id = {ph}", (conversation_id,))
            cur = conn.execute(
                f"DELETE FROM conversations WHERE {' AND '.join(conditions)}",
                tuple(params),
            )
            affected = cur.rowcount
            conn.commit()
        conn.close()
    except Exception as exc:
        logger.warning(f"[WorkspacePersistence] delete_conversation failed: {exc}")
        return False
    return affected > 0


# ---------------------------------------------------------------------------
# Messages
# ---------------------------------------------------------------------------

def create_message(
    conversation_id: str,
    user_id: str,
    role: str,
    content: str,
    model: str | None = None,
    provider: str | None = None,
    input_tokens: int | None = None,
    output_tokens: int | None = None,
    total_tokens: int | None = None,
    cost_usd: float = 0.0,
) -> dict[str, Any]:
    """Create a new message in a conversation."""
    message_id = _generate_id()
    now = _now_iso()
    ph = _ph()
    sql = (
        f"INSERT INTO messages (id, conversation_id, user_id, role, content, model, provider, "
        f"input_tokens, output_tokens, total_tokens, cost_usd, created_at) "
        f"VALUES ({ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph})"
    )
    params = (
        message_id, conversation_id, user_id, role, content, model, provider,
        input_tokens, output_tokens, total_tokens, cost_usd, now,
    )
    try:
        conn = _get_db()
        if _USE_PG:
            cur = conn.cursor()
            cur.execute(sql, params)
            conn.commit()
            cur.close()
        else:
            conn.execute(sql, params)
            conn.commit()
        conn.close()
    except Exception as exc:
        logger.warning(f"[WorkspacePersistence] create_message failed: {exc}")
        raise
    return {
        "id": message_id,
        "conversation_id": conversation_id,
        "user_id": user_id,
        "role": role,
        "content": content,
        "model": model,
        "provider": provider,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "total_tokens": total_tokens,
        "cost_usd": cost_usd,
        "created_at": now,
    }


def list_messages(conversation_id: str, user_id: str) -> list[dict[str, Any]]:
    """List messages for a conversation, ordered by creation time."""
    ph = _ph()
    sql = (
        f"SELECT * FROM messages WHERE conversation_id = {ph} AND user_id = {ph} "
        f"ORDER BY created_at ASC"
    )
    try:
        conn = _get_db()
        if _USE_PG:
            cur = conn.cursor()
            cur.execute(sql, (conversation_id, user_id))
            rows = [dict(r) for r in cur.fetchall()]
            cur.close()
        else:
            rows = [dict(r) for r in conn.execute(sql, (conversation_id, user_id)).fetchall()]
        conn.close()
    except Exception as exc:
        logger.warning(f"[WorkspacePersistence] list_messages failed: {exc}")
        return []
    return rows


# ---------------------------------------------------------------------------
# Usage Records
# ---------------------------------------------------------------------------

def create_usage_record(
    user_id: str,
    organization_id: str,
    provider: str,
    model: str,
    input_tokens: int = 0,
    output_tokens: int = 0,
    total_tokens: int = 0,
    cost_usd: float = 0.0,
    duration_ms: int | None = None,
    status: str = "success",
    project_id: str | None = None,
    conversation_id: str | None = None,
) -> dict[str, Any]:
    """Create a usage record."""
    usage_id = _generate_id()
    now = _now_iso()
    ph = _ph()
    sql = (
        f"INSERT INTO usage_records (id, user_id, organization_id, project_id, conversation_id, "
        f"provider, model, input_tokens, output_tokens, total_tokens, cost_usd, duration_ms, status, created_at) "
        f"VALUES ({ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph})"
    )
    params = (
        usage_id, user_id, organization_id, project_id, conversation_id,
        provider, model, input_tokens, output_tokens, total_tokens, cost_usd,
        duration_ms, status, now,
    )
    try:
        conn = _get_db()
        if _USE_PG:
            cur = conn.cursor()
            cur.execute(sql, params)
            conn.commit()
            cur.close()
        else:
            conn.execute(sql, params)
            conn.commit()
        conn.close()
    except Exception as exc:
        logger.warning(f"[WorkspacePersistence] create_usage_record failed: {exc}")
        raise
    return {
        "id": usage_id,
        "user_id": user_id,
        "organization_id": organization_id,
        "project_id": project_id,
        "conversation_id": conversation_id,
        "provider": provider,
        "model": model,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "total_tokens": total_tokens,
        "cost_usd": cost_usd,
        "duration_ms": duration_ms,
        "status": status,
        "created_at": now,
    }


def list_usage_records(
    user_id: str,
    organization_id: str | None = None,
    project_id: str | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    """List usage records for a user, optionally scoped."""
    ph = _ph()
    conditions = [f"user_id = {ph}"]
    params: list[Any] = [user_id]
    if organization_id:
        conditions.append(f"organization_id = {ph}")
        params.append(organization_id)
    if project_id:
        conditions.append(f"project_id = {ph}")
        params.append(project_id)
    sql = (
        f"SELECT * FROM usage_records WHERE {' AND '.join(conditions)} "
        f"ORDER BY created_at DESC LIMIT {ph}"
    )
    params.append(limit)
    try:
        conn = _get_db()
        if _USE_PG:
            cur = conn.cursor()
            cur.execute(sql, tuple(params))
            rows = [dict(r) for r in cur.fetchall()]
            cur.close()
        else:
            rows = [dict(r) for r in conn.execute(sql, tuple(params)).fetchall()]
        conn.close()
    except Exception as exc:
        logger.warning(f"[WorkspacePersistence] list_usage_records failed: {exc}")
        return []
    return rows


def get_usage_summary(user_id: str, organization_id: str | None = None) -> dict[str, Any]:
    """Get aggregated usage summary for a user."""
    ph = _ph()
    conditions = [f"user_id = {ph}"]
    params: list[Any] = [user_id]
    if organization_id:
        conditions.append(f"organization_id = {ph}")
        params.append(organization_id)
    sql = (
        f"SELECT COUNT(*) as record_count, "
        f"COALESCE(SUM(input_tokens), 0) as total_input_tokens, "
        f"COALESCE(SUM(output_tokens), 0) as total_output_tokens, "
        f"COALESCE(SUM(total_tokens), 0) as total_tokens, "
        f"COALESCE(SUM(cost_usd), 0) as total_cost_usd "
        f"FROM usage_records WHERE {' AND '.join(conditions)}"
    )
    try:
        conn = _get_db()
        if _USE_PG:
            cur = conn.cursor()
            cur.execute(sql, tuple(params))
            row = cur.fetchone()
            cur.close()
        else:
            row = conn.execute(sql, tuple(params)).fetchone()
        conn.close()
    except Exception as exc:
        logger.warning(f"[WorkspacePersistence] get_usage_summary failed: {exc}")
        return {
            "record_count": 0, "total_input_tokens": 0, "total_output_tokens": 0,
            "total_tokens": 0, "total_cost_usd": 0.0,
        }
    return dict(row) if row else {
        "record_count": 0, "total_input_tokens": 0, "total_output_tokens": 0,
        "total_tokens": 0, "total_cost_usd": 0.0,
    }
