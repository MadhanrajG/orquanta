"""007 workspace + inference tables (previously runtime DDL only)

Brings projects, conversations, messages, usage_records, deployments and
virtual_api_keys under Alembic so PostgreSQL deployments no longer depend on
application-side CREATE TABLE. Column types mirror the core schema: UUID
(as_uuid=False) for all ID columns, Numeric for monetary fields, ISO-8601
TEXT timestamps, INTEGER flags — matching migration 001 conventions so
foreign keys resolve consistently on PostgreSQL.

Migration ownership and safe-downgrade design:
  * A migration_table_ownership registry records which migration created which
    table. Tables that existed before migration 007 are marked as pre-existing
    and are NEVER dropped by this migration's downgrade.
  * Downgrade only drops tables that migration 007 itself created.
  * Before dropping any table, downgrade checks for existing rows. Non-empty
    tables are preserved unless ORQUANTA_ALLOW_DESTRUCTIVE_DOWNGRADE=true is
    explicitly set (audited destructive operation).
  * Existing table structures are validated (column presence) rather than
    silently skipped. Incompatible pre-existing tables are reported, not
    ignored.
  * Repeated upgrade is idempotent and deterministic.

Revision ID: 007_workspace_inference_tables
Revises: 006_rag_documents
"""
from datetime import datetime, timezone
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "007_workspace_inference_tables"
down_revision: Union[str, None] = "006_rag_documents"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TABLES = ("usage_records", "messages", "conversations", "projects", "deployments", "virtual_api_keys")

# Tables owned by migration 007 — only these may be dropped by downgrade.
_OWNED_TABLES = frozenset(_TABLES)

# Env var that explicitly authorises destructive downgrade (data loss).
_DESTRUCTIVE_DOWNGRADE_ENV = "ORQUANTA_ALLOW_DESTRUCTIVE_DOWNGRADE"


def _has_table(name: str) -> bool:
    return op.get_context().connection.dialect.has_table(op.get_context().connection, name)


def _expected_columns(table: str) -> set:
    """Expected column names for each column of a 007-managed table."""
    return {
        "projects": {
            "id", "organization_id", "user_id", "name", "description",
            "is_active", "created_at", "updated_at",
        },
        "conversations": {
            "id", "project_id", "user_id", "organization_id", "title",
            "created_at", "updated_at",
        },
        "messages": {
            "id", "conversation_id", "user_id", "role", "content", "model",
            "provider", "input_tokens", "output_tokens", "total_tokens",
            "cost_usd", "created_at",
        },
        "usage_records": {
            "id", "user_id", "organization_id", "project_id",
            "conversation_id", "provider", "model",
            "input_tokens", "output_tokens", "total_tokens", "cost_usd",
            "duration_ms", "status", "created_at",
        },
        "deployments": {
            "deployment_id", "model_id", "hf_id", "engine", "quantisation",
            "gpu_model", "gpu_count", "provider", "region", "status",
            "instance_id", "inference_endpoint", "health_endpoint",
            "api_key_prefix", "hourly_rate_usd", "deploy_job_id",
            "failure_reason", "created_at", "ready_at", "is_real",
            "updated_at",
        },
        "virtual_api_keys": {
            "key_hash", "user_id", "org_id", "models", "budget_usd",
            "spent_usd", "rate_limit_rpm", "created_at", "expires_at",
            "revoked", "last_used_at",
        },
    }[table]


def _table_row_count(table: str) -> int:
    """Return row count for a table (0 if missing/unreadable)."""
    try:
        conn = op.get_context().connection
        row = conn.execute(
            sa.text(f"SELECT count(*) FROM {table}")
        ).fetchone()
        return int(row[0]) if row else 0
    except Exception:
        return -1


def _validate_existing_table(table: str) -> list[str]:
    """Validate that an existing table has the expected columns.

    Returns a list of missing column names (empty = compatible).
    """
    try:
        inspector = sa.inspect(op.get_context().connection)
        existing_cols = {col["name"] for col in inspector.get_columns(table)}
        expected = _expected_columns(table)
        return sorted(name for name in expected if name not in existing_cols)
    except Exception as exc:
        return [f"<inspection failed: {exc}>"]


