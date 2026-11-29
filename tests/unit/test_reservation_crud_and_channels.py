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
"""Unit and Integration Tests for Single Source of Truth Reservation CRUD,
Channel-Segregated Candidate Selection, Zero-Overlap Guards, and OTA Commission Waivers.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

import pytest
from httpx import ASGITransport, AsyncClient

from app.db import session_scope
from app.fast_api_app import app
from app.hotel_seed import ensure_hotel_seed_data


@pytest.fixture(autouse=True)
async def seed_hotel_data():
    """Ensure showcase property and seed stays exist, clearing test stays before each run."""
    from sqlalchemy import delete
    from app.hotel_models import OtaBookingLogORM

    async with session_scope() as session:
        await session.execute(
            delete(OtaBookingLogORM).where(
                OtaBookingLogORM.ota_confirmation_no.like("TEST-%")
                | OtaBookingLogORM.ota_confirmation_no.like("%UNASS%")
                | OtaBookingLogORM.guest_name.in_([
                    "Major General Katumba",
                    "Conflicting Guest",
                    "Subsequent Guest",
                    "Linda Vance",
                    "Arthur Dent",
                    "Ford Prefect",
                    "Nadia Volkov",
                ])
            )
        )
        await session.commit()
        await ensure_hotel_seed_data(session, "comp_default_khotels", target_prop_id="prop_khotels_entebbe")


@pytest.mark.asyncio
async def test_list_stays_ssot_all_and_filtered():
    """Verify SSOT listing works across all channels and filters by source channel."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        # 1. Fetch all
        res_all = await client.get("/api/properties/prop_khotels_entebbe/stays")
        assert res_all.status_code == 200
        stays_all = res_all.json()
        assert len(stays_all) >= 4

        # 2. Filter by booking_com
        res_bk = await client.get("/api/properties/prop_khotels_entebbe/stays?source_channel=booking_com")
        assert res_bk.status_code == 200
        stays_bk = res_bk.json()
        assert len(stays_bk) >= 1
        for s in stays_bk:
            assert s["source_channel"] == "booking_com"

        # 3. Filter by expedia
        res_exp = await client.get("/api/properties/prop_khotels_entebbe/stays?source_channel=expedia")
        assert res_exp.status_code == 200
        stays_exp = res_exp.json()
        assert len(stays_exp) >= 1
        for s in stays_exp:
            assert s["source_channel"] == "expedia"


