"""Unit tests for Advanced Hotel Folio Routing, Hybrid Conference Non-Resident Accounts,
Tour Operator Confidential Rate Suppression, and Itemized Tax Invoicing.

Covers:
- Scenario 1: Third-Party Booker (Client X) vs Guest (Client Y) split-billing routing rules
- Scenario 2: Hybrid Conference (20 Residents vs 20 Non-Resident Day Delegates) & Health Club Walk-ins
- Scenario 3: Tour Operator B2B Confidential Rate Suppression (wholesale rate masking on guest views)
- Scenario 4: Itemized Folio Line Items and Printable Tax Invoice Generation (URA/EFRIS compliant)
"""

import pytest
import pytest_asyncio
from httpx import AsyncClient, ASGITransport
from sqlalchemy import select, delete

from app.db import session_scope
from app.fast_api_app import app
from app.hotel_models import FolioChargeRecordORM, OtaBookingLogORM, PropertyORM
from app.services.hotel_domain_service import HotelDomainService


@pytest_asyncio.fixture
async def setup_test_property():
    async with session_scope() as session:
        prop = await session.get(PropertyORM, "prop_khotels_entebbe")
        if not prop:
            prop = PropertyORM(
                id="prop_khotels_entebbe",
                name="KHotels Entebbe",
                slug="khotels_entebbe",
                city="Entebbe",
                country="Uganda",
            )
            session.add(prop)
            await session.commit()
    yield "prop_khotels_entebbe"


@pytest.mark.asyncio
async def test_scenario_1_third_party_booker_and_split_folio_routing(setup_test_property):
    """Client X (UNDP) books and pays for accommodation & breakfast for Client Y (Dr. Evelyn Mugabe).
    Dr. Evelyn's personal bar and laundry extras route automatically to Folio B to eliminate refunds.
    """
    prop_id = setup_test_property
    stay_ref = "TEST-RES-CLIENT-X-Y-001"

    async with session_scope() as session:
        # Clean any previous test charges for this stay_ref
        await session.execute(delete(FolioChargeRecordORM).where(FolioChargeRecordORM.stay_ref == stay_ref))
        await session.commit()

        # 1. Setup stay in OtaBookingLogORM
        stmt = select(OtaBookingLogORM).where(OtaBookingLogORM.ota_confirmation_no == stay_ref)
        res = await session.execute(stmt)
        existing = res.scalars().first()
        if not existing:
            stay = OtaBookingLogORM(
                id=f"ota_{stay_ref.lower()}",
                property_id=prop_id,
                source_channel="direct_corporate",
                ota_confirmation_no=stay_ref,
                guest_name="Dr. Evelyn Mugabe",
                check_in_date="2026-11-15",
                check_out_date="2026-11-18",
                room_type_name="Deluxe Lake View",
                payout_total_usd=450.0,
                raw_email_subject="UNDP Corporate Booking for Dr. Evelyn Mugabe",
                raw_email_snippet="[Room: 204] [Business Date: 2026-11-15]",
            )
            session.add(stay)
            await session.commit()

        # 2. Configure pre-authorized billing instructions:
        # Booker (UNDP) covers accommodation and breakfast; guest covers bar and laundry.
        res_rules = await HotelDomainService.set_stay_billing_instructions(
            session=session,
            property_id=prop_id,
            stay_ref=stay_ref,
            booker_name="UNDP Uganda (Client X)",
            covered_by_booker=["accommodation", "breakfast", "airport_transfer"],
            covered_by_guest=["beverage_alcohol", "laundry", "spa_healthclub", "incidentals"],
            rate_suppressed=False,
        )
        assert res_rules["status"] == "success"

        # 3. Post Accommodation charge with folio_type="auto"
        chg_room = await HotelDomainService.post_folio_charge(
            session=session,
            property_id=prop_id,
            stay_ref=stay_ref,
            guest_name="Dr. Evelyn Mugabe",
            room_number="204",
            folio_type="auto",
            department="accommodation",
            description="Deluxe Room Night 1",
            amount_usd=150.0,
            billing_category="accommodation",
        )
        assert chg_room["folio_type"] == "master"
        assert chg_room["payment_status"] == "billed_to_company"

        # 4. Post Breakfast charge with folio_type="auto"
        chg_bf = await HotelDomainService.post_folio_charge(
            session=session,
            property_id=prop_id,
            stay_ref=stay_ref,
            guest_name="Dr. Evelyn Mugabe",
            room_number="204",
            folio_type="auto",
            department="f_and_b",
            description="Chef's Buffet Breakfast",
            amount_usd=20.0,
            billing_category="breakfast",
        )
        assert chg_bf["folio_type"] == "master"
        assert chg_bf["payment_status"] == "billed_to_company"

        # 5. Post Personal Bar Drinks with folio_type="auto"
        chg_bar = await HotelDomainService.post_folio_charge(
            session=session,
            property_id=prop_id,
            stay_ref=stay_ref,
            guest_name="Dr. Evelyn Mugabe",
            room_number="204",
            folio_type="auto",
            department="bar",
            description="2x Tanqueray & Tonic - Terrace Bar",
            amount_usd=14.0,
            billing_category="beverage_alcohol",
        )
        assert chg_bar["folio_type"] == "personal"
        assert chg_bar["payment_status"] == "pending"

        # 6. Post Personal Express Laundry with folio_type="auto"
        chg_laundry = await HotelDomainService.post_folio_charge(
            session=session,
            property_id=prop_id,
            stay_ref=stay_ref,
            guest_name="Dr. Evelyn Mugabe",
            room_number="204",
            folio_type="auto",
            department="laundry",
            description="Express Laundry: 2 Shirts & 1 Blazer",
            amount_usd=18.0,
            billing_category="laundry",
        )
        assert chg_laundry["folio_type"] == "personal"
        assert chg_laundry["payment_status"] == "pending"

        # 7. Check Dual Folio Ledger
        ledger = await HotelDomainService.get_split_folios(
            session=session,
            property_id=prop_id,
            stay_ref=stay_ref,
            is_guest_facing=True,
        )

        master_total = ledger["master_folio"]["total_usd"]
        personal_due = ledger["personal_folio"]["balance_due_usd"]

        assert master_total == 170.0  # $150 room + $20 breakfast
        assert personal_due == 32.0   # $14 bar + $18 laundry
        # Guest is never asked to pay the $170 company-covered total, preventing double-billing


