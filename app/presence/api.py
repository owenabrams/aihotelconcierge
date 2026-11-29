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
"""HTTP + WebSocket surface for live community presence (Task 15).

Every client response is pseudonymized and coordinate-free. Coordinates enter
only via the request body / WebSocket frames and are validated before any store
write; they are never echoed back, logged, or placed in URLs.
"""

from __future__ import annotations

from typing import Any, AsyncIterator

from fastapi import (
    APIRouter,
    Depends,
    Header,
    HTTPException,
    Query,
    WebSocket,
    WebSocketDisconnect,
)
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import Principal, require_case_access, require_staff
from app.community_moderation import REPORT_REASONS, redact_report_context
from app.db import CaseRepository, get_session_factory
from app.map_repository import MapRepository
from app.presence.schema import (
    PresenceBlockRequest,
    PresenceEligibilityUpdate,
    PresenceExclusionZoneCreate,
    PresenceHeartbeat,
    PresenceKillSwitch,
    PresenceOptInRequest,
    PresenceReportRequest,
)
from app.presence.service import PresenceService
from app.settings import Settings, get_settings

router = APIRouter()


# ---------------------------------------------------------------------------
# Dependencies / shared helpers
# ---------------------------------------------------------------------------


async def get_presence_session() -> AsyncIterator[AsyncSession]:
    """Yield a fresh per-request DB session for presence routes."""
    factory = get_session_factory()
    async with factory() as session:
        yield session


async def _load_case_or_404(session: AsyncSession, case_id: str):
    case = await CaseRepository(session).get(case_id)
    if case is None:
        raise HTTPException(status_code=404, detail=f"case {case_id!r} not found")
    return case


async def _client_principal(case, authorization: str | None, token: str | None) -> Principal:
    """Resolve an individual (non-staff) participant principal for presence."""
    principal = await require_case_access(case, authorization=authorization, token=token)
    if principal.is_staff:
        raise HTTPException(
            status_code=403, detail="staff accounts cannot participate in community presence"
        )
    if not principal.email:
        raise HTTPException(
            status_code=403,
            detail="a verified individual account is required for exact presence",
        )
    return principal


def _require_enabled(service: PresenceService, *, case, enabled: bool) -> str:
    tenant_id = service.community_scope(case)[0]
    if not enabled:
        raise HTTPException(
            status_code=403,
            detail="live community presence is disabled for this tenant",
        )
    return tenant_id


def _resolve_tenant(principal: Principal, company_id: str | None) -> str:
    """Resolve a tenant id for admin-scoped presence controls."""
    settings = get_settings()
    if not company_id:
        if principal.company_id in (None, "*"):
            return settings.DEFAULT_COMPANY_ID
        return principal.company_id
    if principal.company_id == "*":
        return company_id
    if principal.company_id != company_id:
        raise HTTPException(status_code=403, detail="staff not authorized for this company")
    return company_id


# ---------------------------------------------------------------------------
# Client participation
# ---------------------------------------------------------------------------


@router.get("/api/cases/{case_id}/presence/status")
async def presence_status(
    case_id: str,
    t: str | None = Query(default=None),
    authorization: str | None = Header(default=None),
    session: AsyncSession = Depends(get_presence_session),
) -> dict[str, Any]:
    case = await _load_case_or_404(session, case_id)
    principal = await require_case_access(case, authorization=authorization, token=t)
    service = PresenceService(session, settings=get_settings())
    tenant_live = await service.tenant_live_enabled(service.community_scope(case)[0])
    return await service.status(case=case, principal=principal, tenant_live_enabled=tenant_live)


