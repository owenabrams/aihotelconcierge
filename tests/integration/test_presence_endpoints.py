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
"""Integration coverage for live community presence (Task 15) endpoints."""

from __future__ import annotations

import httpx
import pytest

from app.admin_models import CompanyORM
from app.admin_repo import AdminRepository
from app.db import CaseRepository, session_scope
from app.presence.repository import PresenceRepository
from app.settings import get_settings
from app.state_schema import ClientProfile, SafariCase

pytestmark = pytest.mark.asyncio


def _enable_presence(monkeypatch) -> None:
    monkeypatch.setenv("PRESENCE_ENABLED", "true")
    monkeypatch.setenv("LIVE_COMMUNITY_ENABLED", "true")
    get_settings.cache_clear()


async def _seed_company_and_policy() -> None:
    async with session_scope() as session:
        if await session.get(CompanyORM, "default") is None:
            session.add(CompanyORM(id="default", name="Default Company", slug="default"))
            await session.commit()
        await AdminRepository(session).update_tenant_controls(
            "default", live_community_enabled=True
        )
        await PresenceRepository(session).create_exclusion_zone(
            tenant_id=None,
            label="platform lodge",
            category="lodge",
            lat=10.0,
            lng=10.0,
            radius_m=50.0,
        )
        await session.commit()


async def _seed_case(email: str, *, company: str = "default") -> str:
    async with session_scope() as session:
        case = SafariCase(
            user_id=f"user-{email}",
            company_id=company,
            client=ClientProfile(email=email),
        )
        await CaseRepository(session).create(case)
        return case.id


async def test_presence_disabled_when_global_kill_off(api_client: httpx.AsyncClient) -> None:
    # Global PRESENCE_ENABLED stays false by default -> presence 403 even though
    # AUTH_DISABLED=true gives us an individual client principal.
    case_id = await _seed_case("client@example.com")
    response = await api_client.post(f"/api/cases/{case_id}/presence/opt-in", json={})
    assert response.status_code == 403, response.text
    assert "disabled" in response.json()["detail"]


async def test_presence_lifecycle_opt_in_revoke_hide(
    api_client: httpx.AsyncClient, monkeypatch
) -> None:
    _enable_presence(monkeypatch)
    await _seed_company_and_policy()
    case_id = await _seed_case("lifecycle@example.com")

    status = await api_client.get(f"/api/cases/{case_id}/presence/status")
    assert status.status_code == 200, status.text
    assert status.json()["presence_enabled"] is True
    assert status.json()["opted_in"] is False

    opt_in = await api_client.post(f"/api/cases/{case_id}/presence/opt-in", json={})
    assert opt_in.status_code == 200, opt_in.text
    body = opt_in.json()
    member_id = body["member_id"]
    assert body["consent_epoch"] >= 1
    assert body["pseudonym"]

    # Unverified adult is fail-closed: heartbeat is denied until eligibility is set.
    denied = await api_client.post(
        f"/api/cases/{case_id}/presence/location", json={"lat": 0.0, "lng": 0.0}
    )
    assert denied.status_code == 403, denied.text

    eligibility = await api_client.post(
        f"/api/admin/presence/members/{member_id}/eligibility",
        json={"adult_status": "verified", "booking_active": True},
    )
    assert eligibility.status_code == 200, eligibility.text

    allowed = await api_client.post(
        f"/api/cases/{case_id}/presence/location", json={"lat": 0.0, "lng": 0.0}
    )
    assert allowed.status_code == 200, allowed.text
    assert allowed.json()["contacts"] == []

    hidden = await api_client.post(f"/api/cases/{case_id}/presence/emergency-hide")
    assert hidden.status_code == 200, hidden.text
    assert hidden.json()["hidden"] is True

    revoked = await api_client.post(f"/api/cases/{case_id}/presence/revoke")
    assert revoked.status_code == 200, revoked.text
    assert revoked.json()["status"] == "revoked"
    # Revoke advanced the consent epoch again.
    assert revoked.json()["consent_epoch"] == body["consent_epoch"] + 1


async def test_nearby_contacts_are_pseudonymized_and_blockable(
    api_client: httpx.AsyncClient, monkeypatch
) -> None:
    _enable_presence(monkeypatch)
    await _seed_company_and_policy()
    case_a = await _seed_case("a@example.com")
    case_b = await _seed_case("b@example.com")

    # Opt in + verify both.
    members = {}
    for case_id in (case_a, case_b):
        opt_in = await api_client.post(f"/api/cases/{case_id}/presence/opt-in", json={})
        assert opt_in.status_code == 200, opt_in.text
        member_id = opt_in.json()["member_id"]
        members[case_id] = member_id
        eligibility = await api_client.post(
            f"/api/admin/presence/members/{member_id}/eligibility",
            json={"adult_status": "verified", "booking_active": True},
        )
        assert eligibility.status_code == 200, eligibility.text

    # A shares first; sees no one yet.
    first = await api_client.post(
        f"/api/cases/{case_a}/presence/location", json={"lat": 0.0, "lng": 0.0}
    )
    assert first.status_code == 200, first.text
    assert first.json()["contacts"] == []

    # B shares nearby (~111m); sees A's member id + pseudonym, never coordinates.
    second = await api_client.post(
        f"/api/cases/{case_b}/presence/location", json={"lat": 0.001, "lng": 0.0}
    )
    assert second.status_code == 200, second.text
    contacts = second.json()["contacts"]
    assert [c["member_id"] for c in contacts] == [members[case_a]]
    assert "pseudonym" in contacts[0] and contacts[0]["pseudonym"]
    assert "lat" not in contacts[0] and "lng" not in contacts[0]

    # A blocks B -> B disappears from A's next query.
    blocked = await api_client.post(
        f"/api/cases/{case_a}/presence/block",
        json={"other_member_id": members[case_b], "reason": "harassment"},
    )
    assert blocked.status_code == 200, blocked.text

    third = await api_client.post(
        f"/api/cases/{case_a}/presence/location", json={"lat": 0.0, "lng": 0.0}
    )
    assert third.status_code == 200, third.text
    assert third.json()["contacts"] == []
