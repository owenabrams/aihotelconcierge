"""End-to-end multi-tenant parity tests for Josire Residence vs KHotels Entebbe.

Covers:
1. Idempotent seeding & schema parity (guest_house, 4 Unsplash rooms, 52 housekeeping units,
   8 staff, 8 facilities, iCal token 'josire-residence', operational policy 619421 / JOSIRE,
   and zero leaked KHotels payment defaults).
2. Slug resolution parity across all `/api/properties/josire-residence/...` routes & `/room-types`.
3. cPanel IMAP interception parity (read-only `/ota-test-imap`, shared-inbox `(BODY.PEEK[])`,
   selective `\\Seen` flagging leaving other-property messages `\\Unseen`, dedicated inbox sync).
4. cPanel / Resend inbound webhook parity (`/api/properties/josire-residence/webhooks/resend/inbound`
   and global `/api/webhooks/resend/inbound` with Safari-keyword guard, new/modified/cancelled/
   payment-failed rescue + system sender exclusion).
5. Resend outbound delivery parity (`/email/test-resend` via `httpx.MockTransport`, per-property
   `resend_api_key` masking & isolation, and full lifecycle + SLA escalation/closure emails).
6. Operational parity (PIN verify/update with prefixed & unprefixed staff IDs, shift handover
   initiate/acknowledge, walk-in stay, STK Push JR-STK-*, URA tax invoice HTML, exit poll,
   channel manager sync).
7. 5-Portal HTML parity & zero raw Unicode emoji / zero khotels.ug media leak checks.
"""

from __future__ import annotations

import email.message
import json
import re
import uuid
from contextlib import asynccontextmanager
from unittest.mock import patch

import httpx
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select

import app.adapters.email as email_adapter
from app.db import create_all_tables, ensure_default_company, get_session_factory
from app.fast_api_app import app
from app.hotel_models import (
    AbandonedBookingInsightORM,
    ApprovalRequestORM,
    FolioChargeRecordORM,
    HotelFacilityPackageORM,
    HotelOperationalPolicyORM,
    HotelPropertyConfigORM,
    HotelStaffORM,
    IcalFeedORM,
    OtaBookingLogORM,
    PropertyORM,
    RoomHousekeepingStatusORM,
    RoomTypeORM,
)
from app.hotel_seed import ensure_hotel_seed_data
from app.services.hotel_domain_service import HotelDomainService
from app.services.hotel_email_service import (
    dispatch_booking_voucher_email,
    dispatch_checkin_confirmation_email,
    dispatch_checkout_statement_email,
    dispatch_payment_receipt_email,
)
from app.settings import get_settings
from app.sla_engine import (
    create_approval_request,
    resolve_approval_request,
    tick_sla_engine,
)

EMOJI_RE = re.compile(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]")


def _build_raw_rfc822_email(
    *,
    to_addr: str,
    from_addr: str,
    subject: str,
    body_text: str,
    reply_to: str | None = None,
) -> bytes:
    msg = email.message.EmailMessage()
    msg["To"] = to_addr
    msg["From"] = from_addr
    if reply_to:
        msg["Reply-To"] = reply_to
    msg["Subject"] = subject
    msg.set_content(body_text)
    return msg.as_bytes()


@pytest.fixture
async def parity_env(tmp_path, monkeypatch):
    """Isolated tmp SQLite DB + mocked Resend HTTP transport across app & services."""
    db_path = tmp_path / f"josire_parity_{uuid.uuid4().hex}.db"
    db_url = f"sqlite+aiosqlite:///{db_path}"
    await create_all_tables(db_url)
    factory = get_session_factory(db_url)

    # Configure fake test credentials in env for deterministic Resend dispatch capture
    monkeypatch.setenv("EMAIL_PROVIDER", "resend")
    monkeypatch.setenv("RESEND_API_KEY", "re_test_global_fake_0000")
    monkeypatch.setenv("RESEND_FROM_EMAIL", "zuri@codetales.co")
    monkeypatch.setenv("SALESPERSON_EMAIL", "kash@codetales.co")
    monkeypatch.setenv("OTA_IMAP_HOST", "mail.codetales.co")
    monkeypatch.setenv("OTA_IMAP_PORT", "993")
    monkeypatch.setenv("OTA_IMAP_USER", "reservations@codetales.co")
    monkeypatch.setenv("OTA_IMAP_PASSWORD", "fake-imap-test-password")
    monkeypatch.setenv("OTA_IMAP_USE_SSL", "true")
    monkeypatch.setenv("PUBLIC_BASE_URL", "https://concierge.codetales.co")
    get_settings.cache_clear()

    sent_resend_requests: list[dict] = []

    def _resend_handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content.decode("utf-8"))
        sent_resend_requests.append(
            {
                "url": str(request.url),
                "authorization": request.headers.get("Authorization", ""),
                "payload": payload,
            }
        )
        return httpx.Response(200, json={"id": f"re_msg_{len(sent_resend_requests):03d}"})

    mock_transport = httpx.MockTransport(_resend_handler)
    orig_resend_cls = email_adapter.ResendProvider
    monkeypatch.setattr(
        email_adapter,
        "ResendProvider",
        lambda s: orig_resend_cls(s, transport=mock_transport),
    )

    async with factory() as seed_sess:
        company = await ensure_default_company(seed_sess)
        await ensure_hotel_seed_data(seed_sess, company.id)
        await ensure_hotel_seed_data(
            seed_sess, company.id, target_prop_id="prop_josire_residence"
        )

    @asynccontextmanager
    async def _test_session_scope():
        async with factory() as sess:
            try:
                yield sess
                await sess.commit()
            except Exception:
                await sess.rollback()
                raise

    with patch("app.fast_api_app.session_scope", _test_session_scope):
        yield {
            "factory": factory,
            "session_scope": _test_session_scope,
            "sent_resend": sent_resend_requests,
        }

    get_settings.cache_clear()


