"""Unit tests for Layer 3 OTA Bridge: Resend Inbound webhook & Manual walk-in ingestion."""
from __future__ import annotations

import uuid
from contextlib import asynccontextmanager
from unittest.mock import patch

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.fast_api_app import app
from app.db import create_all_tables, get_session_factory, ensure_default_company
from app.hotel_seed import ensure_hotel_seed_data


@pytest.fixture
async def db_url(tmp_path) -> str:
    path = tmp_path / f"test_ota_{uuid.uuid4().hex}.db"
    url = f"sqlite+aiosqlite:///{path}"
    await create_all_tables(url)
    return url


@pytest.fixture
async def session(db_url: str):
    factory = get_session_factory(db_url)
    async with factory() as sess:
        yield sess


@pytest.mark.asyncio
async def test_resend_inbound_ota_webhook_parsing(session: AsyncSession):
    """Test that inbound OTA emails from Booking.com are parsed accurately via Resend webhook."""
    company = await ensure_default_company(session)
    await ensure_hotel_seed_data(session, company.id)

    @asynccontextmanager
    async def mock_session_scope():
        yield session

    with patch("app.fast_api_app.session_scope", mock_session_scope):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            webhook_payload = {
                "subject": "Booking.com confirmation - BK-77441199 for Marcus Vance",
                "text": """
                Booking number: BK-77441199
                Guest name: Marcus Vance
                Check-in: 2026-11-01
                Check-out: 2026-11-05
                Room type: Classic Lake Suit
                Total payout: $760.00
                Guest email: marcus.vance@safari-intl.com
                Phone: +256 701 445566
                Special request: Arriving via Entebbe airport, vegetarian diet options.
                """,
                "from": "customer-service@booking.com",
                "property_id": "prop_khotels_entebbe",
            }
            res = await client.post("/api/webhooks/resend/inbound", json=webhook_payload)
            assert res.status_code == 200, res.text
            data = res.json()
            assert data["status"] == "success"
            assert data["channel"] == "booking_com"
            assert data["confirmation_no"] == "BK-77441199"
            assert "Marcus Vance" in data["guest_name"]

            # Verify it is stored in property bookings
            res_list = await client.get("/api/properties/prop_khotels_entebbe/ota-bookings")
            assert res_list.status_code == 200
            bookings = res_list.json()
            found = next((b for b in bookings if b["ota_confirmation_no"] == "BK-77441199"), None)
            assert found is not None
            assert found["guest_email"] == "marcus.vance@safari-intl.com"
            assert found["payout_total_usd"] == 760.0


@pytest.mark.asyncio
async def test_manual_walkin_direct_ingestion(session: AsyncSession):
    """Test front desk direct entry for walk-in or phone reservations."""
    company = await ensure_default_company(session)
    await ensure_hotel_seed_data(session, company.id)

    @asynccontextmanager
    async def mock_session_scope():
        yield session

    with patch("app.fast_api_app.session_scope", mock_session_scope):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            walkin_payload = {
                "source_channel": "direct_walkin",
                "guest_name": "Ambassador Grace Nakato",
                "guest_email": "ambassador.grace@mofa.go.ug",
                "check_in_date": "2026-11-10",
                "check_out_date": "2026-11-14",
                "room_type_name": "Junior Lake Suit",
                "payout_total_usd": 800.0,
                "special_requests": "VIP diplomatic protocol, quiet high floor",
            }
            res = await client.post("/api/properties/prop_khotels_entebbe/ota-bookings", json=walkin_payload)
            assert res.status_code == 200, res.text
            result = res.json()
            assert result["status"] == "created"
            assert result["guest_name"] == "Ambassador Grace Nakato"
            assert result["channel"] == "direct_walkin"
            assert result["ota_confirmation_no"].startswith("DIR-")


