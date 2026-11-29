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
"""Add the safari-story media pipeline source/derivative records.

Revision ID: story_media_20260924
Revises: immersive_maps_20260924

Third additive, forward-only migration for the safari story release. Creates
the Task 17 media tables (``story_media`` for admitted source assets and
``story_media_jobs`` for the durable processing claim rows). Derivatives
continue to live in ``case_media_variants`` from the Task 12 control plane.
Nothing here is backfilled: the pipeline ships default-off.
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import context, op

revision = "story_media_20260924"
down_revision = "presence_20260924"

branch_labels = None
depends_on = None

_TABLES = (
    "story_media",
    "story_media_jobs",
)


def _create_story_media_tables() -> None:
    """Create the ORM-defined media tables with their portable indexes."""
    from app.story_models import Base  # imported lazily for Alembic offline startup

    offline = context.is_offline_mode()
    inspector = None if offline else sa.inspect(op.get_bind())
    # Clone the shared metadata first so the case/story_media FKs resolve
    # portably in both the online and --sql compilers (same pattern as the
    # earlier safari-story migrations).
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


def upgrade() -> None:
    _create_story_media_tables()


def downgrade() -> None:
    raise NotImplementedError("Story media migration is forward-only; restore a backup.")
