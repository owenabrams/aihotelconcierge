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
"""Unit tests for live community presence (Task 15).

Covers the fail-closed gate, the Postgres fallback geo store, deny paths through
the policy boundary, consent-epoch invalidation, symmetric blocks, emergency
hide, and the coordinate-free serialization contract.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone

import pytest

from app.db import create_all_tables, get_session_factory
from app.presence.repository import PresenceRepository
from app.presence.schema import (
    PresenceContact,
    community_key,
    haversine_m,
    is_valid_coordinate,
)
from app.presence.service import PresenceService, presence_enabled
from app.presence.store import PostgresGeoStore, build_geo_store
from app.settings import Settings


@dataclass(frozen=True)
class _Booking:
    package_id: str = "reserve-pkg"


@dataclass(frozen=True)
class _Case:
    id: str = "case-1"
    company_id: str = "default"
    booking: _Booking = field(default_factory=_Booking)


class _Principal:
    def __init__(self, uid: str, email: str, *, is_staff: bool = False) -> None:
        self.uid = uid
        self.email = email
        self.is_staff = is_staff


def _settings(**overrides) -> Settings:
    kwargs: dict = dict(PRESENCE_ENABLED=True, LIVE_COMMUNITY_ENABLED=True, REDIS_URL=None)
    kwargs.update(overrides)
    return Settings(**kwargs)


@pytest.fixture
async def db_url(tmp_path) -> str:
    path = tmp_path / f"presence_{uuid.uuid4().hex}.db"
    url = f"sqlite+aiosqlite:///{path}"
    await create_all_tables(url)
    return url


async def _seed_zone(repo: PresenceRepository) -> None:
    await repo.create_exclusion_zone(
        tenant_id=None,
        label="platform lodge",
        category="lodge",
        lat=-0.5,
        lng=0.5,
        radius_m=50.0,
    )
    await repo.commit()


async def _verified_member(
    service: PresenceService, case: _Case, principal: _Principal
):
    membership = await service.opt_in(case=case, principal=principal)
    await service._repo.set_eligibility(
        membership.id, adult_status="verified", booking_active=True, suspended_until=None
    )
    await service.commit()
    return await service._repo.get_membership(membership.id)


# ---------------------------------------------------------------------------
# Gate + store selection
# ---------------------------------------------------------------------------


def test_presence_enabled_is_fail_closed() -> None:
    settings = _settings()
    assert presence_enabled(settings, tenant_live_community_enabled=True) is True
    # Any missing value serializes false.
    assert presence_enabled(settings, tenant_live_community_enabled=None) is False
    assert presence_enabled(settings, tenant_live_community_enabled=False) is False
    assert (
        presence_enabled(_settings(PRESENCE_ENABLED=False), tenant_live_community_enabled=True)
        is False
    )
    assert (
        presence_enabled(
            _settings(LIVE_COMMUNITY_ENABLED=False), tenant_live_community_enabled=True
        )
        is False
    )


async def test_build_geo_store_falls_back_without_redis(db_url: str) -> None:
    factory = get_session_factory(db_url)
    async with factory() as session:
        store = build_geo_store(None, PresenceRepository(session))
        assert isinstance(store, PostgresGeoStore)


def test_coordinate_helpers() -> None:
    assert is_valid_coordinate(0.0, 0.0)
    assert not is_valid_coordinate(91.0, 0.0)
    assert not is_valid_coordinate(float("nan"), 0.0)
    assert 0.0 <= haversine_m(0.0, 0.0, 0.001, 0.0) <= 200.0
    assert community_key("t-1", "r-1") == "t-1:r-1"


def test_presence_contact_is_coordinate_free() -> None:
    contact = PresenceContact(member_id="m-1", pseudonym="amber-ibis-abcd")
    assert set(contact.model_dump(mode="json").keys()) == {"member_id", "pseudonym", "distance_m"}
    assert "lat" not in contact.model_dump(mode="json")


# ---------------------------------------------------------------------------
# Store fallback + nearby pipeline
# ---------------------------------------------------------------------------


async def test_heartbeat_suppresses_when_policy_unavailable(db_url: str) -> None:
    factory = get_session_factory(db_url)
    settings = _settings()
    case = _Case()
    async with factory() as session:
        service = PresenceService(session, settings=settings)
        membership = await service.opt_in(case=case, principal=_Principal("u-1", "a@example.com"))
        await service._repo.set_eligibility(
            membership.id, adult_status="verified", booking_active=True, suspended_until=None
        )
        await service.commit()
        # No exclusion-zone policy provisioned -> the safety policy is unavailable.
        outcome = await service.heartbeat(
            case=case, principal=_Principal("u-1", "a@example.com"), lat=0.0, lng=0.0
        )
        assert outcome.allowed is False
        assert "policy_store_unavailable" in outcome.reasons
        # Nothing was written.
        rows = await service._repo.active_rows(
            community_key=service.community_scope(case)[3],
            now=datetime.now(timezone.utc),
        )
        assert rows == []


async def test_heartbeat_denies_unverified_adult(db_url: str) -> None:
    factory = get_session_factory(db_url)
    case = _Case()
    async with factory() as session:
        service = PresenceService(session, settings=_settings())
        await _seed_zone(service._repo)
        await service.opt_in(case=case, principal=_Principal("u-1", "a@example.com"))
        # adult_status stays "unknown" (fail closed until an operator verifies).
        outcome = await service.heartbeat(
            case=case, principal=_Principal("u-1", "a@example.com"), lat=0.0, lng=0.0
        )
        assert outcome.allowed is False
        assert "adult_status_unknown" in outcome.reasons


async def test_nearby_returns_pseudonyms_only(db_url: str) -> None:
    factory = get_session_factory(db_url)
    case = _Case()
    async with factory() as session:
        service = PresenceService(session, settings=_settings())
        await _seed_zone(service._repo)
        a = await _verified_member(service, case, _Principal("u-1", "a@example.com"))
        await _verified_member(service, case, _Principal("u-2", "b@example.com"))

        await service.heartbeat(
            case=case, principal=_Principal("u-1", "a@example.com"), lat=0.0, lng=0.0
        )
        out = await service.heartbeat(
            case=case, principal=_Principal("u-2", "b@example.com"), lat=0.001, lng=0.0
        )
        assert out.allowed is True
        contacts = [c.model_dump(mode="json") for c in out.contacts]
        assert contacts, "member B should see nearby member A"
        # B sees A's member id and pseudonym only, never coordinates.
        assert {c["member_id"] for c in contacts} == {a.id}
        assert contacts[0]["pseudonym"] == a.pseudonym
        assert "lat" not in contacts[0] and "lng" not in contacts[0]


async def test_block_is_symmetric_and_hides_both_ways(db_url: str) -> None:
    factory = get_session_factory(db_url)
    case = _Case()
    async with factory() as session:
        service = PresenceService(session, settings=_settings())
        await _seed_zone(service._repo)
        a = await _verified_member(service, case, _Principal("u-1", "a@example.com"))
        b = await _verified_member(service, case, _Principal("u-2", "b@example.com"))

        await service._repo.create_block(
            tenant_id="default", blocker_member_id=a.id, blocked_member_id=b.id, reason="harassment"
        )
        await service.commit()

        assert await service._repo.list_blocked_member_ids(a.id) == {b.id}
        assert await service._repo.list_blocked_member_ids(b.id) == {a.id}

        await service.heartbeat(
            case=case, principal=_Principal("u-1", "a@example.com"), lat=0.0, lng=0.0
        )
        out = await service.heartbeat(
            case=case, principal=_Principal("u-2", "b@example.com"), lat=0.001, lng=0.0
        )
        assert out.allowed is True
        assert out.contacts == (), "blocked members must not appear to each other"


async def test_emergency_hide_is_immediate_and_durable(db_url: str) -> None:
    factory = get_session_factory(db_url)
    case = _Case()
    async with factory() as session:
        service = PresenceService(session, settings=_settings())
        await _seed_zone(service._repo)
        a = await _verified_member(service, case, _Principal("u-1", "a@example.com"))
        await _verified_member(service, case, _Principal("u-2", "b@example.com"))

        await service.heartbeat(
            case=case, principal=_Principal("u-2", "b@example.com"), lat=0.001, lng=0.0
        )
        # Hide A.
        hidden = await service.set_hidden(
            case=case, principal=_Principal("u-1", "a@example.com"), hidden=True
        )
        assert hidden.emergency_hidden is True
        # A's own stream returns no contacts and never broadcasts.
        out = await service.heartbeat(
            case=case, principal=_Principal("u-1", "a@example.com"), lat=0.0, lng=0.0
        )
        assert out.allowed is True and out.contacts == ()
        # B no longer sees A nearby.
        nearby_b = await service.nearby(
            case=case, principal=_Principal("u-2", "b@example.com"),
            now=datetime.now(timezone.utc),
        )
        assert all(c.member_id != a.id for c in nearby_b)


async def test_consent_revoke_invalidates_stream_ticket(db_url: str) -> None:
    factory = get_session_factory(db_url)
    case = _Case()
    async with factory() as session:
        service = PresenceService(session, settings=_settings())
        await _seed_zone(service._repo)
        membership = await _verified_member(service, case, _Principal("u-1", "a@example.com"))
        ticket_epoch = membership.consent_epoch
        ticket_window = (membership.window_start, membership.window_end)
        assert ticket_epoch >= 1

        await service.revoke(case=case, principal=_Principal("u-1", "a@example.com"))
        refreshed = await service._repo.get_membership(membership.id)
        assert refreshed.consent_epoch == ticket_epoch + 1
        assert refreshed.status == "revoked"

        outcome = await service.heartbeat(
            case=case,
            principal=_Principal("u-1", "a@example.com"),
            lat=0.0,
            lng=0.0,
            ticket_epoch=ticket_epoch,
            ticket_window=ticket_window,
        )
        assert outcome.allowed is False
        assert "token_consent_stale" in outcome.reasons