@pytest.mark.asyncio
async def test_scenario_2_hybrid_conference_and_non_resident_day_delegates(setup_test_property):
    """Company pays for 40 delegates: 20 residents and 20 non-resident day delegates ('outpatients').
    Day delegates have DDR conference package billed to master, but personal à la carte extras
    and gym walk-ins require instant settlement.
    """
    prop_id = setup_test_property
    day_del_ref = "CONF-DDR-014"

    async with session_scope() as session:
        # Clean previous charges for this delegate
        await session.execute(delete(FolioChargeRecordORM).where(FolioChargeRecordORM.stay_ref == day_del_ref))
        await session.commit()

        # 1. Day delegate account setup
        day_rules = await HotelDomainService.set_stay_billing_instructions(
            session=session,
            property_id=prop_id,
            stay_ref=day_del_ref,
            booker_name="WHO Africa Regional Summit (Master Conf)",
            covered_by_booker=["conference_ddr", "buffet_lunch"],
            covered_by_guest=["beverage_alcohol", "a_la_carte_dinner"],
            is_non_resident_delegate=True,
        )
        assert day_rules["instructions"]["is_non_resident_delegate"] is True

        # 2. Post DDR Conference Package charge (covers hall, coffee breaks, conference lunch)
        ddr_chg = await HotelDomainService.post_folio_charge(
            session=session,
            property_id=prop_id,
            stay_ref=day_del_ref,
            guest_name="Delegate Jane Okello",
            room_number="CONF-DDR-014",
            folio_type="auto",
            department="conference",
            description="Full-Day Conference DDR Package (Tea & Buffet Lunch)",
            amount_usd=45.0,
            billing_category="conference_ddr",
            is_non_resident=True,
        )
        assert ddr_chg["folio_type"] == "master"
        assert ddr_chg["payment_status"] == "billed_to_company"
        assert ddr_chg["is_non_resident"] is True

        # 3. Delegate orders out-of-package premium à la carte steak at dinner
        extra_chg = await HotelDomainService.post_folio_charge(
            session=session,
            property_id=prop_id,
            stay_ref=day_del_ref,
            guest_name="Delegate Jane Okello",
            room_number="CONF-DDR-014",
            folio_type="auto",
            department="f_and_b",
            description="Out-of-Package: Grilled Ribeye Steak & Glass of Merlot",
            amount_usd=30.0,
            billing_category="a_la_carte_dinner",
            is_non_resident=True,
        )
        assert extra_chg["folio_type"] == "personal"
        assert extra_chg["payment_status"] == "pending"

        # 4. Health Club / Gym Walk-in Account
        gym_ref = "HEALTHCLUB-PASS-003"
        await session.execute(delete(FolioChargeRecordORM).where(FolioChargeRecordORM.stay_ref == gym_ref))
        await session.commit()

        gym_chg = await HotelDomainService.post_folio_charge(
            session=session,
            property_id=prop_id,
            stay_ref=gym_ref,
            guest_name="Walk-in Member Patrick Kato",
            room_number="GYM-PASS-03",
            folio_type="personal",
            department="spa",
            description="Health Club & Pool Full-Day Pass",
            amount_usd=15.0,
            billing_category="spa_healthclub",
            is_non_resident=True,
        )
        assert gym_chg["amount_usd"] == 15.0
        assert gym_chg["is_non_resident"] is True

        # Settle the gym charge instantly via Mobile Money
        settle_res = await HotelDomainService.settle_folio_charge(
            session=session,
            property_id=prop_id,
            charge_id=gym_chg["charge_id"],
            payment_method="paid_momo",
            payment_reference="MOMO-GYM-9812",
            cashier_pin="1234",
        )
        assert settle_res["payment_status"] == "paid_momo"


