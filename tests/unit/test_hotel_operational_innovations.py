"""Unit tests for Real-World Hotel Operational Innovations (KHotels Entebbe):
1. Live Flight Radar (EBB Runway 17/35) & Automated Chauffeur Godfrey Dispatch.
2. Housekeeping Room Turnaround Lifecycle (52 units, state machine & priority rush).
3. Dual-Folio Routing (Master Corporate Account vs Personal Guest Incidentals).
4. Dual-Currency Engine (USD vs UGX) & Local Mobile Money Settlement (MTN MoMo & Airtel).
5. Group / MICE Bulk Rooming List Ingestion & SSOT allocation.
6. Shift Handover Digital Log, Float Reconciliation & Night-Audit Lock.
"""

import pytest
from httpx import ASGITransport, AsyncClient

from app.db import create_all_tables, session_scope
from app.fast_api_app import app
from app.hotel_seed import ensure_hotel_seed_data
from app.settings import get_settings


@pytest.fixture(autouse=True)
async def setup_test_db():
    await create_all_tables()
    settings = get_settings()
    async with session_scope() as session:
        await ensure_hotel_seed_data(session, settings.DEFAULT_COMPANY_ID)
        from app.services.hotel_domain_service import get_or_create_operational_policy, HotelDomainService
        policy = await get_or_create_operational_policy(session, "prop_khotels_entebbe")
        policy.usd_to_ugx_rate = 3750.0
        policy.momo_merchant_code = "619420"
        policy.airtel_merchant_code = "829103"
        cfg = await HotelDomainService.get_or_create_property_config(session, "prop_khotels_entebbe")
        cfg.payment_gateway_vendor = "Pesapal Uganda"
        cfg.payment_gateway_link = "https://payments.pesapal.com/khotels"
        cfg.payment_gateway_merchant_id = "KHOTELS_EBB_01"
        await session.commit()


@pytest.mark.asyncio
async def test_flight_radar_and_chauffeur_godfrey_dispatch():
    """Verify live EBB flight radar, chauffeur dispatch to terminal, and linked priority room rush clean."""
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as ac:
        # 1. List flights
        res = await ac.get("/api/properties/prop_khotels_entebbe/flights")
        assert res.status_code == 200
        flights = res.json()
        assert len(flights) >= 4
        flight_nums = [f["flight_number"] for f in flights]
        assert "QR1383" in flight_nums
        assert "EK729" in flight_nums

        # 2. Dispatch Chauffeur Godfrey for QR1383
        target_flight = next(f for f in flights if f["flight_number"] == "QR1383")
        disp_res = await ac.post(
            f"/api/properties/prop_khotels_entebbe/flights/{target_flight['id']}/dispatch",
            json={
                "chauffeur_name": "Godfrey (On-Duty Chauffeur)",
                "chauffeur_phone": "+256 702 112233",
                "notes": "Flight touched down on Runway 17. Godfrey staged at Terminal 1 Arrivals with guest placard.",
            },
        )
        assert disp_res.status_code == 200
        disp_data = disp_res.json()
        assert disp_data["status"] == "chauffeur_dispatched"
        assert disp_data["assigned_chauffeur_name"] == "Godfrey (On-Duty Chauffeur)"
        assert "104" in str(disp_data.get("rush_room_notified"))

        # 3. Verify Room 104 is flagged for priority rush
        hk_res = await ac.get("/api/properties/prop_khotels_entebbe/housekeeping")
        assert hk_res.status_code == 200
        hk_units = hk_res.json()
        room_104 = next(u for u in hk_units if u["room_number"] == "104")
        assert room_104["is_priority_rush"] is True


@pytest.mark.asyncio
async def test_housekeeping_room_turnaround_lifecycle():
    """Verify 52-unit housekeeping state machine transitions and supervisor inspection."""
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as ac:
        # 1. Fetch 52 units
        res = await ac.get("/api/properties/prop_khotels_entebbe/housekeeping")
        assert res.status_code == 200
        units = res.json()
        assert len(units) >= 52

        # 2. Advance Room 204 from cleaning_in_progress to supervisor_inspected
        patch_res = await ac.patch(
            "/api/properties/prop_khotels_entebbe/housekeeping/204",
            json={
                "status": "supervisor_inspected",
                "attendant_name": "Grace Nakato",
                "inspector_name": "Alice Namubiru (Front Office Supervisor)",
                "notes": "Full linen refresh and eucalyptus aroma spray applied.",
            },
        )
        assert patch_res.status_code == 200
        p_data = patch_res.json()
        assert p_data["status"] == "supervisor_inspected"
        assert p_data["inspected_by_name"] == "Alice Namubiru (Front Office Supervisor)"
        assert p_data["last_cleaned_at"] is not None

        # 3. Further advance to ready_for_checkin, also editing Floor, Room Category, and Bed Configuration
        ready_res = await ac.patch(
            "/api/properties/prop_khotels_entebbe/housekeeping/204",
            json={
                "status": "ready_for_checkin",
                "floor": 2,
                "room_category": "Deluxe Double Lake View",
                "bed_configuration": "2 Queen Beds",
                "amenities_summary": "Lake Balcony, High-Speed WiFi, Mini-Bar",
            },
        )
        assert ready_res.status_code == 200
        r_data = ready_res.json()
        assert r_data["status"] == "ready_for_checkin"
        assert r_data["floor"] == 2
        assert r_data["room_category"] == "Deluxe Double Lake View"
        assert r_data["bed_configuration"] == "2 Queen Beds"
        assert r_data["amenities_summary"] == "Lake Balcony, High-Speed WiFi, Mini-Bar"

        # 4. Verify Suite 1 floor derivation and custom editing
        suite_res = await ac.patch(
            "/api/properties/prop_khotels_entebbe/housekeeping/Suite%201",
            json={
                "floor": 5,
                "room_category": "Presidential Lake Victoria Suite",
                "bed_configuration": "1 Presidential King & Salon",
                "amenities_summary": "Panoramic Lake Terrace, Jacuzzi, Nespresso",
            },
        )
        assert suite_res.status_code == 200
        s_data = suite_res.json()
        assert s_data["floor"] == 5
        assert s_data["room_category"] == "Presidential Lake Victoria Suite"
        assert s_data["bed_configuration"] == "1 Presidential King & Salon"


@pytest.mark.asyncio
async def test_dual_folio_routing_and_charge_allocation():
    """Verify Master Folio (Company Invoicing) vs Personal Folio (Guest Incidentals) isolation."""
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as ac:
        # 1. Get Split Folios for USAID Conference delegation
        res = await ac.get("/api/properties/prop_khotels_entebbe/folios/stay_usaid_conf_2026")
        assert res.status_code == 200
        folio_data = res.json()
        assert folio_data["exchange_rate"] == 3750.0

        master = folio_data["master_folio"]
        personal = folio_data["personal_folio"]

        assert master["total_usd"] >= 6440.0
        assert master["total_ugx"] >= 24150000.0
        assert len(master["charges"]) >= 2

        assert personal["total_usd"] >= 91.0
        assert len(personal["charges"]) >= 3

        # 2. Post a new charge to Personal Folio
        charge_res = await ac.post(
            "/api/properties/prop_khotels_entebbe/folios/stay_usaid_conf_2026/charge",
            json={
                "guest_name": "Dr. Evelyn Mugabe",
                "room_number": "104",
                "folio_type": "personal",
                "department": "spa",
                "description": "Foot Reflexology Massage (Post-Flight)",
                "amount_usd": 30.0,
                "authorized_by": "Spa Reception",
            },
        )
        assert charge_res.status_code == 200
        chg = charge_res.json()
        assert chg["amount_usd"] == 30.0
        assert chg["amount_ugx"] == 112500.0
        charge_id = chg["charge_id"]

        # 3. Settle charge via MTN MoMo
        settle_res = await ac.post(
            f"/api/properties/prop_khotels_entebbe/folios/charges/{charge_id}/settle",
            json={
                "payment_method": "paid_momo",
                "payment_reference": "MTN-MOMO-TX-9912",
            },
        )
        assert settle_res.status_code == 200
        assert settle_res.json()["payment_status"] == "paid_momo"