@pytest.mark.asyncio
async def test_multi_ota_pointer_parsing_expedia_agoda_resavenue_tripcom():
    """Verify pointer extraction across Expedia, Agoda, ResAvenue, and Trip.com including HTML & dates."""
    from app.services.ota_email_parser import parse_ota_confirmation_email

    # 1. Expedia (HTML email with human dates & comma price)
    exp = parse_ota_confirmation_email(
        "Expedia Partner Central - New Confirmed Reservation",
        """
        <div><p>Itinerary #: <b>EXP-8841209</b></p>
        <p>Lead Guest: Elena Vance</p>
        <p>Guest Email: elena.vance@example.org</p>
        <p>Guest Phone: +44 7700 900412</p>
        <p>Check-in: 24 Nov 2026</p>
        <p>Check-out: 28 Nov 2026</p>
        <p>Room Type: Executive Lake Suite</p>
        <p>Adults: 2 | Children: 1</p>
        <p>Total Payout: $1,250.00</p>
        <p>Special Requests: Arriving on flight EK 729 at 14:15, vegan breakfast needed.</p></div>
        """,
    )
    assert exp.source_channel == "expedia"
    assert exp.ota_confirmation_no == "EXP-8841209"
    assert exp.guest_name == "Elena Vance"
    assert exp.guest_email == "elena.vance@example.org"
    assert exp.check_in_date == "2026-11-24"
    assert exp.check_out_date == "2026-11-28"
    assert exp.num_adults == 2
    assert exp.num_children == 1
    assert exp.payout_total_usd == 1250.0
    assert exp.flight_number == "EK729"
    assert exp.dietary_notes and "Vegan" in exp.dietary_notes

    # 2. ResAvenue (forwarded via cPanel / codetales.co)
    rav = parse_ota_confirmation_email(
        "ResAvenue Instant Booking Voucher - RAV-552019",
        """
        Booking No: RAV-552019
        Guest Name: Kenneth Ochieng
        Guest Email: kenneth.o@ea-ventures.ke
        Mobile: +254 722 331100
        Check-in: November 29, 2026
        Check-out: December 02, 2026
        Room Category: Deluxe Double Lake View
        Guests: 2 adults
        Meal Plan: Half Board
        Amount: USD 640.00
        Forwarded to: reservations@codetales.co
        """,
    )
    assert rav.source_channel == "resavenue"
    assert rav.ota_confirmation_no == "RAV-552019"
    assert rav.guest_email == "kenneth.o@ea-ventures.ke"
    assert rav.check_in_date == "2026-11-29"
    assert rav.check_out_date == "2026-12-02"
    assert rav.num_adults == 2
    assert rav.meal_plan == "Half Board"
    assert rav.payout_total_usd == 640.0

    # 3. Trip.com & Agoda
    trp = parse_ota_confirmation_email(
        "Trip.com Confirmed Booking - TRP-90312",
        "Guest Name: Mei Chen\nCheck-in: 12/12/2026\nCheck-out: 15/12/2026\nRoom: Classic Twin Room\nEmail: mei.chen@globalmail.org\nTotal: $510.00",
    )
    assert trp.source_channel == "trip_com"
    assert trp.ota_confirmation_no == "TRP-90312"
    assert trp.check_in_date == "2026-12-12"
    assert trp.check_out_date == "2026-12-15"

    agd = parse_ota_confirmation_email(
        "Agoda Booking Confirmation #AGD-771902",
        "Customer Name: Thomas Weber\nCustomer Email: t.weber@munich.example\nCheck-in: 2026-12-20\nCheck-out: 2026-12-23\nRoom Type: Classic Room\nTotal: 540.00",
    )
    assert agd.source_channel == "agoda"
    assert agd.ota_confirmation_no == "AGD-771902"
    assert agd.guest_email == "t.weber@munich.example"


@pytest.mark.asyncio
async def test_resend_native_webhook_envelope_and_flight_auto_registration(session: AsyncSession):
    """Verify Resend native `{type: email.received, data: {...}}` webhook ingests Booking.com + registers flight."""
    company = await ensure_default_company(session)
    await ensure_hotel_seed_data(session, company.id)

    @asynccontextmanager
    async def mock_session_scope():
        yield session

    with patch("app.fast_api_app.session_scope", mock_session_scope):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            payload = {
                "type": "email.received",
                "data": {
                    "from": "Booking.com <noreply@booking.com>",
                    "to": ["reservations@codetales.co"],
                    "subject": "Booking.com confirmation - BK-8812340",
                    "html": (
                        "<p><strong>Booking number:</strong> BK-8812340</p>"
                        "<p><strong>Guest name:</strong> Dr. Sofia Alvarez</p>"
                        "<p><strong>Guest Email:</strong> sofia.alvarez@clinic.org</p>"
                        "<p><strong>Phone:</strong> +34 611 223344</p>"
                        "<p><strong>Check-in:</strong> 2026-11-26</p>"
                        "<p><strong>Check-out:</strong> 2026-11-29</p>"
                        "<p><strong>Adults:</strong> 2</p>"
                        "<p><strong>Room type:</strong> Junior Lake Suite</p>"
                        "<p><strong>Total:</strong> $820.00</p>"
                        "<p><strong>Special Requests:</strong> Landing on flight QR 1383 at 13:30, vegetarian meals.</p>"
                    ),
                },
                "property_id": "prop_khotels_entebbe",
            }
            res = await client.post("/api/webhooks/resend/inbound", json=payload)
            assert res.status_code == 200, res.text
            data = res.json()
            assert data["status"] == "success"
            assert data["channel"] == "booking_com"
            assert data["confirmation_no"] == "BK-8812340"
            assert data["guest_name"] == "Dr. Sofia Alvarez"
            assert data["guest_email"] == "sofia.alvarez@clinic.org"
            assert data["num_adults"] == 2
            assert data["flight_number"] == "QR1383"
            assert "Flight" in data["extracted_slots"]
