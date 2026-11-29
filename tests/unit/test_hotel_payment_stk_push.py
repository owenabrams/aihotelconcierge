"""Unit tests for KHotels betPawa-style Mobile Money STK Push Gateway & POS Slip Settlement:
1. Automated STK Push initiation (MTN MoMo & Airtel Money phone normalization & auto-detection).
2. STK Push real-time status polling & deterministic simulated approval.
3. Automated folio charge settlement when STK Push is confirmed.
4. Reservation allotment guarantee & stay confirmation via STK Push.
5. ABSA Bank & Equity Bank POS Terminal slip capture & 2FA Cashier PIN verification.
6. MTN MoMo Merchant Code (619420) & Airtel Money Merchant Code (KHOTELS) recording.
7. Front-end HTML verification for checkout & ops cockpit gateways.
"""

import pytest
import uuid
from httpx import ASGITransport, AsyncClient

from app.db import create_all_tables, session_scope
from app.fast_api_app import app
from app.hotel_models import FolioChargeRecordORM, HotelOperationalPolicyORM, HotelStkPushTransactionORM, OtaBookingLogORM
from app.hotel_seed import ensure_hotel_seed_data
from app.services.hotel_domain_service import HotelDomainService, get_or_create_operational_policy
from app.settings import get_settings


@pytest.fixture(autouse=True)
async def setup_test_db():
    await create_all_tables()
    settings = get_settings()
    async with session_scope() as session:
        await ensure_hotel_seed_data(session, settings.DEFAULT_COMPANY_ID)
        policy = await get_or_create_operational_policy(session, "prop_khotels_entebbe")
        policy.usd_to_ugx_rate = 3750.0
        policy.momo_merchant_code = "619420"
        policy.airtel_merchant_code = "KHOTELS"
        policy.absa_pos_terminal_id = "ABSA-ENT-01"
        policy.equity_pos_terminal_id = "EQTY-ENT-02"
        policy.stk_push_enabled = True
        await session.commit()


@pytest.mark.asyncio
async def test_stk_push_initiation_mtn_auto_detection():
    """Verify MTN phone number normalisation to +256 and automatic network detection."""
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as ac:
        res = await ac.post(
            "/api/properties/prop_khotels_entebbe/payments/stk-push",
            json={
                "phone": "0772 123 456",
                "amount_usd": 50.0,
                "provider": "auto",
                "stay_ref": "stay_usaid_conf_2026",
                "guest_name": "Dr. Evelyn Mugabe",
            },
        )
        assert res.status_code == 200
        data = res.json()
        assert data["status"] == "pending_pin"
        assert data["provider"] == "MTN"
        assert data["phone"] == "+256772123456"
        assert data["amount_usd"] == 50.0
        assert data["amount_ugx"] == 187500.0  # 50.0 * 3750
        assert data["transaction_reference"].startswith("KH-STK-MTN-")
        assert "619420" in data["prompt_message"]
        assert "*165*3*619420" in data["manual_dial"]


@pytest.mark.asyncio
async def test_stk_push_initiation_airtel_auto_detection():
    """Verify Airtel phone number normalisation and automatic network detection."""
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as ac:
        res = await ac.post(
            "/api/properties/prop_khotels_entebbe/payments/stk-push",
            json={
                "phone": "+256 701 288 345",
                "amount_ugx": 273750.0,
                "provider": "auto",
                "stay_ref": "stay_usaid_conf_2026",
                "guest_name": "David Ochieng",
            },
        )
        assert res.status_code == 200
        data = res.json()
        assert data["status"] == "pending_pin"
        assert data["provider"] == "AIRTEL"
        assert data["phone"] == "+256701288345"
        assert data["amount_usd"] == 73.0  # 273750 / 3750
        assert data["amount_ugx"] == 273750.0
        assert data["transaction_reference"].startswith("KH-STK-AIR-")
        assert "KHOTELS" in data["prompt_message"]
        assert "*185*9*KHOTELS" in data["manual_dial"]


