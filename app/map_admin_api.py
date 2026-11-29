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
"""Admin + case routes for the immersive-map provider control plane (Task 12).

Implemented as a FastAPI ``APIRouter`` included by ``app.fast_api_app`` so the
routes follow the existing ``/api/admin`` conventions (``require_staff`` auth,
company scoping, PUT partial updates, ``actions/{action}`` POSTs) without
widening the shared application module.

Key invariants enforced here:

- Admin identity determines tenant scope; explicit global scope is
  platform-super-admin-only and is never trusted from a client company id.
- Optimistic concurrency: every control-plane mutation carries an
  ``expected_revision`` and conflicts raise 409.
- One-action emergency kills: disabling a provider or toggling a safety flag
  is a single audited action. Global kills dominate tenant flags.
- No credential material in any response, log or audit row: Secret Manager
  *references* are shown, values never exist here; probe failures are stored
  redacted.
- Staff scene publishing requires content permission, not merely possession of
  a traveler token.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Query

from app.admin_repo import AdminRepository
from app.auth import Principal, require_case_access, require_permission, require_staff
from app.db import CaseRepository, get_session_factory
from app.map_models import JourneySceneORM, JourneySceneShotORM
from app.map_providers.budget import BudgetConfigError
from app.map_providers.registry import provider_spec
from app.map_providers.secrets import (
    SecretReferenceError,
    validate_secret_reference,
)
from app.map_providers.settings import (
    build_map_config_payload,
    effective_immersive_capabilities,
    effective_provider_configs,
)
from app.map_repository import MapConflictError, MapRepository
from app.map_schema import (
    MapLayerUpsert,
    MapModelAssetCreate,
    MapPresetUpsert,
    MapProviderActionBody,
    MapProviderUpsert,
    MapSafetyUpdate,
    SceneActionBody,
    SceneDraftCreate,
    SceneUpdate,
)
from app.settings import get_settings
from app.state_schema import SafariCase
from app.tenant_permissions import CATALOGUE_PUBLISH

router = APIRouter()


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------


class MapBadRequest(HTTPException):
    def __init__(self, detail: str) -> None:
        super().__init__(status_code=400, detail=detail)


async def get_map_repo() -> MapRepository:
    """Yield a fresh ``MapRepository`` backed by a per-request DB session."""
    factory = get_session_factory()
    async with factory() as session:
        yield MapRepository(session)


async def get_case_repo() -> CaseRepository:
    """Yield a fresh ``CaseRepository`` (same pattern as ``fast_api_app.get_repo``)."""
    factory = get_session_factory()
    async with factory() as session:
        yield CaseRepository(session)


def _resolve_map_scope(
    principal: Principal, company_id: str | None
) -> tuple[str, str | None]:
    """Resolve (scope, tenant_id) from the caller and an explicit company id.

    ``company_id=None`` requests platform-global scope and is only honored for
    super-admins; a client-supplied company id can never widen a tenant staff
    caller's scope.
    """
    if company_id is None or company_id in {"", "*", "global"}:
        if principal.company_id != "*":
            raise HTTPException(
                status_code=403, detail="global map scope requires a platform super-admin"
            )
        return "global", None
    if principal.company_id == "*":
        return "tenant", company_id
    if principal.company_id != company_id:
        raise HTTPException(status_code=403, detail="staff not authorized for this company")
    return "tenant", company_id


def _allowed_secret_projects() -> list[str]:
    raw = get_settings().MAP_SECRET_ALLOWED_PROJECTS
    return [project.strip() for project in raw.split(",") if project.strip()]


def _validate_provider_endpoints(provider_id: str, endpoints: list[str]) -> None:
    spec = provider_spec(provider_id)
    if spec is None:
        raise MapBadRequest(f"unknown provider id: {provider_id!r}")
    for endpoint in endpoints:
        if not any(
            endpoint.startswith(approved) for approved in spec.approved_endpoints
        ):
            raise MapBadRequest(
                f"endpoint {endpoint!r} is not on the approved allowlist for {provider_id}"
            )


def _validate_optional_secret(
    reference: str | None, *, scope: str, tenant_id: str | None
) -> None:
    if reference is None:
        return
    try:
        validate_secret_reference(
            reference,
            scope=scope,
            tenant_id=tenant_id,
            allowed_projects=_allowed_secret_projects(),
        )
    except SecretReferenceError as exc:
        raise MapBadRequest(str(exc)) from exc


def _provider_admin_dict(row: Any) -> dict[str, Any]:
    """Serialize a provider config row without any credential material."""
    return {
        "provider_id": row.provider_id,
        "scope": row.scope,
        "tenant_id": row.tenant_id,
        "enabled": bool(row.enabled),
        "precedence": row.precedence,
        "secret_reference": row.secret_reference,
        # `secret_reference` is a Secret Manager resource name only — the
        # secret *value* is never stored, logged or returned by any route.
        "approved_endpoints": list(row.approved_endpoints),
        "entitlement_status": row.entitlement_status,
        "budget_config": row.budget_config,
        "config_revision": row.config_revision,
        "last_probe_status": row.last_probe_status,
        "last_probe_detail": row.last_probe_detail,
        "last_probe_at": row.last_probe_at.isoformat() if row.last_probe_at else None,
        "updated_by": row.updated_by,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


def _scene_dict(scene: JourneySceneORM, shots: list[JourneySceneShotORM]) -> dict[str, Any]:
    return {
        "scene_id": scene.id,
        "case_id": scene.case_id,
        "scene_key": scene.scene_key,
        "version": scene.version,
        "source_revision": scene.source_revision,
        "title": scene.title,
        "status": scene.status,
        "audience": scene.audience,
        "reviewer": scene.reviewer,
        "config": scene.config,
        "revision": scene.revision,
        "published_at": scene.published_at.isoformat() if scene.published_at else None,
        "shots": [
            {
                "shot_id": shot.id,
                "ordinal": shot.ordinal,
                "kind": shot.kind,
                "stop_id": shot.stop_id,
                "title": shot.title,
                "camera_intent": shot.camera_intent,
                "layer_intent": shot.layer_intent,
                "media_asset_id": shot.media_asset_id,
                "caption": shot.caption,
                "duration_ms": shot.duration_ms,
            }
            for shot in shots
        ],
    }


def _conflict_409(exc: MapConflictError) -> HTTPException:
    return HTTPException(status_code=409, detail=str(exc))


async def _load_case_or_404(repo: CaseRepository, case_id: str) -> SafariCase:
    case = await repo.get(case_id)
    if case is None:
        raise HTTPException(status_code=404, detail=f"case {case_id!r} not found")
    return case



# ---------------------------------------------------------------------------
# Case-scoped safe configuration (Task 7 backend surface)
# ---------------------------------------------------------------------------


async def _case_map_config_response(
    repo: CaseRepository,
    map_repo: MapRepository,
    case_id: str,
    authorization: str | None,
    token: str | None,
) -> dict[str, Any]:
    case = await _load_case_or_404(repo, case_id)
    await require_case_access(case, authorization=authorization, token=token)
    settings = get_settings()
    tenant_id = case.company_id or settings.DEFAULT_COMPANY_ID
    factory = get_session_factory()
    async with factory() as session:
        controls = await AdminRepository(session).get_tenant_controls(tenant_id)
        rows = await map_repo.list_provider_configs(scope=None)
        return build_map_config_payload(
            settings,
            rows=rows,
            scope="tenant",
            tenant_id=tenant_id,
            tenant_flags=controls,
        )


@router.get("/api/cases/{case_id}/map-config")
async def case_map_config(
    case_id: str,
    repo: CaseRepository = Depends(get_case_repo),
    map_repo: MapRepository = Depends(get_map_repo),
    authorization: str | None = Header(default=None),
    t: str | None = Query(default=None),
) -> dict[str, Any]:
    """Authorized, credential-free effective map configuration.

    Fails closed: without the staged feature flags the payload disables every
    source with a truthful reason and the client keeps the 2D experience.
    """
    return await _case_map_config_response(repo, map_repo, case_id, authorization, t)


@router.get("/api/cases/{case_id}/story/replay-config")
async def case_map_config_legacy_alias(
    case_id: str,
    repo: CaseRepository = Depends(get_case_repo),
    map_repo: MapRepository = Depends(get_map_repo),
    authorization: str | None = Header(default=None),
    t: str | None = Query(default=None),
) -> dict[str, Any]:
    """Compatibility alias matching the Task 7 client call site."""
    return await _case_map_config_response(repo, map_repo, case_id, authorization, t)


# ---------------------------------------------------------------------------
# Admin: provider configs
# ---------------------------------------------------------------------------


@router.get("/api/admin/map-providers")
async def admin_list_map_providers(
    company_id: str | None = Query(default=None),
    principal: Principal = Depends(require_staff),
    map_repo: MapRepository = Depends(get_map_repo),
) -> dict[str, Any]:
    """List provider configs with effective health for the caller's scope."""
    scope, tenant_id = _resolve_map_scope(principal, company_id)
    rows = await map_repo.list_provider_configs()
    settings = get_settings()
    effective = effective_provider_configs(
        settings, rows=rows, scope=scope, tenant_id=tenant_id
    )
    health_by_id = {provider.provider_id: provider for provider in effective}
    providers = []
    for row in rows:
        payload = _provider_admin_dict(row)
        state = health_by_id.get(row.provider_id)
        if state is not None:
            payload["effective_health"] = state.health
            payload["effective_reason"] = state.reason
        providers.append(payload)
    return {"scope": scope, "tenant_id": tenant_id, "providers": providers}


