"""Privacy and chronology coverage for JourneyStory v1."""

from __future__ import annotations

from datetime import date, datetime, timezone

from app.journey_story import build_journey_story
from app.state_schema import (
    BookingLodgeSnapshot,
    BookingSnapshot,
    CaseEvent,
    ClientProfile,
    ItineraryDaySnapshot,
    SafariCase,
    SightingRecord,
    TripPreferences,
)


def _case() -> SafariCase:
    lodge = BookingLodgeSnapshot(
        id="lodge-a",
        name="River Camp",
        park="River Park",
        nights=1,
        lat=-1.25,
        lng=30.75,
    )
    return SafariCase(
        id="case-story",
        user_id="user-story",
        client=ClientProfile(name="Traveler", email="traveler@example.com"),
        preferences=TripPreferences(travel_date=date(2026, 9, 1)),
        booking=BookingSnapshot(
            proposal_version=1,
            package_id="package-a",
            price_usd=1000,
            duration_days=1,
            itinerary=[
                ItineraryDaySnapshot(
                    day_number=1,
                    headline="Arrival at the river",
                    location="River Park",
                    lodge=lodge,
                )
            ],
        ),
        sightings=[
            SightingRecord(
                id="private-location",
                captured_at=datetime(2026, 9, 1, 8, tzinfo=timezone.utc),
                note="A quiet first morning",
                lat=-1.234567,
                lng=30.765432,
                location_source="client_gps",
                location_consent=False,
            ),
            SightingRecord(
                id="area-location",
                captured_at=datetime(2026, 9, 1, 9, tzinfo=timezone.utc),
                species_slugs=["african-elephant"],
                lat=-1.234567,
                lng=30.765432,
                location_source="client_gps",
                location_consent=True,
                location_precision="area",
            ),
        ],
    )


def test_story_keeps_unlocated_memories_and_never_increases_precision() -> None:
    story = build_journey_story(_case(), [])
    by_id = {item.id: item for item in story.items}

    assert by_id["sighting:private-location"].location is None
    assert by_id["sighting:area-location"].location is not None
    assert by_id["sighting:area-location"].location.lat == -1.23
    assert by_id["sighting:area-location"].location.lng == 30.77
    assert by_id["lodge:1:lodge-a"].location.precision == "planned"


def test_recorded_segments_break_when_sharing_is_disabled() -> None:
    events = [
        CaseEvent(actor="client", kind="location_sharing_toggled", payload={"enabled": True}),
        CaseEvent(actor="client", kind="location_update", payload={"lat": 1, "lng": 2}),
        CaseEvent(actor="client", kind="location_update", payload={"lat": 1.1, "lng": 2.1}),
        CaseEvent(actor="client", kind="location_sharing_toggled", payload={"enabled": False}),
        CaseEvent(actor="client", kind="location_update", payload={"lat": 8, "lng": 9}),
    ]

    story = build_journey_story(_case(), events)
    recorded = [segment for segment in story.segments if segment.kind == "recorded"]

    assert len(recorded) == 1
    assert recorded[0].coordinates == [(2.0, 1.0), (2.1, 1.1)]


def test_story_cursor_is_stable_and_revision_is_page_independent() -> None:
    first = build_journey_story(_case(), [], limit=2)
    second = build_journey_story(_case(), [], cursor=first.next_cursor, limit=2)

    assert first.next_cursor is not None
    assert set(item.id for item in first.items).isdisjoint(item.id for item in second.items)
    assert first.revision == second.revision
    assert second.segments == []