@pytest.mark.asyncio
async def test_dual_currency_and_mobile_money_settlement():
    """Verify live USD/UGX currency conversion and MTN MoMo payment push simulation."""
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as ac:
        # 1. Currency conversion endpoint
        res = await ac.get("/api/properties/prop_khotels_entebbe/currency/convert?amount_usd=200")
        assert res.status_code == 200
        data = res.json()
        assert data["amount_usd"] == 200.0
        assert data["amount_ugx"] == 750000.0
        assert "619420" in data["mtn_ussd_dial"]

        # 2. Mobile Money push prompt
        momo_res = await ac.post(
            "/api/properties/prop_khotels_entebbe/payments/momo/push",
            json={
                "phone": "+256 701 289345",
                "amount_ugx": 750000.0,
                "stay_ref": "stay_usaid_conf_2026",
                "provider": "mtn",
            },
        )
        assert momo_res.status_code == 200
        momo_data = momo_res.json()
        assert momo_data["status"] == "success"
        assert momo_data["amount_usd"] == 200.0
        assert momo_data["transaction_reference"].startswith("MTN-MOMO-")


@pytest.mark.asyncio
async def test_group_mice_bulk_rooming_list_ingestion():
    """Verify CSV/Excel ingestion of multi-delegate MICE blocks into SSOT stays and Master Folio."""
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as ac:
        csv_payload = (
            "Name,Category,CheckIn,CheckOut,VIP,Contact\n"
            "Dr. Peter Kasoma,Classic Standard Room,2026-11-12,2026-11-16,True,kasoma@who.int\n"
            "Sister Mary Nakato,Classic Standard Room,2026-11-12,2026-11-16,False,nakato@who.int\n"
            "Eng. John Semwanga,Deluxe Double Lake View,2026-11-12,2026-11-16,False,semwanga@who.int\n"
        )
        res = await ac.post(
            "/api/properties/prop_khotels_entebbe/bulk-rooming",
            json={
                "group_name": "WHO Africa Health Summit",
                "organization": "World Health Organization",
                "delegates_raw": csv_payload,
                "ingested_by": "Alice Namubiru (Front Desk)",
            },
        )
        assert res.status_code == 200
        data = res.json()
        assert data["total_delegates"] == 3
        assert data["rooms_allocated"] == 3
        assert data["master_folio_ref"].startswith("FOLIO-")
        assert len(data["delegates"]) == 3
        assert data["delegates"][0]["name"] == "Dr. Peter Kasoma"
        assert data["delegates"][0]["room_assigned"] is not None


@pytest.mark.asyncio
async def test_shift_handover_reconciliation_and_digital_signature():
    """Verify shift handover briefing, float reconciliation variance, and digital audit seal."""
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as ac:
        # 1. Fetch active afternoon shift handover
        res = await ac.get("/api/properties/prop_khotels_entebbe/shift-handover?shift_period=afternoon")
        assert res.status_code == 200
        sh_data = res.json()
        shift_id = sh_data["id"]
        assert sh_data["shift_period"] == "afternoon"

        # 2. Update float counts with balanced cash
        update_res = await ac.post(
            f"/api/properties/prop_khotels_entebbe/shift-handover/{shift_id}",
            json={
                "outgoing_staff": "Timothy Kato",
                "incoming_staff": "Night Auditor",
                "opening_float_usd": 500.0,
                "opening_float_ugx": 1875000.0,
                "cash_collected_usd": 150.0,
                "cash_collected_ugx": 562500.0,
                "momo_collected_ugx": 750000.0,
                "closing_float_usd": 650.0,
                "closing_float_ugx": 2437500.0,
                "notes": "All late airport arrivals briefed. Floating cash counted and verified with zero variance.",
            },
        )
        assert update_res.status_code == 200
        up_data = update_res.json()
        assert up_data["float_variance_usd"] == 0.0

        # 3. Formally sign and seal the handover
        sign_res = await ac.post(
            f"/api/properties/prop_khotels_entebbe/shift-handover/{shift_id}/sign",
            json={"signed_by_name": "Alice Namubiru (Front Office Supervisor)"},
        )
        assert sign_res.status_code == 200
        sign_data = sign_res.json()
        assert sign_data["is_signed"] is True
        assert sign_data["night_audit_status"] == "closed_verified"
        assert sign_data["signed_by"] == "Alice Namubiru (Front Office Supervisor)"


@pytest.mark.asyncio
async def test_guest_pwa_and_cockpit_operational_innovations_ui():
    """Verify Guest PWA Chauffeur & Folio/MoMo cards, and Cockpit Floating Dock EBB button."""
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as ac:
        # 1. Guest PWA contains live VIP chauffeur tracking and dual-folio MoMo settlement
        guest_res = await ac.get("/hotel/guest?property_id=prop_khotels_entebbe")
        assert guest_res.status_code == 200
        html = guest_res.text
        assert "guestChauffeurCard" in html
        assert "guestRoomReadinessCard" in html
        assert "Grace Nakato (Inspected" in html
        assert "Godfrey Mukasa (UBJ 241X)" in html
        assert "Toyota Alphard VIP" in html
        assert "guestFolioOverviewCard" in html
        assert "guestMomoPayModal" in html
        assert "MTN MoMo (*165*3#)" in html
        assert "Airtel Money (*185*9#)" in html

        # 2. Ops Cockpit contains Hidden Flight Radar inside Dossier Drawer and Dual-Folio Routing
        ops_res = await ac.get("/hotel/khotels_entebbe/ops")
        assert ops_res.status_code == 200
        ops_html = ops_res.text
        assert "dossierFlightRadarCard" in ops_html
        assert "loadDossierFolios" in ops_html
        assert "dossierMasterFolioTotalBadge" in ops_html
        assert "shiftHandoverModal" in ops_html
        assert "bulkRoomingModal" in ops_html
        assert "exchangeRateBtn" in ops_html

        # 3. Test Daily Exchange Rate Update Endpoint
        rate_res = await ac.patch(
            "/api/properties/prop_khotels_entebbe/exchange-rate",
            json={"usd_to_ugx_rate": 3800.0, "updated_by": "Alice Namubiru (Front Office)"},
        )
        assert rate_res.status_code == 200
        assert rate_res.json()["usd_to_ugx_rate"] == 3800.0

        # Reset rate back to default 3750.0
        reset_res = await ac.patch(
            "/api/properties/prop_khotels_entebbe/exchange-rate",
            json={"usd_to_ugx_rate": 3750.0, "updated_by": "Alice Namubiru (Front Office)"},
        )
        assert reset_res.status_code == 200
        assert reset_res.json()["usd_to_ugx_rate"] == 3750.0

        # 4. Test Cashier PIN Verification Endpoint
        pin_res = await ac.post(
            "/api/properties/prop_khotels_entebbe/staff/verify-pin",
            json={"staff_id": "staff_timothy_cashier", "pin_code": "2345"},
        )
        assert pin_res.status_code == 200
        assert pin_res.json()["verified"] is True


