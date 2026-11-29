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
"""Consent-gated own-GPS service: batch recording, dual-read trail, memoir source.

Responsibilities (plan Task 14):

* Record validated client samples into the dedicated ``location_samples``
  store with per-sample rejections and idempotent batch acks.
* Serve the two-hour live trail through a **dual-read** of the dedicated
  store plus the legacy ``SafariCase.location_trail`` payload, deduped, so
  old payload data and new-store data never diverge or double-draw during
  the bounded compatibility window.
* Provide the memoir/story *consent-qualified* route reader: durable legacy
  ``location_update`` evidence and retained dedicated samples only, never
  social presence and never consent-off intervals.
* Carry the **rollback adapter**: ``TrackingWriteMode.LEGACY`` restores the
  exact pre-Task-14 write path (payload trail + per-sample CaseEvent) for
  emergency rollback, while reads keep working either way.

No chat SSE frames, no per-sample case saves, and no coordinates in logs
ever flow through here.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from enum import Enum
from typing import Any, Iterable

from sqlalchemy.ext.asyncio import AsyncSession

from app.state_schema import CaseEvent, SafariCase
from app.story_privacy import consented_route_segments, valid_wgs84_coordinates
from app.tracking.repository import TrackingRepository
from app.tracking.schema import (
    LocationBatchAck,
    LocationSampleIn,
    LocationSampleRejection,
    validate_sample,
)

logger = logging.getLogger(__name__)

RETENTION_HOURS = 2
RETENTION_SECONDS = RETENTION_HOURS * 60 * 60
MAX_BATCH_SIZE = 100

_LEGACY_ENTRY_WINDOW_SECONDS = RETENTION_SECONDS


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def _dedupe_key(point: dict[str, Any]) -> tuple[str, str, str]:
    """Stable cross-source identity: rounded coordinates + capture time."""
    try:
        lat = f"{float(point['lat']):.5f}"
        lng = f"{float(point['lng']):.5f}"
    except (TypeError, ValueError, KeyError):
        lat, lng = str(point.get("lat")), str(point.get("lng"))
    ts = str(point.get("ts") or "")
    return (lat, lng, ts)


class TrackingWriteMode(str, Enum):
    """Storage routing for GPS writes.

    ``DEDICATED`` is the Task 14 contract: only ``location_samples`` rows,
    no per-sample CaseEvents, no case payload mutation. ``LEGACY`` is the
    rollback adapter — the exact pre-Task-14 write path (pruned payload
    trail + per-sample ``location_update`` CaseEvent) for emergency use.
    Reads stay dual-read in both modes so switching is lossless.
    """

    DEDICATED = "dedicated"
    LEGACY = "legacy"


class TrackingService:
    """Own-GPS recorder backend. One instance per request/session."""

    def __init__(
        self,
        session: AsyncSession,
        *,
        write_mode: TrackingWriteMode = TrackingWriteMode.DEDICATED,
        dual_read_legacy: bool = True,
    ) -> None:
        self._session = session
        self._repo = TrackingRepository(session)
        self._write_mode = write_mode
        self._dual_read_legacy = dual_read_legacy

    # -- writes -------------------------------------------------------------

    async def record_batch(
        self,
        case_id: str,
        samples: list[LocationSampleIn],
        *,
        now: datetime | None = None,
    ) -> LocationBatchAck:
        """Validate and store a bounded batch; ack per sample.

        Invalid samples are rejected individually (never poison the batch);
        duplicates (within the batch or already stored) are acked without a
        second row. Expired samples are rejected as ``expired`` — the two
        hour window is enforced at admission, so nothing silently ages out
        of a batch the client believes was delivered.
        """
        now = _as_utc(now) if now is not None else _utcnow()
        acked: list[str] = []
        rejected: list[LocationSampleRejection] = []
        to_store: list[dict] = []
        seen: set[str] = set()
        for sample in samples:
            if sample.sample_id in seen:
                rejected.append(
                    LocationSampleRejection(sample_id=sample.sample_id, reason="duplicate")
                )
                continue
            seen.add(sample.sample_id)
            reason = validate_sample(sample, now=now, retention_seconds=RETENTION_SECONDS)
            if reason is not None:
                rejected.append(LocationSampleRejection(sample_id=sample.sample_id, reason=reason))
                continue
            to_store.append(
                {
                    "sample_id": sample.sample_id,
                    "lat": sample.lat,
                    "lng": sample.lng,
                    "accuracy_m": sample.accuracy_m,
                    "captured_at": _as_utc(sample.ts),
                }
            )
        if to_store:
            try:
                acked.extend(await self._repo.insert_samples(case_id, to_store, now=now))
                # The request-scoped ``session_scope`` does not auto-commit,
                # so persist the batch before acking (mirrors the
                # trail-sharing purge convention).
                await self._session.commit()
            except Exception:  # pragma: no cover - defensive: storage outage
                logger.exception("dedicated GPS store write failed for case %s", case_id)
                raise
        return LocationBatchAck(acked=acked, rejected=rejected, server_time=now)

    # -- reads --------------------------------------------------------------

    async def get_trail(self, case: SafariCase, *, now: datetime | None = None) -> list[dict]:
        """Return the client's two-hour trail: dedicated store + legacy payload.

        Response entries keep the legacy shape (``lat``, ``lng``, optional
        ``accuracy_m``, ISO ``ts``) so existing client/ops readers are
        unchanged. Both sources are pruned to the retention window and
        deduped on rounded coordinates + timestamp so a backfilled legacy
        point and its dedicated copy never appear twice.
        """
        now = _as_utc(now) if now is not None else _utcnow()
        cutoff = now - timedelta(seconds=RETENTION_SECONDS)
        points: list[dict] = []
        if self._dual_read_legacy:
            points.extend(
                point for point in _legacy_trail_points(case) if _within_window(point, cutoff)
            )
        samples = await self._repo.list_samples(case.id, since=cutoff)
        for row in samples:
            points.append(
                {
                    "lat": row.lat,
                    "lng": row.lng,
                    **({"accuracy_m": row.accuracy_m} if row.accuracy_m is not None else {}),
                    "ts": _iso(row.captured_at),
                }
            )
        deduped: dict[tuple[str, str, str], dict] = {}
        for point in points:
            deduped.setdefault(_dedupe_key(point), point)
        return sorted(deduped.values(), key=lambda point: point.get("ts") or "")

    async def latest_point(self, case: SafariCase, *, now: datetime | None = None) -> dict | None:
        trail = await self.get_trail(case, now=now)
        return trail[-1] if trail else None

    async def purge_case_samples(self, case_id: str) -> int:
        """Consent withdrawal / trip end: purge every retained sample."""
        deleted = await self._repo.delete_case_samples(case_id)
        await self._session.commit()
        return deleted

    # -- memoir / story consent-qualified source ----------------------------

    async def consented_route_points(
        self,
        case: SafariCase,
        events: Iterable[CaseEvent],
        *,
        now: datetime | None = None,
    ) -> list[dict]:
        """Durable memoir/story route points, consent-qualified.

        Sources, in order of precedence:

        1. Legacy ``location_update`` CaseEvent evidence grouped by the
           shared consent-segment policy (only intervals where sharing was
           explicitly enabled).
        2. Retained dedicated-store samples (admission already required the
           sharing consent, and rows are purged on withdrawal/trip end).

        The two sources are deduped so a migrated case contributes each
        point once. Social/community presence is never a source here.
        """
        now = _as_utc(now) if now is not None else _utcnow()
        points: list[dict] = []
        for segment in consented_route_segments(events):
            points.extend(segment)
        samples = await self._repo.list_samples(case.id, since=None)
        for row in samples:
            if row.expires_at is not None and _as_utc(row.expires_at) <= now:
                continue  # expired retention — not a durable source
            points.append({"lat": row.lat, "lng": row.lng, "ts": _iso(row.captured_at)})
        deduped: dict[tuple[str, str, str], dict] = {}
        for point in points:
            if not valid_wgs84_coordinates(point.get("lat"), point.get("lng")):
                continue
            deduped.setdefault(_dedupe_key(point), point)
        return [deduped[key] for key in sorted(deduped, key=lambda k: deduped[k].get("ts") or "")]

    # -- rollback adapter ---------------------------------------------------

    def record_legacy(
        self, case: SafariCase, sample: LocationSampleIn, *, now: datetime
    ) -> list[dict]:
        """Pre-Task-14 write path, preserved byte-for-byte for rollback.

        Prunes ``SafariCase.location_trail`` to the two-hour window, appends
        the entry, and returns the pruned trail for the caller to persist
        (plus the payload for a ``location_update`` CaseEvent). Only used
        when ``TRACKING_STORE_MODE=legacy``.
        """
        entry = {
            "lat": sample.lat,
            "lng": sample.lng,
            **({"accuracy_m": sample.accuracy_m} if sample.accuracy_m is not None else {}),
            **({"heading_deg": sample.heading_deg} if sample.heading_deg is not None else {}),
            **({"speed_mps": sample.speed_mps} if sample.speed_mps is not None else {}),
            "ts": _iso(_as_utc(sample.ts)),
        }
        cutoff = (now - timedelta(seconds=_LEGACY_ENTRY_WINDOW_SECONDS)).isoformat()
        pruned = [e for e in case.location_trail if str(e.get("ts", "")) >= cutoff]
        pruned.append(entry)
        case.location_trail = pruned
        return pruned


# ---------------------------------------------------------------------------
# Legacy payload helpers (shared by the dual-read and the rollback adapter)
# ---------------------------------------------------------------------------


def _legacy_trail_points(case: SafariCase) -> list[dict]:
    points: list[dict] = []
    for entry in case.location_trail or []:
        if not isinstance(entry, dict):
            continue
        point = {
            "lat": entry.get("lat"),
            "lng": entry.get("lng"),
            "ts": entry.get("ts"),
        }
        if entry.get("accuracy_m") is not None:
            point["accuracy_m"] = entry["accuracy_m"]
        # Legacy entries may still carry orientation/speed; pass them through
        # so existing ops/client readers keep their display fidelity during
        # the compatibility window. Dedicated-store entries never have them.
        if entry.get("heading_deg") is not None:
            point["heading_deg"] = entry["heading_deg"]
        if entry.get("speed_mps") is not None:
            point["speed_mps"] = entry["speed_mps"]
        points.append(point)
    return points


def _within_window(point: dict, cutoff: datetime) -> bool:
    ts = _parse_ts(point.get("ts"))
    return ts is not None and ts >= cutoff


def _parse_ts(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return _as_utc(value)
    if isinstance(value, str) and value:
        try:
            return _as_utc(datetime.fromisoformat(value.replace("Z", "+00:00")))
        except ValueError:
            return None
    return None


def _iso(value: datetime) -> str:
    return _as_utc(value).isoformat()


__all__ = [
    "MAX_BATCH_SIZE",
    "RETENTION_HOURS",
    "RETENTION_SECONDS",
    "TrackingService",
    "TrackingWriteMode",
]
