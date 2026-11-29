"""Add tenant catalogue publication, revision, geofence, and media aggregate.

Revision ID: catalogue_publication_20260826
Revises: platform_tenant_controls_20260826
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import context, op

revision = "catalogue_publication_20260826"
down_revision = "platform_tenant_controls_20260826"
branch_labels = None
depends_on = None


def _id() -> sa.Column:
    return sa.Column("id", sa.String(length=64), nullable=False)


def _tenant() -> sa.Column:
    return sa.Column("company_id", sa.String(length=64), nullable=False)


def _timestamps() -> list[sa.Column]:
    return [sa.Column("created_at", sa.DateTime(timezone=True), nullable=False), sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False)]


def upgrade() -> None:
    if not context.is_offline_mode() and sa.inspect(op.get_bind()).has_table("catalog_pois"):
        return
    op.create_table("catalog_parks", _id(), _tenant(), sa.Column("name", sa.String(255), nullable=False), sa.Column("slug", sa.String(100), nullable=False), sa.Column("country", sa.String(64)), sa.Column("is_active", sa.Boolean(), nullable=False), *_timestamps(), sa.ForeignKeyConstraint(["company_id"], ["companies.id"]), sa.PrimaryKeyConstraint("id"), sa.UniqueConstraint("company_id", "slug", name="uq_catalog_parks_company_slug"))
    op.create_index("ix_catalog_parks_company_id", "catalog_parks", ["company_id"])
    op.create_table("catalog_park_geofence_versions", _id(), _tenant(), sa.Column("park_id", sa.String(64), nullable=False), sa.Column("version", sa.Integer(), nullable=False), sa.Column("geometry", sa.JSON(), nullable=False), sa.Column("status", sa.String(32), nullable=False), sa.Column("created_by", sa.String(255)), sa.Column("created_at", sa.DateTime(timezone=True), nullable=False), sa.Column("published_at", sa.DateTime(timezone=True)), sa.ForeignKeyConstraint(["company_id"], ["companies.id"]), sa.ForeignKeyConstraint(["park_id"], ["catalog_parks.id"]), sa.PrimaryKeyConstraint("id"), sa.UniqueConstraint("park_id", "version", name="uq_catalog_geofence_park_version"))
    op.create_index("ix_catalog_park_geofence_versions_company_id", "catalog_park_geofence_versions", ["company_id"])
    op.create_index("ix_catalog_park_geofence_versions_park_id", "catalog_park_geofence_versions", ["park_id"])
    op.create_index("ix_catalog_geofence_park_status", "catalog_park_geofence_versions", ["park_id", "status"])
    for table, event in (("catalog_pois", False), ("catalog_events", True)):
        columns = [_id(), _tenant(), sa.Column("park_id", sa.String(64)), sa.Column("geofence_version_id", sa.String(64)), sa.Column("name", sa.String(255), nullable=False), sa.Column("normalized_name", sa.String(255), nullable=False), sa.Column("category_slug", sa.String(64), nullable=False), sa.Column("description", sa.String(4000)), sa.Column("tags", sa.JSON(), nullable=False), sa.Column("location", sa.JSON()), sa.Column("location_precision", sa.String(32), nullable=False), sa.Column("safety_radius_m", sa.Float()), sa.Column("is_sensitive", sa.Boolean(), nullable=False), sa.Column("provenance", sa.String(32), nullable=False)]
        if event:
            columns.extend([sa.Column("starts_at", sa.DateTime(timezone=True), nullable=False), sa.Column("ends_at", sa.DateTime(timezone=True), nullable=False)])
        else:
            columns.append(sa.Column("species_slugs", sa.JSON(), nullable=False))
        columns.extend([sa.Column("status", sa.String(32), nullable=False), sa.Column("published_at", sa.DateTime(timezone=True)), sa.Column("scheduled_for", sa.DateTime(timezone=True)), sa.Column("archived_at", sa.DateTime(timezone=True)), sa.Column("created_by", sa.String(255)), *_timestamps(), sa.ForeignKeyConstraint(["company_id"], ["companies.id"]), sa.ForeignKeyConstraint(["park_id"], ["catalog_parks.id"]), sa.ForeignKeyConstraint(["geofence_version_id"], ["catalog_park_geofence_versions.id"]), sa.PrimaryKeyConstraint("id")])
        op.create_table(table, *columns)
        op.create_index(f"ix_{table}_company_id", table, ["company_id"])
        op.create_index(f"ix_{table}_company_status", table, ["company_id", "status"])
        op.create_index(f"ix_{table}_company_park", table, ["company_id", "park_id"])
        op.create_index(f"ix_{table}_duplicate_lookup", table, ["company_id", "park_id", "normalized_name"])
    op.create_index("ix_catalog_events_window", "catalog_events", ["company_id", "starts_at", "ends_at"])
    op.create_table("catalog_revisions", _id(), _tenant(), sa.Column("entity_type", sa.String(32), nullable=False), sa.Column("entity_id", sa.String(64), nullable=False), sa.Column("sequence", sa.Integer(), nullable=False), sa.Column("action", sa.String(32), nullable=False), sa.Column("snapshot", sa.JSON(), nullable=False), sa.Column("created_by", sa.String(255)), sa.Column("created_at", sa.DateTime(timezone=True), nullable=False), sa.ForeignKeyConstraint(["company_id"], ["companies.id"]), sa.PrimaryKeyConstraint("id"), sa.UniqueConstraint("entity_type", "entity_id", "sequence", name="uq_catalog_revisions_entity_sequence"))
    op.create_index("ix_catalog_revisions_company_id", "catalog_revisions", ["company_id"]); op.create_index("ix_catalog_revisions_company_entity", "catalog_revisions", ["company_id", "entity_type", "entity_id"])
    op.create_table("catalog_media_objects", _id(), _tenant(), sa.Column("source_media_asset_id", sa.String(64), nullable=False), sa.Column("storage_key", sa.String(2048), nullable=False), sa.Column("media_type", sa.String(100), nullable=False), sa.Column("byte_size", sa.Integer(), nullable=False), sa.Column("checksum_sha256", sa.String(64), nullable=False), sa.Column("source", sa.String(255)), sa.Column("creator", sa.String(255)), sa.Column("license", sa.String(255)), sa.Column("credit", sa.String(1000)), sa.Column("moderation_status", sa.String(32), nullable=False), sa.Column("created_by", sa.String(255)), sa.Column("approved_by", sa.String(255)), sa.Column("created_at", sa.DateTime(timezone=True), nullable=False), sa.ForeignKeyConstraint(["company_id"], ["companies.id"]), sa.ForeignKeyConstraint(["source_media_asset_id"], ["media_assets.id"]), sa.PrimaryKeyConstraint("id"), sa.UniqueConstraint("company_id", "checksum_sha256", name="uq_catalog_media_company_checksum")); op.create_index("ix_catalog_media_objects_company_id", "catalog_media_objects", ["company_id"]); op.create_index("ix_catalog_media_objects_source_media_asset_id", "catalog_media_objects", ["source_media_asset_id"])
    op.create_table("catalog_media_renditions", _id(), sa.Column("media_object_id", sa.String(64), nullable=False), sa.Column("kind", sa.String(32), nullable=False), sa.Column("storage_key", sa.String(2048), nullable=False), sa.Column("width", sa.Integer()), sa.Column("height", sa.Integer()), sa.Column("created_at", sa.DateTime(timezone=True), nullable=False), sa.ForeignKeyConstraint(["media_object_id"], ["catalog_media_objects.id"]), sa.PrimaryKeyConstraint("id"), sa.UniqueConstraint("media_object_id", "kind", name="uq_catalog_rendition_object_kind")); op.create_index("ix_catalog_media_renditions_media_object_id", "catalog_media_renditions", ["media_object_id"])
    op.create_table("catalog_media_links", _id(), _tenant(), sa.Column("entity_type", sa.String(32), nullable=False), sa.Column("entity_id", sa.String(64), nullable=False), sa.Column("media_object_id", sa.String(64), nullable=False), sa.Column("is_primary", sa.Boolean(), nullable=False), sa.Column("sort_order", sa.Integer(), nullable=False), sa.Column("focal_point", sa.JSON()), sa.Column("crop", sa.JSON()), sa.Column("alt_text", sa.String(1000)), sa.Column("caption", sa.String(2000)), sa.Column("created_at", sa.DateTime(timezone=True), nullable=False), sa.ForeignKeyConstraint(["company_id"], ["companies.id"]), sa.ForeignKeyConstraint(["media_object_id"], ["catalog_media_objects.id"]), sa.PrimaryKeyConstraint("id"), sa.UniqueConstraint("entity_type", "entity_id", "media_object_id", name="uq_catalog_media_entity_object")); op.create_index("ix_catalog_media_links_company_id", "catalog_media_links", ["company_id"]); op.create_index("ix_catalog_media_links_entity_order", "catalog_media_links", ["company_id", "entity_type", "entity_id", "sort_order"])
    op.create_table("catalog_audit_log", _id(), _tenant(), sa.Column("entity_type", sa.String(32), nullable=False), sa.Column("entity_id", sa.String(64), nullable=False), sa.Column("action", sa.String(32), nullable=False), sa.Column("actor_id", sa.String(255)), sa.Column("detail", sa.JSON(), nullable=False), sa.Column("created_at", sa.DateTime(timezone=True), nullable=False), sa.ForeignKeyConstraint(["company_id"], ["companies.id"]), sa.PrimaryKeyConstraint("id")); op.create_index("ix_catalog_audit_log_company_id", "catalog_audit_log", ["company_id"]); op.create_index("ix_catalog_audit_entity", "catalog_audit_log", ["company_id", "entity_type", "entity_id", "created_at"])


def downgrade() -> None:
    raise NotImplementedError("The catalogue publication migration is forward-only; restore a backup to roll it back.")