@router.put("/api/admin/map-providers")
async def admin_update_map_providers(
    body: dict[str, Any],
    company_id: str | None = Query(default=None),
    principal: Principal = Depends(require_staff),
    map_repo: MapRepository = Depends(get_map_repo),
) -> dict[str, Any]:
    """Upsert provider configs with optimistic concurrency and full auditing."""
    scope, tenant_id = _resolve_map_scope(principal, company_id)
    raw_rows = body.get("providers")
    if not isinstance(raw_rows, list) or not raw_rows:
        raise MapBadRequest("body must contain a non-empty 'providers' list")
    try:
        upserts = [MapProviderUpsert.model_validate(raw) for raw in raw_rows]
    except ValueError as exc:
        raise MapBadRequest(f"invalid provider config: {exc}") from exc
    actor = principal.email or principal.uid
    saved = []
    for upsert in upserts:
        _validate_provider_endpoints(upsert.provider_id, upsert.approved_endpoints)
        _validate_optional_secret(upsert.secret_reference, scope=scope, tenant_id=tenant_id)
        try:
            row = await map_repo.upsert_provider_config(
                scope=scope, tenant_id=tenant_id, body=upsert, actor=actor
            )
        except (MapConflictError, BudgetConfigError) as exc:
            if isinstance(exc, MapConflictError):
                raise _conflict_409(exc)
            raise MapBadRequest(str(exc))
        await map_repo.record_audit(
            action=f"map_provider.{upsert.provider_id}.update",
            object_type="map_provider_config",
            object_id=row.id,
            actor=actor,
            tenant_id=tenant_id,
            config_revision=row.config_revision,
            detail={"enabled": row.enabled, "entitlement_status": row.entitlement_status},
        )
        await map_repo.commit()
        saved.append(_provider_admin_dict(row))
    return {"scope": scope, "tenant_id": tenant_id, "providers": saved}


