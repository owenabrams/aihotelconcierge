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
"""Unit tests for the pure core of `app/trail.py` (Phase B §6).

`build_itinerary` / `find_gaps` / `reconstruct_day` are exercised with
programmatic test data (a fixture package dict mirroring
`app/profiles/tour_catalogue.json`'s lodge format and hand-built
`SightingRecord`s) — no binary fixtures, no DB, no network. The async runner
`reconstruct_trail` is covered by the integration suite.
"""

from __future__ import annotations

from datetime import date, datetime, timezone

from app.state_schema import SightingPhoto, SightingRecord
from app.trail import ItineraryDay, build_itinerary, find_gaps, reconstruct_day

# --- Fixture data -----------------------------------------------------------
# Lodge format mirrors app/profiles/tour_catalogue.json: each lodge has
# `id`, `name`, `park`, `nights`. Nights sum to 5 (a 6-day / 5-night safari).
_LODGES = [
    {"id": "a", "name": "Camp Alpha", "park": "Park Alpha", "nights": 1},
    {"id": "b", "name": "Camp Bravo", "park": "Park Bravo", "nights": 3},
    {"id": "c", "name": "Camp Charlie", "park": "Park Charlie", "nights": 1},
]
_PACKAGE = {"id": "test-pkg", "name": "Test Safari", "lodges": _LODGES}

TRAVEL_DATE = date(2026, 8, 18)
# Itinerary (5 nights -> 5 ItineraryDays, in order from the departure date):
#   2026-08-18 Park Alpha / Camp Alpha
#   2026-08-19 Park Bravo / Camp Bravo
#   2026-08-20 Park Bravo / Camp Bravo
#   2026-08-21 Park Bravo / Camp Bravo
#   2026-08-22 Park Charlie / Camp Charlie


def _sighting(
    sid: str,
    *,
    captured_at: datetime,
    exif_taken_at: datetime | None = None,
) -> SightingRecord:
    """Build a minimal `SightingRecord` (photo only when `exif_taken_at` given)."""
    photo = None
    if exif_taken_at is not None:
        photo = SightingPhoto(
            artifact_id=f"sighting-{sid}",
            content_type="image/jpeg",
            size_bytes=123,
            exif_taken_at=exif_taken_at,
        )
    return SightingRecord(id=sid, captured_at=captured_at, photo=photo)


# --- build_itinerary --------------------------------------------------------


def test_build_itinerary_walks_lodge_nights_in_order() -> None:
    days = build_itinerary(_PACKAGE, TRAVEL_DATE)

    assert [(d.date, d.park, d.lodge_name) for d in days] == [
        (date(2026, 8, 18), "Park Alpha", "Camp Alpha"),
        (date(2026, 8, 19), "Park Bravo", "Camp Bravo"),
        (date(2026, 8, 20), "Park Bravo", "Camp Bravo"),
        (date(2026, 8, 21), "Park Bravo", "Camp Bravo"),
        (date(2026, 8, 22), "Park Charlie", "Camp Charlie"),
    ]


def test_build_itinerary_empty_when_either_input_missing() -> None:
    assert build_itinerary(None, TRAVEL_DATE) == []
    assert build_itinerary(_PACKAGE, None) == []
    assert build_itinerary(None, None) == []


def test_build_itinerary_empty_when_package_has_no_lodges() -> None:
    assert build_itinerary({"id": "x", "lodges": []}, TRAVEL_DATE) == []
    assert build_itinerary({"id": "x"}, TRAVEL_DATE) == []


def test_itinerary_day_defaults_are_optional() -> None:
    day = ItineraryDay(date=date(2026, 8, 18))
    assert day.park is None
    assert day.lodge_name is None


# --- find_gaps --------------------------------------------------------------


def test_find_gaps_returns_uncovered_past_days() -> None:
    """Plan Task 6 acceptance shape: sightings on days 1 & 3, today = day 5."""
    itinerary = build_itinerary(_PACKAGE, TRAVEL_DATE)
    sightings = [
        # Day 1 — EXIF present (tz-naive trip-local); EXIF wins as the best ts.
        _sighting(
            "s1",
            captured_at=datetime(2026, 8, 18, 10, 0, tzinfo=timezone.utc),
            exif_taken_at=datetime(2026, 8, 18, 9, 30),
        ),
        # Day 3 — no photo; captured_at (UTC) is the best ts.
        _sighting("s3", captured_at=datetime(2026, 8, 20, 11, 0, tzinfo=timezone.utc)),
    ]
    today = date(2026, 8, 22)  # day 5

    gaps = find_gaps(itinerary, sightings, today)
    assert [d.date for d in gaps] == [date(2026, 8, 19), date(2026, 8, 21)]
    assert [d.park for d in gaps] == ["Park Bravo", "Park Bravo"]


