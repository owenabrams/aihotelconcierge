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
"""Crowdsourced trail aggregation (Phase 5 of the map/memoir rollout).

A client's own `location_trail` is per-case data, subject to the normal
case data-retention window. When a client explicitly opts in (the
"share my trail anonymously with future travelers" toggle surfaced
alongside the post-trip rating — see `RatingRequest.share_trail_consent`
in `app/fast_api_app.py`), a COPY of their trail points is anonymized and
stored here, keyed by `package_id` (never `case_id`), so it survives past
the source case's own retention window and can be shown to other
travelers browsing the same package/park.

Privacy invariants (see the four required tests in
`tests/integration/test_trail_sharing.py`):
  1. No aggregation happens without consent.
  2. Consent creates rows keyed by package_id with the trail's raw point
     data (lat/lng/recorded_at) — nothing else.
  3. Aggregated rows never carry case_id, client_email, or client name —
     `AggregatedTrailPointORM` doesn't even have columns for them.
  4. `purge_expired_aggregated_trails()` removes rows older than
     `AGGREGATED_TRAIL_PURGE_DAYS` (mirrors
     `app/fast_api_app.py::LOCATION_TRAIL_PURGE_DAYS` — the same 30-day
     schedule the design doc specifies for the source `location_trail`).

Purge cron pattern: `POST /internal/trails/purge` (see
`app/fast_api_app.py`) mirrors the existing `POST /internal/campfire/tick`
route (`Depends(require_internal_token)`, called by Cloud Scheduler) —
this repo has no `app/resume_handler.py`-based purge job to mirror instead;
that file exists but only clears an individual case's trail on state
transition, it doesn't run a scheduled aggregate purge.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.state_schema import AggregatedTrailPointORM, _new_id, _utcnow

logger = logging.getLogger(__name__)

AGGREGATED_TRAIL_PURGE_DAYS = 30
"""Same retention window as `LOCATION_TRAIL_PURGE_DAYS` in app/fast_api_app.py."""


async def aggregate_trail_if_consented(
    session: AsyncSession,
    *,
    package_id: str | None,
    park: str | None,
    trail: list[dict],
    consent: bool,
) -> int:
    """Anonymize and store *trail* under *package_id* iff *consent* is True.

    ``trail`` is the case's raw `location_trail` (list of dicts with
    ``lat``/``lng``/``ts``, matching the shape written by
    ``POST /api/cases/{case_id}/location``). Only ``lat``, ``lng``, and the
    point's own ``ts`` (renamed ``recorded_at``) are copied — no case_id,
    client_email, or client name ever touches `AggregatedTrailPointORM`.

    Returns the number of points aggregated (0 when consent is False, the
    trail is empty, or `package_id` is missing — an aggregated trail with no
    package/park linkage would be undiscoverable and orphaned).
    """
    if not consent or not trail or not package_id:
        return 0

    now = _utcnow()
    count = 0
    for point in trail:
        lat = point.get("lat")
        lng = point.get("lng")
        if lat is None or lng is None:
            continue
        recorded_at = None
        ts = point.get("ts")
        if ts:
            try:
                from datetime import datetime

                recorded_at = datetime.fromisoformat(ts)
            except (ValueError, TypeError):
                recorded_at = None
        session.add(
            AggregatedTrailPointORM(
                id=_new_id(),
                package_id=package_id,
                park=park,
                lat=lat,
                lng=lng,
                recorded_at=recorded_at,
                created_at=now,
            )
        )
        count += 1

    if count:
        await session.commit()

    logger.info(
        "aggregated %d anonymized trail point(s) for package %s (consented)",
        count,
        package_id,
    )
    return count


async def get_aggregated_trails_for_package(
    session: AsyncSession, package_id: str, *, park: str | None = None
) -> list[dict]:
    """All anonymized aggregated trail points for *package_id*.

    Returns plain dicts with only ``lat``, ``lng``, ``recorded_at`` — never
    an internal id, case reference, or contributor identity. When *park* is
    given, only points tagged with that park name are returned, so a trip-day
    scoped request sees the current park's trail overlay rather than every
    park in the package.
    """
    stmt = select(AggregatedTrailPointORM).where(
        AggregatedTrailPointORM.package_id == package_id
    )
    if park is not None:
        stmt = stmt.where(AggregatedTrailPointORM.park == park)
    result = await session.execute(stmt)
    rows = result.scalars().all()
    return [
        {
            "lat": row.lat,
            "lng": row.lng,
            "recorded_at": row.recorded_at.isoformat() if row.recorded_at else None,
        }
        for row in rows
    ]


async def get_route_conditions_for_package(
    session: AsyncSession, package_id: str
) -> dict[str, Any]:
    """Recency-coded trail conditions for *package_id*.

    Aggregated trail points are bucketed by how recently they were recorded
    (using each point's ``recorded_at``) so the client map can show a
    traffic-light "route freshness" overlay instead of raw dots:

    * ``green`` — recorded within the last 24 hours (recent activity)
    * ``amber`` — recorded 24–72 hours ago
    * ``red`` — recorded more than 72 hours ago, or no ``recorded_at`` at all
      (i.e. no recent traversals)

    Returns ``{green_count, amber_count, red_count, last_activity}`` where
    ``last_activity`` is the newest ``recorded_at`` as an ISO string (or
    ``None`` when the package has no aggregated points with a timestamp).
    """
    from datetime import timedelta

    now = _utcnow()
    green_cutoff = now - timedelta(hours=24)
    amber_cutoff = now - timedelta(hours=72)

    rows = (
        await session.execute(
            select(AggregatedTrailPointORM).where(
                AggregatedTrailPointORM.package_id == package_id
            )
        )
    ).scalars().all()

    green_count = amber_count = red_count = 0
    last_activity: datetime | None = None
    for row in rows:
        ts = row.recorded_at
        if ts is not None and ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        if ts is None:
            # No recorded traversal time -> treat as "no recent traversals".
            red_count += 1
            continue
        if ts >= green_cutoff:
            green_count += 1
        elif ts >= amber_cutoff:
            amber_count += 1
        else:
            red_count += 1
        if last_activity is None or ts > last_activity:
            last_activity = ts

    return {
        "green_count": green_count,
        "amber_count": amber_count,
        "red_count": red_count,
        "last_activity": last_activity.isoformat() if last_activity else None,
    }


async def purge_expired_aggregated_trails(session: AsyncSession) -> int:
    """Delete aggregated trail rows older than `AGGREGATED_TRAIL_PURGE_DAYS`.

    Purges by the row's own `created_at` (when it was aggregated), matching
    the same 30-day schedule the design doc specifies for the source
    `location_trail`. Returns the number of rows deleted.
    """
    from datetime import timedelta

    cutoff = _utcnow() - timedelta(days=AGGREGATED_TRAIL_PURGE_DAYS)
    stmt = delete(AggregatedTrailPointORM).where(
        AggregatedTrailPointORM.created_at < cutoff
    )
    result = await session.execute(stmt)
    await session.commit()
    deleted = result.rowcount or 0
    if deleted:
        logger.info("purged %d expired aggregated trail point(s)", deleted)
    return deleted