@router.post("/api/cases/{case_id}/presence/opt-in")
async def presence_opt_in(
    case_id: str,
    body: PresenceOptInRequest,
    t: str | None = Query(default=None),
    authorization: str | None = Header(default=None),
    session: AsyncSession = Depends(get_presence_session),
) -> dict[str, Any]:
    case = await _load_case_or_404(session, case_id)
    principal = await _client_principal(case, authorization, t)
    service = PresenceService(session, settings=get_settings())
    _require_enabled(service, case=case, enabled=await service.is_enabled(
        service.community_scope(case)[0]
    ))
    membership = await service.opt_in(
        case=case,
        principal=principal,
        window_start=body.window_start,
        window_end=body.window_end,
    )
    return {
        "member_id": membership.id,
        "pseudonym": membership.pseudonym,
        "consent_epoch": membership.consent_epoch,
        "status": membership.status,
        "window_start": membership.window_start,
        "window_end": membership.window_end,
    }


@router.post("/api/cases/{case_id}/presence/revoke")
async def presence_revoke(
    case_id: str,
    t: str | None = Query(default=None),
    authorization: str | None = Header(default=None),
    session: AsyncSession = Depends(get_presence_session),
) -> dict[str, Any]:
    case = await _load_case_or_404(session, case_id)
    principal = await _client_principal(case, authorization, t)
    service = PresenceService(session, settings=get_settings())
    membership = await service.revoke(case=case, principal=principal)
    return {
        "member_id": membership.id,
        "consent_epoch": membership.consent_epoch,
        "status": membership.status,
    }


@router.post("/api/cases/{case_id}/presence/emergency-hide")
async def presence_emergency_hide(
    case_id: str,
    t: str | None = Query(default=None),
    authorization: str | None = Header(default=None),
    session: AsyncSession = Depends(get_presence_session),
) -> dict[str, Any]:
    case = await _load_case_or_404(session, case_id)
    principal = await _client_principal(case, authorization, t)
    service = PresenceService(session, settings=get_settings())
    membership = await service.set_hidden(case=case, principal=principal, hidden=True)
    return {"member_id": membership.id, "hidden": membership.emergency_hidden}


@router.post("/api/cases/{case_id}/presence/reveal")
async def presence_reveal(
    case_id: str,
    t: str | None = Query(default=None),
    authorization: str | None = Header(default=None),
    session: AsyncSession = Depends(get_presence_session),
) -> dict[str, Any]:
    case = await _load_case_or_404(session, case_id)
    principal = await _client_principal(case, authorization, t)
    service = PresenceService(session, settings=get_settings())
    membership = await service.set_hidden(case=case, principal=principal, hidden=False)
    return {"member_id": membership.id, "hidden": membership.emergency_hidden}


@router.post("/api/cases/{case_id}/presence/location")
async def presence_location(
    case_id: str,
    body: PresenceHeartbeat,
    t: str | None = Query(default=None),
    authorization: str | None = Header(default=None),
    session: AsyncSession = Depends(get_presence_session),
) -> dict[str, Any]:
    case = await _load_case_or_404(session, case_id)
    principal = await _client_principal(case, authorization, t)
    service = PresenceService(session, settings=get_settings())
    _require_enabled(service, case=case, enabled=await service.is_enabled(
        service.community_scope(case)[0]
    ))
    outcome = await service.heartbeat(case=case, principal=principal, lat=body.lat, lng=body.lng)
    if not outcome.allowed:
        raise HTTPException(status_code=403, detail={"reasons": list(outcome.reasons)})
    return {"contacts": [c.model_dump(mode="json") for c in outcome.contacts]}


@router.get("/api/cases/{case_id}/presence/nearby")
async def presence_nearby(
    case_id: str,
    t: str | None = Query(default=None),
    authorization: str | None = Header(default=None),
    session: AsyncSession = Depends(get_presence_session),
) -> dict[str, Any]:
    case = await _load_case_or_404(session, case_id)
    principal = await _client_principal(case, authorization, t)
    service = PresenceService(session, settings=get_settings())
    contacts = await service.nearby(case=case, principal=principal)
    return {"contacts": [c.model_dump(mode="json") for c in contacts]}