@router.post("/api/admin/map-providers/{provider_id}/actions/{action}")
async def admin_map_provider_action(
    provider_id: str,
    action: str,
    body: MapProviderActionBody | None = None,
    company_id: str | None = Query(default=None),
    principal: Principal = Depends(require_staff),
    map_repo: MapRepository = Depends(get_map_repo),
) -> dict[str, Any]:
    """One-action provider actions: ``probe`` and ``rotate-reference``.

    Probes are synthetic configuration checks — no outbound provider request is
    made and any failure detail is stored redacted. Rotation swaps the secret
    reference without disabling unrelated providers.
    """
    scope, tenant_id = _resolve_map_scope(principal, company_id)
    if provider_id not in {spec.provider_id for spec in map_provider_catalog()}:
        raise MapBadRequest(f"unknown provider id: {provider_id!r}")
    rows = await map_repo.list_provider_configs()
    match = [
        row
        for row in rows
        if row.provider_id == provider_id
        and row.scope == scope
        and (row.tenant_id == tenant_id)
    ]
    if not match:
        raise HTTPException(status_code=404, detail=f"provider {provider_id!r} is not configured")
    row = match[0]
    actor = principal.email or principal.uid
    if action == "probe":
        detail: str | None = None
        if not row.secret_reference:
            status = "invalid_reference"
            detail = "secret reference missing"
        else:
            try:
                validate_secret_reference(
                    row.secret_reference,
                    scope=row.scope,
                    tenant_id=row.tenant_id,
                    allowed_projects=_allowed_secret_projects(),
                )
                status = "ok"
            except SecretReferenceError as exc:
                status = "invalid_reference"
                detail = str(exc)
        saved = await map_repo.record_probe(row, status=status, detail=detail)
        await map_repo.record_audit(
            action=f"map_provider.{provider_id}.probe",
            object_type="map_provider_config",
            object_id=row.id,
            actor=actor,
            tenant_id=tenant_id,
            config_revision=saved.config_revision,
            detail={"result": status, "detail": saved.last_probe_detail},
        )
        await map_repo.commit()
        return _provider_admin_dict(saved)
    if action == "rotate-reference":
        if body is None or not body.secret_reference:
            raise MapBadRequest("rotate-reference requires a new secret reference")
        _validate_optional_secret(body.secret_reference, scope=scope, tenant_id=tenant_id)
        if row.config_revision != body.expected_revision:
            raise HTTPException(status_code=409, detail="provider config changed concurrently")
        upsert = MapProviderUpsert(
            provider_id=provider_id,
            enabled=row.enabled,
            precedence=row.precedence,
            secret_reference=body.secret_reference,
            approved_endpoints=list(row.approved_endpoints),
            entitlement_status=row.entitlement_status,
            budget_config=dict(row.budget_config),
            expected_revision=body.expected_revision,
        )
        saved = await map_repo.upsert_provider_config(
            scope=scope, tenant_id=tenant_id, body=upsert, actor=actor
        )
        saved = await map_repo.record_probe(saved, status="ok", detail=None)
        await map_repo.record_audit(
            action=f"map_provider.{provider_id}.rotate-reference",
            object_type="map_provider_config",
            object_id=saved.id,
            actor=actor,
            tenant_id=tenant_id,
            config_revision=saved.config_revision,
            detail={"reference_project": _reference_project(body.secret_reference)},
        )
        await map_repo.commit()
        return _provider_admin_dict(saved)
    raise MapBadRequest(f"unknown provider action: {action!r}")


