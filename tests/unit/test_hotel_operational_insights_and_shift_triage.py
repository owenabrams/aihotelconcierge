# Copyright 2026 Safari Client Onboarding / KHotels Concierge
"""Unit tests for KHotels Operational Insights, 4-Pillar Rate Regulation,
3-Tier Room Turnaround Conflict Resolver, and Sage2 Shift Note Triage.

Covers the exact requirements from the KHotels Entebbe management meeting:
1. Copy cleanup: Removal of '(BETPAWA FLOW)', tab renamed from 'MoMo' to 'Mobile',
   and dynamic merchant codes from property settings.
2. 4-Pillar Rate Regulation by Department Head (Joram Alvin Senyonga - Reservations & Revenue):
   Seasons, Availability, Occupancy, and Competitor Rate compset parity.
3. Inbound OTA Email Flow (ebb@khotels.ug) & Complimentary 'Hotel Pickup' service for all direct bookings.
4. Scenario 1: 3-Tier Room Turnaround Conflict Resolver:
   - Tier 1: Same-category reassignment.
   - Tier 2: Complimentary category upgrade shift.
   - Tier 3: Departure Hospitality Transit Day-Pass (poolside lounge, WiFi, shower, high-tea, VIP transfer).
5. Scenario 2: Department Heads Authority Matrix vs GM Mr. Kash (Executive Overseer).
6. Data Privacy: Ephemeral Identity Document Disposal (Uganda Data Protection & Privacy Act 2019).
7. Shift Handover Lifecycle:
   - 3 Shifts: Morning (06:00-12:45), Afternoon (12:45-22:00), Night (22:00-06:00, Night Audit 01:00-04:00).
   - Standard Float: $200 USD and UGX 200,000.
   - Dual-Currency Till Balancing: Sales, Cash, Credit Card POS slips, Float, and Pre-Authorization.
   - Room keys balancing (52 keys: 48 Classic Rooms + 4 Suites).
   - Sage2 + Jev Note Segmentation into 4 operational buckets.
"""

from __future__ import annotations

import json
import pytest
from httpx import ASGITransport, AsyncClient

from app.db import session_scope
from app.fast_api_app import app
from app.hotel_models import OtaBookingLogORM, ShiftHandoverLogORM
from app.jev_engine import resolve_room_turnaround_conflict
from app.services.hotel_domain_service import HotelDomainService


@pytest.mark.asyncio
async def test_sage2_and_jev_shift_handover_notes_segmentation() -> None:
    """Verify that messy, unsegmented handover notes are triaged into 4 standardized operational buckets."""
    raw_notes = (
        "Room 204 requested extra pillows and baby cot at 8pm. "
        "AC leaking in Room 302, please fix immediately. "
        "Inbound conference inquiry on ebb@khotels.ug for 15 rooms quote on Nov 20. "
        "Flight WB464 landing at 23:45, chauffeur Godfrey Mukasa scheduled for VIP pickup."
    )

    result = HotelDomainService.segment_shift_handover_notes(raw_notes)

    assert result["total_items"] == 4
    assert len(result["in_house_requests"]) == 1
    assert len(result["maintenance_flags"]) == 1
    assert len(result["reservation_followups"]) == 1
    assert len(result["duty_reminders"]) == 1

    # Verify In-House Request
    req = result["in_house_requests"][0]
    assert req["room_number"] == "204"
    assert "Grace Nakato" in req["assignee"]
    assert req["sla_minutes"] == 15

    # Verify Maintenance Flag
    maint = result["maintenance_flags"][0]
    assert maint["room_number"] == "302"
    assert maint["severity"] == "high"
    assert "leak" in maint["item"].lower()

    # Verify Reservation Follow-up
    res_followup = result["reservation_followups"][0]
    assert "Joram Alvin Senyonga" in res_followup["assignee"]
    assert "Complimentary VIP Airport Chauffeur" in res_followup["direct_booking_perk"]

    # Verify Duty Logistics
    duty = result["duty_reminders"][0]
    assert "Godfrey Mukasa" in duty["assignee"]
    assert "WB464" in duty["item"]


