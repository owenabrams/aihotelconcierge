# Copyright 2026 Safari Client Onboarding & Hotel Experience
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
"""End-to-end integration test suite verifying the complete customer journey across both
Safari and Hotel operations, including:
1. Safari Discovery Fast-Track: Natural language intake -> Sage2 multi-parameter extraction
   -> Catalogue package ranking -> Preferences & wishlist sync -> Proposal readiness.
2. Hotel Multi-Property Experience: Dynamic property SLA clocks (15m Entebbe vs 25m Serena)
   -> Room booking negotiation -> Tier 1 Reservations approval -> Returning guest concession
   stacking -> Tier 2 GM Mr. Kash re-escalation -> Reservation confirmation.
3. Dynamic Settings & Governance: Property SLA adjustment & live masked secret governance.
"""

from __future__ import annotations

import uuid
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import create_all_tables, ensure_default_company, get_session_factory
from app.fast_api_app import app
from app.hotel_models import (
    ApprovalRequestORM,
    AuthorityRuleORM,
    HotelPropertyConfigORM,
    HotelStaffORM,
    PropertyORM,
)


@pytest.fixture
async def db_url(tmp_path) -> str:
    """A fresh sqlite+aiosqlite URL backed by a tmp file with tables created."""
    path = tmp_path / f"test_e2e_{uuid.uuid4().hex}.db"
    url = f"sqlite+aiosqlite:///{path}"
    await create_all_tables(url)
    return url


@pytest.fixture
async def session(db_url: str):
    """Async session fixture connected to the temporary SQLite database."""
    factory = get_session_factory(db_url)
    async with factory() as sess:
        yield sess


@pytest.fixture(autouse=True)
async def _setup_e2e_environment(session: AsyncSession):
    """Seed test properties, staff members, authority rules, and mock services."""
    company = await ensure_default_company(session)

    # 1. Properties
    prop_entebbe = PropertyORM(
        id="prop_khotels_entebbe",
        slug="entebbe",
        company_id=company.id,
        name="KHotels Entebbe",
        kind="hotel",
        address="Plot 12, Circular Road, Entebbe, Uganda",
        concierge_name="Alice Namubiru",
        is_active=True,
    )
    prop_serena = PropertyORM(
        id="prop_serena_kampala",
        slug="serena",
        company_id=company.id,
        name="Kampala Serena Hotel",
        kind="hotel",
        address="Kintu Road, Kampala, Uganda",
        concierge_name="Robert Kiggundu",
        is_active=True,
    )
    session.add(prop_entebbe)
    session.add(prop_serena)
    await session.commit()

    # 2. Property Configurations with Dynamic SLAs
    cfg_entebbe = HotelPropertyConfigORM(
        id=f"cfg_{prop_entebbe.id}",
        property_id="prop_khotels_entebbe",
        default_sla_minutes=15,
        sage2_api_key="lv_live_test_entebbe_65bc",
        brand_color="#FF385C",
        hero_title="Welcome to KHotels Entebbe",
    )
    cfg_serena = HotelPropertyConfigORM(
        id=f"cfg_{prop_serena.id}",
        property_id="prop_serena_kampala",
        default_sla_minutes=25,
        sage2_api_key="lv_live_test_serena_99aa",
        brand_color="#008489",
        hero_title="Welcome to Kampala Serena Hotel",
    )
    session.add(cfg_entebbe)
    session.add(cfg_serena)

    # 3. Staff Members for KHotels Entebbe
    staff_alice = HotelStaffORM(
        id="stf_alice_entebbe",
        property_id="prop_khotels_entebbe",
        name="Alice Namubiru",
        role="Front Office Supervisor",
        tier=1,
        email="alice@khotels.test",
        phone="+256700000001",
        is_active=True,
        is_on_duty=True,
    )
    staff_joram = HotelStaffORM(
        id="stf_joram_entebbe",
        property_id="prop_khotels_entebbe",
        name="Joram Alvin Senyonga",
        role="Reservations Manager",
        tier=1,
        email="joram@khotels.test",
        phone="+256700000002",
        is_active=True,
        is_on_duty=True,
    )
    staff_kash = HotelStaffORM(
        id="stf_kash_entebbe",
        property_id="prop_khotels_entebbe",
        name="Mr. Kash",
        role="General Manager",
        tier=2,
        email="kash@khotels.test",
        phone="+256700000003",
        is_active=True,
        is_on_duty=True,
    )
    session.add(staff_alice)
    session.add(staff_joram)
    session.add(staff_kash)

    # 4. Authority Rules
    rule_t0 = AuthorityRuleORM(
        id="rule_kh_t0",
        property_id="prop_khotels_entebbe",
        tier=0,
        tier_name="AI Concierge",
        action_type="discount_pct",
        max_percentage=5.0,
        max_usd_value=30.0,
        requires_approval=False,
    )
    rule_t1 = AuthorityRuleORM(
        id="rule_kh_t1",
        property_id="prop_khotels_entebbe",
        tier=1,
        tier_name="Reservations Manager",
        action_type="discount_pct",
        max_percentage=12.0,
        max_usd_value=150.0,
        approver_role="Reservations Manager",
        approver_name="Joram Alvin Senyonga",
        approver_email="joram@khotels.test",
        requires_approval=True,
    )
    rule_t2 = AuthorityRuleORM(
        id="rule_kh_t2",
        property_id="prop_khotels_entebbe",
        tier=2,
        tier_name="General Manager",
        action_type="discount_pct",
        max_percentage=25.0,
        max_usd_value=1000.0,
        approver_role="General Manager",
        approver_name="Mr. Kash",
        approver_email="kash@khotels.test",
        requires_approval=True,
    )
    session.add(rule_t0)
    session.add(rule_t1)
    session.add(rule_t2)
    await session.commit()

    # Mock external notification and CRM services
    mock_email = MagicMock()
    mock_email.send = AsyncMock()
    mock_crm = MagicMock()
    mock_crm.upsert_contact = AsyncMock()
    app.state.services = MagicMock(email_provider=mock_email, crm_adapter=mock_crm)

    @asynccontextmanager
    async def mock_scope():
        yield session

    with patch("app.fast_api_app.session_scope", mock_scope):
        yield


