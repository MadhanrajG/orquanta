"""012 deployment organization_id

Adds tenant ownership to the persistent deployments table so user-facing
reads/deletes can be scoped by organization. Legacy rows are assigned '' 
(unknown tenant) via server_default and are never matched by a real org.

Revision ID: 012_deployment_org
Revises: 011_support_tickets
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "012_deployment_org"
down_revision: Union[str, None] = "011_support_tickets"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_table(name: str) -> bool:
    return op.get_context().connection.dialect.has_table(op.get_context().connection, name)


def _has_column(table: str, column: str) -> bool:
    conn = op.get_context().connection
    insp = sa.inspect(conn)
    return any(c["name"] == column for c in insp.get_columns(table))


def upgrade() -> None:
    if _has_table("deployments") and not _has_column("deployments", "organization_id"):
        op.add_column(
            "deployments",
            sa.Column("organization_id", sa.Text(), nullable=False, server_default=""),
        )
        op.create_index(
            "ix_deployments_organization_id", "deployments", ["organization_id"]
        )


def downgrade() -> None:
    if _has_table("deployments") and _has_column("deployments", "organization_id"):
        op.drop_index("ix_deployments_organization_id", table_name="deployments")
        op.drop_column("deployments", "organization_id")