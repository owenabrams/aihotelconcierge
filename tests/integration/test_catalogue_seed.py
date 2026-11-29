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
"""Startup catalogue seed from ``tour_catalogue.json`` (Stream A, Task 9).

Verifies ``app.db.seed_catalogue_from_json``:

- an empty DB is seeded with every package from the JSON catalogue;
- a second call is idempotent (returns ``0``, no duplicate rows);
- seeded package ids match the JSON file verbatim, so existing proposals that
  reference package ids by string still resolve via ``catalogue_db``;
- the ``PackageLodgeORM`` join rows + ``LodgeORM`` rows are consistent with
  ``load_catalogue_from_db`` / ``get_packages_from_db`` (lodge order, nights,
  park).

Runs against a fresh tmp-file sqlite DB per test (async, pytest-asyncio),
mirroring ``tests/unit/test_repository.py``'s ``db_url`` fixture pattern.
"""

from __future__ import annotations

import json
import uuid
from pathlib import Path

import pytest
from sqlalchemy import func, select

from app.admin_models import LodgeORM, PackageLodgeORM, TourPackageORM
from app.catalogue_db import (
    get_discovery_packages_from_db,
    get_package_from_db,
    get_packages_from_db,
)
from app.db import (
    _backfill_country_columns,
    create_all_tables,
    ensure_default_company,
    get_engine,
    get_session_factory,
    seed_catalogue_from_json,
    session_scope,
)
from app.settings import get_settings
from app.tools.package_matcher import TripPreferencesInput, rank_packages

_CATALOGUE_PATH = Path(__file__).resolve().parents[2] / "app" / "profiles" / "tour_catalogue.json"


@pytest.fixture
async def db_url(tmp_path) -> str:
    """A fresh sqlite+aiosqlite URL backed by a tmp file, with tables created."""
    path = tmp_path / f"test_{uuid.uuid4().hex}.db"
    url = f"sqlite+aiosqlite:///{path}"
    await create_all_tables(url)
    return url


def _json_package_ids() -> list[str]:
    catalogue = json.loads(_CATALOGUE_PATH.read_text(encoding="utf-8"))
    return [p["id"] for p in catalogue["packages"]]


def _json_package(pkg_id: str) -> dict:
    catalogue = json.loads(_CATALOGUE_PATH.read_text(encoding="utf-8"))
    return next(p for p in catalogue["packages"] if p["id"] == pkg_id)


async def test_seed_populates_all_packages_from_json(db_url: str) -> None:
    factory = get_session_factory(db_url)
    async with factory() as session:
        # The seed expects the default company to exist (FK target); the
        # FastAPI lifespan runs ensure_default_company first, so do the same.
        await ensure_default_company(session)
        count = await seed_catalogue_from_json(session)

    assert count == 8
    assert count == len(_json_package_ids())

    factory = get_session_factory(db_url)
    async with factory() as session:
        n_packages = await session.scalar(select(func.count()).select_from(TourPackageORM))
        n_lodges = await session.scalar(select(func.count()).select_from(LodgeORM))
        n_joins = await session.scalar(select(func.count()).select_from(PackageLodgeORM))

    assert n_packages == 8
    # 18 unique lodges across the catalogue, 18 package<->lodge join rows.
    assert n_lodges == 18
    assert n_joins == 18


async def test_seed_package_ids_match_json_verbatim(db_url: str) -> None:
    factory = get_session_factory(db_url)
    async with factory() as session:
        await ensure_default_company(session)
        await seed_catalogue_from_json(session)
        result = await session.execute(select(TourPackageORM).order_by(TourPackageORM.id))
        rows = result.scalars().all()

    seeded_ids = [row.id for row in rows]
    assert seeded_ids == sorted(_json_package_ids())
    # Spot-check a known id is preserved exactly (proposals resolve by string).
    assert any(row.id == "tz-serengeti-budget-camping-6d" for row in rows)
    # company_id is the configured default tenant.
    assert {row.company_id for row in rows} == {get_settings().DEFAULT_COMPANY_ID}


async def test_seed_is_idempotent(db_url: str) -> None:
    factory = get_session_factory(db_url)
    async with factory() as session:
        await ensure_default_company(session)
        first = await seed_catalogue_from_json(session)

    factory = get_session_factory(db_url)
    async with factory() as session:
        second = await seed_catalogue_from_json(session)
        n_packages = await session.scalar(select(func.count()).select_from(TourPackageORM))
        n_lodges = await session.scalar(select(func.count()).select_from(LodgeORM))
        n_joins = await session.scalar(select(func.count()).select_from(PackageLodgeORM))

    assert first == 8
    assert second == 0
    assert n_packages == 8
    assert n_lodges == 18
    assert n_joins == 18


