# Copyright 2026 Safari Client Onboarding / KHotels Concierge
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
"""Unit and Integration Tests for:
1. 'Why Customers Abandon Bookings & How We Solve It for the GM' (Use Case 2)
2. 'Pitch-Winning Additions (Section A.6)' (F&B 10-min SLA loop, 30/60/90 Pilot Rollout, 10-min Pitch Run-of-Show).
"""

from __future__ import annotations

import pytest
from httpx import ASGITransport, AsyncClient

from app.db import session_scope
from app.fast_api_app import app
from app.hotel_seed import ensure_hotel_seed_data


@pytest.fixture(autouse=True)
async def seed_hotel_data():
    """Ensure showcase property and seed stays/insights exist before each test."""
    async with session_scope() as session:
        await ensure_hotel_seed_data(session, "comp_default_khotels", target_prop_id="prop_khotels_entebbe")


@pytest.mark.asyncio
async def test_gm_abandoned_intelligence_dashboard_metrics():
    """Verify GM Abandoned Booking Intelligence dashboard endpoint returns revenue-at-risk and breakdown."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        res = await client.get("/api/properties/prop_khotels_entebbe/abandoned-intelligence")
        assert res.status_code == 200
        data = res.json()
        assert "summary" in data
        summary = data["summary"]
        assert "total_value_at_risk_usd" in summary
        assert "recovered_value_usd" in summary
        assert "reason_breakdown" in data
        assert "items" in data
        assert len(data["items"]) >= 1

        # Check lead fields
        first_lead = data["items"][0]
        assert "guest_name" in first_lead
        assert "value_at_risk_usd" in first_lead
        assert "drop_off_stage" in first_lead
        assert "ai_classified_reason" in first_lead
        assert "winback_offer" in first_lead


@pytest.mark.asyncio
async def test_layer2_one_tap_exit_poll_and_winback_trigger():
    """Verify Layer 2 One-Tap WhatsApp exit poll response updates insight and maps winback offer."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        # Submit 1-tap exit poll for stay_usaid_conf_2026
        poll_payload = {
            "poll_response": "found_cheaper_ota",
            "notes": "Saw £88 on Booking.com for long stay",
        }
        res_poll = await client.post("/api/cases/stay_usaid_conf_2026/exit-poll", json=poll_payload)
        assert res_poll.status_code == 200
        poll_data = res_poll.json()
        assert poll_data["status"] == "poll_recorded"
        assert poll_data["poll_response"] == "found_cheaper_ota"
        assert "winback_offer" in poll_data


@pytest.mark.asyncio
async def test_layer3_ai_thread_classification():
    """Verify Layer 3 AI thread classification endpoint accurately tags reason and winback concessions."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        # Fetch current items to get an ID
        res_list = await client.get("/api/properties/prop_khotels_entebbe/abandoned-intelligence")
        items = res_list.json()["items"]
        target_item_id = items[0]["id"]

        # Run AI classification with payload
        classify_payload = {
            "chat_excerpt": "Customer mentioned Booking.com has lower rate for the 24 nights stay.",
            "one_tap_poll_response": "found_cheaper_ota",
        }
        res_classify = await client.post(
            f"/api/properties/prop_khotels_entebbe/abandoned-intelligence/{target_item_id}/classify",
            json=classify_payload,
        )
        assert res_classify.status_code == 200
        c_data = res_classify.json()
        assert "reason_code" in c_data
        assert "confidence" in c_data
        assert "winback_offer" in c_data


@pytest.mark.asyncio
async def test_gm_winback_action_and_recovery():
    """Verify GM/Sales can dispatch a win-back offer or dormant snooze from the cockpit."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        res_list = await client.get("/api/properties/prop_khotels_entebbe/abandoned-intelligence")
        items = res_list.json()["items"]
        target_item_id = items[0]["id"]

        # Dispatch win-back offer action
        action_payload = {"action": "send_winback"}
        res_action = await client.post(
            f"/api/properties/prop_khotels_entebbe/abandoned-intelligence/{target_item_id}/action",
            json=action_payload,
        )
        assert res_action.status_code == 200
        res_json = res_action.json()
        assert res_json["status"] == "success"
        assert res_json["winback_status"] == "offer_sent"


@pytest.mark.asyncio
async def test_section_a6_in_house_fnb_sla_loop_and_chef_alternative():
    """Verify Section A.6: In-House F&B menu order with unavailable item triggers Chef Emmanuel alternative and 10-min SLA timer."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        # Request unavailable item (lobster thermidor)
        srv_payload = {
            "stay_ref": "stay_usaid_conf_2026",
            "guest_name": "Amb. Jean-Luc Moreau",
            "room_number": "301",
            "requested_items": "Out-of-Season Lobster Thermidor",
            "catalog_key": "lobster_thermidor",
        }
        res_srv = await client.post("/api/properties/prop_khotels_entebbe/service-requests", json=srv_payload)
        assert res_srv.status_code == 200
        srv_data = res_srv.json()

        # Invariant 1: item_available is False
        assert srv_data["item_available"] is False
        # Invariant 2: Chef alternative is suggested
        assert srv_data["alternative_offered"] is not None
        assert "Nile Perch" in srv_data["alternative_offered"]
        # Invariant 3: 10-minute SLA clock is running with Chef Emmanuel
        assert srv_data["sla_target_minutes"] == 10
        assert srv_data["assigned_staff_name"] == "Chef Emmanuel"


@pytest.mark.asyncio
async def test_section_a6_ops_view_rendering():
    """Verify Section A.6 modal and Abandoned Booking intelligence are rendered in the HTML view."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        res = await client.get("/hotel/entebbe/ops")
        assert res.status_code == 200
        html = res.text

        # Verify Section A.6 header button and dialog
        assert "Section A.6: Pitch &amp; Rollout" in html or "Section A.6" in html
        assert 'id="pitchWinningModal"' in html
        assert "30/60/90 Pilot Plan" in html
        assert "10-Min Pitch Run-of-Show" in html

        # Verify Abandoned-Booking Intelligence section
        assert "Abandoned-Booking Intelligence, Lead Scoring &amp; Win-Back Engine" in html
        assert 'id="abandTotalRisk"' in html
        assert "Zero personal-data scraping" in html
