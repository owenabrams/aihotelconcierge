"""Unit tests for In-House Guest Verification & Zero-Friction F&B Folio Billing.

Tests the 3 hospitality verification rails:
1. Rail 1 (Bedside QR code with token/room param)
2. Rail 2 (2-Factor Room # + Surname Verification)
3. Rail 3 (WhatsApp direct concierge channel resolution)
"""

import pytest
from httpx import ASGITransport, AsyncClient
from app.fast_api_app import app


@pytest.mark.asyncio
async def test_guest_in_house_verification_success_room_301():
    """Verify Amb. Jean-Luc Moreau in Room 301 succeeds and returns active folio details."""
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as ac:
        res = await ac.post(
            "/api/properties/prop_khotels_entebbe/verify-guest",
            json={
                "room_number": "301",
                "last_name": "Moreau",
            },
        )
        assert res.status_code == 200, res.text
        data = res.json()
        assert data["verified"] is True
        assert data["status"] == "verified"
        assert "Moreau" in data["guest_name"]
        assert "301" in data["room_number"]
        assert data["ota_confirmation_no"] == "BK-9948102"
        assert data["verification_rail"] == "2fa_room_and_lastname"


@pytest.mark.asyncio
async def test_guest_in_house_verification_success_room_104_jenkins():
    """Verify Sarah Jenkins in Room 104 succeeds."""
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as ac:
        res = await ac.post(
            "/api/properties/prop_khotels_entebbe/verify-guest",
            json={
                "room_number": "104",
                "last_name": "Jenkins",
            },
        )
        assert res.status_code == 200, res.text
        data = res.json()
        assert data["verified"] is True
        assert "Jenkins" in data["guest_name"]
        assert "104" in data["room_number"]


@pytest.mark.asyncio
async def test_guest_in_house_verification_success_room_112_obbo():
    """Verify Col. Patrick Obbo in Room 112 succeeds."""
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as ac:
        res = await ac.post(
            "/api/properties/prop_khotels_entebbe/verify-guest",
            json={
                "room_number": "112",
                "last_name": "Obbo",
            },
        )
        assert res.status_code == 200, res.text
        data = res.json()
        assert data["verified"] is True
        assert "Obbo" in data["guest_name"]
        assert "112" in data["room_number"]


@pytest.mark.asyncio
async def test_guest_in_house_verification_fails_invalid_room():
    """Verify non-existent room 999 returns 401 Unauthorized with helpful concierge guidance."""
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as ac:
        res = await ac.post(
            "/api/properties/prop_khotels_entebbe/verify-guest",
            json={
                "room_number": "999",
                "last_name": "Moreau",
            },
        )
        assert res.status_code == 401
        data = res.json()
        assert "Verification failed" in data["detail"]
        assert "Room 999" in data["detail"]


@pytest.mark.asyncio
async def test_guest_in_house_verification_fails_mismatched_last_name():
    """Verify incorrect last name for Room 301 returns 401 Unauthorized."""
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as ac:
        res = await ac.post(
            "/api/properties/prop_khotels_entebbe/verify-guest",
            json={
                "room_number": "301",
                "last_name": "Smithson",
            },
        )
        assert res.status_code == 401
        data = res.json()
        assert "Verification failed" in data["detail"]


@pytest.mark.asyncio
async def test_in_house_fb_order_and_folio_posting():
    """Verify an authenticated in-house guest creates an F&B ticket and posts to their folio."""
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as ac:
        # 1. Verify guest first
        v_res = await ac.post(
            "/api/properties/prop_khotels_entebbe/verify-guest",
            json={"room_number": "301", "last_name": "Moreau"},
        )
        assert v_res.status_code == 200
        verified = v_res.json()

        # 2. Place F&B in-room dining order
        order_res = await ac.post(
            "/api/properties/prop_khotels_entebbe/service-requests",
            json={
                "stay_ref": verified["ota_confirmation_no"],
                "guest_name": verified["guest_name"],
                "room_number": verified["room_number"],
                "catalog_key": "tilapia_fillet",
            },
        )
        assert order_res.status_code == 200
        order_data = order_res.json()
        assert order_data["item_available"] is True
        assert order_data["sla_target_minutes"] == 10
        assert "Chef Emmanuel" in order_data["assigned_staff_name"]

        # 3. Complete delivery and post to folio
        req_id = order_data["id"]
        post_res = await ac.post(
            f"/api/properties/prop_khotels_entebbe/service-requests/{req_id}/action",
            json={"action": "complete_post_folio"},
        )
        assert post_res.status_code == 200
        post_data = post_res.json()
        assert post_data["folio_posted"] is True
        assert post_data["status"] == "served_posted_to_folio"


@pytest.mark.asyncio
async def test_guest_pwa_html_contains_verification_rails():
    """Verify /hotel/guest HTML includes all 3 verification UI components and modal dialog."""
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as ac:
        res = await ac.get("/hotel/guest?property_id=prop_khotels_entebbe")
        assert res.status_code == 200
        html = res.text

        # Rail 1 & 2 cards
        assert "guestVerifiedCard" in html
        assert "guestUnverifiedCard" in html
        assert "roomVerifyDialog" in html
        assert "orderBillingIndicator" in html
        assert "submitRoomVerification" in html
        assert "openRoomVerifyModal" in html