@pytest.mark.asyncio
async def test_payment_gateway_settings_and_expanded_services(setup_test_db):
    """Verify hotel settings payment gateway persistence and expanded multi-department service requests."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        # 1. Verify Payment Gateway Settings in Property Settings
        settings_res = await ac.get("/api/properties/prop_khotels_entebbe/settings")
        assert settings_res.status_code == 200
        data = settings_res.json()
        assert "payment_gateway_vendor" in data
        assert "payment_gateway_link" in data
        assert "bank_wire_details" in data
        assert data["payment_gateway_vendor"] == "Pesapal Uganda"

        # 2. Update Payment Gateway Settings
        update_res = await ac.put(
            "/api/properties/prop_khotels_entebbe/settings",
            json={
                "payment_gateway_vendor": "DPO Pay",
                "payment_gateway_link": "https://secure.dpopay.com/khotels",
                "payment_gateway_merchant_id": "DPO_KHOTELS_001",
                "bank_wire_details": "Bank: Stanbic Bank Uganda | Swift: SBICUGKX | Account: 9030018294819",
                "momo_merchant_code": "182940",
                "airtel_merchant_code": "948192",
            },
        )
        assert update_res.status_code == 200
        updated = update_res.json()["settings"]
        assert updated["payment_gateway_vendor"] == "DPO Pay"
        assert updated["payment_gateway_link"] == "https://secure.dpopay.com/khotels"
        assert updated["payment_gateway_merchant_id"] == "DPO_KHOTELS_001"

        # 3. Test Expanded Service Catalog Ingestion
        # Culinary: Fresh Whole Tilapia
        tilapia_res = await ac.post(
            "/api/properties/prop_khotels_entebbe/service-requests",
            json={
                "guest_name": "Amb. Jean-Luc Moreau",
                "room_number": "301 (Classic Lake Suite)",
                "catalog_key": "whole_tilapia",
            },
        )
        assert tilapia_res.status_code == 200
        assert tilapia_res.json()["assigned_staff_name"] == "Chef Emmanuel"

        # Spa / Wellness: Swedish Massage
        massage_res = await ac.post(
            "/api/properties/prop_khotels_entebbe/service-requests",
            json={
                "guest_name": "Dr. Florence Mugabe",
                "room_number": "204 (Classic Room)",
                "catalog_key": "swedish_massage",
            },
        )
        assert massage_res.status_code == 200
        assert massage_res.json()["assigned_staff_name"] == "Grace Nakato"

        # Concierge: Late Checkout Pass
        checkout_res = await ac.post(
            "/api/properties/prop_khotels_entebbe/service-requests",
            json={
                "guest_name": "Sarah Jenkins",
                "room_number": "104 (Classic Room)",
                "catalog_key": "late_checkout_pass",
            },
        )
        assert checkout_res.status_code == 200
        assert checkout_res.json()["assigned_staff_name"] == "Alice Namubiru"

        # 4. Verify Simplified UI Terms & Capacity Equation in Ops HTML
        ops_res = await ac.get("/hotel/khotels_entebbe/ops")
        assert ops_res.status_code == 200
        ops_html = ops_res.text
        assert "Guest Inquiries &amp; Rate Approvals" in ops_html
        assert "Capacity Equation:" in ops_html
        assert "52 Total Units" in ops_html
        assert "19 Direct Allotments" in ops_html
        assert "propModalGatewayVendorInput" in ops_html
        assert "propModalBankDetailsInput" in ops_html
        assert "propModalFlwPublicKeyInput" in ops_html
        assert "peerHandoverAlertBanner" in ops_html
        assert "changePinModal" in ops_html
        assert "auditTrailModal" in ops_html
        assert 'optgroup label="Culinary &amp; In-Room Dining' in ops_html


@pytest.mark.asyncio
async def test_staff_pin_update_and_audit_trail(setup_test_db):
    """Test staff confidential PIN updates, validation, and indelible audit trail."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        # 1. Reject invalid PIN (non-numeric / short)
        bad_res = await ac.post(
            "/api/properties/prop_khotels_entebbe/staff/staff_alice_fo/update-pin",
            json={
                "current_pin": "1234",
                "new_pin": "abc",
            },
        )
        assert bad_res.status_code == 400
        assert "between 4 and 8" in bad_res.json()["detail"]

        # 2. Reject incorrect current PIN
        wrong_res = await ac.post(
            "/api/properties/prop_khotels_entebbe/staff/staff_alice_fo/update-pin",
            json={
                "current_pin": "9999",
                "new_pin": "5678",
            },
        )
        assert wrong_res.status_code == 400
        assert "Current PIN is incorrect" in wrong_res.json()["detail"]

        # 3. Successful PIN update
        success_res = await ac.post(
            "/api/properties/prop_khotels_entebbe/staff/staff_alice_fo/update-pin",
            json={
                "current_pin": "1234",
                "new_pin": "5678",
            },
        )
        assert success_res.status_code == 200
        assert success_res.json()["staff_id"] == "staff_alice_fo"

        # 4. Verify new PIN works for verification
        verify_res = await ac.post(
            "/api/properties/prop_khotels_entebbe/staff/verify-pin",
            json={"staff_id": "staff_alice_fo", "pin": "5678"},
        )
        assert verify_res.status_code == 200
        assert verify_res.json()["verified"] is True

        # 5. Check Audit Trail contains the event
        audit_res = await ac.get("/api/properties/prop_khotels_entebbe/audit-trail")
        assert audit_res.status_code == 200
        logs = audit_res.json()
        assert len(logs) > 0
        pin_logs = [l for l in logs if l["event_category"] == "pin_update"]
        assert len(pin_logs) > 0
        assert pin_logs[0]["staff_name"] == "Alice Namubiru"
        assert "Staff PIN Updated" in pin_logs[0]["event_title"]


@pytest.mark.asyncio
async def test_peer_to_peer_remote_shift_handover_handshake(setup_test_db):
    """Test remote peer shift handover handshake avoiding shoulder surfing / PIN copying."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        # Reset Alice's PIN to 1234
        await ac.post(
            "/api/properties/prop_khotels_entebbe/staff/staff_alice_fo/update-pin",
            json={"new_pin": "1234", "override_by_admin": True, "admin_name": "Setup"},
        )

        # 1. Outgoing staff (Alice) initiates handover on her station
        init_res = await ac.post(
            "/api/properties/prop_khotels_entebbe/shift-handover/initiate",
            json={
                "outgoing_staff_id": "staff_alice_fo",
                "outgoing_pin": "1234",
                "incoming_staff_id": "staff_timothy_cashier",
                "shift_period": "afternoon",
                "opening_float_usd": 500.0,
                "opening_float_ugx": 1875000.0,
                "cash_collected_usd": 150.0,
                "cash_collected_ugx": 420000.0,
                "momo_collected_ugx": 750000.0,
                "closing_float_usd": 650.0,
                "closing_float_ugx": 2295000.0,
                "notes": "Flight QR1383 on final approach; VIP transfer dispatched.",
            },
        )
        assert init_res.status_code == 200
        init_data = init_res.json()
        handover_id = init_data["handover_id"]
        assert init_data["status"] == "pending_incoming_ack"
        assert init_data["float_variance_usd"] == 0.0

        # 2. Incoming staff (Timothy) checks his screen / device
        pending_res = await ac.get(
            "/api/properties/prop_khotels_entebbe/shift-handover/pending-for-staff/staff_timothy_cashier"
        )
        assert pending_res.status_code == 200
        pending_data = pending_res.json()
        assert pending_data["has_pending"] is True
        assert pending_data["handover"]["id"] == handover_id
        assert pending_data["handover"]["outgoing_staff_name"] == "Alice Namubiru"
        assert pending_data["handover"]["closing_float_usd"] == 650.0

        # 3. Timothy enters incorrect PIN -> fails
        wrong_ack = await ac.post(
            f"/api/properties/prop_khotels_entebbe/shift-handover/{handover_id}/acknowledge",
            json={
                "incoming_staff_id": "staff_timothy_cashier",
                "incoming_pin": "0000",
            },
        )
        assert wrong_ack.status_code == 400
        assert "Invalid PIN code" in wrong_ack.json()["detail"]

        # 4. Timothy enters his real PIN (2345) on his own device
        ack_res = await ac.post(
            f"/api/properties/prop_khotels_entebbe/shift-handover/{handover_id}/acknowledge",
            json={
                "incoming_staff_id": "staff_timothy_cashier",
                "incoming_pin": "2345",
                "notes": "Verified cash float and safe seals intact.",
            },
        )
        assert ack_res.status_code == 200
        ack_data = ack_res.json()
        assert ack_data["handover_status"] == "acknowledged_sealed"
        assert ack_data["is_signed"] is True

        # 5. Pending check for Timothy now returns False
        cleared_res = await ac.get(
            "/api/properties/prop_khotels_entebbe/shift-handover/pending-for-staff/staff_timothy_cashier"
        )
        assert cleared_res.status_code == 200
        assert cleared_res.json()["has_pending"] is False

        # 6. Audit Trail records both initiation and acknowledgment
        audit_res = await ac.get("/api/properties/prop_khotels_entebbe/audit-trail")
        logs = audit_res.json()
        sh_logs = [l for l in logs if l["event_category"] == "shift_handover"]
        assert len(sh_logs) >= 2


@pytest.mark.asyncio
async def test_flutterwave_settings_and_masking(setup_test_db):
    """Test Flutterwave credential persistence, API retrieval, and secret masking."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        update_res = await ac.put(
            "/api/properties/prop_khotels_entebbe/settings",
            json={
                "flutterwave_public_key": "FLWPUBK_TEST-e81928491829381-X",
                "flutterwave_secret_key": "FLWSECK_TEST-918293819283918-X",
                "flutterwave_encryption_key": "FLWSECK_TEST8291039",
                "flutterwave_merchant_id": "FLW_KHOTELS_EBB_LIVE",
            },
        )
        assert update_res.status_code == 200
        settings = update_res.json()["settings"]
        assert settings["flutterwave_public_key"] == "FLWPUBK_TEST-e81928491829381-X"
        assert settings["flutterwave_merchant_id"] == "FLW_KHOTELS_EBB_LIVE"
        assert "••••" in settings["flutterwave_secret_key_masked"]
        assert "918293819283918" not in settings["flutterwave_secret_key_masked"]
        assert "••••" in settings["flutterwave_encryption_key_masked"]

        # Verify GET returns masked secrets
        get_res = await ac.get("/api/properties/prop_khotels_entebbe/settings")
        assert get_res.status_code == 200
        get_settings = get_res.json()
        assert get_settings["flutterwave_public_key"] == "FLWPUBK_TEST-e81928491829381-X"
        assert "••••" in get_settings["flutterwave_secret_key_masked"]
        assert "918293819283918" not in get_settings["flutterwave_secret_key_masked"]
        assert "••••" in get_settings["flutterwave_encryption_key_masked"]