@pytest.mark.asyncio
async def test_josire_seeding_and_tenant_isolation_parity(parity_env):
    """Josire Residence seeds with guest_house kind, 52 HK units, Unsplash media, and isolated codes."""
    async with parity_env["session_scope"]() as session:
        prop = await session.get(PropertyORM, "prop_josire_residence")
        assert prop is not None
        assert prop.kind == "guest_house"
        assert prop.slug == "josire-residence"
        assert prop.is_active is True

        rooms = (
            await session.execute(
                select(RoomTypeORM).where(RoomTypeORM.property_id == "prop_josire_residence")
            )
        ).scalars().all()
        assert len(rooms) == 4
        for room in rooms:
            assert "khotels.ug" not in (room.images_json or "").lower()
            assert "images.unsplash.com" in (room.images_json or "").lower()

        hk_cnt = (
            await session.execute(
                select(func.count())
                .select_from(RoomHousekeepingStatusORM)
                .where(RoomHousekeepingStatusORM.property_id == "prop_josire_residence")
            )
        ).scalar_one()
        assert hk_cnt == 52

        staff_cnt = (
            await session.execute(
                select(func.count())
                .select_from(HotelStaffORM)
                .where(HotelStaffORM.property_id == "prop_josire_residence")
            )
        ).scalar_one()
        assert staff_cnt == 8

        fac_cnt = (
            await session.execute(
                select(func.count())
                .select_from(HotelFacilityPackageORM)
                .where(HotelFacilityPackageORM.property_id == "prop_josire_residence")
            )
        ).scalar_one()
        assert fac_cnt == 8

        feed = (
            await session.execute(
                select(IcalFeedORM).where(
                    IcalFeedORM.property_id == "prop_josire_residence",
                    IcalFeedORM.direction == "outbound",
                )
            )
        ).scalars().first()
        assert feed is not None
        assert feed.token == "josire-residence"

        policy = (
            await session.execute(
                select(HotelOperationalPolicyORM).where(
                    HotelOperationalPolicyORM.property_id == "prop_josire_residence"
                )
            )
        ).scalars().first()
        assert policy is not None
        assert "Josire Residence" in (policy.pms_vendor or "")
        assert policy.momo_merchant_code == "619421"
        assert policy.airtel_merchant_code == "JOSIRE"

        cfg = (
            await session.execute(
                select(HotelPropertyConfigORM).where(
                    HotelPropertyConfigORM.property_id == "prop_josire_residence"
                )
            )
        ).scalars().first()
        assert cfg is not None
        for val in (
            cfg.payment_gateway_link,
            cfg.payment_gateway_merchant_id,
            cfg.flutterwave_merchant_id,
            cfg.bank_wire_details,
        ):
            assert "khotels" not in (val or "").lower()

        eff = await HotelDomainService.get_effective_hotel_settings(
            session, "josire-residence"
        )
        assert eff["property_id"] == "prop_josire_residence"
        assert eff["payment_gateway_link"] == "https://payments.pesapal.com/josire-residence"
        assert eff["payment_gateway_merchant_id"] == "JOSIRE_EBB_01"
        assert eff["flutterwave_merchant_id"] == "FLW_JOSIRE_EBB"
        assert eff["momo_merchant_code"] == "619421"
        assert eff["airtel_merchant_code"] == "JOSIRE"