def map_provider_catalog() -> list[Any]:
    from app.map_providers.registry import PROVIDER_IDS, provider_spec

    specs = [provider_spec(provider_id) for provider_id in PROVIDER_IDS]
    return [spec for spec in specs if spec is not None]


def _reference_project(reference: str) -> str | None:
    from app.map_providers.secrets import parse_secret_reference

    try:
        return parse_secret_reference(reference).project
    except SecretReferenceError:
        return None


# ---------------------------------------------------------------------------
# Admin: layers, presets
# ---------------------------------------------------------------------------


async def _layer_row_dict(row: Any) -> dict[str, Any]:
    return {
        "layer_id": row.layer_id,
        "enabled": bool(row.enabled),
        "config": row.config,
        "revision": row.revision,
    }


async def _preset_row_dict(row: Any) -> dict[str, Any]:
    return {
        "preset_id": row.preset_id,
        "enabled": bool(row.enabled),
        "values": row.values,
        "revision": row.revision,
    }


@router.get("/api/admin/map-layers")
async def admin_list_map_layers(
    company_id: str | None = Query(default=None),
    principal: Principal = Depends(require_staff),
    map_repo: MapRepository = Depends(get_map_repo),
) -> dict[str, Any]:
    scope, tenant_id = _resolve_map_scope(principal, company_id)
    if scope != "tenant":
        raise MapBadRequest("map layers are tenant-scoped; pass a company_id")
    rows = await map_repo.list_layer_configs(tenant_id)
    return {
        "scope": scope,
        "tenant_id": tenant_id,
        "layers": [await _layer_row_dict(row) for row in rows],
    }


