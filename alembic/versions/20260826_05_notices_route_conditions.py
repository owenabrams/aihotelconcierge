"""Add operator safety notices (catalog_notices).

Route-conditions (Feature C) reuse the existing ``aggregated_trail_points``
table, so this migration only adds the new ``catalog_notices`` aggregate for
operator-posted, urgency-coded, optionally-expiring safety alerts.

Revision ID: notices_route_conditions_20260826
Revises: catalogue_proposal_merge_20260826
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import context, op

revision = "notices_route_conditions_20260826"
down_revision = "catalogue_proposal_merge_20260826"
branch_labels = None
depends_on = None


def _id() -> sa.Column:
    return sa.Column("id", sa.String(length=64), nullable=False)


def _tenant() -> sa.Column:
    return sa.Column("company_id", sa.String(length=64), nullable=False)


def _timestamps() -> list[sa.Column]:
    return [sa.Column("created_at", sa.DateTime(timezone=True), nullable=False), sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False)]


def upgrade() -> None:
    # Idempotent for create_all-initialized databases (tests/dev): if the
    # curated catalogue already created this table, leave it untouched.
    if not context.is_offline_mode() and sa.inspect(op.get_bind()).has_table("catalog_notices"):
        return
    op.create_table(
        "catalog_notices",
        _id(), _tenant(),
        sa.Column("park_id", sa.String(64)),
        sa.Column("geofence_version_id", sa.String(64)),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("normalized_name", sa.String(255), nullable=False),
        sa.Column("category_slug", sa.String(64), nullable=False),
        sa.Column("description", sa.String(4000)),
        sa.Column("tags", sa.JSON(), nullable=False),
        sa.Column("location", sa.JSON()),
        sa.Column("location_precision", sa.String(32), nullable=False),
        sa.Column("is_sensitive", sa.Boolean(), nullable=False),
        sa.Column("provenance", sa.String(32), nullable=False),
        sa.Column("urgency", sa.String(16), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True)),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True)),
        sa.Column("scheduled_for", sa.DateTime(timezone=True)),
        sa.Column("archived_at", sa.DateTime(timezone=True)),
        sa.Column("created_by", sa.String(255)),
        *_timestamps(),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"]),
        sa.ForeignKeyConstraint(["park_id"], ["catalog_parks.id"]),
        sa.ForeignKeyConstraint(["geofence_version_id"], ["catalog_park_geofence_versions.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_catalog_notices_company_id", "catalog_notices", ["company_id"])
    op.create_index("ix_catalog_notices_company_status", "catalog_notices", ["company_id", "status"])
    op.create_index("ix_catalog_notices_company_park", "catalog_notices", ["company_id", "park_id"])
    op.create_index("ix_catalog_notices_duplicate_lookup", "catalog_notices", ["company_id", "park_id", "normalized_name"])


def downgrade() -> None:
    raise NotImplementedError("Notices and route conditions migration is forward-only; restore a backup.")
