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
"""Unit tests for `app/live_safari.py::pending_signals_for_case` (Task 3).

Pure function, no DB/HTTP — every branch is exercised directly against
hand-built `SafariCase` instances.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from app.live_safari import pending_signals_for_case
from app.state_schema import (
    ChecklistItem,
    ClientProfile,
    ProposalRecord,
    SafariCase,
    SafariJourneyStep,
    SightingRecord,
    TripBriefRecord,
    TripPreferences,
)

_PACKAGE_ID = "tz-serengeti-budget-camping-6d"  # duration_days == 6 in the catalogue


def _make_case(**overrides) -> SafariCase:
    defaults = dict(
        user_id="user-1",
        client=ClientProfile(name="Jane Client", email="jane@example.com"),
    )
    defaults.update(overrides)
    return SafariCase(**defaults)


def _done_checklist() -> list[ChecklistItem]:
    return [ChecklistItem(key="a", label="A", status="done")]


def _brief() -> TripBriefRecord:
    return TripBriefRecord(version=1, html_artifact_id="trip-brief-v1", summary="s")


def _sighting(sid: str = "s1") -> SightingRecord:
    return SightingRecord(id=sid, captured_at=datetime(2026, 8, 18, 10, tzinfo=timezone.utc))


def test_empty_outside_pre_departure_even_with_missing_everything() -> None:
    case = _make_case(current_step=SafariJourneyStep.DEPOSIT_PAID)
    assert pending_signals_for_case(case) == []


def test_pre_departure_all_missing_emits_all_three_signals() -> None:
    case = _make_case(current_step=SafariJourneyStep.PRE_DEPARTURE)
    signals = pending_signals_for_case(case)
    assert "travel_date_missing" in signals
    assert "trip_brief_missing" in signals
    assert not any(s.startswith("checklist_incomplete") for s in signals)


def test_pre_departure_travel_date_missing() -> None:
    case = _make_case(
        current_step=SafariJourneyStep.PRE_DEPARTURE,
        checklist=[ChecklistItem(key="a", label="A", status="done")],
        trip_brief=TripBriefRecord(version=1, html_artifact_id="trip-brief-v1", summary="s"),
    )
    assert pending_signals_for_case(case) == ["travel_date_missing"]


def test_pre_departure_travel_date_present_removes_signal() -> None:
    case = _make_case(
        current_step=SafariJourneyStep.PRE_DEPARTURE,
        preferences=TripPreferences(travel_date=date.today() + timedelta(days=30)),
        checklist=[ChecklistItem(key="a", label="A", status="done")],
        trip_brief=TripBriefRecord(version=1, html_artifact_id="trip-brief-v1", summary="s"),
    )
    assert pending_signals_for_case(case) == []


def test_pre_departure_checklist_incomplete_reports_remaining_count() -> None:
    case = _make_case(
        current_step=SafariJourneyStep.PRE_DEPARTURE,
        preferences=TripPreferences(travel_date=date.today() + timedelta(days=30)),
        checklist=[
            ChecklistItem(key="a", label="A", status="done"),
            ChecklistItem(key="b", label="B", status="pending"),
            ChecklistItem(key="c", label="C", status="pending"),
        ],
        trip_brief=TripBriefRecord(version=1, html_artifact_id="trip-brief-v1", summary="s"),
    )
    assert pending_signals_for_case(case) == ["checklist_incomplete:2"]


def test_pre_departure_empty_checklist_is_not_incomplete() -> None:
    """An unseeded (empty) checklist has 0 remaining — not "incomplete"."""
    case = _make_case(
        current_step=SafariJourneyStep.PRE_DEPARTURE,
        preferences=TripPreferences(travel_date=date.today() + timedelta(days=30)),
        checklist=[],
        trip_brief=TripBriefRecord(version=1, html_artifact_id="trip-brief-v1", summary="s"),
    )
    assert pending_signals_for_case(case) == []


def test_pre_departure_trip_brief_missing() -> None:
    case = _make_case(
        current_step=SafariJourneyStep.PRE_DEPARTURE,
        preferences=TripPreferences(travel_date=date.today() + timedelta(days=30)),
        checklist=[ChecklistItem(key="a", label="A", status="done")],
    )
    assert pending_signals_for_case(case) == ["trip_brief_missing"]


def test_pre_departure_fully_ready_emits_no_signals() -> None:
    case = _make_case(
        current_step=SafariJourneyStep.PRE_DEPARTURE,
        preferences=TripPreferences(travel_date=date.today() + timedelta(days=30)),
        checklist=[
            ChecklistItem(key="a", label="A", status="done"),
            ChecklistItem(key="b", label="B", status="done"),
        ],
        trip_brief=TripBriefRecord(version=2, html_artifact_id="trip-brief-v2", summary="s"),
    )
    assert pending_signals_for_case(case) == []


def test_signal_order_is_stable() -> None:
    """travel_date_missing, then checklist_incomplete, then trip_brief_missing."""
    case = _make_case(
        current_step=SafariJourneyStep.PRE_DEPARTURE,
        checklist=[ChecklistItem(key="a", label="A", status="pending")],
    )
    assert pending_signals_for_case(case) == [
        "travel_date_missing",
        "checklist_incomplete:1",
        "trip_brief_missing",
    ]


# ---------------------------------------------------------------------------
# Phase B: PRE_DEPARTURE `travel_date_reached`
# ---------------------------------------------------------------------------


def test_pre_departure_travel_date_reached_when_today_is_departure() -> None:
    case = _make_case(
        current_step=SafariJourneyStep.PRE_DEPARTURE,
        preferences=TripPreferences(travel_date=date.today()),
        checklist=_done_checklist(),
        trip_brief=_brief(),
    )
    assert pending_signals_for_case(case) == ["travel_date_reached"]


def test_pre_departure_travel_date_reached_when_date_in_past() -> None:
    case = _make_case(
        current_step=SafariJourneyStep.PRE_DEPARTURE,
        preferences=TripPreferences(travel_date=date.today() - timedelta(days=3)),
        checklist=_done_checklist(),
        trip_brief=_brief(),
    )
    assert pending_signals_for_case(case) == ["travel_date_reached"]


def test_pre_departure_travel_date_reached_coexists_with_gaps() -> None:
    """travel_date_reached is appended after the readiness-gap signals."""
    case = _make_case(
        current_step=SafariJourneyStep.PRE_DEPARTURE,
        preferences=TripPreferences(travel_date=date.today()),
        checklist=[
            ChecklistItem(key="a", label="A", status="done"),
            ChecklistItem(key="b", label="B", status="pending"),
        ],
    )
    signals = pending_signals_for_case(case)
    assert signals == ["checklist_incomplete:1", "trip_brief_missing", "travel_date_reached"]


def test_pre_departure_future_travel_date_emits_no_reached_signal() -> None:
    case = _make_case(
        current_step=SafariJourneyStep.PRE_DEPARTURE,
        preferences=TripPreferences(travel_date=date.today() + timedelta(days=30)),
        checklist=_done_checklist(),
        trip_brief=_brief(),
    )
    assert pending_signals_for_case(case) == []


# ---------------------------------------------------------------------------
# Phase B: IN_TRIP `journal_empty` + `trip_end_reached`
# ---------------------------------------------------------------------------


def test_in_trip_journal_empty_when_no_sightings_and_trip_ongoing() -> None:
    case = _make_case(
        current_step=SafariJourneyStep.IN_TRIP,
        preferences=TripPreferences(travel_date=date.today(), duration_days=6),
    )
    assert pending_signals_for_case(case) == ["journal_empty"]


def test_in_trip_no_signals_when_journal_has_entries_and_trip_ongoing() -> None:
    case = _make_case(
        current_step=SafariJourneyStep.IN_TRIP,
        preferences=TripPreferences(travel_date=date.today(), duration_days=6),
        sightings=[_sighting()],
    )
    assert pending_signals_for_case(case) == []


def test_in_trip_trip_end_reached_from_booked_package_duration() -> None:
    """travel_date + booked package duration_days has elapsed."""
    case = _make_case(
        current_step=SafariJourneyStep.IN_TRIP,
        preferences=TripPreferences(travel_date=date.today() - timedelta(days=10)),
        proposals=[
            ProposalRecord(
                version=1,
                package_id=_PACKAGE_ID,
                price_usd=2900.0,
                html_artifact_id="proposal-v1",
                token="tok",
            )
        ],
    )
    # No sightings -> journal_empty; 6-day trip that started 10 days ago -> ended.
    assert pending_signals_for_case(case) == ["journal_empty", "trip_end_reached"]


def test_in_trip_trip_end_reached_drops_journal_empty_once_sighting_exists() -> None:
    case = _make_case(
        current_step=SafariJourneyStep.IN_TRIP,
        preferences=TripPreferences(travel_date=date.today() - timedelta(days=10)),
        proposals=[
            ProposalRecord(
                version=1,
                package_id=_PACKAGE_ID,
                price_usd=2900.0,
                html_artifact_id="proposal-v1",
                token="tok",
            )
        ],
        sightings=[_sighting()],
    )
    assert pending_signals_for_case(case) == ["trip_end_reached"]


def test_in_trip_trip_end_reached_preferences_duration_fallback() -> None:
    """No booked package -> fall back to preferences.duration_days."""
    case = _make_case(
        current_step=SafariJourneyStep.IN_TRIP,
        preferences=TripPreferences(travel_date=date.today() - timedelta(days=10), duration_days=3),
    )
    assert pending_signals_for_case(case) == ["journal_empty", "trip_end_reached"]


def test_in_trip_trip_end_not_reached_on_exact_end_date_boundary() -> None:
    """travel_date + duration == today -> the trip has just ended (reached)."""
    case = _make_case(
        current_step=SafariJourneyStep.IN_TRIP,
        preferences=TripPreferences(travel_date=date.today() - timedelta(days=6), duration_days=6),
        sightings=[_sighting()],
    )
    assert pending_signals_for_case(case) == ["trip_end_reached"]


def test_in_trip_no_trip_end_signal_without_duration() -> None:
    """No package and no preferences.duration_days -> trip_end_reached cannot be derived."""
    case = _make_case(
        current_step=SafariJourneyStep.IN_TRIP,
        preferences=TripPreferences(travel_date=date.today() - timedelta(days=99)),
    )
    assert pending_signals_for_case(case) == ["journal_empty"]


def test_post_trip_emits_no_signals_stays_inert() -> None:
    case = _make_case(
        current_step=SafariJourneyStep.POST_TRIP,
        preferences=TripPreferences(travel_date=date.today() - timedelta(days=99), duration_days=6),
    )
    assert pending_signals_for_case(case) == []
