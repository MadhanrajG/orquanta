"""015 user email verification columns

Adds `email_verified` and `email_verified_at` to `users` for transactional
email confirmation and optional REQUIRE_EMAIL_VERIFICATION enforcement.

Revision ID: 015_user_email_verification
Revises: 014_metering_ledger_and_wizard_org
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "015_user_email_verification"
down_revision: Union[str, None] = "014_metering_ledger_and_wizard_org"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_table(name: str) -> bool:
    conn = op.get_context().connection
    return conn.dialect.has_table(conn, name)


def _has_column(table: str, column: str) -> bool:
    conn = op.get_context().connection
    insp = sa.inspect(conn)
    return any(c["name"] == column for c in insp.get_columns(table))


def upgrade() -> None:
    if not _has_table("users"):
        return
    if not _has_column("users", "email_verified"):
        op.add_column(
            "users",
            sa.Column("email_verified", sa.Boolean(), nullable=False, server_default=sa.false()),
        )
    if not _has_column("users", "email_verified_at"):
        op.add_column(
            "users",
            sa.Column("email_verified_at", sa.Text(), nullable=True),
        )


def downgrade() -> None:
    if not _has_table("users"):
        return
    with op.batch_alter_table("users") as batch_op:
        if _has_column("users", "email_verified_at"):
            batch_op.drop_column("email_verified_at")
        if _has_column("users", "email_verified"):
            batch_op.drop_column("email_verified")
