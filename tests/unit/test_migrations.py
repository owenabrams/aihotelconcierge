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
"""Alembic baseline coverage for new and create_all-initialized databases."""

from __future__ import annotations

import io
from pathlib import Path

import pytest
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text

from alembic import command
from app.db import create_all_tables, get_engine

ROOT = Path(__file__).resolve().parents[2]
BASELINE_REVISION = "story_media_20260924"


def _alembic_config(database_url: str) -> Config:
    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "alembic"))
    config.cmd_opts = None
    config.attributes["configure_logger"] = False
    config.set_main_option("sqlalchemy.url", database_url)
    return config


def _sync_sqlite_url(path: Path) -> str:
    return f"sqlite:////{path.relative_to(path.anchor)}"


def _schema_signature(database_url: str) -> dict[str, dict]:
    """Capture the SQLite schema details the baseline must preserve."""
    engine = create_engine(database_url)
    try:
        inspector = inspect(engine)
        signature = {}
        for table_name in sorted(inspector.get_table_names()):
            if table_name == "alembic_version":
                continue
            signature[table_name] = {
                "columns": tuple(
                    (column["name"], str(column["type"]), column["nullable"], column["default"])
                    for column in inspector.get_columns(table_name)
                ),
                "primary_key": tuple(
                    inspector.get_pk_constraint(table_name)["constrained_columns"]
                ),
                "foreign_keys": tuple(
                    sorted(
                        (
                            tuple(foreign_key["constrained_columns"]),
                            foreign_key["referred_table"],
                            tuple(foreign_key["referred_columns"]),
                        )
                        for foreign_key in inspector.get_foreign_keys(table_name)
                    )
                ),
                "unique_constraints": tuple(
                    sorted(
                        tuple(constraint["column_names"])
                        for constraint in inspector.get_unique_constraints(table_name)
                    )
                ),
                "indexes": tuple(
                    sorted(
                        (index["name"], tuple(index["column_names"]), index["unique"])
                        for index in inspector.get_indexes(table_name)
                    )
                ),
            }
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


async def test_frozen_baseline_upgrade_matches_create_all_schema(tmp_path) -> None:
    migrated_url = _sync_sqlite_url(tmp_path / "migrated.db")
    legacy_path = tmp_path / "legacy.db"
    legacy_url = _sync_sqlite_url(legacy_path)

    command.upgrade(_alembic_config(migrated_url), "head")
    await create_all_tables(f"sqlite+aiosqlite:///{legacy_path}")
    await get_engine(f"sqlite+aiosqlite:///{legacy_path}").dispose()
    get_engine.cache_clear()

    assert _revision(migrated_url) == BASELINE_REVISION
    assert _schema_signature(migrated_url) == _schema_signature(legacy_url)

    # A fresh database at head must be fully represented by ORM metadata.
    command.check(_alembic_config(migrated_url))


async def test_existing_create_all_database_is_stamped_not_upgraded(tmp_path) -> None:
    database_path = tmp_path / "existing.db"
    async_url = f"sqlite+aiosqlite:///{database_path}"
    await create_all_tables(async_url)
    await get_engine(async_url).dispose()
    get_engine.cache_clear()

    database_url = _sync_sqlite_url(database_path)
    before_stamp = _schema_signature(database_url)
    config = _alembic_config(database_url)
    command.stamp(config, "20260826_01")
    command.upgrade(config, "head")
    command.check(config)
    command.upgrade(config, "head")

    assert _revision(database_url) == BASELINE_REVISION
    assert _schema_signature(database_url) == before_stamp

    with pytest.raises(NotImplementedError, match="forward-only"):
        command.downgrade(config, "base")
    assert _revision(database_url) == BASELINE_REVISION


def test_offline_postgresql_sql_names_proposal_revision_foreign_keys() -> None:
    config = _alembic_config("postgresql://user:password@localhost/safari")
    output = io.StringIO()
    config.output_buffer = output
    command.upgrade(config, "head", sql=True, tag=None)
    sql = output.getvalue()

    for name in (
        "fk_proposal_documents_latest_revision",
        "fk_proposal_documents_active_sent_revision",
        "fk_proposal_documents_accepted_revision",
        "fk_proposal_drafts_base_revision",
        "catalog_pois",
        "catalog_media_links",
        "catalog_park_geofence_versions",
        "campfire_turns",
        "campfire_messages",
        "memoir_editions",
        "case_story_progress",
        "journey_replay_shots",
        "story_media",
        "story_media_jobs",
    ):
        assert name in sql


def test_baseline_is_explicit_and_forward_only() -> None:
    revision = (
        ROOT / "alembic" / "versions" / "20260826_01_baseline_current_schema.py"
    ).read_text()

    assert "Base.metadata" not in revision
    assert "import app." not in revision
    assert "op.create_table" in revision
    assert "raise NotImplementedError" in revision