@router.post("/api/cases/{case_id}/presence/block")
async def presence_block(
    case_id: str,
    body: PresenceBlockRequest,
    t: str | None = Query(default=None),
    authorization: str | None = Header(default=None),
    session: AsyncSession = Depends(get_presence_session),
) -> dict[str, Any]:
    case = await _load_case_or_404(session, case_id)
    principal = await _client_principal(case, authorization, t)
    service = PresenceService(session, settings=get_settings())
    membership, tenant_id, _op, _res, _key = await service.resolve_membership(
        case=case, principal=principal
    )
    if membership is None:
        raise HTTPException(status_code=404, detail="membership_unknown")
    from app.presence.repository import PresenceRepository

    repo = PresenceRepository(session)
    await repo.create_block(
        tenant_id=tenant_id,
        blocker_member_id=membership.id,
        blocked_member_id=body.other_member_id,
        reason=body.reason,
    )
    await session.commit()
    return {"blocked": True}


@router.post("/api/cases/{case_id}/presence/report")
async def presence_report(
    case_id: str,
    body: PresenceReportRequest,
    t: str | None = Query(default=None),
    authorization: str | None = Header(default=None),
    session: AsyncSession = Depends(get_presence_session),
) -> dict[str, Any]:
    if body.reason not in REPORT_REASONS:
        raise HTTPException(status_code=400, detail="unknown report reason")
    case = await _load_case_or_404(session, case_id)
    principal = await _client_principal(case, authorization, t)
    service = PresenceService(session, settings=get_settings())
    membership, tenant_id, _op, _res, _key = await service.resolve_membership(
        case=case, principal=principal
    )
    detail = redact_report_context(
        {"note": body.detail or "", "subject_member_id": body.subject_member_id}
    )
    report = await MapRepository(session).create_report(
        tenant_id=tenant_id,
        reporter_membership_id=membership.id if membership else None,
        subject_ref=body.subject_member_id,
        reason=body.reason,
        detail=str(detail.get("note", "")),
        actor=principal.email,
    )
    return {"report_id": report.id, "status": report.status}


# ---------------------------------------------------------------------------
# WebSocket stream
# ---------------------------------------------------------------------------


@router.websocket("/api/cases/{case_id}/presence/stream")
async def presence_stream(
    websocket: WebSocket,
    case_id: str,
    t: str | None = Query(default=None),
    access_token: str | None = Query(default=None),
) -> None:
    await websocket.accept()
    factory = get_session_factory()
    async with factory() as session:
        settings: Settings = get_settings()
        case = await CaseRepository(session).get(case_id)
        if case is None:
            await websocket.send_json({"type": "error", "code": 4404, "reason": "case_not_found"})
            await websocket.close(code=4404)
            return
        authorization = f"Bearer {access_token}" if access_token else None
        try:
            principal = await require_case_access(case, authorization=authorization, token=t)
        except HTTPException as exc:
            await websocket.send_json({"type": "denied", "reasons": [str(exc.detail)]})
            await websocket.close(code=4403)
            return

        service = PresenceService(session, settings=settings)
        tenant_id = service.community_scope(case)[0]
        if not await service.is_enabled(tenant_id):
            await websocket.send_json(
                {"type": "suppressed", "reason": "presence_disabled"}
            )
            await websocket.close(code=4403)
            return

        membership, _t, _o, _r, key = await service.resolve_membership(
            case=case, principal=principal
        )
        if membership is None:
            await websocket.send_json(
                {"type": "suppressed", "reason": "membership_unknown"}
            )
            await websocket.close(code=4404)
            return

        # Mint a stream ticket from this session's consent state: any consent
        # change (revoke/re-grant) after this point invalidates it.
        ticket_epoch = membership.consent_epoch
        ticket_window = (membership.window_start, membership.window_end)
        await websocket.send_json(
            {"type": "ready", "pseudonym": membership.pseudonym}
        )

        try:
            while True:
                message = await websocket.receive_json()
                if message.get("type") != "heartbeat":
                    continue
                lat = message.get("lat")
                lng = message.get("lng")
                try:
                    outcome = await service.heartbeat(
                        case=case,
                        principal=principal,
                        lat=float(lat),
                        lng=float(lng),
                        ticket_epoch=ticket_epoch,
                        ticket_window=ticket_window,
                    )
                except (TypeError, ValueError):
                    await websocket.send_json({"type": "error", "reason": "invalid_coordinates"})
                    continue
                if not outcome.allowed:
                    await websocket.send_json(
                        {"type": "denied", "reasons": list(outcome.reasons)}
                    )
                    await session.commit()
                    await websocket.close(code=4403)
                    return
                await websocket.send_json(
                    {
                        "type": "contacts",
                        "contacts": [c.model_dump(mode="json") for c in outcome.contacts],
                    }
                )
                await session.commit()
        except WebSocketDisconnect:
            return


