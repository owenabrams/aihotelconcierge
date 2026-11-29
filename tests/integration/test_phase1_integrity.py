# Copyright 2026 Safari Client Onboarding
# SPDX-License-Identifier: Apache-2.0
"""Permanent regression guards for Phase 1 proposal, memoir, and story integrity."""

from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta, timezone

import pytest

from app.admin_models import CompanyORM
from app.db import create_all_tables, get_session_factory
from app.journey_story import build_journey_story
from app.memoir import _build_route_waypoints, _caption_waypoints, _sighting_trip_days
from app.state_schema import (
    BookingLodgeSnapshot,
    BookingSnapshot,
    ClientProfile,
    ItineraryDaySnapshot,
    SafariCase,
    SightingPhoto,
    SightingRecord,
    TripPreferences,
)
from app.tools.proposal_generator import _build_itinerary, _build_stay_cards


def test_published_package_missing_itinerary_raises() -> None:
    with pytest.raises(ValueError, match="no itinerary days"):
        _build_itinerary({"id": "pkg-empty", "itinerary_status": "published", "itinerary": []})


def test_build_itinerary_accepts_itinerary_days_key() -> None:
    stops = _build_itinerary(
        {
            "id": "pkg-ok",
            "itinerary_status": "published",
            "itinerary_days": [
                {
                    "day_number": 1,
                    "headline": "Arrival",
                    "location": "Bwindi",
                    "description": "Transfer to forest sanctuary.",
                    "meals": ["Dinner"],
                }
            ],
            "lodges": [],
        }
    )
    assert len(stops) == 1
    assert stops[0]["day_range"] == "Day 1"
    assert stops[0]["headline"] == "Arrival"


def test_stay_cards_never_duplicate_hero_or_sibling_photos() -> None:
    shared = "/client/landing/nile-rafting-800.webp"
    pkg = {
        "id": "ug-jinja",
        "hero_image_url": shared,
        "lodges": [
            {"id": "l1", "name": "Camp A", "park": "Upper Victoria Nile Reserve", "nights": 1, "hero_image_url": shared},
            {"id": "l2", "name": "Camp B", "park": "Upper Victoria Nile Reserve", "nights": 1, "hero_image_url": shared},
        ],
    }
    itinerary = [
        {"day_range": "Day 1", "park": "Upper Victoria Nile Reserve", "lodge_name": "Camp A", "nights": 1, "lodge_hero_image_url": shared},
        {"day_range": "Day 2", "park": "Upper Victoria Nile Reserve", "lodge_name": "Camp B", "nights": 1, "lodge_hero_image_url": shared},
    ]
    stays = _build_stay_cards(pkg, itinerary, exclude_urls={shared})
    urls = [card["lodge_hero_image_url"] for card in stays]
    assert shared not in urls
    assert len(set(urls)) == len(urls) == 2