async def test_seed_checklist_extras_and_defaults_round_trip(db_url: str) -> None:
    """Packages without JSON keys get safe defaults; the two gorilla packages
    carry their ``pre_departure_checklist_extras`` verbatim into the column."""
    factory = get_session_factory(db_url)
    async with factory() as session:
        await ensure_default_company(session)
        await seed_catalogue_from_json(session)

        camping = await session.get(TourPackageORM, "tz-serengeti-budget-camping-6d")
        gorilla = await session.get(TourPackageORM, "ug-bwindi-gorilla-classic-5d")

    assert camping is not None and gorilla is not None
    # No `excludes` / `maps_places` keys in the JSON -> empty/None defaults.
    assert camping.excludes == []
    assert camping.maps_places is None
    assert camping.pre_departure_checklist_extras == []
    # availability.default_slots_per_month flows into the column.
    assert camping.default_slots_per_month == 10
    # Gorilla package carries its checklist extra verbatim.
    assert (
        gorilla.pre_departure_checklist_extras
        == _json_package(gorilla.id)["pre_departure_checklist_extras"]
    )


async def test_seed_reconstructs_catalogue_via_db_bridge(db_url: str) -> None:
    """The seeded rows read back through ``catalogue_db`` as the exact dict
    shape the agent tool chain consumes — lodge order, nights, and park all
    preserved, so re-pointing the tools at the DB is a drop-in replacement."""
    company_id = get_settings().DEFAULT_COMPANY_ID
    factory = get_session_factory(db_url)
    async with factory() as session:
        await ensure_default_company(session)
        await seed_catalogue_from_json(session)

        packages = await get_packages_from_db(company_id, session)
        discovery_packages = await get_discovery_packages_from_db(company_id, session)
        camping = await get_package_from_db("tz-serengeti-budget-camping-6d", session)

    # Legacy JSON seed rows are excluded from offers, but discovery can show
    # all active preliminary options without using static JSON as a fallback.
    assert packages == []
    assert [package["id"] for package in discovery_packages] == _json_package_ids()
    assert camping is not None
    assert camping["itinerary_status"] == "needs_review"
    src = _json_package("tz-serengeti-budget-camping-6d")
    # Lodge order matches the JSON array (sort_order = array position).
    assert [lod["id"] for lod in camping["lodges"]] == [lod["id"] for lod in src["lodges"]]
    # nights + park carried through the join + lodge rows.
    for got, want in zip(camping["lodges"], src["lodges"], strict=True):
        assert got["nights"] == want["nights"]
        assert got["park"] == want["park"]
        assert got["name"] == want["name"]
    assert camping["price_usd"] == src["price_usd"]
    assert camping["itinerary"] == []
    assert (
        camping["availability"]["default_slots_per_month"]
        == src["availability"]["default_slots_per_month"]
    )


async def test_seed_skips_when_packages_already_present(db_url: str) -> None:
    """If any tour package row already exists (e.g. an admin added one), the
    seed must not clobber the table — it returns 0 and inserts nothing."""
    factory = get_session_factory(db_url)
    async with factory() as session:
        await ensure_default_company(session)
        # Manually insert a single package so the table is non-empty.
        session.add(
            TourPackageORM(
                id="manual-pkg",
                company_id=get_settings().DEFAULT_COMPANY_ID,
                name="Manual Package",
                tier="classic",
                duration_days=3,
                parks=["Serengeti"],
                price_usd=1000.0,
            )
        )
        await session.commit()
        count = await seed_catalogue_from_json(session)
        n_packages = await session.scalar(select(func.count()).select_from(TourPackageORM))

    assert count == 0
    # Only the manually-inserted package remains; the JSON was not seeded.
    assert n_packages == 1


async def test_needs_review_package_is_rejected_for_new_proposal(api_client) -> None:
    """Legacy catalogue rows remain readable but cannot back a new offer."""
    created = await api_client.post(
        "/api/cases", json={"name": "Review Gate", "email": "review@example.com"}
    )
    case_id = created.json()["case"]["id"]
    lead = await api_client.post(
        f"/internal/cases/{case_id}/lead",
        json={"name": "Review Gate", "email": "review@example.com", "party_size": 2},
        headers={"Authorization": "Bearer test-internal-token"},
    )
    assert lead.status_code == 200

    proposal = await api_client.post(
        f"/internal/cases/{case_id}/proposals",
        json={
            "package_id": "tz-serengeti-budget-camping-6d",
            "party_size": 2,
            "month": "jul",
        },
        headers={"Authorization": "Bearer test-internal-token"},
    )

    assert proposal.status_code == 400
    assert "not published" in proposal.json()["detail"]


