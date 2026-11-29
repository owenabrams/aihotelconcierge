"""HTTP contracts for the secured curated POI/event catalogue."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone


async def _new_event(api_client, *, sensitive: bool = False, precision: str = "exact") -> dict:
    now = datetime.now(timezone.utc)
    response = await api_client.post(
        "/api/admin/catalogue/events",
        json={
            "name": "Migration Watch", "category_slug": "event", "tags": ["migration"],
            "species_slugs": ["wildebeest"],  # accepted request field; stripped for event ORM.
            "location": {"type": "Point", "coordinates": [34.5, -2.5]},
            "location_precision": precision, "is_sensitive": sensitive,
            "starts_at": (now - timedelta(hours=1)).isoformat(),
            "ends_at": (now + timedelta(hours=1)).isoformat(),
        },
    )
    assert response.status_code == 200, response.text
    return response.json()


async def test_catalogue_event_route_is_not_shadowed_and_is_paginated(api_client) -> None:
    created = await _new_event(api_client)
    assert created["kind"] == "event"
    assert created["species_slugs"] == []
    listed = await api_client.get("/api/admin/catalogue/events?limit=1&offset=0")
    assert listed.status_code == 200
    assert listed.json()["limit"] == 1
    assert any(item["id"] == created["id"] for item in listed.json()["items"])


async def test_sensitive_catalogue_projection_hides_coordinates_and_includes_metadata(api_client) -> None:
    created = await _new_event(api_client, sensitive=True, precision="withheld")
    for action in ("submit", "approve", "publish"):
        response = await api_client.post(
            f"/api/admin/catalogue/events/{created['id']}/actions/{action}", json={}
        )
        assert response.status_code == 200, response.text
    case = (await api_client.post("/api/cases", json={"name": "Map", "email": "map@example.com"})).json()["case"]
    response = await api_client.get(f"/api/cases/{case['id']}/points-of-interest")
    projected = next(item for item in response.json()["points_of_interest"] if item["id"] == created["id"])
    assert projected["lat"] is None and projected["lng"] is None
    assert projected["location_precision"] == "withheld"
    assert projected["provenance"] == "operator"


async def test_catalogue_action_and_media_paths_are_explicit(api_client) -> None:
    created = await _new_event(api_client)
    # The generic entry read cannot consume 'actions'/'media' as ids: explicit
    # route definitions produce domain errors rather than treating them as ids.
    response = await api_client.post(
        f"/api/admin/catalogue/events/{created['id']}/actions/submit", json={}
    )
    assert response.status_code == 200
    response = await api_client.post("/api/admin/catalogue/media/register", json={"media_asset_id": "missing"})
    assert response.status_code == 404

async def test_catalogue_routes_enforce_permission_and_tenant_scope(api_client) -> None:
    import app.fast_api_app as api_module
    from app.auth import Principal
    from app.settings import get_settings

    company_id = get_settings().DEFAULT_COMPANY_ID
    curator = Principal(uid="curator", email=None, is_staff=True, company_id=company_id, permissions=frozenset({"catalogue:curate"}))
    api_module.app.dependency_overrides[api_module.require_staff] = lambda: curator
    created = await _new_event(api_client)

    no_grant = Principal(uid="no-grant", email=None, is_staff=True, company_id=company_id, permissions=frozenset())
    api_module.app.dependency_overrides[api_module.require_staff] = lambda: no_grant
    assert (await api_client.get("/api/admin/catalogue/events")).status_code == 403

    other_tenant = Principal(uid="other", email=None, is_staff=True, company_id="other-tenant", permissions=frozenset({"catalogue:curate"}))
    api_module.app.dependency_overrides[api_module.require_staff] = lambda: other_tenant
    assert (await api_client.get(f"/api/admin/catalogue/events/{created['id']}")).status_code == 404
    api_module.app.dependency_overrides.clear()