@pytest.mark.asyncio
async def test_memoir_dense_trail_preserves_lodges_and_valid_days(tmp_path, monkeypatch) -> None:
    db_path = tmp_path / f"phase1_{uuid.uuid4().hex}.db"
    db_url = f"sqlite+aiosqlite:///{db_path}"
    await create_all_tables(db_url)
    factory = get_session_factory(db_url)

    class _FakeMedia:
        async def get(self, case_id: str, artifact_id: str):
            return b"ok", "image/webp"

    monkeypatch.setattr("app.adapters.media.get_media_storage", lambda: _FakeMedia())

    start = date(2026, 11, 16)
    trail = [
        {
            "lat": -0.62 - (i * 0.0003),
            "lng": 30.94 - (i * 0.0005),
            "ts": (datetime(2026, 11, 16, 8, 0, tzinfo=timezone.utc) + timedelta(minutes=i * 3)).isoformat(),
        }
        for i in range(1500)
    ]
    sightings = [
        SightingRecord(
            id=f"s-{d}",
            captured_at=datetime(2026, 11, 16 + d, 10, 0, tzinfo=timezone.utc),
            lat=-0.62 - (d * 0.1),
            lng=30.94 - (d * 0.3),
            provenance=f"Camp Stop {d + 1}",
            photo=SightingPhoto(artifact_id=f"art-{d}", content_type="image/webp", size_bytes=128),
        )
        for d in range(4)
    ]
    lodge1 = BookingLodgeSnapshot(id="l1", name="Mihingo Lodge", park="Lake Mburo", nights=1, lat=-0.62, lng=30.945)
    lodge2 = BookingLodgeSnapshot(id="l2", name="Bwindi Lodge", park="Bwindi", nights=3, lat=-1.033, lng=29.68)
    case = SafariCase(
        id="case-dense-memoir",
        user_id="user-dense",
        client=ClientProfile(name="Sofia Rossi", email="sofia@example.com"),
        preferences=TripPreferences(travel_date=start, duration_days=5),
        location_trail=trail,
        booking=BookingSnapshot(
            proposal_version=1,
            package_id="ug-bwindi-gorilla-classic-5d",
            price_usd=6000.0,
            duration_days=5,
            itinerary=[
                ItineraryDaySnapshot(day_number=1, headline="Arrive Mburo", location="Lake Mburo", lodge=lodge1),
                ItineraryDaySnapshot(day_number=2, headline="Transfer Bwindi", location="Bwindi", lodge=lodge2),
                ItineraryDaySnapshot(day_number=3, headline="Gorilla Trek", location="Bwindi", lodge=lodge2),
                ItineraryDaySnapshot(day_number=4, headline="Waterfall Walk", location="Bwindi", lodge=lodge2),
                ItineraryDaySnapshot(day_number=5, headline="Departure", location="Bwindi"),
            ],
        ),
        sightings=sightings,
    )

    async with factory() as session:
        session.add(CompanyORM(id="default", name="Default", slug="default"))
        await session.commit()
        waypoints = await _build_route_waypoints(case, sightings, session, route_points=[])

    days = [wp.day for wp in waypoints if wp.day is not None]
    assert days
    assert max(days) <= 5
    caption = _caption_waypoints(waypoints)
    assert any(wp.label == "Mihingo Lodge" for wp in caption)
    assert all(wp.label != "Sofia Rossi" for wp in caption)
    assert _sighting_trip_days(case, sightings) == {"s-0": 1, "s-1": 2, "s-2": 3, "s-3": 4}


def test_journey_story_attaches_media_and_infers_multiday_without_travel_date() -> None:
    lodge = BookingLodgeSnapshot(
        id="l1",
        name="Bujagali Camp",
        park="Upper Victoria Nile Reserve",
        nights=1,
        lat=0.4841,
        lng=33.1636,
        hero_image_url="/client/landing/jinja-bujagali-camp-800.webp",
    )
    case = SafariCase(
        id="case-jinja-story",
        user_id="u1",
        client=ClientProfile(name="Julian Vance", email="j@example.com"),
        preferences=TripPreferences(duration_days=2),
        booking=BookingSnapshot(
            proposal_version=1,
            package_id="ug-jinja-nile-rafting-2d",
            price_usd=1500.0,
            duration_days=2,
            itinerary=[
                ItineraryDaySnapshot(day_number=1, headline="Day One Rapids", location="Jinja", lodge=lodge),
                ItineraryDaySnapshot(day_number=2, headline="Source of the Nile", location="Jinja", lodge=lodge),
            ],
        ),
        sightings=[
            SightingRecord(id="d1", captured_at=datetime(2026, 11, 21, 9, 0, tzinfo=timezone.utc), note="D1"),
            SightingRecord(id="d2", captured_at=datetime(2026, 11, 22, 10, 0, tzinfo=timezone.utc), note="D2"),
        ],
    )
    story = build_journey_story(case, [])
    by_id = {it.id: it for it in story.items}
    assert by_id["day:1"].media and by_id["lodge:1:l1"].media
    assert by_id["sighting:d1"].day_number == 1
    assert by_id["sighting:d2"].day_number == 2
