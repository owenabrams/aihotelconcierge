"""Unit tests for corridor alignment, terrain archetypes, and Gemini AI Flight Director."""

from __future__ import annotations

from datetime import date, datetime, timezone

from app.journey_flight_director import (
    calibrate_flight_plan_with_gemini,
    build_deterministic_flight_plan,
    clamp_director_plan_to_physics,
)
from app.journey_story import build_journey_story
from app.memory_spine import align_corridor_with_beats, project_point_to_corridor_chainage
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
from app.terrain_profile import compute_terrain_profile


def test_align_corridor_with_beats_splices_off_trail_memories_to_zero_offset() -> None:
    corridor = [(36.6830, -3.3670), (35.9500, -3.5500), (35.4800, -3.2000), (35.0500, -1.5500)]
    tarangire_off_trail = (36.0000, -3.8500)  # ~34 km south of corridor
    aligned = align_corridor_with_beats(corridor, [tarangire_off_trail])

    chainage, pct, cross_m = project_point_to_corridor_chainage(-3.8500, 36.0000, aligned)
    assert chainage is not None
    assert pct is not None
    assert cross_m is not None
    assert cross_m == 0.0

    # New tourist journey with no pre-recorded polyline synthesizes directly through beats.
    synthesized = align_corridor_with_beats([], [(30.0, 0.3), (29.95, 0.35), (29.90, 0.38)])
    assert synthesized == [(30.0, 0.3), (29.95, 0.35), (29.90, 0.38)]


def test_terrain_profile_archetypes_distinguish_savannah_alpine_and_river_gorge() -> None:
    # Long 520km savannah circuit with Ngorongoro crater rim relief must stay savannah_plains.
    savannah = compute_terrain_profile(
        [(-3.367, 36.683), (-3.216, 35.534), (-2.45, 34.90), (-1.55, 35.05)],
        known_elevations=[1400.0, 2250.0, 1460.0, 1450.0],
        title="Tanzania Great Migration & Serengeti Explorer",
    )
    assert savannah.archetype == "savannah_plains"

    # Rwenzori alpine climb must stay alpine.
    rwenzori = compute_terrain_profile(
        [(0.3486, 30.025), (0.3595, 29.965), (0.3855, 29.8719)],
        known_elevations=[1615.0, 2651.0, 5109.0],
        title="Rwenzori Margherita Summit",
    )
    assert rwenzori.archetype == "alpine"

    # Jinja Nile must be river_gorge.
    nile = compute_terrain_profile(
        [(0.422, 33.195), (0.4841, 33.1636), (0.575, 33.0645)],
        known_elevations=[1135.0, 1135.0, 1135.0],
        title="Nile River Explorers Grade 5 Rafting",
    )
    assert nile.archetype == "river_gorge"
    assert nile.recommended_beat_agl_m < savannah.recommended_beat_agl_m


def test_journey_story_does_not_inflate_corridor_length_and_embeds_flight_director() -> None:
    t0 = datetime(2026, 9, 1, 8, 0, tzinfo=timezone.utc)
    events = [
        CaseEvent(actor="client", kind="location_sharing_toggled", payload={"enabled": True}, ts=t0),
        CaseEvent(actor="client", kind="location_update", payload={"lat": 0.3486, "lng": 30.0250}, ts=t0),
        CaseEvent(actor="client", kind="location_update", payload={"lat": 0.3855, "lng": 29.8719}, ts=t0),
    ]
    lodge = BookingLodgeSnapshot(id="l1", name="Nyakalengija", park="Rwenzori", nights=2, lat=0.3486, lng=30.0250)
    case = SafariCase(
        id="case-rw-clean",
        user_id="user-rw",
        client=ClientProfile(name="Elena", email="elena@example.com"),
        preferences=TripPreferences(travel_date=date(2026, 9, 1)),
        booking=BookingSnapshot(
            proposal_version=1,
            package_id="rw-summit",
            package_name="Rwenzori Summit",
            price_usd=4500,
            duration_days=5,
            itinerary=[ItineraryDaySnapshot(day_number=1, headline="Summit", location="Rwenzori", lodge=lodge)],
        ),
        sightings=[
            SightingRecord(
                id="rw-1",
                captured_at=t0,
                lat=0.3486,
                lng=30.0250,
                location_source="client_gps",
                location_consent=True,
                location_precision="exact",
            ),
            SightingRecord(
                id="rw-2",
                captured_at=datetime(2026, 9, 2, 9, 0, tzinfo=timezone.utc),
                lat=0.3855,
                lng=29.8719,
                elevation_m=5109.0,
                location_source="client_gps",
                location_consent=True,
                location_precision="exact",
            ),
        ],
    )

    story = build_journey_story(case, events)
    tp = story.terrain_profile
    assert tp is not None
    # ~17.5km corridor should NOT be inflated to 105km by appending stops!
    assert tp["corridor_length_m"] < 25_000.0
    assert tp["archetype"] == "alpine"
    assert tp["flight_director"] is not None
    assert len(tp["flight_director"]["beats"]) == 2