def test_find_gaps_exif_taken_at_overrides_captured_at_date() -> None:
    """A sighting whose captured_at is on day 4 but EXIF is on day 1 covers day 1."""
    itinerary = build_itinerary(_PACKAGE, TRAVEL_DATE)
    sightings = [
        _sighting(
            "s1",
            captured_at=datetime(2026, 8, 21, 10, 0, tzinfo=timezone.utc),  # day 4
            exif_taken_at=datetime(2026, 8, 18, 9, 30),  # day 1 — wins
        ),
    ]
    today = date(2026, 8, 22)

    gaps = find_gaps(itinerary, sightings, today)
    # Day 1 is covered (by EXIF); days 2, 3, 4 remain gaps.
    assert [d.date for d in gaps] == [
        date(2026, 8, 19),
        date(2026, 8, 20),
        date(2026, 8, 21),
    ]


def test_find_gaps_empty_when_today_is_first_day() -> None:
    itinerary = build_itinerary(_PACKAGE, TRAVEL_DATE)
    assert find_gaps(itinerary, [], TRAVEL_DATE) == []


def test_find_gaps_empty_when_every_past_day_covered() -> None:
    itinerary = build_itinerary(_PACKAGE, TRAVEL_DATE)
    sightings = [
        _sighting(f"d{i}", captured_at=datetime(2026, 8, 18 + i, 9, 0, tzinfo=timezone.utc))
        for i in range(4)  # covers days 1-4 (all past days, today = day 5)
    ]
    assert find_gaps(itinerary, sightings, date(2026, 8, 22)) == []


def test_find_gaps_preserves_itinerary_order() -> None:
    itinerary = build_itinerary(_PACKAGE, TRAVEL_DATE)
    gaps = find_gaps(itinerary, [], date(2026, 8, 22))
    assert gaps == itinerary[:4]  # all four past days, in order


# --- reconstruct_day --------------------------------------------------------


def test_reconstruct_day_payload_shape_with_before_and_after() -> None:
    itinerary = build_itinerary(_PACKAGE, TRAVEL_DATE)
    day2 = itinerary[1]  # 2026-08-19
    sightings = [
        _sighting(
            "s1",
            captured_at=datetime(2026, 8, 18, 10, 0, tzinfo=timezone.utc),
            exif_taken_at=datetime(2026, 8, 18, 9, 30),
        ),
        _sighting("s3", captured_at=datetime(2026, 8, 20, 11, 0, tzinfo=timezone.utc)),
    ]

    payload = reconstruct_day(day2, sightings)
    assert payload == {
        "date": "2026-08-19",
        "park": "Park Bravo",
        "lodge_name": "Camp Bravo",
        "inferred_from": "itinerary",
        "nearest_evidence": {
            # EXIF (tz-naive) isoformat has no offset; captured_at (UTC) has +00:00.
            "before": {"sighting_id": "s1", "ts": "2026-08-18T09:30:00"},
            "after": {"sighting_id": "s3", "ts": "2026-08-20T11:00:00+00:00"},
        },
    }


def test_reconstruct_day_picks_closest_before_when_multiple() -> None:
    itinerary = build_itinerary(_PACKAGE, TRAVEL_DATE)
    day4 = itinerary[3]  # 2026-08-21
    sightings = [
        _sighting("s1", captured_at=datetime(2026, 8, 18, 10, 0, tzinfo=timezone.utc)),
        _sighting("s3", captured_at=datetime(2026, 8, 20, 11, 0, tzinfo=timezone.utc)),
    ]

    payload = reconstruct_day(day4, sightings)
    # Closest before is s3 (day 3); nothing after day 4.
    assert payload["nearest_evidence"] == {
        "before": {"sighting_id": "s3", "ts": "2026-08-20T11:00:00+00:00"},
        "after": None,
    }


def test_reconstruct_day_picks_closest_after_when_only_after_exists() -> None:
    itinerary = build_itinerary(_PACKAGE, TRAVEL_DATE)
    day2 = itinerary[1]  # 2026-08-19
    sightings = [
        _sighting("s3", captured_at=datetime(2026, 8, 20, 11, 0, tzinfo=timezone.utc)),
    ]

    payload = reconstruct_day(day2, sightings)
    assert payload["nearest_evidence"] == {
        "before": None,
        "after": {"sighting_id": "s3", "ts": "2026-08-20T11:00:00+00:00"},
    }


def test_reconstruct_day_nearest_evidence_none_when_no_sightings() -> None:
    itinerary = build_itinerary(_PACKAGE, TRAVEL_DATE)
    payload = reconstruct_day(itinerary[1], [])
    assert payload["nearest_evidence"] is None
    assert payload["inferred_from"] == "itinerary"
    assert payload["date"] == "2026-08-19"


def test_reconstruct_day_breaks_same_day_ties_by_clock_time() -> None:
    """Two sightings before the gap day on the same date: later clock time wins."""
    itinerary = build_itinerary(_PACKAGE, TRAVEL_DATE)
    day2 = itinerary[1]  # 2026-08-19
    sightings = [
        _sighting("early", captured_at=datetime(2026, 8, 18, 6, 0, tzinfo=timezone.utc)),
        _sighting("late", captured_at=datetime(2026, 8, 18, 20, 0, tzinfo=timezone.utc)),
    ]

    payload = reconstruct_day(day2, sightings)
    assert payload["nearest_evidence"]["before"] == {
        "sighting_id": "late",
        "ts": "2026-08-18T20:00:00+00:00",
    }
