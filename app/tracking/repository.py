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
"""SQL repository for the dedicated own-GPS telemetry tables.

Uses the Task 12 ``location_samples`` table (reused verbatim — Task 14 adds
no new telemetry tables). All writes are idempotent on
``(case_id, sample_id)`` so the client outbox can retry batches safely, and
every read is bounded by the retention window.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.map_models import LocationSampleORM

logger = logging.getLogger(__name__)

_DEFAULT_WINDOW = timedelta(hours=2)
_READ_LIMIT = 5_000


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


class TrackingRepository:
    """Bounded, idempotent storage for private own-GPS samples."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def insert_samples(
        self,
        case_id: str,
        samples: list[dict],
        *,
        retention: timedelta = _DEFAULT_WINDOW,
        now: datetime | None = None,
    ) -> list[str]:
        """Insert samples idempotently; return the acked sample ids.

        Each ``sample`` dict needs ``sample_id``, ``lat``, ``lng``, optional
        ``accuracy_m`` and ``captured_at`` (aware or naive UTC). A
        ``(case_id, sample_id)`` collision is treated as a duplicate ack —
        outbox retries must never store a sample twice.
        """
        if not samples:
            return []
        now = _as_utc(now) if now is not None else _utcnow()
        batch_ids = [str(sample["sample_id"]) for sample in samples]
        existing = set(
            (
                await self._session.execute(
                    select(LocationSampleORM.sample_id).where(
                        LocationSampleORM.case_id == case_id,
                        LocationSampleORM.sample_id.in_(batch_ids),
                    )
                )
            ).scalars()
        )
        rows: list[LocationSampleORM] = []
        acked: list[str] = []
        for sample in samples:
            sample_id = str(sample["sample_id"])
            if sample_id in existing:
                acked.append(sample_id)
                continue
            captured_at = sample.get("captured_at")
            rows.append(
                LocationSampleORM(
                    case_id=case_id,
                    sample_id=sample_id,
                    source=str(sample.get("source") or "own_gps"),
                    lat=float(sample["lat"]),
                    lng=float(sample["lng"]),
                    accuracy_m=sample.get("accuracy_m"),
                    captured_at=_as_utc(captured_at) if captured_at else now,
                    received_at=now,
                    expires_at=_as_utc(captured_at) + retention if captured_at else now + retention,
                )
            )
            acked.append(sample_id)
        if rows:
            self._session.add_all(rows)
            try:
                await self._session.flush()
            except IntegrityError:
                # A concurrent writer stored one of these ids first. Roll the
                # batch back to the last clean state and replay row-by-row,
                # skipping duplicates, so the batch still acks idempotently.
                await self._session.rollback()
                acked = await self._insert_row_by_row(
                    case_id, samples, retention=retention, now=now
                )
        return acked

    async def _insert_row_by_row(
        self,
        case_id: str,
        samples: list[dict],
        *,
        retention: timedelta,
        now: datetime,
    ) -> list[str]:
        acked: list[str] = []
        for sample in samples:
            sample_id = str(sample["sample_id"])
            captured_at = sample.get("captured_at")
            row = LocationSampleORM(
                case_id=case_id,
                sample_id=sample_id,
                source=str(sample.get("source") or "own_gps"),
                lat=float(sample["lat"]),
                lng=float(sample["lng"]),
                accuracy_m=sample.get("accuracy_m"),
                captured_at=_as_utc(captured_at) if captured_at else now,
                received_at=now,
                expires_at=_as_utc(captured_at) + retention if captured_at else now + retention,
            )
            self._session.add(row)
            try:
                await self._session.flush()
                acked.append(sample_id)
            except IntegrityError:
                await self._session.rollback()
                acked.append(sample_id)  # duplicate — already durably stored
        return acked

    async def list_samples(
        self,
        case_id: str,
        *,
        since: datetime | None = None,
        limit: int = _READ_LIMIT,
    ) -> list[LocationSampleORM]:
        """Return retained samples ordered by capture time (bounded)."""
        query = (
            select(LocationSampleORM)
            .where(LocationSampleORM.case_id == case_id)
            .order_by(LocationSampleORM.captured_at.asc(), LocationSampleORM.sample_id.asc())
            .limit(limit)
        )
        if since is not None:
            query = query.where(LocationSampleORM.captured_at >= _as_utc(since))
        return list((await self._session.execute(query)).scalars())

    async def latest_sample(self, case_id: str) -> LocationSampleORM | None:
        row = await self._session.execute(
            select(LocationSampleORM)
            .where(LocationSampleORM.case_id == case_id)
            .order_by(LocationSampleORM.captured_at.desc(), LocationSampleORM.sample_id.desc())
            .limit(1)
        )
        return row.scalars().first()

    async def count_samples(self, case_id: str) -> int:
        result = await self._session.execute(
            select(func.count())
            .select_from(LocationSampleORM)
            .where(LocationSampleORM.case_id == case_id)
        )
        return int(result.scalar_one())

    async def delete_case_samples(self, case_id: str) -> int:
        """Purge every sample for a case (consent withdrawal / case deletion)."""
        result = await self._session.execute(
            delete(LocationSampleORM).where(LocationSampleORM.case_id == case_id)
        )
        return int(result.rowcount or 0)

    async def purge_expired(self, *, now: datetime | None = None, limit: int = 5_000) -> int:
        """Bounded retention sweep: delete samples past their expiry."""
        now = _as_utc(now) if now is not None else _utcnow()
        expired_ids = (
            (
                await self._session.execute(
                    select(LocationSampleORM.id)
                    .where(LocationSampleORM.expires_at.is_not(None))
                    .where(LocationSampleORM.expires_at <= now)
                    .limit(limit)
                )
            )
            .scalars()
            .all()
        )
        if not expired_ids:
            return 0
        result = await self._session.execute(
            delete(LocationSampleORM).where(LocationSampleORM.id.in_(expired_ids))
        )
        # Commit here (mirroring trail_sharing's purge convention): the
        # bounded sweep is called with its own request-scoped session.
        await self._session.commit()
        return int(result.rowcount or 0)


def new_sample_id() -> str:
    """Server-side UUID for legacy single-breadcrumb posts (no client id)."""
    return str(uuid4())


__all__ = ["TrackingRepository", "new_sample_id"]
