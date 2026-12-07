"""014 metering ledger and wizard_sessions organization_id

Adds:
1. organization_id column + index on wizard_sessions (legacy rows default to '' unknown tenant).
2. Append-only, idempotent metering_ledger table for GPU compute, inference tokens,
   agent executions, storage, and API usage metering with unique per-org idempotency_key.

Revision ID: 014_metering_ledger_and_wizard_org
Revises: 013_job_idem_composite
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "014_metering_ledger_and_wizard_org"
down_revision: Union[str, None] = "013_job_idem_composite"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_table(name: str) -> bool:
    conn = op.get_context().connection
    return conn.dialect.has_table(conn, name)


def _has_column(table: str, column: str) -> bool:
    conn = op.get_context().connection
    insp = sa.inspect(conn)
    return any(c["name"] == column for c in insp.get_columns(table))


def _has_index(table: str, name: str) -> bool:
    conn = op.get_context().connection
    insp = sa.inspect(conn)
    return any(ix["name"] == name for ix in insp.get_indexes(table))


def upgrade() -> None:
    if _has_table("wizard_sessions") and not _has_column("wizard_sessions", "organization_id"):
        op.add_column(
            "wizard_sessions",
            sa.Column("organization_id", sa.Text(), nullable=False, server_default=""),
        )
        if not _has_index("wizard_sessions", "ix_wizard_sessions_org_id"):
            op.create_index(
                "ix_wizard_sessions_org_id", "wizard_sessions", ["organization_id"]
            )

    if not _has_table("metering_ledger"):
        op.create_table(
            "metering_ledger",
            sa.Column("id", sa.Text(), primary_key=True),
            sa.Column("organization_id", sa.Text(), nullable=False),
            sa.Column("user_id", sa.Text(), nullable=False, server_default=""),
            sa.Column("idempotency_key", sa.Text(), nullable=False),
            sa.Column("resource_type", sa.Text(), nullable=False),
            sa.Column("resource_id", sa.Text(), nullable=False, server_default=""),
            sa.Column("provider", sa.Text(), nullable=False, server_default=""),
            sa.Column("quantity", sa.Float(), nullable=False, server_default="0"),
            sa.Column("unit", sa.Text(), nullable=False, server_default="unit"),
            sa.Column("provider_cost_usd", sa.Float(), nullable=False, server_default="0"),
            sa.Column("customer_cost_usd", sa.Float(), nullable=False, server_default="0"),
            sa.Column("metadata", sa.Text(), nullable=True),
            sa.Column("created_at", sa.Text(), nullable=False),
        )
        op.create_index(
            "ix_metering_ledger_org_idem",
            "metering_ledger",
            ["organization_id", "idempotency_key"],
            unique=True,
        )
        op.create_index(
            "ix_metering_ledger_org_created",
            "metering_ledger",
            ["organization_id", "created_at"],
        )
        op.create_index(
            "ix_metering_ledger_resource",
            "metering_ledger",
            ["resource_type", "resource_id"],
        )


def downgrade() -> None:
    if _has_table("metering_ledger"):
        for idx in (
            "ix_metering_ledger_resource",
            "ix_metering_ledger_org_created",
            "ix_metering_ledger_org_idem",
        ):
            if _has_index("metering_ledger", idx):
                op.drop_index(idx, table_name="metering_ledger")
        op.drop_table("metering_ledger")

    if _has_table("wizard_sessions") and _has_column("wizard_sessions", "organization_id"):
        if _has_index("wizard_sessions", "ix_wizard_sessions_org_id"):
            op.drop_index("ix_wizard_sessions_org_id", table_name="wizard_sessions")
        op.drop_column("wizard_sessions", "organization_id")
