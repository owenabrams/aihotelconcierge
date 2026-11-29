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
"""Gap reconstruction for the IN_TRIP trail journal (Phase B §6).

Pure, unit-testable core (`ItineraryDay`, `build_itinerary`, `find_gaps`,
`reconstruct_day`) plus a thin async runner (`reconstruct_trail`) that
cross-references the booked itinerary against EXIF/captured-at sighting
timestamps to fill journal gaps with clearly-labeled inferences.

Reconstructed events are append-only and clearly labeled
(`inferred_from: "itinerary"`, muted in both UIs, never presented as fact by
the agent); once-per-day idempotency (via the `webhook_events` dedupe table,
provider `"trail_gap"`) prevents spam — a day is reconstructed at most once,
ever. If a late sighting for a reconstructed day syncs afterwards, the
reconstructed event simply stays in the audit feed (the journal UI renders real
sightings above reconstructions for the same day). The runner never raises — it
runs from `BackgroundTasks` after a sighting sync and from the internal/staff
reconstruct-trail routes.
"""

from __future__ import annotations

import logging
from datetime import date, datetime, time, timedelta

from pydantic import BaseModel

from app.booking_snapshot import booking_days
from app.db import CaseRepository
from app.state_schema import CaseEvent, SafariJourneyStep, SightingRecord, _utcnow

logger = logging.getLogger(__name__)


class ItineraryDay(BaseModel):
    """One day of a booked itinerary, derived from a package's lodges."""

    date: date
    park: str | None = None
    lodge_name: str | None = None


def build_itinerary(package: dict | None, travel_date: date | None) -> list[ItineraryDay]:
    """Walk `package["lodges"]` nights in order from `travel_date`.

    Each lodge produces one `ItineraryDay` per night it occupies, dated
    sequentially from `travel_date` (the trip's departure day). Lodge format
    matches `app/profiles/tour_catalogue.json`: each lodge has `name`, `park`,
    and `nights`. Returns `[]` when either input is missing or the package has
    no lodges — the runner treats that as a no-op.
    """
    if package is None or travel_date is None:
        return []
    days: list[ItineraryDay] = []
    offset = 0
    for lodge in package.get("lodges") or []:
        nights = int(lodge.get("nights") or 0)
        park = lodge.get("park")
        lodge_name = lodge.get("name")
        for _ in range(nights):
            days.append(
                ItineraryDay(
                    date=travel_date + timedelta(days=offset),
                    park=park,
                    lodge_name=lodge_name,
                )
            )
            offset += 1
    return days


def _best_timestamp(sighting: SightingRecord) -> datetime:
    """The most reliable capture time for a sighting (§6).

    EXIF `DateTimeOriginal` (`exif_taken_at`) wins when present (trip-local,
    tz-naive); otherwise the client-reported `captured_at` (UTC).
    """
    if sighting.photo is not None and sighting.photo.exif_taken_at is not None:
        return sighting.photo.exif_taken_at
    return sighting.captured_at


def _sighting_key(sighting: SightingRecord) -> tuple[date, time]:
    """Tz-agnostic ordering key for a sighting (date, then naive time-of-day).

    `exif_taken_at` is tz-naive while `captured_at` is tz-aware, so comparing
    the datetimes directly would raise `TypeError`; `.date()` and `.time()`
    (both tz-naive) sidestep that while still breaking same-day ties by clock
    time so "closest in time" is resolved correctly.
    """
    ts = _best_timestamp(sighting)
    return (ts.date(), ts.time())


def find_gaps(
    itinerary: list[ItineraryDay],
    sightings: list[SightingRecord],
    today: date,
) -> list[ItineraryDay]:
    """Itinerary days in the past (`< today`) with no sighting on that date.

    A sighting "covers" an itinerary day when its best timestamp
    (`exif_taken_at` if present else `captured_at`) falls on that date. Returns
    the uncovered past days in itinerary order.
    """
    covered = {_best_timestamp(s).date() for s in sightings}
    return [day for day in itinerary if day.date < today and day.date not in covered]


def _evidence(sighting: SightingRecord) -> dict[str, str]:
    """Render one sighting as a `nearest_evidence` anchor (`sighting_id` + `ts`)."""
    ts = _best_timestamp(sighting)
    return {"sighting_id": sighting.id, "ts": ts.isoformat()}


