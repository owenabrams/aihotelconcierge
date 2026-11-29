"""Unit tests for Bespoke / Unique In-House Guest Service Requests (F&B, Housekeeping, Transport)
and Dynamic Folio Posting with 10-Minute SLA Tracking.
"""

import pytest
from httpx import ASGITransport, AsyncClient

from app.fast_api_app import app


@pytest.mark.asyncio
async def test_bespoke_fb_dietary_request_routed_to_chef_emmanuel():
    """Verify unique F&B culinary request with custom dietary notes routes to Chef Emmanuel with 10-min SLA."""
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as ac:
        res = await ac.post(
            "/api/properties/prop_khotels_entebbe/service-requests",
            json={
                "stay_ref": "BK-9948102",
                "guest_name": "Amb. Jean-Luc Moreau",
                "room_number": "301 (Classic Lake Suite)",
                "department": "f_and_b",
                "request_title": "Bespoke Dinner: Grilled Nile Perch with Asparagus",
                "requested_items": "Grilled Nile Perch with extra lemon, no garlic, no dairy/butter. Side of steamed asparagus. [Immediate 10-Min Live SLA]",
                "amount_usd": 26.0,
            },
        )
        assert res.status_code == 200
        data = res.json()
        assert data["status"] in ("pending", "alternative_suggested")
        assert data["item_available"] is True
        assert data["sla_target_minutes"] == 10
        assert "Chef Emmanuel" in data["assigned_staff_name"]
        assert "Executive Kitchen" in data["assigned_staff_role"]


@pytest.mark.asyncio
async def test_bespoke_housekeeping_request_routed_to_grace_nakato():
    """Verify unique Housekeeping request with baby cot and hypoallergenic bedding routes to Grace Nakato ($0 complimentary)."""
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as ac:
        res = await ac.post(
            "/api/properties/prop_khotels_entebbe/service-requests",
            json={
                "stay_ref": "BK-9948102",
                "guest_name": "Amb. Jean-Luc Moreau",
                "room_number": "301 (Classic Lake Suite)",
                "department": "housekeeping",
                "request_title": "Baby Cot & Hypoallergenic Pillow Setup",
                "requested_items": "2 extra firm feather pillows, baby cot with warm blankets, garment steamer. [Target Scheduled Time: 20:30]",
                "amount_usd": 0.0,
            },
        )
        assert res.status_code == 200
        data = res.json()
        assert data["item_available"] is True
        assert "Grace Nakato" in data["assigned_staff_name"]
        assert "Executive Housekeeping" in data["assigned_staff_role"]


@pytest.mark.asyncio
async def test_bespoke_transport_early_airport_dispatch():
    """Verify unique early-morning airport transport request routes to Godfrey (Chauffeur UBJ 241)."""
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as ac:
        res = await ac.post(
            "/api/properties/prop_khotels_entebbe/service-requests",
            json={
                "stay_ref": "BK-9948102",
                "guest_name": "Amb. Jean-Luc Moreau",
                "room_number": "301 (Classic Lake Suite)",
                "department": "transport",
                "request_title": "Early EBB Airport Chauffeur Dispatch for Flight KQ414",
                "requested_items": "EBB departure for flight KQ414 at 4:30 AM, 3 large safari duffels, wake-up call at 3:45 AM. [Target Scheduled Time: 04:30]",
                "amount_usd": 0.0,
            },
        )
        assert res.status_code == 200
        data = res.json()
        assert data["item_available"] is True
        assert "Godfrey" in data["assigned_staff_name"]
        assert "Airport Logistics" in data["assigned_staff_role"]


@pytest.mark.asyncio
async def test_complete_service_request_with_custom_folio_pricing():
    """Verify ops can set custom pricing when serving an off-menu bespoke order."""
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as ac:
        # 1. Create bespoke request
        res1 = await ac.post(
            "/api/properties/prop_khotels_entebbe/service-requests",
            json={
                "stay_ref": "BK-9948102",
                "guest_name": "Amb. Jean-Luc Moreau",
                "room_number": "301",
                "department": "f_and_b",
                "request_title": "Off-Menu Whole Tilapia Stew",
                "requested_items": "Traditional whole tilapia stew with ugali and sukuma wiki for 2 guests.",
                "amount_usd": 0.0,
            },
        )
        req_id = res1.json()["id"]

        # 2. Complete and post custom price of $28.50
        res2 = await ac.post(
            f"/api/properties/prop_khotels_entebbe/service-requests/{req_id}/action",
            json={"action": "complete_post_folio", "custom_amount_usd": 28.50},
        )
        assert res2.status_code == 200
        d2 = res2.json()
        assert d2["folio_posted"] is True
        assert "$28.50" in d2["message"]


@pytest.mark.asyncio
async def test_guest_pwa_renders_unique_request_studio_ui():
    """Verify the Guest PWA (/hotel/guest) renders Department Tabs, Mode Switcher, and 1-Tap Chips."""
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as ac:
        res = await ac.get("/hotel/guest?property_id=prop_khotels_entebbe")
        assert res.status_code == 200
        html = res.text

        # Verify Department Selector Tabs
        assert "deptTab_f_and_b" in html
        assert "deptTab_housekeeping" in html
        assert "deptTab_transport" in html
        assert "deptTab_front_desk" in html

        # Verify Mode Switcher
        assert "modeBtn_quick" in html
        assert "modeBtn_custom" in html

        # Verify Bespoke Studio Containers & Chips
        assert "serviceCustomContainer" in html
        assert "guestCustomServiceTitle" in html
        assert "guestCustomServiceNotes" in html
        assert "serviceContextChips" in html
        assert "guestDeliveryTimeSelect" in html
        assert "addServiceChip" in html
