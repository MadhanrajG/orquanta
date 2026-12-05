"""009 durable deployment wizard sessions table

Persists multi-step Deployment Wizard sessions (v4/api/routers/deployment_wizard.py)
in PostgreSQL / SQLite so sessions survive API restarts and multi-worker routing.

Revision ID: 009_wizard_sessions
Revises: 008_webhooks_and_schedules
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "009_wizard_sessions"
down_revision: Union[str, None] = "008_webhooks_and_schedules"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_table(name: str) -> bool:
    return op.get_context().connection.dialect.has_table(op.get_context().connection, name)


def upgrade() -> None:
    if not _has_table("wizard_sessions"):
        op.create_table(
            "wizard_sessions",
            sa.Column("session_id", sa.Text(), nullable=False),
            sa.Column("user_id", sa.Text(), nullable=False),
            sa.Column("step", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("status", sa.Text(), nullable=False, server_default="active"),
            sa.Column("model_id", sa.Text(), nullable=True),
            sa.Column("engine", sa.Text(), nullable=True),
            sa.Column("quantisation", sa.Text(), nullable=True),
            sa.Column("gpu_model", sa.Text(), nullable=True),
            sa.Column("gpu_count", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("provider", sa.Text(), nullable=True),
            sa.Column("region", sa.Text(), nullable=True),
            sa.Column("compatibility_result", sa.Text(), nullable=True),
            sa.Column("cost_estimate_usd", sa.Float(), nullable=True),
            sa.Column("governance_decision", sa.Text(), nullable=True),
            sa.Column("deployment_id", sa.Text(), nullable=True),
            sa.Column("created_at", sa.Text(), nullable=False),
            sa.Column("expires_at", sa.Text(), nullable=False),
            sa.Column("updated_at", sa.Text(), nullable=False),
            sa.PrimaryKeyConstraint("session_id"),
        )
        op.create_index("ix_wizard_sessions_user_id", "wizard_sessions", ["user_id"])


def downgrade() -> None:
    if _has_table("wizard_sessions"):
        op.drop_table("wizard_sessions")