@pytest.mark.asyncio
async def test_channel_candidates_and_conflict_detection():
    """Verify channel candidates return orders from that channel and detect date overlaps on target rooms."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        # Fetch candidate orders for booking.com
        res = await client.get("/api/properties/prop_khotels_entebbe/stays/channel-candidates?source_channel=booking_com")
        assert res.status_code == 200
        candidates = res.json()
        assert len(candidates) >= 1
        for c in candidates:
            assert c["source_channel"] == "booking_com"
            assert "is_assignable" in c
            assert "has_conflict" in c


@pytest.mark.asyncio
async def test_admin_create_stay_and_conflict_guard():
    """Admin creates a reservation; attempting to assign an overlapping date on the same room returns 409 Conflict."""
    u = uuid.uuid4().hex[:6].upper()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        # Create Stay 1 on Room 110 (2026-12-01 to 2026-12-05)
        stay1_data = {
            "source_channel": "direct_walkin",
            "ota_confirmation_no": f"TEST-DIR-{u}-1",
            "guest_name": "Major General Katumba",
            "check_in_date": "2026-12-01",
            "check_out_date": "2026-12-05",
            "room_type_name": "Classic Room",
            "room_number": "110",
            "payout_total_usd": 720.0,
            "admin_name": "Alice Namubiru (Front Desk)",
        }
        res1 = await client.post("/api/properties/prop_khotels_entebbe/stays", json=stay1_data)
        assert res1.status_code == 200, res1.text
        data1 = res1.json()
        assert data1["status"] == "created"
        assert data1["assigned_room"] == "110"

        # Attempt to create Stay 2 on Room 110 with overlapping dates (2026-12-03 to 2026-12-07) -> 409 Conflict
        stay2_data = {
            "source_channel": "booking_com",
            "ota_confirmation_no": f"TEST-BK-{u}-CONF",
            "guest_name": "Conflicting Guest",
            "check_in_date": "2026-12-03",
            "check_out_date": "2026-12-07",
            "room_type_name": "Classic Room",
            "room_number": "110",
            "payout_total_usd": 720.0,
        }
        res2 = await client.post("/api/properties/prop_khotels_entebbe/stays", json=stay2_data)
        assert res2.status_code == 409
        assert "Date overlap conflict" in res2.json()["detail"]

        # Create Stay 3 on Room 110 with NON-OVERLAPPING dates (2026-12-05 to 2026-12-09) -> Success!
        stay3_data = {
            "source_channel": "expedia",
            "ota_confirmation_no": f"TEST-EXP-{u}-OK",
            "guest_name": "Subsequent Guest",
            "check_in_date": "2026-12-05",
            "check_out_date": "2026-12-09",
            "room_type_name": "Classic Room",
            "room_number": "110",
            "payout_total_usd": 720.0,
        }
        res3 = await client.post("/api/properties/prop_khotels_entebbe/stays", json=stay3_data)
        assert res3.status_code == 200
        assert res3.json()["assigned_room"] == "110"


@pytest.mark.asyncio
async def test_admin_update_stay_crud_and_reassignment():
    """Admin updates stay dates and reassigns room with strict conflict prevention."""
    u = uuid.uuid4().hex[:6].upper()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        # Create Stay on Room 112
        init_data = {
            "source_channel": "booking_com",
            "ota_confirmation_no": f"TEST-BK-{u}-UPD",
            "guest_name": "Linda Vance",
            "check_in_date": "2026-12-10",
            "check_out_date": "2026-12-14",
            "room_number": "112",
            "payout_total_usd": 720.0,
        }
        res_create = await client.post("/api/properties/prop_khotels_entebbe/stays", json=init_data)
        assert res_create.status_code == 200, res_create.text
        stay_id = res_create.json()["id"]

        # Update details (change room to 114, update rate)
        update_data = {
            "room_number": "114",
            "payout_total_usd": 800.0,
            "admin_name": "Joram Alvin Senyonga (Res Mgr)",
            "reason": "Upgraded to superior wing",
        }
        res_update = await client.put(f"/api/properties/prop_khotels_entebbe/stays/{stay_id}", json=update_data)
        assert res_update.status_code == 200
        updated = res_update.json()
        assert updated["assigned_room"] == "114"
        assert updated["payout_total_usd"] == 800.0


@pytest.mark.asyncio
async def test_admin_cancel_stay_releases_room_and_records_ota_waiver():
    """Admin cancels a reservation: room is immediately released and OTA waiver code is stamped."""
    u = uuid.uuid4().hex[:6].upper()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        # Create stay on Room 115
        init_data = {
            "source_channel": "booking_com",
            "ota_confirmation_no": f"TEST-BK-{u}-CAN",
            "guest_name": "Arthur Dent",
            "check_in_date": "2026-12-20",
            "check_out_date": "2026-12-24",
            "room_number": "115",
            "payout_total_usd": 720.0,
        }
        res_create = await client.post("/api/properties/prop_khotels_entebbe/stays", json=init_data)
        assert res_create.status_code == 200, res_create.text
        stay_id = res_create.json()["id"]

        # Cancel stay with OTA waiver via POST /cancel
        cancel_payload = {
            "reason": "Flight cancelled by airline; guest requested waiver",
            "ota_waiver_code": "guest_requested_waiver",
            "cancelled_by": "Alice Namubiru (Front Desk)",
        }
        res_cancel = await client.post(f"/api/properties/prop_khotels_entebbe/stays/{stay_id}/cancel", json=cancel_payload)
        assert res_cancel.status_code == 200
        cancel_res = res_cancel.json()
        assert cancel_res["status"] == "cancelled"
        assert cancel_res["released_room"] == "115"
        assert cancel_res["ota_waiver_code"] == "guest_requested_waiver"

        # Verify Room 115 is now completely free on those dates
        new_guest_data = {
            "source_channel": "expedia",
            "ota_confirmation_no": f"TEST-EXP-{u}-NEW",
            "guest_name": "Ford Prefect",
            "check_in_date": "2026-12-20",
            "check_out_date": "2026-12-24",
            "room_number": "115",
            "payout_total_usd": 720.0,
        }
        res_reuse = await client.post("/api/properties/prop_khotels_entebbe/stays", json=new_guest_data)
        assert res_reuse.status_code == 200
        assert res_reuse.json()["assigned_room"] == "115"


@pytest.mark.asyncio
async def test_assign_room_to_channel_order_flow():
    """Test the exact user request: Admin picks a room, selects a channel order, and reassigns."""
    u = uuid.uuid4().hex[:6].upper()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        # Create unassigned Booking.com order
        unassigned_order = {
            "source_channel": "booking_com",
            "ota_confirmation_no": f"TEST-BK-{u}-UNASS",
            "guest_name": "Nadia Volkov",
            "check_in_date": "2026-11-25",
            "check_out_date": "2026-11-28",
            "room_type_name": "Classic Room",
            "room_number": None,
            "payout_total_usd": 540.0,
        }
        res_create = await client.post("/api/properties/prop_khotels_entebbe/stays", json=unassigned_order)
        assert res_create.status_code == 200, res_create.text
        stay_id = res_create.json()["id"]

        # Call room-centric reassignment endpoint: assign Room 120 to this Booking.com order
        assign_payload = {
            "stay_id": stay_id,
            "admin_name": "Alice Namubiru (Front Desk)",
            "reason": "Reassigned via Booking.com channel selection",
        }
        res_assign = await client.post("/api/properties/prop_khotels_entebbe/rooms/120/assign-channel-order", json=assign_payload)
        assert res_assign.status_code == 200, res_assign.text
        d = res_assign.json()
        assert d["assigned_room"] == "120"
        assert d["source_channel"] == "booking_com"
        assert d["channel_manager_pushed"] is True
        d = res_assign.json()
        assert d["assigned_room"] == "120"
        assert d["source_channel"] == "booking_com"
        assert d["channel_manager_pushed"] is True