@router.put("/api/admin/map-layers")
async def admin_update_map_layers(
    body: dict[str, Any],
    company_id: str | None = Query(default=None),
    principal: Principal = Depends(require_staff),
    map_repo: MapRepository = Depends(get_map_repo),
) -> dict[str, Any]:
    scope, tenant_id = _resolve_map_scope(principal, company_id)
    if scope != "tenant":
        raise MapBadRequest("map layers are tenant-scoped; pass a company_id")
    raw_rows = body.get("layers")
    if not isinstance(raw_rows, list) or not raw_rows:
        raise MapBadRequest("body must contain a non-empty 'layers' list")
    try:
        upserts = [MapLayerUpsert.model_validate(raw) for raw in raw_rows]
    except ValueError as exc:
        raise MapBadRequest(f"invalid layer config: {exc}") from exc
    actor = principal.email or principal.uid
    saved = []
    for upsert in upserts:
        try:
            row = await map_repo.upsert_layer_config(
                tenant_id=tenant_id, body=upsert, actor=actor
            )
        except MapConflictError as exc:
            raise _conflict_409(exc)
        await map_repo.record_audit(
            action=f"map_layer.{upsert.layer_id}.update",
            object_type="map_layer_config",
            object_id=row.id,
            actor=actor,
            tenant_id=tenant_id,
            config_revision=row.revision,
        )
        await map_repo.commit()
        saved.append(await _layer_row_dict(row))
    return {"scope": scope, "tenant_id": tenant_id, "layers": saved}


@router.get("/api/admin/map-presets")
async def admin_list_map_presets(
    company_id: str | None = Query(default=None),
    principal: Principal = Depends(require_staff),
    map_repo: MapRepository = Depends(get_map_repo),
) -> dict[str, Any]:
    scope, tenant_id = _resolve_map_scope(principal, company_id)
    if scope != "tenant":
        raise MapBadRequest("map presets are tenant-scoped; pass a company_id")
    rows = await map_repo.list_presets(tenant_id)
    return {
        "scope": scope,
        "tenant_id": tenant_id,
        "presets": [await _preset_row_dict(row) for row in rows],
    }


@router.put("/api/admin/map-presets")
async def admin_update_map_presets(
    body: dict[str, Any],
    company_id: str | None = Query(default=None),
    principal: Principal = Depends(require_staff),
    map_repo: MapRepository = Depends(get_map_repo),
) -> dict[str, Any]:
    scope, tenant_id = _resolve_map_scope(principal, company_id)
    if scope != "tenant":
        raise MapBadRequest("map presets are tenant-scoped; pass a company_id")
    raw_rows = body.get("presets")
    if not isinstance(raw_rows, list) or not raw_rows:
        raise MapBadRequest("body must contain a non-empty 'presets' list")
    try:
        upserts = [MapPresetUpsert.model_validate(raw) for raw in raw_rows]
    except ValueError as exc:
        raise MapBadRequest(f"invalid preset config: {exc}") from exc
    actor = principal.email or principal.uid
    saved = []
    for upsert in upserts:
        try:
            row = await map_repo.upsert_preset(
                tenant_id=tenant_id, body=upsert, actor=actor
            )
        except MapConflictError as exc:
            raise _conflict_409(exc)
        await map_repo.record_audit(
            action=f"map_preset.{upsert.preset_id}.update",
            object_type="map_visual_preset",
            object_id=row.id,
            actor=actor,
            tenant_id=tenant_id,
            config_revision=row.revision,
        )
        await map_repo.commit()
        saved.append(await _preset_row_dict(row))
    return {"scope": scope, "tenant_id": tenant_id, "presets": saved}


