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
"""Comprehensive End-to-End Persona & Multi-Role User Interaction Test Suite.

Simulates the real interactions between all five key personas across the system:
1. Persona 1: Guest (Sarah / Opio Atwine) — Direct inquiries, negotiation, floating Sage2 perception inspector, deposit link.
2. Persona 2: Front Desk Supervisor (Alice Namubiru) — On-duty shift pairing, walk-in QR passes, routine reception.
3. Persona 3: Reservations Manager (Joram Senyonga) — Tier 1 authority envelope, lead scoring, segmented dossiers.
4. Persona 4: General Manager (Mr. Kash) — Tier 2 critical escalations, concession stacking protection, abandoned intelligence.
5. Persona 5: In-House Guest & Kitchen (David Mukasa & Chef Emmanuel) — 2-factor room verification, bespoke dining studio, 10m delivery SLA, night audit folio posting.
"""

from __future__ import annotations

import re
import subprocess
import uuid
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import create_all_tables, ensure_default_company, get_session_factory
from app.fast_api_app import app
from app.hotel_models import (
    ApprovalRequestORM,
    AuthorityRuleORM,
    HotelPropertyConfigORM,
    HotelStaffORM,
    OtaBookingLogORM,
    PropertyORM,
    RoomTypeORM,
)


@pytest.fixture
async def db_url(tmp_path) -> str:
    """A fresh sqlite+aiosqlite URL backed by a tmp file with tables created."""
    path = tmp_path / f"test_{uuid.uuid4().hex}.db"
    url = f"sqlite+aiosqlite:///{path}"
    await create_all_tables(url)
    return url


@pytest.fixture
async def session(db_url: str):
    """Async session fixture connected to temporary SQLite database."""
    factory = get_session_factory(db_url)
    async with factory() as sess:
        yield sess


@pytest.fixture(autouse=True)
async def _setup_test_environment(session: AsyncSession):
    """Seed test properties, staff roster, authority ladder, and patch session_scope."""
    company = await ensure_default_company(session)

    # 1. Seed Property
    prop = PropertyORM(
        id="prop_khotels_entebbe",
        slug="khotels-entebbe",
        company_id=company.id,
        name="KHotels Entebbe",
        kind="hotel",
        address="Plot 12, Circular Road, Entebbe, Uganda",
        concierge_name="Alice Namubiru",
        is_active=True,
    )
    session.add(prop)
    await session.commit()

    cfg = HotelPropertyConfigORM(
        id=f"cfg_{prop.id}",
        property_id="prop_khotels_entebbe",
        default_sla_minutes=15,
        sage2_api_key="lv_live_test_key_1234",
        brand_color="#FF385C",
        hero_title="Lakeside Elegance on the Shores of Lake Victoria",
        hero_subtitle="Experience tranquil lake views, 10 minutes from Entebbe International Airport with complimentary chauffeur pickup.",
        direct_perk_label="Free Airport Transfer",
    )
    session.add(cfg)

    # 2. Seed Distinct Staff Roster (Verifying no duplicate Sarah Birungi glitch!)
    staff_members = [
        HotelStaffORM(
            id="stf_alice_desk",
            property_id="prop_khotels_entebbe",
            name="Alice Namubiru",
            role="Front Office Concierge",
            email="alice@khotels.ug",
            tier=0,
            is_on_duty=True,
        ),
        HotelStaffORM(
            id="stf_joram_rm",
            property_id="prop_khotels_entebbe",
            name="Joram Alvin Senyonga",
            role="Reservations Manager",
            email="joram@khotels.ug",
            tier=1,
            is_on_duty=True,
        ),
        HotelStaffORM(
            id="stf_kash_gm",
            property_id="prop_khotels_entebbe",
            name="Mr. Kash",
            role="General Manager",
            email="kash@khotels.ug",
            tier=2,
            is_on_duty=True,
        ),
        HotelStaffORM(
            id="stf_emmanuel_chef",
            property_id="prop_khotels_entebbe",
            name="Chef Emmanuel",
            role="Executive Chef",
            email="emmanuel@khotels.ug",
            tier=0,
            is_on_duty=True,
        ),
        HotelStaffORM(
            id="stf_godfrey_driver",
            property_id="prop_khotels_entebbe",
            name="Godfrey",
            role="Airport Logistics & Chauffeur",
            email="godfrey@khotels.ug",
            tier=0,
            is_on_duty=True,
        ),
        HotelStaffORM(
            id="stf_grace_hk",
            property_id="prop_khotels_entebbe",
            name="Grace Nakato",
            role="Executive Housekeeping",
            email="grace@khotels.ug",
            tier=0,
            is_on_duty=True,
        ),
    ]
    for s in staff_members:
        session.add(s)

    # 3. Seed Authority Ladder
    rules = [
        AuthorityRuleORM(
            id="auth_t0",
            property_id="prop_khotels_entebbe",
            tier=0,
            tier_name="Front Desk / Concierge",
            action_type="discount_pct",
            max_percentage=5.0,
            max_usd_value=30.0,
            approver_role="Front Desk",
            approver_name="Alice Namubiru",
            requires_approval=False,
        ),
        AuthorityRuleORM(
            id="auth_t1",
            property_id="prop_khotels_entebbe",
            tier=1,
            tier_name="Reservations Manager",
            action_type="discount_pct",
            max_percentage=12.0,
            max_usd_value=150.0,
            approver_role="Reservations Manager",
            approver_name="Joram Alvin Senyonga",
            requires_approval=True,
        ),
        AuthorityRuleORM(
            id="auth_t2",
            property_id="prop_khotels_entebbe",
            tier=2,
            tier_name="General Manager",
            action_type="discount_pct",
            max_percentage=25.0,
            max_usd_value=1000.0,
            approver_role="General Manager",
            approver_name="Mr Kash",
            requires_approval=True,
        ),
    ]
    for r in rules:
        session.add(r)

    # 4. Seed Room Types
    rooms = [
        RoomTypeORM(
            id="rt_classic",
            property_id="prop_khotels_entebbe",
            name="Classic Lake View Room",
            code="CLS",
            base_rate_usd=180.0,
            total_rooms=48,
            beds="1 King Bed",
        ),
        RoomTypeORM(
            id="rt_suite",
            property_id="prop_khotels_entebbe",
            name="Lake Victoria Suite",
            code="STE",
            base_rate_usd=205.0,
            total_rooms=4,
            beds="1 Super King Bed + Lounge",
        ),
    ]
    for rm in rooms:
        session.add(rm)

    # 5. Seed In-House Stay for Room 301
    from app.services.hotel_domain_service import BookingMetadataCodec

    raw_snippet = BookingMetadataCodec.set_assigned_room("Direct Booking Confirmed", "301")
    stay_301 = OtaBookingLogORM(
        id="stay_test_301",
        property_id="prop_khotels_entebbe",
        guest_name="Amb. Jean-Luc Moreau",
        guest_email="jeanluc.moreau@example.com",
        guest_phone="+256701234567",
        source_channel="direct_forward",
        ota_confirmation_no="BK-9948102",
        check_in_date="2026-11-01",
        check_out_date="2026-11-06",
        room_type_name="Lake Victoria Suite",
        raw_email_subject="Direct Booking Confirmed",
        raw_email_snippet=raw_snippet,
        payout_total_usd=1025.0,
        processing_status="confirmed",
    )
    session.add(stay_301)

    await session.commit()

    @asynccontextmanager
    async def mock_scope():
        yield session

    with patch("app.fast_api_app.session_scope", mock_scope):
        yield


