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
"""`GET /api/companies/by-id/{company_id}` -- public branding lookup by id.

Added so the client portal can resolve an outfitter's branding directly from
a loaded case's `company_id`, for shared/direct case links (`/client/
?case_id=...`) that skip the slug-based `CompanyPicker`/`StartView` flow.
Mirrors the existing `GET /api/companies/{slug}` route's response shape and
its "public, no auth" contract; verifies the two never collide (an id and a
slug resolve independently, even one shaped like the other's format).
"""

from __future__ import annotations

from app.admin_repo import AdminRepository
from app.db import session_scope
from app.settings import get_settings


async def test_get_company_by_id_returns_branding(api_client) -> None:
    async with session_scope() as session:
        company = await AdminRepository(session).create_company(
            name="Acacia Expeditions", slug="acacia"
        )

    resp = await api_client.get(f"/api/companies/by-id/{company.id}")
    assert resp.status_code == 200
    body = resp.json()
    assert body["id"] == company.id
    assert body["name"] == "Acacia Expeditions"
    assert body["slug"] == "acacia"
    # No logo uploaded yet -> logo_url is None (falls back to the initial-
    # letter/gradient mark client-side).
    assert body["logo_url"] is None
    # Same response shape as GET /api/companies/{slug}.
    assert set(body.keys()) == {
        "id",
        "name",
        "slug",
        "brand_color",
        "logo_artifact_id",
        "logo_url",
        "support_email",
        "booking_url",
    }


async def test_get_company_by_id_surfaces_uploaded_logo_url(api_client) -> None:
    """Regression test for the `_fetch_hero_images_by_entity` asset_kind bug:
    companies upload their logo under `asset_kind="logo"` (via
    CompanySettings.tsx's `<MediaPicker kinds={["logo"]}>`), never
    `asset_kind="hero"`. Before the fix, every company `logo_url` lookup
    hardcoded `asset_kind == "hero"` and would silently always return None
    for a company logo. This asserts the uploaded logo actually surfaces."""
    async with session_scope() as session:
        company = await AdminRepository(session).create_company(
            name="Baobab Journeys", slug="baobab-journeys"
        )

    post = await api_client.post(
        f"/api/admin/company/{company.id}/media",
        json={"asset_kind": "logo", "storage_url": "https://cdn.example.com/baobab-logo.png"},
    )
    assert post.status_code == 200, post.text

    resp = await api_client.get(f"/api/companies/by-id/{company.id}")
    assert resp.status_code == 200
    assert resp.json()["logo_url"] == "https://cdn.example.com/baobab-logo.png"

    by_slug = await api_client.get(f"/api/companies/{company.slug}")
    assert by_slug.status_code == 200
    assert by_slug.json()["logo_url"] == "https://cdn.example.com/baobab-logo.png"

    listed = await api_client.get("/api/companies")
    assert listed.status_code == 200
    matching = [c for c in listed.json()["companies"] if c["id"] == company.id]
    assert len(matching) == 1
    assert matching[0]["logo_url"] == "https://cdn.example.com/baobab-logo.png"

    # A hero-kind (not logo-kind) asset on the same company must NOT surface
    # as logo_url -- confirms the asset_kind filter is doing real work, not
    # just always returning the first media row it finds.
    async with session_scope() as session:
        company2 = await AdminRepository(session).create_company(
            name="Nyati Safaris", slug="nyati-safaris"
        )
    await api_client.post(
        f"/api/admin/company/{company2.id}/media",
        json={"asset_kind": "hero", "storage_url": "https://cdn.example.com/wrong-kind.jpg"},
    )
    resp2 = await api_client.get(f"/api/companies/by-id/{company2.id}")
    assert resp2.status_code == 200
    assert resp2.json()["logo_url"] is None


async def test_get_company_by_id_matches_get_by_slug_for_same_company(api_client) -> None:
    async with session_scope() as session:
        company = await AdminRepository(session).create_company(
            name="Zebra Trails", slug="zebra-trails"
        )

    by_id = await api_client.get(f"/api/companies/by-id/{company.id}")
    by_slug = await api_client.get(f"/api/companies/{company.slug}")
    assert by_id.status_code == by_slug.status_code == 200
    assert by_id.json() == by_slug.json()


async def test_get_company_by_id_unknown_id_returns_404(api_client) -> None:
    resp = await api_client.get("/api/companies/by-id/no-such-company-id")
    assert resp.status_code == 404


async def test_get_company_by_id_requires_no_auth(api_client) -> None:
    # The seeded default company always exists (Settings.DEFAULT_COMPANY_ID),
    # and this route takes no Authorization header at all.
    resp = await api_client.get(f"/api/companies/by-id/{get_settings().DEFAULT_COMPANY_ID}")
    assert resp.status_code == 200
    assert resp.json()["id"] == get_settings().DEFAULT_COMPANY_ID
