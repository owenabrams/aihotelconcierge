# Copyright 2026 Safari Client Onboarding / KHotels Concierge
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
"""Unit tests for DecisionClassifier (Jev System One / Mock) and the SLA Engine."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.decision_classifier import MockDecisionAdapter, TriageDecision
from app.db import create_all_tables, get_session_factory
from app.hotel_models import (
    ApprovalRequestORM,
    AuthorityRuleORM,
    PropertyORM,
    ScheduledActionORM,
    SlaPolicyORM,
)
from app.sla_engine import (
    create_approval_request,
    evaluate_authority,
    get_decision_velocity_stats,
    resolve_approval_request,
    tick_sla_engine,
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
    """Async session fixture connected to the temporary SQLite database."""
    factory = get_session_factory(db_url)
    async with factory() as sess:
        yield sess


@pytest.mark.asyncio
async def test_decision_classifier_mock_triage():
    """Test that the System One decision classifier segments intents and evaluates authority envelopes in <50ms."""
    classifier = MockDecisionAdapter()

    # 1. Standard room inquiry
    res1 = await classifier.classify("Hi, do you have a deluxe room available for 2 nights this weekend?")
    assert res1.intent == "room_booking"
    assert res1.urgency == "this_week"
    assert res1.policy_envelope == "within_ai_envelope"
    assert res1.auto_reply_safe is True
    assert res1.lead_hotness > 0.7
    assert res1.latency_ms < 50.0

    # 2. Large group with 15% discount request -> Escalate to GM
    res2 = await classifier.classify("We are a delegation of 12 rooms needing a 15% discount.")
    assert res2.intent == "group_block"
    assert res2.policy_envelope == "requires_gm"
    assert res2.auto_reply_safe is False

    # 3. Airport shuttle inquiry
    res3 = await classifier.classify("Can we get airport pickup from Entebbe International Airport today?")
    assert res3.intent == "airport_shuttle"
    assert res3.urgency == "immediate_today"
    assert res3.lead_hotness > 0.9

    # 4. Tour operator contract inquiry
    res4 = await classifier.classify("We are a tour operator requesting contract rates for 2026.")
    assert res4.intent == "tour_operator_rate"


@pytest.mark.asyncio
async def test_authority_evaluation_and_approval_lifecycle(session: AsyncSession):
    """Test dynamic authority rule evaluation, SLA scheduling, and closure receipt resolution."""
    from app.db import ensure_default_company

    company = await ensure_default_company(session)
    prop = PropertyORM(
        id="prop_khotels_ebbb",
        company_id=company.id,
        name="KHotels Entebbe",
        slug="khotels-entebbe",
        timezone="Africa/Kampala",
        currency="USD",
    )
    session.add(prop)
    await session.commit()

    # Setup Authority Matrix: Tier 0 (AI), Tier 1 (Res Mgr Joram), Tier 2 (GM Mr Kash)
    r0 = AuthorityRuleORM(
        id="rule_tier0",
        property_id=prop.id,
        tier=0,
        tier_name="AI Concierge",
        action_type="discount_pct",
        max_percentage=5.0,
        max_usd_value=50.0,
        requires_approval=False,
    )
    r1 = AuthorityRuleORM(
        id="rule_tier1",
        property_id=prop.id,
        tier=1,
        tier_name="Reservations Manager",
        action_type="discount_pct",
        max_percentage=12.0,
        max_usd_value=500.0,
        approver_role="Reservations Manager",
        approver_name="Joram Alvin Senyonga",
        approver_email="joram@khotels.ug",
        requires_approval=True,
    )
    r2 = AuthorityRuleORM(
        id="rule_tier2",
        property_id=prop.id,
        tier=2,
        tier_name="General Manager",
        action_type="discount_pct",
        max_percentage=20.0,
        max_usd_value=2500.0,
        approver_role="General Manager",
        approver_name="Mr Kash",
        approver_email="kash@khotels.ug",
        requires_approval=True,
    )
    session.add_all([r0, r1, r2])

    # Setup SLA Policy (10 min SLA)
    sla = SlaPolicyORM(
        id="sla_discount",
        property_id=prop.id,
        intent="discount_negotiation",
        target_response_minutes=10,
        remind_at_pct=50.0,  # remind at 5 min
        escalate_after_minutes=10,
    )
    session.add(sla)
    await session.commit()

    # 1. Verify dynamic authority evaluation
    rule_5pct = await evaluate_authority(session, prop.id, discount_pct=5.0, value_usd=40.0)
    assert rule_5pct is not None
    assert rule_5pct.tier == 0  # AI can auto-handle 5%

    rule_10pct = await evaluate_authority(session, prop.id, discount_pct=10.0, value_usd=300.0)
    assert rule_10pct is not None
    assert rule_10pct.tier == 1  # Res Mgr Joram

    rule_18pct = await evaluate_authority(session, prop.id, discount_pct=18.0, value_usd=1800.0)
    assert rule_18pct is not None
    assert rule_18pct.tier == 2  # GM Mr Kash

    # 2. Create escalated approval request (e.g. 15% discount for 8 rooms)
    approval = await create_approval_request(
        session=session,
        property_id=prop.id,
        case_id="case_kh_001",
        request_type="discount_negotiation",
        guest_name="David Sterling",
        requested_terms="15% discount for 8 rooms, 3 nights",
        value_at_risk_usd=1680.0,
        ai_recommendation="Counter at 10% + complimentary airport shuttle",
    )
    assert approval.id.startswith("appr_")
    assert approval.status == "pending"
    assert approval.current_tier == 1
    assert approval.current_assignee_name == "Joram Alvin Senyonga"

    # 3. Simulate resolving the approval (Counter 10%)
    resolved = await resolve_approval_request(
        session=session,
        approval_id=approval.id,
        outcome="countered",
        resolved_by="Mr Kash (GM)",
        notes="Approved counter-offer at 10% + free shuttle. Client accepted.",
    )
    assert resolved.status == "countered"
    assert resolved.outcome == "countered"
    assert resolved.resolved_by == "Mr Kash (GM)"
    assert resolved.resolution_minutes is not None
    assert resolved.resolution_minutes >= 0.0

    # 4. Check Decision-Velocity statistics
    stats = await get_decision_velocity_stats(session, property_id=prop.id)
    assert stats["total_resolved"] == 1
    assert stats["countered_count"] == 1
    assert stats["total_value_usd"] == 1680.0


@pytest.mark.asyncio
async def test_sla_engine_tick_reminders_and_escalation(session: AsyncSession):
    """Test minutely tick processing for SLA reminders and breach escalations."""
    now = datetime.now(timezone.utc)

    # Insert an overdue reminder action
    rem_action = ScheduledActionORM(
        id="test_act_rem_1",
        kind="sla_reminder",
        due_at=now - timedelta(minutes=2),  # Past due
        payload={"approval_id": "nonexistent_mock"},
        status="pending",
        idempotency_key="key_test_rem_1",
    )
    session.add(rem_action)
    await session.commit()

    tick_res = await tick_sla_engine(session)
    assert tick_res["processed"] >= 1


@pytest.mark.asyncio
async def test_fastapi_approvals_handlers(session: AsyncSession):
    """Test the FastAPI approval resolve and stats handlers directly with patched session."""
    from contextlib import asynccontextmanager
    from unittest.mock import patch
    from unittest.mock import patch
    from app.db import ensure_default_company
    from app.fast_api_app import (
        ResolveApprovalBody,
        get_approvals_stats_endpoint,
        resolve_approval_endpoint,
        tick_sla_endpoint,
    )

    company = await ensure_default_company(session)
    prop = PropertyORM(
        id="prop_khotels_api",
        company_id=company.id,
        name="KHotels Entebbe",
        slug="khotels-api",
        timezone="Africa/Kampala",
        currency="USD",
    )
    session.add(prop)
    await session.commit()

    # Create an approval to test the resolve endpoint
    approval = await create_approval_request(
        session=session,
        property_id=prop.id,
        case_id="case_api_123",
        request_type="discount_negotiation",
        guest_name="Sarah Jenkins",
        requested_terms="10% off for 4 rooms",
        value_at_risk_usd=800.0,
    )

    @asynccontextmanager
    async def mock_session_scope():
        yield session

    with patch("app.fast_api_app.session_scope", mock_session_scope):
        # 1. Resolve approval via handler
        body = ResolveApprovalBody(
            outcome="approved",
            resolved_by="Mr Kash (GM)",
            notes="Approved via one-tap link",
        )
        data = await resolve_approval_endpoint(approval.id, body)
        assert data["status"] == "success"
        assert data["outcome"] == "approved"
        assert data["resolution_minutes"] is not None

        # 2. Check Decision-Velocity stats handler
        stats_data = await get_approvals_stats_endpoint(property_id=prop.id)
        assert stats_data["total_resolved"] == 1
        assert stats_data["approved_count"] == 1

        # 3. Test SLA tick cron handler
        tick_data = await tick_sla_endpoint()
        assert "processed" in tick_data


@pytest.mark.asyncio
async def test_ota_email_parser_and_ingestion(session: AsyncSession):
    """Test parsing Booking.com and Expedia confirmation emails and logging OTA bookings."""
    from app.db import ensure_default_company
    from app.services.ota_email_parser import parse_ota_confirmation_email, ingest_ota_booking_email

    # 1. Test Booking.com email text parsing
    booking_subject = "Booking.com Confirmation - 418291039 for David Sterling"
    booking_body = """
    Booking number: 418291039
    Guest name: David Sterling
    Check-in: 2026-11-10
    Check-out: 2026-11-13
    Room category: Deluxe Double Room
    Total payout: USD 450.00
    Guest email: david.sterling@example.com
    Guest phone: +256 701 234567
    """
    parsed_b = parse_ota_confirmation_email(booking_subject, booking_body)
    assert parsed_b.source_channel == "booking_com"
    assert parsed_b.ota_confirmation_no == "418291039"
    assert parsed_b.guest_name == "David Sterling"
    assert parsed_b.check_in_date == "2026-11-10"
    assert parsed_b.check_out_date == "2026-11-13"
    assert parsed_b.payout_total_usd == 450.0

    # 2. Test Expedia email text parsing
    expedia_subject = "Expedia reservation confirmation: Itinerary # 729104812"
    expedia_body = """
    Itinerary # 729104812
    Lead guest: Sarah Jenkins
    Arrival: 2026-12-01
    Departure: 2026-12-05
    Category: Executive Suite
    Amount: $800.00
    """
    parsed_e = parse_ota_confirmation_email(expedia_subject, expedia_body)
    assert parsed_e.source_channel == "expedia"
    assert parsed_e.ota_confirmation_no == "729104812"
    assert parsed_e.guest_name == "Sarah Jenkins"

    # 3. Test ingestion into database
    company = await ensure_default_company(session)
    prop = PropertyORM(
        id="prop_khotels_ota",
        company_id=company.id,
        name="KHotels Entebbe",
        slug="khotels-ota",
        timezone="Africa/Kampala",
        currency="USD",
    )
    session.add(prop)
    await session.commit()

    log_entry = await ingest_ota_booking_email(
        session=session,
        property_id=prop.id,
        subject=booking_subject,
        body=booking_body,
        from_email="noreply@booking.com",
    )
    assert log_entry.ota_confirmation_no == "418291039"
    assert log_entry.guest_name == "David Sterling"
    assert log_entry.processing_status == "created"


@pytest.mark.asyncio
async def test_allotment_and_ical_service_layer1_and_2(session: AsyncSession):
    """Test Layer 1 allotment management and Layer 2 RFC 5545 iCalendar generation."""
    from app.db import ensure_default_company
    from app.hotel_models import RoomTypeORM, IcalFeedORM, OtaBookingLogORM
    from app.services.allotment_service import update_room_allotment, get_allotment_summary
    from app.services.ical_service import generate_outbound_ical

    company = await ensure_default_company(session)
    prop = PropertyORM(
        id="prop_khotels_layer12",
        company_id=company.id,
        name="KHotels Entebbe",
        slug="khotels-layer12",
        timezone="Africa/Kampala",
        currency="USD",
    )
    session.add(prop)
    await session.commit()

    rt = RoomTypeORM(
        id="rt_deluxe_101",
        property_id=prop.id,
        name="Deluxe Room",
        code="DLX",
        base_rate_usd=130.0,
        total_rooms=10,
        allotment_rooms=3,
        release_hours_prior=48,
    )
    session.add(rt)
    await session.commit()

    feed = IcalFeedORM(
        id="feed_out_1",
        property_id=prop.id,
        direction="outbound",
        token="feed_token_xyz_12345",
    )
    session.add(feed)

    booking = OtaBookingLogORM(
        id="log_book_1",
        property_id=prop.id,
        source_channel="booking_com",
        ota_confirmation_no="BK-99120",
        guest_name="Elena Rostova",
        check_in_date="2026-11-20",
        check_out_date="2026-11-23",
        room_type_name="Deluxe Room",
        payout_total_usd=390.0,
        raw_email_subject="Booking confirmation BK-99120",
    )
    session.add(booking)
    await session.commit()

    # 1. Verify Layer 1 Allotment
    summary = await get_allotment_summary(session, prop.id)
    assert len(summary) == 1
    assert summary[0]["allotment_rooms"] == 3

    updated_rt = await update_room_allotment(session, rt.id, allotment_rooms=5, release_hours_prior=24)
    assert updated_rt.allotment_rooms == 5
    assert updated_rt.release_hours_prior == 24

    # 2. Verify Layer 2 iCalendar Feed Export
    ical_content = await generate_outbound_ical(session, "feed_token_xyz_12345")
    assert "BEGIN:VCALENDAR" in ical_content
    assert "END:VCALENDAR" in ical_content
    assert "BEGIN:VEVENT" in ical_content
    assert "SUMMARY:Reserved - Deluxe Room" in ical_content
    assert "DTSTART;VALUE=DATE:20261120" in ical_content


@pytest.mark.asyncio
async def test_staff_ranking_and_dynamic_concierge_pairing(session: AsyncSession):
    """Test HotelStaff CRUD, tier ranking, and dynamic on-duty persona pairing."""
    from app.db import ensure_default_company
    from app.hotel_models import HotelStaffORM
    from contextlib import asynccontextmanager
    from unittest.mock import patch
    from unittest.mock import patch
    from app.fast_api_app import (
        HotelStaffCreate,
        create_hotel_staff,
        list_hotel_staff,
        set_staff_duty_status,
        get_active_concierge,
    )

    company = await ensure_default_company(session)
    prop = PropertyORM(
        id="prop_khotels_staff",
        company_id=company.id,
        name="KHotels Entebbe",
        slug="khotels-staff",
        timezone="Africa/Kampala",
        currency="USD",
        concierge_name="KHotels Concierge",
    )
    session.add(prop)
    await session.commit()

    @asynccontextmanager
    async def mock_session_scope():
        yield session

    with patch("app.fast_api_app.session_scope", mock_session_scope):
        # 1. Add Alice (Front Office - Tier 0)
        alice_data = HotelStaffCreate(
            name="Alice",
            role="Front Office Receptionist",
            tier=0,
            email="alice@khotels.ug",
            phone="+256701000001",
            is_on_duty=True,
        )
        res_alice = await create_hotel_staff(prop.id, alice_data)
        assert res_alice["status"] == "created"

        # 2. Add Joram (Reservations Manager - Tier 1)
        joram_data = HotelStaffCreate(
            name="Joram Alvin Senyonga",
            role="Reservations Manager",
            tier=1,
            email="joram@khotels.ug",
            phone="+256701000002",
            is_on_duty=False,
        )
        res_joram = await create_hotel_staff(prop.id, joram_data)
        assert res_joram["status"] == "created"

        # 3. Add Mr Kash (General Manager - Tier 2)
        kash_data = HotelStaffCreate(
            name="Mr Kash",
            role="General Manager",
            tier=2,
            email="kash@khotels.ug",
            phone="+256701000003",
            is_on_duty=False,
        )
        await create_hotel_staff(prop.id, kash_data)

        # Verify staff listing and tiers
        staff_list = await list_hotel_staff(prop.id)
        assert len(staff_list) == 3
        assert staff_list[0]["name"] == "Alice"
        assert staff_list[0]["tier"] == 0
        assert staff_list[1]["name"] == "Joram Alvin Senyonga"
        assert staff_list[1]["tier"] == 1
        assert staff_list[2]["name"] == "Mr Kash"
        assert staff_list[2]["tier"] == 2

        # 4. Check dynamic concierge persona: Alice is on duty!
        concierge_info = await get_active_concierge(prop.id)
        assert concierge_info["concierge_display_name"] == "Alice (KHotels Concierge)"
        assert concierge_info["human_on_duty"] == "Alice"
        assert concierge_info["human_role"] == "Front Office Receptionist"

        # 5. Switch duty to Joram:
        await set_staff_duty_status(prop.id, res_alice["staff_id"], is_on_duty=False)
        await set_staff_duty_status(prop.id, res_joram["staff_id"], is_on_duty=True)

        concierge_info_joram = await get_active_concierge(prop.id)
        assert concierge_info_joram["concierge_display_name"] == "Joram Alvin Senyonga (KHotels Concierge)"
        assert concierge_info_joram["human_on_duty"] == "Joram Alvin Senyonga"

        # 6. Zero-parameter duty toggle (flips Joram to False without passing is_on_duty)
        res_toggle = await set_staff_duty_status(prop.id, res_joram["staff_id"])
        assert res_toggle["is_on_duty"] is False


@pytest.mark.asyncio
async def test_guest_dossier_and_deposit_link_dispatch(session: AsyncSession):
    """Test unified guest dossier synthesis with segmentation and 1-tap deposit dispatch."""
    from app.db import ensure_default_company
    from app.hotel_models import OtaBookingLogORM
    from contextlib import asynccontextmanager
    from unittest.mock import patch
    from unittest.mock import patch
    from app.fast_api_app import (
        get_guest_dossier_endpoint,
        send_deposit_link_endpoint,
        list_approvals_endpoint,
    )

    company = await ensure_default_company(session)
    prop = PropertyORM(
        id="prop_khotels_dossier",
        company_id=company.id,
        name="KHotels Entebbe",
        slug="khotels-dossier",
        timezone="Africa/Kampala",
        currency="USD",
    )
    session.add(prop)
    await session.commit()

    # Create Tier 2 approval for Mr Kash
    appr_kash = await create_approval_request(
        session=session,
        property_id=prop.id,
        case_id="stay_usaid_conf_test",
        request_type="group_block",
        guest_name="Dr. Evelyn Mugabe",
        requested_terms="14 Rooms × 4 Nights + Victoria Conference Hall + 25% discount",
        value_at_risk_usd=3450.0,
        target_tier=2,
    )
    assert appr_kash.current_tier == 2
    assert appr_kash.current_assignee_role == "General Manager"
    assert appr_kash.current_assignee_name == "Mr Kash"

    # Create matching booking record
    booking = OtaBookingLogORM(
        id="ota_test_dossier",
        property_id=prop.id,
        case_id="stay_usaid_conf_test",
        source_channel="direct_concierge",
        ota_confirmation_no="USAID-TEST-001",
        guest_name="Dr. Evelyn Mugabe",
        guest_email="evelyn@usaid.org",
        guest_phone="+256701889977",
        check_in_date="2026-11-05",
        check_out_date="2026-11-09",
        room_type_name="Executive Lake Suite",
        payout_total_usd=8120.0,
        raw_email_subject="Direct Inquiry: 14 Rooms + Victoria Hall",
        raw_email_snippet="14 Rooms + Victoria Conference Hall + Catering for 18 pax",
    )
    session.add(booking)
    await session.commit()

    @asynccontextmanager
    async def mock_session_scope():
        yield session

    with patch("app.fast_api_app.session_scope", mock_session_scope):
        # 1. Retrieve unified Guest Dossier
        dossier = await get_guest_dossier_endpoint(appr_kash.id)
        assert dossier["guest_name"] == "Dr. Evelyn Mugabe"
        assert dossier["lead_temperature"] == "hot"
        assert dossier["conversion_probability"] >= 90
        assert len(dossier["segments"]) >= 2
        assert dossier["negotiation"]["current_tier"] == 2
        assert dossier["deposit_amount_usd"] > 0
        assert "/hotel/checkout?ref=" in dossier["deposit_payment_url"]

        # 2. Priority triage in list_approvals_endpoint
        approvals = await list_approvals_endpoint(property_id=prop.id)
        assert len(approvals) == 1
        assert approvals[0]["priority"] == "critical"
        assert "GM SIGN-OFF" in approvals[0]["priority_label"]

        # 3. 1-Click Deposit Dispatch
        deposit_res = await send_deposit_link_endpoint(booking.ota_confirmation_no, deposit_amount_usd=500.0)
        assert deposit_res["status"] == "success"
        assert deposit_res["deposit_amount_usd"] == 500.0


@pytest.mark.asyncio
async def test_non_discount_concessions_and_gm_override(session: AsyncSession):
    """Test non-discount concession authority, GM override resolution, rule updates, and idempotent seeding."""
    from app.db import ensure_default_company
    from app.hotel_seed import ensure_hotel_seed_data
    from app.fast_api_app import (
        list_approvals_endpoint,
        resolve_approval_endpoint,
        ResolveApprovalBody,
        update_property_authority_rule,
        AuthorityRuleUpdate,
    )
    from contextlib import asynccontextmanager
    from unittest.mock import patch
    from unittest.mock import patch

    company = await ensure_default_company(session)

    # 1. Initial idempotent seed
    prop = await ensure_hotel_seed_data(session, company.id)
    assert prop.id == "prop_khotels_entebbe"

    # 2. Second seed call must not duplicate entries
    prop_second = await ensure_hotel_seed_data(session, company.id)
    assert prop_second.id == "prop_khotels_entebbe"

    @asynccontextmanager
    async def mock_session_scope():
        yield session

    with patch("app.fast_api_app.session_scope", mock_session_scope):
        # 3. List approvals (verifies timezone handling & concession tagging)
        apprs = await list_approvals_endpoint(property_id=prop.id)
        assert len(apprs) >= 4
        types = [a["request_type"] for a in apprs]
        assert "room_upgrade" in types
        assert "complimentary_meal" in types
        assert "complimentary_transport" in types

        # 4. Resolve approval with GM Executive Override
        appr_override = await resolve_approval_endpoint(
            "appr_khotels_live_kash_01",
            ResolveApprovalBody(outcome="approved", resolved_by="Mr Kash", is_gm_override=True),
        )
        assert appr_override["outcome"] == "approved"
        assert "GM Executive Override" in appr_override["resolved_by"]

        # 5. Resolve Counter with custom proposal
        appr_counter = await resolve_approval_endpoint(
            "appr_khotels_live_upgrade_01",
            ResolveApprovalBody(outcome="countered", resolved_by="Joram Alvin Senyonga", notes="Offer Executive Suite at $40 add-on"),
        )
        assert appr_counter["outcome"] == "countered"
        assert "Executive Suite at $40" in appr_counter["notes"]

        # 6. Update Authority Rule via PUT
        rule_res = await update_property_authority_rule(
            property_id=prop.id,
            rule_id="rule_t1_upgrade",
            body=AuthorityRuleUpdate(max_usd_value=120.0),
        )
        assert rule_res["status"] == "updated"
        assert rule_res["max_usd_value"] == 120.0

        # 7. Reset demo queue idempotently
        await ensure_hotel_seed_data(session, company.id, reset=True)
        reset_apprs = await list_approvals_endpoint(property_id=prop.id)
        assert all(a["status"] == "pending" for a in reset_apprs)


@pytest.mark.asyncio
async def test_manual_payment_override_and_dynamic_allotment(session: AsyncSession):
    """Test staff manual payment override (Mobile Money/Cash/Wire) and dynamic room allotment."""
    from app.db import ensure_default_company, session_scope
    from app.fast_api_app import (
        update_allotment_endpoint,
        list_allotments_endpoint,
        record_stay_payment_endpoint,
        get_guest_dossier_endpoint,
        UpdateAllotmentBody,
        StayPaymentOverrideBody,
    )
    from app.hotel_seed import ensure_hotel_seed_data
    from app.hotel_models import PropertyORM

    company = await ensure_default_company(session)
    prop = PropertyORM(
        id="prop_khotels_allot_test",
        company_id=company.id,
        name="KHotels Entebbe",
        slug="khotels-allot-test",
        timezone="Africa/Kampala",
        currency="USD",
    )
    session.add(prop)
    await session.commit()

    # 1. Seed initial data
    await ensure_hotel_seed_data(session, company.id, reset=True)

    from contextlib import asynccontextmanager
    from unittest.mock import patch
    from unittest.mock import patch

    @asynccontextmanager
    async def mock_session_scope():
        yield session

    with patch("app.fast_api_app.session_scope", mock_session_scope):
        # 2. Test Dynamic Allotment update
        allot_res = await update_allotment_endpoint(
            property_id=prop.id,
            room_type_id="room_khotels_dlx",
            body=UpdateAllotmentBody(allotment_rooms=8, release_hours_prior=24),
        )
        assert allot_res["status"] == "updated"
        assert allot_res["allotment_rooms"] == 8
        assert allot_res["release_hours_prior"] == 24

        allotments = await list_allotments_endpoint(property_id="prop_khotels_entebbe")
        dlx = next((a for a in allotments if a["room_type_id"] == "room_khotels_dlx"), None)
        assert dlx is not None
        assert dlx["allotment_rooms"] == 8

        # 3. Test Staff Payment Override (e.g. MTN Mobile Money for Dr. Aris Thorne)
        pay_res = await record_stay_payment_endpoint(
            "BK-84920193",
            StayPaymentOverrideBody(
                amount_paid_usd=216.0,
                payment_method="mtn_momo",
                reference="MOMO-UG-998214",
                notes="Mr. Kash verified 30% deposit via MoMo merchant code 559102",
                authorized_by="Mr. Kash (General Manager)",
            ),
        )
        assert pay_res["status"] == "confirmed"
        assert pay_res["amount_paid_usd"] == 216.0
        assert "MTN Mobile Money" in pay_res["payment_method"]
        assert pay_res["reference"] == "MOMO-UG-998214"

        # 4. Verify guest dossier reflects confirmed stay
        dossier = await get_guest_dossier_endpoint("BK-84920193")
        assert dossier["guest_name"] == "Dr. Aris Thorne"
        # The deposit and confirmed milestones should now be completed
        deposit_milestone = next(m for m in dossier["timeline"] if m["key"] == "deposit")
        confirmed_milestone = next(m for m in dossier["timeline"] if m["key"] == "confirmed")
        assert deposit_milestone["status"] == "completed"
        assert confirmed_milestone["status"] == "completed"


@pytest.mark.asyncio
async def test_create_approval_endpoint(session: AsyncSession):
    """Test manual creation of negotiation approval requests via POST /api/approvals."""
    from app.db import ensure_default_company
    from app.hotel_seed import ensure_hotel_seed_data
    from app.fast_api_app import create_approval_endpoint, CreateApprovalBody, list_approvals_endpoint
    from contextlib import asynccontextmanager
    from unittest.mock import patch
    from unittest.mock import patch

    company = await ensure_default_company(session)
    prop = await ensure_hotel_seed_data(session, company.id)

    @asynccontextmanager
    async def mock_session_scope():
        yield session

    with patch("app.fast_api_app.session_scope", mock_session_scope):
        # 1. Create a Tier 1 negotiation for Joram (individual discount)
        body1 = CreateApprovalBody(
            property_id=prop.id,
            guest_name="Sarah Namubiru",
            requested_terms="10% discount on Deluxe Room for 3 nights",
            request_type="discount_negotiation",
            value_at_risk_usd=120.0,
        )
        res1 = await create_approval_endpoint(body1)
        assert res1["status"] == "success"
        assert res1["current_tier"] == 1
        assert "Reservations Manager" in res1["current_assignee_role"]
        assert res1["guest_name"] == "Sarah Namubiru"

        # 2. Create a Tier 2 negotiation for Mr Kash (high value group)
        body2 = CreateApprovalBody(
            property_id=prop.id,
            guest_name="TotalEnergies Uganda Delegation",
            requested_terms="12 rooms for 5 nights with 20% group discount + Victoria Hall waiver",
            request_type="group_offer",
            value_at_risk_usd=2800.0,
        )
        res2 = await create_approval_endpoint(body2)
        assert res2["status"] == "success"
        assert res2["current_tier"] == 2
        assert "General Manager" in res2["current_assignee_role"]

        # 3. Verify they show up in list_approvals_endpoint
        apprs = await list_approvals_endpoint(property_id=prop.id)
        names = [a["guest_name"] for a in apprs]
        assert "Sarah Namubiru" in names
        assert "TotalEnergies Uganda Delegation" in names


@pytest.mark.asyncio
async def test_guest_search_and_deduplication(session: AsyncSession):
    """Test AJAX guest search autocomplete and fuzzy deduplication protection."""
    from app.db import ensure_default_company
    from app.hotel_seed import ensure_hotel_seed_data
    from app.fast_api_app import (
        compute_name_similarity,
        search_guests_endpoint,
        create_approval_endpoint,
        CreateApprovalBody,
        list_approvals_endpoint,
    )
    from contextlib import asynccontextmanager
    from unittest.mock import patch
    from unittest.mock import patch

    # 1. Test name similarity logic
    assert compute_name_similarity("Dr. Evelyn Mugabe", "Evelyn Mugabe") >= 0.90
    assert compute_name_similarity("Patrick Okello", "Patrik Okello") >= 0.85
    assert compute_name_similarity("Mukasa David", "David Mukasa") >= 0.90

    company = await ensure_default_company(session)
    prop = await ensure_hotel_seed_data(session, company.id)

    @asynccontextmanager
    async def mock_session_scope():
        yield session

    with patch("app.fast_api_app.session_scope", mock_session_scope):
        # 2. Test AJAX search endpoint
        results = await search_guests_endpoint(query="Evelyn", property_id=prop.id)
        assert len(results) >= 1
        evelyn = next(r for r in results if "Evelyn" in r["guest_name"])
        assert evelyn["has_active_approval"] is True
        assert evelyn["active_approval_id"] is not None

        # 3. Log negotiation with slightly different name "Evelyn Mugabe" (without "Dr.")
        dedup_body = CreateApprovalBody(
            property_id=prop.id,
            guest_name="Evelyn Mugabe",
            requested_terms="Additional late checkout requested until 16:00",
            request_type="late_checkout",
            value_at_risk_usd=3500.0,
            update_if_exists=True,
        )
        dedup_res = await create_approval_endpoint(dedup_body)
        assert dedup_res["status"] == "updated_existing"
        assert dedup_res["was_deduplicated"] is True
        assert "Additional late checkout" in dedup_res["requested_terms"]

        # 4. Verify no duplicate approval was created in the database
        apprs = await list_approvals_endpoint(property_id=prop.id)
        evelyn_apprs = [a for a in apprs if "Evelyn" in a["guest_name"]]
        assert len(evelyn_apprs) == 1


@pytest.mark.asyncio
async def test_jev_coprocessor_and_telemetry(session: AsyncSession):
    """Test TypeSafe AI Jev (jev-1.13 / System One) Choice, Noul, Score primitives and telemetry."""
    from contextlib import asynccontextmanager
    from unittest.mock import patch
    from unittest.mock import patch
    from app.db import ensure_default_company
    from app.hotel_seed import ensure_hotel_seed_data
    from app.fast_api_app import (
        get_jev_telemetry_endpoint,
        evaluate_jev_endpoint,
        update_jev_config_endpoint,
        JevEvaluateBody,
        JevConfigUpdateBody,
    )

    company = await ensure_default_company(session)
    prop = await ensure_hotel_seed_data(session, company.id)

    @asynccontextmanager
    async def mock_session_scope():
        yield session

    with patch("app.fast_api_app.session_scope", mock_session_scope):
        # 1. Fetch initial seeded telemetry
        telem = await get_jev_telemetry_endpoint(prop.id)
        assert telem["config"]["jev_mode"] == "active"
        assert telem["summary"]["total_decisions_logged"] >= 4
        assert telem["pricing_benchmark"]["jev_input_per_1m_usd"] == 0.042
        assert telem["pricing_benchmark"]["gemini_flash_input_per_1m_usd"] == 0.30

        # 2. Evaluate a group delegation inquiry through Jev (Score primitive)
        eval_res = await evaluate_jev_endpoint(
            prop.id,
            JevEvaluateBody(
                message="We are a WHO delegation needing 10 Classic Lake Suites in May 2026 with conference catering. Ready to pay deposit now.",
                task_area="lead_priority_score",
                current_step="QUALIFYING",
            ),
        )
        assert eval_res["primitive"] == "Score"
        assert eval_res["score_value"] >= 70.0
        assert eval_res["explanation"]["temperature"] == "hot"
        assert len(eval_res["explanation"]["breakdown"]) >= 4

        # 3. Evaluate simple FAQ (Wi-Fi / pool hours) -> Noul primitive
        faq_res = await evaluate_jev_endpoint(
            prop.id,
            JevEvaluateBody(
                message="What time is breakfast and what is the wifi password?",
                task_area="faq_vs_research",
                current_step="INQUIRY_RECEIVED",
            ),
        )
        assert faq_res["primitive"] == "Noul"
        assert faq_res["decision_label"] == "NOUL_FALSE_DIRECT_POLICY_FAQ"
        assert faq_res["fallback_triggered"] is False

        # 4. Switch tenant Jev kill-switch on and verify fallback to Gemini root_agent
        cfg_res = await update_jev_config_endpoint(
            prop.id,
            JevConfigUpdateBody(
                jev_mode="disabled",
                jev_confidence_threshold=0.88,
                jev_timeout_ms=200,
                jev_kill_switch=True,
            ),
        )
        assert cfg_res["jev_mode"] == "disabled"
        assert cfg_res["jev_confidence_threshold"] == 0.88
        assert cfg_res["jev_kill_switch"] is True

        disabled_eval = await evaluate_jev_endpoint(
            prop.id,
            JevEvaluateBody(message="Can I book 2 nights this Friday?", current_step="QUALIFYING"),
        )
        assert disabled_eval["fallback_triggered"] is True
        assert disabled_eval["decision_label"] == "gemini_coordinator_fallback"


@pytest.mark.asyncio
async def test_abandoned_booking_intelligence_and_dormant_lifecycle(session: AsyncSession):
    """Test 3-Layer Abandoned-Booking Intelligence, 1-Tap Exit Poll, Win-Back, and Dormant Wake-Up Timer."""
    from contextlib import asynccontextmanager
    from unittest.mock import patch
    from unittest.mock import patch
    from sqlalchemy import select
    from app.db import ensure_default_company
    from app.hotel_seed import ensure_hotel_seed_data
    from app.fast_api_app import (
        get_abandoned_intelligence_endpoint,
        classify_abandoned_booking_endpoint,
        action_abandoned_booking_endpoint,
        AbandonedClassifyBody,
        AbandonedActionBody,
    )

    company = await ensure_default_company(session)
    prop = await ensure_hotel_seed_data(session, company.id)

    @asynccontextmanager
    async def mock_session_scope():
        yield session

    with patch("app.fast_api_app.session_scope", mock_session_scope):
        # 1. List seeded abandoned intelligence records
        intel = await get_abandoned_intelligence_endpoint(prop.id)
        assert intel["summary"]["total_abandoned_cases"] >= 4
        assert intel["summary"]["total_value_at_risk_usd"] > 3000.0
        items = intel["items"]
        target_item = items[0]

        # 2. Submit Guest 1-Tap Exit Reason Poll + Thread Transcript classification
        poll_res = await classify_abandoned_booking_endpoint(
            prop.id,
            target_item["id"],
            AbandonedClassifyBody(
                one_tap_poll_response="found_cheaper_ota",
                chat_excerpt="Saw £2,118 non-refundable on Booking.com for 24 nights",
            ),
        )
        assert poll_res["status"] == "classified"
        assert poll_res["one_tap_poll_response"] == "found_cheaper_ota"
        assert poll_res["reason_code"] == "found_cheaper_ota"

        # 3. Dispatch 1-Tap Win-Back Offer
        wb_res = await action_abandoned_booking_endpoint(
            prop.id,
            target_item["id"],
            AbandonedActionBody(action="send_winback"),
        )
        assert wb_res["status"] == "success"
        assert wb_res["winback_status"] == "offer_sent"
        assert wb_res["lifecycle_state"] == "nurture"

        # 4. Schedule DORMANT wake-up timer and verify ScheduledActionORM(kind="dormant_wakeup")
        dorm_res = await action_abandoned_booking_endpoint(
            prop.id,
            target_item["id"],
            AbandonedActionBody(action="schedule_dormant", wake_up_date="2026-12-01"),
        )
        assert dorm_res["lifecycle_state"] == "dormant"
        assert dorm_res["wake_up_date"] == "2026-12-01"

        stmt = select(ScheduledActionORM).where(
            ScheduledActionORM.kind == "dormant_wakeup",
            ScheduledActionORM.idempotency_key.like(f"dormant_wakeup_{target_item['id']}_%"),
        )
        wake_action = (await session.execute(stmt)).scalars().first()
        assert wake_action is not None

        # 5. Recover booking back into direct ledger
        wake_res = await action_abandoned_booking_endpoint(
            prop.id,
            target_item["id"],
            AbandonedActionBody(action="recover_booking"),
        )
        assert wake_res["lifecycle_state"] == "won_back"
        assert wake_res["winback_status"] == "recovered"


@pytest.mark.asyncio
async def test_guest_service_requests_and_chef_alternatives(session: AsyncSession):
    """Test In-House Guest Service Requests, automatic Chef alternatives, SLA routing, and Night-Audit Folio posting."""
    from contextlib import asynccontextmanager
    from unittest.mock import patch
    from unittest.mock import patch
    from app.db import ensure_default_company
    from app.hotel_seed import ensure_hotel_seed_data
    from app.fast_api_app import (
        get_service_requests_endpoint,
        create_service_request_endpoint,
        action_service_request_endpoint,
        CreateServiceRequestBody,
        ServiceRequestActionBody,
    )

    company = await ensure_default_company(session)
    prop = await ensure_hotel_seed_data(session, company.id)

    @asynccontextmanager
    async def mock_session_scope():
        yield session

    with patch("app.fast_api_app.session_scope", mock_session_scope):
        # 1. List seeded service requests
        srv_data = await get_service_requests_endpoint(prop.id)
        assert srv_data["summary"]["total_requests"] >= 4

        # 2. Guest orders unavailable "lobster_thermidor" -> automatic Chef alternative
        create_res = await create_service_request_endpoint(
            prop.id,
            CreateServiceRequestBody(
                guest_name="Amb. Jean-Luc Moreau",
                room_number="301 (Classic Lake Suite)",
                catalog_key="lobster_thermidor",
            ),
        )
        assert create_res["status"] == "alternative_suggested"
        assert create_res["item_available"] is False
        assert "Jumbo Lake Victoria Prawns" in create_res["alternative_offered"]
        req_id = create_res["id"]

        # 3. Confirm Chef alternative
        alt_res = await action_service_request_endpoint(
            prop.id,
            req_id,
            ServiceRequestActionBody(action="accept_alternative"),
        )
        assert alt_res["status"] == "acknowledged"

        # 4. Escalate to Alice (Front Office Supervisor)
        esc_res = await action_service_request_endpoint(
            prop.id,
            req_id,
            ServiceRequestActionBody(action="escalate"),
        )
        assert esc_res["status"] == "escalated_to_supervisor"
        assert "Alice Namubiru" in esc_res["message"]

        # 5. Serve & post to Night-Audit Folio
        done_res = await action_service_request_endpoint(
            prop.id,
            req_id,
            ServiceRequestActionBody(action="complete_post_folio"),
        )
        assert done_res["status"] == "served_posted_to_folio"
        assert done_res["folio_posted"] is True


@pytest.mark.asyncio
async def test_room_assignments_52_units_seasonal_peak_and_night_audit(session: AsyncSession):
    """Test 52-unit inventory, conflict-free physical room assignment, Peak Season AI discount block, and 04:00 EAT cutoff."""
    from contextlib import asynccontextmanager
    from unittest.mock import patch
    from unittest.mock import patch
    from fastapi import HTTPException
    from app.db import ensure_default_company
    from app.hotel_seed import ensure_hotel_seed_data
    from app.jev_engine import resolve_operational_business_date
    from app.fast_api_app import (
        get_room_assignments_endpoint,
        assign_physical_room_endpoint,
        get_operational_policies_endpoint,
        update_operational_policies_endpoint,
        trigger_channel_manager_sync_endpoint,
        AssignPhysicalRoomBody,
        OperationalPolicyUpdateBody,
    )

    company = await ensure_default_company(session)
    prop = await ensure_hotel_seed_data(session, company.id)

    # 1. Verify Alice's 04:00 EAT Late-Close Night Audit Business Date calculation
    # At 02:30 EAT (23:30 UTC on 2026-11-04), local clock is 2026-11-05 02:30 EAT (< 04:00 cutoff),
    # so business_date remains 2026-11-04 and is_late_close_grace_window is True.
    late_night_utc = datetime(2026, 11, 4, 23, 30, tzinfo=timezone.utc)
    bdate_info = resolve_operational_business_date(now_utc=late_night_utc, cutoff_hour=4)
    assert bdate_info["business_date"] == "2026-11-04"
    assert bdate_info["is_late_close_grace_window"] is True

    @asynccontextmanager
    async def mock_session_scope():
        yield session

    with patch("app.fast_api_app.session_scope", mock_session_scope):
        # 2. Verify 52 total physical units (48 Classic Rooms + 4 Suites)
        rooms_data = await get_room_assignments_endpoint(prop.id)
        assert rooms_data["total_physical_units"] == 52
        assert rooms_data["classic_rooms_count"] == 48
        assert rooms_data["suites_count"] == 4
        stays = rooms_data["stays"]
        assert len(stays) >= 2

        # Find two stays with overlapping dates (or create/inspect existing stays)
        from app.hotel_models import OtaBookingLogORM
        stay_a = OtaBookingLogORM(
            id="stay_overlap_test_a",
            property_id=prop.id,
            source_channel="booking_com",
            ota_confirmation_no="OVL-A-001",
            guest_name="Overlap Guest A",
            check_in_date="2026-12-10",
            check_out_date="2026-12-15",
            room_type_name="Junior Lake Suite",
            payout_total_usd=1000.0,
            raw_email_subject="Booking A",
        )
        stay_b_overlapping = OtaBookingLogORM(
            id="stay_overlap_test_b",
            property_id=prop.id,
            source_channel="expedia",
            ota_confirmation_no="OVL-B-002",
            guest_name="Overlap Guest B",
            check_in_date="2026-12-12",
            check_out_date="2026-12-16",
            room_type_name="Junior Lake Suite",
            payout_total_usd=800.0,
            raw_email_subject="Booking B",
        )
        stay_c_non_overlapping = OtaBookingLogORM(
            id="stay_overlap_test_c",
            property_id=prop.id,
            source_channel="direct_web",
            ota_confirmation_no="OVL-C-003",
            guest_name="Non-Overlap Guest C",
            check_in_date="2026-12-15",
            check_out_date="2026-12-18",
            room_type_name="Junior Lake Suite",
            payout_total_usd=600.0,
            raw_email_subject="Booking C",
        )
        session.add_all([stay_a, stay_b_overlapping, stay_c_non_overlapping])
        await session.commit()

        # 3. Assign Stay A to Room 302 (2026-12-10 to 2026-12-15)
        res1 = await assign_physical_room_endpoint(
            prop.id,
            "stay_overlap_test_a",
            AssignPhysicalRoomBody(room_number="302"),
        )
        assert res1["assigned_room"] == "302"

        # 4. Attempting to assign overlapping Stay B (2026-12-12 to 2026-12-16) to Room 302 must raise 409
        with pytest.raises(HTTPException) as exc_info:
            await assign_physical_room_endpoint(
                prop.id,
                "stay_overlap_test_b",
                AssignPhysicalRoomBody(room_number="302"),
            )
        assert exc_info.value.status_code == 409

        # 5. Assigning non-overlapping Stay C (checks in 2026-12-15 when Stay A checks out) to the SAME Room 302 succeeds!
        res3 = await assign_physical_room_endpoint(
            prop.id,
            "stay_overlap_test_c",
            AssignPhysicalRoomBody(room_number="302"),
        )
        assert res3["assigned_room"] == "302"

        # 6. Test Seasonal Occupancy Mode: Peak (~100%) blocks Tier 0 AI rate discounts
        pol_res = await update_operational_policies_endpoint(
            prop.id,
            OperationalPolicyUpdateBody(seasonal_mode="peak"),
        )
        assert pol_res["seasonal_mode"] == "peak"

        # In peak season, even a 3% discount cannot be handled by Tier 0 AI — it must escalate to Tier 1 (Joram)
        peak_rule = await evaluate_authority(session, prop.id, discount_pct=3.0, value_usd=20.0)
        assert peak_rule is not None
        assert peak_rule.tier >= 1

        # Restore Average (~50%) season -> 3% discount is handled by Tier 0 AI again
        await update_operational_policies_endpoint(
            prop.id,
            OperationalPolicyUpdateBody(seasonal_mode="average"),
        )
        avg_rule = await evaluate_authority(session, prop.id, discount_pct=3.0, value_usd=20.0)
        assert avg_rule is not None
        assert avg_rule.tier == 0

        # 7. Test Operational Policies GET & 2-Way Channel Manager Sync
        pol_get = await get_operational_policies_endpoint(prop.id)
        assert len(pol_get["rbac_matrix"]) >= 5
        sync_res = await trigger_channel_manager_sync_endpoint(prop.id)
        assert sync_res["status"] == "synced"
        assert sync_res["total_units_synced"] == 52


def test_airbnb_dls_ui_views_render_all_innovations():
    """Verify that both /hotel/ops and /hotel/guest render Airbnb DLS panels, responsive tables, and closedby=any dialog."""
    from app.hotel_views import render_hotel_ops_page, render_hotel_guest_page

    ops_html = render_hotel_ops_page()
    assert "TypeSafe AI Jev" in ops_html
    assert "Abandoned-Booking Intelligence, Lead Scoring &amp; Win-Back Engine" in ops_html
    assert "In-House Guest Service Requests &amp; F&amp;B Menu SLA Queue" in ops_html
    assert "Conflict-Free Room Assignment, Seasonal OTA Guard &amp; Night-Audit Late-Close" in ops_html
    assert 'closedby="any"' in ops_html
    assert 'role="region"' in ops_html
    assert 'class="sr-only"' in ops_html

    guest_html = render_hotel_guest_page()
    assert "In-Room Dining &amp; Instant Service Requests" in guest_html
    assert "Not Ready to Complete Your Booking Yet?" in guest_html
    assert "submitGuestServiceOrder" in guest_html
    assert "sendGuestOneTapPoll" in guest_html


@pytest.mark.asyncio
async def test_cross_pipeline_connections(session: AsyncSession):
    """Verify all 6 cross-pipeline connections between earlier pipelines and new features."""
    from contextlib import asynccontextmanager
    from unittest.mock import patch
    from datetime import datetime, timedelta, timezone
    from unittest.mock import patch
    from sqlalchemy import select
    from app.db import ensure_default_company
    from app.hotel_models import (
        AbandonedBookingInsightORM,
        GuestServiceRequestORM,
        JevDecisionLogORM,
        ScheduledActionORM,
    )
    from app.hotel_seed import ensure_hotel_seed_data
    from app.sla_engine import resolve_approval_request, tick_sla_engine
    from app.fast_api_app import (
        CreateApprovalBody,
        HotelChatRequest,
        StayPaymentOverrideBody,
        WalkinCreateBody,
        create_approval_endpoint,
        create_walkin_stay_endpoint,
        hotel_stay_chat_endpoint,
        list_approvals_endpoint,
        record_stay_payment_endpoint,
    )

    company = await ensure_default_company(session)
    prop = await ensure_hotel_seed_data(session, company.id)

    @asynccontextmanager
    async def mock_session_scope():
        yield session

    with patch("app.fast_api_app.session_scope", mock_session_scope):
        # 1. Gap 3A & 3B: Guest chat (`/api/stays/chat`) automatically creates In-House Service Request + Abandoned Insight
        chat_srv = await hotel_stay_chat_endpoint(
            HotelChatRequest(
                message="Can we order Lobster Thermidor to Room 204 tonight?",
                guest_name="Princess Nakato",
                stay_ref="STAY-204-TEST",
                property_id=prop.id,
            )
        )
        assert chat_srv["service_request_id"] is not None
        assert "Nile Perch" in chat_srv["reply"]

        chat_ab = await hotel_stay_chat_endpoint(
            HotelChatRequest(
                message="I saw £2,118 on Booking.com which is too expensive for our budget, so we might cancel my inquiry.",
                guest_name="Marcus Vance",
                guest_email="marcus@vance.org",
                stay_ref="STAY-VANCE-01",
                property_id=prop.id,
            )
        )
        assert chat_ab["abandoned_insight_id"] is not None
        assert "Price-Match Guarantee" in chat_ab["reply"]

        # 2. Gap 4 & 5: Manual negotiation intake (`/api/approvals`) logs to Jev & returns 9-signal lead_priority_score in GET `/api/approvals`
        manual_appr = await create_approval_endpoint(
            CreateApprovalBody(
                property_id=prop.id,
                guest_name="Dr. Samuel Ochieng",
                requested_terms="Need 12% discount on 4 Classic Rooms for 3 nights + airport shuttle",
                request_type="discount_negotiation",
                value_at_risk_usd=2160.0,
                allow_duplicate=True,
            )
        )
        assert manual_appr["status"] == "success"
        apprs = await list_approvals_endpoint(property_id=prop.id)
        matched_appr = next(a for a in apprs if a["id"] == manual_appr["id"])
        assert matched_appr["lead_priority_score"] >= 60
        assert "lead_score_breakdown" in matched_appr
        assert "jev_queue_action" in matched_appr

        # 3. Gap 2: Declining a negotiation automatically populates `AbandonedBookingInsightORM`
        await resolve_approval_request(
            session=session,
            approval_id=manual_appr["id"],
            outcome="declined",
            resolved_by="Joram Alvin Senyonga",
            notes="Below minimum margin floor.",
        )
        ab_check = await session.execute(
            select(AbandonedBookingInsightORM).where(AbandonedBookingInsightORM.guest_name == "Dr. Samuel Ochieng")
        )
        ab_row = ab_check.scalars().first()
        assert ab_row is not None
        assert ab_row.lifecycle_state == "abandoned"
        assert "declined" in (ab_row.chat_excerpt or "").lower()

        # 4. Gap 6: Walk-in creation stamps 04:00 EAT business date + conflict-free physical room; payment override recovers abandoned lead
        walkin_res = await create_walkin_stay_endpoint(
            WalkinCreateBody(
                guest_name="Dr. Samuel Ochieng",
                nights=2,
                total_rate_usd=360.0,
                property_id=prop.id,
            )
        )
        assert walkin_res["status"] == "success"
        assert walkin_res["assigned_room_number"] is not None
        assert walkin_res["business_date"] is not None

        pay_res = await record_stay_payment_endpoint(
            walkin_res["ota_confirmation_no"],
            StayPaymentOverrideBody(
                amount_paid_usd=180.0,
                payment_method="mtn_momo",
                reference="MOMO-998877",
            ),
        )
        assert pay_res["status"] == "confirmed"
        assert pay_res["business_date"] is not None
        await session.refresh(ab_row)
        assert ab_row.lifecycle_state == "won_back"
        assert ab_row.winback_status == "recovered"

        # 5. Gap 1: `tick_sla_engine()` processes due `service_sla_escalation` and `dormant_wakeup` actions
        past_due = datetime.now(timezone.utc) - timedelta(minutes=2)
        srv_row = await session.get(GuestServiceRequestORM, chat_srv["service_request_id"])
        assert srv_row is not None
        srv_row.status = "pending"

        # Force the scheduled service escalation action to be due now
        from app.services.hotel_domain_service import (
            BookingMetadataCodec,
            HotelDomainService,
        )

        sched_stmt = select(ScheduledActionORM).where(
            ScheduledActionORM.idempotency_key == HotelDomainService.service_sla_idempotency_key(srv_row.id)
        )
        sched_act = (await session.execute(sched_stmt)).scalars().first()
        assert sched_act is not None
        sched_act.due_at = past_due

        # Also create a dormant insight + due dormant_wakeup action
        ab_vance = await session.get(AbandonedBookingInsightORM, chat_ab["abandoned_insight_id"])
        assert ab_vance is not None
        ab_vance.lifecycle_state = "dormant"
        session.add(
            ScheduledActionORM(
                id="act_dormant_test_01",
                kind="dormant_wakeup",
                due_at=past_due,
                status="pending",
                payload={
                    "abandoned_id": ab_vance.id,
                    "property_id": prop.id,
                    "case_id": ab_vance.case_id or "STAY-VANCE-01",
                    "guest_name": ab_vance.guest_name,
                },
                idempotency_key=f"dormant_test_{ab_vance.id}",
            )
        )
        await session.commit()

        tick_res = await tick_sla_engine(session)
        assert tick_res["processed"] >= 2
        assert tick_res["escalations"] >= 1
        assert tick_res["reminders"] >= 1

        await session.refresh(srv_row)
        assert srv_row.status == "escalated_to_supervisor"
        assert "Alice Namubiru" in (srv_row.assigned_staff_name or "")

        await session.refresh(ab_vance)
        assert ab_vance.lifecycle_state == "nurture"
        assert ab_vance.winback_status == "wakeup_triggered"

        # 6. Verify BookingMetadataCodec idempotency & tag preservation across multiple updates
        s1 = BookingMetadataCodec.set_assigned_room("Initial OTA email", "302")
        s2 = BookingMetadataCodec.set_business_date(s1, "2026-11-02", cutoff_hour=4)
        s3 = BookingMetadataCodec.append_note_preserving_tags(s2, "Deposit of $180 received via MTN MoMo.")
        s4 = BookingMetadataCodec.append_note_preserving_tags(s3, "[Digital Check-in: Flight SN468]")
        assert BookingMetadataCodec.get_assigned_room(s4) == "302"
        assert BookingMetadataCodec.get_business_date(s4) == "2026-11-02"
        assert "Deposit of $180" in s4
        assert "[Digital Check-in: Flight SN468]" in s4


@pytest.mark.asyncio
async def test_ota_email_multi_outcome_lifecycle_and_admin_imap_settings(session: AsyncSession):
    """Verify all 5 OTA email outcomes (confirmed, modified, payment_failed, cancelled, inquiry) and Admin IMAP settings."""
    from contextlib import asynccontextmanager
    from unittest.mock import patch
    from unittest.mock import patch
    from sqlalchemy import select
    from starlette.requests import Request
    from app.db import ensure_default_company
    from app.hotel_seed import ensure_hotel_seed_data
    from app.hotel_models import AbandonedBookingInsightORM, OtaBookingLogORM
    from app.fast_api_app import (
        OtaEmailHostConfigBody,
        ResendInboundWebhookBody,
        get_ota_email_host_config_endpoint,
        resend_inbound_email_webhook,
        update_ota_email_host_config_endpoint,
    )

    company = await ensure_default_company(session)
    prop = await ensure_hotel_seed_data(session, company.id)

    @asynccontextmanager
    async def mock_session_scope():
        yield session

    dummy_req = Request({"type": "http", "headers": []})

    with patch("app.fast_api_app.session_scope", mock_session_scope):
        # 1. Outcome A: New Confirmed Booking.com Email
        res_conf = await resend_inbound_email_webhook(
            ResendInboundWebhookBody(
                subject="Booking.com confirmation - BK-7700112 for Amanda Cross",
                text=(
                    "Guest name: Amanda Cross\n"
                    "Check-in: 2026-11-20\n"
                    "Check-out: 2026-11-23\n"
                    "Room: Classic Lake Suite\n"
                    "Total: $570.00\n"
                    "Email: amanda.cross@globetrotter.org"
                ),
                property_id=prop.id,
            ),
            dummy_req,
        )
        assert res_conf["event_type"] == "confirmed"
        assert res_conf["processing_status"] == "created"
        assert res_conf["assigned_room"] is not None

        # 2. Outcome B: Modification Email for the same Booking.com reference BK-7700112
        res_mod = await resend_inbound_email_webhook(
            ResendInboundWebhookBody(
                subject="Booking.com modification for booking BK-7700112 - Amanda Cross",
                text=(
                    "Reservation modified by guest.\n"
                    "Guest name: Amanda Cross\n"
                    "Check-in: 2026-11-21\n"
                    "Check-out: 2026-11-25\n"
                    "Room: Junior Lake Suite\n"
                    "Total: $800.00\n"
                    "Email: amanda.cross@globetrotter.org"
                ),
                property_id=prop.id,
            ),
            dummy_req,
        )
        assert res_mod["event_type"] == "modified"
        assert res_mod["processing_status"] == "modified"
        assert res_mod["log_id"] == res_conf["log_id"]
        mod_row = await session.get(OtaBookingLogORM, res_conf["log_id"])
        assert mod_row is not None
        assert mod_row.payout_total_usd == 800.0
        assert "Junior Lake Suite" in mod_row.room_type_name

        # 3. Outcome C: Unsuccessful / Credit Card Declined OTA Email -> Payment Rescue + Abandoned Insight
        res_fail = await resend_inbound_email_webhook(
            ResendInboundWebhookBody(
                subject="Booking.com URGENT: Invalid credit card for booking BK-8812044 for Marcus Vance",
                text=(
                    "Credit card declined during pre-authorization.\n"
                    "Guest name: Marcus Vance\n"
                    "Check-in: 2026-11-12\n"
                    "Check-out: 2026-11-15\n"
                    "Room: Classic Suite\n"
                    "Total: $540.00\n"
                    "Email: marcus.vance@uktravel.co.uk"
                ),
                property_id=prop.id,
            ),
            dummy_req,
        )
        assert res_fail["event_type"] == "payment_failed"
        assert res_fail["processing_status"] == "payment_failed"

        ab_fail_stmt = select(AbandonedBookingInsightORM).where(
            AbandonedBookingInsightORM.property_id == prop.id,
            AbandonedBookingInsightORM.drop_off_stage == "ota_payment_failed",
        )
        ab_fail = (await session.execute(ab_fail_stmt)).scalars().first()
        assert ab_fail is not None
        assert ab_fail.ai_classified_reason == "payment_friction"

        # 4. Outcome D: Cancellation Email for BK-7700112 -> Releases Physical Room & Creates Win-Back Lead
        res_canc = await resend_inbound_email_webhook(
            ResendInboundWebhookBody(
                subject="Booking.com cancellation confirmation - BK-7700112 for Amanda Cross",
                text=(
                    "This booking has been cancelled by the guest.\n"
                    "Booking number: BK-7700112\n"
                    "Guest name: Amanda Cross\n"
                    "Check-in: 2026-11-21\n"
                    "Check-out: 2026-11-25\n"
                    "Room: Junior Lake Suite\n"
                    "Total: $800.00\n"
                    "Email: amanda.cross@globetrotter.org"
                ),
                property_id=prop.id,
            ),
            dummy_req,
        )
        assert res_canc["event_type"] == "cancelled"
        assert res_canc["processing_status"] == "cancelled"
        assert res_canc["assigned_room"] is None  # Physical room immediately released!

        ab_canc_stmt = select(AbandonedBookingInsightORM).where(
            AbandonedBookingInsightORM.property_id == prop.id,
            AbandonedBookingInsightORM.drop_off_stage == "ota_cancelled",
        )
        ab_canc = (await session.execute(ab_canc_stmt)).scalars().first()
        assert ab_canc is not None

        # 5. Outcome E: Pre-Booking Guest Inquiry via Expedia
        res_inq = await resend_inbound_email_webhook(
            ResendInboundWebhookBody(
                subject="Expedia pre-booking inquiry - EXP-551920 from Dr. Elena Rostova",
                text=(
                    "Message from guest before booking:\n"
                    "Guest name: Dr. Elena Rostova\n"
                    "Check-in: 2026-12-01\n"
                    "Check-out: 2026-12-05\n"
                    "Room: Classic Lake Suite\n"
                    "Total: $760.00\n"
                    "Email: elena.rostova@geneva-inst.ch\n"
                    "Question: Can we pay via corporate bank wire or MTN MoMo?"
                ),
                property_id=prop.id,
            ),
            dummy_req,
        )
        assert res_inq["event_type"] == "inquiry"
        assert res_inq["processing_status"] == "inquiry_pending"

        # 6. Verify Admin Settings Email Host Config (PUT & GET) without writing to real .env
        with patch("app.fast_api_app._update_env_var") as mock_env_update:
            import os

            def _fake_env_update(k: str, v: str) -> None:
                os.environ[k] = v

            mock_env_update.side_effect = _fake_env_update
            upd_cfg = await update_ota_email_host_config_endpoint(
                prop.id,
                OtaEmailHostConfigBody(
                    ota_imap_host="mail.khotels.ug",
                    ota_imap_port=993,
                    ota_imap_user="reservations@khotels.ug",
                    ota_imap_password="cpanel_secret_password_2026",
                    ota_imap_folder="INBOX",
                ),
            )
            assert upd_cfg["configured"] is True

            cfg_read = await get_ota_email_host_config_endpoint(prop.id)
            assert cfg_read["ota_imap_host"] == "mail.khotels.ug"
            assert cfg_read["ota_imap_user"] == "reservations@khotels.ug"
            assert cfg_read["ota_imap_password_configured"] is True
            assert "••••" in cfg_read["ota_imap_password_masked"]


@pytest.mark.asyncio
async def test_multi_hotel_isolated_settings_homepages_and_durable_state_machine(session: AsyncSession):
    """Verify multi-hotel settings isolation with non-breaking 2-tier cascade fallback,
    individual hotel homepages (/hotel/{slug}), and per-hotel durable SafariCase state machine agents."""
    from contextlib import asynccontextmanager
    from unittest.mock import patch
    from unittest.mock import patch
    from fastapi import Request
    from app.db import CaseRepository, ensure_default_company
    from app.hotel_seed import ensure_hotel_seed_data
    from app.fast_api_app import (
        HotelChatRequest,
        HotelPropertySettingsUpdateBody,
        PropertyCreateBody,
        ResendInboundWebhookBody,
        StayPaymentOverrideBody,
        create_property_endpoint,
        get_hotel_landing_payload_endpoint,
        get_hotel_property_settings_endpoint,
        get_ota_email_host_config_endpoint,
        hotel_slug_landing_page,
        hotel_stay_chat_endpoint,
        record_stay_payment_endpoint,
        resend_inbound_email_webhook,
        update_hotel_property_settings_endpoint,
    )
    from app.state_schema import SafariJourneyStep

    company = await ensure_default_company(session)
    khotels = await ensure_hotel_seed_data(session, company.id)

    @asynccontextmanager
    async def mock_session_scope():
        yield session

    dummy_req = Request({"type": "http", "headers": []})

    with patch("app.fast_api_app.session_scope", mock_session_scope):
        # 1. Create a second hotel property ("Serena Lake Victoria Resort")
        created = await create_property_endpoint(
            PropertyCreateBody(
                name="Serena Lake Victoria Resort",
                slug="serena_lake_victoria",
                kind="resort",
                address="Kigo Peninsula, Lake Victoria, Kampala",
                concierge_name="Grace (Serena Concierge)",
                company_id=company.id,
            )
        )
        serena_id = created["id"]
        assert serena_id == "prop_serena_lake_victoria"

        # 2. Verify Non-Breaking 2-Tier Cascade: before any Serena override is set,
        #    Serena inherits global settings seamlessly without breaking legacy operation
        serena_initial_cfg = await get_hotel_property_settings_endpoint(serena_id)
        assert serena_initial_cfg["settings_source"] == "global_fallback"

        # 3. Configure per-hotel settings & homepage branding on Serena ONLY
        await update_hotel_property_settings_endpoint(
            "serena_lake_victoria",
            HotelPropertySettingsUpdateBody(
                ota_imap_host="mail.serenahotels.co.ug",
                ota_imap_port=993,
                ota_imap_user="bookings@serenahotels.co.ug",
                ota_imap_password="serena_imap_secret_pw",
                from_email="concierge@serenahotels.co.ug",
                gm_escalation_email="gm@serenahotels.co.ug",
                deposit_pct=0.25,
                max_ai_discount_pct=0.08,
                hero_badge="5-Star Golf & Marina Resort • Kigo",
                hero_title="Tuscan Elegance on Lake Victoria",
                hero_subtitle="Championship 18-hole golf course, private marina, and 15-minute AI + GM SLA.",
                direct_perk_label="Complimentary Marina Sunset Cruise",
            ),
        )

        # Verify Serena has its own isolated IMAP & commercial settings while KHotels Entebbe is untouched
        serena_email_cfg = await get_ota_email_host_config_endpoint(serena_id)
        khotels_email_cfg = await get_ota_email_host_config_endpoint(khotels.id)
        assert serena_email_cfg["settings_source"] == "property_override"
        assert serena_email_cfg["ota_imap_host"] == "mail.serenahotels.co.ug"
        assert serena_email_cfg["ota_imap_user"] == "bookings@serenahotels.co.ug"
        assert khotels_email_cfg["ota_imap_host"] != "mail.serenahotels.co.ug"

        # 4. Verify Inbound OTA Webhook auto-routes to Serena by matching `to` recipient (even when property_id is omitted)
        inbound_serena = await resend_inbound_email_webhook(
            ResendInboundWebhookBody(
                subject="Booking.com confirmation - BK-9944110 for Ambassador Kutesa",
                text=(
                    "Guest name: Ambassador Kutesa\n"
                    "Check-in: 2026-12-10\n"
                    "Check-out: 2026-12-14\n"
                    "Room: Junior Lake Suite\n"
                    "Total: $1200.00\n"
                    "Email: kutesa@diplomat.org"
                ),
                **{"to": "bookings@serenahotels.co.ug"},
            ),
            dummy_req,
        )
        assert inbound_serena["property_id"] == serena_id
        assert inbound_serena["event_type"] == "confirmed"

        # 5. Verify Individual Homepages (/hotel/{slug} and /api/properties/{slug}/landing)
        serena_landing = await get_hotel_landing_payload_endpoint("serena_lake_victoria")
        assert serena_landing["property"]["name"] == "Serena Lake Victoria Resort"
        assert serena_landing["property"]["homepage_url"] == "/hotel/serena_lake_victoria"
        assert serena_landing["branding"]["hero_title"] == "Tuscan Elegance on Lake Victoria"
        assert serena_landing["branding"]["direct_perk_label"] == "Complimentary Marina Sunset Cruise"
        assert len(serena_landing["rooms"]) >= 4
        assert len(serena_landing["available_hotels"]) >= 2

        html_resp = await hotel_slug_landing_page("serena_lake_victoria")
        assert html_resp.status_code == 200
        assert "prop_serena_lake_victoria" in html_resp.body.decode("utf-8")

        # 6. Verify Each Hotel's Homepage Chat is Linked to Its Own Durable SafariCase State Machine
        #    (Never skipping states: INQUIRY_RECEIVED -> QUALIFYING -> PROPOSAL_SENT -> NEGOTIATING)
        chat_serena_1 = await hotel_stay_chat_endpoint(
            HotelChatRequest(
                property_id="serena_lake_victoria",
                guest_name="Lady Sarah Kaggwa",
                guest_email="sarah.kaggwa@kampala.ug",
                message="Do you offer airport shuttle pickup from Entebbe?",
            )
        )
        assert chat_serena_1["property_id"] == serena_id
        assert "Serena Lake Victoria Resort" in chat_serena_1["reply"]
        assert chat_serena_1["journey_step"] == SafariJourneyStep.QUALIFYING.value

        chat_serena_2 = await hotel_stay_chat_endpoint(
            HotelChatRequest(
                property_id="serena_lake_victoria",
                guest_name="Lady Sarah Kaggwa",
                guest_email="sarah.kaggwa@kampala.ug",
                message="Can we get a 15% discount for 4 nights in the Junior Lake Suite?",
            )
        )
        assert chat_serena_2["case_id"] == chat_serena_1["case_id"]
        assert chat_serena_2["journey_step"] == SafariJourneyStep.NEGOTIATING.value
        assert chat_serena_2["transitions_applied"] == ["PROPOSAL_SENT", "NEGOTIATING"]

        # Verify the durable SafariCase in CaseRepository + audit events in CaseEventORM
        repo = CaseRepository(session)
        durable_case = await repo.get(chat_serena_1["case_id"])
        assert durable_case is not None
        assert durable_case.current_step == SafariJourneyStep.NEGOTIATING
        events = await repo.list_events(durable_case.id)
        transition_targets = [e.payload.get("to") for e in events if e.kind == "state_transition"]
        assert transition_targets == ["QUALIFYING", "PROPOSAL_SENT", "NEGOTIATING"]

        # 7. Record deposit payment on Serena booking and verify durable SafariCase advances to PRE_DEPARTURE
        pay_res = await record_stay_payment_endpoint(
            inbound_serena["confirmation_no"],
            StayPaymentOverrideBody(
                amount_paid_usd=360.0,
                payment_method="mtn_momo",
                reference="MOMO-SERENA-991",
                authorized_by="Serena Reservations Manager",
            ),
        )
        assert pay_res["status"] == "confirmed"
        paid_case = await repo.get(inbound_serena["case_id"])
        assert paid_case is not None
        assert paid_case.current_step == SafariJourneyStep.PRE_DEPARTURE


@pytest.mark.asyncio
async def test_hotel_chat_conversational_anti_repetition_and_ai_health_guardrail(session: AsyncSession):
    """Guardrail regression test: ensure consecutive guest turns ('hello', 'i need to book a room for my aniversaery',
    discount inquiries) never repeat a static string, progress the durable state machine, and pass /api/health/ai."""
    from contextlib import asynccontextmanager
    from unittest.mock import patch
    from unittest.mock import patch
    from app.db import ensure_default_company
    from app.hotel_seed import ensure_hotel_seed_data
    from app.fast_api_app import (
        HotelChatRequest,
        ai_and_pipeline_readiness_endpoint,
        hotel_stay_chat_endpoint,
    )
    from app.state_schema import SafariJourneyStep

    company = await ensure_default_company(session)
    prop = await ensure_hotel_seed_data(session, company.id)

    @asynccontextmanager
    async def mock_session_scope():
        yield session

    with patch("app.fast_api_app.session_scope", mock_session_scope):
        # 1. Turn 1: Greeting ("hello") -> QUALIFYING
        t1 = await hotel_stay_chat_endpoint(
            HotelChatRequest(
                property_id=prop.id,
                guest_name="David Mukasa",
                message="hello",
            )
        )
        assert t1["journey_step"] == SafariJourneyStep.QUALIFYING.value

        # 2. Turn 2: Anniversary booking ("i need to book a room for my aniversaery") -> PROPOSAL_SENT
        t2 = await hotel_stay_chat_endpoint(
            HotelChatRequest(
                property_id=prop.id,
                guest_name="David Mukasa",
                message="i need to book a room for my aniversaery",
                history=[
                    {"role": "user", "content": "hello"},
                    {"role": "assistant", "content": t1["reply"]},
                ],
            )
        )
        assert t2["reply"] != t1["reply"], "Consecutive chat turns must never repeat the same canned reply"
        assert any(w in t2["reply"].lower() for w in ("anniversary", "suite", "celebrat"))
        assert t2["journey_step"] == SafariJourneyStep.PROPOSAL_SENT.value

        # 3. Turn 3: Explicit autonomous discount inquiry ("can I get a 5% discount?")
        t3 = await hotel_stay_chat_endpoint(
            HotelChatRequest(
                property_id=prop.id,
                guest_name="David Mukasa",
                message="can I get a 5% discount?",
                history=[
                    {"role": "user", "content": "hello"},
                    {"role": "assistant", "content": t1["reply"]},
                    {"role": "user", "content": "i need to book a room for my aniversaery"},
                    {"role": "assistant", "content": t2["reply"]},
                ],
            )
        )
        assert t3["reply"] != t2["reply"]
        assert t3["reply"] != t1["reply"]

        # 4. Automated AI & Pipeline Readiness Endpoint (/api/health/ai)
        health = await ai_and_pipeline_readiness_endpoint(probe_live=False)
        assert health["safari_agents"]["zuri_onboarding_active"] is True
        assert health["hotel_concierge"]["durable_state_machine_linked"] is True
        assert health["hotel_concierge"]["active_properties_count"] >= 1

        # 5. Full Third-Party Integrations Health Endpoint (/api/health/integrations)
        from app.fast_api_app import health_integrations_endpoint

        int_health = await health_integrations_endpoint()
        assert int_health["status"] in ("ready", "degraded")
        assert "vertex_ai" in int_health["integrations"]
        assert "jev_decision_classifier" in int_health["integrations"]
        assert "google_maps_grounding_lite" in int_health["integrations"]
        assert "resend_email" in int_health["integrations"]
        assert "payments" in int_health["integrations"]
        assert "mapbox_raster_tiles" in int_health["integrations"]
        assert "cesium_ion_3d" in int_health["integrations"]


@pytest.mark.asyncio
async def test_end_to_end_negotiation_triage_continuity_and_multi_property_ops(session: AsyncSession):
    """Verify that:
    1. Normal room inquiry ('what room would you suggest for me today?') does NOT trigger manager escalation.
    2. Concession inquiry ('3 nights with a 10% discount, contact 0701289345') escalates to Director with SLA.
    3. Multi-turn continuity: guest checking back while pending receives SLA countdown and no duplicate approval is made.
    4. Group Fleet Switcher returns approvals across all properties (KHotels + Serena).
    5. Resolving the approval dispatches guest email and returns a 1-tap WhatsApp prompt.
    6. Returning guest receives management authorization terms and the 30% deposit link.
    """
    from contextlib import asynccontextmanager
    from unittest.mock import patch
    from unittest.mock import patch
    from sqlalchemy import select
    from app.db import ensure_default_company
    from app.hotel_models import PropertyORM, AuthorityRuleORM, ApprovalRequestORM
    from app.fast_api_app import (
        HotelChatRequest,
        hotel_stay_chat_endpoint,
        list_approvals_endpoint,
        resolve_approval_endpoint,
        ResolveApprovalBody,
    )
    from app.sla_engine import create_approval_request

    company = await ensure_default_company(session)

    # 1. Setup properties: KHotels Entebbe & Kampala Serena Hotel
    prop_khotels = PropertyORM(
        id="prop_khotels_e2e_test",
        company_id=company.id,
        name="KHotels Entebbe",
        slug="khotels-entebbe",
        timezone="Africa/Kampala",
        currency="USD",
    )
    prop_serena = PropertyORM(
        id="prop_serena_e2e_test",
        company_id=company.id,
        name="Kampala Serena Hotel",
        slug="kampala-serena",
        timezone="Africa/Kampala",
        currency="USD",
    )
    session.add_all([prop_khotels, prop_serena])
    await session.commit()

    # 2. Setup Authority Rules for Serena
    rule_serena_ai = AuthorityRuleORM(
        id="rule_serena_e2e_ai",
        property_id=prop_serena.id,
        tier=0,
        tier_name="AI Concierge",
        action_type="discount_pct",
        max_percentage=5.0,
        max_usd_value=50.0,
        requires_approval=False,
    )
    rule_serena_mgr = AuthorityRuleORM(
        id="rule_serena_e2e_mgr",
        property_id=prop_serena.id,
        tier=1,
        tier_name="Reservations Director",
        action_type="discount_pct",
        max_percentage=15.0,
        max_usd_value=500.0,
        requires_approval=True,
        approver_role="Reservations Director",
        approver_name="Robert Kiggundu",
        approver_email="rkiggundu@serenahotels.com",
        approver_phone="+256701289345",
    )
    session.add_all([rule_serena_ai, rule_serena_mgr])
    await session.commit()

    @asynccontextmanager
    async def mock_session_scope():
        yield session

    with patch("app.fast_api_app.session_scope", mock_session_scope):
        # 3. Test 1: David Mukasa asks for room suggestion at KHotels ("what room would you suggest for me today?")
        t_sug = await hotel_stay_chat_endpoint(
            HotelChatRequest(
                property_id=prop_khotels.id,
                guest_name="David Mukasa",
                message="what room would you suggest for me today?",
            )
        )
        assert t_sug["requires_approval"] is False
        assert t_sug.get("reply_source") != "authority_escalation"
        assert any(w in t_sug["reply"].lower() for w in ("room", "suite", "rate", "deluxe", "category", "welcome", "assist"))

        # Verify no approval created in DB for David Mukasa
        stmt_d = select(ApprovalRequestORM).where(ApprovalRequestORM.guest_name == "David Mukasa")
        res_d = await session.execute(stmt_d)
        assert res_d.scalars().first() is None

        # 4. Test 2: Anun Abraham asks for 3 nights with 10% discount at Serena with contact
        t_disc = await hotel_stay_chat_endpoint(
            HotelChatRequest(
                property_id=prop_serena.id,
                guest_name="Anun Abraham",
                guest_phone="0701289345",
                message="I would like 3 nights with a 10% discount, my contact is 0701289345",
            )
        )
        assert t_disc["requires_approval"] is True
        assert t_disc.get("reply_source") == "authority_escalation"
        assert "Robert Kiggundu" in t_disc["reply"] or "Reservations Director" in t_disc["reply"]
        assert "15" in t_disc["reply"]
        case_id = t_disc["case_id"]

        # Verify approval created in DB for Serena
        stmt_s = select(ApprovalRequestORM).where(ApprovalRequestORM.property_id == prop_serena.id)
        res_s = await session.execute(stmt_s)
        serena_appr = res_s.scalars().first()
        assert serena_appr is not None
        assert serena_appr.guest_name == "Anun Abraham"
        assert serena_appr.status == "pending"

        # 5. Test 3: Multi-turn continuity - Anun checks back while approval is pending
        t_followup = await hotel_stay_chat_endpoint(
            HotelChatRequest(
                property_id=prop_serena.id,
                guest_name="Anun Abraham",
                case_id=case_id,
                message="Any update on my booking?",
                history=[
                    {"role": "user", "content": "I would like 3 nights with a 10% discount, my contact is 0701289345"},
                    {"role": "assistant", "content": t_disc["reply"]},
                ],
            )
        )
        assert t_followup.get("reply_source") == "authority_escalation_active"
        assert any(w in t_followup["reply"].lower() for w in ("remaining", "sla", "review", "minutes"))

        # Verify no duplicate approval was created
        res_s2 = await session.execute(stmt_s)
        all_serena_apprs = res_s2.scalars().all()
        assert len(all_serena_apprs) == 1

        # 6. Test 4: Fleet Switcher / Multi-property list (property_id="all")
        # Also create one approval for KHotels
        kh_appr = await create_approval_request(
            session=session,
            property_id=prop_khotels.id,
            case_id="stay_kh_group_test",
            case_kind="hotel_stay",
            request_type="group_booking",
            guest_name="Delegation Leader",
            requested_terms="10 rooms for 3 nights with 15% discount",
            value_at_risk_usd=1200.0,
            target_tier=2,
            ai_recommendation="High value group booking",
        )

        all_apprs = await list_approvals_endpoint(property_id="all")
        prop_ids_in_list = {a["property_id"] for a in all_apprs}
        assert prop_khotels.id in prop_ids_in_list
        assert prop_serena.id in prop_ids_in_list

        serena_item = next(a for a in all_apprs if a["id"] == serena_appr.id)
        assert serena_item["property_name"] == "Kampala Serena Hotel"
        assert serena_item["guest_phone"] == "0701289345"
        assert "256701289345" in serena_item["whatsapp_url"]

        # 7. Test 5: Resolve approval for Anun Abraham
        resolve_res = await resolve_approval_endpoint(
            serena_appr.id,
            ResolveApprovalBody(
                outcome="approved",
                resolved_by="Robert Kiggundu (Reservations Director)",
                notes="Authorized 10% special corporate discount",
            ),
        )
        assert resolve_res["status"] == "success"
        assert resolve_res["outcome"] == "approved"
        assert "256701289345" in resolve_res["whatsapp_url"]
        assert "pay_deposit=true" in resolve_res["deposit_payment_link"]

        # 8. Test 6A: Anun Abraham returns to chat after approval (Proceeding)
        t_approved = await hotel_stay_chat_endpoint(
            HotelChatRequest(
                property_id=prop_serena.id,
                guest_name="Anun Abraham",
                case_id=case_id,
                message="Hello, can I proceed with my reservation?",
            )
        )
        assert t_approved.get("reply_source") == "authority_terms_approved"
        assert any(w in t_approved["reply"].lower() for w in ("approved", "authorized", "confirmed"))
        assert "deposit" in t_approved["reply"].lower()
        assert "pay_deposit=true" in t_approved["reply"]

        # 9. Test 6B: Anun Abraham asks a routine question on his approved case (Breakfast / Dining)
        t_routine = await hotel_stay_chat_endpoint(
            HotelChatRequest(
                property_id=prop_serena.id,
                guest_name="Anun Abraham",
                case_id=case_id,
                message="What time is breakfast served at the hotel restaurant?",
            )
        )
        assert t_routine.get("reply_source") == "grounded_answer_with_approved_terms"
        assert any(w in t_routine["reply"].lower() for w in ("dining", "breakfast", "chef", "gourmet", "restaurant"))
        assert "pay_deposit=true" in t_routine["reply"]
        assert "Reminder: Your authorized terms" in t_routine["reply"]

        # 10. Test 6C: Concession Stacking - Anun asks for MORE concessions beyond the 10% discount
        # (Presidential Suite upgrade + airport shuttle for 5 people)
        t_stacked = await hotel_stay_chat_endpoint(
            HotelChatRequest(
                property_id=prop_serena.id,
                guest_name="Anun Abraham",
                case_id=case_id,
                message="Actually, can we also get a complimentary Presidential Suite upgrade and airport shuttle for 5 people?",
            )
        )
        assert t_stacked.get("reply_source") == "authority_escalation_stacked"
        assert t_stacked["requires_approval"] is True
        assert "15-minute" in t_stacked["reply"] or "15" in t_stacked["reply"]
        assert "stacked" in t_stacked["reply"].lower() or "additional" in t_stacked["reply"].lower()

        # Verify a new stacked approval request was created in DB targeting Tier 2 (GM)
        stmt_stacked = (
            select(ApprovalRequestORM)
            .where(
                ApprovalRequestORM.property_id == prop_serena.id,
                ApprovalRequestORM.case_id == case_id,
            )
            .order_by(ApprovalRequestORM.created_at.desc())
        )
        res_stacked = await session.execute(stmt_stacked)
        all_apprs_for_case = res_stacked.scalars().all()
        assert len(all_apprs_for_case) == 2
        latest_stacked_appr = all_apprs_for_case[0]
        assert latest_stacked_appr.current_tier >= 1
        assert "Stacked with prior approval" in latest_stacked_appr.requested_terms


@pytest.mark.asyncio
async def test_dynamic_per_hotel_sla_timer_controls(session: AsyncSession):
    """Test that SLA timer settings can be dynamically controlled for each hotel respectively."""
    from contextlib import asynccontextmanager
    from unittest.mock import patch
    from unittest.mock import patch
    from app.db import ensure_default_company
    from app.hotel_models import PropertyORM, AuthorityRuleORM
    from app.fast_api_app import (
        HotelChatRequest,
        hotel_stay_chat_endpoint,
        get_property_sla_policies_endpoint,
        update_property_sla_policy_endpoint,
        update_hotel_property_settings_endpoint,
        HotelSlaPolicyUpdateBody,
        HotelPropertySettingsUpdateBody,
    )

    company = await ensure_default_company(session)

    # 1. Hotel A: KHotels Entebbe (Fast 8-minute SLA default)
    prop_kh = PropertyORM(
        id="prop_timer_test_kh",
        company_id=company.id,
        name="KHotels Entebbe",
        slug="khotels-timer-test",
        timezone="Africa/Kampala",
        currency="USD",
    )
    # 2. Hotel B: Kampala Serena Hotel (Luxury 25-minute SLA default)
    prop_ser = PropertyORM(
        id="prop_timer_test_serena",
        company_id=company.id,
        name="Kampala Serena Hotel",
        slug="serena-timer-test",
        timezone="Africa/Kampala",
        currency="USD",
    )
    session.add_all([prop_kh, prop_ser])
    await session.commit()

    # Add authority rules so discount requests escalate
    rule_kh = AuthorityRuleORM(
        id="rule_kh_timer_res",
        property_id=prop_kh.id,
        tier=1,
        tier_name="Reservations Manager",
        action_type="discount_pct",
        max_percentage=15.0,
        max_usd_value=500.0,
        requires_approval=True,
        approver_role="Reservations Manager",
        approver_name="Joram Alvin Senyonga",
    )
    rule_ser = AuthorityRuleORM(
        id="rule_ser_timer_res",
        property_id=prop_ser.id,
        tier=1,
        tier_name="Reservations Director",
        action_type="discount_pct",
        max_percentage=15.0,
        max_usd_value=500.0,
        requires_approval=True,
        approver_role="Reservations Director",
        approver_name="Robert Kiggundu",
    )
    session.add_all([rule_kh, rule_ser])
    await session.commit()

    @asynccontextmanager
    async def mock_session_scope():
        yield session

    with patch("app.fast_api_app.session_scope", mock_session_scope):
        # Set KHotels default SLA to 8 minutes via per-hotel settings
        upd_kh = await update_hotel_property_settings_endpoint(
            prop_kh.id,
            HotelPropertySettingsUpdateBody(default_sla_minutes=8),
        )
        assert upd_kh["status"] == "updated"
        assert upd_kh["settings"]["default_sla_minutes"] == 8

        # Set specific 5-minute SLA timer for discount_negotiation at KHotels
        upd_pol_kh = await update_property_sla_policy_endpoint(
            prop_kh.id,
            HotelSlaPolicyUpdateBody(
                intent="discount_negotiation",
                target_response_minutes=5,
                remind_at_pct=50.0,
            ),
        )
        assert upd_pol_kh["status"] == "success"
        assert upd_pol_kh["target_response_minutes"] == 5

        # Set Serena default SLA to 25 minutes
        upd_ser = await update_hotel_property_settings_endpoint(
            prop_ser.id,
            HotelPropertySettingsUpdateBody(default_sla_minutes=25),
        )
        assert upd_ser["status"] == "updated"
        assert upd_ser["settings"]["default_sla_minutes"] == 25

        # Verify SLA policies listing endpoint
        pols_kh = await get_property_sla_policies_endpoint(prop_kh.id)
        assert pols_kh["default_sla_minutes"] == 8
        disc_pol = next(p for p in pols_kh["policies"] if p["intent"] == "discount_negotiation")
        assert disc_pol["target_response_minutes"] == 5

        # Test Chat Turn at KHotels: Announces 5 minutes
        chat_kh = await hotel_stay_chat_endpoint(
            HotelChatRequest(
                property_id=prop_kh.id,
                guest_name="Fast Guest",
                message="Can I get a 10% discount?",
            )
        )
        assert chat_kh["requires_approval"] is True
        assert "5 minutes" in chat_kh["reply"] or "under 5 minutes" in chat_kh["reply"]

        # Test Chat Turn at Serena: Announces 25 minutes
        chat_ser = await hotel_stay_chat_endpoint(
            HotelChatRequest(
                property_id=prop_ser.id,
                guest_name="Luxury Guest",
                message="Can I get a 10% discount?",
            )
        )
        assert chat_ser["requires_approval"] is True
        assert "25 minutes" in chat_ser["reply"] or "under 25 minutes" in chat_ser["reply"]


@pytest.mark.asyncio
async def test_sage2_admin_and_property_settings_management(session: AsyncSession):
    """Verify Sage2 API key management via admin integrations & property settings with masking and adapter fallback."""
    from contextlib import asynccontextmanager
    from unittest.mock import patch
    from app.adapters.decision_classifier import (
        Sage2DecisionAdapter,
        TriageDecision,
        get_decision_classifier,
    )
    from app.auth import Principal
    from app.db import ensure_default_company
    from app.fast_api_app import (
        HotelPropertySettingsUpdateBody,
        IntegrationsUpdateRequest,
        get_admin_integrations,
        get_hotel_property_settings_endpoint,
        update_admin_integrations,
        update_hotel_property_settings_endpoint,
    )
    from app.hotel_models import PropertyORM

    company = await ensure_default_company(session)
    prop = PropertyORM(
        id="prop_sage2_test",
        slug="sage2-test-hotel",
        company_id=company.id,
        name="Sage2 Test Luxury Hotel",
        kind="hotel",
    )
    session.add(prop)
    await session.commit()

    @asynccontextmanager
    async def mock_session_scope():
        yield session

    admin_principal = Principal(
        uid="admin_01",
        email="admin@hotel.com",
        is_staff=True,
    )

    # 1. Admin Integrations GET: Sage2 classifier present
    integrations = await get_admin_integrations(principal=admin_principal)
    assert "sage2_classifier" in integrations
    assert "Levanto" in integrations["sage2_classifier"]["provider"]

    # 2. Admin Integrations POST: update SAGE2_API_KEY
    test_key = "sage2_live_secret_key_abcdef123456"
    upd_res = await update_admin_integrations(
        body=IntegrationsUpdateRequest(sage2_api_key=test_key),
        principal=admin_principal,
    )
    assert upd_res["success"] is True
    assert "SAGE2_API_KEY" in upd_res["updated_keys"]

    # 3. Admin Integrations GET: verify masked secret and ready status
    integrations_after = await get_admin_integrations(principal=admin_principal)
    assert integrations_after["sage2_classifier"]["configured"] is True
    assert integrations_after["sage2_classifier"]["status"] == "ready"
    assert "••••••••" in integrations_after["sage2_classifier"]["key"]

    with patch("app.fast_api_app.session_scope", mock_session_scope):
        # 4. Property Settings GET: shows cascaded masked Sage2 key
        prop_settings = await get_hotel_property_settings_endpoint(prop.id)
        assert "sage2_api_key_masked" in prop_settings
        assert prop_settings["sage2_configured"] is True

        # 5. Property Settings PUT: override Sage2 key for this property
        prop_override_key = "sage2_prop_custom_override_99998888"
        upd_prop = await update_hotel_property_settings_endpoint(
            prop.id,
            HotelPropertySettingsUpdateBody(sage2_api_key=prop_override_key),
        )
        assert upd_prop["status"] == "updated"

    # 6. Adapter instantiation & fallback verification
    adapter = Sage2DecisionAdapter(api_key="sage2_test_key")
    # Verify classify gracefully catches network/auth error and falls back to deterministic/mock
    decision = await adapter.classify(
        message="Can I book the executive suite?",
        context={"hotel": "Sage2 Test Hotel"},
    )
    assert isinstance(decision, TriageDecision)
    assert decision.intent in ("room_booking", "room_upgrade", "general_faq")