@pytest.mark.asyncio
async def test_scenario_3_tour_operator_rate_suppression_and_confidential_tariff(setup_test_property):
    """Tour company (Matoke Tours) brings safari tourists with wholesale contracted room rate ($110).
    The tourist's Digital PWA hides the wholesale rate ('Included in Safari Package'), but displays
    itemized retail prices for personal extras (bar, laundry). Internal accounts retains the true $110 rate.
    """
    prop_id = setup_test_property
    stay_ref = "MATOKE-SAFARI-VOUCHER-884"

    async with session_scope() as session:
        # Clean previous charges for this stay_ref
        await session.execute(delete(FolioChargeRecordORM).where(FolioChargeRecordORM.stay_ref == stay_ref))
        await session.commit()

        # 1. Setup Tour Operator Booking with Rate Suppression
        await HotelDomainService.set_stay_billing_instructions(
            session=session,
            property_id=prop_id,
            stay_ref=stay_ref,
            booker_name="Matoke Tours Ltd",
            covered_by_booker=["accommodation", "breakfast", "dinner"],
            covered_by_guest=["beverage_alcohol", "laundry", "spa_healthclub"],
            rate_suppressed=True,
            tour_operator_voucher="Voucher #MT-884-2026",
        )

        # 2. Post Wholesale Contract Room Rate ($110)
        await HotelDomainService.post_folio_charge(
            session=session,
            property_id=prop_id,
            stay_ref=stay_ref,
            guest_name="Sarah & Michael Jenkins",
            room_number="301",
            folio_type="master",
            department="accommodation",
            description="Deluxe Double Room (Wholesale Net B2B Contract Rate)",
            amount_usd=110.0,
            rate_suppressed=True,
        )

        # 3. Post Personal Extras (Tourist orders gin tonic at pool bar)
        await HotelDomainService.post_folio_charge(
            session=session,
            property_id=prop_id,
            stay_ref=stay_ref,
            guest_name="Sarah & Michael Jenkins",
            room_number="301",
            folio_type="personal",
            department="bar",
            description="2x Uganda Waragi & Tonic - Pool Bar",
            amount_usd=8.0,
            rate_suppressed=False,
        )

        # 4. Check Guest-Facing View (Digital PWA)
        guest_ledger = await HotelDomainService.get_split_folios(
            session=session,
            property_id=prop_id,
            stay_ref=stay_ref,
            is_guest_facing=True,
        )
        assert guest_ledger["rate_suppressed"] is True
        assert guest_ledger["tour_operator_voucher"] == "Voucher #MT-884-2026"
        master_charges = guest_ledger["master_folio"]["charges"]
        assert len(master_charges) == 1
        # The tourist sees "Included in Tour Package", NOT $110.00
        assert master_charges[0]["amount_usd_display"] == "Included in Tour Package"
        assert master_charges[0]["amount_ugx_display"] == "Prepaid by Tour Operator"
        assert "Confidential Tour Package Voucher" in master_charges[0]["description"]

        # But personal extras are transparent with their exact retail price
        personal_charges = guest_ledger["personal_folio"]["charges"]
        assert len(personal_charges) == 1
        assert personal_charges[0]["amount_usd"] == 8.0
        assert personal_charges[0]["amount_usd_display"] == 8.0

        # 5. Check Internal Staff / Accounts View
        internal_ledger = await HotelDomainService.get_split_folios(
            session=session,
            property_id=prop_id,
            stay_ref=stay_ref,
            is_guest_facing=False,
        )
        # Staff and accounts see the actual contract rate for corporate reconciliation
        assert internal_ledger["master_folio"]["total_usd"] == 110.0
        assert internal_ledger["master_folio"]["charges"][0]["amount_usd_display"] == 110.0


@pytest.mark.asyncio
async def test_scenario_4_itemized_tax_invoice_generation_and_printing(setup_test_property):
    """Generate and verify the certified, print-ready A4 Tax Invoice HTML with
    dual-currency amounts (USD and UGX), 18% VAT, and fiscal compliance markings.
    """
    prop_id = setup_test_property
    stay_ref = "INV-TEST-778811"

    async with session_scope() as session:
        # Clean previous charges for this stay_ref
        await session.execute(delete(FolioChargeRecordORM).where(FolioChargeRecordORM.stay_ref == stay_ref))
        await session.commit()

        # Create sample stay if not exists
        stmt = select(OtaBookingLogORM).where(OtaBookingLogORM.ota_confirmation_no == stay_ref)
        res = await session.execute(stmt)
        stay = res.scalars().first()
        if not stay:
            stay = OtaBookingLogORM(
                id=f"ota_{stay_ref.lower()}",
                property_id=prop_id,
                source_channel="direct_web",
                ota_confirmation_no=stay_ref,
                guest_name="Prof. David Mwangi",
                check_in_date="2026-11-10",
                check_out_date="2026-11-12",
                room_type_name="Executive Lake View Suite",
                payout_total_usd=280.0,
                raw_email_subject="Direct Website Reservation",
                raw_email_snippet="[Room: 402] [Business Date: 2026-11-10]",
            )
            session.add(stay)
            await session.commit()

        # Post itemized charges
        await HotelDomainService.post_folio_charge(
            session=session,
            property_id=prop_id,
            stay_ref=stay_ref,
            guest_name="Prof. David Mwangi",
            room_number="402",
            folio_type="personal",
            department="accommodation",
            description="Executive Suite Night 1",
            amount_usd=140.0,
        )
        await HotelDomainService.post_folio_charge(
            session=session,
            property_id=prop_id,
            stay_ref=stay_ref,
            guest_name="Prof. David Mwangi",
            room_number="402",
            folio_type="personal",
            department="f_and_b",
            description="Terrace Restaurant: Grilled Tilapia & Fresh Juice",
            amount_usd=25.0,
        )
        await HotelDomainService.post_folio_charge(
            session=session,
            property_id=prop_id,
            stay_ref=stay_ref,
            guest_name="Prof. David Mwangi",
            room_number="402",
            folio_type="personal",
            department="laundry",
            description="Express Laundry: 2 Shirts",
            amount_usd=12.0,
        )

        # Generate HTML Invoice
        invoice_html = await HotelDomainService.generate_itemized_tax_invoice_html(
            session=session,
            property_id=prop_id,
            stay_ref=stay_ref,
            folio_target="all",
            is_guest_facing=True,
        )

        assert "KHOTELS ENTEBBE" in invoice_html
        assert "Plot 35 Portal Road, Entebbe, Uganda" in invoice_html
        assert "1004829103" in invoice_html
        assert "VAT-UG-78391" in invoice_html
        assert "Prof. David Mwangi" in invoice_html
        assert "#402" in invoice_html
        assert "Executive Suite Night 1" in invoice_html
        assert "Grilled Tilapia" in invoice_html
        assert "Express Laundry" in invoice_html
        assert "VAT (18% Included)" in invoice_html
        assert "Alice Namubiru" in invoice_html
        assert "window.print()" in invoice_html