async def test_lifespan_seeds_catalogue_on_startup(api_client) -> None:
    """The FastAPI lifespan wires ``seed_catalogue_from_json`` after
    ``ensure_default_company``; starting the app (the ``api_client`` fixture
    runs the lifespan) must leave the catalogue populated and resolvable by id
    via the DB bridge — so proposals referencing a JSON package id by string
    resolve once the app re-points at the DB."""
    async with session_scope() as session:
        n_packages = await session.scalar(select(func.count()).select_from(TourPackageORM))
        camping = await get_package_from_db("tz-serengeti-budget-camping-6d", session)

    assert n_packages == 8
    assert camping is not None
    assert camping["id"] == "tz-serengeti-budget-camping-6d"
    # Startup refreshes Zuri's discovery cache from the active DB projection.
    matches = rank_packages(TripPreferencesInput(), top_n=10)
    assert [match.package["id"] for match in matches] == _json_package_ids()
    assert {match.discovery_status for match in matches} == {"preliminary"}
    assert all(match.preliminary_message for match in matches)
    # Second startup is idempotent: the api_client fixture started the app once;
    # re-seeding against the same DB yields no new rows (count stays 8).
    async with session_scope() as session:
        count = await seed_catalogue_from_json(session)
    assert count == 0


async def test_seed_backfills_country_on_packages_and_lodges(db_url: str) -> None:
    """`seed_catalogue_from_json` uses `app.tools.geo` to fill `country` on
    every freshly-seeded package/lodge — see item 2 of the four-part
    follow-up: neither table had a queryable country field before this."""
    factory = get_session_factory(db_url)
    async with factory() as session:
        await ensure_default_company(session)
        await seed_catalogue_from_json(session)

        serengeti_pkg = await session.get(TourPackageORM, "tz-serengeti-budget-camping-6d")
        kenya_pkg = await session.get(TourPackageORM, "ke-masai-mara-classic-6d")
        rwanda_pkg = await session.get(TourPackageORM, "rw-volcanoes-luxury-4d")

    assert serengeti_pkg is not None
    assert serengeti_pkg.country == "Tanzania"
    assert kenya_pkg is not None
    assert kenya_pkg.country == "Kenya"
    assert rwanda_pkg is not None
    assert rwanda_pkg.country == "Rwanda"

    async with factory() as session:
        result = await session.execute(select(LodgeORM))
        lodges = result.scalars().all()

    # Every seeded lodge's park is in app.tools.geo's lookup table, so every
    # lodge should have been backfilled — none should be left NULL.
    assert lodges
    assert all(lodge.country is not None for lodge in lodges)


async def test_backfill_country_columns_fills_pre_existing_null_rows(db_url: str) -> None:
    """`_backfill_country_columns` (run once on every `create_all_tables`
    startup) is what makes the country fix apply to a *pre-existing*
    long-lived deployment's already-seeded catalogue, not just brand-new
    databases — `seed_catalogue_from_json` never re-runs once a table is
    non-empty, so without this helper those rows would keep `country IS NULL`
    forever."""
    factory = get_session_factory(db_url)
    async with factory() as session:
        await ensure_default_company(session)
        await seed_catalogue_from_json(session)
        # Simulate "pre-existing rows from before the country column existed"
        # by wiping country back to NULL after the normal seed backfill ran.
        await session.execute(TourPackageORM.__table__.update().values(country=None))
        await session.execute(LodgeORM.__table__.update().values(country=None))
        await session.commit()

        pkg = await session.get(TourPackageORM, "ug-bwindi-gorilla-classic-5d")
        assert pkg is not None
        assert pkg.country is None

    engine = get_engine(db_url)
    await _backfill_country_columns(engine)

    async with factory() as session:
        pkg = await session.get(TourPackageORM, "ug-bwindi-gorilla-classic-5d")
        assert pkg is not None
        assert pkg.country == "Uganda"

        result = await session.execute(select(LodgeORM))
        lodges = result.scalars().all()

    assert all(lodge.country is not None for lodge in lodges)


async def test_backfill_country_columns_is_idempotent_and_leaves_set_values_alone(
    db_url: str,
) -> None:
    """A second run is a no-op: rows with `country` already set (whether from
    the seeder or an admin edit) are untouched, and rows still `NULL` (an
    unrecognized park) stay `NULL` rather than being overwritten with a
    guess."""
    factory = get_session_factory(db_url)
    async with factory() as session:
        await ensure_default_company(session)
        await seed_catalogue_from_json(session)

    engine = get_engine(db_url)
    await _backfill_country_columns(engine)  # first run: no-op, already seeded
    await _backfill_country_columns(engine)  # second run: still a no-op

    async with factory() as session:
        pkg = await session.get(TourPackageORM, "ke-masai-mara-luxury-8d")
        assert pkg is not None
        assert pkg.country == "Kenya"

