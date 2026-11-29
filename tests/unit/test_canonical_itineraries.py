"""Unit tests for canonical package itineraries and automated self-healing."""
from __future__ import annotations

import pytest
from sqlalchemy import select

from app.admin_models import CompanyORM, PackageItineraryDayORM, TourPackageORM
from app.db import (
    create_all_tables,
    ensure_canonical_package_itineraries,
    ensure_default_company,
    get_engine,
    seed_catalogue_from_json,
    session_scope,
)


@pytest.fixture
async def fresh_db(tmp_path):
    url = f"sqlite+aiosqlite:///{tmp_path / 'test_itineraries.db'}"
    await create_all_tables(url)
    async with session_scope(url) as session:
        await ensure_default_company(session)
    yield url
    await get_engine(url).dispose()
    get_engine.cache_clear()


async def test_canonical_itineraries_seeded_and_published_on_fresh_db(fresh_db) -> None:
    async with session_scope(fresh_db) as session:
        # 1. Seeding catalogue automatically triggers canonical itinerary population
        seeded_count = await seed_catalogue_from_json(session)
        assert seeded_count == 8

        packages = (await session.execute(select(TourPackageORM).order_by(TourPackageORM.id))).scalars().all()
        assert len(packages) == 8

        for pkg in packages:
            assert pkg.itinerary_status == "published", f"{pkg.id} should be published"
            assert pkg.duration_days > 1, f"{pkg.id} duration should be multi-day"

            days = (
                await session.execute(
                    select(PackageItineraryDayORM)
                    .where(PackageItineraryDayORM.package_id == pkg.id)
                    .order_by(PackageItineraryDayORM.day_number)
                )
            ).scalars().all()

            assert len(days) == pkg.duration_days, f"{pkg.id} days count mismatch"
            day_nums = [d.day_number for d in days]
            assert day_nums == list(range(1, pkg.duration_days + 1)), f"{pkg.id} days should be contiguous"

            for day in days:
                assert day.headline, f"{pkg.id} day {day.day_number} missing headline"
                assert day.description, f"{pkg.id} day {day.day_number} missing description"


async def test_canonical_itineraries_idempotent(fresh_db) -> None:
    async with session_scope(fresh_db) as session:
        await seed_catalogue_from_json(session)

        # Running ensure_canonical_package_itineraries again should be a no-op
        updated = await ensure_canonical_package_itineraries(session)
        assert updated == 0

        # Verify days are not duplicated
        packages = (await session.execute(select(TourPackageORM))).scalars().all()
        for pkg in packages:
            days = (
                await session.execute(
                    select(PackageItineraryDayORM)
                    .where(PackageItineraryDayORM.package_id == pkg.id)
                )
            ).scalars().all()
            assert len(days) == pkg.duration_days
