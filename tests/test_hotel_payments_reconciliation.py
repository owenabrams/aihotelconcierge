"""Comprehensive backend tests for Hotel Multi-Gateway Payments & Reconciliation:

Covers:
1. All 5 payment gateways (Stripe, Flutterwave, Pesapal v3, Stanbic FlexiPay, External Bank Link)
   settings persistence, secret masking, and /payment-capabilities honest readiness reporting.
2. Admin-controlled Pay-on-Arrival room-hold gate (default disabled -> 403; enabled -> reserved_pay_on_arrival, $0 paid).
3. Out-of-band Bank Wire & Mobile Money proof submission queue -> Cashier PIN verification ->
   canonical HotelPaymentTransactionORM + folio balance reduction + alert auto-resolution, plus rejection.
4. Hosted payment links (deposit, balance, extra_settlement, custom) + overpayment guard (400)
   + Stripe & Flutterwave webhook idempotency (2 identical deliveries = 1 ledger credit).
5. Mid-stay FolioChargeRecordORM extras + FIFO settlement on payment + Night-Audit /reconciliation JSON & CSV.
6. Production sandbox guard (ENVIRONMENT=production without HOTEL_PAYMENT_SANDBOX=true -> 403 on stk-simulate-approve).
7. Composite Hotel + Safari split-stay (rate_suppressed=True, Folio A masked vs Folio B extras independent).
"""

from __future__ import annotations

import hashlib
import hmac
import json
import time
import uuid

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.db import create_all_tables, session_scope
from app.fast_api_app import app
from app.hotel_models import (
    FolioChargeRecordORM,
    HotelPaymentTransactionORM,
    HotelPropertyConfigORM,
    HotelStaffNotificationORM,
    HotelStaffORM,
    OtaBookingLogORM,
)
from app.hotel_seed import ensure_hotel_seed_data
from app.services.hotel_domain_service import HotelDomainService, get_or_create_operational_policy
from app.settings import get_settings


def _sign_stripe_payload(payload: bytes, secret: str) -> str:
    ts = str(int(time.time()))
    signed_payload = f"{ts}.".encode("utf-8") + payload
    sig = hmac.new(secret.encode("utf-8"), signed_payload, hashlib.sha256).hexdigest()
    return f"t={ts},v1={sig}"


@pytest.fixture(autouse=True)
async def _bootstrap_hotel_db():
    await create_all_tables()
    settings = get_settings()
    async with session_scope() as session:
        await ensure_hotel_seed_data(session, settings.DEFAULT_COMPANY_ID)
        policy = await get_or_create_operational_policy(session, "prop_khotels_entebbe")
        policy.usd_to_ugx_rate = 3750.0
        policy.allow_pay_on_arrival = False
        cfg = await HotelDomainService.get_or_create_property_config(session, "prop_khotels_entebbe")
        # Reset gateway fields cleanly per test so capabilities are deterministic
        cfg.payment_gateway_link = ""
        cfg.payment_gateway_api_key = ""
        cfg.stripe_publishable_key = ""
        cfg.stripe_secret_key = ""
        cfg.stripe_webhook_secret = ""
        cfg.flutterwave_public_key = ""
        cfg.flutterwave_secret_key = ""
        cfg.flutterwave_encryption_key = ""
        cfg.flutterwave_webhook_hash = ""
        cfg.pesapal_consumer_key = ""
        cfg.pesapal_consumer_secret = ""
        cfg.pesapal_ipn_id = ""
        cfg.flexipay_client_id = ""
        cfg.flexipay_client_secret = ""
        cfg.flexipay_merchant_code = ""
        await session.commit()