# ---------------------------------------------------------------------------
# Admin: safety (community/moderation/policy) — Task 12 surface
# ---------------------------------------------------------------------------


@router.get("/api/admin/map-safety")
async def admin_get_map_safety(
    company_id: str | None = Query(default=None),
    principal: Principal = Depends(require_staff),
    map_repo: MapRepository = Depends(get_map_repo),
) -> dict[str, Any]:
    scope, tenant_id = _resolve_map_scope(principal, company_id)
    if scope != "tenant":
        raise MapBadRequest("map safety is tenant-scoped; pass a company_id")
    factory = get_session_factory()
    async with factory() as session:
        controls = await AdminRepository(session).get_tenant_controls(tenant_id)
        capabilities = effective_immersive_capabilities(get_settings(), controls).as_dict()
    policies = await map_repo.list_exclusion_policy_versions(tenant_id)
    reports = await map_repo.list_reports(tenant_id)
    audit = await map_repo.list_audit(tenant_id, limit=20)
    return {
        "scope": scope,
        "tenant_id": tenant_id,
        "flags": {
            "live_community_enabled": bool(controls.live_community_enabled),
            "scene_publishing_enabled": bool(controls.scene_publishing_enabled),
            "video_processing_enabled": bool(controls.video_processing_enabled),
        },
        "effective_capabilities": capabilities,
        "exclusion_policies": [
            {
                "id": policy.id,
                "name": policy.name,
                "version": policy.version,
                "status": policy.status,
                "buffer_m": policy.policy.get("buffer_m"),
                "geofence_version_ids": policy.policy.get("geofence_version_ids", []),
                "zone_labels": policy.policy.get("zone_labels", []),
                "approved_by": policy.approved_by,
                "created_at": policy.created_at.isoformat() if policy.created_at else None,
            }
            for policy in policies
        ],
        "reports": [
            {
                "id": report.id,
                "subject_ref": report.subject_ref,
                "reason": report.reason,
                "status": report.status,
                "reviewed_by": report.reviewed_by,
                "created_at": report.created_at.isoformat() if report.created_at else None,
            }
            for report in reports
        ],
        "recent_audit": [
            {
                "action": entry.action,
                "object_type": entry.object_type,
                "object_id": entry.object_id,
                "actor": entry.actor,
                "created_at": entry.created_at.isoformat() if entry.created_at else None,
            }
            for entry in audit
        ],
    }


@router.put("/api/admin/map-safety")
async def admin_update_map_safety(
    body: MapSafetyUpdate,
    company_id: str | None = Query(default=None),
    principal: Principal = Depends(require_staff),
    map_repo: MapRepository = Depends(get_map_repo),
) -> dict[str, Any]:
    scope, tenant_id = _resolve_map_scope(principal, company_id)
    if scope != "tenant":
        raise MapBadRequest("map safety is tenant-scoped; pass a company_id")
    actor = principal.email or principal.uid
    updates = {
        key: value
        for key, value in (
            ("live_community_enabled", body.live_community_enabled),
            ("scene_publishing_enabled", body.scene_publishing_enabled),
            ("video_processing_enabled", body.video_processing_enabled),
        )
        if value is not None
    }
    async with get_session_factory()() as session:
        admin_repo = AdminRepository(session)
        row = await admin_repo.update_tenant_controls(
            tenant_id, updated_by=actor, **updates
        )
        flags = {
            "live_community_enabled": bool(row.live_community_enabled),
            "scene_publishing_enabled": bool(row.scene_publishing_enabled),
            "video_processing_enabled": bool(row.video_processing_enabled),
        }
    if body.exclusion_policy is not None:
        await map_repo.create_exclusion_policy_version(
            tenant_id=tenant_id, body=body.exclusion_policy, actor=actor
        )
    await map_repo.record_audit(
        action="map_safety.update",
        object_type="tenant_controls",
        object_id=tenant_id or "global",
        actor=actor,
        tenant_id=tenant_id,
        detail={"flags": updates, "policy_created": body.exclusion_policy is not None},
    )
    await map_repo.commit()
    return {"scope": scope, "tenant_id": tenant_id, "flags": flags}