@pytest.mark.asyncio
async def test_guest_pwa_visual_media_and_branding_settings(setup_test_db):
    """Test Admin customization of Guest PWA hero cover, room suite, dining dish, and VIP chauffeur media."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        # 1. Update visual media configuration
        new_hero = "https://images.unsplash.com/photo-1582719478250-c89cae4dc85b?auto=format&fit=crop&w=1600&q=80"
        new_room = "https://images.unsplash.com/photo-1590490360182-c33d57733427?auto=format&fit=crop&w=800&q=80"
        new_dining = "https://images.unsplash.com/photo-1544025162-d76694265947?auto=format&fit=crop&w=800&q=80"
        new_chauffeur = "https://images.unsplash.com/photo-1549399542-7e3f8b79c341?auto=format&fit=crop&w=800&q=80"

        update_res = await ac.put(
            "/api/properties/prop_khotels_entebbe/settings",
            json={
                "hero_image_url": new_hero,
                "hero_badge": "PRESIDENTIAL SUITE & LAKE VICTORIA HARBOR",
                "hero_title": "Bespoke Lake Victoria Serenity",
                "hero_subtitle": "3 Nights • Nov 24 – 27 • VIP Fast-Track",
                "room_image_url": new_room,
                "dining_image_url": new_dining,
                "chauffeur_image_url": new_chauffeur,
            },
        )
        assert update_res.status_code == 200
        settings = update_res.json()["settings"]
        assert settings["hero_image_url"] == new_hero
        assert settings["hero_badge"] == "PRESIDENTIAL SUITE & LAKE VICTORIA HARBOR"
        assert settings["hero_title"] == "Bespoke Lake Victoria Serenity"
        assert settings["hero_subtitle"] == "3 Nights • Nov 24 – 27 • VIP Fast-Track"
        assert settings["room_image_url"] == new_room
        assert settings["dining_image_url"] == new_dining
        assert settings["chauffeur_image_url"] == new_chauffeur

        # 2. Verify GET returns all updated media URLs
        get_res = await ac.get("/api/properties/prop_khotels_entebbe/settings")
        assert get_res.status_code == 200
        eff = get_res.json()
        assert eff["hero_image_url"] == new_hero
        assert eff["hero_badge"] == "PRESIDENTIAL SUITE & LAKE VICTORIA HARBOR"
        assert eff["room_image_url"] == new_room
        assert eff["dining_image_url"] == new_dining
        assert eff["chauffeur_image_url"] == new_chauffeur

        # 3. Verify Guest PWA renders HTML correctly with luxury media containers
        guest_pwa_res = await ac.get("/hotel/guest?property_id=prop_khotels_entebbe")
        assert guest_pwa_res.status_code == 200
        html = guest_pwa_res.text
        assert "guestHeroCard" in html
        assert "chauffeurMediaThumb" in html
        assert "roomMediaThumb" in html
        assert "diningMediaThumb" in html
        assert "liquid-glass-modal" in html


@pytest.mark.asyncio
async def test_sage2_stream_comprehensive_slot_extraction_and_flight_linking(setup_test_db):
    """Verify that the Sage2 stream captures flight numbers, landing ETAs, dietary needs,
    room comfort amenities, payment rail preferences, and custom requests in real time."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        chat_msg = (
            "Hello, I am arriving on flight QR 1383 landing at 14:15 tomorrow. "
            "My partner is vegan and allergic to nuts. Can we have a baby cot, "
            "and prefer to pay via MTN MoMo in UGX? Also looking for a quiet top floor room."
        )

        chat_res = await ac.post(
            "/api/stays/chat",
            json={
                "message": chat_msg,
                "guest_name": "Dr. Sarah Al-Mansoor",
                "property_id": "prop_khotels_entebbe",
                "stay_ref": "hcase_khotels_sarah_almansoor",
            },
        )
        assert chat_res.status_code == 200
        data = chat_res.json()
        decision = data["decision"]
        slots = decision.get("extracted_slots", {})

        # Verify all extracted slots
        assert "Flight" in slots
        assert "QR 1383" in slots["Flight"]
        assert "Qatar Airways" in slots["Flight"]

        assert "Landing ETA" in slots
        assert "14:15" in slots["Landing ETA"]

        assert "Dietary" in slots
        assert "Vegan" in slots["Dietary"]
        assert "Nut Allergy" in slots["Dietary"]

        assert "Room Comfort" in slots
        assert "Baby Cot" in slots["Room Comfort"]

        assert "Payment" in slots
        assert "MTN Mobile Money" in slots["Payment"]

        assert "Currency" in slots
        assert "UGX" in slots["Currency"]

        assert "Custom Need" in slots
        assert "Quiet Top-Floor" in slots["Custom Need"]

        # Verify flight record linkage in flight arrivals endpoint
        flights_res = await ac.get("/api/properties/prop_khotels_entebbe/flights")
        assert flights_res.status_code == 200
        flights = flights_res.json()
        qr_flight = next((f for f in flights if "QR1383" in f["flight_number"] or "QR 1383" in f["flight_number"]), None)
        assert qr_flight is not None
        assert qr_flight["guest_name"] == "Dr. Sarah Al-Mansoor"
        assert qr_flight["stay_ref"] == "hcase_khotels_sarah_almansoor"