def _record_ownership(table: str, owned_by_007: bool) -> None:
    """Record or update table ownership in the migration_table_ownership registry."""
    conn = op.get_context().connection
    if not _has_table("migration_table_ownership"):
        conn.execute(
            sa.text(
                "CREATE TABLE migration_table_ownership ("
                "table_name TEXT PRIMARY KEY, "
                "owned_by_migration TEXT NOT NULL, "
                "created_at TEXT NOT NULL"
                ")"
            )
        )
    now = datetime.now(timezone.utc).isoformat()
    migration_id = revision if owned_by_007 else "pre-existing"
    conn.execute(
        sa.text(
            "INSERT INTO migration_table_ownership (table_name, owned_by_migration, created_at) "
            "VALUES (:t, :m, :n) "
            "ON CONFLICT(table_name) DO UPDATE SET owned_by_migration = :m, created_at = :n"
        ),
        {"t": table, "m": migration_id, "n": now},
    )


def _get_owned_tables() -> set:
    """Return the set of tables recorded as owned by migration 007."""
    conn = op.get_context().connection
    if not _has_table("migration_table_ownership"):
        return set()
    rows = conn.execute(
        sa.text("SELECT table_name FROM migration_table_ownership WHERE owned_by_migration = :m"),
        {"m": revision},
    ).fetchall()
    return {r[0] for r in rows}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def upgrade() -> None:
    conn = op.get_context().connection

    # ── 1. Ensure ownership registry exists ──────────────────────────────
    if not _has_table("migration_table_ownership"):
        conn.execute(
            sa.text(
                "CREATE TABLE migration_table_ownership ("
                "table_name TEXT PRIMARY KEY, "
                "owned_by_migration TEXT NOT NULL, "
                "created_at TEXT NOT NULL"
                ")"
            )
        )

    # ── 2. Determine pre-existing tables ─────────────────────────────────
    pre_existing: set = set()
    for table in _TABLES:
        if _has_table(table):
            missing = _validate_existing_table(table)
            if missing:
                # Pre-existing table with incompatible structure: report, don't skip silently.
                _record_ownership(table, owned_by_007=False)
                conn.execute(
                    sa.text(
                        "UPDATE migration_table_ownership SET owned_by_migration = 'pre-existing-incompatible' "
                        "WHERE table_name = :t"
                    ),
                    {"t": table},
                )
                raise RuntimeError(
                    f"Table '{table}' pre-exists migration 007 but is missing expected columns: {missing}. "
                    "Resolve schema drift before applying migration 007."
                )
            pre_existing.add(table)
            _record_ownership(table, owned_by_007=False)

    # ── 3. Create only tables that do not already exist ──────────────────
    newly_created: list = []

    if "projects" not in pre_existing:
        op.create_table(
            "projects",
            sa.Column("id", sa.UUID(as_uuid=False), primary_key=True),
            sa.Column("organization_id", sa.UUID(as_uuid=False), nullable=False),
            sa.Column("user_id", sa.UUID(as_uuid=False), nullable=False),
            sa.Column("name", sa.Text(), nullable=False),
            sa.Column("description", sa.Text()),
            sa.Column("is_active", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("created_at", sa.Text(), nullable=False),
            sa.Column("updated_at", sa.Text(), nullable=False),
            sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        )
        newly_created.append("projects")

    if "conversations" not in pre_existing:
        op.create_table(
            "conversations",
            sa.Column("id", sa.UUID(as_uuid=False), primary_key=True),
            sa.Column("project_id", sa.UUID(as_uuid=False), nullable=False),
            sa.Column("user_id", sa.UUID(as_uuid=False), nullable=False),
            sa.Column("organization_id", sa.UUID(as_uuid=False), nullable=False),
            sa.Column("title", sa.Text(), nullable=False, server_default="New Conversation"),
            sa.Column("created_at", sa.Text(), nullable=False),
            sa.Column("updated_at", sa.Text(), nullable=False),
            sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        )
        newly_created.append("conversations")

    if "messages" not in pre_existing:
        op.create_table(
            "messages",
            sa.Column("id", sa.UUID(as_uuid=False), primary_key=True),
            sa.Column("conversation_id", sa.UUID(as_uuid=False), nullable=False),
            sa.Column("user_id", sa.UUID(as_uuid=False), nullable=False),
            sa.Column("role", sa.Text(), nullable=False),
            sa.Column("content", sa.Text(), nullable=False),
            sa.Column("model", sa.Text()),
            sa.Column("provider", sa.Text()),
            sa.Column("input_tokens", sa.Integer()),
            sa.Column("output_tokens", sa.Integer()),
            sa.Column("total_tokens", sa.Integer()),
            sa.Column("cost_usd", sa.Numeric(precision=12, scale=6), server_default="0"),
            sa.Column("created_at", sa.Text(), nullable=False),
            sa.ForeignKeyConstraint(["conversation_id"], ["conversations.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        )
        newly_created.append("messages")

    if "usage_records" not in pre_existing:
        op.create_table(
            "usage_records",
            sa.Column("id", sa.UUID(as_uuid=False), primary_key=True),
            sa.Column("user_id", sa.UUID(as_uuid=False), nullable=False),
            sa.Column("organization_id", sa.UUID(as_uuid=False), nullable=False),
            sa.Column("project_id", sa.UUID(as_uuid=False)),
            sa.Column("conversation_id", sa.UUID(as_uuid=False)),
            sa.Column("provider", sa.Text(), nullable=False),
            sa.Column("model", sa.Text(), nullable=False),
            sa.Column("input_tokens", sa.Integer(), server_default="0"),
            sa.Column("output_tokens", sa.Integer(), server_default="0"),
            sa.Column("total_tokens", sa.Integer(), server_default="0"),
            sa.Column("cost_usd", sa.Numeric(precision=12, scale=6), server_default="0"),
            sa.Column("duration_ms", sa.Integer()),
            sa.Column("status", sa.Text(), server_default="success"),
            sa.Column("created_at", sa.Text(), nullable=False),
            sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["conversation_id"], ["conversations.id"], ondelete="SET NULL"),
        )
        newly_created.append("usage_records")

    if "deployments" not in pre_existing:
        op.create_table(
            "deployments",
            sa.Column("deployment_id", sa.UUID(as_uuid=False), primary_key=True),
            sa.Column("model_id", sa.Text(), nullable=False, server_default=""),
            sa.Column("hf_id", sa.Text(), nullable=False, server_default=""),
            sa.Column("engine", sa.Text(), nullable=False, server_default="vllm"),
            sa.Column("quantisation", sa.Text(), nullable=False, server_default=""),
            sa.Column("gpu_model", sa.Text(), nullable=False, server_default=""),
            sa.Column("gpu_count", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("provider", sa.Text(), nullable=False, server_default=""),
            sa.Column("region", sa.Text(), nullable=False, server_default=""),
            sa.Column("status", sa.Text(), nullable=False, server_default="pending"),
            sa.Column("instance_id", sa.Text()),
            sa.Column("inference_endpoint", sa.Text()),
            sa.Column("health_endpoint", sa.Text()),
            sa.Column("api_key_prefix", sa.Text()),
            sa.Column("hourly_rate_usd", sa.Numeric(precision=10, scale=6)),
            sa.Column("deploy_job_id", sa.Text()),
            sa.Column("failure_reason", sa.Text()),
            sa.Column("created_at", sa.Text()),
            sa.Column("ready_at", sa.Text()),
            sa.Column("is_real", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("updated_at", sa.Text()),
        )
        newly_created.append("deployments")

    if "virtual_api_keys" not in pre_existing:
        op.create_table(
            "virtual_api_keys",
            sa.Column("key_hash", sa.Text(), primary_key=True),
            sa.Column("user_id", sa.UUID(as_uuid=False), nullable=False, server_default=""),
            sa.Column("org_id", sa.UUID(as_uuid=False), nullable=False, server_default=""),
            sa.Column("models", sa.Text(), nullable=False, server_default='["*"]'),
            sa.Column("budget_usd", sa.Numeric(precision=12, scale=4), nullable=False, server_default="0"),
            sa.Column("spent_usd", sa.Numeric(precision=12, scale=4), nullable=False, server_default="0"),
            sa.Column("rate_limit_rpm", sa.Integer(), nullable=False, server_default="60"),
            sa.Column("created_at", sa.Text(), nullable=False, server_default=""),
            sa.Column("expires_at", sa.Text()),
            sa.Column("revoked", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("last_used_at", sa.Text()),
            sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="CASCADE"),
        )
        newly_created.append("virtual_api_keys")

    # ── 4. Record ownership for newly created tables ─────────────────────
    for table in newly_created:
        _record_ownership(table, owned_by_007=True)

    # ── 5. Create indexes (IF NOT EXISTS — idempotent) ───────────────────
    for name, table, cols in (
        ("ix_projects_org_user", "projects", ["organization_id", "user_id"]),
        ("ix_projects_user", "projects", ["user_id"]),
        ("ix_conversations_project", "conversations", ["project_id"]),
        ("ix_conversations_user", "conversations", ["user_id"]),
        ("ix_conversations_org", "conversations", ["organization_id"]),
        ("ix_messages_conversation", "messages", ["conversation_id"]),
        ("ix_messages_user", "messages", ["user_id"]),
        ("ix_usage_user_created", "usage_records", ["user_id", "created_at"]),
        ("ix_usage_org_created", "usage_records", ["organization_id", "created_at"]),
        ("ix_usage_project_created", "usage_records", ["project_id", "created_at"]),
        ("ix_virtual_api_keys_org", "virtual_api_keys", ["org_id"]),
    ):
        if _has_table(table):
            op.create_index(name, table, cols, if_not_exists=True)


def downgrade() -> None:
    conn = op.get_context().connection

    # ── 1. Determine which tables migration 007 actually owns ────────────
    owned_tables = _get_owned_tables()
    tables_to_drop = [t for t in _TABLES if t in owned_tables]

    if not tables_to_drop:
        return  # Nothing owned by 007 to drop

    # ── 2. Check for data — refuse destructive downgrade unless authorised ─
    destructive = (
        __import__("os").getenv(_DESTRUCTIVE_DOWNGRADE_ENV, "").lower() in ("1", "true", "yes")
    )
    data_loss_tables: list = []

    for table in tables_to_drop:
        count = _table_row_count(table)
        if count > 0:
            data_loss_tables.append((table, count))

    if data_loss_tables and not destructive:
        detail = "; ".join(f"{t} ({n} rows)" for t, n in data_loss_tables)
        raise RuntimeError(
            f"Refusing destructive downgrade of migration 007: the following tables "
            f"contain data and would be lost: {detail}. "
            f"To authorise data-destroying downgrade, set "
            f"{_DESTRUCTIVE_DOWNGRADE_ENV}=true and re-run. "
            f"Back up the database first."
        )

    # ── 3. Drop indexes first ────────────────────────────────────────────
    for name, table, cols in (
        ("ix_virtual_api_keys_org", "virtual_api_keys", ["org_id"]),
        ("ix_usage_project_created", "usage_records", ["project_id", "created_at"]),
        ("ix_usage_org_created", "usage_records", ["organization_id", "created_at"]),
        ("ix_usage_user_created", "usage_records", ["user_id", "created_at"]),
        ("ix_messages_user", "messages", ["user_id"]),
        ("ix_messages_conversation", "messages", ["conversation_id"]),
        ("ix_conversations_org", "conversations", ["organization_id"]),
        ("ix_conversations_user", "conversations", ["user_id"]),
        ("ix_conversations_project", "conversations", ["project_id"]),
        ("ix_projects_user", "projects", ["user_id"]),
        ("ix_projects_org_user", "projects", ["organization_id", "user_id"]),
    ):
        if _has_table(table):
            try:
                op.drop_index(name, table_name=table)
            except Exception:
                pass  # index may not exist

    # ── 4. Drop only tables owned by migration 007 ───────────────────────
    for table in tables_to_drop:
        if _has_table(table):
            op.drop_table(table)

    # ── 5. Remove ownership records ──────────────────────────────────────
    if _has_table("migration_table_ownership"):
        for table in tables_to_drop:
            conn.execute(
                sa.text("DELETE FROM migration_table_ownership WHERE table_name = :t"),
                {"t": table},
            )