@pytest.mark.asyncio
async def test_josire_slug_resolution_and_ical_parity(parity_env):
    """All `/api/properties/josire-residence/...` routes and iCal export resolve cleanly by slug."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        assert (await ac.get("/api/properties/does-not-exist")).status_code == 404

        prop_res = await ac.get("/api/properties/josire-residence")
        assert prop_res.status_code == 200
        assert prop_res.json()["id"] == "prop_josire_residence"

        rooms_res = await ac.get("/api/properties/josire-residence/rooms")
        room_types_res = await ac.get("/api/properties/josire-residence/room-types")
        assert rooms_res.status_code == 200
        assert room_types_res.status_code == 200
        assert len(rooms_res.json()) == 4
        assert len(room_types_res.json()) == 4

        staff_res = await ac.get("/api/properties/josire-residence/staff")
        assert staff_res.status_code == 200
        assert len(staff_res.json()) == 8

        hk_res = await ac.get("/api/properties/josire-residence/housekeeping")
        assert hk_res.status_code == 200
        assert len(hk_res.json()) == 52

        cfg_res = await ac.get("/api/properties/josire-residence/ota-email-config")
        assert cfg_res.status_code == 200
        cfg_data = cfg_res.json()
        assert cfg_data["property_id"] == "prop_josire_residence"
        assert cfg_data["property_webhook_path"] == "/api/properties/josire-residence/webhooks/resend/inbound"
        assert "resend_api_key" not in cfg_data

        settings_res = await ac.get("/api/properties/josire-residence/settings")
        assert settings_res.status_code == 200
        assert settings_res.json()["momo_merchant_code"] == "619421"
        assert "resend_api_key" not in settings_res.json()

        # Ingest a Josire stay and confirm iCal export is branded for Josire Residence
        hook = await ac.post(
            "/api/properties/josire-residence/webhooks/resend/inbound",
            json={
                "subject": "Booking.com confirmation - BK-JOS-ICAL-01 for Claire Mugisha",
                "from": "noreply@booking.com",
                "to": "reservations@codetales.co",
                "text": (
                    "Property: Josire Residence\n"
                    "Guest name: Claire Mugisha\n"
                    "Check-in: 2026-12-10\n"
                    "Check-out: 2026-12-12\n"
                    "Room: Classic Lake Suite\n"
                    "Total: $380.00\n"
                    "Email: claire.mugisha@partner.org\n"
                ),
            },
        )
        assert hook.status_code == 200

        ical_res = await ac.get("/api/stays/ical/josire-residence.ics")
        assert ical_res.status_code == 200
        ics = ical_res.text
        assert "PRODID:-//Josire Residence//AI Concierge iCal Bridge//EN" in ics
        assert "X-WR-CALNAME:Josire Residence Bookings" in ics
        assert "@josireresidence.ug" in ics
        assert "BK-JOS-ICAL-01" in ics


@pytest.mark.asyncio
async def test_josire_cpanel_imap_test_and_shared_inbox_sync_parity(parity_env, monkeypatch):
    """Test read-only cPanel IMAP check and shared-inbox BODY.PEEK[] routing for Josire Residence."""
    raw_khotels = _build_raw_rfc822_email(
        to_addr="reservations@codetales.co",
        from_addr="noreply@booking.com",
        subject="Booking.com confirmation - BK-KH-SKIP-99 for KHotels Guest",
        body_text=(
            "Hotel: KHotels Entebbe\n"
            "Guest name: Martin Ssempijja\n"
            "Check-in: 2026-12-01\nCheck-out: 2026-12-03\n"
            "Room: Classic Suite\nTotal: $360.00\n"
            "Email: martin.kh@example.org\n"
        ),
    )
    raw_josire = _build_raw_rfc822_email(
        to_addr="reservations@codetales.co",
        from_addr="noreply@expedia.com",
        subject="Expedia itinerary 778811 - Josire Residence confirmation for Hannah Nambi",
        body_text=(
            "Property: Josire Residence\n"
            "Guest name: Hannah Nambi\n"
            "Check-in: 2026-12-05\nCheck-out: 2026-12-08\n"
            "Room: Garden Junior Suite\nTotal: $540.00\n"
            "Email: hannah.nambi@partner.org\n"
            "Hotel desk: frontdesk@josireresidence.ug\n"
        ),
    )

    imap_calls: list[tuple] = []

    class FakeImapClient:
        def __init__(self, host: str, port: int) -> None:
            imap_calls.append(("connect", host, port))

        def login(self, user: str, pwd: str):
            imap_calls.append(("login", user, len(pwd)))
            return ("OK", [b"Logged in"])

        def select(self, folder: str = "INBOX", readonly: bool = False):
            imap_calls.append(("select", folder, readonly))
            return ("OK", [b"2"])

        def search(self, charset, criteria: str):
            imap_calls.append(("search", criteria))
            return ("OK", [b"1 2"])

        def fetch(self, msg_id: bytes, spec: str):
            imap_calls.append(("fetch", msg_id, spec))
            if msg_id == b"1":
                return ("OK", [(b"1 (BODY[] {100})", raw_khotels)])
            return ("OK", [(b"2 (BODY[] {100})", raw_josire)])

        def store(self, msg_id: bytes, flags_op: str, flag: str):
            imap_calls.append(("store", msg_id, flags_op, flag))
            return ("OK", [])

        def logout(self):
            imap_calls.append(("logout",))
            return ("BYE", [])

    monkeypatch.setattr("imaplib.IMAP4_SSL", FakeImapClient)
    monkeypatch.setattr("imaplib.IMAP4", FakeImapClient)

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        # 1. Read-only connection test must NOT call store()
        test_res = await ac.post("/api/properties/josire-residence/ota-test-imap", json={})
        assert test_res.status_code == 200
        tdata = test_res.json()
        assert tdata["connected"] is True
        assert tdata["property_id"] == "prop_josire_residence"
        assert tdata["total_messages"] == 2
        assert tdata["unseen_messages"] == 2
        assert ("select", "INBOX", True) in imap_calls
        assert not any(c[0] == "store" for c in imap_calls)

        imap_calls.clear()

        # 2. Shared-inbox IMAP sync for Josire must use BODY.PEEK[], ingest ONLY msg 2, and flag ONLY msg 2
        sync_res = await ac.post("/api/properties/josire-residence/ota-sync-imap", json={})
        assert sync_res.status_code == 200
        sdata = sync_res.json()
        assert sdata["property_id"] == "prop_josire_residence"
        assert sdata["processed_count"] == 1
        assert sdata["bookings"][0]["guest_name"] == "Hannah Nambi"

        assert ("fetch", b"1", "(BODY.PEEK[])") in imap_calls
        assert ("fetch", b"2", "(BODY.PEEK[])") in imap_calls
        assert ("store", b"2", "+FLAGS", "\\Seen") in imap_calls
        assert ("store", b"1", "+FLAGS", "\\Seen") not in imap_calls

    # Verify DB state + Resend welcome email
    async with parity_env["session_scope"]() as session:
        j_stays = (
            await session.execute(
                select(OtaBookingLogORM).where(
                    OtaBookingLogORM.property_id == "prop_josire_residence",
                    OtaBookingLogORM.guest_name == "Hannah Nambi",
                )
            )
        ).scalars().all()
        assert len(j_stays) == 1
        assert j_stays[0].guest_email == "hannah.nambi@partner.org"

        k_stays = (
            await session.execute(
                select(OtaBookingLogORM).where(
                    OtaBookingLogORM.property_id == "prop_khotels_entebbe",
                    OtaBookingLogORM.guest_name == "Martin Ssempijja",
                )
            )
        ).scalars().all()
        assert len(k_stays) == 0

    assert len(parity_env["sent_resend"]) == 1
    sent_payload = parity_env["sent_resend"][0]["payload"]
    assert sent_payload["from"].startswith("Josire Residence <")
    assert "Josire Residence" in sent_payload["subject"]
    assert "/hotel/josire-residence/guest" in sent_payload["html"]
    assert "khotels" not in sent_payload["subject"].lower()


@pytest.mark.asyncio
async def test_josire_resend_inbound_webhooks_and_rescue_parity(parity_env):
    """Inbound webhooks route Josire Residence emails (incl. safari keywords & rescue emails)."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        # 1. Global /api/webhooks/resend/inbound must route Josire Residence + safari words to Josire
        new_res = await ac.post(
            "/api/webhooks/resend/inbound",
            json={
                "subject": "Booking.com confirmation - BK-JOS-HOOK-101 for Grace Atim",
                "from": "reservations@codetales.co",
                "to": "reservations@codetales.co",
                "text": (
                    "Property: Josire Residence Entebbe\n"
                    "Guest name: Grace Atim\n"
                    "Check-in: 2026-12-14\nCheck-out: 2026-12-17\n"
                    "Room: Classic Lake Suite\nTotal: $600.00\n"
                    "Email: grace.atim@partner.org\n"
                    "Special request: Need Uganda airport safari pickup and extra towel.\n"
                    "Hotel contact: concierge@josireresidence.ug\n"
                ),
            },
        )
        assert new_res.status_code == 200
        ndata = new_res.json()
        assert ndata["property_id"] == "prop_josire_residence"
        assert ndata["confirmation_no"] == "BK-JOS-HOOK-101"
        assert ndata["guest_email"] == "grace.atim@partner.org"

        # 2. Modification via property-scoped webhook
        mod_res = await ac.post(
            "/api/properties/josire-residence/webhooks/resend/inbound",
            json={
                "subject": "Booking.com modification for booking BK-JOS-HOOK-101 - Grace Atim",
                "from": "noreply@booking.com",
                "text": (
                    "Reservation modified by guest.\n"
                    "Guest name: Grace Atim\n"
                    "Check-in: 2026-12-15\nCheck-out: 2026-12-19\n"
                    "Room: Junior Lake Suite\nTotal: $820.00\n"
                    "Email: grace.atim@partner.org\n"
                ),
            },
        )
        assert mod_res.status_code == 200
        assert mod_res.json()["property_id"] == "prop_josire_residence"
        assert mod_res.json()["event_type"] == "modified"

        # 3. Payment failure rescue email -> must link to /hotel/josire-residence/checkout
        parity_env["sent_resend"].clear()
        fail_res = await ac.post(
            "/api/properties/josire-residence/webhooks/resend/inbound",
            json={
                "subject": "Booking.com URGENT: Invalid credit card for booking BK-JOS-RESCUE-02",
                "from": "noreply@booking.com",
                "text": (
                    "Credit card declined during pre-authorization.\n"
                    "Guest name: Liam Otim\n"
                    "Check-in: 2026-12-20\nCheck-out: 2026-12-22\n"
                    "Room: Classic Suite\nTotal: $360.00\n"
                    "Email: liam.otim@partner.org\n"
                ),
            },
        )
        assert fail_res.status_code == 200
        assert fail_res.json()["property_id"] == "prop_josire_residence"
        assert fail_res.json()["event_type"] == "payment_failed"
        assert len(parity_env["sent_resend"]) == 1
        rescue_payload = parity_env["sent_resend"][0]["payload"]
        assert rescue_payload["from"].startswith("Josire Residence <")
        assert "/hotel/josire-residence/checkout" in rescue_payload["html"]

        # 4. Cancellation via property-scoped webhook
        canc_res = await ac.post(
            "/api/properties/josire-residence/webhooks/resend/inbound",
            json={
                "subject": "Booking.com cancellation confirmation - BK-JOS-HOOK-101 for Grace Atim",
                "from": "noreply@booking.com",
                "text": (
                    "This booking has been cancelled.\n"
                    "Booking number: BK-JOS-HOOK-101\n"
                    "Guest name: Grace Atim\n"
                    "Check-in: 2026-12-15\nCheck-out: 2026-12-19\n"
                    "Room: Junior Lake Suite\nTotal: $820.00\n"
                ),
            },
        )
        assert canc_res.status_code == 200
        assert canc_res.json()["processing_status"] == "cancelled"


