# Copyright 2026 Safari Client Onboarding
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     https://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
"""Add the immersive-map provider/admin control-plane schema.

Revision ID: immersive_maps_20260924
Revises: memoir_job_hardening_20260924

Second additive, forward-only migration for the safari story release. Creates
the Task 12 control-plane tables (scenes, media jobs/variants, dedicated GPS
telemetry, community membership/consent/safety, coordinate-free audit) and
extends the existing ``media_assets``, ``tenant_controls`` and
``map_provider_configs`` tables with additive nullable columns. Nothing here is
backfilled: every new capability ships default-off.
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import context, op

revision = "immersive_maps_20260924"
down_revision = "memoir_job_hardening_20260924"
branch_labels = None
depends_on = None

_TABLES = (
    "journey_scenes",
    "journey_scene_shots",
    "media_processing_jobs",
    "case_media_variants",
    "location_samples",
    "journey_track_segments",
    "community_memberships",
    "community_consent_versions",
    "exclusion_zone_policy_versions",
    "community_blocks",
    "community_reports",
    "map_security_audit",
)

# (table, column, DDL column) for additive columns on existing tables.
_ADDED_COLUMNS: tuple[tuple[str, str, sa.Column], ...] = (
    ("media_assets", "media_kind", sa.Column("media_kind", sa.String(length=16), nullable=True)),
    (
        "media_assets",
        "duration_seconds",
        sa.Column("duration_seconds", sa.Float(), nullable=True),
    ),
    (
        "media_assets",
        "processing_status",
        sa.Column("processing_status", sa.String(length=32), nullable=True),
    ),
    (
        "tenant_controls",
        "live_community_enabled",
        sa.Column("live_community_enabled", sa.Boolean(), nullable=True),
    ),
    (
        "tenant_controls",
        "scene_publishing_enabled",
        sa.Column("scene_publishing_enabled", sa.Boolean(), nullable=True),
    ),
    (
        "tenant_controls",
        "video_processing_enabled",
        sa.Column("video_processing_enabled", sa.Boolean(), nullable=True),
    ),
    (
        "map_provider_configs",
        "last_probe_status",
        sa.Column("last_probe_status", sa.String(length=32), nullable=True),
    ),
    (
        "map_provider_configs",
        "last_probe_detail",
        sa.Column("last_probe_detail", sa.String(length=500), nullable=True),
    ),
    (
        "map_provider_configs",
        "last_probe_at",
        sa.Column("last_probe_at", sa.DateTime(timezone=True), nullable=True),
    ),
)


def _create_control_plane_tables() -> None:
    """Create ORM-defined control-plane tables with their portable indexes."""
    from app.map_models import Base  # imported lazily for Alembic offline startup

    offline = context.is_offline_mode()
    inspector = None if offline else sa.inspect(op.get_bind())
    # Clone the shared metadata first so case FKs resolve portably in both the
    # online and --sql compilers (same pattern as safari_story_records_20260924).
    metadata = sa.MetaData()
    for source_table in Base.metadata.sorted_tables:
        source_table.to_metadata(metadata)
    for name in _TABLES:
        if inspector is not None and inspector.has_table(name):
            continue
        table = metadata.tables[name]
        op.create_table(name, *table.columns, *table.constraints)
        for index in table.indexes:
            if (
                len(index.columns) == 1
                and index.name == f"ix_{name}_{next(iter(index.columns)).name}"
            ):
                continue
            dialect_kwargs = {}
            for dialect in ("postgresql", "sqlite"):
                where = index.dialect_options[dialect].get("where")
                if where is not None:
                    dialect_kwargs[f"{dialect}_where"] = where
            op.create_index(
                index.name,
                name,
                [column.name for column in index.columns],
                unique=index.unique,
                **dialect_kwargs,
            )


def _add_columns() -> None:
    if context.is_offline_mode():
        columns_by_table: dict[str, set[str]] = {}
    else:
        inspector = sa.inspect(op.get_bind())
        columns_by_table = {}
        for table, _column, ddl in _ADDED_COLUMNS:
            if table not in columns_by_table:
                columns_by_table[table] = {
                    column["name"] for column in inspector.get_columns(table)
                }
    for table, column_name, ddl in _ADDED_COLUMNS:
        if column_name in columns_by_table.get(table, set()):
            continue
        with op.batch_alter_table(table) as batch:
            batch.add_column(ddl)


def upgrade() -> None:
    _add_columns()
    _create_control_plane_tables()


def downgrade() -> None:
    raise NotImplementedError("Immersive-map migration is forward-only; restore a backup.")
