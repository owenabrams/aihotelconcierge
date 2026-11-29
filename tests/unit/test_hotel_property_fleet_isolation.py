"""Unit tests for Hotel Property Fleet Multi-Tenancy & System Admin Authorization.

Verifies:
1. Property staff can ONLY view their assigned property.
2. Cross-fleet consolidated views ('all', '*', 'fleet') are restricted to Overall System Admins only (403 Forbidden for non-admins).
3. The UI automatically locks the Fleet Switcher for property staff and only reveals it for System Admin.
"""

import pytest
from httpx import ASGITransport, AsyncClient
from app.fast_api_app import app


@pytest.mark.asyncio
async def test_fleet_approvals_rejected_for_non_admin():
    """Verify requesting fleet-wide approvals ('all') without admin role raises 403 Forbidden."""
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as ac:
        res = await ac.get("/api/approvals?property_id=all")
        assert res.status_code == 403
        data = res.json()
        assert "Access denied" in data["detail"]
        assert "Overall System Admins only" in data["detail"]


@pytest.mark.asyncio
async def test_fleet_approvals_stats_rejected_for_non_admin():
    """Verify requesting fleet-wide stats ('all') without admin role raises 403 Forbidden."""
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as ac:
        res = await ac.get("/api/approvals/stats?property_id=all")
        assert res.status_code == 403
        data = res.json()
        assert "Access denied" in data["detail"]


@pytest.mark.asyncio
async def test_fleet_approvals_allowed_for_system_admin_query_param():
    """Verify overall system admin can view fleet-wide approvals with admin=true or role=system_admin."""
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as ac:
        res1 = await ac.get("/api/approvals?property_id=all&admin=true")
        assert res1.status_code == 200
        assert isinstance(res1.json(), list)

        res2 = await ac.get("/api/approvals?property_id=all&role=system_admin")
        assert res2.status_code == 200
        assert isinstance(res2.json(), list)


@pytest.mark.asyncio
async def test_single_property_approvals_allowed_for_property_staff():
    """Verify property staff querying their own property succeeds without needing admin clearance."""
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as ac:
        res = await ac.get("/api/approvals?property_id=prop_khotels_entebbe")
        assert res.status_code == 200
        assert isinstance(res.json(), list)


@pytest.mark.asyncio
async def test_hotel_ops_ui_locks_fleet_switcher_for_property_staff():
    """Verify /hotel/ops hides the fleet dropdown and displays the locked Property Scoped badge."""
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as ac:
        res = await ac.get("/hotel/ops")
        assert res.status_code == 200
        html = res.text
        # Single property badge is present
        assert "Property Scoped" in html
        assert "KHotels Entebbe" in html
        # Fleet dropdown is hidden for normal staff
        assert 'id="propertyFleetSelect"' not in html
        assert "const IS_SYSTEM_ADMIN = false;" in html


@pytest.mark.asyncio
async def test_hotel_ops_ui_unlocks_fleet_switcher_for_overall_system_admin():
    """Verify /hotel/ops?admin=true unlocks the fleet dropdown and System Admin badge."""
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as ac:
        res = await ac.get("/hotel/ops?admin=true")
        assert res.status_code == 200
        html = res.text
        # Fleet admin dropdown is present
        assert 'id="propertyFleetSelect"' in html
        assert "Fleet Admin:" in html
        assert "All Properties (Group Fleet)" in html
        assert "const IS_SYSTEM_ADMIN = true;" in html