@pytest.mark.asyncio
async def test_josire_resend_override_lifecycle_and_sla_emails_parity(parity_env):
    """Per-property Resend API key override + masking + test endpoint + full lifecycle & SLA emails."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        # Configure isolated Resend key & sender identity on Josire Residence ONLY
        upd = await ac.put(
            "/api/properties/josire-residence/ota-email-config",
            json={
                "from_email": "concierge@codetales.co",
                "gm_escalation_email": "gm-josire@codetales.co",
                "resend_api_key": "re_test_josire_fake_0001",
            },
        )
        assert upd.status_code == 200
        upd_json = upd.json()
        assert upd_json["resend_configured"] is True
        assert upd_json["resend_source"] == "property_override"

        # Verify KHotels settings did NOT pick up Josire's override key or email
        k_cfg = (await ac.get("/api/properties/khotels-entebbe/ota-email-config")).json()
        assert k_cfg["resend_source"] != "property_override"
        assert k_cfg["from_email"] != "concierge@codetales.co"

        # Verify masked GET/PUT never leaks raw key
        j_settings = (await ac.get("/api/properties/josire-residence/settings")).json()
        assert "resend_api_key" not in j_settings
        assert j_settings["resend_api_key_masked"].startswith("re_t")

        parity_env["sent_resend"].clear()
        test_mail = await ac.post(
            "/api/properties/josire-residence/email/test-resend",
            json={"to_email": "owner@partner.org", "subject": "Josire Resend Live Check"},
        )
        assert test_mail.status_code == 200
        tm_json = test_mail.json()
        assert tm_json["provider"] == "ResendProvider"
        assert tm_json["from_header"] == "Josire Residence <concierge@codetales.co>"
        assert tm_json["reply_to"] == "concierge@codetales.co"

        assert len(parity_env["sent_resend"]) == 1
        req0 = parity_env["sent_resend"][0]
        assert req0["authorization"] == "Bearer re_test_josire_fake_0001"
        assert req0["payload"]["from"] == "Josire Residence <concierge@codetales.co>"
        assert req0["payload"]["reply_to"] == "concierge@codetales.co"

        # Test lifecycle emails via services & endpoints on Josire stay
        parity_env["sent_resend"].clear()
        async with parity_env["session_scope"]() as session:
            stay = OtaBookingLogORM(
                id="ota_jos_life_01",
                property_id="prop_josire_residence",
                case_id="stay_bk_jos_life_01",
                source_channel="direct_booking",
                ota_confirmation_no="BK-JOS-LIFE-01",
                guest_name="Nadia Kizza",
                guest_email="nadia.kizza@partner.org",
                check_in_date="2026-12-22",
                check_out_date="2026-12-25",
                room_type_name="Classic Lake Suite",
                payout_total_usd=570.0,
                processing_status="confirmed",
                raw_email_subject="Direct Booking BK-JOS-LIFE-01",
                raw_email_snippet="[Room: 105]",
            )
            session.add(stay)
            await session.flush()

            await dispatch_booking_voucher_email(session, stay, amount_paid_usd=171.0)
            await dispatch_checkin_confirmation_email(session, stay, mode="front_desk")
            await dispatch_payment_receipt_email(
                session,
                stay,
                amount_usd=171.0,
                amount_ugx=641250.0,
                payment_method="mtn_momo",
                payment_reference="JR-STK-MTN-001",
                description="Deposit Payment",
            )
            await dispatch_checkout_statement_email(
                session, stay, invoice_html="<h1>Josire Residence Tax Folio Paid</h1>"
            )

            # SLA create (Tier 2 -> Josire GM escalation email) + tick escalation (no UnboundLocalError!) + closure receipt
            appr = await create_approval_request(
                session=session,
                property_id="prop_josire_residence",
                case_id="stay_bk_jos_life_01",
                guest_name="Nadia Kizza",
                request_type="discount_pct",
                requested_terms="18% discount + Airport Transfer",
                value_at_risk_usd=570.0,
                target_tier=2,
            )
            # Trigger reminder + escalation due now
            from app.hotel_models import ScheduledActionORM
            from datetime import datetime, timedelta, timezone

            scheds = (
                await session.execute(
                    select(ScheduledActionORM).where(
                        ScheduledActionORM.idempotency_key.in_(
                            [f"rem_{appr.id}", f"esc_{appr.id}"]
                        )
                    )
                )
            ).scalars().all()
            assert len(scheds) == 2
            now_utc = datetime.now(timezone.utc)
            for sc in scheds:
                if sc.kind == "sla_reminder":
                    sc.due_at = now_utc - timedelta(minutes=10)
                else:
                    sc.due_at = now_utc - timedelta(minutes=5)
            await session.flush()

            tick_res = await tick_sla_engine(session)
            assert tick_res["reminders"] >= 1
            assert tick_res["escalations"] >= 1

            await resolve_approval_request(
                session=session,
                approval_id=appr.id,
                outcome="approved",
                resolved_by="General Manager",
                notes="Approved for Josire Residence VIP stay",
            )

        # Deposit link endpoint
        dep_res = await ac.post("/api/stays/BK-JOS-LIFE-01/send-deposit-link")
        assert dep_res.status_code == 200
        assert "/hotel/josire-residence/checkout" in dep_res.json()["payment_url"]

        assert len(parity_env["sent_resend"]) >= 8
        for item in parity_env["sent_resend"]:
            assert item["authorization"] == "Bearer re_test_josire_fake_0001"
            assert item["payload"]["from"] == "Josire Residence <concierge@codetales.co>"
            assert item["payload"]["reply_to"] == "concierge@codetales.co"
            combined = f"{item['payload']['subject']} {item['payload']['html']}"
            assert "khotels" not in combined.lower()


@pytest.mark.asyncio
async def test_josire_operational_endpoints_and_ui_portals_parity(parity_env):
    """PIN verify/update, handover, walk-in, STK Push, tax invoice, exit poll, channel sync & 5 portals."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        # 1. Staff PIN verification (both unprefixed alias & full prefixed ID)
        pin1 = await ac.post(
            "/api/properties/josire-residence/staff/verify-pin",
            json={"staff_id": "staff_alice_fo", "pin": "1234"},
        )
        assert pin1.status_code == 200
        assert pin1.json()["staff_id"] == "prop_josire_residence_staff_alice_fo"

        pin2 = await ac.post(
            "/api/properties/josire-residence/staff/verify-pin",
            json={"staff_id": "prop_josire_residence_staff_joram_rm", "pin": "3456"},
        )
        assert pin2.status_code == 200

        # 2. Shift handover initiate + acknowledge using unprefixed IDs inside Josire
        init_sh = await ac.post(
            "/api/properties/josire-residence/shift-handover/initiate",
            json={
                "outgoing_staff_id": "staff_alice_fo",
                "outgoing_pin": "1234",
                "incoming_staff_id": "staff_joram_rm",
                "shift_period": "afternoon",
            },
        )
        assert init_sh.status_code == 200
        handover_id = init_sh.json()["handover_id"]

        ack_sh = await ac.post(
            f"/api/properties/josire-residence/shift-handover/{handover_id}/acknowledge",
            json={"incoming_staff_id": "staff_joram_rm", "incoming_pin": "3456"},
        )
        assert ack_sh.status_code == 200

        # 3. Walk-in stay creation resolves Josire room & returns /hotel/josire-residence/guest URL
        walkin_res = await ac.post(
            "/api/stays/walkin",
            json={
                "guest_name": "Samuel Okello",
                "guest_email": "samuel.okello@partner.org",
                "nights": 2,
                "total_rate_usd": 360.0,
                "property_id": "josire-residence",
            },
        )
        assert walkin_res.status_code == 200
        wdata = walkin_res.json()
        assert wdata["property_id"] == "prop_josire_residence"
        assert wdata["checkin_url"].startswith(
            "/hotel/josire-residence/guest?property_id=prop_josire_residence&ref="
        )
        stay_ref = wdata["ota_confirmation_no"]

        # 4. STK Push on Josire -> JR-STK-MTN-*, merchant 619421, prompt naming Josire Residence
        stk_res = await ac.post(
            "/api/properties/josire-residence/payments/stk-push",
            json={
                "stay_ref": stay_ref,
                "phone": "+256772123456",
                "amount_usd": 108.0,
                "provider": "auto",
                "cashier_staff_id": "staff_alice_fo",
                "cashier_pin": "1234",
            },
        )
        assert stk_res.status_code == 200
        stk = stk_res.json()
        assert stk["transaction_reference"].startswith("JR-STK-MTN-")
        assert stk["merchant_code"] == "619421"
        assert "Josire Residence" in stk["prompt_message"]
        assert "KHotels" not in stk["prompt_message"]

        # 5. Itemized Tax Invoice HTML -> Josire Residence title & zero KHotels leak
        inv_res = await ac.get(f"/api/properties/josire-residence/folios/{stay_ref}/invoice")
        assert inv_res.status_code == 200
        assert "<title>" in inv_res.text
        assert "Josire Residence" in inv_res.text
        assert "khotels" not in inv_res.text.lower()

        # 6. Exit poll & Channel Manager sync parity
        poll_res = await ac.post(
            f"/api/cases/case_jos_poll_{uuid.uuid4().hex[:6]}/exit-poll",
            json={
                "poll_response": "price_too_high",
                "notes": "Checking Josire corporate rates",
                "property_id": "josire-residence",
            },
        )
        assert poll_res.status_code == 200
        async with parity_env["session_scope"]() as session:
            ins = (
                await session.execute(
                    select(AbandonedBookingInsightORM).where(
                        AbandonedBookingInsightORM.property_id == "prop_josire_residence"
                    )
                )
            ).scalars().all()
            assert len(ins) >= 1

        ch_res = await ac.post("/api/properties/josire-residence/channel-manager/sync")
        assert ch_res.status_code == 200
        assert "Josire Residence HMS Folio" in ch_res.json()["channels_updated"]
        assert "Josire Residence HMS" in ch_res.json()["message"]

        # 7. All 5 HTML Portals return 200 cleanly for /hotel/josire-residence*
        for path in (
            "/hotel/josire-residence",
            "/hotel/josire-residence/ops",
            "/hotel/josire-residence/guest",
            "/hotel/josire-residence/walkin",
            "/hotel/josire-residence/checkout",
        ):
            r = await ac.get(path)
            assert r.status_code == 200, f"{path} returned {r.status_code}"
            assert "Josire Residence" in r.text, f"{path} missing Josire Residence branding"
            assert not EMOJI_RE.search(r.text), f"Raw Unicode emoji detected in {path}"
            if path == "/hotel/josire-residence":
                assert "khotels.ug" not in r.text
                assert "KHotels" not in r.text
                assert "Conference & Event Space" in r.text
            if path == "/hotel/josire-residence/ops":
                assert "ota-test-imap" in r.text
                assert "email/test-resend" in r.text
                assert "/api/stays/ical/josire-residence.ics" in r.text
                assert "/api/properties/josire-residence/webhooks/resend/inbound" in r.text
                assert "syncLiveOpsQueues" in r.text