async def _create_test_stay(
    *,
    stay_ref: str,
    guest_name: str = "Test Guest",
    payout_total_usd: float = 400.0,
    rate_suppressed: bool = False,
    tour_voucher: str | None = None,
) -> str:
    async with session_scope() as session:
        stay = OtaBookingLogORM(
            id=f"ota_{uuid.uuid4().hex[:10]}",
            property_id="prop_khotels_entebbe",
            source_channel="direct_checkout",
            ota_confirmation_no=stay_ref,
            raw_email_subject=f"Direct Checkout Reservation {stay_ref}",
            raw_email_snippet=f"Automated test reservation for {guest_name}.",
            guest_name=guest_name,
            guest_email="guest@example.com",
            guest_phone="+256772111222",
            check_in_date="2026-12-20",
            check_out_date="2026-12-22",
            room_type_name="Classic Standard Room",
            num_adults=2,
            payout_total_usd=payout_total_usd,
            rate_suppressed=rate_suppressed,
            tour_operator_voucher=tour_voucher,
            processing_status="created",
        )
        session.add(stay)
        await session.commit()
    return stay_ref


@pytest.mark.asyncio
async def test_five_gateways_settings_masking_and_capabilities():
    """Placeholders report configured=False; saving all 5 gateways configures capabilities & masks secrets."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        caps0 = await ac.get("/api/properties/prop_khotels_entebbe/payment-capabilities")
        assert caps0.status_code == 200
        d0 = caps0.json()
        assert d0["allow_pay_on_arrival"] is False
        assert d0["any_online_gateway"] is False
        for key in ("stripe", "flutterwave", "pesapal", "stanbic_flexipay", "external_bank_link"):
            assert d0["gateways"][key]["configured"] is False

        put_res = await ac.put(
            "/api/properties/prop_khotels_entebbe/settings",
            json={
                "allow_pay_on_arrival": True,
                "stripe_publishable_key": "pk_test_hotel_1234",
                "stripe_secret_key": "sk_test_hotel_secret_5678",
                "stripe_webhook_secret": "whsec_hotel_test_9999",
                "flutterwave_public_key": "FLWPUBK_TEST-1111",
                "flutterwave_secret_key": "FLWSECK_TEST-2222",
                "flutterwave_encryption_key": "FLWENCK_TEST-3333",
                "flutterwave_webhook_hash": "flw_verif_hash_4444",
                "pesapal_consumer_key": "ps_key_abc",
                "pesapal_consumer_secret": "ps_secret_xyz",
                "pesapal_ipn_id": "ipn-123",
                "flexipay_merchant_code": "FLEX-ENT-01",
                "flexipay_client_id": "flex_cid",
                "flexipay_client_secret": "flex_csec",
                "payment_gateway_vendor": "Stripe",
                "payment_gateway_link": "https://pay.khotels.example/checkout",
            },
        )
        assert put_res.status_code == 200

        get_res = await ac.get("/api/properties/prop_khotels_entebbe/settings")
        assert get_res.status_code == 200
        eff = get_res.json()
        assert eff["allow_pay_on_arrival"] is True
        assert eff["stripe_publishable_key"] == "pk_test_hotel_1234"
        assert "sk_test_hotel_secret_5678" not in json.dumps(eff)
        assert "FLWSECK_TEST-2222" not in json.dumps(eff)
        assert "ps_secret_xyz" not in json.dumps(eff)
        assert "flex_csec" not in json.dumps(eff)
        assert "••••" in eff["stripe_secret_key_masked"]
        assert "••••" in eff["flutterwave_webhook_hash_masked"]
        assert "••••" in eff["pesapal_consumer_secret_masked"]
        assert "••••" in eff["flexipay_client_secret_masked"]

        caps1 = await ac.get("/api/properties/prop_khotels_entebbe/payment-capabilities")
        assert caps1.status_code == 200
        d1 = caps1.json()
        assert d1["allow_pay_on_arrival"] is True
        assert d1["any_online_gateway"] is True
        for key in ("stripe", "flutterwave", "pesapal", "stanbic_flexipay", "external_bank_link"):
            assert d1["gateways"][key]["configured"] is True


@pytest.mark.asyncio
async def test_pay_on_arrival_policy_gate():
    """Guests cannot hold Pay on Arrival when disabled (403); when admin enables, room holds with $0 paid."""
    stay_ref = await _create_test_stay(stay_ref=f"POA-{uuid.uuid4().hex[:6]}", payout_total_usd=300.0)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        denied = await ac.post(
            f"/api/properties/prop_khotels_entebbe/stays/{stay_ref}/checkout-intent",
            json={
                "mode": "pay_on_arrival",
                "amount_usd": 90.0,
                "guest_name": "Pay Arrival Denied Guest",
            },
        )
        assert denied.status_code == 403

        await ac.put(
            "/api/properties/prop_khotels_entebbe/settings",
            json={"allow_pay_on_arrival": True},
        )
        allowed = await ac.post(
            f"/api/properties/prop_khotels_entebbe/stays/{stay_ref}/checkout-intent",
            json={
                "mode": "pay_on_arrival",
                "amount_usd": 90.0,
                "guest_name": "Pay Arrival Allowed Guest",
                "arrival_note": "Embassy voucher #UN-77",
            },
        )
        assert allowed.status_code == 200
        body = allowed.json()
        assert body["status"] == "reserved_pay_on_arrival"
        assert body["paid_total_usd"] == 0.0

        folio = await ac.get(f"/api/properties/prop_khotels_entebbe/folios/{stay_ref}")
        assert folio.status_code == 200
        fj = folio.json()
        assert fj["payment_status"] == "reserved_pay_on_arrival"
        assert fj["paid_total_usd"] == 0.0
        assert fj["balance_due_usd"] == 300.0


@pytest.mark.asyncio
async def test_bank_wire_and_momo_proof_queue_cashier_approval(monkeypatch):
    """Proof submission creates Ops alert and keeps paid_total_usd=0 until Cashier approves; reject leaves balance intact."""
    stay_ref = await _create_test_stay(stay_ref=f"WIRE-{uuid.uuid4().hex[:6]}", payout_total_usd=400.0)

    async with session_scope() as session:
        staff_id = "staff_test_cashier_pin"
        existing = await session.get(HotelStaffORM, staff_id)
        if not existing:
            session.add(
                HotelStaffORM(
                    id=staff_id,
                    property_id="prop_khotels_entebbe",
                    name="Timothy Cashier",
                    role="Cashier",
                    email="timothy@khotels.test",
                    pin_code="9988",
                    is_active=True,
                )
            )
            await session.commit()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        sub_res = await ac.post(
            f"/api/properties/prop_khotels_entebbe/stays/{stay_ref}/payment-submission",
            json={
                "method": "bank_wire",
                "payment_kind": "deposit",
                "amount_usd": 120.0,
                "reference": "STANBIC-EFT-901",
                "notes": "Wire transfer slip from London office",
            },
        )
        assert sub_res.status_code == 200
        sub_id = sub_res.json()["id"]

        folio_before = (await ac.get(f"/api/properties/prop_khotels_entebbe/folios/{stay_ref}")).json()
        assert folio_before["paid_total_usd"] == 0.0
        assert folio_before["pending_verification_usd"] == 120.0
        assert folio_before["balance_due_usd"] == 400.0
        assert folio_before["payment_status"] == "payment_pending_verification"

        # Non-local PIN check enforces wrong Cashier PIN -> 400
        monkeypatch.setenv("ENVIRONMENT", "staging")
        get_settings.cache_clear()
        try:
            bad_pin = await ac.post(
                f"/api/properties/prop_khotels_entebbe/payment-submissions/{sub_id}/approve",
                json={
                    "reviewer_name": "Timothy Cashier",
                    "cashier_staff_id": "staff_test_cashier_pin",
                    "cashier_pin": "0000",
                },
            )
            assert bad_pin.status_code == 400

            good_pin = await ac.post(
                f"/api/properties/prop_khotels_entebbe/payment-submissions/{sub_id}/approve",
                json={
                    "reviewer_name": "Timothy Cashier",
                    "cashier_staff_id": "staff_test_cashier_pin",
                    "cashier_pin": "9988",
                    "review_notes": "Matched on Stanbic daily statement",
                },
            )
            assert good_pin.status_code == 200
            assert good_pin.json()["status"] == "approved"
        finally:
            monkeypatch.delenv("ENVIRONMENT", raising=False)
            get_settings.cache_clear()

        folio_after = (await ac.get(f"/api/properties/prop_khotels_entebbe/folios/{stay_ref}")).json()
        assert folio_after["paid_total_usd"] == 120.0
        assert folio_after["pending_verification_usd"] == 0.0
        assert folio_after["balance_due_usd"] == 280.0
        assert folio_after["payment_status"] == "deposit_paid"

        # Submit a Mobile Money proof and reject it — balance must stay $280
        momo_sub = await ac.post(
            f"/api/properties/prop_khotels_entebbe/stays/{stay_ref}/payment-submission",
            json={
                "method": "mobile_money",
                "provider_label": "MTN Mobile Money",
                "payment_kind": "balance",
                "amount_usd": 280.0,
                "reference": "FAKE-MOMO-000",
            },
        )
        assert momo_sub.status_code == 200
        rej = await ac.post(
            f"/api/properties/prop_khotels_entebbe/payment-submissions/{momo_sub.json()['id']}/reject",
            json={"reviewer_name": "Timothy Cashier", "review_notes": "Not received on merchant SIM"},
        )
        assert rej.status_code == 200
        assert rej.json()["status"] == "rejected"

        folio_final = (await ac.get(f"/api/properties/prop_khotels_entebbe/folios/{stay_ref}")).json()
        assert folio_final["paid_total_usd"] == 120.0
        assert folio_final["balance_due_usd"] == 280.0

    async with session_scope() as session:
        unacked_alerts = (
            await session.execute(
                select(HotelStaffNotificationORM).where(
                    HotelStaffNotificationORM.stay_ref == stay_ref,
                    HotelStaffNotificationORM.category == "payment_proof",
                    HotelStaffNotificationORM.acknowledged_at.is_(None),
                )
            )
        ).scalars().all()
        assert len(unacked_alerts) == 0


@pytest.mark.asyncio
async def test_payment_links_overpayment_guard_and_webhook_idempotency():
    """Links work for deposit/balance/custom, block overpayment (400), and deduplicate Stripe & Flutterwave webhooks."""
    stay_ref = await _create_test_stay(stay_ref=f"LNK-{uuid.uuid4().hex[:6]}", payout_total_usd=300.0)
    stripe_secret = "whsec_hotel_test_idemp"
    flw_hash = "flw_hash_idemp_77"

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        await ac.put(
            "/api/properties/prop_khotels_entebbe/settings",
            json={
                "stripe_secret_key": "sk_test_mock_only",
                "stripe_webhook_secret": stripe_secret,
                "flutterwave_webhook_hash": flw_hash,
                "flutterwave_secret_key": "FLWSECK_TEST_MOCK",
            },
        )

        # Deposit link ($90)
        dep_link = await ac.post(
            f"/api/properties/prop_khotels_entebbe/stays/{stay_ref}/payment-links",
            json={"payment_kind": "deposit", "gateway": "external_bank_link", "created_by": "Front Desk"},
        )
        assert dep_link.status_code == 200
        assert dep_link.json()["amount_usd"] == 90.0

        # Overpayment guard (> $300 balance)
        overpay = await ac.post(
            f"/api/properties/prop_khotels_entebbe/stays/{stay_ref}/payment-links",
            json={"payment_kind": "balance", "amount_usd": 500.0},
        )
        assert overpay.status_code == 400

        # Stripe hotel webhook delivered twice with same event_id -> only 1 credit of $90
        stripe_payload = json.dumps(
            {
                "id": f"evt_hotel_{uuid.uuid4().hex[:8]}",
                "type": "checkout.session.completed",
                "data": {
                    "object": {
                        "id": "cs_test_hotel_999",
                        "amount_total": 9000,
                        "currency": "usd",
                        "metadata": {
                            "domain": "hotel",
                            "property_id": "prop_khotels_entebbe",
                            "stay_ref": stay_ref,
                            "payment_kind": "deposit",
                            "payment_link_id": dep_link.json()["id"],
                        },
                    }
                },
            }
        ).encode("utf-8")
        sig_hdr = _sign_stripe_payload(stripe_payload, stripe_secret)

        w1 = await ac.post("/api/webhooks/stripe", content=stripe_payload, headers={"stripe-signature": sig_hdr})
        w2 = await ac.post("/api/webhooks/stripe", content=stripe_payload, headers={"stripe-signature": sig_hdr})
        assert w1.status_code == 200 and w2.status_code == 200
        assert w1.json()["transaction"].get("deduplicated") is not True
        assert w2.json()["transaction"]["deduplicated"] is True
        assert w2.json()["transaction"]["id"] == w1.json()["transaction"]["id"]

        # Flutterwave balance webhook ($210) delivered twice -> rejects bad hash (401), accepts valid & dedupes
        flw_payload = {
            "status": "successful",
            "data": {"id": f"flw_tx_{uuid.uuid4().hex[:8]}", "amount": 210.0, "status": "successful", "flw_ref": "FLW-991"},
            "meta": {
                "property_id": "prop_khotels_entebbe",
                "stay_ref": stay_ref,
                "payment_kind": "balance",
            },
        }
        bad_flw = await ac.post("/api/webhooks/flutterwave", json=flw_payload, headers={"verif-hash": "wrong"})
        assert bad_flw.status_code == 401

        fw1 = await ac.post("/api/webhooks/flutterwave", json=flw_payload, headers={"verif-hash": flw_hash})
        fw2 = await ac.post("/api/webhooks/flutterwave", json=flw_payload, headers={"verif-hash": flw_hash})
        assert fw1.status_code == 200 and fw2.status_code == 200
        assert fw1.json()["transaction"].get("deduplicated") is not True
        assert fw2.json()["transaction"]["deduplicated"] is True
        assert fw2.json()["transaction"]["id"] == fw1.json()["transaction"]["id"]

        folio_paid = (await ac.get(f"/api/properties/prop_khotels_entebbe/folios/{stay_ref}")).json()
        assert folio_paid["paid_total_usd"] == 300.0
        assert folio_paid["balance_due_usd"] == 0.0
        assert folio_paid["payment_status"] == "paid_in_full"


@pytest.mark.asyncio
async def test_mid_stay_extra_fifo_settlement_and_reconciliation_csv():
    """Post mid-stay extras, pay incrementally, verify FIFO charge settlement and reconciliation JSON + CSV."""
    stay_ref = await _create_test_stay(stay_ref=f"REC-{uuid.uuid4().hex[:6]}", payout_total_usd=200.0)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        c1 = await ac.post(
            f"/api/properties/prop_khotels_entebbe/folios/{stay_ref}/charge",
            json={
                "stay_ref": stay_ref,
                "guest_name": "Test Guest",
                "room_number": "204",
                "folio_type": "personal",
                "department": "spa",
                "description": "60m Deep Tissue Massage",
                "amount_usd": 45.0,
            },
        )
        c2 = await ac.post(
            f"/api/properties/prop_khotels_entebbe/folios/{stay_ref}/charge",
            json={
                "stay_ref": stay_ref,
                "guest_name": "Test Guest",
                "room_number": "204",
                "folio_type": "personal",
                "department": "f_and_b",
                "description": "Tilapia Dinner",
                "amount_usd": 30.0,
            },
        )
        assert c1.status_code == 200 and c2.status_code == 200

        # Pay room ($200) -> status should be balance_due_extras ($75 left)
        p1 = await ac.post(
            f"/api/stays/{stay_ref}/record-payment",
            json={
                "amount_paid_usd": 200.0,
                "payment_kind": "balance",
                "payment_method": "pos_absa",
                "reference": "ABSA-POS-1",
                "property_id": "prop_khotels_entebbe",
            },
        )
        assert p1.status_code == 200
        f1 = (await ac.get(f"/api/properties/prop_khotels_entebbe/folios/{stay_ref}")).json()
        assert f1["grand_total_usd"] == 275.0
        assert f1["balance_due_usd"] == 75.0
        assert f1["payment_status"] == "balance_due_extras"

        # Pay first extra ($45) -> c1 settles FIFO, c2 still pending ($30)
        p2 = await ac.post(
            f"/api/stays/{stay_ref}/record-payment",
            json={
                "amount_paid_usd": 45.0,
                "payment_kind": "extra_settlement",
                "payment_method": "cash_front_desk",
                "reference": "CASH-1",
                "property_id": "prop_khotels_entebbe",
            },
        )
        assert p2.status_code == 200
        f2 = (await ac.get(f"/api/properties/prop_khotels_entebbe/folios/{stay_ref}")).json()
        charges_by_desc = {c["description"]: c for c in f2["personal_folio"]["charges"]}
        assert charges_by_desc["60m Deep Tissue Massage"]["payment_status"] == "cash_front_desk"
        assert charges_by_desc["Tilapia Dinner"]["payment_status"] == "pending"

        # Reconciliation JSON + CSV
        rec_json = await ac.get("/api/properties/prop_khotels_entebbe/reconciliation")
        assert rec_json.status_code == 200
        rj = rec_json.json()
        assert rj["kpis"]["collected_total_usd"] >= 245.0
        assert any(t["stay_ref"] == stay_ref for t in rj["transactions"])

        rec_csv = await ac.get("/api/properties/prop_khotels_entebbe/reconciliation?format=csv")
        assert rec_csv.status_code == 200
        assert "text/csv" in rec_csv.headers["content-type"]
        assert "Transaction ID,Business Date,Stay Ref" in rec_csv.text
        assert stay_ref in rec_csv.text


@pytest.mark.asyncio
async def test_production_sandbox_guard_blocks_stk_simulate_approve(monkeypatch):
    """Simulate STK PIN approval endpoint must return 403 in production unless HOTEL_PAYMENT_SANDBOX=true."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        stk = await ac.post(
            "/api/properties/prop_khotels_entebbe/payments/stk-push",
            json={"phone": "0772111222", "amount_usd": 25.0, "provider": "mtn"},
        )
        assert stk.status_code == 200
        tx_ref = stk.json()["transaction_reference"]

        monkeypatch.setenv("ENVIRONMENT", "production")
        monkeypatch.setenv("AUTH_DISABLED", "false")
        monkeypatch.setenv("ARTIFACTS_BUCKET", "gs://test-hotel-artifacts")
        monkeypatch.setenv("MEDIA_PROVIDER", "gcs")
        monkeypatch.setenv("MEDIA_BUCKET", "gs://test-hotel-media")
        monkeypatch.delenv("HOTEL_PAYMENT_SANDBOX", raising=False)
        get_settings.cache_clear()
        try:
            blocked = await ac.post(
                f"/api/properties/prop_khotels_entebbe/payments/stk-simulate-approve/{tx_ref}"
            )
            assert blocked.status_code == 403
        finally:
            monkeypatch.delenv("ENVIRONMENT", raising=False)
            get_settings.cache_clear()


