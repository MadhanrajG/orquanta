"""004_job_lease_generation

Revision ID: 004_job_lease_generation
Revises: 003_job_heartbeat_lease
Create Date: 2026-11-24 00:00:00.000000

Idempotent migration: skips column if it already exists.
Adds lease_generation column to the jobs table for fencing-token based
worker ownership protection. Each successful queued -> provisioning
transition increments the generation, preventing stale workers from
renewing leases or overwriting results.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = '004_job_lease_generation'
down_revision: Union[str, None] = '003_job_heartbeat_lease'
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

    if not _column_exists(conn, "jobs", "lease_generation"):
        op.add_column(
            "jobs",
            sa.Column("lease_generation", sa.Integer(), nullable=False, server_default="0"),
        )

    try:
        op.create_index("ix_jobs_lease_generation", "jobs", ["lease_generation"])
    except Exception:
        pass


def downgrade() -> None:
    conn = op.get_context().connection

    if not _table_exists(conn, "jobs"):
        return

    try:
        op.drop_index("ix_jobs_lease_generation", table_name="jobs")
    except Exception:
        pass

    if _column_exists(conn, "jobs", "lease_generation"):
        op.drop_column("jobs", "lease_generation")