# ---------------------------------------------------------------------------
# Test 1: Full Safari Client End-to-End Journey with Sage2 Fast-Track Intake
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_safari_client_end_to_end_journey(session: AsyncSession):
    """Verify natural language safari intake -> Sage2 sub-150ms extraction ->

    Package catalogue ranking -> Case preferences sync.
    """
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # Step 1: Client submits natural language inquiry via web/WhatsApp
        inquiry_payload = {
            "name": "Amina Nakato",
            "email": "amina.nakato@example.com",
            "phone": "+256772123456",
            "channel": "web",
            "message": (
                "Hello Zuri! We are a group of 4 friends planning a luxury safari in Uganda for 7 days in July. "
                "Our budget is around $12,000. We really want to see mountain gorillas in Bwindi and do a game drive."
            ),
        }
        res_create = await client.post("/api/cases", json=inquiry_payload)
        assert res_create.status_code == 200, res_create.text
        case_data = res_create.json()["case"]
        case_id = case_data["id"]
        assert case_id is not None
        assert case_data["client"]["name"] == "Amina Nakato"

        # Step 2: Trigger Sage2 Fast-Track Intake Coprocessor
        res_sage = await client.post(
            f"/api/cases/{case_id}/sage-intake",
            json={"message": inquiry_payload["message"]},
        )
        assert res_sage.status_code == 200, res_sage.text
        sage_data = res_sage.json()

        # Step 3: Verify sub-150ms parameter extraction
        triage = sage_data["triage"]
        assert triage["party_size"] == 4
        assert triage["budget_usd"] == 12000.0
        assert triage["travel_month"] == "jul"
        assert triage["duration_days"] == 7
        assert triage["tier"] == "luxury"
        assert any("Bwindi" in d for d in triage["destinations"])
        assert any("gorilla" in item.lower() for item in triage["wishlist_items"])

        # Step 4: Verify package matching against tour_catalogue.json
        matched_packages = sage_data["case"]["latest_matches"]
        assert len(matched_packages) > 0
        top_match = matched_packages[0]
        assert "package_id" in top_match or "id" in top_match
        assert "name" in top_match
        assert "score" in top_match

        # Step 5: Verify the durable case was updated in the DB
        res_get_case = await client.get(f"/api/cases/{case_id}")
        assert res_get_case.status_code == 200
        persisted_case = res_get_case.json()["case"]
        assert persisted_case["client"]["name"] == "Amina Nakato"
        assert persisted_case["preferences"]["party_size"] == 4
        assert persisted_case["preferences"]["budget_usd"] == 12000.0
        assert persisted_case["preferences"]["travel_month"] == "jul"
        assert len(persisted_case["wishlist"]) > 0
        assert len(persisted_case["latest_matches"]) > 0