@pytest.mark.asyncio
async def test_josire_homepage_chat_sage2_jev_and_ops_sync_parity(parity_env, monkeypatch):
    """End-to-end verification: /hotel/josire-residence chat <-> Sage2 <-> Jev <-> /ops queues & isolation."""
    monkeypatch.setenv("ENVIRONMENT", "test")
    monkeypatch.setenv("USE_MOCK_DECISION_ENGINE", "true")
    monkeypatch.delenv("GOOGLE_CLOUD_PROJECT", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)

    guest_name = "Clara Nambi"

    # Pre-seed a same-named stay & abandoned lead on KHotels Entebbe to prove zero cross-tenant bleed
    async with parity_env["session_scope"]() as session:
        session.add(
            OtaBookingLogORM(
                id="ota_khotels_clara_iso",
                property_id="prop_khotels_entebbe",
                case_id="stay_khotels_clara_iso",
                source_channel="direct_booking",
                ota_confirmation_no="KH-CLARA-ISO",
                guest_name=guest_name,
                guest_email="clara.khotels@example.org",
                check_in_date="2026-12-15",
                check_out_date="2026-12-17",
                room_type_name="Classic Room",
                payout_total_usd=360.0,
                processing_status="confirmed",
                raw_email_subject="KHotels Stay",
                raw_email_snippet="[Room: 102]",
            )
        )
        session.add(
            AbandonedBookingInsightORM(
                id="ab_khotels_clara_iso",
                property_id="prop_khotels_entebbe",
                case_id="stay_khotels_clara_iso",
                guest_name=guest_name,
                source_channel="Direct Concierge",
                room_type_name="Classic Room",
                stay_nights=2,
                value_at_risk_usd=360.0,
                drop_off_stage="quote_opened",
                lifecycle_state="abandoned",
                one_tap_poll_sent=True,
                ai_classified_reason="price_too_high",
                ai_confidence=0.9,
                churn_risk_score=70,
                lead_priority_score=60,
                lead_score_breakdown_json="[]",
                chat_excerpt="KHotels original excerpt",
                winback_offer="Original KHotels offer 559102",
                winback_status="pending",
            )
        )
        await session.flush()

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        # 1. Room inquiry via homepage chat -> Sage2 slots + Jev decision + telemetry sync
        c1 = await ac.post(
            "/api/stays/chat",
            json={
                "property_id": "prop_josire_residence",
                "guest_name": guest_name,
                "guest_email": "clara.josire@partner.org",
                "guest_phone": "+256772555111",
                "message": "Hello Alice, I would like to book the Classic Lake Suite for 3 nights.",
            },
        )
        assert c1.status_code == 200
        d1 = c1.json()
        assert d1["property_id"] == "prop_josire_residence"
        assert d1["property_name"] == "Josire Residence"
        assert "decision" in d1 and d1["decision"]["intent"]
        assert "jev" in d1 and d1["jev"]["decision_label"]
        case_id = d1["case_id"]

        jev_jos = await ac.get("/api/properties/josire-residence/jev/telemetry")
        jev_kh = await ac.get("/api/properties/prop_khotels_entebbe/jev/telemetry")
        assert jev_jos.status_code == 200 and jev_kh.status_code == 200
        jos_log_cases = [lg["case_id"] for lg in jev_jos.json()["logs"]]
        kh_log_cases = [lg["case_id"] for lg in jev_kh.json()["logs"]]
        assert case_id in jos_log_cases
        assert case_id not in kh_log_cases

        # 2. 15% discount request -> creates pending Approval in Josire Ops (both ID & slug) & isolated Dossier
        c2 = await ac.post(
            "/api/stays/chat",
            json={
                "property_id": "prop_josire_residence",
                "guest_name": guest_name,
                "guest_email": "clara.josire@partner.org",
                "message": "Can we get a 15% discount for 3 nights in the Classic Lake Suite?",
                "history": [
                    {"role": "user", "content": "Hello Alice, I would like to book the Classic Lake Suite for 3 nights."},
                    {"role": "assistant", "content": d1["reply"]},
                ],
            },
        )
        assert c2.status_code == 200
        d2 = c2.json()
        assert d2["requires_approval"] is True
        appr_id = d2["approval_id"]
        assert appr_id

        appr_by_id = (await ac.get("/api/approvals?property_id=prop_josire_residence")).json()
        appr_by_slug = (await ac.get("/api/approvals?property_id=josire-residence")).json()
        appr_khotels = (await ac.get("/api/approvals?property_id=prop_khotels_entebbe")).json()
        assert any(a["id"] == appr_id for a in appr_by_id)
        assert any(a["id"] == appr_id for a in appr_by_slug)
        assert all(a["id"] != appr_id for a in appr_khotels)

        stats_slug = (await ac.get("/api/approvals/stats?property_id=josire-residence")).json()
        assert "median_turnaround_minutes" in stats_slug

        dossier = (await ac.get(f"/api/guests/dossier/{appr_id}")).json()
        assert dossier["property_id"] == "prop_josire_residence"
        assert "/hotel/josire-residence/checkout" in dossier["deposit_payment_url"]
        assert dossier["ref_code"] != "KH-CLARA-ISO"

        # 3. Resolve approval in Ops -> guest confirms -> instant Josire deposit link
        res_appr = await ac.post(
            f"/api/approvals/{appr_id}/resolve",
            json={
                "outcome": "approved",
                "resolved_by": "Mr Kash (GM)",
                "notes": "Approved 15% direct package for Josire Residence",
                "is_gm_override": True,
            },
        )
        assert res_appr.status_code == 200

        c3 = await ac.post(
            "/api/stays/chat",
            json={
                "property_id": "prop_josire_residence",
                "guest_name": guest_name,
                "message": "Yes, let's proceed!",
            },
        )
        assert c3.status_code == 200
        d3 = c3.json()
        assert d3["reply_source"] == "authority_terms_approved"
        assert "/hotel/josire-residence/checkout" in d3["reply"]

        # 4. Housekeeping request in chat -> Service SLA Queue for Josire (Grace Nakato), isolated from KHotels
        c4 = await ac.post(
            "/api/stays/chat",
            json={
                "property_id": "prop_josire_residence",
                "guest_name": guest_name,
                "message": "Grace, can we request an extra twin bed setup in Room 104?",
            },
        )
        assert c4.status_code == 200
        srv_id = c4.json()["service_request_id"]
        assert srv_id
        jos_srv = (await ac.get("/api/properties/josire-residence/service-requests")).json()["requests"]
        kh_srv = (await ac.get("/api/properties/prop_khotels_entebbe/service-requests")).json()["requests"]
        matched_srv = next((r for r in jos_srv if r["id"] == srv_id), None)
        assert matched_srv is not None
        assert matched_srv["department"] == "housekeeping"
        assert "Grace" in matched_srv["assigned_staff_name"]
        assert all(r["id"] != srv_id for r in kh_srv)

        # 5. Flight mention in chat -> Flight Radar / Chauffeur table on Josire Ops only
        c5 = await ac.post(
            "/api/stays/chat",
            json={
                "property_id": "prop_josire_residence",
                "guest_name": guest_name,
                "message": "I am arriving on flight QR 1383 at Entebbe Airport, please arrange airport pickup.",
            },
        )
        assert c5.status_code == 200
        assert "Flight" in (c5.json()["decision"].get("extracted_slots") or {})
        jos_flights = (await ac.get("/api/properties/josire-residence/flights")).json()
        kh_flights = (await ac.get("/api/properties/prop_khotels_entebbe/flights")).json()
        assert any(f["flight_number"] == "QR1383" for f in jos_flights)
        assert all(f["flight_number"] != "QR1383" or f["guest_name"] != guest_name for f in kh_flights)

        # 6. OTA hesitation in chat -> Abandoned Intelligence on Josire Ops with localized offer & KHotels untouched
        c6 = await ac.post(
            "/api/stays/chat",
            json={
                "property_id": "prop_josire_residence",
                "guest_name": guest_name,
                "message": "This is too expensive, I found a cheaper rate on Booking.com!",
            },
        )
        assert c6.status_code == 200
        ab_id = c6.json()["abandoned_insight_id"]
        assert ab_id
        jos_ab = (await ac.get("/api/properties/josire-residence/abandoned-intelligence")).json()["items"]
        kh_ab = (await ac.get("/api/properties/prop_khotels_entebbe/abandoned-intelligence")).json()["items"]
        matched_ab = next((i for i in jos_ab if i["id"] == ab_id), None)
        assert matched_ab is not None
        assert "559102" not in matched_ab["winback_offer"]
        assert "Victoria Hall" not in matched_ab["winback_offer"]
        orig_kh_ab = next(i for i in kh_ab if i["id"] == "ab_khotels_clara_iso")
        assert orig_kh_ab["chat_excerpt"] == "KHotels original excerpt"


