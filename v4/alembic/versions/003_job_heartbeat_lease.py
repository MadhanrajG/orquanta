"""003_job_heartbeat_lease

Revision ID: 003_job_heartbeat_lease
Revises: 002_job_db_columns
Create Date: 2026-11-23 16:00:00.000000

Idempotent migration: skips columns that already exist.
Adds last_heartbeat and worker_lease_expiry columns to the jobs table
for reliable stuck-job detection based on worker lease expiry rather
than job creation time alone.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = '003_job_heartbeat_lease'
down_revision: Union[str, None] = '002_job_db_columns'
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


def upgrade() -> None:
    conn = op.get_context().connection

    if not _table_exists(conn, "jobs"):
        return

    heartbeat_cols = [
        ("last_heartbeat", sa.DateTime(timezone=True), None, True),
        ("worker_lease_expiry", sa.DateTime(timezone=True), None, True),
    ]
    for col_name, col_type, server_default, nullable in heartbeat_cols:
        if not _column_exists(conn, "jobs", col_name):
            op.add_column(
                "jobs",
                sa.Column(col_name, col_type, nullable=nullable, server_default=server_default),
            )

    # Index on worker_lease_expiry for fast stuck-job queries
    try:
        op.create_index("ix_jobs_worker_lease_expiry", "jobs", ["worker_lease_expiry"])
    except Exception:
        pass


def downgrade() -> None:
    conn = op.get_context().connection

    if not _table_exists(conn, "jobs"):
        return

    try:
        op.drop_index("ix_jobs_worker_lease_expiry", table_name="jobs")
    except Exception:
        pass

    for col_name in ["worker_lease_expiry", "last_heartbeat"]:
        if _column_exists(conn, "jobs", col_name):
            op.drop_column("jobs", col_name)
