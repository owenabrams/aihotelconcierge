"""Harden durable memoir job snapshots and active-job admission."""

import sqlalchemy as sa

from alembic import context, op

revision = "memoir_job_hardening_20260924"
down_revision = "safari_story_records_20260924"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Revision 01 deliberately creates missing story tables from current ORM
    # metadata for create-all compatibility. A fresh install can therefore
    # already contain these additive fields and index.
    if context.is_offline_mode():
        return
    inspector = sa.inspect(op.get_bind())
    columns = {column["name"] for column in inspector.get_columns("memoir_jobs")}
    with op.batch_alter_table("memoir_jobs") as batch:
        if "source_snapshot" not in columns:
            batch.add_column(sa.Column("source_snapshot", sa.JSON(), nullable=True))
        if "enqueue_attempt_count" not in columns:
            batch.add_column(
                sa.Column("enqueue_attempt_count", sa.Integer(), nullable=False, server_default="0")
            )
        if "next_attempt_at" not in columns:
            batch.add_column(
                sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=True)
            )
    if "source_snapshot" not in columns:
        op.execute("UPDATE memoir_jobs SET source_snapshot = '{}' WHERE source_snapshot IS NULL")
        with op.batch_alter_table("memoir_jobs") as batch:
            batch.alter_column("source_snapshot", nullable=False)
    indexes = {index["name"] for index in inspector.get_indexes("memoir_jobs")}
    if "uq_memoir_jobs_case_active" not in indexes:
        op.create_index(
            "uq_memoir_jobs_case_active",
            "memoir_jobs",
            ["case_id"],
            unique=True,
            postgresql_where=sa.text("status IN ('queued', 'running')"),
            sqlite_where=sa.text("status IN ('queued', 'running')"),
        )


def downgrade() -> None:
    raise NotImplementedError("memoir job hardening is forward-only")