def test_clamp_director_plan_to_physics_enforces_bounds_and_strips_emojis() -> None:
    tp = compute_terrain_profile(
        [(0.422, 33.195), (0.575, 33.0645)],
        known_elevations=[1135.0, 1135.0],
        title="Jinja White Nile Rafting",
    )
    t0 = datetime(2026, 9, 1, 8, 0, tzinfo=timezone.utc)
    case = SafariCase(
        id="case-nile-dir",
        user_id="user-nile",
        client=ClientProfile(name="Alex", email="alex@example.com"),
        preferences=TripPreferences(travel_date=date(2026, 9, 1)),
        booking=BookingSnapshot(
            proposal_version=1,
            package_id="nile-2d",
            package_name="Nile Rafting",
            price_usd=580,
            duration_days=2,
            itinerary=[],
        ),
        sightings=[
            SightingRecord(
                id="n1",
                captured_at=t0,
                lat=0.422,
                lng=33.195,
                location_source="client_gps",
                location_consent=True,
                location_precision="exact",
            ),
        ],
    )
    story = build_journey_story(case, [])
    baseline = build_deterministic_flight_plan(story, tp)

    clamped = clamp_director_plan_to_physics(
        {
            "director_summary": "Low river skim \U0001F600",
            "beats": [
                {
                    "stop_id": "sighting:n1",
                    "hover_agl_m": 15.0,  # dangerously low -> clamped up to river_gorge min (180m)
                    "beat_agl_m": 9999.0,  # too high -> clamped to river_gorge max (680m)
                    "pitch_deg": -80.0,  # too steep -> clamped to -36
                    "pace_multiplier": 5.0,  # too fast -> clamped to 1.45
                    "dwell_ms": 1000,  # too short -> clamped to 3500
                    "camera_cue": "Ride above rapid \U0001F981",
                }
            ],
        },
        baseline,
        tp,
        model_id="gemini-test-model",
    )
    assert clamped.source == "gemini_director"
    assert "\U0001F600" not in clamped.director_summary
    b = clamped.beats[0]
    assert b.hover_agl_m == 180.0
    assert b.beat_agl_m == 680.0
    assert b.pitch_deg == -36.0
    assert b.pace_multiplier == 1.45
    assert b.dwell_ms == 3500
    assert "\U0001F981" not in b.camera_cue


async def test_calibrate_flight_plan_with_gemini_falls_back_cleanly_in_test_mode() -> None:
    tp = compute_terrain_profile([(0.3486, 30.025), (0.3855, 29.8719)], known_elevations=[1615.0, 5109.0])
    case = SafariCase(
        id="case-cal-fallback",
        user_id="user-cal",
        client=ClientProfile(name="Claire", email="claire@example.com"),
        preferences=TripPreferences(travel_date=date(2026, 9, 1)),
        sightings=[],
    )
    story = build_journey_story(case, [])
    plan = await calibrate_flight_plan_with_gemini(story, tp, force_refresh=True)
    assert plan.source == "deterministic_profile"
    assert plan.archetype == "alpine"