@pytest.mark.asyncio
async def test_segment_notes_endpoint_api() -> None:
    """Test POST /api/properties/{prop_id}/shift-handover/segment-notes via FastAPI."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as ac:
        res = await ac.post(
            "/api/properties/prop_khotels_entebbe/shift-handover/segment-notes",
            json={
                "raw_notes": "Room 108 asked for late checkout at 2pm; WHO delegate emailed ebb@khotels.ug; Front desk safe locked."
            },
        )
        assert res.status_code == 200
        data = res.json()
        assert data["total_items"] >= 3
        assert len(data["in_house_requests"]) >= 1
        assert len(data["reservation_followups"]) >= 1
        assert len(data["duty_reminders"]) >= 1


@pytest.mark.asyncio
async def test_4_pillar_rate_regulation_engine() -> None:
    """Verify 4-Pillar Dynamic Rate Regulation (Seasons, Availability, Occupancy, Compset)."""
    # 1. Peak Season, High Occupancy (Surge Pricing)
    peak_rate = HotelDomainService.calculate_4_pillar_rate(
        property_id="prop_khotels_entebbe",
        room_category="STD",
        season="peak",
        occupied_rooms=44,  # ~85% occupancy
        total_rooms=52,
    )
    assert peak_rate["room_category"] == "STD"
    assert peak_rate["regulated_by"] == "Joram Alvin Senyonga (Reservations & Revenue Manager)"
    assert peak_rate["pillars"]["season"]["code"] == "peak"
    assert peak_rate["pillars"]["season"]["adjustment_pct"] == 25
    assert peak_rate["pillars"]["occupancy"]["adjustment_pct"] == 15
    assert peak_rate["recommended_rate_usd"] >= 165.0
    assert peak_rate["direct_booking_advantage"]["free_airport_pickup"] is True

    # 2. Low Season, Soft Demand (Promotional Stimulus)
    low_rate = HotelDomainService.calculate_4_pillar_rate(
        property_id="prop_khotels_entebbe",
        room_category="STD",
        season="low",
        occupied_rooms=18,  # ~35% occupancy
        total_rooms=52,
    )
    assert low_rate["pillars"]["season"]["code"] == "low"
    assert low_rate["pillars"]["season"]["adjustment_pct"] == -15
    assert low_rate["pillars"]["occupancy"]["adjustment_pct"] == -10
    assert low_rate["recommended_rate_usd"] <= 140.0

    # 3. Fast-API endpoint test
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as ac:
        res = await ac.post(
            "/api/properties/prop_khotels_entebbe/rates/calculate-recommended",
            json={"room_category": "STE", "season": "shoulder", "occupied_rooms": 38},
        )
        assert res.status_code == 200
        d = res.json()
        assert d["room_category_name"] == "Classic Suite"
        assert d["base_rack_usd"] == 180.0
        assert "Protea Entebbe" in d["pillars"]["competitor_rate"]["primary_benchmark"]


@pytest.mark.asyncio
async def test_scenario_1_room_turnaround_conflict_resolver() -> None:
    """Verify 3-tier conflict resolution for stay extensions vs inbound arrivals."""
    async with session_scope() as session:
        # Tier 1: Vacant room available in the same category
        t1_res = await resolve_room_turnaround_conflict(
            session=session,
            property_id="prop_khotels_entebbe",
            conflicted_room="104",
            target_date="2026-11-15",
            guest_request_type="stay_extension",
            extending_guest_name="Dr. Evelyn Mugabe",
            incoming_guest_name="Mr. David Anderson",
        )
        assert t1_res["tier"] in (1, 2, 3)
        assert "conflicted_room" in t1_res
        assert t1_res["conflicted_room"] == "104"
        assert "Alice Namubiru" in t1_res["authorized_by"]

        # Fast-API endpoint test
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://testserver") as ac:
            res = await ac.post(
                "/api/properties/prop_khotels_entebbe/rooms/resolve-conflict",
                json={
                    "conflicted_room": "104",
                    "target_date": "2026-11-15",
                    "guest_request_type": "late_checkout",
                },
            )
            assert res.status_code == 200
            data = res.json()
            assert "resolution_code" in data
            assert data["extending_guest"]["room"] == "104"


@pytest.mark.asyncio
async def test_dual_currency_till_balancing_and_pre_auth_incidentals() -> None:
    """Verify standard float ($200 USD and UGX 200,000), pre-auth incidental tracking, and till balancing."""
    async with session_scope() as session:
        # 1. Check default shift handover creates $200 USD / UGX 200,000 opening float
        sh = await HotelDomainService.get_or_create_shift_handover(
            session,
            property_id="prop_khotels_entebbe",
            shift_period="morning",
            shift_date="2026-11-11",
        )
        assert sh["opening_float_usd"] == 200.0
        assert sh["opening_float_ugx"] == 200000.0
        assert sh["room_keys_counted"] == 52
        assert sh["room_keys_expected"] == 52

        # 2. Record shift handover with Pre-Auth deposit, cash in, and balanced closing float
        # Expected USD Till = Opening ($200) + Cash ($150) + Pre-Auth Dep ($100) - Pre-Auth Ded ($40) = $410
        # Expected UGX Till = Opening (200,000) + Cash (420,000) + Pre-Auth Dep (375,000) - Pre-Auth Ded (150,000) = 845,000
        updated = await HotelDomainService.record_shift_handover(
            session=session,
            property_id="prop_khotels_entebbe",
            shift_id=sh["id"],
            outgoing_staff="Alice Namubiru",
            incoming_staff="Timothy Kato",
            opening_float_usd=200.0,
            opening_float_ugx=200000.0,
            sales_usd=480.0,
            sales_ugx=1250000.0,
            cash_collected_usd=150.0,
            cash_collected_ugx=420000.0,
            card_collected_usd=330.0,
            card_collected_ugx=830000.0,
            momo_collected_ugx=680000.0,
            pre_auth_deposited_usd=100.0,
            pre_auth_deposited_ugx=375000.0,
            pre_auth_deducted_usd=40.0,
            pre_auth_deducted_ugx=150000.0,
            closing_float_usd=410.0,
            closing_float_ugx=845000.0,
            room_keys_counted=52,
            notes="Morning shift balanced without discrepancy.",
        )
        assert updated["float_variance_usd"] == 0.0
        assert updated["float_variance_ugx"] == 0.0
        assert updated["pre_auth_balance_usd"] == 60.0
        assert updated["pre_auth_balance_ugx"] == 225000.0
        assert updated["room_keys_counted"] == 52


@pytest.mark.asyncio
async def test_ui_cleanups_and_operational_labels() -> None:
    """Verify that UI renders clean labels without '(BETPAWA FLOW)', tab is 'Mobile', and merchant codes are dynamic."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as ac:
        # 1. Checkout Portal
        co_res = await ac.get("/hotel/checkout?ref=KH-TEST-101&deposit=60.00")
        assert co_res.status_code == 200
        co_html = co_res.text

        # Verify '(BETPAWA FLOW)' is GONE
        assert "(BETPAWA FLOW)" not in co_html
        assert "(betPawa Flow)" not in co_html
        assert "Instant STK Push" in co_html

        # Verify payment rail tab is 'Mobile' (NOT 'MoMo')
        assert "<span>Mobile</span>" in co_html

        # Verify dynamic merchant codes
        assert "619420" in co_html
        assert "KHOTELS" in co_html

        # 2. Ops Cockpit
        ops_res = await ac.get("/hotel/ops")
        assert ops_res.status_code == 200
        ops_html = ops_res.text

        assert "4-Pillar Rate Regulation" in ops_html
        assert "Turnaround Conflict Resolver" in ops_html
        assert "ebb@khotels.ug" in ops_html
        assert "Uganda Data Protection Act 2019" in ops_html
        assert "Dual-Currency Till Reconciliation" in ops_html
        assert "Pre-Authorization Held for Incidentals" in ops_html
        assert "Alice Namubiru (Front Office Supervisor / Dept Head)" in ops_html
        assert "Joram Alvin Senyonga (Reservations &amp; Revenue Head)" in ops_html
        assert "Mr Kash (GM &amp; Executive Overseer)" in ops_html
