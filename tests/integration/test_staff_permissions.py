"""Super-admin tenant staff permission grants use explicit colon claim IDs."""

from __future__ import annotations

import httpx
import pytest

from app.admin_models import CompanyORM
from app.auth import Principal, require_staff
from app.db import session_scope

pytestmark = pytest.mark.asyncio


async def _super_admin() -> Principal:
    return Principal(uid="root", email="root@example.com", is_staff=True, company_id="*")


async def _tenant_staff() -> Principal:
    return Principal(uid="staff", email="staff@example.com", is_staff=True, company_id="tenant-a")


async def _seed_tenant() -> None:
    async with session_scope() as session:
        session.add(CompanyORM(id="tenant-a", name="Tenant A", slug="tenant-a"))
        await session.commit()


async def test_super_admin_grants_least_privilege_colon_claims(
    api_client: httpx.AsyncClient,
) -> None:
    import app.fast_api_app as fast_api_app_module

    await _seed_tenant()
    fast_api_app_module.app.dependency_overrides[require_staff] = _super_admin
    try:
        response = await api_client.put(
            "/api/admin/staff/user-1/permissions",
            json={"company_id": "tenant-a", "permissions": ["proposal:view"]},
        )
    finally:
        fast_api_app_module.app.dependency_overrides.pop(require_staff, None)

    assert response.status_code == 200, response.text
    assert response.json() == {
        "uid": "user-1", "company_id": "tenant-a", "permissions": ["proposal:view"],
    }


async def test_permission_grants_reject_dot_and_unknown_ids(api_client: httpx.AsyncClient) -> None:
    response = await api_client.put(
        "/api/admin/staff/user-1/permissions",
        json={"company_id": "tenant-a", "permissions": ["proposal.send"]},
    )
    assert response.status_code == 422


async def test_only_super_admin_can_update_staff_permissions(api_client: httpx.AsyncClient) -> None:
    import app.fast_api_app as fast_api_app_module

    fast_api_app_module.app.dependency_overrides[require_staff] = _tenant_staff
    try:
        response = await api_client.put(
            "/api/admin/staff/user-1/permissions",
            json={"company_id": "tenant-a", "permissions": ["proposal:view"]},
        )
    finally:
        fast_api_app_module.app.dependency_overrides.pop(require_staff, None)

    assert response.status_code == 403
