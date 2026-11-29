"""Add tenant-scoped proposal workflow and staged feature controls.

Revision ID: platform_tenant_controls_20260826
Revises: proposal_aggregate_20260826
Create Date: 2026-08-26

Global runtime settings stay pinned to DEFAULT_COMPANY_ID. This separate table
prevents tenant workflow choices from sharing deployment-level credentials.
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import context, op

revision = "platform_tenant_controls_20260826"
down_revision = "proposal_aggregate_20260826"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Safe after a current ``create_all`` database is stamped at the baseline.
    if not context.is_offline_mode() and sa.inspect(op.get_bind()).has_table("tenant_controls"):
        return
    op.create_table(
        "tenant_controls",
        sa.Column("company_id", sa.String(length=64), nullable=False),
        sa.Column("proposal_mode", sa.String(length=32), nullable=True),
        sa.Column("spatial_map_reads_enabled", sa.Boolean(), nullable=True),
        sa.Column("community_map_enabled", sa.Boolean(), nullable=True),
        sa.Column("map_3d_enabled", sa.Boolean(), nullable=True),
        sa.Column("zaabu_post_trip_enabled", sa.Boolean(), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"]),
        sa.PrimaryKeyConstraint("company_id"),
    )


def downgrade() -> None:
    raise NotImplementedError(
        "The 20260826_02 platform tenant controls migration is forward-only; restore a backup to roll it back."
    )
