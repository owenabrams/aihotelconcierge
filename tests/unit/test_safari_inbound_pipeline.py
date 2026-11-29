# Copyright 2026 Safari Client Onboarding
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
"""Unit tests for Safari Inbound Email Ingestion Pipeline (Resend + Jev + Sage2)."""

import pytest
from unittest.mock import AsyncMock, MagicMock
from app.db import session_scope
from app.services.safari_inbound_service import (
    is_safari_inbound_email,
    ingest_safari_inquiry_email,
)
from app.state_schema import SafariJourneyStep


def test_is_safari_inbound_email_detection():
    """Verify classification between Safari inquiries and Hotel OTA bookings."""
    # 1. Addressed to Big Ten Safaris
    assert is_safari_inbound_email(
        to_email="reservations@bigtensafaris.com",
        subject="Trip Inquiry",
        body="Hello, we want to book a trip.",
    ) is True

    # 2. SafariBookings lead
    assert is_safari_inbound_email(
        to_email="inbound@webhook.com",
        subject="SafariBookings Lead - John Smith (Uganda 6 Days)",
        body="Client requested a 6-day gorilla and wildlife tour.",
    ) is True

    # 3. Safari Keywords
    assert is_safari_inbound_email(
        to_email="info@travel.com",
        subject="Gorilla Trekking & Nile Cruise Inquiry",
        body="We are 2 adults looking to do gorilla trekking in Bwindi and game drives.",
    ) is True

    # 4. Hotel OTA Booking Confirmation -> MUST NOT be classified as Safari
    assert is_safari_inbound_email(
        to_email="reservations@khotels.ug",
        subject="Booking.com confirmation - BK-9948201 for Amanda Cross",
        body="Guest name: Amanda Cross\nCheck-in: 2026-10-25\nRoom: Classic Lake Suite",
    ) is False


@pytest.mark.asyncio
async def test_ingest_safari_inquiry_standard_flow():
    """Test standard safari inquiry: Jev + Sage2 extraction, Case creation, and proposal dispatch."""
    mock_email_provider = MagicMock()
    mock_email_provider.send = AsyncMock(return_value={"id": "msg_test_123"})

    subject = "Inquiry: 6-day Mountain Gorilla & Wildlife Safari for 2"
    body = (
        "Hi Big Ten Safaris Team,\n"
        "My wife and I (2 people) are planning a trip to Uganda in October 2026 for 6 days.\n"
        "We want to see the mountain gorillas in Bwindi and do a boat cruise on the Nile.\n"
        "Our total budget is around $4,500 USD.\n"
        "Best regards,\n"
        "Dr. David Miller\n"
        "david.miller@example.com"
    )

    async with session_scope() as session:
        result = await ingest_safari_inquiry_email(
            session=session,
            subject=subject,
            body=body,
            from_email="Dr. David Miller <david.miller@example.com>",
            to_email="reservations@bigtensafaris.com",
            email_provider=mock_email_provider,
        )

        assert result["status"] == "success"
        assert result["routing"] == "safari"
        assert result["client_name"] == "Dr. David Miller"
        assert result["client_email"] == "david.miller@example.com"
        assert result["outfitter"] == "Big Ten Safaris"
        assert result["auto_reply_safe"] is True
        assert result["proposal_sent"] is True
        assert result["step"] == SafariJourneyStep.PROPOSAL_SENT.value
        assert result["extracted_dimensions"]["party_size"] == 2
        assert "Mountain Gorillas" in str(result["extracted_dimensions"]["wishlist_items"]) or "gorilla" in str(result["extracted_dimensions"]["wishlist_items"]).lower()

        # Check that email provider was called with Big Ten Safaris sender
        assert mock_email_provider.send.called
        call_kwargs = mock_email_provider.send.call_args[1]
        assert call_kwargs["to"] == "david.miller@example.com"
        assert "reservations@bigtensafaris.com" in call_kwargs["from_email"]
        assert "Big Ten Safaris" in call_kwargs["from_email"]


@pytest.mark.asyncio
async def test_ingest_safari_inquiry_custom_quote_escalation():
    """Test private air charter / VIP escalation flow: flags case for salesperson."""
    mock_email_provider = MagicMock()
    mock_email_provider.send = AsyncMock(return_value={"id": "msg_test_456"})

    subject = "Urgent: Private Helicopter Charter & Luxury Gorilla Buyout"
    body = (
        "Hello,\n"
        "We need a private air charter and helicopter transfers from Entebbe to Bwindi for a group of 12 VIPs.\n"
        "We require exclusive lodge buyout and bespoke logistics.\n"
        "Regards,\n"
        "Lady Victoria Sterling\n"
        "victoria@sterling-holdings.co.uk"
    )

    async with session_scope() as session:
        result = await ingest_safari_inquiry_email(
            session=session,
            subject=subject,
            body=body,
            from_email="Lady Victoria Sterling <victoria@sterling-holdings.co.uk>",
            to_email="reservations@bigtensafaris.com",
            email_provider=mock_email_provider,
        )

        assert result["status"] == "success"
        assert result["routing"] == "safari"
        assert result["auto_reply_safe"] is False
        assert result["escalated_to_staff"] is True
        assert result["step"] == SafariJourneyStep.QUALIFYING.value
        assert result["intent"] in ("private_air_charter", "large_group_block")

        # Check that acknowledgement was sent via Resend
        assert mock_email_provider.send.called
        call_kwargs = mock_email_provider.send.call_args[1]
        assert call_kwargs["to"] == "victoria@sterling-holdings.co.uk"
        assert "reservations@bigtensafaris.com" in call_kwargs["from_email"]


def test_resend_inbound_webhook_routing():
    """Verify POST /api/webhooks/resend/inbound routes dynamically between Safari and Hotel pipelines."""
    from starlette.testclient import TestClient
    from app.fast_api_app import app

    client = TestClient(app)

    # 1. Safari Outfitter email to Big Ten Safaris
    safari_resp = client.post(
        "/api/webhooks/resend/inbound",
        json={
            "to": "reservations@bigtensafaris.com",
            "from": "Amanda Cross <amanda@globetrotter.org>",
            "subject": "Uganda Gorilla Safari Inquiry",
            "text": "We want to book a 5-day gorilla safari in Bwindi for 2 people with a budget of 4000 USD.",
        },
    )
    assert safari_resp.status_code == 200
    safari_data = safari_resp.json()
    assert safari_data["routing"] == "safari"
    assert safari_data["outfitter"] == "Big Ten Safaris"
    assert safari_data["step"] == "PROPOSAL_SENT"
    assert "reservations@bigtensafaris.com" in safari_data["sender_identity"]

    # 2. Hotel OTA Booking email to KHotels Entebbe
    hotel_resp = client.post(
        "/api/webhooks/resend/inbound",
        json={
            "to": "reservations@khotels.ug",
            "from": "Booking.com <noreply@booking.com>",
            "subject": "Booking.com confirmation - BK-9948201 for Amanda Cross",
            "text": "Guest name: Amanda Cross\nCheck-in: 2026-10-25\nCheck-out: 2026-10-28\nRoom: Classic Lake Suite\nTotal: $570.00\nEmail: amanda@globetrotter.org",
        },
    )
    assert hotel_resp.status_code == 200
    hotel_data = hotel_resp.json()
    assert hotel_data["status"] == "success"
    assert hotel_data["channel"] == "booking_com"
    assert hotel_data["property_id"] == "prop_khotels_entebbe"
    assert hotel_data["guest_name"] == "Amanda Cross"