@pytest.mark.asyncio
async def test_composite_hotel_safari_split_stay_rate_suppression():
    """Tour package vouchers mask Folio A B2B room rates from guest while keeping Folio B extras billable."""
    stay_ref = await _create_test_stay(
        stay_ref=f"SAF-{uuid.uuid4().hex[:6]}",
        guest_name="Sofia Safari Guest",
        payout_total_usd=520.0,
        rate_suppressed=True,
        tour_voucher="BIGTEN-BWINDI-2026",
    )
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        extra = await ac.post(
            f"/api/properties/prop_khotels_entebbe/folios/{stay_ref}/charge",
            json={
                "stay_ref": stay_ref,
                "guest_name": "Sofia Safari Guest",
                "room_number": "102",
                "folio_type": "personal",
                "department": "bar",
                "description": "Sundowner Cocktail",
                "amount_usd": 18.0,
            },
        )
        assert extra.status_code == 200

        guest_folio = (
            await ac.get(f"/api/properties/prop_khotels_entebbe/folios/{stay_ref}?is_guest_facing=true")
        ).json()
        assert guest_folio["rate_suppressed"] is True
        assert guest_folio["master_folio"]["total_usd"] == 0.0
        assert guest_folio["grand_total_usd"] == 18.0
        assert guest_folio["balance_due_usd"] == 18.0
