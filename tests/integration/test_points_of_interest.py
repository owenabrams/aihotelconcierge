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
"""Admin Points-of-Interest CRUD + client read-filter logic (Item 4).

Covers:
- `GET/POST /api/admin/points-of-interest` and `GET/PUT/DELETE
  /api/admin/points-of-interest/{id}` — the same `require_staff`-gated CRUD
  contract as lodges (`app/fast_api_app.py`'s `admin_*_lodge` routes).
- `GET /api/cases/{case_id}/points-of-interest` — the client-facing read
  route, filtered to active POIs whose date window (if any) covers "now":
  permanent POIs (no `starts_at`/`ends_at`) always show; dated events only
  show while `starts_at <= now <= ends_at`; expired/future events and
  soft-deleted (`is_active=False`) POIs are excluded.

The `api_client` fixture runs with `AUTH_DISABLED=true` (synthetic
super-admin) and seeds the catalogue on startup.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.settings import get_settings


async def test_poi_crud_lifecycle(api_client) -> None:
    company_id = get_settings().DEFAULT_COMPANY_ID

    # Create a permanent POI (no date window).
    created = (
        await api_client.post(
            "/api/admin/points-of-interest",
            json={
                "name": "Hippo Pool Viewpoint",
                "category": "viewpoint",
                "park": "Queen Elizabeth NP",
                "description": "Overlook above the Kazinga Channel hippo pool.",
                "location_lat": -0.1957,
                "location_lng": 29.8916,
            },
        )
    ).json()
    assert created["company_id"] == company_id
    assert created["name"] == "Hippo Pool Viewpoint"
    assert created["category"] == "viewpoint"
    assert created["is_active"] is True
    assert created["starts_at"] is None
    assert created["ends_at"] is None
    poi_id = created["id"]

    # GET single.
    fetched = (
        await api_client.get(f"/api/admin/points-of-interest/{poi_id}")
    ).json()
    assert fetched["id"] == poi_id
    assert fetched["park"] == "Queen Elizabeth NP"

    # GET list includes it.
    listed = (await api_client.get("/api/admin/points-of-interest")).json()
    assert any(p["id"] == poi_id for p in listed["points_of_interest"])

    # PUT partial update.
    updated = (
        await api_client.put(
            f"/api/admin/points-of-interest/{poi_id}",
            json={"description": "Best at sunrise; bring binoculars."},
        )
    ).json()
    assert updated["description"] == "Best at sunrise; bring binoculars."
    assert updated["name"] == "Hippo Pool Viewpoint"  # unset fields untouched

    # DELETE soft-deletes.
    deleted = (
        await api_client.delete(f"/api/admin/points-of-interest/{poi_id}")
    ).json()
    assert deleted == {"id": poi_id, "is_active": False}

    # Default (active_only=True) list no longer includes it.
    listed_after = (await api_client.get("/api/admin/points-of-interest")).json()
    assert not any(p["id"] == poi_id for p in listed_after["points_of_interest"])

    # active_only=false still shows it.
    listed_all = (
        await api_client.get("/api/admin/points-of-interest?active_only=false")
    ).json()
    assert any(p["id"] == poi_id for p in listed_all["points_of_interest"])


async def test_poi_get_unknown_id_is_404(api_client) -> None:
    resp = await api_client.get("/api/admin/points-of-interest/does-not-exist")
    assert resp.status_code == 404


async def test_client_map_sees_permanent_and_current_event_pois_only(
    api_client,
) -> None:
    now = datetime.now(timezone.utc)

    # Permanent POI — always relevant.
    permanent = (
        await api_client.post(
            "/api/admin/points-of-interest",
            json={
                "name": "Ishasha Ranger Post",
                "category": "ranger_post",
                "park": "Queen Elizabeth NP",
                "location_lat": -0.5911,
                "location_lng": 29.7059,
            },
        )
    ).json()

    # Currently-active dated event (started yesterday, ends tomorrow).
    current_event = (
        await api_client.post(
            "/api/admin/points-of-interest",
            json={
                "name": "Wildebeest Migration Crossing",
                "category": "event",
                "park": "Serengeti NP",
                "starts_at": (now - timedelta(days=1)).isoformat(),
                "ends_at": (now + timedelta(days=1)).isoformat(),
            },
        )
    ).json()

    # Expired event (ended last week) — must be filtered out.
    expired_event = (
        await api_client.post(
            "/api/admin/points-of-interest",
            json={
                "name": "Last Month's Cultural Festival",
                "category": "event",
                "park": "Serengeti NP",
                "starts_at": (now - timedelta(days=14)).isoformat(),
                "ends_at": (now - timedelta(days=7)).isoformat(),
            },
        )
    ).json()

    # Future event (starts next month) — must be filtered out.
    future_event = (
        await api_client.post(
            "/api/admin/points-of-interest",
            json={
                "name": "Next Season's Great Migration",
                "category": "event",
                "park": "Serengeti NP",
                "starts_at": (now + timedelta(days=30)).isoformat(),
                "ends_at": (now + timedelta(days=45)).isoformat(),
            },
        )
    ).json()

    case = (
        await api_client.post(
            "/api/cases", json={"name": "POI Test Case", "email": "poi@example.com"}
        )
    ).json()["case"]

    resp = await api_client.get(f"/api/cases/{case['id']}/points-of-interest")
    assert resp.status_code == 200
    names = {p["name"] for p in resp.json()["points_of_interest"]}

    assert permanent["name"] in names
    assert current_event["name"] in names
    assert expired_event["name"] not in names
    assert future_event["name"] not in names
