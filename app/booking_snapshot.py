# Copyright 2026 Safari Client Onboarding
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
"""Immutable accepted-proposal snapshots and legacy normalization helpers.

A booking is deliberately a copy of what was published and accepted.  It is
not a pointer to a mutable catalogue package: post-acceptance consumers must
read ``SafariCase.booking`` and must not switch content because an operator
subsequently edits a package, lodge, or image.
"""

from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Any

from app.db import CaseRepository
from app.state_schema import (
    BookingLodgeSnapshot,
    BookingSnapshot,
    CaseEvent,
    ItineraryDaySnapshot,
    ProposalRecord,
)


def booking_snapshot_from_proposal(
    proposal: ProposalRecord,
    *,
    legacy_package: dict[str, Any] | None = None,
    legacy_lodges: list[dict[str, Any]] | None = None,
    legacy_normalized: bool = True,
) -> BookingSnapshot:
    """Return an independent immutable booking copy for ``proposal``.

    New proposal generation supplies ``proposal.booking_snapshot`` containing
    the exact published authored days and visual references.  The fallback is
    intentionally only for historical cases: it records the legacy proposal's
    already-stored itinerary, or the old catalogue lodge assignments when that
    is all the historical record contains.  It never manufactures activities,
    prose, or visual content.
    """
    if proposal.booking_snapshot is not None:
        snapshot = proposal.booking_snapshot.model_copy(deep=True)
        if snapshot.legacy_normalized == legacy_normalized:
            return snapshot
        return snapshot.model_copy(update={"legacy_normalized": legacy_normalized})

    raw_days = proposal.itinerary_snapshot or []
    days: list[ItineraryDaySnapshot] = []
    for index, raw_day in enumerate(raw_days):
        day = dict(raw_day)
        # ProposalRecord.itinerary_snapshot predates typed booking days. Its
        # presentation shape uses day_range/park/lodge_name, while newer
        # authored rows use day_number/location/lodge. Accept both without
        # rewriting the persisted proposal or inventing itinerary prose.
        if "day_number" not in day:
            match = re.search(r"\d+", str(day.get("day_range") or ""))
            day["day_number"] = int(match.group()) if match else index + 1
        if "location" not in day and "park" in day:
            day["location"] = day.get("park")
        if "lodge" not in day and (day.get("lodge_name") or day.get("park")):
            day["lodge"] = {
                "id": day.get("lodge_id"),
                "name": day.get("lodge_name"),
                "park": day.get("park"),
                "nights": int(day.get("nights") or 0),
                "lat": day.get("lodge_lat"),
                "lng": day.get("lodge_lng"),
                "hero_image_url": day.get("lodge_hero_image_url"),
            }
        days.append(ItineraryDaySnapshot.model_validate(day))
    package = legacy_package or {}
    raw_lodges = legacy_lodges if legacy_lodges is not None else package.get("lodges", [])
    lodges = [BookingLodgeSnapshot.model_validate(lodge) for lodge in raw_lodges]
    return BookingSnapshot(
        proposal_version=proposal.version,
        package_id=proposal.package_id,
        package_name=package.get("name"),
        price_usd=proposal.price_usd,
        duration_days=package.get("duration_days"),
        itinerary=days,
        lodges=lodges,
        hero_image_url=proposal.hero_image_url or package.get("hero_image_url"),
        pre_departure_checklist_extras=list(package.get("pre_departure_checklist_extras") or []),
        legacy_normalized=legacy_normalized,
    )


def booking_days(booking: BookingSnapshot, travel_date: date | None) -> list[ItineraryDaySnapshot]:
    """Return accepted itinerary days, expanding accepted lodge-night stays.

    Authored day records win because they are the operator's exact published
    itinerary.  Legacy snapshots that predate authored days retain their
    historical lodge assignments, including repeated stays, without inventing
    day prose or activities.
    """
    if booking.itinerary:
        # Published itinerary days are authored before a client chooses an
        # exact departure date, so their immutable snapshot commonly has only
        # ``day_number``. Materialize dates at read time from the accepted day
        # number; this preserves the authored content/order and does not write
        # mutable travel dates back into the booking contract.
        return [
            day
            if day.date is not None or travel_date is None
            else day.model_copy(
                update={"date": travel_date + timedelta(days=day.day_number - 1)}
            )
            for day in booking.itinerary
        ]
    if travel_date is None:
        return []

    days: list[ItineraryDaySnapshot] = []
    offset = 0
    for lodge in booking.lodges:
        for _ in range(max(lodge.nights, 0)):
            days.append(
                ItineraryDaySnapshot(
                    day_number=offset + 1,
                    date=travel_date + timedelta(days=offset),
                    location=lodge.park,
                    lodge=lodge,
                )
            )
            offset += 1
    return days


async def normalize_legacy_booking(
    repo: CaseRepository,
    case,
    *,
    legacy_package: dict[str, Any] | None = None,
):
    """Persist and audit a one-time booking snapshot for an accepted old case.

    This exists only to make old accepted cases safe to consume after cutover.
    It performs no catalogue listing or offerability change; an unavailable
    package simply yields the historical data that remains on the proposal.
    """
    if case.booking is not None or not case.proposals:
        return case
    if case.current_step.value in {"INQUIRY_RECEIVED", "QUALIFYING", "PROPOSAL_SENT"}:
        return case

    event_id = case.id
    if not await repo.mark_webhook_processed("booking_normalization", event_id):
        refreshed = await repo.get(case.id)
        return refreshed or case
    try:
        proposal = case.proposals[-1]
        booking = booking_snapshot_from_proposal(
            proposal, legacy_package=legacy_package, legacy_normalized=True
        )
        updated = await repo.save_with_retry(
            case.id,
            lambda current: current
            if current.booking is not None
            else current.model_copy(update={"booking": booking}),
        )
        await repo.append_event(
            case.id,
            CaseEvent(
                actor="system",
                kind="booking_legacy_normalized",
                detail=f"accepted proposal v{proposal.version} copied into booking snapshot",
                payload={"proposal_version": proposal.version, "package_id": proposal.package_id},
            ),
        )
        return updated
    except Exception:
        await repo.unmark_webhook_processed("booking_normalization", event_id)
        raise


__all__ = ["booking_days", "booking_snapshot_from_proposal", "normalize_legacy_booking"]
