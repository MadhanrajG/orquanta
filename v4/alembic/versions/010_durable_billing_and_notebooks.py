"""010 durable billing subscriptions, stripe webhooks, and free-tier notebooks

Persists Stripe subscription state (with monotonic event timestamp ordering)
and processed webhook event IDs alongside tenant/user-scoped free-tier
notebooks in PostgreSQL / SQLite.

Revision ID: 010_durable_billing_and_notebooks
Revises: 009_wizard_sessions
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "010_durable_billing_and_notebooks"
down_revision: Union[str, None] = "009_wizard_sessions"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_table(name: str) -> bool:
    return op.get_context().connection.dialect.has_table(op.get_context().connection, name)


def upgrade() -> None:
    if not _has_table("billing_subscriptions"):
        op.create_table(
            "billing_subscriptions",
            sa.Column("org_id", sa.Text(), nullable=False),
            sa.Column("stripe_customer_id", sa.Text(), nullable=False),
            sa.Column("stripe_subscription_id", sa.Text(), nullable=True),
            sa.Column("plan", sa.Text(), nullable=False),
            sa.Column("status", sa.Text(), nullable=False, server_default="active"),
            sa.Column("trial_end", sa.Text(), nullable=True),
            sa.Column("current_period_end", sa.Text(), nullable=False, server_default=""),
            sa.Column("cancel_at_period_end", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("gpu_spend_managed_usd", sa.Float(), nullable=False, server_default="0.0"),
            sa.Column("last_event_ts", sa.BigInteger(), nullable=False, server_default="0"),
            sa.Column("created_at", sa.Text(), nullable=False),
            sa.Column("updated_at", sa.Text(), nullable=False),
            sa.PrimaryKeyConstraint("org_id"),
            sa.UniqueConstraint("stripe_subscription_id", name="uq_billing_subscriptions_sub_id"),
        )
        op.create_index(
            "ix_billing_subscriptions_customer_id",
            "billing_subscriptions",
            ["stripe_customer_id"],
        )

    if not _has_table("stripe_webhook_events"):
        op.create_table(
            "stripe_webhook_events",
            sa.Column("event_id", sa.Text(), nullable=False),
            sa.Column("event_type", sa.Text(), nullable=False),
            sa.Column("org_id", sa.Text(), nullable=True),
            sa.Column("processed_at", sa.Text(), nullable=False),
            sa.PrimaryKeyConstraint("event_id"),
        )
        op.create_index(
            "ix_stripe_webhook_events_org_id",
            "stripe_webhook_events",
            ["org_id"],
        )

    if not _has_table("free_notebooks"):
        op.create_table(
            "free_notebooks",
            sa.Column("job_id", sa.Text(), nullable=False),
            sa.Column("user_id", sa.Text(), nullable=False, server_default="anon"),
            sa.Column("organization_id", sa.Text(), nullable=True),
            sa.Column("goal", sa.Text(), nullable=False),
            sa.Column("task_type", sa.Text(), nullable=True),
            sa.Column("model_id", sa.Text(), nullable=True),
            sa.Column("filename", sa.Text(), nullable=False),
            sa.Column("notebook_json", sa.Text(), nullable=False),
            sa.Column("created_at", sa.Text(), nullable=False),
            sa.PrimaryKeyConstraint("job_id"),
        )
        op.create_index("ix_free_notebooks_user_id", "free_notebooks", ["user_id"])
        op.create_index("ix_free_notebooks_org_id", "free_notebooks", ["organization_id"])


def downgrade() -> None:
    if _has_table("free_notebooks"):
        op.drop_table("free_notebooks")
    if _has_table("stripe_webhook_events"):
        op.drop_table("stripe_webhook_events")
    if _has_table("billing_subscriptions"):
        op.drop_table("billing_subscriptions")
