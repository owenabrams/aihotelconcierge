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
"""Admin media-asset CRUD + catalogue hero bridge (Task 18).

Covers the media-management contract:
- `GET/POST /api/admin/{entity_type}/{entity_id}/media` lifecycle for packages,
  lodges, and company logos;
- `PUT/DELETE /api/admin/media/{media_id}` partial update + soft delete;
- `load_catalogue_from_db()` surfaces the first active `hero` media asset's
  ``storage_url`` as each package's ``hero_image_url`` (and ``None`` when no
  hero media exists);
- 400 for an unknown ``entity_type`` and 404 for a cross-tenant / missing asset.

The `api_client` fixture runs with `AUTH_DISABLED=true` (synthetic super-admin)
and seeds the catalogue on startup, so the seeded
``tz-serengeti-budget-camping-6d`` package and ``lm-public-campsite`` lodge are
available to attach media to.
"""

from __future__ import annotations

from app.catalogue_db import get_package_from_db
from app.db import session_scope
from app.settings import get_settings

_SEED_PKG = "tz-serengeti-budget-camping-6d"
_SEED_LODGE = "lm-public-campsite"


async def test_package_media_crud_and_catalogue_hero(api_client) -> None:
    company_id = get_settings().DEFAULT_COMPANY_ID

    # Initially no media -> catalogue hero_image_url is None.
    async with session_scope() as session:
        pkg = await get_package_from_db(_SEED_PKG, session)
    assert pkg is not None
    assert pkg["hero_image_url"] is None

    # POST a hero + a gallery asset.
    hero = (
        await api_client.post(
            f"/api/admin/package/{_SEED_PKG}/media",
            json={
                "asset_kind": "hero",
                "storage_url": "https://cdn.example.com/serengeti-hero.jpg",
                "alt_text": "Serengeti plains",
                "sort_order": 0,
            },
        )
    ).json()
    assert hero["entity_type"] == "package"
    assert hero["entity_id"] == _SEED_PKG
    assert hero["company_id"] == company_id
    assert hero["asset_kind"] == "hero"
    assert hero["is_active"] is True

    gallery = (
        await api_client.post(
            f"/api/admin/package/{_SEED_PKG}/media",
            json={
                "asset_kind": "gallery",
                "storage_url": "https://cdn.example.com/serengeti-1.jpg",
                "sort_order": 1,
            },
        )
    ).json()

    # GET lists both, in sort_order.
    listed = await api_client.get(f"/api/admin/package/{_SEED_PKG}/media")
    assert listed.status_code == 200
    assets = listed.json()["media"]
    assert [a["id"] for a in assets] == [hero["id"], gallery["id"]]

    # The hero asset flows into the catalogue package dict.
    async with session_scope() as session:
        pkg = await get_package_from_db(_SEED_PKG, session)
    assert pkg is not None
    assert pkg["hero_image_url"] == "https://cdn.example.com/serengeti-hero.jpg"

    # PUT updates the hero URL; the catalogue reflects it.
    updated = (
        await api_client.put(
            f"/api/admin/media/{hero['id']}",
            json={"storage_url": "https://cdn.example.com/serengeti-hero-v2.jpg"},
        )
    ).json()
    assert updated["storage_url"] == "https://cdn.example.com/serengeti-hero-v2.jpg"
    async with session_scope() as session:
        pkg = await get_package_from_db(_SEED_PKG, session)
    assert pkg is not None
    assert pkg["hero_image_url"] == "https://cdn.example.com/serengeti-hero-v2.jpg"

    # DELETE soft-deletes the hero -> catalogue hero_image_url reverts to None.
    deleted = await api_client.delete(f"/api/admin/media/{hero['id']}")
    assert deleted.status_code == 200
    assert deleted.json() == {"id": hero["id"], "is_active": False}
    async with session_scope() as session:
        pkg = await get_package_from_db(_SEED_PKG, session)
    assert pkg is not None
    assert pkg["hero_image_url"] is None

    # Soft-deleted asset is excluded from the active list.
    listed_after = (await api_client.get(f"/api/admin/package/{_SEED_PKG}/media")).json()
    assert {a["id"] for a in listed_after["media"]} == {gallery["id"]}


async def test_lodge_and_company_media(api_client) -> None:
    company_id = get_settings().DEFAULT_COMPANY_ID

    # Lodge media.
    lodge_img = (
        await api_client.post(
            f"/api/admin/lodge/{_SEED_LODGE}/media",
            json={"asset_kind": "gallery", "storage_url": "https://cdn.example.com/lodge.jpg"},
        )
    ).json()
    assert lodge_img["entity_type"] == "lodge"
    assert lodge_img["company_id"] == company_id
    lodge_list = (await api_client.get(f"/api/admin/lodge/{_SEED_LODGE}/media")).json()
    assert any(a["id"] == lodge_img["id"] for a in lodge_list["media"])

    # Company logo media.
    logo = (
        await api_client.post(
            f"/api/admin/company/{company_id}/media",
            json={"asset_kind": "logo", "storage_url": "https://cdn.example.com/logo.png"},
        )
    ).json()
    assert logo["entity_type"] == "company"
    assert logo["entity_id"] == company_id
    assert logo["company_id"] == company_id
    logo_list = (await api_client.get(f"/api/admin/company/{company_id}/media")).json()
    assert [a["id"] for a in logo_list["media"]] == [logo["id"]]


async def test_unknown_entity_type_returns_400(api_client) -> None:
    resp = await api_client.post(
        "/api/admin/safari/no-such/media",
        json={"asset_kind": "hero", "storage_url": "https://cdn.example.com/x.jpg"},
    )
    assert resp.status_code == 400


async def test_missing_entity_returns_404(api_client) -> None:
    resp = await api_client.get("/api/admin/package/no-such-package/media")
    assert resp.status_code == 404


async def test_update_and_delete_missing_media_returns_404(api_client) -> None:
    put = await api_client.put(
        "/api/admin/media/no-such-media", json={"alt_text": "x"}
    )
    assert put.status_code == 404
    delete = await api_client.delete("/api/admin/media/no-such-media")
    assert delete.status_code == 404
