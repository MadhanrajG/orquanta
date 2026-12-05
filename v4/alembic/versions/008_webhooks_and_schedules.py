"""008 durable webhooks and recurring schedules tables

Replaces in-memory dictionaries in v4/api/routers/webhooks.py and
v4/api/routers/schedules.py with durable PostgreSQL / SQLite storage so
webhook registrations, inbound tokens, delivery logs, cron schedules and
run histories survive API restarts and multi-worker deployments.

Revision ID: 008_webhooks_and_schedules
Revises: 007_workspace_inference_tables
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "008_webhooks_and_schedules"
down_revision: Union[str, None] = "007_workspace_inference_tables"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_table(name: str) -> bool:
    return op.get_context().connection.dialect.has_table(op.get_context().connection, name)


def upgrade() -> None:
    if not _has_table("webhooks"):
        op.create_table(
            "webhooks",
            sa.Column("id", sa.Text(), nullable=False),
            sa.Column("user_id", sa.Text(), nullable=False),
            sa.Column("organization_id", sa.Text(), nullable=True),
            sa.Column("url", sa.Text(), nullable=False),
            sa.Column("events", sa.Text(), nullable=False),
            sa.Column("description", sa.Text(), nullable=False, server_default=""),
            sa.Column("secret", sa.Text(), nullable=False),
            sa.Column("inbound_token", sa.Text(), nullable=False),
            sa.Column("disabled", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("created_at", sa.Text(), nullable=False),
            sa.Column("last_delivery", sa.Text(), nullable=True),
            sa.Column("delivery_count", sa.Integer(), nullable=False, server_default="0"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("inbound_token"),
        )
        op.create_index("ix_webhooks_user_id", "webhooks", ["user_id"])
        op.create_index("ix_webhooks_organization_id", "webhooks", ["organization_id"])
        op.create_index("ix_webhooks_inbound_token", "webhooks", ["inbound_token"])

    if not _has_table("webhook_deliveries"):
        op.create_table(
            "webhook_deliveries",
            sa.Column("id", sa.Text(), nullable=False),
            sa.Column("webhook_id", sa.Text(), nullable=False),
            sa.Column("event", sa.Text(), nullable=False),
            sa.Column("url", sa.Text(), nullable=False),
            sa.Column("attempted_at", sa.Text(), nullable=False),
            sa.Column("status", sa.Text(), nullable=False),
            sa.Column("http_status", sa.Integer(), nullable=True),
            sa.Column("response", sa.Text(), nullable=True),
            sa.Column("delivery_key", sa.Text(), nullable=True),
            sa.ForeignKeyConstraint(["webhook_id"], ["webhooks.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_webhook_deliveries_webhook_id", "webhook_deliveries", ["webhook_id"])

    if not _has_table("schedules"):
        op.create_table(
            "schedules",
            sa.Column("id", sa.Text(), nullable=False),
            sa.Column("user_id", sa.Text(), nullable=False),
            sa.Column("organization_id", sa.Text(), nullable=True),
            sa.Column("goal", sa.Text(), nullable=False),
            sa.Column("cron_expr", sa.Text(), nullable=False),
            sa.Column("budget_usd", sa.Float(), nullable=False, server_default="50.0"),
            sa.Column("gpu_type", sa.Text(), nullable=False, server_default="A100"),
            sa.Column("provider", sa.Text(), nullable=True),
            sa.Column("description", sa.Text(), nullable=False, server_default=""),
            sa.Column("enabled", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("notify_channels", sa.Text(), nullable=False, server_default='["email","in_app"]'),
            sa.Column("created_at", sa.Text(), nullable=False),
            sa.Column("next_run", sa.Text(), nullable=True),
            sa.Column("last_run", sa.Text(), nullable=True),
            sa.Column("run_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("last_status", sa.Text(), nullable=True),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_schedules_user_id", "schedules", ["user_id"])
        op.create_index("ix_schedules_organization_id", "schedules", ["organization_id"])

    if not _has_table("schedule_runs"):
        op.create_table(
            "schedule_runs",
            sa.Column("run_id", sa.Text(), nullable=False),
            sa.Column("schedule_id", sa.Text(), nullable=False),
            sa.Column("job_id", sa.Text(), nullable=False),
            sa.Column("goal_id", sa.Text(), nullable=True),
            sa.Column("fired_at", sa.Text(), nullable=False),
            sa.Column("goal", sa.Text(), nullable=False),
            sa.Column("status", sa.Text(), nullable=False),
            sa.ForeignKeyConstraint(["schedule_id"], ["schedules.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("run_id"),
        )
        op.create_index("ix_schedule_runs_schedule_id", "schedule_runs", ["schedule_id"])


def downgrade() -> None:
    if _has_table("schedule_runs"):
        op.drop_table("schedule_runs")
    if _has_table("schedules"):
        op.drop_table("schedules")
    if _has_table("webhook_deliveries"):
        op.drop_table("webhook_deliveries")
    if _has_table("webhooks"):
        op.drop_table("webhooks")
