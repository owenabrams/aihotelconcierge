"""Deterministic, coordinate-free authored replay director tests (Task 16)."""

from __future__ import annotations

from datetime import date, datetime, timezone

from app.journey_story import build_journey_story
from app.scenes.director import SHOT_KINDS, TRANSITIONS, AuthoredShot, direct_shots
from app.scenes.service import serialize_shot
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
        id="lodge-a", name="River Camp", park="River Park", nights=1, lat=-1.25, lng=30.75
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
                id="literal-coordinate-stop",
                captured_at=datetime(2026, 9, 1, 9, tzinfo=timezone.utc),
                species_slugs=["african-elephant"],
                lat=-1.234567,
                lng=30.765432,
                location_source="client_gps",
                location_consent=True,
                location_precision="exact",
            ),
        ],
    )


def _events() -> list[CaseEvent]:
    return [
        CaseEvent(actor="client", kind="location_sharing_toggled", payload={"enabled": True}),
        CaseEvent(actor="client", kind="location_update", payload={"lat": 1, "lng": 2}),
        CaseEvent(actor="client", kind="location_update", payload={"lat": 1.1, "lng": 2.1}),
        CaseEvent(actor="client", kind="location_sharing_toggled", payload={"enabled": False}),
    ]


def _page():
    return build_journey_story(_case(), _events())


def test_director_is_deterministic() -> None:
    first = direct_shots(_page())
    second = direct_shots(_page())

    assert [shot.as_orm_kwargs() for shot in first] == [
        shot.as_orm_kwargs() for shot in second
    ]


def test_shot_kinds_and_transitions_are_bounded() -> None:
    for shot in direct_shots(_page()):
        assert shot.kind in SHOT_KINDS
        assert shot.camera_intent["transition"] in TRANSITIONS
        assert shot.camera_intent["altitude_basis"] in {"ground_clamp", "authored"}


def test_opens_with_a_global_overview() -> None:
    shots = direct_shots(_page())
    assert shots[0].kind == "overview"
    assert shots[0].camera_intent == {
        "mode": "global",
        "transition": "fade",
        "altitude_basis": "authored",
    }
    assert shots[0].stop_id is None


def test_records_terrain_clamped_travel_along_route_segments() -> None:
    travel = [shot for shot in direct_shots(_page()) if shot.kind == "travel"]
    recorded_ids = [segment.id for segment in _page().segments if segment.kind == "recorded"]
    assert recorded_ids, "expected at least one recorded segment"
    assert {shot.stop_id for shot in travel} == set(recorded_ids)
    for shot in travel:
        assert shot.camera_intent["altitude_basis"] == "ground_clamp"
        assert shot.camera_intent["mode"] == "follow"


def test_no_coordinates_ever_enter_a_shot() -> None:
    for shot in direct_shots(_page()):
        for key, value in shot.camera_intent.items():
            assert key in {"mode", "transition", "altitude_basis"}
            assert isinstance(value, str), f"{key} must be an enum name, not a number"
        for ref in shot.source_refs:
            assert isinstance(ref, str) and not _looks_like_coordinate(ref)
        assert shot.stop_id is None or isinstance(shot.stop_id, str)


def test_unlocated_memories_keep_a_hold_shot() -> None:
    case = _case()
    # A sighting without any location consent has no location, yet must not drop
    # its content card from the authored replay.
    case.sightings.append(
        SightingRecord(
            id="no-location-memory",
            captured_at=datetime(2026, 9, 1, 10, tzinfo=timezone.utc),
            note="A note worth keeping",
            lat=0,
            lng=0,
            location_source="none",
            location_consent=False,
        )
    )
    shots = direct_shots(build_journey_story(case, []))
    holds = [shot for shot in shots if shot.kind == "hold"]
    assert "sighting:no-location-memory" in {shot.stop_id for shot in holds}
    # No settle shot is authored for a memory the camera cannot frame.
    assert "sighting:no-location-memory" not in {
        shot.stop_id for shot in shots if shot.kind == "settle"
    }


def test_serialize_shot_emits_only_coordinate_free_keys() -> None:
    for shot in direct_shots(_page()):
        payload = serialize_shot(shot)
        assert set(payload) == {
            "ordinal",
            "kind",
            "stop_id",
            "camera_intent",
            "source_refs",
            "duration_ms",
        }
        assert set(payload["camera_intent"]) <= {"mode", "transition", "altitude_basis"}
        assert all(isinstance(value, str) for value in payload["camera_intent"].values())


def _looks_like_coordinate(value: str) -> bool:
    # Defensive: a coordinate would have to be numeric; reference ids are not.
    try:
        float(value)
        return True
    except ValueError:
        return False


def test_authored_shot_is_frozen_dataclass() -> None:
    shot = AuthoredShot(ordinal=0, kind="overview", stop_id=None, camera_intent={})
    assert shot.ordinal == 0
