"""002_job_db_columns

Revision ID: 002_job_db_columns
Revises: 60e61bb5066b
Create Date: 2026-11-23 15:30:00.000000

Idempotent migration: skips columns/tables that already exist.
Safe to re-run against databases that were partially migrated outside Alembic.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = '002_job_db_columns'
down_revision: Union[str, None] = '60e61bb5066b'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _table_exists(conn, table_name: str) -> bool:
    dialect = conn.dialect.name
    if dialect == "sqlite":
        row = conn.execute(
            sa.text("SELECT name FROM sqlite_master WHERE type='table' AND name=:t"),
            {"t": table_name},
        ).fetchone()
        return row is not None
    # postgresql
    row = conn.execute(
        sa.text("SELECT to_regclass(:t)"), {"t": table_name}
    ).fetchone()
    return row[0] is not None


def _column_exists(conn, table_name: str, column_name: str) -> bool:
    dialect = conn.dialect.name
    if dialect == "sqlite":
        rows = conn.execute(
            sa.text(f"PRAGMA table_info({table_name})")
        ).fetchall()
        return any(r[1] == column_name for r in rows)
    # postgresql
    row = conn.execute(
        sa.text(
            """SELECT column_name FROM information_schema.columns
               WHERE table_name = :t AND column_name = :c"""
        ),
        {"t": table_name, "c": column_name},
    ).fetchone()
    return row is not None


def _index_exists(conn, index_name: str) -> bool:
    dialect = conn.dialect.name
    if dialect == "sqlite":
        row = conn.execute(
            sa.text("SELECT name FROM sqlite_master WHERE type='index' AND name=:i"),
            {"i": index_name},
        ).fetchone()
        return row is not None
    row = conn.execute(
        sa.text("SELECT indexname FROM pg_indexes WHERE indexname = :i"),
        {"i": index_name},
    ).fetchone()
    return row is not None


def upgrade() -> None:
    conn = op.get_context().connection

    # --- job_events table ---
    if not _table_exists(conn, "job_events"):
        op.create_table(
            "job_events",
            sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
            sa.Column("job_id", sa.UUID(as_uuid=False), nullable=False),
            sa.Column("event_type", sa.String(length=100), nullable=False),
            sa.Column("status", sa.String(length=50), nullable=True),
            sa.Column("message", sa.Text(), nullable=True),
            sa.Column("payload", sa.JSON(), nullable=False),
            sa.Column("agent", sa.String(length=100), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["job_id"], ["jobs.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_job_events_job_id", "job_events", ["job_id"])
        op.create_index("ix_job_events_created_at", "job_events", ["created_at"])

    # --- outbox_events table ---
    if not _table_exists(conn, "outbox_events"):
        op.create_table(
            "outbox_events",
            sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
            sa.Column("aggregate_type", sa.String(length=100), nullable=False),
            sa.Column("aggregate_id", sa.String(length=255), nullable=False),
            sa.Column("event_type", sa.String(length=100), nullable=False),
            sa.Column("payload", sa.JSON(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("published", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_outbox_events_published", "outbox_events", ["published", "id"])

    # --- Missing jobs columns referenced by job_db.py ---
    jobs_cols = [
        ("retry_count", sa.Integer(), "0", False),
        ("celery_task_id", sa.String(length=255), None, True),
        ("provider_job_id", sa.String(length=255), None, True),
        ("idempotency_key", sa.String(length=255), None, True),
        ("job_metadata", sa.JSON(), None, True),
        ("failure_reason", sa.Text(), None, True),
        ("region", sa.String(length=100), None, True),
        ("hourly_rate_usd", sa.Numeric(precision=10, scale=6), None, True),
        ("gpu_peak_util_pct", sa.Numeric(precision=5, scale=2), None, True),
        ("gpu_peak_mem_gb", sa.Numeric(precision=8, scale=2), None, True),
        ("script", sa.Text(), None, True),
    ]
    for col_name, col_type, server_default, nullable in jobs_cols:
        if not _column_exists(conn, "jobs", col_name):
            op.add_column(
                "jobs",
                sa.Column(col_name, col_type, nullable=nullable, server_default=server_default),
            )

    # --- Indexes on jobs ---
    if not _index_exists(conn, "ix_jobs_idempotency_key"):
        op.create_index("ix_jobs_idempotency_key", "jobs", ["idempotency_key"], unique=True)
    if not _index_exists(conn, "ix_jobs_celery_task_id"):
        op.create_index("ix_jobs_celery_task_id", "jobs", ["celery_task_id"])
    if not _index_exists(conn, "ix_jobs_provider_job_id"):
        op.create_index("ix_jobs_provider_job_id", "jobs", ["provider_job_id"])


def downgrade() -> None:
    conn = op.get_context().connection

    if _index_exists(conn, "ix_jobs_provider_job_id"):
        op.drop_index("ix_jobs_provider_job_id", table_name="jobs")
    if _index_exists(conn, "ix_jobs_celery_task_id"):
        op.drop_index("ix_jobs_celery_task_id", table_name="jobs")
    if _index_exists(conn, "ix_jobs_idempotency_key"):
        op.drop_index("ix_jobs_idempotency_key", table_name="jobs")

    jobs_cols = [
        "script", "gpu_peak_mem_gb", "gpu_peak_util_pct", "hourly_rate_usd",
        "region", "failure_reason", "job_metadata", "idempotency_key",
        "provider_job_id", "celery_task_id", "retry_count",
    ]
    for col_name in jobs_cols:
        if _column_exists(conn, "jobs", col_name):
            op.drop_column("jobs", col_name)

    if _table_exists(conn, "outbox_events"):
        op.drop_index("ix_outbox_events_published", table_name="outbox_events")
        op.drop_table("outbox_events")
    if _table_exists(conn, "job_events"):
        op.drop_index("ix_job_events_created_at", table_name="job_events")
        op.drop_index("ix_job_events_job_id", table_name="job_events")
        op.drop_table("job_events")
