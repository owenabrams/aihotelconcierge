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
"""Unit tests for dedicated own-GPS tracking (plan Task 14).

Covers the repository's idempotent batch inserts, the bounded retention
sweep, the evidence-only legacy trail backfill (consent required, payload
pruned after validation) and the consent-qualified memoir source reader.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.db import CaseRepository, create_all_tables, get_session_factory
from app.state_schema import CaseEvent, CaseEventORM, ClientProfile, SafariCase
from app.tracking.repository import TrackingRepository
from app.tracking.retention import backfill_legacy_trails
from app.tracking.schema import LocationSampleIn
from app.tracking.service import TrackingService, TrackingWriteMode


def _now() -> datetime:
    return datetime.now(timezone.utc)


@pytest.fixture
async def db_url(tmp_path) -> str:
    path = tmp_path / f"tracking_{uuid.uuid4().hex}.db"
    url = f"sqlite+aiosqlite:///{path}"
    await create_all_tables(url)
    return url


async def _create_case(factory) -> SafariCase:
    async with factory() as session:
        case = SafariCase(user_id="tracking-user", client=ClientProfile(email="gps@example.com"))
        await CaseRepository(session).create(case)
        return case


def _sample(sample_id: str, lat: float, lng: float, *, captured_at: datetime | None = None) -> dict:
    return {
        "sample_id": sample_id,
        "lat": lat,
        "lng": lng,
        "accuracy_m": 11.0,
        "captured_at": captured_at or _now(),
    }


async def test_insert_samples_is_idempotent(db_url: str) -> None:
    factory = get_session_factory(db_url)
    case = await _create_case(factory)
    async with factory() as session:
        repo = TrackingRepository(session)
        first = await repo.insert_samples(
            case.id, [_sample("s-1", 1.0, 2.0), _sample("s-2", 1.1, 2.1)]
        )
        assert first == ["s-1", "s-2"]
        # Duplicate retry (same ids): acked again, never stored twice.
        retry = await repo.insert_samples(
            case.id, [_sample("s-1", 1.0, 2.0), _sample("s-3", 1.2, 2.2)]
        )
        assert retry == ["s-1", "s-3"]
        rows = await repo.list_samples(case.id)
        assert [row.sample_id for row in rows] == ["s-1", "s-2", "s-3"]
        assert await repo.count_samples(case.id) == 3


async def test_purge_expired_deletes_only_stale_rows(db_url: str) -> None:
    factory = get_session_factory(db_url)
    case = await _create_case(factory)
    now = _now()
    async with factory() as session:
        repo = TrackingRepository(session)
        await repo.insert_samples(
            case.id,
            [
                _sample("old", 1.0, 2.0, captured_at=now - timedelta(hours=3)),
                _sample("fresh", 1.1, 2.1, captured_at=now - timedelta(minutes=5)),
            ],
            now=now,
        )
        # The "old" sample was captured past the two-hour window, so its
        # expiry already sits in the past.
        deleted = await repo.purge_expired(now=now)
        assert deleted == 1
        remaining = [row.sample_id for row in await repo.list_samples(case.id)]
        assert remaining == ["fresh"]


async def test_backfill_requires_consent_and_prunes_payload(db_url: str) -> None:
    factory = get_session_factory(db_url)
    case = await _create_case(factory)
    now = _now()
    fresh_ts = now - timedelta(minutes=10)
    stale_ts = now - timedelta(hours=5)
    fresh_iso = fresh_ts.isoformat()
    stale_iso = stale_ts.isoformat()

    async with factory() as session:
        # Consent evidence: sharing on, with fresh samples recorded.
        # (append_event is the repository's committing write path, mirroring
        # how production routes persist these audit rows.)
        repo = CaseRepository(session)
        await repo.append_event(
            case.id,
            CaseEvent(
                actor="client",
                kind="location_sharing_toggled",
                payload={"enabled": True},
                ts=fresh_ts,
            ),
        )
        for lat, lng in ((1.0, 2.0), (1.2, 2.2)):
            await repo.append_event(
                case.id,
                CaseEvent(
                    actor="client",
                    kind="location_update",
                    payload={"lat": lat, "lng": lng, "ts": fresh_iso},
                    ts=fresh_ts + timedelta(seconds=1),
                ),
            )
        stored = await CaseRepository(session).get(case.id)
        assert stored is not None
        updated = stored.model_copy(
            update={
                "location_trail": [
                    {"lat": 1.0, "lng": 2.0, "ts": fresh_iso},  # consented + fresh
                    {"lat": 1.2, "lng": 2.2, "ts": fresh_iso},  # consented + fresh
                    {"lat": 3.0, "lng": 4.0, "ts": stale_iso},  # stale: not migrated
                    {"lat": 5.0, "lng": 6.0, "ts": fresh_iso},  # no consent evidence
                ]
            }
        )
        await CaseRepository(session).save(updated)

    async with factory() as session:
        summary = await backfill_legacy_trails(session, now=now)

    assert summary["samples_backfilled"] == 2
    assert summary["cases_pruned"] == 1
    async with factory() as session:
        rows = await TrackingRepository(session).list_samples(case.id)
        assert len(rows) == 2
        assert {row.lat for row in rows} == {1.0, 1.2}
        assert all(row.sample_id.startswith("bf") for row in rows)
        # The legacy payload trail is pruned after validation.
        stored = await CaseRepository(session).get(case.id)
        assert stored is not None
        assert stored.location_trail == []

        # Re-running the sweep is a no-op (deterministic sample ids).
        again = await backfill_legacy_trails(session, now=now)
        assert again["samples_backfilled"] == 0


async def test_consented_route_points_dedicated_only(db_url: str) -> None:
    """Retained dedicated samples are the consented source on their own."""
    factory = get_session_factory(db_url)
    case = await _create_case(factory)
    now = _now()
    async with factory() as session:
        await TrackingRepository(session).insert_samples(
            case.id,
            [
                _sample("a", 1.0, 2.0, captured_at=now - timedelta(minutes=10)),
                _sample("b", 1.1, 2.1, captured_at=now - timedelta(minutes=5)),
            ],
        )
        points = await TrackingService(session).consented_route_points(case, [], now=now)
    assert [round(p["lat"], 5) for p in points] == [1.0, 1.1]


async def test_consented_route_points_merges_legacy_evidence(db_url: str) -> None:
    """Legacy consented evidence merges with dedicated samples; consent-off
    intervals are never eligible and duplicates collapse to one point."""
    factory = get_session_factory(db_url)
    case = await _create_case(factory)
    now = _now()
    on_ts = now - timedelta(minutes=30)
    fresh_iso = on_ts.isoformat()
    async with factory() as session:
        repo = CaseRepository(session)
        await repo.append_event(
            case.id,
            CaseEvent(
                actor="client", kind="location_sharing_toggled", payload={"enabled": True}, ts=on_ts
            ),
        )
        for lat, lng in ((1.0, 2.0), (1.3, 2.3)):
            await repo.append_event(
                case.id,
                CaseEvent(
                    actor="client",
                    kind="location_update",
                    payload={"lat": lat, "lng": lng, "ts": fresh_iso},
                    ts=on_ts + timedelta(seconds=1),
                ),
            )
        await repo.append_event(
            case.id,
            CaseEvent(
                actor="client",
                kind="location_sharing_toggled",
                payload={"enabled": False},
                ts=on_ts + timedelta(seconds=2),
            ),
        )
        # Consent-off interval point: never eligible.
        await repo.append_event(
            case.id,
            CaseEvent(
                actor="client",
                kind="location_update",
                payload={"lat": 9.0, "lng": 9.0, "ts": fresh_iso},
                ts=on_ts + timedelta(seconds=3),
            ),
        )
        # A dedicated duplicate of the legacy point (as migration produces)
        # plus one distinct retained sample.
        await TrackingRepository(session).insert_samples(
            case.id,
            [
                _sample("dup", 1.0, 2.0, captured_at=on_ts),
                _sample("new", 1.1, 2.1, captured_at=on_ts + timedelta(minutes=1)),
            ],
        )
        events = [
            CaseEvent.model_validate(row.payload)
            for row in (
                await session.execute(
                    select(CaseEventORM)
                    .where(CaseEventORM.case_id == case.id)
                    .order_by(CaseEventORM.ts.asc())
                )
            ).scalars()
        ]
        points = await TrackingService(session).consented_route_points(case, events, now=now)

    keys = [(round(p["lat"], 5), round(p["lng"], 5)) for p in points]
    # Consent-on legacy points + dedicated samples dedupe, sorted by time
    # (the two legacy points share a capture second; the distinct new
    # sample sorts last); the consent-off point never appears.
    assert keys == [(1.0, 2.0), (1.3, 2.3), (1.1, 2.1)]
    assert (9.0, 9.0) not in keys  # consent-off interval never eligible


def test_record_legacy_rollback_adapter_preserves_two_hour_trail() -> None:
    """The rollback adapter reproduces the pre-Task-14 payload write path."""
    now = _now()
    case = SafariCase(
        user_id="rollback-user",
        client=ClientProfile(email="rollback@example.com"),
        location_sharing_enabled=True,
        location_trail=[
            {"lat": 0.0, "lng": 0.0, "ts": (now - timedelta(hours=3)).isoformat()},
            {"lat": 1.0, "lng": 1.0, "ts": (now - timedelta(minutes=5)).isoformat()},
        ],
    )
    service = TrackingService.__new__(TrackingService)  # adapter is pure
    sample = LocationSampleIn(sample_id="legacy-1", lat=2.0, lng=2.0)
    trail = service.record_legacy(case, sample, now=now)
    assert [p["lat"] for p in trail] == [1.0, 2.0]  # stale point pruned
    assert trail[-1]["ts"] == sample.ts.isoformat()


def test_tracking_write_mode_values() -> None:
    assert TrackingWriteMode("dedicated") is TrackingWriteMode.DEDICATED
    assert TrackingWriteMode("legacy") is TrackingWriteMode.LEGACY