@pytest.mark.asyncio
async def test_stk_push_status_polling_and_simulation():
    """Verify in-flight STK status polling and simulated approval transitions."""
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as ac:
        # 1. Initiate STK push
        init_res = await ac.post(
            "/api/properties/prop_khotels_entebbe/payments/stk-push",
            json={
                "phone": "+256 782 998877",
                "amount_usd": 65.0,
                "provider": "mtn",
            },
        )
        assert init_res.status_code == 200
        tx_ref = init_res.json()["transaction_reference"]

        # 2. Poll status without simulated delay (immediate check)
        status_res = await ac.get(
            f"/api/properties/prop_khotels_entebbe/payments/stk-status/{tx_ref}?auto_complete=false"
        )
        assert status_res.status_code == 200
        s_data = status_res.json()
        assert s_data["status"] == "pending_pin"
        assert s_data["is_settled"] is False

        # 3. Trigger simulated instant approval
        appr_res = await ac.post(
            f"/api/properties/prop_khotels_entebbe/payments/stk-simulate-approve/{tx_ref}"
        )
        assert appr_res.status_code == 200
        a_data = appr_res.json()
        assert a_data["status"] == "completed"
        assert a_data["is_settled"] is True
        assert a_data["completed_at"] is not None


@pytest.mark.asyncio
async def test_stk_push_settles_linked_folio_charge():
    """Verify that an in-house incidental charge is automatically marked settled when STK Push succeeds."""
    async with session_scope() as session:
        charge_id = f"chg_bar_{uuid.uuid4().hex[:6]}"
        chg = FolioChargeRecordORM(
            id=charge_id,
            property_id="prop_khotels_entebbe",
            stay_ref="stay_usaid_conf_2026",
            guest_name="Dr. Evelyn Mugabe",
            room_number="104",
            folio_type="personal",
            department="f_and_b",
            description="Lakefront Sunset Nile Special (x4)",
            amount_usd=20.0,
            amount_ugx=75000.0,
            exchange_rate=3750.0,
            payment_status="pending",
        )
        session.add(chg)
        await session.commit()

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as ac:
        # Initiate STK push tied to this charge
        init_res = await ac.post(
            "/api/properties/prop_khotels_entebbe/payments/stk-push",
            json={
                "phone": "+256 772 443322",
                "amount_ugx": 75000.0,
                "stay_ref": "stay_usaid_conf_2026",
                "folio_charge_id": charge_id,
                "provider": "mtn",
                "channel": "ops_desk",
                "cashier_staff_id": "staff_alice_fo",
                "cashier_pin": "1234",
            },
        )
        assert init_res.status_code == 200
        tx_ref = init_res.json()["transaction_reference"]

        # Simulate PIN approval
        await ac.post(f"/api/properties/prop_khotels_entebbe/payments/stk-simulate-approve/{tx_ref}")

    # Check ORM charge state
    async with session_scope() as session:
        updated_chg = await session.get(FolioChargeRecordORM, charge_id)
        assert updated_chg is not None
        assert updated_chg.payment_status == "paid_mtn_stk"
        assert updated_chg.payment_reference == tx_ref
        assert updated_chg.cashier_pin_verified is True


@pytest.mark.asyncio
async def test_absa_pos_slip_settlement():
    """Verify ABSA Bank POS terminal slip capture with cashier PIN verification."""
    async with session_scope() as session:
        charge_id = f"chg_pos_{uuid.uuid4().hex[:6]}"
        chg = FolioChargeRecordORM(
            id=charge_id,
            property_id="prop_khotels_entebbe",
            stay_ref="stay_usaid_conf_2026",
            guest_name="Dr. Evelyn Mugabe",
            room_number="104",
            folio_type="personal",
            department="accommodation",
            description="Late Checkout Upgrade Fee",
            amount_usd=40.0,
            amount_ugx=150000.0,
            exchange_rate=3750.0,
            payment_status="pending",
        )
        session.add(chg)
        await session.commit()

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as ac:
        res = await ac.post(
            "/api/properties/prop_khotels_entebbe/payments/momo/push",
            json={
                "phone": "+256 701 289345",
                "amount_ugx": 150000.0,
                "stay_ref": "stay_usaid_conf_2026",
                "folio_charge_id": charge_id,
                "provider": "pos_absa",
                "pos_bank": "absa",
                "terminal_id": "ABSA-ENT-01",
                "slip_reference": "ABSA-AUTH-90123",
                "cashier_staff_id": "staff_alice_fo",
                "cashier_pin": "1234",
            },
        )
        assert res.status_code == 200
        data = res.json()
        assert data["status"] == "success"
        assert data["provider"] == "ABSA_POS"
        assert data["transaction_reference"] == "ABSA-AUTH-90123"
        assert "ABSA Bank POS Terminal (ABSA-ENT-01)" in data["message"]

    async with session_scope() as session:
        updated_chg = await session.get(FolioChargeRecordORM, charge_id)
        assert updated_chg is not None
        assert updated_chg.payment_status == "paid_absa_pos"
        assert updated_chg.payment_reference == "ABSA-AUTH-90123"
        assert updated_chg.cashier_pin_verified is True