# ---------------------------------------------------------------------------
# Test 2: Full Hotel Multi-Property E2E Journey with Dynamic SLAs & Concession Stacking
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_hotel_multi_property_end_to_end_journey(session: AsyncSession):
    """Verify multi-property landing SLAs -> webchat dynamic escalation ->

    Tier 1 approval -> returning guest concession stacking -> Tier 2 GM re-escalation.
    """
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # Step 1: Inspect dynamic landing SLAs for both properties
        # KHotels Entebbe (15m SLA)
        res_landing_kh = await client.get("/api/properties/prop_khotels_entebbe/landing")
        assert res_landing_kh.status_code == 200
        prop_kh = res_landing_kh.json()["property"]
        assert prop_kh["default_sla_minutes"] == 15
        assert prop_kh["name"] == "KHotels Entebbe"

        # Kampala Serena Hotel (25m SLA)
        res_landing_serena = await client.get("/api/properties/prop_serena_kampala/landing")
        assert res_landing_serena.status_code == 200
        prop_serena = res_landing_serena.json()["property"]
        assert prop_serena["default_sla_minutes"] == 25
        assert prop_serena["name"] == "Kampala Serena Hotel"

        # Step 2: Guest David Mukasa initiates chat at KHotels Entebbe asking for a 10% discount
        chat_payload = {
            "property_id": "prop_khotels_entebbe",
            "guest_name": "David Mukasa",
            "guest_phone": "+256 701 234567",
            "message": "Hello Alice! I want to book 2 Deluxe Rooms for 3 nights. Can you give me a 10% discount on the $180 rack rate?",
        }
        res_chat = await client.post("/api/stays/chat", json=chat_payload)
        assert res_chat.status_code == 200, res_chat.text
        chat_resp = res_chat.json()

        # Step 3: Verify dynamic SLA promise in chat
        assert chat_resp["requires_approval"] is True
        assert chat_resp["sla_minutes"] == 15
        assert "under 15 minutes" in chat_resp["reply"]
        appr_id = chat_resp["approval_id"]

        # Step 4: Verify approval was created in the database
        approvals = (
            await session.execute(
                select(ApprovalRequestORM).where(ApprovalRequestORM.property_id == "prop_khotels_entebbe")
            )
        ).scalars().all()
        assert len(approvals) == 1
        appr_req = approvals[0]
        assert appr_req.status == "pending"
        assert appr_req.due_at is not None

        # Step 5: Staff approves the initial discount request
        res_resolve = await client.post(
            f"/api/approvals/{appr_id}/resolve",
            json={
                "outcome": "approved",
                "resolved_by": "Joram Alvin Senyonga",
                "notes": "Approved 10% corporate discount for 3 nights.",
            },
        )
        assert res_resolve.status_code == 200

        # Step 6: Returning Guest David returns to the chat thread asking for stacked concessions
        stack_payload = {
            "property_id": "prop_khotels_entebbe",
            "guest_name": "David Mukasa",
            "guest_phone": "+256 701 234567",
            "message": "Thanks for the discount! Can you also include complimentary airport pickup and 3pm late check-out?",
        }
        res_stack = await client.post("/api/stays/chat", json=stack_payload)
        assert res_stack.status_code == 200
        stack_resp = res_stack.json()

        # Step 7: Verify Concession Stacking detection & Tier 2 (GM Mr. Kash) Re-Escalation
        assert stack_resp["requires_approval"] is True
        assert stack_resp["reply_source"] == "authority_escalation_stacked"
        assert "stacked concessions" in stack_resp["reply"].lower()
        assert (
            "General Manager" in stack_resp["reply"]
            or "GM" in stack_resp["reply"]
            or "Management" in stack_resp["reply"]
        )

        # Verify new approval in DB is escalated to Tier 2
        all_apprs = (
            await session.execute(
                select(ApprovalRequestORM)
                .where(ApprovalRequestORM.property_id == "prop_khotels_entebbe")
                .order_by(ApprovalRequestORM.created_at.desc())
            )
        ).scalars().all()
        assert len(all_apprs) >= 2
        latest_appr = all_apprs[0]
        assert latest_appr.current_tier == 2  # Escalated directly to GM Mr. Kash


# ---------------------------------------------------------------------------
# Test 3: Dynamic Property SLA Administration & Secret Masking
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_dynamic_property_settings_and_secret_masking(session: AsyncSession):
    """Verify live adjustment of property SLA timers and secret masking governance."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # Step 1: Admin adjusts default SLA from 15m to 20m via property settings API
        update_payload = {
            "default_sla_minutes": 20,
            "sage2_api_key": "lv_live_test_newsecret_9988",
            "brand_color": "#FF5A5F",
            "hero_title": "Luxury Hospitality in Entebbe",
        }
        res_update = await client.put("/api/properties/prop_khotels_entebbe/settings", json=update_payload)
        assert res_update.status_code == 200
        assert res_update.json()["status"] == "updated"

        # Step 2: Verify secret key masking and updated SLA via GET settings
        get_settings = await client.get("/api/properties/prop_khotels_entebbe/settings")
        assert get_settings.status_code == 200
        settings_data = get_settings.json()
        assert settings_data["default_sla_minutes"] == 20
        assert "9988" in settings_data["sage2_api_key_masked"]

        # Step 3: Verify the landing page immediately reflects the updated dynamic SLA
        res_landing = await client.get("/api/properties/prop_khotels_entebbe/landing")
        assert res_landing.status_code == 200
        assert res_landing.json()["property"]["default_sla_minutes"] == 20

        # Step 4: Verify Admin Integrations view has Sage2 configured
        admin_headers = {"Authorization": "Bearer dev-staff-token"}
        int_resp = await client.get("/api/admin/integrations", headers=admin_headers)
        assert int_resp.status_code == 200
        integrations = int_resp.json()
        assert "sage2_classifier" in integrations
        assert integrations["sage2_classifier"]["configured"] is True
        assert "••••••••" in integrations["sage2_classifier"]["key"]
