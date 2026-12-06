"""011 support tickets table

Persists customer support tickets submitted from the Help Center
(v4/api/routers/support.py) in PostgreSQL / SQLite.

Revision ID: 011_support_tickets
Revises: 010_billing_notebooks
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "011_support_tickets"
down_revision: Union[str, None] = "010_billing_notebooks"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_table(name: str) -> bool:
    return op.get_context().connection.dialect.has_table(op.get_context().connection, name)


def upgrade() -> None:
    if not _has_table("support_tickets"):
        op.create_table(
            "support_tickets",
            sa.Column("ticket_id", sa.Text(), nullable=False),
            sa.Column("user_id", sa.Text(), nullable=False),
            sa.Column("email", sa.Text(), nullable=False),
            sa.Column("subject", sa.Text(), nullable=False),
            sa.Column("message", sa.Text(), nullable=False),
            sa.Column("priority", sa.Text(), nullable=False, server_default="normal"),
            sa.Column("status", sa.Text(), nullable=False, server_default="open"),
            sa.Column("idempotency_key", sa.Text(), nullable=True),
            sa.Column("created_at", sa.Text(), nullable=False),
            sa.Column("updated_at", sa.Text(), nullable=False),
            sa.PrimaryKeyConstraint("ticket_id"),
        )
        op.create_index("ix_support_tickets_user_id", "support_tickets", ["user_id"])
        op.create_index("ix_support_tickets_idempotency", "support_tickets", ["idempotency_key"], unique=True)


def downgrade() -> None:
    if _has_table("support_tickets"):
        op.drop_table("support_tickets")