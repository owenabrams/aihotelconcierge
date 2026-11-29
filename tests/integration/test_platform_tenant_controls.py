"""Coverage for split global runtime settings and tenant platform controls."""

from __future__ import annotations

import httpx
import pytest

from app.admin_models import CompanyORM
from app.auth import Principal, require_staff
from app.db import session_scope
from app.settings import get_settings

pytestmark = pytest.mark.asyncio


async def _super_admin() -> Principal:
    return Principal(uid="super", email="super@example.com", is_staff=True, company_id="*")


async def _tenant_admin() -> Principal:
    return Principal(uid="tenant", email="tenant@example.com", is_staff=True, company_id="tenant-a")


async def _seed_tenants() -> None:
    async with session_scope() as session:
        session.add_all(
            [
                CompanyORM(id="tenant-a", name="Tenant A", slug="tenant-a"),
                CompanyORM(id="tenant-b", name="Tenant B", slug="tenant-b"),
            ]
        )
        await session.commit()


async def test_runtime_settings_are_pinned_to_default_company(api_client: httpx.AsyncClient) -> None:
    import app.fast_api_app as fast_api_app_module

    fast_api_app_module.app.dependency_overrides[require_staff] = _super_admin
    try:
        response = await api_client.put(
            "/api/admin/runtime-settings?company_id=tenant-a",
            json={"agent_engine_enabled": True},
        )
    finally:
        fast_api_app_module.app.dependency_overrides.pop(require_staff, None)

    assert response.status_code == 200, response.text
    assert response.json()["company_id"] == get_settings().DEFAULT_COMPANY_ID
    assert "proposal_mode" not in response.json()


async def test_tenant_controls_update_are_isolated_and_validate_company(
    api_client: httpx.AsyncClient,
) -> None:
    import app.fast_api_app as fast_api_app_module

    await _seed_tenants()
    fast_api_app_module.app.dependency_overrides[require_staff] = _super_admin
    try:
        first = await api_client.put(
            "/api/admin/tenant-controls?company_id=tenant-a",
            json={
                "proposal_mode": "operator_review",
                "spatial_map_reads_enabled": True,
                "community_map_enabled": True,
                "map_3d_enabled": True,
                "zaabu_post_trip_enabled": True,
                "story_experience_enabled": True,
                "memoir_jobs_enabled": True,
            },
        )
        second = await api_client.get("/api/admin/tenant-controls?company_id=tenant-b")
        missing = await api_client.get("/api/admin/tenant-controls?company_id=missing")
    finally:
        fast_api_app_module.app.dependency_overrides.pop(require_staff, None)

    assert first.status_code == 200, first.text
    assert first.json()["proposal_mode"] == "operator_review"
    assert first.json()["map_3d_enabled"] is True
    assert first.json()["story_experience_enabled"] is True
    assert first.json()["memoir_jobs_enabled"] is True
    # Global release controls default off and always override tenant intent.
    assert first.json()["effective_capabilities"]["story_experience"] is False
    assert first.json()["effective_capabilities"]["memoir_jobs"] is False
    assert first.json()["updated_by"] == "super@example.com"
    assert second.status_code == 200, second.text
    assert second.json()["company_id"] == "tenant-b"
    assert second.json()["proposal_mode"] == "automatic_zuri"
    assert second.json()["community_map_enabled"] is False
    assert missing.status_code == 404


async def test_tenant_controls_reject_invalid_proposal_mode(api_client: httpx.AsyncClient) -> None:
    response = await api_client.put(
        "/api/admin/tenant-controls?company_id=tenant-a",
        json={"proposal_mode": "human_only"},
    )

    assert response.status_code == 422


async def test_controls_stay_super_admin_only(api_client: httpx.AsyncClient) -> None:
    import app.fast_api_app as fast_api_app_module

    fast_api_app_module.app.dependency_overrides[require_staff] = _tenant_admin
    try:
        runtime = await api_client.get("/api/admin/runtime-settings")
        controls = await api_client.get("/api/admin/tenant-controls?company_id=tenant-a")
    finally:
        fast_api_app_module.app.dependency_overrides.pop(require_staff, None)

    assert runtime.status_code == 403
    assert controls.status_code == 403


async def test_null_tenant_controls_serialize_as_safe_defaults(api_client: httpx.AsyncClient) -> None:
    from app.admin_repo import AdminRepository

    await _seed_tenants()
    async with session_scope() as session:
        repo = AdminRepository(session)
        await repo.update_tenant_controls(
            "tenant-a",
            proposal_mode=None,
            spatial_map_reads_enabled=None,
            community_map_enabled=None,
            map_3d_enabled=None,
            zaabu_post_trip_enabled=None,
            story_experience_enabled=None,
            memoir_jobs_enabled=None,
        )

    response = await api_client.get("/api/admin/tenant-controls?company_id=tenant-a")
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["proposal_mode"] == "automatic_zuri"
    assert data["spatial_map_reads_enabled"] is False
    assert data["community_map_enabled"] is False
    assert data["map_3d_enabled"] is False
    assert data["zaabu_post_trip_enabled"] is False
    assert data["story_experience_enabled"] is False
    assert data["memoir_jobs_enabled"] is False
    assert data["effective_capabilities"]["immersive_map"] is False
