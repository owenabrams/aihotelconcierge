"""Unit tests for Staff Role Management, Tier Governance, and Invariant Preservation."""

import pytest
from httpx import ASGITransport, AsyncClient

from app.fast_api_app import app


@pytest.mark.asyncio
async def test_staff_crud_lifecycle_and_invariants():
    """Verify adding, updating role/tier, and safe deactivation of staff without breaking SLAs."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # 1. Create a new staff member (Tier 0: Front Office Receptionist)
        create_payload = {
            "name": "Sarah Birungi",
            "role": "Front Office Receptionist",
            "tier": 0,
            "email": "sarah.birungi@khotels.ug",
            "phone": "+256 701 112233",
            "receives_approval_requests": True,
            "receives_closure_receipts": True,
            "receives_sla_reminders": True,
            "is_on_duty": True,
        }
        res_create = await client.post(
            "/api/properties/prop_khotels_entebbe/staff",
            json=create_payload,
        )
        assert res_create.status_code == 200, res_create.text
        data_create = res_create.json()
        assert data_create["status"] == "created"
        staff_id = data_create["staff_id"]
        assert staff_id.startswith("staff_")

        # 2. Retrieve the staff member
        res_get = await client.get(f"/api/properties/prop_khotels_entebbe/staff/{staff_id}")
        assert res_get.status_code == 200
        data_get = res_get.json()
        assert data_get["name"] == "Sarah Birungi"
        assert data_get["role"] == "Front Office Receptionist"
        assert data_get["tier"] == 0
        assert data_get["is_on_duty"] is True
        assert data_get["is_active"] is True

        # 3. Promote Sarah to Tier 1: Reservations Manager (Updating Role & Tier)
        update_payload = {
            "role": "Reservations Manager",
            "tier": 1,
            "email": "sarah.reservations@khotels.ug",
            "phone": "+256 701 998877",
        }
        res_update = await client.put(
            f"/api/properties/prop_khotels_entebbe/staff/{staff_id}",
            json=update_payload,
        )
        assert res_update.status_code == 200, res_update.text
        data_update = res_update.json()
        assert data_update["status"] == "updated"
        assert data_update["role"] == "Reservations Manager"
        assert data_update["tier"] == 1
        assert data_update["email"] == "sarah.reservations@khotels.ug"

        # 4. Verify boundary invariant: Tier outside 0-3 must be rejected by Pydantic validation
        res_invalid = await client.put(
            f"/api/properties/prop_khotels_entebbe/staff/{staff_id}",
            json={"tier": 9},  # Invalid tier > 3
        )
        assert res_invalid.status_code == 422, "Tier > 3 must be rejected to prevent SLA ladder corruption"

        # 5. Soft-Deactivate Sarah (Leaving historical foreign keys and audit logs intact)
        res_del = await client.delete(f"/api/properties/prop_khotels_entebbe/staff/{staff_id}")
        assert res_del.status_code == 200
        data_del = res_del.json()
        assert data_del["status"] == "deactivated"

        # Verify she is now inactive and clocked out
        res_check = await client.get(f"/api/properties/prop_khotels_entebbe/staff/{staff_id}")
        assert res_check.status_code == 200
        data_check = res_check.json()
        assert data_check["is_active"] is False
        assert data_check["is_on_duty"] is False

        # 6. Cleanup test record so automated test suites never pollute operational staff roster
        from app.db import session_scope
        from app.hotel_models import HotelStaffORM

        async with session_scope() as session:
            test_staff = await session.get(HotelStaffORM, staff_id)
            if test_staff:
                await session.delete(test_staff)
                await session.commit()


@pytest.mark.asyncio
async def test_staff_ui_elements_in_ops_cockpit():
    """Verify that Operations Cockpit renders all Staff Management modals and triggers."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        res = await client.get("/hotel/ops")
        assert res.status_code == 200
        html = res.text

        # 1. Add Staff button & trigger
        assert "openAddStaffModal()" in html
        assert "+ Add Staff" in html

        # 2. Add Staff dialog with Tier explanations
        assert '<dialog id="addStaffDialog"' in html
        assert "newStaffTier" in html
        assert "Tier 0: Front Desk / Supervisor" in html
        assert "Tier 1: Reservations Manager" in html
        assert "Tier 2: General Manager" in html
        assert "Tier 3: Owner / Board Director" in html
        assert "submitAddStaff()" in html

        # 3. Edit Staff dialog with Deactivate button
        assert '<dialog id="editStaffDialog"' in html
        assert "editStaffTier" in html
        assert "submitEditStaff()" in html
        assert "deactivateStaffFromModal()" in html
        assert "openEditStaffModal" in html
