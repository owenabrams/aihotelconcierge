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
"""Bounded retention sweep and evidence-only legacy trail backfill (Task 14).

Two concerns live here:

* **Retention sweep** — delete ``location_samples`` rows past their expiry
  (the two-hour admission window sets ``expires_at``; the sweep makes it a
  hard guarantee, catching rows written before an outage or clock drift).
  Invoked by ``POST /internal/tracking/sweep`` on the Cloud Scheduler cron
  pattern shared by ``/internal/trails/purge``.
* **Legacy backfill** — one-time, resumable migration of the legacy
  ``SafariCase.location_trail`` payload trail into the dedicated store.
  Only *still-eligible* points are migrated: finite WGS84 coordinates,
  captured inside a consent-on segment (per the shared
  ``story_privacy`` policy), and not past the two-hour retention window.
  After a case's points are validated and inserted, the legacy payload
  trail is pruned so dual-read never double-counts. The sweep is
  checkpointed by case id and safe to re-run (sample ids are deterministic
  from the source point).
"""

from __future__ import annotations

import hashlib
import logging
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.state_schema import CaseEvent, CaseEventORM, CaseORM
from app.story_privacy import consented_route_segments, valid_wgs84_coordinates
from app.tracking.repository import TrackingRepository
from app.tracking.service import RETENTION_SECONDS

logger = logging.getLogger(__name__)

_DEFAULT_BACKFILL_CASES = 200


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def _stable_sample_id(case_id: str, point: dict[str, Any]) -> str:
    """Deterministic sample id so re-running the backfill is a no-op."""
    digest = hashlib.sha256(
        f"{case_id}|{point.get('lat')}|{point.get('lng')}|{point.get('ts')}".encode()
    ).hexdigest()
    return f"bf{digest[:56]}"  # 58 chars, inside the 64-char column limit


async def sweep_expired_samples(
    session: AsyncSession, *, now: datetime | None = None, limit: int = 5_000
) -> int:
    """Delete expired dedicated samples. Returns the deleted row count."""
    return await TrackingRepository(session).purge_expired(now=now, limit=limit)


def _consented_point_keys(events: list[CaseEvent]) -> set[tuple[str, str, str]]:
    """Rounded (lat, lng, ts) keys recorded while sharing was enabled."""
    keys: set[tuple[str, str, str]] = set()
    for segment in consented_route_segments(events):
        for point in segment:
            keys.add(
                (
                    f"{float(point['lat']):.5f}",
                    f"{float(point['lng']):.5f}",
                    str(point.get("ts") or ""),
                )
            )
    return keys


def _still_eligible(
    points: list[dict], consented: set[tuple[str, str, str]], now: datetime
) -> list[dict]:
    cutoff = now - timedelta(seconds=RETENTION_SECONDS)
    eligible: list[dict] = []
    for point in points:
        if not isinstance(point, dict) or not valid_wgs84_coordinates(
            point.get("lat"), point.get("lng")
        ):
            continue
        key = (
            f"{float(point['lat']):.5f}",
            f"{float(point['lng']):.5f}",
            str(point.get("ts") or ""),
        )
        if key not in consented:
            continue
        try:
            ts = datetime.fromisoformat(str(point.get("ts", "")).replace("Z", "+00:00"))
        except ValueError:
            continue
        if _as_utc(ts) < cutoff:
            continue  # past the retention window — do not migrate stale data
        eligible.append(point)
    return eligible


async def backfill_legacy_trails(
    session: AsyncSession,
    *,
    now: datetime | None = None,
    case_limit: int = _DEFAULT_BACKFILL_CASES,
    after_case_id: str | None = None,
) -> dict[str, Any]:
    """Migrate still-eligible legacy payload points into the dedicated store.

    Resumable: pass ``after_case_id`` (the last processed id) to continue.
    After inserting a case's eligible points, the legacy payload trail is
    pruned (``location_trail`` cleared) so dual-read dedupe is never the
    only thing keeping old data honest. Consent evidence must exist in the
    CaseEvent log — a payload trail with no consent history is dropped,
    never migrated.
    """
    now = _as_utc(now) if now is not None else _utcnow()
    repo = TrackingRepository(session)
    summary: dict[str, Any] = {
        "cases_scanned": 0,
        "samples_backfilled": 0,
        "cases_pruned": 0,
        "cases_dropped_no_consent": 0,
        "next_after_case_id": after_case_id,
    }

    query = select(CaseORM).order_by(CaseORM.id.asc()).limit(case_limit)
    if after_case_id:
        query = query.where(CaseORM.id > after_case_id)
    cases = (await session.execute(query)).scalars().all()

    for row in cases:
        summary["next_after_case_id"] = row.id
        payload = row.payload or {}
        legacy_points = payload.get("location_trail") or []
        if not isinstance(legacy_points, list) or not legacy_points:
            continue
        summary["cases_scanned"] += 1
        event_rows = (
            (
                await session.execute(
                    select(CaseEventORM)
                    .where(CaseEventORM.case_id == row.id)
                    .order_by(CaseEventORM.ts.asc())
                )
            )
            .scalars()
            .all()
        )
        events = [CaseEvent.model_validate(event.payload) for event in event_rows]
        consented = _consented_point_keys(events)
        eligible = _still_eligible(legacy_points, consented, now)
        if not eligible:
            summary["cases_dropped_no_consent"] += 1
            # Uneligible payload data is pruned too: it is either stale
            # (past retention) or lacks consent evidence, and keeping it
            # would make the legacy payload a coordinate store again.
            # Assign a fresh dict: re-assigning the same mutated object is
            # not detected as a column change by SQLAlchemy's unit of work.
            row.payload = {**payload, "location_trail": []}
            summary["cases_pruned"] += 1
            continue
        samples = [
            {
                "sample_id": _stable_sample_id(row.id, point),
                "lat": float(point["lat"]),
                "lng": float(point["lng"]),
                "accuracy_m": point.get("accuracy_m"),
                "captured_at": datetime.fromisoformat(str(point["ts"]).replace("Z", "+00:00")),
            }
            for point in eligible
        ]
        summary["samples_backfilled"] += len(await repo.insert_samples(row.id, samples, now=now))
        row.payload = {**payload, "location_trail": []}
        summary["cases_pruned"] += 1

    await session.commit()
    return summary


__all__ = ["backfill_legacy_trails", "sweep_expired_samples"]
