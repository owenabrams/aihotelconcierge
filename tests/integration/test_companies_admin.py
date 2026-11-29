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
"""Super-admin outfitter (company) management CRUD (Item A).

Covers:
- `GET/POST /api/admin/companies` and `GET/PUT /api/admin/companies/{id}` —
  the super-admin-only outfitter roster management routes, distinct from the
  public `/api/companies*` routes (active-only, lightweight) and from
  `/api/admin/company/settings` (staff, own-company-only).
- 403 for a company-scoped (non-super-admin) staff principal on every route
  in this group.
- 404 for an unknown company id on GET/PUT.
- 409 on a duplicate slug.

The `api_client` fixture runs with `AUTH_DISABLED=true`, which yields a
synthetic super-admin principal (`company_id="*"`) — the happy-path tests use
that client directly. The 403 tests override `require_staff` via
`app.dependency_overrides` to simulate a company-scoped staff principal.
"""

from __future__ import annotations

from app.auth import Principal, require_staff


async def test_company_admin_crud_lifecycle(api_client) -> None:
    # POST -> create a new outfitter.
    created = (
        await api_client.post(
            "/api/admin/companies",
            json={
                "name": "Serengeti Trails Ltd",
                "slug": "serengeti-trails",
                "brand_color": "#2E4229",
                "support_email": "hello@serengeti-trails.example",
                "sender_email": "onboarding@serengeti-trails.example",
                "booking_url": "https://serengeti-trails.example/book",
                "jitsi_enabled": True,
                "jitsi_domain": "meet.serengeti-trails.example",
                "jitsi_room_prefix": "st-",
            },
        )
    ).json()
    assert created["name"] == "Serengeti Trails Ltd"
    assert created["slug"] == "serengeti-trails"
    assert created["brand_color"] == "#2E4229"
    assert created["sender_email"] == "onboarding@serengeti-trails.example"
    assert created["is_active"] is True
    assert created["jitsi_enabled"] is True
    assert created["jitsi_domain"] == "meet.serengeti-trails.example"
    company_id = created["id"]

    # GET single.
    fetched = (
        await api_client.get(f"/api/admin/companies/{company_id}")
    ).json()
    assert fetched["id"] == company_id
    assert fetched["slug"] == "serengeti-trails"

    # GET list (active_only defaults to false) includes it.
    listed = (await api_client.get("/api/admin/companies")).json()
    assert any(c["id"] == company_id for c in listed["companies"])

    # PUT partial update.
    updated = (
        await api_client.put(
            f"/api/admin/companies/{company_id}",
            json={
                "support_email": "support@serengeti-trails.example",
                "sender_email": "hello@serengeti-trails.example",
            },
        )
    ).json()
    assert updated["support_email"] == "support@serengeti-trails.example"
    assert updated["sender_email"] == "hello@serengeti-trails.example"
    assert updated["name"] == "Serengeti Trails Ltd"  # unset fields untouched

    # PUT can deactivate.
    deactivated = (
        await api_client.put(
            f"/api/admin/companies/{company_id}",
            json={"is_active": False},
        )
    ).json()
    assert deactivated["is_active"] is False

    # active_only=true list no longer includes it; default (false) still does.
    active_only_listed = (
        await api_client.get("/api/admin/companies?active_only=true")
    ).json()
    assert not any(c["id"] == company_id for c in active_only_listed["companies"])
    full_listed = (await api_client.get("/api/admin/companies")).json()
    assert any(c["id"] == company_id for c in full_listed["companies"])


async def test_company_admin_get_unknown_id_is_404(api_client) -> None:
    resp = await api_client.get("/api/admin/companies/does-not-exist")
    assert resp.status_code == 404


async def test_company_admin_put_unknown_id_is_404(api_client) -> None:
    resp = await api_client.put(
        "/api/admin/companies/does-not-exist", json={"name": "New Name"}
    )
    assert resp.status_code == 404


async def test_company_admin_create_duplicate_slug_is_409(api_client) -> None:
    body = {"name": "Kilimanjaro Trekkers", "slug": "kili-trek"}
    first = await api_client.post("/api/admin/companies", json=body)
    assert first.status_code == 201, first.text

    dup = await api_client.post("/api/admin/companies", json=body)
    assert dup.status_code == 409


async def _override_company_scoped_staff(api_client) -> None:
    """Swap `require_staff` for the duration of a test to a non-super-admin
    company-scoped principal, using the reloaded app module the `api_client`
    fixture built (so the override lands on the same `app` instance the
    client talks to)."""
    import app.fast_api_app as fast_api_app_module

    async def _fake_company_staff() -> Principal:
        return Principal(
            uid="staff-1",
            email="staff@example.com",
            is_staff=True,
            company_id="some-company-id",
        )

    fast_api_app_module.app.dependency_overrides[require_staff] = _fake_company_staff


async def test_company_admin_routes_403_for_non_super_admin(api_client) -> None:
    await _override_company_scoped_staff(api_client)
    try:
        assert (await api_client.get("/api/admin/companies")).status_code == 403
        assert (
            await api_client.post(
                "/api/admin/companies", json={"name": "X", "slug": "x"}
            )
        ).status_code == 403
        assert (
            await api_client.get("/api/admin/companies/some-id")
        ).status_code == 403
        assert (
            await api_client.put(
                "/api/admin/companies/some-id", json={"name": "Y"}
            )
        ).status_code == 403
    finally:
        import app.fast_api_app as fast_api_app_module

        fast_api_app_module.app.dependency_overrides.pop(require_staff, None)
