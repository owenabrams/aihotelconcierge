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
"""Focused compatibility coverage for additive itinerary/media contracts."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import inspect, select, text
from sqlalchemy.exc import IntegrityError

from app.admin_models import CompanyORM, LodgeORM, PackageItineraryDayORM, TourPackageORM
from app.admin_schema import MediaAssetCreate, MediaAssetUpdate, PackageCreate, PointOfInterestCreate
from app.catalogue_db import _build_package_dict, _media_asset_dict
from app.db import create_all_tables, get_engine, get_session_factory
from app.state_schema import ClientProfile, ProposalRecord, SafariCase, SightingRecord


@pytest.fixture
async def db_url(tmp_path) -> str:
    url = f"sqlite+aiosqlite:///{tmp_path / f'contracts_{uuid.uuid4().hex}.db'}"
    await create_all_tables(url)
    return url


def test_old_case_json_and_new_optional_snapshots_are_compatible() -> None:
    old_case = SafariCase.model_validate(
        {"id": "legacy", "user_id": "user", "client": {"name": "Legacy"}}
    )
    assert old_case.booking_snapshot is None
    assert old_case.memoir_cover_media_id is None
    assert old_case.sightings == []

    proposal = ProposalRecord(
        version=1,
        package_id="pkg",
        price_usd=1000,
        html_artifact_id="proposal-v1",
        token="token",
        itinerary_snapshot=[{"day_number": 1, "headline": "Arrival"}],
    )
    new_case = SafariCase(
        user_id="user",
        client=ClientProfile(name="New"),
        proposals=[proposal],
        booking_snapshot={"package_id": "pkg"},
        memoir_cover_media_id="media-1",
    )
    assert new_case.proposals[0].itinerary_snapshot == [{"day_number": 1, "headline": "Arrival"}]
    assert new_case.booking_snapshot == {"package_id": "pkg"}


def test_structured_record_defaults_are_private_and_tolerate_legacy_tags() -> None:
    sighting = SightingRecord(id="legacy", captured_at="2026-08-25T10:00:00Z", tags=None)
    assert sighting.tags == []
    assert sighting.location_consent is False
    assert sighting.media_consent is False
    assert sighting.moderation_status == "pending"


def test_vocab_and_generic_media_validators_reject_invalid_values() -> None:
    with pytest.raises(ValueError, match="category_slug"):
        PointOfInterestCreate(name="Bad", category="viewpoint", park="Park", category_slug="made_up")
    with pytest.raises(ValueError, match="usage"):
        MediaAssetCreate(asset_kind="hero", storage_url="https://example.test/image.jpg", usage="bad")
    with pytest.raises(ValueError, match="case_id"):
        MediaAssetUpdate(case_id="case-1")
    with pytest.raises(ValueError, match="itinerary_status"):
        PackageCreate.model_validate(
            {
                "name": "Package",
                "tier": "classic",
                "duration_days": 3,
                "price_usd": 1000,
                "itinerary_status": "published",
            }
        )


async def test_actual_legacy_alter_backfill_is_idempotent_and_indexes_exist(tmp_path) -> None:
    url = f"sqlite+aiosqlite:///{tmp_path / f'legacy_{uuid.uuid4().hex}.db'}"
    engine = get_engine(url)
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "CREATE TABLE tour_packages ("
                "id VARCHAR(64) PRIMARY KEY, company_id VARCHAR(64) NOT NULL, name VARCHAR(255) NOT NULL, "
                "tier VARCHAR(32) NOT NULL, duration_days INTEGER NOT NULL, parks JSON NOT NULL, "
                "price_usd FLOAT NOT NULL, price_basis VARCHAR(64) NOT NULL, seasonal_multipliers JSON NOT NULL, "
                "includes JSON NOT NULL, excludes JSON NOT NULL, best_months JSON NOT NULL, "
                "pre_departure_checklist_extras JSON NOT NULL, default_slots_per_month INTEGER NOT NULL, "
                "is_active BOOLEAN NOT NULL, created_at DATETIME NOT NULL, updated_at DATETIME NOT NULL)"
            )
        )
        await conn.execute(
            text(
                "INSERT INTO tour_packages (id, company_id, name, tier, duration_days, parks, price_usd, "
                "price_basis, seasonal_multipliers, includes, excludes, best_months, "
                "pre_departure_checklist_extras, default_slots_per_month, is_active, created_at, updated_at) "
                "VALUES ('legacy', 'company', 'Legacy', 'classic', 3, '[]', 1000, 'sharing', '{}', '[]', '[]', '[]', '[]', 4, 1, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
            )
        )
    await create_all_tables(url)
    await create_all_tables(url)
    async with engine.connect() as conn:
        status = await conn.scalar(text("SELECT itinerary_status FROM tour_packages WHERE id = 'legacy'"))
        columns = await conn.run_sync(
            lambda sync: {column["name"] for column in inspect(sync).get_columns("tour_packages")}
        )
        media_indexes = await conn.run_sync(
            lambda sync: {index["name"] for index in inspect(sync).get_indexes("media_assets")}
        )
    assert status == "needs_review"
    assert {"itinerary_status", "itinerary_revision", "published_at"} <= columns
    assert {"ix_media_assets_case_id", "ix_media_assets_usage"} <= media_indexes


async def test_repeated_sort_order_is_representable_but_day_number_is_unique(db_url: str) -> None:
    factory = get_session_factory(db_url)
    async with factory() as session:
        session.add(CompanyORM(id="company", name="Company", slug="company"))
        session.add(
            TourPackageORM(
                id="package",
                company_id="company",
                name="Package",
                tier="classic",
                duration_days=3,
                parks=[],
                price_usd=1000,
            )
        )
        session.add(
            LodgeORM(
                id="same-lodge",
                company_id="company",
                name="Same Lodge",
                park="Park",
                nightly_rate_usd=100,
            )
        )
        await session.commit()
        session.add_all(
            [
                PackageItineraryDayORM(
                    package_id="package", sort_order=0, day_number=1, lodge_id="same-lodge"
                ),
                PackageItineraryDayORM(
                    package_id="package", sort_order=0, day_number=2, lodge_id="same-lodge"
                ),
            ]
        )
        await session.commit()
        rows = (await session.execute(select(PackageItineraryDayORM))).scalars().all()
        assert [row.lodge_id for row in rows] == ["same-lodge", "same-lodge"]
        session.add(PackageItineraryDayORM(package_id="package", sort_order=1, day_number=2))
        with pytest.raises(IntegrityError):
            await session.flush()
        await session.rollback()


def test_catalogue_projection_exposes_workflow_fields_for_offerability_gate() -> None:
    row = TourPackageORM(
        id="package",
        company_id="company",
        name="Needs review",
        tier="classic",
        duration_days=3,
        parks=[],
        price_usd=1000,
        itinerary_status="needs_review",
    )
    package = _build_package_dict(row, [])
    assert package["id"] == "package"
    assert package["itinerary_status"] == "needs_review"
    assert package["itinerary_revision"] is None
    assert package["published_at"] is None
    assert package["itinerary"] == []


def test_legacy_media_payload_omits_case_linkage() -> None:
    class LegacyMedia:
        id = "media"
        company_id = "company"
        entity_type = "package"
        entity_id = "package"
        asset_kind = "hero"
        usage = None
        storage_url = "https://example.test/image.jpg"
        alt_text = None
        sort_order = 0
        is_active = True
        created_at = None
        updated_at = None

    payload = _media_asset_dict(LegacyMedia())
    assert payload["id"] == "media"
    assert "case_id" not in payload