@pytest.mark.asyncio
async def test_editable_guest_background_and_glassmorphism(setup_test_db):
    """Test Admin editing of Guest PWA full-page background wallpaper enabling liquid frosted glassmorphism."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        new_wallpaper = "https://images.unsplash.com/photo-1542314831-068cd1dbfeeb?auto=format&fit=crop&w=1920&q=80"
        
        # 1. Update settings with new guest background
        res = await ac.put(
            "/api/properties/prop_khotels_entebbe/settings",
            json={"guest_background_url": new_wallpaper},
        )
        assert res.status_code == 200
        settings = res.json()["settings"]
        assert settings["guest_background_url"] == new_wallpaper

        # 2. Verify settings endpoint returns the wallpaper
        get_res = await ac.get("/api/properties/prop_khotels_entebbe/settings")
        assert get_res.status_code == 200
        assert get_res.json()["guest_background_url"] == new_wallpaper

        # 3. Verify Guest PWA page contains the wallpaper element, theme customizer modal, and liquid glassmorphism styling
        guest_pwa = await ac.get("/hotel/guest?property_id=prop_khotels_entebbe")
        assert guest_pwa.status_code == 200
        html = guest_pwa.text
        assert 'id="guestWallpaper"' in html
        assert 'class="guest-wallpaper"' in html
        assert 'rgba(255, 255, 255, 0.82)' in html
        assert 'glass-subcard' in html
        assert 'glass-input' in html
        assert 'id="guestThemeModal"' in html
        assert 'openGuestThemeModal' in html
        assert 'backdrop-filter: blur(16px)' in html
        assert 'Direct Staff Chat' in html
        assert 'id="serviceChatContainer"' in html


@pytest.mark.asyncio
async def test_in_house_direct_service_chat_and_dynamic_personas(setup_test_db):
    """Test In-House Direct Service Chat dynamic staff persona morphing, SLA countdown, and 1-tap rating."""
    import uuid
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        stay_ref = f"stay_test_sarah_{uuid.uuid4().hex[:8]}"

        # 1. Send Culinary Message -> Chef Emmanuel Kato (10m SLA)
        food_res = await ac.post(
            f"/api/stays/{stay_ref}/service-chat/messages",
            json={
                "property_id": "prop_khotels_entebbe",
                "room_number": "204",
                "guest_name": "Dr. Sarah Al-Mansoor",
                "message": "Can I get fresh Lake Victoria grilled tilapia with matooke and no onions to Room 204?",
            },
        )
        assert food_res.status_code == 200
        food_data = food_res.json()
        assert food_data["assigned_staff"]["name"] == "Chef Emmanuel Kato"
        assert food_data["assigned_staff"]["role"] == "chef"
        assert food_data["assigned_staff"]["sla_minutes"] == 10
        assert "Chef Emmanuel Kato" in food_data["staff_reply"]["text"]
        chef_msg_id = food_data["staff_reply"]["id"]
        req_id = food_data["request_id"]

        # 2. Send Housekeeping Message -> Grace Nakato (10m SLA)
        linen_res = await ac.post(
            f"/api/stays/{stay_ref}/service-chat/messages",
            json={
                "property_id": "prop_khotels_entebbe",
                "room_number": "204",
                "guest_name": "Dr. Sarah Al-Mansoor",
                "message": "Could we also get 2 extra hypoallergenic pillows and fresh towels?",
            },
        )
        assert linen_res.status_code == 200
        linen_data = linen_res.json()
        assert linen_data["assigned_staff"]["name"] == "Grace Nakato"
        assert linen_data["assigned_staff"]["role"] == "housekeeping"
        assert linen_data["assigned_staff"]["sla_minutes"] == 10
        assert "Grace" in linen_data["staff_reply"]["text"]

        # 3. Send Transport Message -> Godfrey Mukasa (15m SLA)
        transport_res = await ac.post(
            f"/api/stays/{stay_ref}/service-chat/messages",
            json={
                "property_id": "prop_khotels_entebbe",
                "room_number": "204",
                "guest_name": "Dr. Sarah Al-Mansoor",
                "message": "What time is our chauffeur airport transfer tomorrow for our flight?",
            },
        )
        assert transport_res.status_code == 200
        transport_data = transport_res.json()
        assert transport_data["assigned_staff"]["name"] == "Godfrey Mukasa"
        assert transport_data["assigned_staff"]["role"] == "chauffeur"
        assert transport_data["assigned_staff"]["sla_minutes"] == 15
        assert "Godfrey Mukasa" in transport_data["staff_reply"]["text"]

        # 4. Send Facilities Maintenance Message -> Samuel Mugisha (15m SLA)
        maint_res = await ac.post(
            f"/api/stays/{stay_ref}/service-chat/messages",
            json={
                "property_id": "prop_khotels_entebbe",
                "room_number": "204",
                "guest_name": "Dr. Sarah Al-Mansoor",
                "message": "The air conditioning temperature is a bit warm, could someone check the climate settings?",
            },
        )
        assert maint_res.status_code == 200
        maint_data = maint_res.json()
        assert maint_data["assigned_staff"]["name"] == "Samuel Mugisha"
        assert maint_data["assigned_staff"]["role"] == "engineering"
        assert maint_data["assigned_staff"]["sla_minutes"] == 15

        # 5. Retrieve full chronological thread
        history_res = await ac.get(f"/api/stays/{stay_ref}/service-chat/messages")
        assert history_res.status_code == 200
        history_data = history_res.json()
        assert history_data["count"] == 8  # 4 guest messages + 4 specialist replies

        # 6. Test 1-Tap 5-Star Rating
        rate_res = await ac.post(
            f"/api/stays/{stay_ref}/service-chat/{chef_msg_id}/rating",
            json={"rating": 5},
        )
        assert rate_res.status_code == 200
        assert rate_res.json()["rating"] == 5
        assert rate_res.json()["is_escalated"] is False

        # 7. Test 1-Tap 2-Star Rating triggering GM escalation
        low_rate_res = await ac.post(
            f"/api/stays/{stay_ref}/service-chat/{chef_msg_id}/rating",
            json={"rating": 2, "feedback_notes": "Fish was slightly lukewarm on arrival"},
        )
        assert low_rate_res.status_code == 200
        assert low_rate_res.json()["rating"] == 2
        assert low_rate_res.json()["is_escalated"] is True

        # 8. Test human staff reply from Ops Cockpit
        reply_res = await ac.post(
            f"/api/properties/prop_khotels_entebbe/service-requests/{req_id}/staff-reply",
            json={
                "staff_name": "Mr. Kash",
                "staff_role": "gm",
                "reply_text": "Dr. Sarah, this is Mr. Kash (GM). I am personally ensuring your evening dining is completely complimentary.",
            },
        )
        assert reply_res.status_code == 200
        reply_data = reply_res.json()
        assert reply_data["sender_name"] == "Mr. Kash"
        assert reply_data["sender_role"] == "gm"

        # 9. Test Client Priority Rush Nudge
        nudge_res = await ac.post(
            f"/api/stays/{stay_ref}/service-chat/nudge",
            json={
                "property_id": "prop_khotels_entebbe",
                "room_number": "204",
                "guest_name": "Dr. Sarah Al-Mansoor",
                "reason": "Flight boarding in 45 minutes",
            },
        )
        assert nudge_res.status_code == 200
        nudge_data = nudge_res.json()
        assert nudge_data["is_rushed"] is True
        assert "express priority" in nudge_data["message"]

        # 10. Verify Ops Cockpit service requests endpoint flags is_rushed
        srv_list_res = await ac.get("/api/properties/prop_khotels_entebbe/service-requests")
        assert srv_list_res.status_code == 200
        active_rushed = [r for r in srv_list_res.json()["requests"] if r.get("is_rushed")]
        assert len(active_rushed) >= 1
        assert active_rushed[0]["is_rushed"] is True


@pytest.mark.asyncio
async def test_dedicated_hotel_checkout_portal_and_forward_pre_arrival_handoff(setup_test_db):
    """Test the 5-Stage Luxury Checkout & Pre-Arrival Flow:
    1. Dedicated checkout portal renders suite summary, financial breakdown, and payment rails.
    2. Multi-hotel slug routing works for /hotel/{slug}/checkout.
    3. Payment recording succeeds and transitions stay to PRE_DEPARTURE.
    4. Confirmed guest pre-arrival PWA renders milestone celebration and flight pickup pass.
    5. Sender reputation guard protects Resend against mock and unroutable destinations.
    """
    from httpx import ASGITransport, AsyncClient
    from app.fast_api_app import app
    from app.adapters.email import _sanitize_recipient

    # 1. Test sender reputation guard
    eff_kash, kash_intercept = _sanitize_recipient("kash@khotels.ug")
    assert eff_kash == "kash@codetales.co"
    assert kash_intercept is False

    eff_alice, alice_intercept = _sanitize_recipient("alice@khotels.ug")
    assert eff_alice == "alice@codetales.co"
    assert alice_intercept is False

    eff_local, local_intercept = _sanitize_recipient("david.mukasa@guest.local")
    assert local_intercept is True

    eff_unknown_ug, ug_intercept = _sanitize_recipient("random@khotels.ug")
    assert ug_intercept is True

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        # 2. Test dedicated /hotel/checkout portal
        checkout_res = await ac.get("/hotel/checkout?ref=MICE-TEST-8821&deposit=162.0")
        assert checkout_res.status_code == 200
        html = checkout_res.text
        assert "KHotels Entebbe" in html
        assert "Reservation Guarantee &amp; Deposit Checkout" in html
        assert "MICE-TEST-8821" in html
        assert "$162.00 USD" in html
        assert "Select Payment Rail" in html
        assert "MoMo" in html
        assert "Card" in html
        assert "Bank" in html
        assert "/hotel/guest?ref=MICE-TEST-8821&amp;status=confirmed" in html or "/hotel/guest?ref=MICE-TEST-8821&status=confirmed" in html

        # 3. Test multi-tenant slug routing /hotel/serena_lake_victoria/checkout
        serena_res = await ac.get("/hotel/serena_lake_victoria/checkout?ref=SERENA-9901&deposit=220.0")
        assert serena_res.status_code == 200
        serena_html = serena_res.text
        assert "Lake Victoria Serena" in serena_html
        assert "$220.00 USD" in serena_html

        # 4. Test payment recording via /api/stays/{ref}/record-payment
        pay_res = await ac.post(
            "/api/stays/MICE-TEST-8821/record-payment",
            json={
                "amount_paid_usd": 162.0,
                "payment_method": "mtn_momo",
                "reference": "MOMO-991823",
                "authorized_by": "Direct Checkout Engine",
                "notes": "Direct guest 30% reservation deposit confirmed online",
            },
        )
        assert pay_res.status_code == 200
        pay_data = pay_res.json()
        assert pay_data["status"] in ("confirmed", "success")

        # 5. Test pre-arrival PWA renders milestone confirmation banner when status=confirmed
        guest_pwa_res = await ac.get("/hotel/guest?ref=MICE-TEST-8821&status=confirmed")
        assert guest_pwa_res.status_code == 200
        guest_html = guest_pwa_res.text
        assert "Deposit Received &amp; Room Allotment Locked!" in guest_html
        assert "Flight Pickup Active" in guest_html


@pytest.mark.asyncio
async def test_ops_dossier_progressive_disclosure_and_property_arrivals():
    """Verify progressive disclosure in get_guest_dossier_endpoint & property-level #sec-arrivals on /ops."""
    from datetime import datetime, timedelta, timezone
    from app.hotel_models import (
        FlightArrivalTrackingORM,
        FolioChargeRecordORM,
        OtaBookingLogORM,
    )

    async with session_scope() as session:
        await session.merge(
            OtaBookingLogORM(
                id="ota_plain_101",
                property_id="prop_khotels_entebbe",
                source_channel="booking_com",
                ota_confirmation_no="PLAIN-GUEST-101",
                guest_name="David Ochieng",
                guest_email="david.ochieng@example.com",
                guest_phone="+256701555101",
                check_in_date="2026-12-01",
                check_out_date="2026-12-03",
                room_type_name="Classic Room",
                payout_total_usd=360.0,
                raw_email_subject="Booking.com #PLAIN-GUEST-101",
                raw_email_snippet="Standard 2-night Classic Room stay",
                processing_status="created",
            )
        )
        await session.merge(
            OtaBookingLogORM(
                id="ota_diet_flight_202",
                property_id="prop_khotels_entebbe",
                source_channel="direct_concierge",
                ota_confirmation_no="FLIGHT-DIET-202",
                guest_name="Amara Patel",
                guest_email="amara.patel@example.org",
                guest_phone="+256772555202",
                check_in_date="2026-12-05",
                check_out_date="2026-12-08",
                room_type_name="Executive Lake Suite",
                payout_total_usd=1050.0,
                raw_email_subject="VIP Arrival #FLIGHT-DIET-202",
                raw_email_snippet="Pure vegetarian meals requested [Room: 305]",
                processing_status="checked_in",
                complimentary_airport_pickup=True,
            )
        )
        now = datetime.now(timezone.utc)
        await session.merge(
            FlightArrivalTrackingORM(
                id="fl_amara_202",
                property_id="prop_khotels_entebbe",
                stay_ref="FLIGHT-DIET-202",
                guest_name="Amara Patel",
                flight_number="KQ412",
                airline="Kenya Airways",
                origin_airport="NBO",
                scheduled_arrival=now + timedelta(hours=2),
                estimated_arrival=now + timedelta(hours=2),
                status="airborne",
                assigned_chauffeur_name="Godfrey Mukasa",
                assigned_chauffeur_phone="+256 772 100 241",
                terminal_gate="EBB Terminal 1 Gate 3",
            )
        )
        await session.merge(
            FolioChargeRecordORM(
                id="chg_amara_fb_202",
                property_id="prop_khotels_entebbe",
                stay_ref="FLIGHT-DIET-202",
                guest_name="Amara Patel",
                room_number="305",
                folio_type="personal",
                department="f_and_b",
                description="Vegetarian Spice Platter Dinner",
                amount_usd=38.0,
                amount_ugx=142500.0,
                payment_status="pending",
            )
        )
        await session.commit()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        # 1. Plain booking must NOT receive fabricated dietary, flight, or departure recovery data
        r_plain = await ac.get("/api/guests/dossier/PLAIN-GUEST-101")
        assert r_plain.status_code == 200
        d_plain = r_plain.json()
        assert d_plain["has_dietary_profile"] is False
        assert d_plain["dietary_preferences"] == []
        assert d_plain["kitchen_briefing"] is None
        assert d_plain["flight_radar"] is None
        assert d_plain["emergency_runner"]["available"] is False
        assert d_plain["stay_dates"]["nights"] == 2
        assert d_plain["total_value_usd"] == 360.0
        assert len(d_plain["segments"]) == 1
        assert d_plain["segments"][0]["amount_usd"] == 360.0
        confirmed_step = next(t for t in d_plain["timeline"] if t["key"] == "confirmed")
        assert confirmed_step["status"] == "pending"

        # 2. Checked-in booking with dietary + flight + folio shows real SSOT cards
        r_rich = await ac.get("/api/guests/dossier/FLIGHT-DIET-202")
        assert r_rich.status_code == 200
        d_rich = r_rich.json()
        assert d_rich["has_dietary_profile"] is True
        assert "Pure Vegetarian" in d_rich["dietary_preferences"]
        assert d_rich["kitchen_briefing"] is not None
        assert d_rich["flight_radar"] is not None
        assert d_rich["flight_radar"]["flight_number"] == "KQ412"
        assert d_rich["emergency_runner"]["available"] is True
        assert d_rich["stay_dates"]["assigned_room_number"] == "305"
        seg_types = {s["type"] for s in d_rich["segments"]}
        assert "accommodation" in seg_types
        assert "f_and_b" in seg_types
        assert "logistics" in seg_types
        assert d_rich["total_value_usd"] == 1088.0
        confirmed_rich = next(t for t in d_rich["timeline"] if t["key"] == "confirmed")
        assert confirmed_rich["status"] == "completed"
        assert "Room 305" in confirmed_rich["time"]

        # 3. /ops HTML puts All Flights in property-level #sec-arrivals and removes it from #dossierDrawer
        ops_res = await ac.get("/hotel/khotels_entebbe/ops")
        assert ops_res.status_code == 200
        ops_html = ops_res.text
        assert 'id="sec-arrivals"' in ops_html
        assert 'id="navPill_arrivals"' in ops_html
        assert 'id="flightsGridContainer"' in ops_html
        assert 'id="dossierDietaryCard" class="hidden' in ops_html
        assert 'id="dossierDepartureRecoveryCard" class="hidden' in ops_html
        assert 'id="dossierFlightRadarCard" class="hidden' in ops_html
        assert "dossierAllFlightsToggleBtn" not in ops_html
        assert "dossierAllFlightsContainer" not in ops_html
        assert "toggleDossierAllFlights" not in ops_html


