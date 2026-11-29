"""Focused immutable booking snapshot and consumer cutover coverage."""

from __future__ import annotations

from datetime import date

import pytest

from app.booking_snapshot import (
    booking_days,
    booking_snapshot_from_proposal,
    normalize_legacy_booking,
)
from app.db import CaseRepository, create_all_tables, get_session_factory
from app.state_schema import (
    BookingLodgeSnapshot,
    BookingSnapshot,
    ClientProfile,
    ItineraryDaySnapshot,
    ProposalRecord,
    SafariCase,
    SafariJourneyStep,
)


def _proposal(version: int = 1) -> ProposalRecord:
    return ProposalRecord(
        version=version,
        package_id="pkg-1",
        price_usd=1200,
        html_artifact_id="proposal-v1",
        token="token",
        itinerary_snapshot=[{"day_number": 1, "headline": "Exactly authored"}],
    )


def test_snapshot_is_independent_of_mutated_legacy_source() -> None:
    proposal = _proposal()
    package = {
        "name": "Original",
        "duration_days": 2,
        "lodges": [{"id": "a", "name": "A", "nights": 1}],
    }
    snapshot = booking_snapshot_from_proposal(proposal, legacy_package=package)
    package["name"] = "Changed later"
    package["lodges"][0]["name"] = "Changed lodge"
    assert snapshot.package_name == "Original"
    assert snapshot.lodges[0].name == "A"
    assert snapshot.itinerary[0].headline == "Exactly authored"


def test_snapshot_freezes_package_checklist_extras() -> None:
    package = {
        "pre_departure_checklist_extras": [
            {"key": "gorilla_permit", "label": "Confirm gorilla permit"}
        ]
    }
    snapshot = booking_snapshot_from_proposal(_proposal(), legacy_package=package)
    package["pre_departure_checklist_extras"][0]["label"] = "Changed later"

    assert snapshot.package_id == "pkg-1"
    assert snapshot.pre_departure_checklist_extras == [
        {"key": "gorilla_permit", "label": "Confirm gorilla permit"}
    ]


def test_legacy_proposal_itinerary_shape_is_tolerated() -> None:
    proposal = _proposal().model_copy(
        update={
            "itinerary_snapshot": [
                {
                    "day_range": "Day 3",
                    "park": "Serengeti",
                    "lodge_name": "Old Camp",
                    "nights": 2,
                    "lodge_hero_image_url": "/old-camp.jpg",
                }
            ]
        }
    )
    snapshot = booking_snapshot_from_proposal(proposal)
    assert snapshot.itinerary[0].day_number == 3
    assert snapshot.itinerary[0].location == "Serengeti"
    assert snapshot.itinerary[0].lodge is not None
    assert snapshot.itinerary[0].lodge.name == "Old Camp"
    assert snapshot.itinerary[0].lodge.nights == 2


def test_booking_days_dates_authored_days_from_departure_without_mutating_snapshot() -> None:
    authored = ItineraryDaySnapshot(day_number=2, headline="Authored day two")
    booking = BookingSnapshot(
        proposal_version=1,
        package_id="pkg",
        price_usd=1,
        itinerary=[authored],
    )

    days = booking_days(booking, date(2026, 7, 1))

    assert days[0].date == date(2026, 7, 2)
    assert days[0].headline == "Authored day two"
    assert booking.itinerary[0].date is None


def test_booking_days_retains_repeated_lodges() -> None:
    booking = BookingSnapshot(
        proposal_version=1,
        package_id="pkg",
        price_usd=1,
        lodges=[
            BookingLodgeSnapshot(name="Camp A", park="Park", nights=2),
            BookingLodgeSnapshot(name="Camp A", park="Park", nights=1),
        ],
    )
    days = booking_days(booking, date(2026, 7, 1))
    assert [(day.date, day.lodge.name) for day in days] == [
        (date(2026, 7, 1), "Camp A"),
        (date(2026, 7, 2), "Camp A"),
        (date(2026, 7, 3), "Camp A"),
    ]


@pytest.mark.asyncio
async def test_legacy_normalization_is_audited_once(tmp_path) -> None:
    url = f"sqlite+aiosqlite:///{tmp_path / 'booking.db'}"
    await create_all_tables(url)
    async with get_session_factory(url)() as session:
        repo = CaseRepository(session)
        case = await repo.create(
            SafariCase(
                user_id="u",
                client=ClientProfile(name="Legacy"),
                current_step=SafariJourneyStep.NEGOTIATING,
                proposals=[_proposal()],
            )
        )
        normalized = await normalize_legacy_booking(repo, case, legacy_package={"lodges": []})
        assert normalized.booking is not None
        assert normalized.booking.legacy_normalized is True
        replay = await normalize_legacy_booking(repo, normalized, legacy_package={"lodges": []})
        assert replay.booking is not None
        assert [event.kind for event in await repo.list_events(case.id)] == [
            "booking_legacy_normalized"
        ]

@pytest.mark.asyncio
async def test_accepted_booking_rejects_a_different_proposal_version(tmp_path) -> None:
    from app.resume_handler import InvalidStateTransitionError, SafariResumeHandler

    url = f"sqlite+aiosqlite:///{tmp_path / 'version.db'}"
    await create_all_tables(url)
    async with get_session_factory(url)() as session:
        repo = CaseRepository(session)
        handler = SafariResumeHandler(repo, runner_factory=None)
        case = await repo.create(
            SafariCase(
                user_id="u",
                client=ClientProfile(name="Versioned"),
                current_step=SafariJourneyStep.PROPOSAL_SENT,
                proposals=[_proposal(1), _proposal(2)],
            )
        )
        with pytest.raises(InvalidStateTransitionError, match="not latest version 2"):
            await handler.client_action_callback(
                case.id,
                "proposal_accepted",
                event_id="wrong-version",
                detail={"proposal_version": 1},
            )
        reloaded = await repo.get(case.id)
        assert reloaded is not None and reloaded.booking is None