# ---------------------------------------------------------------------------
# Admin controls
# ---------------------------------------------------------------------------


@router.get("/api/admin/presence/config")
async def admin_presence_config(
    company_id: str | None = Query(default=None),
    principal: Principal = Depends(require_staff),
    session: AsyncSession = Depends(get_presence_session),
) -> dict[str, Any]:
    tenant_id = _resolve_tenant(principal, company_id)
    service = PresenceService(session, settings=get_settings())
    return {
        "tenant_id": tenant_id,
        "presence_enabled": bool(get_settings().PRESENCE_ENABLED),
        "live_community_enabled": bool(get_settings().LIVE_COMMUNITY_ENABLED),
        "tenant_live_community_enabled": await service.tenant_live_enabled(tenant_id),
        "ttl_seconds": get_settings().PRESENCE_TTL_SECONDS,
        "radius_meters": get_settings().PRESENCE_RADIUS_METERS,
        "max_contacts": get_settings().PRESENCE_MAX_CONTACTS,
        "rate_limit_per_minute": get_settings().PRESENCE_RATE_LIMIT_PER_MINUTE,
    }


@router.post("/api/admin/presence/kill-switch")
async def admin_presence_kill_switch(
    body: PresenceKillSwitch,
    company_id: str | None = Query(default=None),
    principal: Principal = Depends(require_staff),
    session: AsyncSession = Depends(get_presence_session),
) -> dict[str, Any]:
    from app.admin_repo import AdminRepository

    tenant_id = _resolve_tenant(principal, company_id)
    admin_repo = AdminRepository(session)
    await admin_repo.update_tenant_controls(
        tenant_id, live_community_enabled=body.live_community_enabled
    )
    return {"tenant_id": tenant_id, "live_community_enabled": body.live_community_enabled}


@router.get("/api/admin/presence/exclusion-zones")
async def admin_exclusion_zones(
    company_id: str | None = Query(default=None),
    principal: Principal = Depends(require_staff),
    session: AsyncSession = Depends(get_presence_session),
) -> dict[str, Any]:
    from app.presence.repository import PresenceRepository

    tenant_id = _resolve_tenant(principal, company_id)
    zones = await PresenceRepository(session).list_active_exclusion_zones(tenant_id)
    return {
        "zones": [
            {
                "id": z.id,
                "tenant_id": z.tenant_id,
                "label": z.label,
                "category": z.category,
                "lat": z.lat,
                "lng": z.lng,
                "radius_m": z.radius_m,
            }
            for z in zones
        ]
    }


@router.post("/api/admin/presence/exclusion-zones")
async def admin_create_exclusion_zone(
    body: PresenceExclusionZoneCreate,
    company_id: str | None = Query(default=None),
    principal: Principal = Depends(require_staff),
    session: AsyncSession = Depends(get_presence_session),
) -> dict[str, Any]:
    from app.presence.repository import PresenceRepository

    tenant_id = _resolve_tenant(principal, company_id)
    zone = await PresenceRepository(session).create_exclusion_zone(
        tenant_id=body.tenant_id if body.tenant_id else tenant_id,
        label=body.label,
        category=body.category,
        lat=body.lat,
        lng=body.lng,
        radius_m=body.radius_m,
        active=body.active,
    )
    await session.commit()
    return {
        "id": zone.id,
        "tenant_id": zone.tenant_id,
        "label": zone.label,
        "category": zone.category,
    }


