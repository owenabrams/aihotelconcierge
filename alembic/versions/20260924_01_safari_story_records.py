"""Add durable safari-story records and Task 1 tenant-control columns.

Revision ID: safari_story_records_20260924
Revises: website_cms_draft_unique_20260917
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import context, op

revision = "safari_story_records_20260924"
down_revision = "website_cms_draft_unique_20260917"
branch_labels = None
depends_on = None

_TABLES = (
    "campfire_turns",
    "campfire_messages",
    "memoir_editions",
    "memoir_jobs",
    "case_story_progress",
    "case_ratings",
    "journey_replays",
    "journey_replay_shots",
    "map_provider_configs",
    "map_layer_configs",
    "map_visual_presets",
    "map_asset_registry",
    "story_backfill_checkpoints",
)


def _create_story_tables() -> None:
    """Create ORM-defined additive tables, including their portable indexes.

    ``create_all`` is also supported for test/dev databases. Guarding each
    table makes an Alembic upgrade after that path safe without silently
    altering existing story data.
    """
    from app.story_models import Base  # imported lazily for Alembic offline startup

    offline = context.is_offline_mode()
    inspector = None if offline else sa.inspect(op.get_bind())
    # A table-only clone leaves its case FKs pointing at a table missing from
    # the clone. Clone the shared metadata first, then emit only story tables,
    # so both online and --sql compilers can resolve foreign keys portably.
    metadata = sa.MetaData()
    for source_table in Base.metadata.sorted_tables:
        source_table.to_metadata(metadata)
    for name in _TABLES:
        if inspector is not None and inspector.has_table(name):
            continue
        table = metadata.tables[name]
        op.create_table(name, *table.columns, *table.constraints)
        for index in table.indexes:
            # Alembic creates a one-column ``index=True`` index with its
            # column. Only add the explicit composite indexes here.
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


def _add_tenant_control_columns() -> None:
    if context.is_offline_mode():
        columns: set[str] = set()
    else:
        columns = {
            column["name"] for column in sa.inspect(op.get_bind()).get_columns("tenant_controls")
        }
    with op.batch_alter_table("tenant_controls") as batch_op:
        if "story_experience_enabled" not in columns:
            batch_op.add_column(sa.Column("story_experience_enabled", sa.Boolean(), nullable=True))
        if "memoir_jobs_enabled" not in columns:
            batch_op.add_column(sa.Column("memoir_jobs_enabled", sa.Boolean(), nullable=True))
        if "updated_by" not in columns:
            batch_op.add_column(sa.Column("updated_by", sa.String(length=255), nullable=True))


def upgrade() -> None:
    _add_tenant_control_columns()
    _create_story_tables()


def downgrade() -> None:
    raise NotImplementedError("Safari story migration is forward-only; restore a backup.")