@pytest.mark.asyncio
async def test_equity_pos_slip_settlement():
    """Verify Equity Bank POS terminal slip capture with cashier PIN verification."""
    async with session_scope() as session:
        charge_id = f"chg_eqty_{uuid.uuid4().hex[:6]}"
        chg = FolioChargeRecordORM(
            id=charge_id,
            property_id="prop_khotels_entebbe",
            stay_ref="stay_usaid_conf_2026",
            guest_name="David Ochieng",
            room_number="105",
            folio_type="personal",
            department="transport",
            description="Airport Express VIP Chauffeur Transfer",
            amount_usd=30.0,
            amount_ugx=112500.0,
            exchange_rate=3750.0,
            payment_status="pending",
        )
        session.add(chg)
        await session.commit()

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as ac:
        res = await ac.post(
            "/api/properties/prop_khotels_entebbe/payments/momo/push",
            json={
                "phone": "+256 752 112233",
                "amount_ugx": 112500.0,
                "stay_ref": "stay_usaid_conf_2026",
                "folio_charge_id": charge_id,
                "provider": "pos_equity",
                "pos_bank": "equity",
                "terminal_id": "EQTY-ENT-02",
                "slip_reference": "EQTY-SLIP-4019",
                "cashier_staff_id": "staff_alice_fo",
                "cashier_pin": "1234",
            },
        )
        assert res.status_code == 200
        data = res.json()
        assert data["status"] == "success"
        assert data["provider"] == "EQUITY_POS"
        assert data["transaction_reference"] == "EQTY-SLIP-4019"
        assert "Equity Bank POS Terminal (EQTY-ENT-02)" in data["message"]

    async with session_scope() as session:
        updated_chg = await session.get(FolioChargeRecordORM, charge_id)
        assert updated_chg is not None
        assert updated_chg.payment_status == "paid_equity_pos"
        assert updated_chg.payment_reference == "EQTY-SLIP-4019"
        assert updated_chg.cashier_pin_verified is True


@pytest.mark.asyncio
async def test_html_render_contains_stk_push_and_pos_rails():
    """Verify that both /hotel/checkout and /hotel/ops render the betPawa STK push and POS options."""
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as ac:
        # 1. Checkout page
        co_res = await ac.get("/hotel/checkout?ref=KH-TEST-99&deposit=58.50")
        assert co_res.status_code == 200
        html = co_res.text
        assert "Instant STK Push" in html
        assert "Send PIN Prompt to My Phone" in html
        assert "619420" in html
        assert "KHOTELS" in html
        assert "ABSA Bank Uganda" in html
        assert "Equity Bank" in html
        assert "stkWaitingContainer" in html

        # 2. Ops cockpit
        ops_res = await ac.get("/hotel/ops")
        assert ops_res.status_code == 200
        ops_html = ops_res.text
        assert "momoPayModal" in ops_html
        assert "Instant STK Push" in ops_html
        assert "ABSA POS Slip" in ops_html
        assert "Equity POS Slip" in ops_html
        assert "MTN MoMo Code" in ops_html
        assert "Airtel MoMo Code" in ops_html