@pytest.mark.asyncio
async def test_fastapi_invoice_and_routing_endpoints():
    """Verify the REST API endpoints for fetching invoices and updating routing rules."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        # Test routing rules endpoint
        res_rules = await ac.post(
            "/api/properties/prop_khotels_entebbe/folios/stay_usaid_conf_2026/routing-rules",
            json={
                "booker_name": "USAID Uganda Mission",
                "covered_by_booker": ["accommodation", "breakfast", "conference_ddr"],
                "covered_by_guest": ["beverage_alcohol", "laundry", "spa_healthclub"],
                "rate_suppressed": False,
                "tour_operator_voucher": None,
                "is_non_resident_delegate": False,
            },
        )
        assert res_rules.status_code == 200
        d_rules = res_rules.json()
        assert d_rules["status"] == "success"
        assert d_rules["instructions"]["booker_name"] == "USAID Uganda Mission"

        # Test invoice HTML endpoint
        res_inv = await ac.get(
            "/api/properties/prop_khotels_entebbe/folios/stay_usaid_conf_2026/invoice?folio=all"
        )
        assert res_inv.status_code == 200
        assert "text/html" in res_inv.headers["content-type"]
        assert "KHOTELS ENTEBBE" in res_inv.text
        assert "TAX INVOICE" in res_inv.text


@pytest.mark.asyncio
async def test_direct_self_paying_guest_hides_sponsor_and_routes_auto_charges_to_guest_folio(
    setup_test_property,
):
    """A self-paying direct guest without corporate billing instructions must have has_sponsor=False,
    billing_mode='direct', auto-routed charges kept on their stay ledger (personal), and no sponsor labels."""
    prop_id = setup_test_property
    stay_ref = "DIRECT-SELF-PAY-901"

    async with session_scope() as session:
        await session.execute(delete(FolioChargeRecordORM).where(FolioChargeRecordORM.stay_ref == stay_ref))
        await session.execute(delete(OtaBookingLogORM).where(OtaBookingLogORM.ota_confirmation_no == stay_ref))
        await session.commit()

        stay = OtaBookingLogORM(
            id=f"ota_{stay_ref.lower()}",
            property_id=prop_id,
            source_channel="direct_booking",
            ota_confirmation_no=stay_ref,
            guest_name="Claire Nakamya",
            check_in_date="2026-11-20",
            check_out_date="2026-11-22",
            room_type_name="Lakefront Terrace Suite",
            payout_total_usd=440.0,
            raw_email_subject="Direct Leisure Booking",
            raw_email_snippet="[Room: 305]",
        )
        session.add(stay)
        await session.commit()

        rules = await HotelDomainService.get_stay_billing_instructions(session, prop_id, stay_ref)
        assert rules["has_sponsor"] is False
        assert rules["billing_mode"] == "direct"
        assert rules["covered_by_booker"] == []
        assert rules["booker_name"] is None

        chg_bf = await HotelDomainService.post_folio_charge(
            session=session,
            property_id=prop_id,
            stay_ref=stay_ref,
            guest_name="Claire Nakamya",
            room_number="305",
            folio_type="auto",
            department="breakfast",
            description="Lakeview Breakfast for Two",
            amount_usd=35.0,
        )
        assert chg_bf["folio_type"] == "personal"
        assert chg_bf["payment_status"] == "pending"

        ledger = await HotelDomainService.get_split_folios(
            session=session,
            property_id=prop_id,
            stay_ref=stay_ref,
            is_guest_facing=True,
        )
        assert ledger["has_sponsor"] is False
        assert ledger["billing_mode"] == "direct"
        assert ledger["master_folio"]["total_usd"] == 0.0
        assert ledger["personal_folio"]["balance_due_usd"] == 35.0

        inv_html = await HotelDomainService.generate_itemized_tax_invoice_html(
            session=session,
            property_id=prop_id,
            stay_ref=stay_ref,
            folio_target="all",
            is_guest_facing=True,
        )
        assert "Account Settlement" in inv_html
        assert "Claire Nakamya (Direct Settlement)" in inv_html
        assert "Bill-To Entity / Sponsor" not in inv_html


@pytest.mark.asyncio
async def test_seed_and_reset_demo_queue_integrates_all_modern_models_and_resets_mutated_state(
    setup_test_property,
):
    """Seeding (reset=False) and Resetting Demo Queue (reset=True) must both include current
    billing routing rules, rate suppression, facility packages, durable CaseORM records,
    housekeeping metadata, flights, folios, service chat, and target property isolation."""
    from datetime import datetime, timezone
    from app.hotel_models import (
        FlightArrivalTrackingORM,
        HotelFacilityPackageORM,
        HotelServiceChatMessageORM,
        RoomHousekeepingStatusORM,
        ShiftHandoverLogORM,
    )
    from app.state_schema import CaseORM

    prop_id = setup_test_property

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        # 1. Seed sample data for default property (reset=False)
        res_seed = await ac.post(f"/api/properties/{prop_id}/seed")
        assert res_seed.status_code == 200
        assert res_seed.json()["property_id"] == prop_id
        assert res_seed.json()["reset"] is False

        # Verify modern fields & links exist across bookings, folios, facilities, and cases
        usaid_folio = (await ac.get(f"/api/properties/{prop_id}/folios/stay_usaid_conf_2026?is_guest_facing=true")).json()
        assert usaid_folio["has_sponsor"] is True
        assert usaid_folio["billing_mode"] == "sponsored"
        assert usaid_folio["billing_instructions"]["booker_name"] == "USAID Uganda Mission"

        wld_folio = (await ac.get(f"/api/properties/{prop_id}/folios/WLD-UK-8821?is_guest_facing=true")).json()
        assert wld_folio["has_sponsor"] is True
        assert wld_folio["billing_mode"] == "tour_package"
        assert wld_folio["rate_suppressed"] is True

        direct_folio = (await ac.get(f"/api/properties/{prop_id}/folios/DIRECT-SELF-PAY-901?is_guest_facing=true")).json()
        assert direct_folio["has_sponsor"] is False
        assert direct_folio["billing_mode"] == "direct"

        # 2. Simulate demo mutations across flights, housekeeping, folio settlement, and shift handover
        async with session_scope() as session:
            fl = await session.get(FlightArrivalTrackingORM, "flight_ebb_qr1383")
            assert fl is not None
            fl.stay_ref = "hcase_khotels_sarah_almansoor"
            fl.guest_name = "Dr. Sarah Al-Mansoor"
            fl.status = "chauffeur_dispatched"

            hk_104 = await session.get(RoomHousekeepingStatusORM, f"hk_{prop_id}_104")
            assert hk_104 is not None
            assert hk_104.floor == 1
            assert hk_104.bed_configuration
            assert hk_104.amenities_summary
            hk_104.status = "ready_for_checkin"
            hk_104.is_priority_rush = False

            chg_03 = await session.get(FolioChargeRecordORM, "folio_chg_03")
            assert chg_03 is not None
            chg_03.payment_status = "paid_momo"

            sh_02 = await session.get(ShiftHandoverLogORM, "shift_handover_02")
            assert sh_02 is not None
            sh_02.is_signed = True
            sh_02.night_audit_status = "closed_verified"

            facs = (
                await session.execute(
                    select(HotelFacilityPackageORM).where(HotelFacilityPackageORM.property_id == prop_id)
                )
            ).scalars().all()
            assert len(facs) >= 6

            case_usaid = await session.get(CaseORM, "stay_usaid_conf_2026")
            assert case_usaid is not None
            chat_msg = await session.get(HotelServiceChatMessageORM, "schat_moreau_01")
            assert chat_msg is not None
            await session.commit()

        # 3. Call Reset Demo Queue (?reset=true) and verify ALL demo models are restored cleanly
        res_reset = await ac.post(f"/api/properties/{prop_id}/seed?reset=true")
        assert res_reset.status_code == 200
        assert res_reset.json()["reset"] is True

        today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        async with session_scope() as session:
            fl_after = await session.get(FlightArrivalTrackingORM, "flight_ebb_qr1383")
            assert fl_after.stay_ref == "stay_usaid_conf_2026"
            assert fl_after.guest_name == "Dr. Evelyn Mugabe"
            assert fl_after.status == "landed"

            hk_after = await session.get(RoomHousekeepingStatusORM, f"hk_{prop_id}_104")
            assert hk_after.status == "vacant_dirty"
            assert hk_after.is_priority_rush is True

            chg_after = await session.get(FolioChargeRecordORM, "folio_chg_03")
            assert chg_after.payment_status == "pending"

            sh_after = await session.get(ShiftHandoverLogORM, "shift_handover_02")
            assert sh_after.is_signed is False
            assert sh_after.night_audit_status == "open_late_close"

            usaid_bk = await session.get(OtaBookingLogORM, "ota_usaid_conf_2026")
            assert usaid_bk is not None
            assert usaid_bk.check_in_date == today_str
            assert usaid_bk.complimentary_airport_pickup is True

        # 4. Target property slug/id resolution on /seed works for non-default properties
        res_josire = await ac.post("/api/properties/prop_josire_residence/seed?reset=true")
        assert res_josire.status_code == 200
        assert res_josire.json()["property_id"] == "prop_josire_residence"


@pytest.mark.asyncio
async def test_checkout_direct_mice_persistence_and_folio_alias_resolution(setup_test_property) -> None:
    """Direct checkout MICE bookings persist real SSOT stays readable by GET /api/stays and /folios across alias refs."""
    from httpx import ASGITransport, AsyncClient
    from app.fast_api_app import app

    prop_id = setup_test_property
    test_ref = "DIRECT-MICE-08-3486"
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        await ac.post(f"/api/properties/{prop_id}/seed")
        # 1. Record direct MICE checkout deposit
        pay_res = await ac.post(
            f"/api/stays/{test_ref}/record-payment",
            json={
                "property_id": prop_id,
                "amount_paid_usd": 675.0,
                "payment_method": "pos_terminal",
                "reference": "DEP-MICE-TEST",
                "authorized_by": "Direct Guest Checkout",
                "guest_name": "Nile Health Summit Uganda",
                "guest_email": "summit@nilehealth.example",
                "guest_phone": "+256772334455",
                "room_type_name": "Victoria Corporate Conference Package",
                "room_code": "MICE-08",
                "check_in_date": "2026-11-14",
                "check_out_date": "2026-11-14",
                "payout_total_usd": 2250.0,
                "num_adults": 10,
                "pricing_basis": "per_delegate_day",
                "source_channel": "mice_conference",
            },
        )
        assert pay_res.status_code == 200
        pay_data = pay_res.json()
        assert pay_data["status"] == "confirmed"
        assert pay_data["guest_name"] == "Nile Health Summit Uganda"
        assert pay_data["ota_confirmation_no"] == test_ref

        # 2. Verify /hotel/guest follow-up API call GET /api/stays/{ref} now resolves cleanly (200, not 404)
        stay_res = await ac.get(f"/api/stays/{test_ref}?property_id={prop_id}")
        assert stay_res.status_code == 200
        stay = stay_res.json()
        assert stay["guest_name"] == "Nile Health Summit Uganda"
        assert stay["room_type_name"] == "Victoria Corporate Conference Package"
        assert stay["payout_total_usd"] == 2250.0
        assert stay["processing_status"] == "confirmed"
        assert stay["source_channel"] == "mice_conference"

        # 3. Verify checkout HTML does not prefill hardcoded Dr. Evelyn Mugabe & guest HTML has clean Room 104 hint
        chk_html = (await ac.get(f"/hotel/checkout?property_id={prop_id}&ref={test_ref}&room_code=MICE-08&subtotal=2250&deposit=675")).text
        assert 'value="Dr. Evelyn Mugabe"' not in chk_html
        assert 'id="checkoutGuestName"' in chk_html
        assert 'id="checkoutErrorBanner"' in chk_html

        guest_html = (await ac.get(f"/hotel/guest?ref=stay_usaid_conf_2026")).text
        assert "Room 104 • Jenkins" not in guest_html
        assert "Room 104 • Mugabe" not in guest_html
        assert 'id="verifyRoomInput"' in guest_html
        assert 'id="verifyLastNameInput"' in guest_html
        assert 'id="guestActionToastBanner"' in guest_html

        # 4. Verify folio alias resolution: USAID-CONF-2026 returns same seeded charges as stay_usaid_conf_2026
        f_case = (await ac.get(f"/api/properties/{prop_id}/folios/stay_usaid_conf_2026?is_guest_facing=true")).json()
        f_ota = (await ac.get(f"/api/properties/{prop_id}/folios/USAID-CONF-2026?is_guest_facing=true")).json()
        assert len(f_case["personal_folio"]["charges"]) > 0
        assert len(f_ota["personal_folio"]["charges"]) == len(f_case["personal_folio"]["charges"])
        assert f_ota["personal_folio"]["balance_due_usd"] == f_case["personal_folio"]["balance_due_usd"]


@pytest.mark.asyncio
async def test_lifecycle_email_vouchers_receipts_and_rate_suppression(setup_test_property, monkeypatch):
    """End-to-end verification that all lifecycle milestones dispatch honest emails with rate suppression."""
    sent_emails: list[dict] = []

    class _RecordingEmailProvider:
        async def send(
            self,
            to: str,
            subject: str,
            html: str,
            category: str,
            from_email: str | None = None,
            idempotency_key: str | None = None,
            reply_to: str | None = None,
        ) -> str:
            sent_emails.append({
                "to": to,
                "subject": subject,
                "html": html,
                "category": category,
                "from_email": from_email,
                "reply_to": reply_to,
            })
            return f"resend_test_{len(sent_emails)}"

    recorder = _RecordingEmailProvider()
    monkeypatch.setattr("app.adapters.email.get_email_provider", lambda *a, **kw: recorder)
    monkeypatch.setattr("app.services.hotel_email_service.get_email_provider", lambda *a, **kw: recorder)

    prop_id = setup_test_property
    from app.db import session_scope
    from app.services.hotel_domain_service import HotelDomainService

    mice_ref = "DIRECT-MICE-EMAIL-88"
    async with session_scope() as session:
        await session.execute(delete(FolioChargeRecordORM).where(FolioChargeRecordORM.stay_ref == mice_ref))
        await session.execute(delete(OtaBookingLogORM).where(OtaBookingLogORM.ota_confirmation_no == mice_ref))
        await session.execute(delete(OtaBookingLogORM).where(OtaBookingLogORM.tour_operator_voucher == "VOU-AT-991"))
        await session.commit()

    # 1. SSOT Tour Operator stay with rate_suppressed=True dispatches confidential voucher without USD rate leakage
    async with session_scope() as session:
        suppressed_stay = await HotelDomainService.create_stay_ssot(
            session=session,
            property_id=prop_id,
            data={
                "guest_name": "Lady Eleanor Vance",
                "guest_email": "eleanor.vance@codetales.co",
                "check_in_date": "2026-12-01",
                "check_out_date": "2026-12-04",
                "room_type_name": "Presidential Lakefront Villa",
                "source_channel": "tour_operator",
                "payout_total_usd": 1800.0,
                "rate_suppressed": True,
                "tour_operator_voucher": "VOU-AT-991",
            },
        )
        await session.commit()
        suppressed_ref = suppressed_stay.ota_confirmation_no

    assert any(e["category"] == "booking_voucher" and e["to"] == "eleanor.vance@codetales.co" for e in sent_emails)
    v_mail = next(e for e in sent_emails if e["category"] == "booking_voucher" and e["to"] == "eleanor.vance@codetales.co")
    assert "Official Booking Voucher" in v_mail["html"]
    assert "Confidential Tour Package (Prepaid)" in v_mail["html"]
    assert "VOU-AT-991" in v_mail["html"]
    assert "1,800.00" not in v_mail["html"]
    assert v_mail["reply_to"] is not None

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        # 2. Direct checkout record-payment dispatches Official Booking Voucher + deep-link
        mice_ref = "DIRECT-MICE-EMAIL-88"
        pay_res = await ac.post(
            f"/api/stays/{mice_ref}/record-payment",
            json={
                "property_id": prop_id,
                "guest_name": "Kampala MedTech Forum",
                "guest_email": "chair@medtech.ug",
                "guest_phone": "+256772555000",
                "room_type_name": "Victoria Corporate Conference Package",
                "room_code": "MICE-08",
                "check_in_date": "2026-11-18",
                "check_out_date": "2026-11-18",
                "payout_total_usd": 2250.0,
                "amount_paid_usd": 675.0,
                "payment_method": "mtn_momo_stk",
                "reference": "MOMO-MICE-88",
            },
        )
        assert pay_res.status_code == 200
        pay_data = pay_res.json()
        assert pay_data["email_dispatched"] is True
        assert pay_data["email_sent"] is True
        dep_mail = next(e for e in sent_emails if e["category"] == "deposit_receipt" and e["to"] == "chair@medtech.ug")
        assert "Official Booking Voucher" in dep_mail["html"]
        assert "2,250.00" in dep_mail["html"]
        assert "675.00" in dep_mail["html"]
        assert f"/hotel/guest?property_id={prop_id}&ref={mice_ref}" in dep_mail["html"]

        # 3. Walk-in endpoint: real email dispatches walkin_voucher, synthetic @guest.local skips honestly
        w_real = await ac.post(
            "/api/stays/walkin",
            json={
                "property_id": prop_id,
                "guest_name": "Walkin Real Email",
                "guest_email": "walkin.real@codetales.co",
                "total_rate_usd": 210.0,
            },
        )
        assert w_real.status_code == 200
        assert w_real.json()["email_dispatched"] is True
        assert any(e["category"] == "walkin_voucher" and e["to"] == "walkin.real@codetales.co" for e in sent_emails)

        w_synth = await ac.post(
            "/api/stays/walkin",
            json={
                "property_id": prop_id,
                "guest_name": "Walkin No Email",
                "guest_email": "walkin.anon@guest.local",
                "total_rate_usd": 180.0,
            },
        )
        assert w_synth.status_code == 200
        assert w_synth.json()["email_dispatched"] is False

        # 4. Pre-arrival digital check-in dispatches confirmation email
        chk_res = await ac.post(
            f"/api/stays/{mice_ref}/checkin",
            json={
                "property_id": prop_id,
                "flight_number": "KQ412",
                "flight_eta": "2026-11-18 14:30",
                "dietary_preferences": ["Vegetarian"],
            },
        )
        assert chk_res.status_code == 200
        assert chk_res.json()["email_dispatched"] is True
        assert any(e["category"] == "checkin_pre_arrival" and e["to"] == "chair@medtech.ug" for e in sent_emails)

        # 5. Front-desk check-in dispatches welcome email, STK folio settlement sends exactly 1 receipt, check-out sends itemized statement
        fd_in = await ac.post(f"/api/properties/{prop_id}/stays/{mice_ref}/check-in")
        assert fd_in.status_code == 200
        assert fd_in.json()["email_dispatched"] is True
        assert any(e["category"] == "checkin_front_desk" and e["to"] == "chair@medtech.ug" for e in sent_emails)

        before_stk_count = sum(1 for e in sent_emails if e["category"] == "payment_receipt" and e["to"] == "chair@medtech.ug")
        async with session_scope() as session:
            chg = await HotelDomainService.post_folio_charge(
                session=session,
                property_id=prop_id,
                stay_ref=mice_ref,
                guest_name="Kampala MedTech Forum",
                room_number="108",
                folio_type="personal",
                department="f_and_b",
                description="Espresso Coffee Service",
                amount_usd=18.0,
            )
            charge_id = chg["charge_id"]
            stk = await HotelDomainService.initiate_stk_push(
                session=session,
                property_id=prop_id,
                phone="+256772555000",
                amount_ugx=68000,
                amount_usd=18.0,
                provider="mtn",
                stay_ref=mice_ref,
                folio_charge_id=charge_id,
            )
            stk_status = await HotelDomainService.check_stk_push_status(
                session=session,
                property_id=prop_id,
                transaction_reference=stk["transaction_reference"],
                auto_complete=True,
                simulate_approval_after_seconds=0,
            )
            assert stk_status["is_settled"] is True
            assert stk_status["email_dispatched"] is True

        after_stk_count = sum(1 for e in sent_emails if e["category"] == "payment_receipt" and e["to"] == "chair@medtech.ug")
        assert after_stk_count - before_stk_count == 1  # Exactly 1 receipt, not duplicate!

        # 6. Front-desk check-out dispatches itemized statement email
        fd_out = await ac.post(f"/api/properties/{prop_id}/stays/{mice_ref}/check-out")
        assert fd_out.status_code == 200, fd_out.text
        assert fd_out.json()["email_dispatched"] is True
        stmt_mail = next(e for e in sent_emails if e["category"] == "checkout_folio_statement" and e["to"] == "chair@medtech.ug")
        assert "Tax Invoice" in stmt_mail["html"] or "Folio Statement" in stmt_mail["html"]
        assert "Espresso Coffee Service" in stmt_mail["html"]


@pytest.mark.asyncio
async def test_multi_property_invoice_isolation_production_pin_gate_and_blank_payment_inputs(monkeypatch):
    """Category 1 regression checks:
    1. Multi-property tax invoice renders custom property branding/wire/codes/signatory with zero KHotels/Alice leak.
    2. Production environment rejects hardcoded demo PIN '1234' while accepting staff.pin_code and internal override.
    3. /hotel/checkout and /hotel/guest do not pre-fill dummy card/phone values.
    """
    from app.hotel_models import (
        HotelOperationalPolicyORM,
        HotelPaymentLinkORM,
        HotelPaymentSubmissionORM,
        HotelPaymentTransactionORM,
        HotelPropertyConfigORM,
        HotelStaffORM,
    )
    from app.settings import get_settings

    custom_prop_id = "prop_serena_test_iso"
    stay_ref = "SERENA-ISO-TAX-01"
    staff_id = "staff_sarah_serena_iso"

    async with session_scope() as session:
        await session.execute(delete(HotelPaymentSubmissionORM).where(HotelPaymentSubmissionORM.property_id == custom_prop_id))
        await session.execute(delete(HotelPaymentLinkORM).where(HotelPaymentLinkORM.property_id == custom_prop_id))
        await session.execute(delete(HotelPaymentTransactionORM).where(HotelPaymentTransactionORM.property_id == custom_prop_id))
        await session.execute(delete(HotelPaymentSubmissionORM).where(HotelPaymentSubmissionORM.property_id == custom_prop_id))
        await session.execute(delete(HotelPaymentLinkORM).where(HotelPaymentLinkORM.property_id == custom_prop_id))
        await session.execute(delete(HotelPaymentTransactionORM).where(HotelPaymentTransactionORM.property_id == custom_prop_id))
        await session.execute(delete(FolioChargeRecordORM).where(FolioChargeRecordORM.property_id == custom_prop_id))
        await session.execute(delete(OtaBookingLogORM).where(OtaBookingLogORM.property_id == custom_prop_id))
        await session.execute(delete(HotelStaffORM).where(HotelStaffORM.property_id == custom_prop_id))
        await session.execute(delete(HotelOperationalPolicyORM).where(HotelOperationalPolicyORM.property_id == custom_prop_id))
        await session.execute(delete(HotelPropertyConfigORM).where(HotelPropertyConfigORM.property_id == custom_prop_id))
        await session.execute(delete(PropertyORM).where(PropertyORM.id == custom_prop_id))
        await session.commit()

        base_prop = await session.get(PropertyORM, "prop_khotels_entebbe")
        company_id = base_prop.company_id if base_prop else "comp_khotels"

        session.add(
            PropertyORM(
                id=custom_prop_id,
                company_id=company_id,
                name="Serena Kampala Test Hotel",
                slug="serena_kampala_test_iso",
                address="Kintu Road, Nakasero, Kampala",
                concierge_name="Sarah Kigozi",
            )
        )
        await session.flush()
        session.add(
            HotelPropertyConfigORM(
                id=f"cfg_{custom_prop_id}",
                property_id=custom_prop_id,
                from_email="concierge@serenakampala.test",
                whatsapp_number="+256 752 200300",
                bank_wire_details="Bank: Centenary Bank | Swift: CERBUGKA | Account: 3100099881",
            )
        )
        session.add(
            HotelOperationalPolicyORM(
                id=f"pol_{custom_prop_id}",
                property_id=custom_prop_id,
                momo_merchant_code="418002",
                airtel_merchant_code="SERENA",
                usd_to_ugx_rate=3720.0,
            )
        )
        session.add(
            HotelStaffORM(
                id=staff_id,
                property_id=custom_prop_id,
                name="Sarah Kigozi",
                role="Front Office Manager",
                tier=2,
                email="sarah@serenakampala.test",
                pin_code="8642",
                is_active=True,
                is_on_duty=True,
            )
        )
        session.add(
            OtaBookingLogORM(
                id="ota_serena_iso_01",
                property_id=custom_prop_id,
                source_channel="direct_booking",
                ota_confirmation_no=stay_ref,
                guest_name="Grace Kyomuhendo",
                raw_email_subject="Direct Suite Booking",
                raw_email_snippet="[Room: 512]",
                check_in_date="2026-11-18",
                check_out_date="2026-11-20",
                room_type_name="Diplomatic Garden Suite",
                payout_total_usd=650.0,
            )
        )
        await session.commit()

        chg = await HotelDomainService.post_folio_charge(
            session=session,
            property_id=custom_prop_id,
            stay_ref=stay_ref,
            guest_name="Grace Kyomuhendo",
            room_number="512",
            folio_type="personal",
            department="f_and_b",
            description="Garden Terrace Dinner",
            amount_usd=65.0,
        )
        chg2 = await HotelDomainService.post_folio_charge(
            session=session,
            property_id=custom_prop_id,
            stay_ref=stay_ref,
            guest_name="Grace Kyomuhendo",
            room_number="512",
            folio_type="personal",
            department="spa_healthclub",
            description="Spa Treatment",
            amount_usd=45.0,
        )

        invoice_html = await HotelDomainService.generate_itemized_tax_invoice_html(
            session=session,
            property_id=custom_prop_id,
            stay_ref=stay_ref,
            folio_target="all",
            is_guest_facing=True,
        )
        assert "SERENA KAMPALA TEST HOTEL" in invoice_html
        assert "Kintu Road, Nakasero, Kampala" in invoice_html
        assert "418002" in invoice_html
        assert "SERENA" in invoice_html
        assert "Centenary Bank" in invoice_html
        assert "Sarah Kigozi" in invoice_html
        assert "KHOTELS ENTEBBE" not in invoice_html
        assert "619420" not in invoice_html
        assert "Alice Namubiru" not in invoice_html
        assert "1004829103" not in invoice_html

        monkeypatch.setenv("ENVIRONMENT", "production")
        monkeypatch.setenv("AUTH_DISABLED", "false")
        monkeypatch.setenv("ARTIFACTS_BUCKET", "test-artifacts-bucket")
        monkeypatch.setenv("MEDIA_PROVIDER", "gcs")
        monkeypatch.setenv("MEDIA_BUCKET", "test-media-bucket")
        get_settings.cache_clear()
        try:
            with pytest.raises(ValueError, match="Invalid cashier authorization PIN"):
                await HotelDomainService.settle_folio_charge(
                    session=session,
                    property_id=custom_prop_id,
                    charge_id=chg["charge_id"],
                    payment_method="paid_cash",
                    cashier_staff_id=staff_id,
                    cashier_pin="1234",
                )

            ok_pin_res = await HotelDomainService.settle_folio_charge(
                session=session,
                property_id=custom_prop_id,
                charge_id=chg["charge_id"],
                payment_method="paid_cash",
                cashier_staff_id=staff_id,
                cashier_pin="8642",
            )
            assert ok_pin_res["cashier_pin_verified"] is True

            ok_override_res = await HotelDomainService.settle_folio_charge(
                session=session,
                property_id=custom_prop_id,
                charge_id=chg2["charge_id"],
                payment_method="paid_mtn_stk",
                cashier_staff_id=staff_id,
                cashier_pin=None,
                pin_verified_override=True,
            )
            assert ok_override_res["cashier_pin_verified"] is True
        finally:
            monkeypatch.delenv("ENVIRONMENT", raising=False)
            monkeypatch.delenv("AUTH_DISABLED", raising=False)
            monkeypatch.delenv("ARTIFACTS_BUCKET", raising=False)
            monkeypatch.delenv("MEDIA_PROVIDER", raising=False)
            monkeypatch.delenv("MEDIA_BUCKET", raising=False)
            get_settings.cache_clear()

        await session.execute(delete(HotelPaymentSubmissionORM).where(HotelPaymentSubmissionORM.property_id == custom_prop_id))
        await session.execute(delete(HotelPaymentLinkORM).where(HotelPaymentLinkORM.property_id == custom_prop_id))
        await session.execute(delete(HotelPaymentTransactionORM).where(HotelPaymentTransactionORM.property_id == custom_prop_id))
        await session.execute(delete(FolioChargeRecordORM).where(FolioChargeRecordORM.property_id == custom_prop_id))
        await session.execute(delete(OtaBookingLogORM).where(OtaBookingLogORM.property_id == custom_prop_id))
        await session.execute(delete(HotelStaffORM).where(HotelStaffORM.property_id == custom_prop_id))
        await session.execute(delete(HotelOperationalPolicyORM).where(HotelOperationalPolicyORM.property_id == custom_prop_id))
        await session.execute(delete(HotelPropertyConfigORM).where(HotelPropertyConfigORM.property_id == custom_prop_id))
        await session.execute(delete(PropertyORM).where(PropertyORM.id == custom_prop_id))
        await session.commit()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        co_res = await ac.get("/hotel/checkout?property_id=prop_khotels_entebbe")
        assert co_res.status_code == 200
        assert 'value="4242' not in co_res.text
        assert 'value="12/28"' not in co_res.text
        assert 'value="882"' not in co_res.text

        gu_res = await ac.get("/hotel/guest?property_id=prop_khotels_entebbe")
        assert gu_res.status_code == 200
        assert 'value="0772123456"' not in gu_res.text




