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
"""Migration coverage for the immersive-map control-plane schema (Task 12).

Verifies the second forward-only migration creates every new table, extends
the existing tables with its additive columns, keeps single-head lineage on
``memoir_job_hardening_20260924``, and matches create-all metadata exactly.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text

from alembic import command
from app.db import create_all_tables, get_engine

ROOT = Path(__file__).resolve().parents[2]
NEW_REVISION = "immersive_maps_20260924"
DOWN_REVISION = "memoir_job_hardening_20260924"

NEW_TABLES = (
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

EXPECTED_ADDITIONS = {
    "media_assets": {"media_kind", "duration_seconds", "processing_status"},
    "tenant_controls": {
        "live_community_enabled",
        "scene_publishing_enabled",
        "video_processing_enabled",
    },
    "map_provider_configs": {"last_probe_status", "last_probe_detail", "last_probe_at"},
}


def _alembic_config(database_url: str) -> Config:
    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "alembic"))
    config.cmd_opts = None
    config.attributes["configure_logger"] = False
    config.set_main_option("sqlalchemy.url", database_url)
    return config


def _sync_sqlite_url(path: Path) -> str:
    return f"sqlite:////{path.relative_to(path.anchor)}"


def _signature(database_url: str, tables: set[str] | None = None) -> dict[str, tuple]:
    engine = create_engine(database_url)
    try:
        inspector = inspect(engine)
        signature: dict[str, tuple] = {}
        for table_name in sorted(inspector.get_table_names()):
            if table_name == "alembic_version":
                continue
            if tables is not None and table_name not in tables:
                continue
            signature[table_name] = tuple(
                (column["name"], str(column["type"]), column["nullable"], column["default"])
                for column in inspector.get_columns(table_name)
            )
        return signature
    finally:
        engine.dispose()


def _revision(database_url: str) -> str | None:
    engine = create_engine(database_url)
    try:
        with engine.connect() as connection:
            return connection.scalar(text("SELECT version_num FROM alembic_version"))
    finally:
        engine.dispose()


def test_migration_lineage_is_single_forward_only_head() -> None:
    source = (ROOT / "alembic" / "versions" / "20260924_02_immersive_maps.py").read_text()
    assert f'revision = "{NEW_REVISION}"' in source
    assert f'down_revision = "{DOWN_REVISION}"' in source
    assert "raise NotImplementedError" in source
    # No other revision may claim the same down-revision (no accidental branch).
    heads = 0
    for path in (ROOT / "alembic" / "versions").glob("*.py"):
        body = path.read_text()
        if f'down_revision = "{DOWN_REVISION}"' in body:
            heads += 1
    assert heads == 1


async def test_upgrade_creates_all_control_plane_tables(tmp_path) -> None:
    database_path = tmp_path / "migrated.db"
    database_url = _sync_sqlite_url(database_path)
    # Pin to this migration's own revision: a later story-media migration may
    # extend the head, and this test only asserts the Task 12 control plane.
    command.upgrade(_alembic_config(database_url), NEW_REVISION)
    assert _revision(database_url) == NEW_REVISION

    engine = create_engine(database_url)
    try:
        inspector = inspect(engine)
        existing = set(inspector.get_table_names())
        for table in NEW_TABLES:
            assert table in existing
        for table, columns in EXPECTED_ADDITIONS.items():
            actual = {column["name"] for column in inspector.get_columns(table)}
            assert columns <= actual
    finally:
        engine.dispose()


async def test_migration_schema_matches_create_all_metadata(tmp_path) -> None:
    """Migrated and create-all databases must agree on every new table."""
    migrated_url = _sync_sqlite_url(tmp_path / "migrated.db")
    legacy_path = tmp_path / "create_all.db"

    command.upgrade(_alembic_config(migrated_url), "head")
    await create_all_tables(f"sqlite+aiosqlite:///{legacy_path}")
    await get_engine(f"sqlite+aiosqlite:///{legacy_path}").dispose()
    get_engine.cache_clear()

    tables = {*NEW_TABLES}
    assert _signature(migrated_url, tables) == _signature(
        _sync_sqlite_url(legacy_path), tables
    )


def test_downgrade_is_rejected(tmp_path) -> None:
    database_url = _sync_sqlite_url(tmp_path / "forward_only.db")
    config = _alembic_config(database_url)
    command.upgrade(config, NEW_REVISION)
    with pytest.raises(NotImplementedError, match="forward-only"):
        command.downgrade(config, DOWN_REVISION)
    assert _revision(database_url) == NEW_REVISION
