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
"""Self-serve admin/staff creation (`POST/GET /api/admin/staff`).

The `api_client` fixture runs with `AUTH_DISABLED=true`, which makes both
routes short-circuit before ever touching `firebase_admin` — that dev-mode
path is exactly what these tests exercise:

- `POST /api/admin/staff` returns a synthetic `dev-staff-*` uid without a
  live Identity Platform project.
- `GET /api/admin/staff` returns an empty roster (no live project to list).
- The 403-on-privilege-escalation check (a non-super-admin caller passing
  `is_super_admin=True`) also raises before any Firebase call, so it is
  fully covered under `AUTH_DISABLED=true` too, using the same
  `require_staff` dependency-override pattern as
  `test_companies_admin.py`.

A real Firebase-backed happy path is intentionally out of scope here: there
is no existing mocking pattern for `firebase_admin.auth` in this codebase,
and standing up a live Identity Platform project in CI is not worthwhile
for this route's thin wrapper over `create_user`/`set_custom_user_claims`.
"""

from __future__ import annotations

from app.auth import Principal, require_staff


async def test_create_staff_dev_mode_company_scoped_default(api_client) -> None:
    """Default (non-super-admin) invite under AUTH_DISABLED.

    The synthetic AUTH_DISABLED caller is a super-admin (`company_id="*"`),
    so an invite with no explicit `company_id` and `is_super_admin=False`
    falls back to `Settings.DEFAULT_COMPANY_ID` per `_resolve_invite_company_id`.
    """
    from app.settings import get_settings

    resp = await api_client.post(
        "/api/admin/staff",
        json={"email": "newstaff@example.com", "password": "correct-horse-battery"},
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["email"] == "newstaff@example.com"
    assert body["is_super_admin"] is False
    assert body["company_id"] == get_settings().DEFAULT_COMPANY_ID
    assert body["uid"].startswith("dev-staff-")


async def test_create_staff_dev_mode_super_admin_invite(api_client) -> None:
    """A super-admin caller (the AUTH_DISABLED default) may mint another
    super-admin."""
    resp = await api_client.post(
        "/api/admin/staff",
        json={
            "email": "root@example.com",
            "password": "correct-horse-battery",
            "is_super_admin": True,
        },
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["is_super_admin"] is True
    assert body["company_id"] == "*"


async def test_create_staff_dev_mode_explicit_company_id_honored_for_super_admin(
    api_client,
) -> None:
    """A super-admin caller may onboard staff into an explicit outfitter."""
    resp = await api_client.post(
        "/api/admin/staff",
        json={
            "email": "outfitter-staff@example.com",
            "password": "correct-horse-battery",
            "company_id": "some-other-company-id",
        },
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["company_id"] == "some-other-company-id"
    assert body["is_super_admin"] is False


async def test_list_staff_dev_mode_returns_empty_roster(api_client) -> None:
    resp = await api_client.get("/api/admin/staff")
    assert resp.status_code == 200
    assert resp.json() == {"staff": []}


async def _override_company_scoped_staff(api_client) -> None:
    """Same pattern as `test_companies_admin.py`: swap `require_staff` for a
    non-super-admin, company-scoped principal on the same `app` instance the
    `api_client` fixture built."""
    import app.fast_api_app as fast_api_app_module

    async def _fake_company_staff() -> Principal:
        return Principal(
            uid="staff-1",
            email="staff@example.com",
            is_staff=True,
            company_id="some-company-id",
            permissions=frozenset({"staff:manage"}),
        )

    fast_api_app_module.app.dependency_overrides[require_staff] = _fake_company_staff


async def test_create_staff_company_scoped_caller_ignores_requested_company_id(
    api_client,
) -> None:
    """A company-scoped caller's invitees are always scoped to the caller's
    OWN company, regardless of any `company_id` in the request body."""
    await _override_company_scoped_staff(api_client)
    try:
        resp = await api_client.post(
            "/api/admin/staff",
            json={
                "email": "teammate@example.com",
                "password": "correct-horse-battery",
                "company_id": "a-different-company-id",
            },
        )
        assert resp.status_code == 201, resp.text
        assert resp.json()["company_id"] == "some-company-id"
    finally:
        import app.fast_api_app as fast_api_app_module

        fast_api_app_module.app.dependency_overrides.pop(require_staff, None)


async def test_create_staff_company_scoped_caller_cannot_self_escalate(
    api_client,
) -> None:
    """A company-scoped caller passing `is_super_admin=True` gets a 403, not
    a silently-downgraded row."""
    await _override_company_scoped_staff(api_client)
    try:
        resp = await api_client.post(
            "/api/admin/staff",
            json={
                "email": "sneaky@example.com",
                "password": "correct-horse-battery",
                "is_super_admin": True,
            },
        )
        assert resp.status_code == 403
    finally:
        import app.fast_api_app as fast_api_app_module

        fast_api_app_module.app.dependency_overrides.pop(require_staff, None)


async def test_auth_me_super_admin_receives_administrator_permission_bundle(
    api_client,
) -> None:
    """`GET /api/auth/me` must return the permissions the admin portal relies
    on to show the Website nav. Super-admins receive the full administrator
    bundle (regression guard for the Website nav disappearing for all staff)."""
    from app.tenant_permissions import website_role_permissions

    import app.fast_api_app as fast_api_app_module

    async def _super_admin() -> Principal:
        return Principal(uid="root", email="root@example.com", is_staff=True, company_id="*")

    fast_api_app_module.app.dependency_overrides[require_staff] = _super_admin
    try:
        resp = await api_client.get("/api/auth/me")
    finally:
        fast_api_app_module.app.dependency_overrides.pop(require_staff, None)

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["is_super_admin"] is True
    assert body["permissions"] == sorted(website_role_permissions("administrator"))


async def test_auth_me_company_scoped_receives_sorted_explicit_claims(
    api_client,
) -> None:
    """Company-scoped staff carry only their explicit claims, returned sorted."""
    import app.fast_api_app as fast_api_app_module

    async def _company_staff() -> Principal:
        return Principal(
            uid="staff-1",
            email="staff@example.com",
            is_staff=True,
            company_id="some-company-id",
            permissions=frozenset({"website:view", "proposal:view"}),
        )

    fast_api_app_module.app.dependency_overrides[require_staff] = _company_staff
    try:
        resp = await api_client.get("/api/auth/me")
    finally:
        fast_api_app_module.app.dependency_overrides.pop(require_staff, None)

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["is_super_admin"] is False
    assert body["permissions"] == ["proposal:view", "website:view"]
