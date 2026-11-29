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
"""Unit tests for `app/memoir.py::_build_route_waypoints` (design plan Phase 1).

Covers the three waypoint data sources, in priority order:

1. `case.location_trail` GPS breadcrumbs (>= 2 points).
2. The booked package's lodge/park waypoints (via a real `AdminRepository`
   against a fresh tmp-file sqlite DB, mirroring
   `tests/integration/test_catalogue_seed.py`'s `db_url` fixture pattern),
   including the `park_center()` fallback when a lodge has no coordinates.
3. Photo waypoints from sightings with their own GPS fix (media storage is
   monkeypatched, no real file I/O / GCS access).
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

import pytest

from app.admin_models import CompanyORM
from app.admin_repo import AdminRepository
from app.db import create_all_tables, get_session_factory
from app.memoir import _build_route_waypoints
from app.state_schema import (
    ClientProfile,
    ProposalRecord,
    SafariCase,
    SightingPhoto,
    SightingRecord,
)

pytestmark = pytest.mark.asyncio


@pytest.fixture
async def db_url(tmp_path) -> str:
    """A fresh sqlite+aiosqlite URL backed by a tmp file, with tables created."""
    path = tmp_path / f"test_{uuid.uuid4().hex}.db"
    url = f"sqlite+aiosqlite:///{path}"
    await create_all_tables(url)
    async with get_session_factory(url)() as session:
        session.add(CompanyORM(id="default", name="Default", slug="default"))
        await session.commit()
    return url


def _case(**overrides) -> SafariCase:
    base = {
        "user_id": "user-1",
        "client": ClientProfile(name="Amara Okafor", email="amara@example.com"),
    }
    base.update(overrides)
    return SafariCase(**base)


def _proposal(package_id: str) -> ProposalRecord:
    return ProposalRecord(
        version=1,
        package_id=package_id,
        price_usd=4200.0,
        html_artifact_id="proposal-v1",
        token="tok-1",
    )


def _sighting(sid: str, *, lat: float | None, lng: float | None, photo: SightingPhoto | None = None):
    return SightingRecord(
        id=sid,
        captured_at=datetime(2026, 7, 5, 9, 0, tzinfo=timezone.utc),
        lat=lat,
        lng=lng,
        photo=photo,
    )


# --- Trail priority ----------------------------------------------------------


async def test_trail_used_when_at_least_two_points(db_url: str):
    factory = get_session_factory(db_url)
    async with factory() as session:
        case = _case(
            location_trail=[
                {"lat": -2.35, "lng": 34.85, "ts": "2026-07-01T09:00:00Z"},
                {"lat": -3.20, "lng": 35.50, "ts": "2026-07-02T09:00:00Z"},
                {"lat": -3.60, "lng": 35.82, "ts": "2026-07-03T09:00:00Z"},
            ]
        )
        waypoints = await _build_route_waypoints(case, [], session)

    assert [(round(w.lat, 2), round(w.lng, 2)) for w in waypoints] == [
        (-2.35, 34.85),
        (-3.2, 35.5),
        (-3.6, 35.82),
    ]
    # Trail waypoints are ordered by timestamp, not insertion order.
    assert waypoints[0].lat == -2.35


async def test_trail_points_sorted_by_timestamp_even_if_unordered(db_url: str):
    factory = get_session_factory(db_url)
    async with factory() as session:
        case = _case(
            location_trail=[
                {"lat": -3.60, "lng": 35.82, "ts": "2026-07-03T09:00:00Z"},
                {"lat": -2.35, "lng": 34.85, "ts": "2026-07-01T09:00:00Z"},
            ]
        )
        waypoints = await _build_route_waypoints(case, [], session)

    assert waypoints[0].lat == -2.35
    assert waypoints[1].lat == -3.60


async def test_trail_points_missing_coordinates_are_skipped(db_url: str):
    factory = get_session_factory(db_url)
    async with factory() as session:
        case = _case(
            location_trail=[
                {"lat": -2.35, "lng": 34.85, "ts": "2026-07-01T09:00:00Z"},
                {"lat": None, "lng": None, "ts": "2026-07-02T09:00:00Z"},
                {"lat": -3.60, "lng": 35.82, "ts": "2026-07-03T09:00:00Z"},
            ]
        )
        waypoints = await _build_route_waypoints(case, [], session)

    assert len(waypoints) == 2


async def test_single_trail_point_falls_back_to_lodges(db_url: str):
    """A trail with < _MIN_TRAIL_POINTS_FOR_ROUTE points is not usable alone."""
    factory = get_session_factory(db_url)
    async with factory() as session:
        repo = AdminRepository(session)
        pkg = await repo.create_package(
            company_id="default", name="Test Safari", tier="standard",
            duration_days=5, parks=["Serengeti"], price_usd=4000.0,
        )
        lodge = await repo.create_lodge(
            company_id="default", name="Serengeti Camp", park="serengeti",
            nightly_rate_usd=300.0,
        )
        await repo.set_package_lodges(pkg.id, [{"lodge_id": lodge.id, "nights": 3, "sort_order": 0}])

        case = _case(
            location_trail=[{"lat": -9.0, "lng": 9.0, "ts": "2026-07-01T09:00:00Z"}],
            proposals=[_proposal(pkg.id)],
        )
        waypoints = await _build_route_waypoints(case, [], session)

    assert len(waypoints) == 1
    assert waypoints[0].label == "Serengeti Camp"


# --- Lodge/park fallback ------------------------------------------------------


async def test_lodge_waypoints_use_own_coordinates_when_set(db_url: str):
    factory = get_session_factory(db_url)
    async with factory() as session:
        repo = AdminRepository(session)
        pkg = await repo.create_package(
            company_id="default", name="Test Safari", tier="standard",
            duration_days=5, parks=["Serengeti"], price_usd=4000.0,
        )
        lodge = await repo.create_lodge(
            company_id="default", name="Custom Camp", park="serengeti",
            nightly_rate_usd=300.0, location_lat=-1.111, location_lng=33.222,
        )
        await repo.set_package_lodges(pkg.id, [{"lodge_id": lodge.id, "nights": 2, "sort_order": 0}])

        case = _case(proposals=[_proposal(pkg.id)])
        waypoints = await _build_route_waypoints(case, [], session)

    assert len(waypoints) == 1
    assert waypoints[0].lat == -1.111
    assert waypoints[0].lng == 33.222
    assert waypoints[0].day == 1


async def test_lodge_waypoints_fall_back_to_park_center_when_no_coordinates(db_url: str):
    factory = get_session_factory(db_url)
    async with factory() as session:
        repo = AdminRepository(session)
        pkg = await repo.create_package(
            company_id="default", name="Test Safari", tier="standard",
            duration_days=5, parks=["Serengeti"], price_usd=4000.0,
        )
        # No location_lat/location_lng set — mirrors seed_catalogue_from_json.
        lodge = await repo.create_lodge(
            company_id="default", name="Serengeti Camp", park="serengeti",
            nightly_rate_usd=300.0,
        )
        await repo.set_package_lodges(pkg.id, [{"lodge_id": lodge.id, "nights": 2, "sort_order": 0}])

        case = _case(proposals=[_proposal(pkg.id)])
        waypoints = await _build_route_waypoints(case, [], session)

    assert len(waypoints) == 1
    assert waypoints[0].lat == -2.3333
    assert waypoints[0].lng == 34.8333
    assert waypoints[0].label == "Serengeti Camp"


async def test_lodge_waypoints_ordered_by_sort_order_with_advancing_day(db_url: str):
    factory = get_session_factory(db_url)
    async with factory() as session:
        repo = AdminRepository(session)
        pkg = await repo.create_package(
            company_id="default", name="Test Safari", tier="standard",
            duration_days=6, parks=["Serengeti", "Ngorongoro Crater"], price_usd=4000.0,
        )
        lodge_a = await repo.create_lodge(
            company_id="default", name="Camp Alpha", park="serengeti", nightly_rate_usd=300.0,
        )
        lodge_b = await repo.create_lodge(
            company_id="default", name="Camp Bravo", park="ngorongoro crater", nightly_rate_usd=300.0,
        )
        # Insert out of sort order to prove ordering comes from sort_order, not creation order.
        await repo.set_package_lodges(
            pkg.id,
            [
                {"lodge_id": lodge_b.id, "nights": 2, "sort_order": 1},
                {"lodge_id": lodge_a.id, "nights": 3, "sort_order": 0},
            ],
        )

        case = _case(proposals=[_proposal(pkg.id)])
        waypoints = await _build_route_waypoints(case, [], session)

    assert [w.label for w in waypoints] == ["Camp Alpha", "Camp Bravo"]
    assert waypoints[0].day == 1
    assert waypoints[1].day == 4  # day 1 + 3 nights


async def test_inactive_lodge_is_skipped(db_url: str):
    factory = get_session_factory(db_url)
    async with factory() as session:
        repo = AdminRepository(session)
        pkg = await repo.create_package(
            company_id="default", name="Test Safari", tier="standard",
            duration_days=5, parks=["Serengeti"], price_usd=4000.0,
        )
        lodge = await repo.create_lodge(
            company_id="default", name="Retired Camp", park="serengeti", nightly_rate_usd=300.0,
            is_active=False,
        )
        await repo.set_package_lodges(pkg.id, [{"lodge_id": lodge.id, "nights": 2, "sort_order": 0}])

        case = _case(proposals=[_proposal(pkg.id)])
        waypoints = await _build_route_waypoints(case, [], session)

    assert waypoints == []


async def test_missing_package_yields_no_waypoints(db_url: str):
    factory = get_session_factory(db_url)
    async with factory() as session:
        case = _case(proposals=[_proposal("does-not-exist")])
        waypoints = await _build_route_waypoints(case, [], session)

    assert waypoints == []


async def test_no_trail_and_no_proposals_yields_no_waypoints(db_url: str):
    factory = get_session_factory(db_url)
    async with factory() as session:
        case = _case()
        waypoints = await _build_route_waypoints(case, [], session)

    assert waypoints == []


# --- Photo waypoints ----------------------------------------------------------


async def test_photo_sightings_appended_after_lodge_waypoints(db_url: str, monkeypatch):
    class _FakeMediaStorage:
        async def get(self, case_id: str, artifact_id: str):
            return b"fake-jpeg-bytes", "image/jpeg"

    def fake_get_media_storage():
        return _FakeMediaStorage()

    monkeypatch.setattr("app.adapters.media.get_media_storage", fake_get_media_storage)

    factory = get_session_factory(db_url)
    async with factory() as session:
        repo = AdminRepository(session)
        pkg = await repo.create_package(
            company_id="default", name="Test Safari", tier="standard",
            duration_days=5, parks=["Serengeti"], price_usd=4000.0,
        )
        lodge = await repo.create_lodge(
            company_id="default", name="Camp Alpha", park="serengeti", nightly_rate_usd=300.0,
        )
        await repo.set_package_lodges(pkg.id, [{"lodge_id": lodge.id, "nights": 2, "sort_order": 0}])

        photo = SightingPhoto(artifact_id="photo-1", content_type="image/jpeg", size_bytes=1234)
        sighting = _sighting("s1", lat=-1.4, lng=35.0, photo=photo)

        case = _case(proposals=[_proposal(pkg.id)])
        waypoints = await _build_route_waypoints(case, [sighting], session)

    assert len(waypoints) == 2
    assert waypoints[0].label == "Camp Alpha"
    assert waypoints[1].lat == -1.4
    assert waypoints[1].lng == 35.0
    # next_day continues from the last waypoint's own day + 1 (not nights),
    # per _build_route_waypoints' `next_day = waypoints[-1].day + 1` rule.
    assert waypoints[1].day == 2
    assert waypoints[1].photo_bytes == b"fake-jpeg-bytes"


async def test_sightings_without_gps_or_photo_are_not_waypoints(db_url: str):
    factory = get_session_factory(db_url)
    async with factory() as session:
        no_gps = _sighting("s1", lat=None, lng=None)
        no_photo = SightingRecord(
            id="s2",
            captured_at=datetime(2026, 7, 5, 9, 0, tzinfo=timezone.utc),
            lat=-1.0,
            lng=35.0,
            photo=None,
        )
        case = _case()
        waypoints = await _build_route_waypoints(case, [no_gps, no_photo], session)

    assert waypoints == []


async def test_media_storage_failure_degrades_to_no_photo_bytes(db_url: str, monkeypatch):
    """A broken media adapter must not prevent the waypoint from being built."""

    def fake_get_media_storage():
        raise RuntimeError("media storage misconfigured")

    monkeypatch.setattr("app.adapters.media.get_media_storage", fake_get_media_storage)

    factory = get_session_factory(db_url)
    async with factory() as session:
        photo = SightingPhoto(artifact_id="photo-1", content_type="image/jpeg", size_bytes=1234)
        sighting = _sighting("s1", lat=-1.4, lng=35.0, photo=photo)
        case = _case()
        waypoints = await _build_route_waypoints(case, [sighting], session)

    assert len(waypoints) == 1
    assert waypoints[0].photo_bytes is None