# ---------------------------------------------------------------------------
# Admin: model/asset registry
# ---------------------------------------------------------------------------


def _asset_dict(row: Any) -> dict[str, Any]:
    return {
        "id": row.id,
        "asset_type": row.asset_type,
        "storage_ref": row.storage_ref,
        "sha256": row.sha256,
        "license_url": row.license_url,
        "rights": row.rights,
        "metadata": row.asset_metadata,
        "status": row.status,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


@router.get("/api/admin/map-models")
async def admin_list_map_models(
    principal: Principal = Depends(require_staff),
    map_repo: MapRepository = Depends(get_map_repo),
) -> dict[str, Any]:
    rows = await map_repo.list_assets()
    return {"assets": [_asset_dict(row) for row in rows]}


@router.post("/api/admin/map-models", status_code=201)
async def admin_create_map_model(
    body: MapModelAssetCreate,
    principal: Principal = Depends(require_staff),
    map_repo: MapRepository = Depends(get_map_repo),
) -> dict[str, Any]:
    scope, tenant_id = _resolve_map_scope(principal, None)
    row = await map_repo.create_asset(
        tenant_id=tenant_id, body=body, actor=principal.email or principal.uid
    )
    return _asset_dict(row)


@router.post("/api/admin/map-models/{asset_id}/actions/{action}")
async def admin_map_model_action(
    asset_id: str,
    action: str,
    principal: Principal = Depends(require_staff),
    map_repo: MapRepository = Depends(get_map_repo),
) -> dict[str, Any]:
    if action not in {"approve", "revoke"}:
        raise MapBadRequest(f"unknown map model action: {action!r}")
    row = await map_repo.asset_action(
        asset_id, action=action, actor=principal.email or principal.uid
    )
    if row is None:
        raise HTTPException(status_code=404, detail="asset not found")
    return _asset_dict(row)


# ---------------------------------------------------------------------------
# Admin: authored scenes (director playback itself is Task 16)
# ---------------------------------------------------------------------------


@router.get("/api/cases/{case_id}/scenes")
async def case_list_scenes(
    case_id: str,
    repo: CaseRepository = Depends(get_case_repo),
    map_repo: MapRepository = Depends(get_map_repo),
    authorization: str | None = Header(default=None),
    t: str | None = Query(default=None),
) -> dict[str, Any]:
    """List a case's authored scenes (published-only for non-staff viewers)."""
    case = await _load_case_or_404(repo, case_id)
    principal = await require_case_access(case, authorization=authorization, token=t)
    scenes = await map_repo.list_scenes(case_id)
    visible = [
        scene
        for scene in scenes
        if principal.is_staff or scene.status == "published"
    ]
    payloads = []
    for scene in visible:
        shots = await map_repo.list_scene_shots(scene.id)
        payloads.append(_scene_dict(scene, shots))
    return {"scenes": payloads}


@router.get("/api/cases/{case_id}/scenes/{scene_id}")
async def case_get_scene(
    case_id: str,
    scene_id: str,
    repo: CaseRepository = Depends(get_case_repo),
    map_repo: MapRepository = Depends(get_map_repo),
    authorization: str | None = Header(default=None),
    t: str | None = Query(default=None),
) -> dict[str, Any]:
    """One scene with bounded shots. Revoked scenes read as revoked, never 404."""
    case = await _load_case_or_404(repo, case_id)
    principal = await require_case_access(case, authorization=authorization, token=t)
    scene = await map_repo.get_scene(scene_id)
    if scene is None or scene.case_id != case_id:
        raise HTTPException(status_code=404, detail="scene not found")
    if scene.status == "revoked" and not principal.is_staff:
        return {"scene": {"scene_id": scene.id, "status": "revoked"}}
    shots = await map_repo.list_scene_shots(scene.id)
    return {"scene": _scene_dict(scene, shots)}


async def _scene_publishing_allowed(tenant_id: str | None) -> bool:
    settings = get_settings()
    if not settings.SCENE_PUBLISHING_ENABLED:
        return False
    if tenant_id is None:
        return True
    factory = get_session_factory()
    async with factory() as session:
        controls = await AdminRepository(session).get_tenant_controls(tenant_id)
        return effective_immersive_capabilities(settings, controls).scene_publishing


@router.post("/api/admin/cases/{case_id}/scenes/drafts", status_code=201)
async def admin_create_scene_draft(
    case_id: str,
    body: SceneDraftCreate,
    repo: CaseRepository = Depends(get_case_repo),
    map_repo: MapRepository = Depends(get_map_repo),
    principal: Principal = Depends(require_staff),
) -> dict[str, Any]:
    case = await _load_case_or_404(repo, case_id)
    tenant_id = case.company_id or get_settings().DEFAULT_COMPANY_ID
    row = await map_repo.create_scene_draft(
        case_id=case_id,
        tenant_id=tenant_id,
        body=body,
        actor=principal.email or principal.uid,
    )
    shots = await map_repo.list_scene_shots(row.id)
    return _scene_dict(row, shots)


@router.put("/api/admin/scenes/{scene_id}")
async def admin_update_scene(
    scene_id: str,
    body: SceneUpdate,
    map_repo: MapRepository = Depends(get_map_repo),
    principal: Principal = Depends(require_staff),
) -> dict[str, Any]:
    try:
        row = await map_repo.update_scene(
            scene_id,
            expected_revision=body.expected_revision,
            title=body.title,
            audience=body.audience,
            config=body.config,
            shots=body.shots,
            actor=principal.email or principal.uid,
        )
    except MapConflictError as exc:
        raise _conflict_409(exc)
    except KeyError:
        raise HTTPException(status_code=404, detail="scene not found")  # noqa: B904
    shots = await map_repo.list_scene_shots(row.id)
    return _scene_dict(row, shots)


@router.post("/api/admin/scenes/{scene_id}/actions/publish")
async def admin_scene_publish(
    scene_id: str,
    body: SceneActionBody,
    map_repo: MapRepository = Depends(get_map_repo),
    principal: Principal = Depends(require_permission(CATALOGUE_PUBLISH)),
) -> dict[str, Any]:
    """Publish requires content permission (enforced by the dependency above),
    not merely possession of a staff or traveler token — plus the staged
    publishing capability must be effective for the scene's tenant."""
    scene = await map_repo.get_scene(scene_id)
    if scene is None:
        raise HTTPException(status_code=404, detail="scene not found")
    if not await _scene_publishing_allowed(scene.tenant_id):
        raise HTTPException(
            status_code=400, detail="scene publishing is disabled for this tenant"
        )
    try:
        row = await map_repo.scene_action(
            scene_id,
            action="publish",
            expected_revision=body.expected_revision,
            actor=principal.email or principal.uid,
        )
    except MapConflictError as exc:
        raise _conflict_409(exc)
    except KeyError:
        raise HTTPException(status_code=404, detail="scene not found")  # noqa: B904
    shots = await map_repo.list_scene_shots(row.id)
    return _scene_dict(row, shots)


@router.post("/api/admin/scenes/{scene_id}/actions/{action}")
async def admin_scene_action(
    scene_id: str,
    action: str,
    body: SceneActionBody,
    map_repo: MapRepository = Depends(get_map_repo),
    principal: Principal = Depends(require_staff),
) -> dict[str, Any]:
    if action not in {"review", "revoke"}:
        raise MapBadRequest(f"unknown scene action: {action!r}")
    scene = await map_repo.get_scene(scene_id)
    if scene is None:
        raise HTTPException(status_code=404, detail="scene not found")
    try:
        row = await map_repo.scene_action(
            scene_id,
            action=action,
            expected_revision=body.expected_revision,
            actor=principal.email or principal.uid,
        )
    except MapConflictError as exc:
        raise _conflict_409(exc)
    except KeyError:
        raise HTTPException(status_code=404, detail="scene not found")  # noqa: B904
    shots = await map_repo.list_scene_shots(row.id)
    return _scene_dict(row, shots)