@router.post("/api/admin/presence/members/{member_id}/eligibility")
async def admin_member_eligibility(
    member_id: str,
    body: PresenceEligibilityUpdate,
    principal: Principal = Depends(require_staff),
    session: AsyncSession = Depends(get_presence_session),
) -> dict[str, Any]:
    from app.presence.repository import PresenceRepository

    repo = PresenceRepository(session)
    membership = await repo.get_membership(member_id)
    if membership is None:
        raise HTTPException(status_code=404, detail="membership_unknown")
    if (
        principal.company_id != "*"
        and principal.company_id
        and principal.company_id != membership.tenant_id
    ):
        raise HTTPException(status_code=403, detail="staff not authorized for this company")
    membership = await repo.set_eligibility(
        member_id,
        adult_status=body.adult_status,
        booking_active=body.booking_active,
        suspended_until=body.suspended_until,
    )
    await repo.record_audit(
        action="presence_eligibility_update",
        object_type="presence_membership",
        object_id=member_id,
        actor=principal.email or principal.uid,
        tenant_id=membership.tenant_id,
        detail={
            "adult_status": membership.adult_status,
            "booking_active": membership.booking_active,
        },
    )
    await session.commit()
    return {
        "member_id": member_id,
        "adult_status": membership.adult_status,
        "booking_active": membership.booking_active,
    }


@router.post("/api/admin/presence/members/{member_id}/hide")
async def admin_member_hide(
    member_id: str,
    principal: Principal = Depends(require_staff),
    session: AsyncSession = Depends(get_presence_session),
):
    return await _admin_set_hidden(member_id, True, principal, session)


@router.post("/api/admin/presence/members/{member_id}/reveal")
async def admin_member_reveal(
    member_id: str,
    principal: Principal = Depends(require_staff),
    session: AsyncSession = Depends(get_presence_session),
):
    return await _admin_set_hidden(member_id, False, principal, session)


async def _admin_set_hidden(
    member_id: str, hidden: bool, principal: Principal, session: AsyncSession
):
    from app.presence.repository import PresenceRepository

    repo = PresenceRepository(session)
    membership = await repo.get_membership(member_id)
    if membership is None:
        raise HTTPException(status_code=404, detail="membership_unknown")
    membership = await repo.set_emergency_hidden(member_id, hidden)
    await repo.record_audit(
        action="presence_admin_hide" if hidden else "presence_admin_reveal",
        object_type="presence_membership",
        object_id=member_id,
        actor=principal.email or principal.uid,
        tenant_id=membership.tenant_id,
    )
    await session.commit()
    return {"member_id": member_id, "hidden": membership.emergency_hidden}


@router.get("/api/admin/presence/audit")
async def admin_presence_audit(
    company_id: str | None = Query(default=None),
    principal: Principal = Depends(require_staff),
    session: AsyncSession = Depends(get_presence_session),
) -> dict[str, Any]:
    from app.presence.repository import PresenceRepository

    tenant_id = _resolve_tenant(principal, company_id)
    rows = await PresenceRepository(session).list_audit(tenant_id)
    return {
        "audit": [
            {
                "action": r.action,
                "object_type": r.object_type,
                "object_id": r.object_id,
                "actor": r.actor,
                "tenant_id": r.tenant_id,
                "detail": r.detail,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in rows
        ]
    }


@router.get("/api/admin/presence/reports")
async def admin_presence_reports(
    company_id: str | None = Query(default=None),
    principal: Principal = Depends(require_staff),
    session: AsyncSession = Depends(get_presence_session),
) -> dict[str, Any]:
    tenant_id = _resolve_tenant(principal, company_id)
    reports = await MapRepository(session).list_reports(tenant_id)
    return {
        "reports": [
            {
                "report_id": r.id,
                "subject_ref": r.subject_ref,
                "reason": r.reason,
                "status": r.status,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in reports
        ]
    }
