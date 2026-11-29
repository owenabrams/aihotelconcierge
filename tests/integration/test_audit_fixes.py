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
"""Integration coverage for the all-audit-fixes backend features:

  A) Trip-day-scoped POIs and crowdsourced trails (``current_day`` filtering)
  B) Operator safety notices (urgency-coded, expiring catalogue entity)
  C) Route conditions by recency (green/amber/red freshness per package)
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app.db import CaseRepository, session_scope
from app.settings import get_settings
from app.state_schema import (
    AggregatedTrailPointORM,
    BookingSnapshot,
    ItineraryDaySnapshot,
    _new_id,
)

from .conftest import internal_headers

pytestmark = pytest.mark.asyncio

NOW = datetime.now(timezone.utc)
TRAIL_PACKAGE = "pkg-audit-trail-test"


# ---------------------------------------------------------------------------
# Shared seeding helpers
# ---------------------------------------------------------------------------


async def _create_park(api_client, *, name: str, slug: str) -> str:
    resp = await api_client.post(
        "/api/admin/catalogue/parks", json={"name": name, "slug": slug}
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["id"]


async def _create_and_publish(api_client, entity_path: str, payload: dict) -> str:
    created = (await api_client.post(entity_path, json=payload)).json()
    eid = created["id"]
    for action in ("submit", "approve", "publish"):
        resp = await api_client.post(f"{entity_path}/{eid}/actions/{action}", json={})
        assert resp.status_code == 200, resp.text
    return eid


async def _seed_case_with_itinerary(
    api_client, *, package_id: str, parks: list[str], name: str = "Nia"
) -> str:
    """Create a case whose booking has one itinerary day per park name."""
    resp = await api_client.post(
        "/api/cases", json={"name": name, "email": f"{name.lower()}@example.com"}
    )
    assert resp.status_code == 200, resp.text
    case_id = resp.json()["case"]["id"]
    async with session_scope() as session:
        repo = CaseRepository(session)
        case = await repo.get(case_id)
        assert case is not None
        days = [
            ItineraryDaySnapshot(day_number=i + 1, location=park)
            for i, park in enumerate(parks)
        ]
        booking = BookingSnapshot(
            proposal_version=1,
            package_id=package_id,
            price_usd=1000.0,
            itinerary=days,
        )
        await repo.save(case.model_copy(update={"booking": booking}))
    return case_id


async def _seed_trail_points(rows: list[dict]) -> None:
    async with session_scope() as session:
        for row in rows:
            session.add(AggregatedTrailPointORM(id=_new_id(), created_at=NOW, **row))
        await session.commit()


# ---------------------------------------------------------------------------
# Feature B: operator safety notices — CRUD + projection + permission
# ---------------------------------------------------------------------------


async def test_notice_crud_create_get_list_update(api_client) -> None:
    park_id = await _create_park(api_client, name="Tarangire", slug="tarangire")

    created = (
        await api_client.post(
            "/api/admin/catalogue/notices",
            json={
                "name": "River Crossing Closed",
                "park_id": park_id,
                "category_slug": "notice",
                "description": "Seasonal flooding has closed the main crossing.",
                "urgency": "danger",
                "tags": ["seasonal"],
                "location": {"type": "Point", "coordinates": [36.0, -4.0]},
                "location_precision": "approximate",
                "is_sensitive": False,
            },
        )
    )
    assert created.status_code == 200, created.text
    body = created.json()
    assert body["kind"] == "notice"
    assert body["urgency"] == "danger"
    assert body["status"] == "draft"
    notice_id = body["id"]

    # GET single
    fetched = await api_client.get(f"/api/admin/catalogue/notices/{notice_id}")
    assert fetched.status_code == 200
    assert fetched.json()["id"] == notice_id

    # LIST
    listed = await api_client.get("/api/admin/catalogue/notices")
    assert listed.status_code == 200
    assert any(item["id"] == notice_id for item in listed.json()["items"])

    # UPDATE (draft is editable)
    updated = await api_client.put(
        f"/api/admin/catalogue/notices/{notice_id}",
        json={"urgency": "warning", "description": "Crossing reopening soon."},
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["urgency"] == "warning"
    assert updated.json()["description"] == "Crossing reopening soon."


async def test_notice_create_rejects_invalid_urgency(api_client) -> None:
    resp = await api_client.post(
        "/api/admin/catalogue/notices",
        json={"name": "Bad Urgency", "urgency": "critical"},
    )
    assert resp.status_code == 422


async def test_notice_routes_require_curate_notices_permission(api_client) -> None:
    import app.fast_api_app as api_module
    from app.auth import Principal

    company_id = get_settings().DEFAULT_COMPANY_ID

    # A principal with only the generic catalogue:curate grant must NOT reach
    # the notice CRUD routes — notices need the dedicated curate_notices grant.
    only_curate = Principal(
        uid="curator", email=None, is_staff=True, company_id=company_id,
        permissions=frozenset({"catalogue:curate"}),
    )
    api_module.app.dependency_overrides[api_module.require_staff] = lambda: only_curate
    try:
        assert (await api_client.get("/api/admin/catalogue/notices")).status_code == 403
        assert (
            await api_client.post(
                "/api/admin/catalogue/notices", json={"name": "X", "urgency": "info"}
            )
        ).status_code == 403
    finally:
        api_module.app.dependency_overrides.clear()

    # The dedicated grant is sufficient.
    notice_curator = Principal(
        uid="notice-curator", email=None, is_staff=True, company_id=company_id,
        permissions=frozenset({"catalogue:curate_notices"}),
    )
    api_module.app.dependency_overrides[api_module.require_staff] = lambda: notice_curator
    try:
        assert (await api_client.get("/api/admin/catalogue/notices")).status_code == 200
    finally:
        api_module.app.dependency_overrides.clear()


async def test_published_notices_projected_with_urgency_and_expiry(api_client) -> None:
    park_id = await _create_park(api_client, name="Serengeti", slug="serengeti-notice")
    expires = (NOW + timedelta(days=2)).isoformat()
    await _create_and_publish(
        api_client,
        "/api/admin/catalogue/notices",
        {
            "name": "Flash Flood Warning",
            "park_id": park_id,
            "urgency": "danger",
            "expires_at": expires,
            "location": {"type": "Point", "coordinates": [34.8, -2.3]},
            "location_precision": "approximate",
        },
    )
    case = (await api_client.post("/api/cases", json={"name": "P", "email": "p@example.com"})).json()["case"]
    resp = await api_client.get(f"/api/cases/{case['id']}/points-of-interest")
    assert resp.status_code == 200
    notice = next(
        item for item in resp.json()["points_of_interest"] if item["category"] == "notice"
    )
    assert notice["urgency"] == "danger"
    assert notice["expires_at"] is not None


async def test_case_notices_are_privacy_projected_and_day_scoped(api_client) -> None:
    park_id = await _create_park(api_client, name="Notice Serengeti", slug="notice-serengeti")
    await _create_and_publish(
        api_client,
        "/api/admin/catalogue/notices",
        {
            "name": "Published ranger warning",
            "park_id": park_id,
            "urgency": "warning",
            "location": {"type": "Point", "coordinates": [34.8, -2.3]},
            "location_precision": "withheld",
            "is_sensitive": True,
        },
    )
    case_id = await _seed_case_with_itinerary(
        api_client, package_id="pkg-notice-projection", parks=["Notice Serengeti"]
    )
    response = await api_client.get(f"/api/cases/{case_id}/notices?current_day=1")
    assert response.status_code == 200, response.text
    notices = response.json()["notices"]
    assert len(notices) == 1
    assert notices[0]["lat"] is None and notices[0]["lng"] is None
    assert notices[0]["location_precision"] == "withheld"
    assert "is_sensitive" not in notices[0]
    assert (await api_client.get(f"/api/cases/{case_id}/notices?current_day=2")).json() == {"notices": []}


async def test_expired_published_notice_auto_archived_and_hidden(api_client) -> None:
    park_id = await _create_park(api_client, name="Manyara", slug="manyara-notice")
    # Publish a notice whose expiry is already in the past.
    notice_id = await _create_and_publish(
        api_client,
        "/api/admin/catalogue/notices",
        {
            "name": "Old Road Closure",
            "park_id": park_id,
            "urgency": "warning",
            "expires_at": (NOW - timedelta(days=1)).isoformat(),
        },
    )

    # The read-time guard hides it even before the cron archiving pass.
    case = (await api_client.post("/api/cases", json={"name": "Q", "email": "q@example.com"})).json()["case"]
    projection = (await api_client.get(f"/api/cases/{case['id']}/points-of-interest")).json()
    assert not any(item["id"] == notice_id for item in projection["points_of_interest"])

    # The cron publish-due pass auto-archives the expired notice.
    resp = await api_client.post("/internal/catalogue/publish-due", headers=internal_headers())
    assert resp.status_code == 200, resp.text

    fetched = await api_client.get(f"/api/admin/catalogue/notices/{notice_id}")
    assert fetched.json()["status"] == "archived"
    assert fetched.json()["archived_at"] is not None


# ---------------------------------------------------------------------------
# Feature A: trip-day-scoped POIs and crowdsourced trails
# ---------------------------------------------------------------------------


async def test_points_of_interest_filtered_by_current_day(api_client) -> None:
    serengeti_id = await _create_park(api_client, name="Serengeti", slug="serengeti-poi")
    await _create_and_publish(
        api_client,
        "/api/admin/catalogue/pois",
        {
            "name": "Seronera Viewpoint",
            "park_id": serengeti_id,
            "category_slug": "viewpoint",
            "location": {"type": "Point", "coordinates": [34.8, -2.4]},
        },
    )
    case_id = await _seed_case_with_itinerary(
        api_client, package_id="pkg-poi-day-test", parks=["Serengeti", "Tarangire"]
    )

    # No day scope: the Serengeti POI is visible.
    all_pois = (await api_client.get(f"/api/cases/{case_id}/points-of-interest")).json()
    assert any(p["name"] == "Seronera Viewpoint" for p in all_pois["points_of_interest"])

    # Day 1 is in Serengeti -> POI visible.
    day1 = (
        await api_client.get(f"/api/cases/{case_id}/points-of-interest?current_day=1")
    ).json()
    assert any(p["name"] == "Seronera Viewpoint" for p in day1["points_of_interest"])

    # Day 2 is in Tarangire, which has no curated park -> no catalogue pins.
    day2 = (
        await api_client.get(f"/api/cases/{case_id}/points-of-interest?current_day=2")
    ).json()
    assert not any(p["name"] == "Seronera Viewpoint" for p in day2["points_of_interest"])


async def test_crowdsourced_trails_filtered_by_current_day(api_client) -> None:
    await _seed_trail_points(
        [
            {"package_id": TRAIL_PACKAGE, "park": "Serengeti", "lat": -2.3, "lng": 34.8, "recorded_at": NOW},
            {"package_id": TRAIL_PACKAGE, "park": "Tarangire", "lat": -4.0, "lng": 36.0, "recorded_at": NOW},
            {"package_id": TRAIL_PACKAGE, "park": "Tarangire", "lat": -4.1, "lng": 36.1, "recorded_at": NOW},
        ]
    )
    case_id = await _seed_case_with_itinerary(
        api_client, package_id=TRAIL_PACKAGE, parks=["Serengeti", "Tarangire"]
    )

    all_points = (await api_client.get(f"/api/cases/{case_id}/crowdsourced-trails")).json()
    assert len(all_points["points"]) == 3

    day1 = (
        await api_client.get(f"/api/cases/{case_id}/crowdsourced-trails?current_day=1")
    ).json()
    assert len(day1["points"]) == 1
    assert day1["points"][0]["lat"] == -2.3

    day2 = (
        await api_client.get(f"/api/cases/{case_id}/crowdsourced-trails?current_day=2")
    ).json()
    assert len(day2["points"]) == 2
    assert {p["lat"] for p in day2["points"]} == {-4.0, -4.1}


# ---------------------------------------------------------------------------
# Feature C: route conditions by recency
# ---------------------------------------------------------------------------


async def test_route_conditions_recency_buckets_and_current_day(api_client) -> None:
    green_ts = NOW - timedelta(hours=1)
    amber_ts = NOW - timedelta(hours=48)
    red_ts = NOW - timedelta(hours=100)
    await _seed_trail_points(
        [
            {"package_id": TRAIL_PACKAGE, "park": "Serengeti", "lat": -2.3, "lng": 34.8, "recorded_at": green_ts},
            {"package_id": TRAIL_PACKAGE, "park": "Serengeti", "lat": -2.4, "lng": 34.9, "recorded_at": amber_ts},
            {"package_id": TRAIL_PACKAGE, "park": "Serengeti", "lat": -2.5, "lng": 35.0, "recorded_at": red_ts},
            {"package_id": TRAIL_PACKAGE, "park": "Serengeti", "lat": -2.6, "lng": 35.1, "recorded_at": None},
        ]
    )
    case_id = await _seed_case_with_itinerary(
        api_client, package_id=TRAIL_PACKAGE, parks=["Serengeti", "Tarangire"]
    )

    conditions = (await api_client.get(f"/api/cases/{case_id}/route-conditions")).json()
    entries = conditions["conditions"]
    assert [e["day"] for e in entries] == [1, 2]
    for entry in entries:
        assert entry["green_count"] == 1
        assert entry["amber_count"] == 1
        assert entry["red_count"] == 2
        assert entry["package_id"] == TRAIL_PACKAGE
        # last_activity is the newest recorded_at (the green point, 1h ago).
        assert entry["last_activity"] is not None
        assert datetime.fromisoformat(entry["last_activity"]) >= amber_ts

    # current_day narrows to a single day entry.
    single = (
        await api_client.get(f"/api/cases/{case_id}/route-conditions?current_day=2")
    ).json()
    assert [e["day"] for e in single["conditions"]] == [2]


async def test_route_conditions_empty_without_booked_package(api_client) -> None:
    resp = await api_client.post("/api/cases", json={"name": "R", "email": "r@example.com"})
    case_id = resp.json()["case"]["id"]
    conditions = (await api_client.get(f"/api/cases/{case_id}/route-conditions")).json()
    assert conditions == {"conditions": []}