def reconstruct_day(day: ItineraryDay, sightings: list[SightingRecord]) -> dict:
    """Build a `trail_reconstructed` event payload for one gap day.

    `nearest_evidence` anchors the inference to the sightings closest in time
    before and after the gap day: `before`/`after` are each
    `{sighting_id, ts}` or `None` (no sighting on that side). The whole
    `nearest_evidence` is `None` only when there are no sightings at all. A gap
    day by construction has no sighting on its own date, so every sighting is
    strictly before or after it.
    """
    before: dict[str, str] | None = None
    after: dict[str, str] | None = None

    before_sightings = [s for s in sightings if _best_timestamp(s).date() < day.date]
    if before_sightings:
        # Closest before = the latest sighting strictly before the gap day.
        before = _evidence(max(before_sightings, key=_sighting_key))

    after_sightings = [s for s in sightings if _best_timestamp(s).date() > day.date]
    if after_sightings:
        # Closest after = the earliest sighting strictly after the gap day.
        after = _evidence(min(after_sightings, key=_sighting_key))

    nearest_evidence = (
        None if (before is None and after is None) else {"before": before, "after": after}
    )

    return {
        "date": day.date.isoformat(),
        "park": day.park,
        "lodge_name": day.lodge_name,
        "inferred_from": "itinerary",
        "nearest_evidence": nearest_evidence,
    }


async def reconstruct_trail(repo: CaseRepository, case_id: str) -> dict:
    """Reconstruct missing trail-journal days for one case (Phase B §6).

    Loads the case; no-ops unless it is `IN_TRIP` with a `travel_date` and an
    accepted immutable booking. For each gap
    day, per-day idempotency via
    `repo.mark_webhook_processed("trail_gap", f"{case_id}:{date.isoformat()}")`
    — a duplicate day is skipped; a first-time day appends a
    `trail_reconstructed` `CaseEvent` (actor ``"system"``).

    Never raises: logs and swallows so callers (`BackgroundTasks`, the
    internal/staff routes) never see an exception. The mark-then-act pattern
    unmarks a day if its event append fails, so a genuinely-failed day can be
    retried on a later run rather than being permanently misclassified as done.

    Returns:
        ``{"reconstructed": [<reconstruct_day payload>, ...], "skipped_existing": n}``
    """
    try:
        case = await repo.get(case_id)
        if case is None:
            logger.info("reconstruct_trail: case %s not found — no-op", case_id)
            return {"reconstructed": [], "skipped_existing": 0}

        if case.current_step != SafariJourneyStep.IN_TRIP:
            logger.info(
                "reconstruct_trail: case %s in %s, not IN_TRIP — no-op",
                case_id,
                case.current_step.value,
            )
            return {"reconstructed": [], "skipped_existing": 0}

        travel_date = case.preferences.travel_date if case.preferences else None
        if travel_date is None:
            logger.info("reconstruct_trail: case %s has no travel_date — no-op", case_id)
            return {"reconstructed": [], "skipped_existing": 0}

        if case.booking is None:
            logger.info("reconstruct_trail: case %s has no accepted booking — no-op", case_id)
            return {"reconstructed": [], "skipped_existing": 0}

        itinerary = [
            ItineraryDay(
                date=day.date,
                park=day.location or (day.lodge.park if day.lodge else None),
                lodge_name=day.lodge.name if day.lodge else None,
            )
            for day in booking_days(case.booking, travel_date)
            if day.date is not None
        ]
        if not itinerary:
            logger.info("reconstruct_trail: case %s itinerary empty — no-op", case_id)
            return {"reconstructed": [], "skipped_existing": 0}

        gaps = find_gaps(itinerary, case.sightings, _utcnow().date())

        reconstructed: list[dict] = []
        skipped_existing = 0
        for day in gaps:
            event_id = f"{case_id}:{day.date.isoformat()}"
            try:
                first_delivery = await repo.mark_webhook_processed("trail_gap", event_id)
            except Exception:  # noqa: BLE001 - best-effort; never abort the run
                logger.exception(
                    "reconstruct_trail: dedupe mark failed for %s — skipping day", event_id
                )
                continue
            if not first_delivery:
                skipped_existing += 1
                continue
            try:
                payload = reconstruct_day(day, case.sightings)
                await repo.append_event(
                    case_id,
                    CaseEvent(
                        actor="system",
                        kind="trail_reconstructed",
                        detail=f"reconstructed gap day {day.date.isoformat()} from itinerary",
                        payload=payload,
                    ),
                )
                reconstructed.append(payload)
            except Exception:  # noqa: BLE001 - mark-then-act: unmark so a retry can redo it
                logger.exception(
                    "reconstruct_trail: append failed for %s — unmarking for retry", event_id
                )
                try:
                    await repo.unmark_webhook_processed("trail_gap", event_id)
                except Exception:  # noqa: BLE001 - never raise from a rollback hook
                    logger.exception(
                        "reconstruct_trail: unmark failed for %s — day stays marked", event_id
                    )

        logger.info(
            "reconstruct_trail: case %s reconstructed %d day(s), skipped %d existing",
            case_id,
            len(reconstructed),
            skipped_existing,
        )
        return {"reconstructed": reconstructed, "skipped_existing": skipped_existing}
    except Exception:  # noqa: BLE001 - runner contract: never raise to callers
        logger.exception("reconstruct_trail: unexpected error for case %s — swallowed", case_id)
        return {"reconstructed": [], "skipped_existing": 0}


__all__ = [
    "ItineraryDay",
    "build_itinerary",
    "find_gaps",
    "reconstruct_day",
    "reconstruct_trail",
]
