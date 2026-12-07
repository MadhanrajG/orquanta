"""013 jobs idempotency per-tenant

Replace the global unique index on jobs(idempotency_key) with a composite
unique index on jobs(organization_id, idempotency_key) so idempotency is
scoped per tenant (one org reusing a key no longer collides with another).

Revision ID: 013_job_idem_composite
Revises: 012_deployment_org
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "013_job_idem_composite"
down_revision: Union[str, None] = "012_deployment_org"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _index_exists(conn, name: str) -> bool:
    insp = sa.inspect(conn)
    return any(ix["name"] == name for ix in insp.get_indexes("jobs"))


def upgrade() -> None:
    conn = op.get_context().connection
    if _index_exists(conn, "ix_jobs_idempotency_key"):
        op.drop_index("ix_jobs_idempotency_key", table_name="jobs")
    if not _index_exists(conn, "ix_jobs_org_idem"):
        op.create_index(
            "ix_jobs_org_idem", "jobs", ["organization_id", "idempotency_key"], unique=True
        )


def downgrade() -> None:
    conn = op.get_context().connection
    if _index_exists(conn, "ix_jobs_org_idem"):
        op.drop_index("ix_jobs_org_idem", table_name="jobs")
    if not _index_exists(conn, "ix_jobs_idempotency_key"):
        op.create_index(
            "ix_jobs_idempotency_key", "jobs", ["idempotency_key"], unique=True
        )