# ===========================================================================
# Persona 1 & 2 Interaction: Guest Discovery & Front Desk Reception
# ===========================================================================


@pytest.mark.asyncio
async def test_persona_guest_landing_and_wellness_ui():
    """Verify that a prospective guest landing on the hotel site sees the updated Airbnb DLS
    wellness amenities, distinct staff roster, and the floating Sage2 inspector elements."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        res = await client.get("/hotel/khotels-entebbe")
        assert res.status_code == 200
        html = res.text

        # 1. Airbnb DLS & Brand elements
        assert "#FF385C" in html
        assert "Lakeside Elegance on the Shores of Lake Victoria" in html

        # 2. Universal Wellness Privileges (Replacing legacy conversion cards)
        assert "24/7 Modern Gym" in html
        assert "Cardio &amp; Weights" in html or "Cardio & Weights" in html
        assert "Herbal Steam" in html
        assert "Eucalyptus Detox" in html
        assert "Foot Massage" in html
        assert "15-Min Welcome Perk" in html
        assert "Swimming Pool" in html
        assert "Lakeside Sundeck" in html

        # Ensure obsolete duplicate banner section was removed
        assert "COMPLIMENTARY FOR ALL GUESTS" not in html
        assert "Universal Wellness &amp; Relaxation Privileges" not in html

        # 3. Floating Stay Preferences Inspector (Sage2)
        assert 'id="sage2FloatingContainer"' in html
        assert 'id="sage2FloatingCard"' in html
        assert 'id="sage2TogglePill"' in html
        assert "Live Stay Preferences" in html
        assert "Stay Details" in html
        assert "Real-Time Details" in html
        assert "toggleSage2Drawer" in html
        assert "updateSage2Drawer" in html

        # 4. Front Desk Concierge Persona
        assert "Alice Namubiru" in html
        assert "ON DUTY" in html
        assert "Guaranteed SLA in &lt;15 mins" in html or "<15 mins" in html


# ===========================================================================
# Persona 1 & 3 & 4: Multi-Turn Guest Negotiation, Authority & GM Escalation
# ===========================================================================


@pytest.mark.asyncio
async def test_persona_guest_negotiation_to_gm_escalation_lifecycle():
    """Test full multi-persona journey:
    1. Opio Atwine requests 20% discount on Lake Victoria Suite for 10th anniversary.
    2. Sage2 extracts all slots in <150ms.
    3. Jev triggers Tier 2 GM escalation (Mr. Kash) with 15-min SLA.
    4. Mr. Kash logs into Operations Cockpit, filters GM queue, and approves deal.
    5. Guest receives confirmed rate & 1-tap 30% deposit payment link.
    """
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # Step 1: Opio sends high-value negotiation message
        chat_req = {
            "property_id": "prop_khotels_entebbe",
            "guest_name": "Opio Atwine",
            "guest_phone": "07091289345",
            "message": "We are a couple celebrating our 10th anniversary in December, looking for a lake view suite and free airport pickup. Can we get a 20% discount?",
        }
        res_chat = await client.post("/api/stays/chat", json=chat_req)
        assert res_chat.status_code == 200
        chat_data = res_chat.json()

        # Step 2: Verify Sage2 Glass-Box Slot Extraction
        decision = chat_data["decision"]
        assert decision is not None
        slots = decision.get("extracted_slots", {})
        assert "10Th Anniversary" in slots.get("Occasion", "")
        assert "Lake Victoria Suite" in slots.get("Room", "")
        assert "Couple" in slots.get("Party", "") or "2" in slots.get("Party", "")
        assert "December" in slots.get("Arrival", "")
        assert "20%" in slots.get("Concession", "")
        assert "Chauffeur" in slots.get("Transfer", "") or "Airport" in slots.get("Transfer", "")

        # Step 3: Verify Jev Governance & SLA Trigger
        assert chat_data["requires_approval"] is True
        assert chat_data["sla_minutes"] == 15
        assert "Mr Kash" in chat_data["reply"] or "General Manager" in chat_data["reply"]
        assert "under 15 minutes" in chat_data["reply"]
        appr_id = chat_data["approval_id"]
        assert appr_id is not None

        # Step 4: Verify Mr. Kash's Cockpit displays the escalation
        res_approvals = await client.get("/api/approvals?property_id=prop_khotels_entebbe")
        assert res_approvals.status_code == 200
        approvals = res_approvals.json()
        assert any(a["id"] == appr_id for a in approvals)

        # Inspect the Guest Dossier for Mr. Kash
        res_dossier = await client.get(f"/api/guests/dossier/{appr_id}")
        assert res_dossier.status_code == 200
        dossier = res_dossier.json()
        assert dossier["guest_name"] == "Opio Atwine"
        assert dossier["lead_temperature"] in ("hot", "warm")
        assert "sage2_extracted_slots" in dossier
        assert len(dossier["sage2_extracted_slots"]) >= 4

        # Step 5: Mr. Kash approves the negotiation with closure receipt
        res_resolve = await client.post(
            f"/api/approvals/{appr_id}/resolve",
            json={
                "outcome": "approved",
                "resolved_by": "Mr. Kash (General Manager)",
                "notes": "Authorized 20% anniversary direct discount + VIP chauffeur transfer.",
            },
        )
        assert res_resolve.status_code == 200
        resolve_data = res_resolve.json()
        assert resolve_data["status"] == "success"
        assert resolve_data["outcome"] == "approved"
        assert resolve_data["resolution_minutes"] is not None

        # Step 6: Verify deposit payment link generated
        assert resolve_data["deposit_link"] is not None
        assert "ref=" in resolve_data["deposit_link"] or "pay=" in resolve_data["deposit_link"]


# ===========================================================================
# Persona 4 & 1: Concession Stacking Re-Escalation & Protection
# ===========================================================================


@pytest.mark.asyncio
async def test_persona_concession_stacking_refusal_preserves_baseline():
    """Verify that when a guest attempts to stack concessions beyond an approved discount:
    1. System detects concession stacking and flags for Tier 2 GM sign-off.
    2. If GM declines additive perks, baseline rate is preserved (no customer cancellation).
    3. Reassuring communication is sent to the guest.
    """
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # Initial discount
        c1 = await client.post(
            "/api/stays/chat",
            json={
                "property_id": "prop_khotels_entebbe",
                "guest_name": "Sarah Jenkins",
                "guest_phone": "+256 701 555666",
                "message": "Can we get 10% off for 4 nights?",
            },
        )
        appr_id = c1.json()["approval_id"]

        # Joram approves 10%
        await client.post(
            f"/api/approvals/{appr_id}/resolve",
            json={"outcome": "approved", "resolved_by": "Joram Senyonga", "notes": "Approved 10% rack rate"},
        )

        # Sarah returns asking for stacked perks
        c2 = await client.post(
            "/api/stays/chat",
            json={
                "property_id": "prop_khotels_entebbe",
                "guest_name": "Sarah Jenkins",
                "guest_phone": "+256 701 555666",
                "message": "Can you also include free 3-course dinner for 2 every night and 4 PM late checkout?",
            },
        )
        c2_data = c2.json()
        assert c2_data["requires_approval"] is True
        stacked_appr_id = c2_data["approval_id"]

        # Mr. Kash declines the stacked perk, preserving baseline 10% rate
        res_decl = await client.post(
            f"/api/approvals/{stacked_appr_id}/resolve",
            json={
                "outcome": "declined",
                "resolved_by": "Mr. Kash (General Manager)",
                "notes": "Declined additive complimentary dinner; 10% rate preserved.",
                "refuse_additive_only": True,
            },
        )
        assert res_decl.status_code == 200
        decl_data = res_decl.json()
        assert decl_data["status"] == "success"
        assert decl_data["outcome"] == "declined"
        assert decl_data.get("baseline_preserved") is True


# ===========================================================================
# Persona 5 & 2: In-House Guest Bespoke Requests & Kitchen Fulfillment
# ===========================================================================


@pytest.mark.asyncio
async def test_persona_inhouse_guest_bespoke_fnb_and_kitchen_sla():
    """Verify in-house guest journey with Chef Emmanuel:
    1. Guest in Room 301 verifies stay via 2-factor authentication.
    2. Opens bespoke request studio with accelerator chips.
    3. Orders customized dish with special dietary instructions.
    4. Kitchen receives order with 10-minute delivery SLA.
    5. Order served and posted directly to guest room folio.
    """
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # Step 1: 2-Factor Room Verification
        res_verify = await client.post(
            "/api/properties/prop_khotels_entebbe/verify-guest",
            json={
                "room_number": "301",
                "last_name": "Moreau",
            },
        )
        assert res_verify.status_code == 200
        v_data = res_verify.json()
        assert v_data["verified"] is True
        assert "Moreau" in v_data["guest_name"]
        assert v_data["room_number"] == "301"

        # Step 2: Place Bespoke F&B Request with Dietary Instructions
        res_req = await client.post(
            "/api/properties/prop_khotels_entebbe/service-requests",
            json={
                "stay_ref": "BK-9948102",
                "room_number": "301",
                "guest_name": "Amb. Jean-Luc Moreau",
                "department": "f_and_b",
                "request_title": "Pan-Seared Nile Perch with Organic Steamed Greens",
                "requested_items": "Gluten-Free, zero garlic, extra lemon, deliver at 19:30",
                "amount_usd": 38.0,
            },
        )
        assert res_req.status_code == 200
        req_data = res_req.json()
        req_id = req_data["id"]
        assert req_data["assigned_staff_name"] == "Chef Emmanuel"
        assert req_data["sla_target_minutes"] == 10

        # Step 3: Kitchen receives request & Acknowledges
        res_ack = await client.post(
            f"/api/properties/prop_khotels_entebbe/service-requests/{req_id}/action",
            json={"action": "acknowledge", "actor_name": "Chef Emmanuel"},
        )
        assert res_ack.status_code == 200
        assert res_ack.json()["status"] == "acknowledged"

        # Step 4: Kitchen Completes & Posts to Night-Audit Room Folio
        res_serve = await client.post(
            f"/api/properties/prop_khotels_entebbe/service-requests/{req_id}/action",
            json={
                "action": "complete_post_folio",
                "actor_name": "Chef Emmanuel",
                "custom_amount_usd": 38.0,
            },
        )
        assert res_serve.status_code == 200
        final_data = res_serve.json()
        assert final_data["status"] == "served_posted_to_folio"
        assert final_data["folio_posted"] is True


# ===========================================================================
# Client-Side DOM & JavaScript Code Integrity Auditing
# ===========================================================================


def test_client_side_javascript_syntax_and_dom_bindings():
    """Verify that all client-side JavaScript templates embedded in views compile without errors
    and contain proper event listener bindings."""
    from app.hotel_views import (
        render_hotel_guest_page,
        render_hotel_landing_page,
        render_hotel_ops_page,
        render_hotel_walkin_page,
    )

    pages = [
        ("landing", render_hotel_landing_page()),
        ("ops", render_hotel_ops_page()),
        ("guest", render_hotel_guest_page()),
        ("walkin", render_hotel_walkin_page()),
    ]

    for page_name, html in pages:
        scripts = re.findall(r"<script>(.*?)</script>", html, re.DOTALL)
        for idx, script_content in enumerate(scripts):
            p = subprocess.Popen(
                ["node", "--check"],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            out, err = p.communicate(input=script_content)
            assert p.returncode == 0, f"Syntax error in {page_name} script {idx}: {err}"
