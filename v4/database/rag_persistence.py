"""
OrQuanta Phase 6 — RAG / Document Intelligence Persistence

Raw SQL persistence layer for documents and document chunks.
Follows the same psycopg2/SQLite pattern as workspace_persistence.py —
no new dependencies, no Alembic dependency. Tables are created idempotently.

Tables:
  rag_documents       — uploaded documents (metadata only, no content stored here)
  rag_document_chunks — chunked text content with tenant isolation
"""

from __future__ import annotations

import json
import logging
import os

from .dsn import libpq_dsn as _libpq_dsn
import sqlite3
from datetime import datetime, timezone
from typing import Any, Optional

logger = logging.getLogger("orquanta.database.rag_persistence")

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
        logger.info("RAGPersistence: PostgreSQL mode (DATABASE_URL detected)")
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
    CREATE TABLE IF NOT EXISTS rag_documents (
        id               TEXT PRIMARY KEY,
        organization_id  TEXT NOT NULL,
        user_id          TEXT NOT NULL,
        filename         TEXT NOT NULL,
        content_type     TEXT NOT NULL DEFAULT 'text/plain',
        size_bytes       INTEGER NOT NULL DEFAULT 0,
        chunk_count      INTEGER NOT NULL DEFAULT 0,
        status           TEXT NOT NULL DEFAULT 'ingested',
        created_at       TEXT NOT NULL,
        updated_at       TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS rag_document_chunks (
        id               TEXT PRIMARY KEY,
        document_id      TEXT NOT NULL,
        organization_id  TEXT NOT NULL,
        user_id          TEXT NOT NULL,
        chunk_index      INTEGER NOT NULL,
        content          TEXT NOT NULL,
        content_hash     TEXT NOT NULL,
        embedding_key    TEXT,
        created_at       TEXT NOT NULL
    )
    """,
]

_CREATE_INDEXES = [
    "CREATE INDEX IF NOT EXISTS ix_rag_documents_org ON rag_documents(organization_id)",
    "CREATE INDEX IF NOT EXISTS ix_rag_documents_user ON rag_documents(user_id)",
    "CREATE INDEX IF NOT EXISTS ix_rag_chunks_doc ON rag_document_chunks(document_id)",
    "CREATE INDEX IF NOT EXISTS ix_rag_chunks_org ON rag_document_chunks(organization_id)",
    "CREATE INDEX IF NOT EXISTS ix_rag_chunks_user ON rag_document_chunks(user_id)",
]


def ensure_tables() -> None:
    """Create RAG tables and indexes. Idempotent."""
    # PostgreSQL schema is owned by Alembic (migrations 001-007); runtime DDL
    # is a SQLite dev/test convenience only and must not create drifting tables.
    if _USE_PG:
        return
    try:
        conn = _get_db()
        if _USE_PG:
            cur = conn.cursor()
            for ddl in _DDL_STATEMENTS:
                cur.execute(ddl)
            for idx in _CREATE_INDEXES:
                cur.execute(idx)
            conn.commit()
            cur.close()
        else:
            for ddl in _DDL_STATEMENTS:
                conn.execute(ddl)
            for idx in _CREATE_INDEXES:
                conn.execute(idx)
            conn.commit()
        conn.close()
    except Exception as exc:
        logger.warning(f"[RAG] ensure_tables failed (non-fatal): {exc}")


# ---------------------------------------------------------------------------
# Document CRUD
# ---------------------------------------------------------------------------

def create_document(
    document_id: str,
    organization_id: str,
    user_id: str,
    filename: str,
    content_type: str,
    size_bytes: int,
    chunk_count: int,
) -> dict[str, Any]:
    """Insert a new document record."""
    now = datetime.now(timezone.utc).isoformat()
    ph = _ph()
    sql = f"""
        INSERT INTO rag_documents
            (id, organization_id, user_id, filename, content_type,
             size_bytes, chunk_count, status, created_at, updated_at)
        VALUES ({ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph})
    """
    params = (document_id, organization_id, user_id, filename, content_type,
              size_bytes, chunk_count, "ingested", now, now)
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
        logger.warning(f"[RAG] create_document DB error: {exc}")
        raise
    return {
        "id": document_id,
        "organization_id": organization_id,
        "user_id": user_id,
        "filename": filename,
        "content_type": content_type,
        "size_bytes": size_bytes,
        "chunk_count": chunk_count,
        "status": "ingested",
        "created_at": now,
        "updated_at": now,
    }


def list_documents(
    organization_id: str,
    user_id: Optional[str] = None,
) -> list[dict[str, Any]]:
    """List documents for an organization, optionally filtered by user."""
    ph = _ph()
    conditions = ["organization_id = " + ph]
    params: list[Any] = [organization_id]
    if user_id:
        conditions.append("user_id = " + ph)
        params.append(user_id)
    sql = f"SELECT * FROM rag_documents WHERE {' AND '.join(conditions)} ORDER BY created_at DESC"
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
        logger.warning(f"[RAG] list_documents DB error: {exc}")
        return []
    return rows


def get_document(document_id: str, organization_id: str) -> Optional[dict[str, Any]]:
    """Return a single document by ID, scoped to organization."""
    ph = _ph()
    sql = f"SELECT * FROM rag_documents WHERE id = {ph} AND organization_id = {ph}"
    try:
        conn = _get_db()
        if _USE_PG:
            cur = conn.cursor()
            cur.execute(sql, (document_id, organization_id))
            row = cur.fetchone()
            cur.close()
        else:
            row = conn.execute(sql, (document_id, organization_id)).fetchone()
        conn.close()
    except Exception as exc:
        logger.warning(f"[RAG] get_document DB error: {exc}")
        return None
    if not row:
        return None
    return dict(row)


def delete_document(document_id: str, organization_id: str) -> bool:
    """Delete a document and all its chunks, scoped to organization."""
    ph = _ph()
    try:
        conn = _get_db()
        if _USE_PG:
            cur = conn.cursor()
            cur.execute(f"DELETE FROM rag_document_chunks WHERE document_id = {ph} AND organization_id = {ph}", (document_id, organization_id))
            cur.execute(f"DELETE FROM rag_documents WHERE id = {ph} AND organization_id = {ph}", (document_id, organization_id))
            rowcount = cur.rowcount
            conn.commit()
            cur.close()
        else:
            cur = conn.execute(f"DELETE FROM rag_document_chunks WHERE document_id = {ph} AND organization_id = {ph}", (document_id, organization_id))
            cur = conn.execute(f"DELETE FROM rag_documents WHERE id = {ph} AND organization_id = {ph}", (document_id, organization_id))
            rowcount = cur.rowcount
            conn.commit()
        conn.close()
    except Exception as exc:
        logger.warning(f"[RAG] delete_document DB error: {exc}")
        return False
    return rowcount > 0


# ---------------------------------------------------------------------------
# Chunk CRUD
# ---------------------------------------------------------------------------

def add_chunk(
    chunk_id: str,
    document_id: str,
    organization_id: str,
    user_id: str,
    chunk_index: int,
    content: str,
    content_hash: str,
    embedding_key: Optional[str] = None,
) -> None:
    """Insert a single document chunk."""
    now = datetime.now(timezone.utc).isoformat()
    ph = _ph()
    sql = f"""
        INSERT INTO rag_document_chunks
            (id, document_id, organization_id, user_id, chunk_index,
             content, content_hash, embedding_key, created_at)
        VALUES ({ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph})
    """
    params = (chunk_id, document_id, organization_id, user_id, chunk_index,
              content, content_hash, embedding_key, now)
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
        logger.warning(f"[RAG] add_chunk DB error: {exc}")
        raise


def get_chunks_for_document(
    document_id: str,
    organization_id: str,
) -> list[dict[str, Any]]:
    """Return all chunks for a document, scoped to organization."""
    ph = _ph()
    sql = f"""
        SELECT * FROM rag_document_chunks
        WHERE document_id = {ph} AND organization_id = {ph}
        ORDER BY chunk_index
    """
    try:
        conn = _get_db()
        if _USE_PG:
            cur = conn.cursor()
            cur.execute(sql, (document_id, organization_id))
            rows = [dict(r) for r in cur.fetchall()]
            cur.close()
        else:
            rows = [dict(r) for r in conn.execute(sql, (document_id, organization_id)).fetchall()]
        conn.close()
    except Exception as exc:
        logger.warning(f"[RAG] get_chunks_for_document DB error: {exc}")
        return []
    return rows


def delete_chunks_for_document(document_id: str, organization_id: str) -> int:
    """Delete all chunks for a document. Returns count deleted."""
    ph = _ph()
    try:
        conn = _get_db()
        if _USE_PG:
            cur = conn.cursor()
            cur.execute(f"DELETE FROM rag_document_chunks WHERE document_id = {ph} AND organization_id = {ph}", (document_id, organization_id))
            rowcount = cur.rowcount
            conn.commit()
            cur.close()
        else:
            cur = conn.execute(f"DELETE FROM rag_document_chunks WHERE document_id = {ph} AND organization_id = {ph}", (document_id, organization_id))
            rowcount = cur.rowcount
            conn.commit()
        conn.close()
    except Exception as exc:
        logger.warning(f"[RAG] delete_chunks_for_document DB error: {exc}")
        return 0
    return rowcount


# ---------------------------------------------------------------------------
# Initialize on import
# ---------------------------------------------------------------------------

ensure_tables()