@pytest.mark.asyncio
async def test_josire_webhook_auth_svix_imap_cron_exit_poll_and_service_chat_parity(parity_env, monkeypatch):
    """Verify strict webhook auth + Svix HMAC, /internal/ota/poll-imap cron, scoped win-back, 1-tap poll, and service-chat slug parity."""
    import base64
    import hashlib
    import hmac
    import time

    wh_secret = "whsec_dGVzdF9qb3NpcmVfc2VjcmV0XzEyMzQ1Njc4OTA="
    monkeypatch.setenv("INTERNAL_API_TOKEN", "test_internal_cron_token")
    get_settings.cache_clear()

    # Configure webhook secret + Josire IMAP override + pre-seed two same-named abandoned rows + Josire stay
    async with parity_env["session_scope"]() as session:
        cfg_jos = await HotelDomainService.get_or_create_property_config(session, "prop_josire_residence")
        cfg_jos.ota_inbound_webhook_secret = wh_secret
        cfg_jos.ota_imap_host = "mail.josire-test.ug"
        cfg_jos.ota_imap_user = "bookings@josire-test.ug"
        cfg_jos.ota_imap_password = "fake-josire-imap-pass"

        session.add(
            OtaBookingLogORM(
                id="ota_jos_svc_chat_01",
                property_id="prop_josire_residence",
                case_id="stay_jos_svc_chat_01",
                source_channel="direct_booking",
                ota_confirmation_no="BK-JOS-SVC-01",
                guest_name="Miriam Ochieng",
                guest_email="miriam.ochieng@partner.org",
                check_in_date="2026-12-20",
                check_out_date="2026-12-22",
                room_type_name="Classic Lake Suite",
                payout_total_usd=380.0,
                processing_status="checked_in",
                raw_email_subject="Checked In",
                raw_email_snippet="[Room: 108]",
            )
        )
        for idx_p, (pid, abid, cid) in enumerate(
            [
                ("prop_josire_residence", "ab_shared_josire", "case_shared_josire"),
                ("prop_khotels_entebbe", "ab_shared_khotels", "case_shared_khotels"),
            ]
        ):
            session.add(
                AbandonedBookingInsightORM(
                    id=abid,
                    property_id=pid,
                    case_id=cid,
                    guest_name="Shared Name",
                    source_channel="Direct Concierge",
                    room_type_name="Classic Room",
                    stay_nights=2,
                    value_at_risk_usd=360.0 + idx_p,
                    drop_off_stage="quote_opened",
                    lifecycle_state="abandoned",
                    one_tap_poll_sent=True,
                    ai_classified_reason="price_too_high",
                    ai_confidence=0.9,
                    churn_risk_score=75,
                    lead_priority_score=65,
                    lead_score_breakdown_json="[]",
                    chat_excerpt="Shared guest quote",
                    winback_offer="Shared offer",
                    winback_status="pending",
                )
            )
        await session.flush()

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        webhook_url = "/api/properties/josire-residence/webhooks/resend/inbound"
        payload_bytes = json.dumps(
            {
                "subject": "Booking.com confirmation - BK-JOS-SEC-01 for Samuel Kato",
                "text": (
                    "Guest name: Samuel Kato\n"
                    "Check-in: 2026-12-26\n"
                    "Check-out: 2026-12-28\n"
                    "Room: Classic Lake Suite\n"
                    "Total: $400.00\n"
                    "Email: samuel.kato@partner.org"
                ),
            }
        ).encode("utf-8")

        # 1a. Missing secret / signature -> 401
        r_missing = await ac.post(
            webhook_url, content=payload_bytes, headers={"Content-Type": "application/json"}
        )
        assert r_missing.status_code == 401

        # 1b. Wrong X-OTA-Webhook-Secret -> 401
        r_wrong = await ac.post(
            webhook_url,
            content=payload_bytes,
            headers={"Content-Type": "application/json", "X-OTA-Webhook-Secret": "wrong_secret"},
        )
        assert r_wrong.status_code == 401

        # 1c. Matching X-OTA-Webhook-Secret -> 200
        r_plain_ok = await ac.post(
            webhook_url,
            content=payload_bytes,
            headers={"Content-Type": "application/json", "X-OTA-Webhook-Secret": wh_secret},
        )
        assert r_plain_ok.status_code == 200
        assert r_plain_ok.json()["property_id"] == "prop_josire_residence"

        # 1d. Valid Svix HMAC signature -> 200
        svix_id = "msg_josire_svix_001"
        now_ts = int(time.time())
        secret_bytes = base64.b64decode(wh_secret.removeprefix("whsec_"))
        sig_payload = f"{svix_id}.{now_ts}.".encode("utf-8") + payload_bytes
        valid_sig = base64.b64encode(
            hmac.new(secret_bytes, sig_payload, hashlib.sha256).digest()
        ).decode("ascii")
        r_svix_ok = await ac.post(
            webhook_url,
            content=payload_bytes,
            headers={
                "Content-Type": "application/json",
                "svix-id": svix_id,
                "svix-timestamp": str(now_ts),
                "svix-signature": f"v1,{valid_sig}",
            },
        )
        assert r_svix_ok.status_code == 200
        assert r_svix_ok.json()["confirmation_no"] == "BK-JOS-SEC-01"

        # 1e. Tampered Svix signature -> 401
        r_svix_bad = await ac.post(
            webhook_url,
            content=payload_bytes,
            headers={
                "Content-Type": "application/json",
                "svix-id": svix_id,
                "svix-timestamp": str(now_ts),
                "svix-signature": "v1,dGFtcGVyZWRfc2lnbmF0dXJl",
            },
        )
        assert r_svix_bad.status_code == 401

        # 1f. Expired Svix timestamp (>300s) -> 401
        old_ts = now_ts - 600
        old_sig = base64.b64encode(
            hmac.new(
                secret_bytes,
                f"{svix_id}.{old_ts}.".encode("utf-8") + payload_bytes,
                hashlib.sha256,
            ).digest()
        ).decode("ascii")
        r_svix_old = await ac.post(
            webhook_url,
            content=payload_bytes,
            headers={
                "Content-Type": "application/json",
                "svix-id": svix_id,
                "svix-timestamp": str(old_ts),
                "svix-signature": f"v1,{old_sig}",
            },
        )
        assert r_svix_old.status_code == 401

        # 2. Scheduled /internal/ota/poll-imap endpoint polls configured properties
        polled_props: list[str] = []

        async def _fake_poll_imap(session, property_id: str, **_kwargs):
            polled_props.append(property_id)
            return []

        with patch("app.services.ota_email_parser.poll_cpanel_imap_inbox", side_effect=_fake_poll_imap):
            r_unauth = await ac.post("/internal/ota/poll-imap")
            assert r_unauth.status_code in (401, 403)
            r_cron = await ac.post(
                "/internal/ota/poll-imap",
                headers={"Authorization": "Bearer test_internal_cron_token"},
            )
            assert r_cron.status_code == 200
            cron_data = r_cron.json()
            assert "prop_josire_residence" in polled_props
            assert cron_data["properties_polled"] == len(polled_props)

        # 3. Tenant-scoped mark_abandoned_lead_recovered leaves KHotels intact
        async with parity_env["session_scope"]() as session:
            updated_cnt = await HotelDomainService.mark_abandoned_lead_recovered(
                session,
                case_id=None,
                guest_name="Shared Name",
                property_id="prop_josire_residence",
            )
            assert updated_cnt == 1
            jos_row = await session.get(AbandonedBookingInsightORM, "ab_shared_josire")
            kh_row = await session.get(AbandonedBookingInsightORM, "ab_shared_khotels")
            assert jos_row.lifecycle_state == "won_back"
            assert kh_row.lifecycle_state == "abandoned"

        # 4. Homepage 1-tap exit-poll -> persists localized Josire abandoned lead & wired in landing HTML
        poll_res = await ac.post(
            "/api/cases/landing_poll_josire_test/exit-poll",
            json={
                "poll_response": "payment_friction",
                "notes": "Homepage 1-tap rate guarantee poll",
                "property_id": "josire-residence",
                "guest_name": "Miriam Ochieng",
                "guest_email": "miriam.ochieng@partner.org",
                "source_channel": "Homepage 1-Tap Guarantee Poll",
            },
        )
        assert poll_res.status_code == 200
        pdata = poll_res.json()
        assert pdata["property_id"] == "prop_josire_residence"
        assert "619421" in pdata["winback_offer"]
        assert "559102" not in pdata["winback_offer"]

        jos_ab = (await ac.get("/api/properties/josire-residence/abandoned-intelligence")).json()["items"]
        assert any(i["case_id"] == "landing_poll_josire_test" and i["guest_name"] == "Miriam Ochieng" for i in jos_ab)

        landing_html = (await ac.get("/hotel/josire-residence")).text
        assert "/exit-poll" in landing_html
        assert "Homepage 1-Tap Guarantee Poll" in landing_html

        # 5. Service chat & nudge endpoints accept property slug "josire-residence"
        svc_msg = await ac.post(
            "/api/stays/BK-JOS-SVC-01/service-chat/messages",
            json={
                "property_id": "josire-residence",
                "room_number": "108",
                "guest_name": "Miriam Ochieng",
                "message": "Please bring grilled tilapia and fresh passion juice to Room 108",
            },
        )
        assert svc_msg.status_code == 200
        req_id = svc_msg.json()["request_id"]
        jos_srv = (await ac.get("/api/properties/josire-residence/service-requests")).json()["requests"]
        kh_srv = (await ac.get("/api/properties/prop_khotels_entebbe/service-requests")).json()["requests"]
        assert any(r["id"] == req_id for r in jos_srv)
        assert all(r["id"] != req_id for r in kh_srv)

        svc_nudge = await ac.post(
            "/api/stays/BK-JOS-SVC-01/service-chat/nudge",
            json={
                "property_id": "josire-residence",
                "room_number": "108",
                "guest_name": "Miriam Ochieng",
                "reason": "Heading to airport soon",
            },
        )
        assert svc_nudge.status_code == 200
