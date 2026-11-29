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
"""Integration tests for the immersive-map provider/admin control plane.

Covers the fail-closed case ``map-config`` surface (no credentials, truthful
unavailability reasons), admin provider CRUD with optimistic concurrency,
secret-reference namespace rules and redacted probes, safety policy versions,
and the authored-scene draft → review → publish → revoke lifecycle with
content-permission enforcement and global-kill dominance.
"""

from __future__ import annotations

from collections.abc import AsyncIterator

import httpx
import pytest

from app.auth import Principal, require_staff
from app.settings import get_settings

pytestmark = pytest.mark.usefixtures("published_package")

GOOD_REF = "projects/safari-prod/secrets/map-default-google-direct/versions/1"
CROSS_TENANT_REF = "projects/safari-prod/secrets/map-other-tenant-google-direct/versions/1"


async def _create_case(api_client: httpx.AsyncClient) -> str:
    resp = await api_client.post(
        "/api/cases", json={"name": "Map Client", "email": "map@example.com"}
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["case"]["id"]


def _enable_global_kills(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = get_settings()
    monkeypatch.setattr(settings, "STORY_EXPERIENCE_ENABLED", True)
    monkeypatch.setattr(settings, "IMMERSIVE_MAP_ENABLED", True)
    monkeypatch.setattr(settings, "IMMERSIVE_MAP_PROVIDERS_ENABLED", True)
    monkeypatch.setattr(settings, "IMMERSIVE_MAP_TERRAIN_ENABLED", True)
    monkeypatch.setattr(settings, "SCENE_PUBLISHING_ENABLED", True)
    monkeypatch.setattr(settings, "LIVE_COMMUNITY_ENABLED", True)
    monkeypatch.setattr(settings, "VIDEO_PROCESSING_ENABLED", True)


@pytest.fixture
async def scoped_staff(api_client: httpx.AsyncClient) -> AsyncIterator[httpx.AsyncClient]:
    """Client whose staff principal is tenant-scoped without permissions."""

    async def _tenant_staff() -> Principal:
        return Principal(
            uid="tenant-staff",
            email="tenant-staff@example.com",
            is_staff=True,
            company_id="default",
            permissions=frozenset(),
        )

    from app import fast_api_app as fast_api_app_module

    fast_api_app_module.app.dependency_overrides[require_staff] = _tenant_staff
    try:
        yield api_client
    finally:
        fast_api_app_module.app.dependency_overrides.pop(require_staff, None)


# ---------------------------------------------------------------------------
# Case map-config (Task 7 backend surface)
# ---------------------------------------------------------------------------


async def test_map_config_fails_closed_without_credentials(
    api_client: httpx.AsyncClient,
) -> None:
    case_id = await _create_case(api_client)
    resp = await api_client.get(f"/api/cases/{case_id}/map-config")
    assert resp.status_code == 200
    payload = resp.json()
    # Global kills are off in the default test environment: fail closed.
    assert payload["immersiveEnabled"] is False
    assert payload["unavailableReason"] in {"global_kill", "tenant_disabled"}
    assert len(payload["sources"]) == 10
    assert all(source["enabled"] is False for source in payload["sources"])
    assert all(source.get("reason") for source in payload["sources"])
    # No credential material may appear anywhere in the response.
    body = resp.text.lower()
    assert "credential" not in body
    assert "secret_reference" not in body
    assert "browsercredential" not in body
    # Legacy client alias serves the same payload.
    alias = await api_client.get(f"/api/cases/{case_id}/story/replay-config")
    assert alias.status_code == 200
    assert alias.json() == payload


async def test_map_config_404_for_unknown_case(api_client: httpx.AsyncClient) -> None:
    resp = await api_client.get("/api/cases/does-not-exist/map-config")
    assert resp.status_code == 404


async def test_map_config_serves_ready_provider_when_gates_open(
    api_client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _enable_global_kills(monkeypatch)
    monkeypatch.setattr(get_settings(), "MAP_SECRET_ALLOWED_PROJECTS", "safari-prod")
    resp = await api_client.put(
        "/api/admin/tenant-controls?company_id=default",
        json={"story_experience_enabled": True, "map_3d_enabled": True},
    )
    assert resp.status_code == 200
    resp = await api_client.put(
        "/api/admin/map-providers",
        json={
            "providers": [
                {
                    "provider_id": "google-photoreal-direct",
                    "enabled": True,
                    "precedence": 1,
                    "secret_reference": GOOD_REF,
                    "entitlement_status": "approved",
                }
            ]
        },
    )
    assert resp.status_code == 200, resp.text

    case_id = await _create_case(api_client)
    config_resp = await api_client.get(f"/api/cases/{case_id}/map-config")
    payload = config_resp.json()
    assert payload["immersiveEnabled"] is True
    assert payload["precedence"] == ["google-photoreal-direct"]
    by_id = {source["sourceId"]: source for source in payload["sources"]}
    assert by_id["google-photoreal-direct"]["enabled"] is True
    assert by_id["mapbox-globe"]["enabled"] is False
    # The case-facing config never carries even a secret reference.
    assert "secret_reference" not in config_resp.text.lower()


# ---------------------------------------------------------------------------
# Admin provider configuration
# ---------------------------------------------------------------------------


async def test_provider_upsert_optimistic_concurrency(
    api_client: httpx.AsyncClient,
) -> None:
    body = {"providers": [{"provider_id": "mapbox-globe", "enabled": True}]}
    first = await api_client.put("/api/admin/map-providers", json=body)
    assert first.status_code == 200
    row = first.json()["providers"][0]
    assert row["config_revision"] >= 1

    stale = dict(body["providers"][0], expected_revision=1)
    conflict = await api_client.put(
        "/api/admin/map-providers", json={"providers": [stale]}
    )
    assert conflict.status_code == 409

    fresh = dict(body["providers"][0], expected_revision=row["config_revision"])
    ok = await api_client.put("/api/admin/map-providers", json={"providers": [fresh]})
    assert ok.status_code == 200


async def test_provider_secret_reference_namespace_enforced(
    api_client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "MAP_SECRET_ALLOWED_PROJECTS", "safari-prod")
    resp = await api_client.put(
        "/api/admin/map-providers?company_id=default",
        json={
            "providers": [
                {
                    "provider_id": "google-photoreal-direct",
                    "enabled": True,
                    "secret_reference": CROSS_TENANT_REF,
                }
            ]
        },
    )
    assert resp.status_code == 400
    assert "namespace" in resp.json()["detail"]

    # Without an approved project allowlist every reference is rejected.
    monkeypatch.setattr(get_settings(), "MAP_SECRET_ALLOWED_PROJECTS", "")
    resp = await api_client.put(
        "/api/admin/map-providers?company_id=default",
        json={
            "providers": [
                {
                    "provider_id": "google-photoreal-direct",
                    "enabled": True,
                    "secret_reference": GOOD_REF,
                }
            ]
        },
    )
    assert resp.status_code == 400


async def test_provider_probe_records_redacted_result(
    api_client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "MAP_SECRET_ALLOWED_PROJECTS", "safari-prod")
    created = await api_client.put(
        "/api/admin/map-providers",
        json={
            "providers": [
                {
                    "provider_id": "google-photoreal-direct",
                    "enabled": True,
                    "secret_reference": GOOD_REF,
                }
            ]
        },
    )
    assert created.status_code == 200
    row = created.json()["providers"][0]

    ok = await api_client.post(
        "/api/admin/map-providers/google-photoreal-direct/actions/probe",
        json={"expected_revision": row["config_revision"]},
    )
    assert ok.status_code == 200
    assert ok.json()["last_probe_status"] == "ok"

    # Rotation to an unapproved project is rejected and leaves the row intact.
    bad_project = "projects/other-project/secrets/map-global-google-direct/versions/1"
    rotated = await api_client.post(
        "/api/admin/map-providers/google-photoreal-direct/actions/rotate-reference",
        json={
            "secret_reference": bad_project,
            "expected_revision": ok.json()["config_revision"],
        },
    )
    assert rotated.status_code == 400

    still_ok = await api_client.post(
        "/api/admin/map-providers/google-photoreal-direct/actions/probe",
        json={"expected_revision": ok.json()["config_revision"]},
    )
    assert still_ok.status_code == 200
    assert still_ok.json()["last_probe_status"] == "ok"

    # If the platform allowlist is later withdrawn, the probe fails closed and
    # stores a redacted reason — never credential material.
    monkeypatch.setattr(get_settings(), "MAP_SECRET_ALLOWED_PROJECTS", "")
    failed = await api_client.post(
        "/api/admin/map-providers/google-photoreal-direct/actions/probe",
        json={"expected_revision": still_ok.json()["config_revision"]},
    )
    assert failed.status_code == 200
    assert failed.json()["last_probe_status"] == "invalid_reference"
    assert "approved Secret Manager projects" in (
        failed.json()["last_probe_detail"] or ""
    )
    # Rotation did not disturb the unrelated Mapbox row (still unconfigured).
    listing = (await api_client.get("/api/admin/map-providers")).json()
    assert all(
        entry["provider_id"] != "mapbox-globe"
        or entry["last_probe_status"] is None
        for entry in listing["providers"]
    )


async def test_global_scope_is_super_admin_only(scoped_staff: httpx.AsyncClient) -> None:
    resp = await scoped_staff.get("/api/admin/map-providers")
    assert resp.status_code == 403
    resp = await scoped_staff.get("/api/admin/map-providers?company_id=other-tenant")
    assert resp.status_code == 403
    resp = await scoped_staff.get("/api/admin/map-providers?company_id=default")
    assert resp.status_code == 200
    assert resp.json()["scope"] == "tenant"


# ---------------------------------------------------------------------------
# Layers / presets
# ---------------------------------------------------------------------------


async def test_layers_and_presets_revision_guard(api_client: httpx.AsyncClient) -> None:
    layers = await api_client.put(
        "/api/admin/map-layers?company_id=default",
        json={"layers": [{"layer_id": "own-trail", "enabled": True}]},
    )
    assert layers.status_code == 200
    revision = layers.json()["layers"][0]["revision"]
    conflict = await api_client.put(
        "/api/admin/map-layers?company_id=default",
        json={"layers": [{"layer_id": "own-trail", "enabled": False, "expected_revision": 99}]},
    )
    assert conflict.status_code == 409
    ok = await api_client.put(
        "/api/admin/map-layers?company_id=default",
        json={
            "layers": [
                {"layer_id": "own-trail", "enabled": False, "expected_revision": revision}
            ]
        },
    )
    assert ok.status_code == 200

    presets = await api_client.put(
        "/api/admin/map-presets?company_id=default",
        json={"presets": [{"preset_id": "thermal", "enabled": True, "values": {"intensity": 0.5}}]},
    )
    assert presets.status_code == 200
    bad = await api_client.put(
        "/api/admin/map-presets?company_id=default",
        json={"presets": [{"preset_id": "thermal", "values": {"shaders": "x"}}]},
    )
    assert bad.status_code == 400


# ---------------------------------------------------------------------------
# Safety: flags, exclusion policy versions, audit
# ---------------------------------------------------------------------------


async def test_map_safety_update_creates_policy_version(
    api_client: httpx.AsyncClient,
) -> None:
    resp = await api_client.put(
        "/api/admin/map-safety?company_id=default",
        json={
            "live_community_enabled": True,
            "exclusion_policy": {
                "name": "serengeti-camps",
                "buffer_m": 500,
                "zone_labels": ["lodge", "sensitive_wildlife"],
            },
        },
    )
    assert resp.status_code == 200
    assert resp.json()["flags"]["live_community_enabled"] is True

    snapshot = await api_client.get("/api/admin/map-safety?company_id=default")
    assert snapshot.status_code == 200
    data = snapshot.json()
    assert len(data["exclusion_policies"]) == 1
    assert data["exclusion_policies"][0]["buffer_m"] == 500
    # Policy versions are coordinate-free.
    assert "latitude" not in snapshot.text.lower()
    assert data["recent_audit"], "expected coordinate-free audit entries"


# ---------------------------------------------------------------------------
# Authored scenes
# ---------------------------------------------------------------------------


def _draft_body(case_id: str) -> dict:
    return {
        "scene_key": "overview_v1",
        "title": "Journey overview",
        "source_revision": "rev-1",
        "audience": "staff",
        "config": {"default_terrain": "ellipsoid"},
        "shots": [
            {
                "ordinal": 0,
                "kind": "overview",
                "title": "The whole journey",
                "camera_intent": {"latitude": -2.33, "longitude": 34.83, "height": 500000},
                "duration_ms": 6000,
            },
            {
                "ordinal": 1,
                "kind": "text",
                "caption": "An honest text-only stop.",
            },
        ],
    }


async def test_scene_lifecycle_with_permission_and_kill_gates(
    api_client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    case_id = await _create_case(api_client)
    created = await api_client.post(
        f"/api/admin/cases/{case_id}/scenes/drafts", json=_draft_body(case_id)
    )
    assert created.status_code == 201, created.text
    scene = created.json()
    assert scene["status"] == "draft"
    assert len(scene["shots"]) == 2
    revision = scene["revision"]

    # Draft-only edits; stale revision conflicts.
    conflict = await api_client.put(
        f"/api/admin/scenes/{scene['scene_id']}",
        json={"title": "Renamed", "expected_revision": 99},
    )
    assert conflict.status_code == 409
    updated = await api_client.put(
        f"/api/admin/scenes/{scene['scene_id']}",
        json={"title": "Renamed", "expected_revision": revision},
    )
    assert updated.status_code == 200
    assert updated.json()["revision"] == revision + 1

    # Publishing before review fails; review then publish requires the
    # publishing capability (global + tenant).
    early = await api_client.post(
        f"/api/admin/scenes/{scene['scene_id']}/actions/publish",
        json={"expected_revision": revision + 1},
    )
    assert early.status_code in {400, 409}

    reviewed = await api_client.post(
        f"/api/admin/scenes/{scene['scene_id']}/actions/review",
        json={"expected_revision": revision + 1},
    )
    assert reviewed.status_code == 200
    assert reviewed.json()["status"] == "in_review"

    blocked = await api_client.post(
        f"/api/admin/scenes/{scene['scene_id']}/actions/publish",
        json={"expected_revision": reviewed.json()["revision"]},
    )
    assert blocked.status_code == 400

    _enable_global_kills(monkeypatch)
    await api_client.put(
        "/api/admin/tenant-controls?company_id=default",
        json={"story_experience_enabled": True, "map_3d_enabled": True,
              "scene_publishing_enabled": True},
    )
    published = await api_client.post(
        f"/api/admin/scenes/{scene['scene_id']}/actions/publish",
        json={"expected_revision": reviewed.json()["revision"]},
    )
    assert published.status_code == 200
    assert published.json()["status"] == "published"

    # A traveler (non-staff) viewer sees the published scene.
    visible = (await api_client.get(f"/api/cases/{case_id}/scenes")).json()
    assert [s["status"] for s in visible["scenes"]] == ["published"]

    revoked = await api_client.post(
        f"/api/admin/scenes/{scene['scene_id']}/actions/revoke",
        json={"expected_revision": published.json()["revision"]},
    )
    assert revoked.status_code == 200
    after_revoke = (await api_client.get(f"/api/cases/{case_id}/scenes")).json()
    assert after_revoke["scenes"] == []
    single = await api_client.get(f"/api/cases/{case_id}/scenes/{scene['scene_id']}")
    assert single.json()["scene"]["status"] == "revoked"


async def test_scene_publish_requires_content_permission(
    scoped_staff: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _enable_global_kills(monkeypatch)
    case_id = await _create_case(scoped_staff)
    created = await scoped_staff.post(
        f"/api/admin/cases/{case_id}/scenes/drafts", json=_draft_body(case_id)
    )
    assert created.status_code == 201
    scene = created.json()
    reviewed = await scoped_staff.post(
        f"/api/admin/scenes/{scene['scene_id']}/actions/review",
        json={"expected_revision": scene["revision"]},
    )
    assert reviewed.status_code == 200
    await scoped_staff.put(
        "/api/admin/tenant-controls?company_id=default",
        json={"story_experience_enabled": True, "map_3d_enabled": True,
              "scene_publishing_enabled": True},
    )
    denied = await scoped_staff.post(
        f"/api/admin/scenes/{scene['scene_id']}/actions/publish",
        json={"expected_revision": reviewed.json()["revision"]},
    )
    assert denied.status_code == 403


async def test_scene_rejects_unbounded_camera_and_arbitrary_config(
    api_client: httpx.AsyncClient,
) -> None:
    case_id = await _create_case(api_client)
    bad = _draft_body(case_id)
    bad["shots"][0]["camera_intent"] = {"latitude": 999}
    resp = await api_client.post(f"/api/admin/cases/{case_id}/scenes/drafts", json=bad)
    assert resp.status_code == 422

    evil = _draft_body(case_id)
    evil["scene_key"] = "script_v1"
    evil["config"] = {"shaders": "alert(1)"}
    resp = await api_client.post(f"/api/admin/cases/{case_id}/scenes/drafts", json=evil)
    assert resp.status_code == 422


# ---------------------------------------------------------------------------
# Map models registry
# ---------------------------------------------------------------------------


async def test_map_model_registration_and_approval(api_client: httpx.AsyncClient) -> None:
    resp = await api_client.post(
        "/api/admin/map-models",
        json={
            "asset_type": "safari_vehicle",
            "storage_ref": "gs://models/safari-vehicle.glb",
            "sha256": "a" * 64,
            "license_url": "https://creativecommons.org/licenses/by/4.0/",
            "rights": {"commercial": True, "derivative": True},
            "asset_metadata": {"creator": "Open Models", "revision": "r1"},
        },
    )
    assert resp.status_code == 201
    asset = resp.json()
    assert asset["status"] == "draft"

    approved = await api_client.post(f"/api/admin/map-models/{asset['id']}/actions/approve")
    assert approved.status_code == 200
    assert approved.json()["status"] == "approved"

    revoked = await api_client.post(f"/api/admin/map-models/{asset['id']}/actions/revoke")
    assert revoked.status_code == 200
    assert revoked.json()["status"] == "revoked"

    missing = await api_client.post("/api/admin/map-models/nope/actions/approve")
    assert missing.status_code == 404


# ---------------------------------------------------------------------------
# Case deletion clears case-owned control-plane rows
# ---------------------------------------------------------------------------


async def test_case_deletion_removes_scenes(api_client: httpx.AsyncClient) -> None:
    case_id = await _create_case(api_client)
    created = await api_client.post(
        f"/api/admin/cases/{case_id}/scenes/drafts", json=_draft_body(case_id)
    )
    scene = created.json()
    from sqlalchemy import select

    from app.db import session_scope
    from app.map_models import JourneySceneORM

    resp = await api_client.delete(f"/api/cases/{case_id}")
    assert resp.status_code in {200, 204}

    async with session_scope() as session:
        remaining = (
            await session.execute(
                select(JourneySceneORM).where(JourneySceneORM.case_id == case_id)
            )
        ).scalars().all()
    assert remaining == []
    assert scene["scene_id"]  # silence unused-var linters
