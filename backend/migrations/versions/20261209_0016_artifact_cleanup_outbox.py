"""Durable outbox table for asynchronous artifact deletion and orphan cleanup (BE-02)."""

import sqlalchemy as sa
from alembic import op

revision = "20261209_0016"
down_revision = "20261127_0015"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "artifact_cleanup_outbox",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("project_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("run_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("relpath", sa.String(length=512), nullable=False),
        sa.Column("reason", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("max_attempts", sa.Integer(), nullable=False),
        sa.Column("next_attempt_at", sa.DateTime(), nullable=True),
        sa.Column("locked_at", sa.DateTime(), nullable=True),
        sa.Column("completed_at", sa.DateTime(), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_artifact_cleanup_outbox_project_id",
        "artifact_cleanup_outbox",
        ["project_id"],
    )
    op.create_index(
        "ix_artifact_cleanup_outbox_status",
        "artifact_cleanup_outbox",
        ["status"],
    )
    op.create_index(
        "ix_artifact_cleanup_outbox_status_due",
        "artifact_cleanup_outbox",
        ["status", "next_attempt_at", "updated_at"],
    )
    op.create_index(
        "ix_artifact_cleanup_outbox_project_relpath",
        "artifact_cleanup_outbox",
        ["project_id", "relpath"],
    )
    op.create_index(
        "ix_artifact_cleanup_outbox_active_unique",
        "artifact_cleanup_outbox",
        ["project_id", "relpath"],
        unique=True,
        sqlite_where=sa.text("status IN ('PENDING', 'PROCESSING')"),
        postgresql_where=sa.text("status IN ('PENDING', 'PROCESSING')"),
    )


def downgrade() -> None:
    op.drop_index("ix_artifact_cleanup_outbox_active_unique", table_name="artifact_cleanup_outbox")
    op.drop_index("ix_artifact_cleanup_outbox_project_relpath", table_name="artifact_cleanup_outbox")
    op.drop_index("ix_artifact_cleanup_outbox_status_due", table_name="artifact_cleanup_outbox")
    op.drop_index("ix_artifact_cleanup_outbox_status", table_name="artifact_cleanup_outbox")
    op.drop_index("ix_artifact_cleanup_outbox_project_id", table_name="artifact_cleanup_outbox")
    op.drop_table("artifact_cleanup_outbox")
