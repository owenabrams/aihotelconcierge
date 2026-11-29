"""Capture proposal mode on mutable and immutable proposal records.

Revision ID: proposal_mode_snapshots_20260826
Revises: proposal_aggregate_20260826
Create Date: 2026-08-26
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import context, op

revision = "proposal_mode_snapshots_20260826"
# This task is independent of the catalogue publication branch; Alembic merges
# both heads at deployment time rather than forcing one parallel task to depend
# on the other's migration.
down_revision = "proposal_aggregate_20260826"
branch_labels = None
depends_on = None


def _has_column(table: str, column: str) -> bool:
    if context.is_offline_mode():
        return False
    return column in {item["name"] for item in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    # Existing documents retain their recorded document-level creation mode;
    # only future intents resolve the current tenant setting.
    for table in ("proposal_drafts", "proposal_revisions"):
        if not _has_column(table, "creation_mode"):
            op.add_column(
                table,
                # Additive SQLite/PostgreSQL migration appends the field; the
                # ORM intentionally declares it last for frozen-schema parity.
                sa.Column(
                    "creation_mode",
                    sa.String(length=32),
                    nullable=True,
                    server_default="automatic_zuri",
                ),
            )
            op.execute(
                f"UPDATE {table} SET creation_mode = "
                "COALESCE((SELECT creation_mode FROM proposal_documents "
                f"WHERE proposal_documents.id = {table}.document_id), 'automatic_zuri')"
            )
            with op.batch_alter_table(table) as batch:
                batch.alter_column(
                    "creation_mode", nullable=False, server_default="automatic_zuri"
                )


def downgrade() -> None:
    # Snapshot fields are additive history and intentionally retained on rollback.
    pass