@pytest.mark.asyncio
async def test_guest_pwa_ssot_wiring_html_and_api():
    """Verify /hotel/guest eliminates hardcoded guest/payment stubs and wires SSOT hooks."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        guest_res = await ac.get("/hotel/guest?property_id=prop_khotels_entebbe&ref=DIRECT-SELF-PAY-901")
        assert guest_res.status_code == 200
        html = guest_res.text

        # Stale hardcoded values removed from Guest PWA
        assert "559102" not in html
        assert "$378.00 USD" not in html
        assert "$91.00" not in html
        assert "BK-USAID-2026" not in html
        assert "Amb. Jean-Luc Moreau" not in html
        assert "Dr. Sarah Al-Mansoor" not in html
        assert "charge_exp_01" not in html

        # SSOT merchant code & dynamic bindings present
        assert 'id="preArrivalMomoMerchantCode"' in html
        assert "619420" in html
        assert 'id="guestChauffeurEmptyPrompt"' in html
        assert 'id="folioDeskCorporateOption"' in html
        assert "loadGuestRoomReadiness" in html
        assert "loadPropertyBranding" in html
        assert "localStorage.removeItem('khotels_verified_guest')" in html
        assert "pendingCharges" in html

        # Direct vs Sponsored stay API checks for SSOT fields
        stay_direct = await ac.get("/api/stays/DIRECT-SELF-PAY-901")
        if stay_direct.status_code == 200:
            sd = stay_direct.json()
            assert "assigned_room_number" in sd
            assert "complimentary_airport_pickup" in sd
            assert "rate_suppressed" in sd


@pytest.mark.asyncio
async def test_durable_stay_lifecycle_state_machine_and_housekeeping_coupling():
    """Verify end-to-end stay state transitions (chat -> stay -> payment -> checkin -> in-house -> folio -> checkout -> housekeeping), rejecting illegal skips/regressions."""
    import uuid
    from sqlalchemy import select
    from app.db import CaseRepository, ensure_default_company
    from app.hotel_models import (
        ApprovalRequestORM,
        FlightArrivalTrackingORM,
        FolioChargeRecordORM,
        RoomHousekeepingStatusORM,
    )

    tag = uuid.uuid4().hex[:6].upper()
    guest_name = f"Elena Vance {tag}"
    conf_no = f"VANCE-{tag}"
    expected_case_id = f"stay_{conf_no.lower().replace('-', '_')}"
    flight_num = f"KQ{uuid.uuid4().int % 900 + 100}"
    rand_seed = uuid.uuid4().int
    yr = 2029 + (rand_seed % 20)
    mo = ((rand_seed >> 8) % 10) + 1
    dy = ((rand_seed >> 16) % 20) + 1
    ci_date = f"{yr:04d}-{mo:02d}-{dy:02d}"
    co_date = f"{yr:04d}-{mo:02d}-{dy + 3:02d}"

    async with session_scope() as session:
        company = await ensure_default_company(session)
        prop = await ensure_hotel_seed_data(session, company.id, target_prop_id="prop_khotels_entebbe")
        prop_id = prop.id
        await session.commit()

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        # 1. Guest negotiates in chat BEFORE having a stay_ref (`hcase_*` created)
        chat_res = await ac.post(
            "/api/stays/chat",
            json={
                "property_id": prop_id,
                "guest_name": guest_name,
                "guest_email": f"elena.{tag.lower()}@example.org",
                "message": "Can I get a 12% discount for 3 nights?",
            },
        )
        assert chat_res.status_code == 200
        assert chat_res.json()["requires_approval"] is True
        hcase_id = chat_res.json()["case_id"]
        assert hcase_id.startswith("hcase_")

        # 2. Reservation created in SSOT -> must bridge prior `hcase_*` approval onto stay.case_id
        create_res = await ac.post(
            f"/api/properties/{prop_id}/stays",
            json={
                "guest_name": guest_name,
                "guest_email": f"elena.{tag.lower()}@example.org",
                "check_in_date": ci_date,
                "check_out_date": co_date,
                "room_type_name": "Classic Room",
                "room_number": "109",
                "payout_total_usd": 540.0,
                "ota_confirmation_no": conf_no,
            },
        )
        assert create_res.status_code == 200

        async with session_scope() as session:
            appr_row = (
                await session.execute(select(ApprovalRequestORM).where(ApprovalRequestORM.guest_name == guest_name))
            ).scalars().first()
            assert appr_row is not None
            assert appr_row.case_id == expected_case_id

        # Illegal skip: cannot jump directly from `created` to `checked_out`
        bad_jump = await ac.post(
            f"/api/properties/{prop_id}/stays/{conf_no}/transition",
            json={"target_status": "checked_out"},
        )
        assert bad_jump.status_code == 409

        # 3. Payment confirms stay and advances durable SafariCase to PRE_DEPARTURE
        pay_res = await ac.post(
            f"/api/stays/{conf_no}/record-payment",
            json={
                "amount_paid_usd": 180.0,
                "payment_method": "mtn_momo",
                "reference": f"MOMO-{tag}",
                "authorized_by": "Alice Namubiru",
            },
        )
        assert pay_res.status_code == 200
        assert pay_res.json()["status"] == "confirmed"

        # 4. Pre-arrival digital check-in: creates Flight Radar entry, masks Passport PII, advances status
        checkin_res = await ac.post(
            f"/api/stays/{conf_no}/checkin",
            json={
                "property_id": prop_id,
                "flight_number": flight_num,
                "flight_eta": "2027-02-01T14:30:00Z",
                "dietary_preferences": ["Vegan", "Gluten-Free"],
                "passport_number": "P99887766",
            },
        )
        assert checkin_res.status_code == 200
        assert checkin_res.json()["processing_status"] == "pre_arrival_checked_in"

        # Verify passport PII masked in guest GET /api/stays/{ref}
        stay_get = await ac.get(f"/api/stays/{conf_no}?property_id={prop_id}")
        assert stay_get.status_code == 200
        assert "P99887766" not in (stay_get.json()["special_requests"] or "")
        assert "****7766" in (stay_get.json()["special_requests"] or "")

        async with session_scope() as session:
            fl_row = (
                await session.execute(
                    select(FlightArrivalTrackingORM).where(
                        FlightArrivalTrackingORM.property_id == prop_id,
                        FlightArrivalTrackingORM.flight_number == flight_num,
                    )
                )
            ).scalars().first()
            assert fl_row is not None
            assert fl_row.stay_ref == conf_no

        # 5. Front-desk check-in advances stay -> checked_in & SafariCase -> IN_TRIP
        desk_ci = await ac.post(f"/api/properties/{prop_id}/stays/{conf_no}/check-in")
        assert desk_ci.status_code == 200
        assert desk_ci.json()["processing_status"] == "checked_in"
        assert desk_ci.json()["journey_step"] == "IN_TRIP"

        # Submitting pre-arrival update while already checked_in must NOT regress status!
        re_pre = await ac.post(
            f"/api/stays/{conf_no}/checkin",
            json={"dietary_preferences": ["Vegan"]},
        )
        assert re_pre.status_code == 200
        assert re_pre.json()["processing_status"] == "checked_in"

        # 6. Service request posted to folio actually writes FolioChargeRecordORM
        srv_res = await ac.post(
            f"/api/properties/{prop_id}/service-requests",
            json={
                "stay_ref": conf_no,
                "guest_name": guest_name,
                "room_number": "109",
                "requested_items": "Grilled Lake Victoria Tilapia",
                "department": "f_and_b",
                "amount_usd": 24.0,
            },
        )
        assert srv_res.status_code == 200
        srv_id = srv_res.json()["id"]

        post_folio = await ac.post(
            f"/api/properties/{prop_id}/service-requests/{srv_id}/action",
            json={"action": "complete_post_folio"},
        )
        assert post_folio.status_code == 200
        assert post_folio.json()["folio_posted"] is True

        async with session_scope() as session:
            chg_rows = (
                await session.execute(
                    select(FolioChargeRecordORM).where(
                        FolioChargeRecordORM.property_id == prop_id,
                        FolioChargeRecordORM.stay_ref == conf_no,
                    )
                )
            ).scalars().all()
            assert len(chg_rows) == 1
            assert chg_rows[0].amount_usd == 24.0
            chg_id = chg_rows[0].id

        # 7. Checkout blocks if unpaid personal charges exist; succeeds once settled
        blocked_co = await ac.post(f"/api/properties/{prop_id}/stays/{conf_no}/check-out")
        assert blocked_co.status_code == 409

        settle_res = await ac.post(
            f"/api/properties/{prop_id}/folios/charges/{chg_id}/settle",
            json={"payment_method": "paid_momo", "cashier_pin": "1234"},
        )
        assert settle_res.status_code == 200

        co_res = await ac.post(f"/api/properties/{prop_id}/stays/{conf_no}/check-out")
        assert co_res.status_code == 200
        assert co_res.json()["processing_status"] == "checked_out"
        assert co_res.json()["journey_step"] == "POST_TRIP"

        async with session_scope() as session:
            hk_109 = (
                await session.execute(
                    select(RoomHousekeepingStatusORM).where(
                        RoomHousekeepingStatusORM.property_id == prop_id,
                        RoomHousekeepingStatusORM.room_number == "109",
                    )
                )
            ).scalars().first()
            assert hk_109 is not None
            assert hk_109.status == "vacant_dirty"
            assert hk_109.is_priority_rush is True

            case_obj = await CaseRepository(session).get(expected_case_id)
            assert case_obj is not None
            assert case_obj.current_step.value == "POST_TRIP"

        # Verify terminal checkout rejects cancellation and backward regression
        bad_cancel = await ac.post(f"/api/properties/{prop_id}/stays/{conf_no}/cancel", json={})
        assert bad_cancel.status_code in (400, 409)


@pytest.mark.asyncio
async def test_inter_agent_service_chat_sla_and_dynamic_staff_context():
    """Verify chat room resolution, dynamic HotelStaffORM + SlaPolicyORM dispatch, dietary context sharing, and service-chat SLA timer."""
    import uuid
    from datetime import timedelta
    from sqlalchemy import select
    from app.db import ensure_default_company
    from app.hotel_models import (
        GuestServiceRequestORM,
        HotelStaffORM,
        OtaBookingLogORM,
        PropertyORM,
        ScheduledActionORM,
        SlaPolicyORM,
    )
    from app.services.hotel_domain_service import _utcnow
    from app.sla_engine import tick_sla_engine

    tag = uuid.uuid4().hex[:6]
    prop_id = f"prop_boutique_jinja_{tag}"
    conf_no = f"NILE-{tag.upper()}"

    async with session_scope() as session:
        company = await ensure_default_company(session)
        prop = PropertyORM(
            id=prop_id,
            company_id=company.id,
            name=f"Nile Mist Sanctuary {tag}",
            slug=f"nile-mist-{tag}",
            timezone="Africa/Kampala",
            currency="USD",
        )
        session.add(prop)
        await session.flush()
        session.add_all([
            HotelStaffORM(
                id=f"stf_chef_{tag}",
                property_id=prop_id,
                name="Chef Ivan Okello",
                role="Executive Kitchen Chef",
                email=f"chef_{tag}@nilemist.test",
                tier=0,
                is_on_duty=True,
            ),
            HotelStaffORM(
                id=f"stf_sup_{tag}",
                property_id=prop_id,
                name="Beatrice Namono",
                role="Front Office Supervisor",
                email=f"sup_{tag}@nilemist.test",
                tier=1,
                is_on_duty=True,
            ),
            SlaPolicyORM(
                id=f"sla_fnb_{tag}",
                property_id=prop_id,
                intent="service_f_and_b",
                target_response_minutes=6,
                remind_at_pct=50.0,
                escalate_after_minutes=6,
                is_active=True,
            ),
            OtaBookingLogORM(
                id=f"stay_jinja_{tag}",
                property_id=prop_id,
                case_id=f"stay_nile_{tag}",
                source_channel="direct_booking",
                ota_confirmation_no=conf_no,
                guest_name="Marcus Reid",
                check_in_date="2026-11-14",
                check_out_date="2026-11-17",
                room_type_name="River Suite",
                payout_total_usd=650.0,
                raw_email_subject="River Suite Confirmation",
                raw_email_snippet="VIP Guest [Digital Check-in: Dietary: Halal, Nut-Free] [Room: 305]",
                processing_status="checked_in",
            ),
        ])
        await session.commit()

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        # 1. Guest chat room-service order without typing room number -> resolves Room 305 & dynamic Chef/SLA
        chat_res = await ac.post(
            "/api/stays/chat",
            json={
                "property_id": prop_id,
                "stay_ref": conf_no,
                "guest_name": "Marcus Reid",
                "message": "Please send fresh Nile Perch room service",
            },
        )
        assert chat_res.status_code == 200
        srv_id_1 = chat_res.json()["service_request_id"]
        assert srv_id_1 is not None
        assert "Room 305" in chat_res.json()["reply"]
        assert "Chef Ivan Okello" in chat_res.json()["reply"]
        assert "6-minute" in chat_res.json()["reply"]

        # 2. In-house service chat resolves dynamic chef, 6-min SLA, injects Halal dietary profile & schedules SLA escalation
        sc_res = await ac.post(
            f"/api/stays/{conf_no}/service-chat/messages",
            json={
                "property_id": prop_id,
                "room_number": "305",
                "guest_name": "Marcus Reid",
                "message": "Could we also order dinner pasta?",
            },
        )
        assert sc_res.status_code == 200
        sc_data = sc_res.json()
        assert sc_data["assigned_staff"]["name"] == "Chef Ivan Okello"
        assert sc_data["assigned_staff"]["sla_minutes"] == 6
        assert "Halal" in sc_data["staff_reply"]["text"]

        async with session_scope() as session:
            sched_row = (
                await session.execute(
                    select(ScheduledActionORM).where(
                        ScheduledActionORM.idempotency_key == f"srv_sla_{sc_data['request_id']}"
                    )
                )
            ).scalars().first()
            assert sched_row is not None
            assert "Beatrice Namono" in sched_row.payload["supervisor"]

            # Force due_at into the past and tick SLA engine -> dynamically escalates to Beatrice Namono
            sched_row.due_at = _utcnow() - timedelta(days=3650)
            await session.commit()
            tick_res = await tick_sla_engine(session)
            assert tick_res["escalations"] >= 1

            esc_req = await session.get(GuestServiceRequestORM, sc_data["request_id"])
            assert esc_req.status == "escalated_to_supervisor"
            assert "Beatrice Namono" in esc_req.assigned_staff_name


@pytest.mark.asyncio
async def test_multi_tenant_isolation_and_rate_suppression_leak_guards():
    """Verify strict multi-property isolation across service actions, room assignment, service chat, and confidential rate suppression."""
    import uuid
    from app.db import ensure_default_company
    from app.hotel_models import OtaBookingLogORM, PropertyORM

    tag = uuid.uuid4().hex[:6]
    prop_b_id = f"prop_iso_b_{tag}"
    conf_no = f"B2B-{tag.upper()}"

    async with session_scope() as session:
        company = await ensure_default_company(session)
        prop_a = await ensure_hotel_seed_data(session, company.id, target_prop_id="prop_khotels_entebbe")
        prop_a_id = prop_a.id
        prop_b = PropertyORM(
            id=prop_b_id,
            company_id=company.id,
            name=f"Property Bravo {tag}",
            slug=f"prop-bravo-{tag}",
            timezone="Africa/Kampala",
            currency="USD",
        )
        session.add(prop_b)
        session.add(
            OtaBookingLogORM(
                id=f"stay_b2b_{tag}",
                property_id=prop_a_id,
                case_id=f"stay_b2b_{tag}",
                source_channel="safari_outfitter",
                ota_confirmation_no=conf_no,
                guest_name=f"Dr. Clara Vance {tag}",
                check_in_date="2027-03-20",
                check_out_date="2027-03-22",
                room_type_name="Executive Suite",
                payout_total_usd=495.0,
                rate_suppressed=True,
                tour_operator_voucher=f"VOUCH-{tag.upper()}",
                raw_email_subject="Safari Charter B2B Booking",
                raw_email_snippet="Safari charter [Room: 401] [Digital Check-in: Passport: X1234567]",
                processing_status="checked_in",
            )
        )
        await session.commit()

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        # 1. Guest-facing /api/stays/{ref} hides confidential B2B rate AND masks passport PII
        stay_res = await ac.get(f"/api/stays/{conf_no}?property_id={prop_a_id}")
        assert stay_res.status_code == 200
        assert stay_res.json()["rate_suppressed"] is True
        assert stay_res.json()["payout_total_usd"] is None
        assert "X1234567" not in (stay_res.json()["special_requests"] or "")
        assert "****4567" in (stay_res.json()["special_requests"] or "")

        # Wrong property query must NOT leak Property A's reservation
        wrong_prop_get = await ac.get(f"/api/stays/{conf_no}?property_id={prop_b_id}")
        assert wrong_prop_get.status_code == 404

        # 2. In-house 2FA verify-guest also hides confidential B2B rate
        ver_res = await ac.post(
            f"/api/properties/{prop_a_id}/verify-guest",
            json={"room_number": "401", "last_name": tag},
        )
        assert ver_res.status_code == 200
        assert ver_res.json()["rate_suppressed"] is True
        assert ver_res.json()["payout_total_usd"] is None

        # 3. Create service request & chat on Property A; Property B must NOT see or mutate it
        sc_a = await ac.post(
            f"/api/stays/{conf_no}/service-chat/messages",
            json={
                "property_id": prop_a_id,
                "room_number": "401",
                "guest_name": f"Dr. Clara Vance {tag}",
                "message": "Extra pillows please",
            },
        )
        assert sc_a.status_code == 200
        req_a_id = sc_a.json()["request_id"]

        cross_action = await ac.post(
            f"/api/properties/{prop_b_id}/service-requests/{req_a_id}/action",
            json={"action": "acknowledge"},
        )
        assert cross_action.status_code == 404

        cross_reply = await ac.post(
            f"/api/properties/{prop_b_id}/service-requests/{req_a_id}/staff-reply",
            json={"staff_name": "Hacker", "staff_role": "staff", "reply_text": "Spoof"},
        )
        assert cross_reply.status_code == 404

        cross_msgs = await ac.get(f"/api/stays/{conf_no}/service-chat/messages?property_id={prop_b_id}")
        assert cross_msgs.status_code == 200
        assert cross_msgs.json()["count"] == 0

        cross_room = await ac.post(
            f"/api/properties/{prop_b_id}/stays/{conf_no}/assign-room",
            json={"room_number": "101"},
        )
        assert cross_room.status_code == 404








