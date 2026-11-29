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
"""Lodge/package region guard (tier-mismatch fix).

A package's ``parks`` field lists the regions its itinerary actually visits.
Assigning a lodge located in some other region would route a client to a
park they never travel to. ``_validate_lodge_assignments`` in
``fast_api_app.py`` now rejects such assignments on both
``POST /api/admin/packages`` and ``PUT /api/admin/packages/{id}`` with a 400
naming the offending lodge(s) and the package's allowed regions.

The `api_client` fixture runs with `AUTH_DISABLED=true` (synthetic
super-admin) and seeds the catalogue on startup, so the seeded
``tz-serengeti-budget-camping-6d`` package (parks: Serengeti, Ngorongoro
Crater, Lake Manyara) and ``serengeti-serena``/``mara-serena`` lodges
(Serengeti / Masai Mara respectively) are available.
"""

from __future__ import annotations

_SEED_PKG = "tz-serengeti-budget-camping-6d"
_IN_REGION_LODGE = "serengeti-serena"  # park: Serengeti — in the package's parks
_OUT_OF_REGION_LODGE = "mara-serena"  # park: Masai Mara — NOT in the package's parks


async def test_create_package_rejects_out_of_region_lodge(api_client) -> None:
    resp = await api_client.post(
        "/api/admin/packages",
        json={
            "name": "Region Guard Create Test",
            "tier": "classic",
            "duration_days": 5,
            "parks": ["Serengeti", "Ngorongoro Crater"],
            "price_usd": 2000,
            "lodge_assignments": [
                {"lodge_id": _OUT_OF_REGION_LODGE, "nights": 2, "sort_order": 0},
            ],
        },
    )
    assert resp.status_code == 400
    body = resp.json()
    assert "Angama Mara" in body["detail"] or "Masai Mara" in body["detail"]
    assert "Serengeti" in body["detail"]


async def test_create_package_accepts_in_region_lodge(api_client) -> None:
    resp = await api_client.post(
        "/api/admin/packages",
        json={
            "name": "Region Guard Create OK Test",
            "tier": "classic",
            "duration_days": 5,
            "parks": ["Serengeti", "Ngorongoro Crater"],
            "price_usd": 2000,
            "lodge_assignments": [
                {"lodge_id": _IN_REGION_LODGE, "nights": 2, "sort_order": 0},
            ],
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert [l["id"] for l in body["lodges"]] == [_IN_REGION_LODGE]


async def test_update_package_rejects_out_of_region_lodge(api_client) -> None:
    resp = await api_client.put(
        f"/api/admin/packages/{_SEED_PKG}",
        json={
            "lodge_assignments": [
                {"lodge_id": _OUT_OF_REGION_LODGE, "nights": 2, "sort_order": 0},
            ],
        },
    )
    assert resp.status_code == 400
    assert "Masai Mara" in resp.json()["detail"]


async def test_update_package_with_new_parks_validates_against_new_parks(
    api_client,
) -> None:
    # Widening the package's parks to include the lodge's region in the same
    # request is allowed — validation uses the *effective* (incoming) parks,
    # not the stale pre-update value.
    resp = await api_client.put(
        f"/api/admin/packages/{_SEED_PKG}",
        json={
            "parks": ["Serengeti", "Ngorongoro Crater", "Lake Manyara", "Masai Mara"],
            "lodge_assignments": [
                {"lodge_id": _OUT_OF_REGION_LODGE, "nights": 2, "sort_order": 0},
            ],
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert any(l["id"] == _OUT_OF_REGION_LODGE for l in body["lodges"])


async def test_update_package_lodge_only_validates_against_existing_parks(
    api_client,
) -> None:
    # Not touching `parks` in this request means validation falls back to the
    # package's current (unchanged) parks.
    resp = await api_client.put(
        f"/api/admin/packages/{_SEED_PKG}",
        json={
            "lodge_assignments": [
                {"lodge_id": _IN_REGION_LODGE, "nights": 3, "sort_order": 0},
            ],
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert [l["id"] for l in body["lodges"]] == [_IN_REGION_LODGE]
