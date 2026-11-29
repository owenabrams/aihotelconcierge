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
"""Phase 5 (map/memoir rollout): crowdsourced trail aggregation.

Covers the four PRIVACY-SENSITIVE invariants the task explicitly requires
and forbids skipping/weakening:
  (a) no aggregation happens without consent
  (b) an aggregated trail IS created (and returned) when consent was given
  (c) aggregated records never expose case_id / client_email / client name
  (d) the 30-day purge actually removes aged aggregated records

Also covers the HTTP surface: `POST /api/cases/{id}/rating` with
`share_trail_consent`, `GET /api/cases/{id}/crowdsourced-trails`, and the
internal `POST /internal/trails/purge` cron route.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app.db import CaseRepository, session_scope
from app.state_schema import AggregatedTrailPointORM, ProposalRecord, SafariJourneyStep
from app.trail_sharing import (
    aggregate_trail_if_consented,
    get_aggregated_trails_for_package,
    purge_expired_aggregated_trails,
)

from .conftest import INTERNAL_TOKEN, internal_headers

pytestmark = pytest.mark.asyncio

PACKAGE_ID = "pkg-serengeti-trail-test"

SAMPLE_TRAIL = [
    {"lat": -2.33, "lng": 34.83, "ts": "2026-07-10T08:00:00+00:00"},
    {"lat": -2.34, "lng": 34.85, "ts": "2026-07-10T08:05:00+00:00"},
    {"lat": -2.35, "lng": 34.87, "ts": "2026-07-10T08:10:00+00:00"},
]


async def _seed_post_trip_with_trail(
    api_client,
    *,
    name: str = "Amara",
    email: str = "amara@example.com",
    package_id: str | None = PACKAGE_ID,
    trail: list[dict] | None = None,
) -> str:
    """Create a case and force it into POST_TRIP with a location_trail + proposal."""
    resp = await api_client.post("/api/cases", json={"name": name, "email": email})
    assert resp.status_code == 200, resp.text
    case_id = resp.json()["case"]["id"]

    async with session_scope() as session:
        repo = CaseRepository(session)
        case = await repo.get(case_id)
        assert case is not None
        update: dict = {
            "current_step": SafariJourneyStep.POST_TRIP,
            "trip_ended_at": datetime(2026, 7, 12, 18, 0, tzinfo=timezone.utc),
            "location_trail": trail if trail is not None else list(SAMPLE_TRAIL),
        }
        if package_id is not None:
            update["proposals"] = [
                ProposalRecord(
                    version=1,
                    package_id=package_id,
                    price_usd=4200.0,
                    html_artifact_id="proposal-v1",
                    token="tok-1",
                )
            ]
        seeded = case.model_copy(update=update)
        await repo.save(seeded)
    return case_id


# ---------------------------------------------------------------------------
# (a) No aggregation without consent
# ---------------------------------------------------------------------------


async def test_no_aggregation_without_consent_unit(api_client) -> None:
    """`aggregate_trail_if_consented` is a strict no-op when consent=False.

    Takes the `api_client` fixture (unused directly) purely so the app
    lifespan runs first and creates the tables in the fixture's fresh
    per-test sqlite DB — mirrors how every other test in this suite gets a
    usable schema.
    """
    async with session_scope() as session:
        count = await aggregate_trail_if_consented(
            session,
            package_id=PACKAGE_ID,
            park="Serengeti NP",
            trail=list(SAMPLE_TRAIL),
            consent=False,
        )
        assert count == 0

        points = await get_aggregated_trails_for_package(session, PACKAGE_ID)
        assert points == []


async def test_rating_without_consent_does_not_aggregate(api_client) -> None:
    """Submitting a rating with the default (False) consent aggregates nothing."""
    case_id = await _seed_post_trip_with_trail(api_client)

    resp = await api_client.post(f"/api/cases/{case_id}/rating", json={"stars": 5})
    assert resp.status_code == 200, resp.text

    async with session_scope() as session:
        points = await get_aggregated_trails_for_package(session, PACKAGE_ID)
    assert points == []

    # The crowdsourced-trails read route agrees: nothing to show yet.
    resp = await api_client.get(f"/api/cases/{case_id}/crowdsourced-trails")
    assert resp.status_code == 200
    assert resp.json() == {"points": []}


# ---------------------------------------------------------------------------
# (b) Aggregated trail IS created + returned when consent was given
# ---------------------------------------------------------------------------


async def test_aggregation_created_with_consent_unit(api_client) -> None:
    async with session_scope() as session:
        count = await aggregate_trail_if_consented(
            session,
            package_id=PACKAGE_ID,
            park="Serengeti NP",
            trail=list(SAMPLE_TRAIL),
            consent=True,
        )
        assert count == len(SAMPLE_TRAIL)

        points = await get_aggregated_trails_for_package(session, PACKAGE_ID)
        assert len(points) == len(SAMPLE_TRAIL)
        lats = sorted(p["lat"] for p in points)
        assert lats == sorted(p["lat"] for p in SAMPLE_TRAIL)


async def test_rating_with_consent_aggregates_and_is_returned(api_client) -> None:
    """Consent=True on the rating call anonymizes+stores the trail, keyed by
    package_id, and the client-facing crowdsourced-trails route returns it."""
    case_id = await _seed_post_trip_with_trail(api_client)

    resp = await api_client.post(
        f"/api/cases/{case_id}/rating",
        json={"stars": 5, "comment": "Loved it!", "share_trail_consent": True},
    )
    assert resp.status_code == 200, resp.text

    async with session_scope() as session:
        points = await get_aggregated_trails_for_package(session, PACKAGE_ID)
    assert len(points) == len(SAMPLE_TRAIL)

    # Client-facing read route surfaces the same points.
    resp = await api_client.get(f"/api/cases/{case_id}/crowdsourced-trails")
    assert resp.status_code == 200
    body = resp.json()
    assert len(body["points"]) == len(SAMPLE_TRAIL)
    for p in body["points"]:
        assert set(p.keys()) == {"lat", "lng", "recorded_at"}


async def test_consent_aggregation_is_a_noop_without_a_booked_package(api_client) -> None:
    """No proposal/package on the case -> consent is accepted but nothing to
    key the aggregation to, so it aggregates 0 points (best-effort, must not
    fail the rating submission)."""
    case_id = await _seed_post_trip_with_trail(api_client, package_id=None)

    resp = await api_client.post(
        f"/api/cases/{case_id}/rating",
        json={"stars": 4, "share_trail_consent": True},
    )
    assert resp.status_code == 200, resp.text

    resp = await api_client.get(f"/api/cases/{case_id}/crowdsourced-trails")
    assert resp.status_code == 200
    assert resp.json() == {"points": []}


# ---------------------------------------------------------------------------
# (c) Aggregated records never expose case_id / client_email / client name
# ---------------------------------------------------------------------------


async def test_aggregated_records_never_expose_case_or_client_identity(api_client) -> None:
    """End-to-end: after a consenting rating, inspect the raw ORM rows and the
    public read route — neither carries case_id, client_email, or client
    name. The table schema itself has no such columns."""
    case_id = await _seed_post_trip_with_trail(
        api_client, name="Daniel Otieno", email="daniel.otieno@example.com"
    )

    resp = await api_client.post(
        f"/api/cases/{case_id}/rating",
        json={"stars": 5, "share_trail_consent": True},
    )
    assert resp.status_code == 200, resp.text

    # The ORM class has no case_id/email/name columns at all.
    column_names = {c.name for c in AggregatedTrailPointORM.__table__.columns}
    assert "case_id" not in column_names
    assert "client_email" not in column_names
    assert "client_name" not in column_names
    assert column_names == {"id", "package_id", "park", "lat", "lng", "recorded_at", "created_at"}

    async with session_scope() as session:
        points = await get_aggregated_trails_for_package(session, PACKAGE_ID)
    assert len(points) > 0
    for p in points:
        serialized = str(p)
        assert case_id not in serialized
        assert "daniel.otieno@example.com" not in serialized
        assert "Daniel Otieno" not in serialized

    # The public HTTP read route is equally clean.
    resp = await api_client.get(f"/api/cases/{case_id}/crowdsourced-trails")
    body_text = resp.text
    assert case_id not in body_text
    assert "daniel.otieno@example.com" not in body_text
    assert "Daniel Otieno" not in body_text


# ---------------------------------------------------------------------------
# (d) 30-day purge actually removes aged aggregated records
# ---------------------------------------------------------------------------


async def test_purge_removes_aged_records_keeps_fresh_ones(api_client) -> None:
    from app.state_schema import _new_id

    now = datetime.now(timezone.utc)
    async with session_scope() as session:
        old_row = AggregatedTrailPointORM(
            id=_new_id(),
            package_id=PACKAGE_ID,
            park="Serengeti NP",
            lat=-2.33,
            lng=34.83,
            recorded_at=now - timedelta(days=40),
            created_at=now - timedelta(days=40),
        )
        fresh_row = AggregatedTrailPointORM(
            id=_new_id(),
            package_id=PACKAGE_ID,
            park="Serengeti NP",
            lat=-2.34,
            lng=34.85,
            recorded_at=now - timedelta(days=1),
            created_at=now - timedelta(days=1),
        )
        session.add_all([old_row, fresh_row])
        await session.commit()

        deleted = await purge_expired_aggregated_trails(session)
        assert deleted == 1

        remaining = await get_aggregated_trails_for_package(session, PACKAGE_ID)
        assert len(remaining) == 1
        assert remaining[0]["lat"] == fresh_row.lat


async def test_internal_purge_endpoint(api_client) -> None:
    """`POST /internal/trails/purge` requires the internal bearer token and
    reports the deleted count (mirrors `/internal/campfire/tick`)."""
    from app.state_schema import _new_id

    now = datetime.now(timezone.utc)
    async with session_scope() as session:
        session.add(
            AggregatedTrailPointORM(
                id=_new_id(),
                package_id=PACKAGE_ID,
                park="Serengeti NP",
                lat=-2.33,
                lng=34.83,
                recorded_at=now - timedelta(days=45),
                created_at=now - timedelta(days=45),
            )
        )
        await session.commit()

    # No token -> 401/403.
    resp = await api_client.post("/internal/trails/purge")
    assert resp.status_code in (401, 403)

    resp = await api_client.post("/internal/trails/purge", headers=internal_headers())
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["deleted"] >= 1
    assert "timestamp" in body
