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
"""HTTP surface for the safari-story media pipeline (Task 17).

Routes are split into two halves by audience:

* Case routes (client portal / traveler): fail-closed upload admission, direct
  byte upload + idempotent finalize, status reads, and authorized streaming of
  source/derivative bytes. Every byte in or out is preceded by
  ``require_case_access``.
* Admin routes (staff): review pending media (approve/reject) reusing the
  ``community_moderation`` decision vocabulary; tenant-scoped like the rest of
  ``app/admin_repo``.

The pipeline never admits bytes unless the global kill and the tenant's story
gate are both open, and moderation never auto-approves. Exact coordinates do
not appear in any payload or log produced here (the media pipeline carries
``client_media_id``/``media_id`` identifiers only).
"""

from __future__ import annotations

from typing import Any, AsyncIterator

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.media import MediaStorage
from app.auth import Principal, require_case_access, require_staff
from app.community_moderation import ModerationActor
from app.db import CaseRepository, get_session_factory
from app.settings import get_settings
from app.story_media import (
    StoryMediaFinalizeRequest,
    StoryMediaUploadRequest,
    admit_story_media,
    enqueue_story_media_jobs,
    media_pipeline_capabilities,
    review_media,
    story_media_payload,
)
from app.story_media_processing import sha256_hex
from app.story_models import StoryMediaORM

router = APIRouter()


# ---------------------------------------------------------------------------
# Dependencies / helpers
# ---------------------------------------------------------------------------


def get_media_storage_dep(request: Request) -> MediaStorage:
    """Return the process-wide ``MediaStorage`` (mirrors ``fast_api_app``)."""
    return request.app.state.services.media_storage


async def get_story_media_session() -> AsyncIterator[AsyncSession]:
    """Yield a raw ``AsyncSession`` for the pipeline service functions."""
    factory = get_session_factory()
    async with factory() as session:
        yield session


async def get_case_repo() -> AsyncIterator[CaseRepository]:
    """Yield a fresh ``CaseRepository`` (same as ``map_admin_api``)."""
    factory = get_session_factory()
    async with factory() as session:
        yield CaseRepository(session)


async def _load_case_or_404(repo: CaseRepository, case_id: str):
    case = await repo.get(case_id)
    if case is None:
        raise HTTPException(status_code=404, detail=f"case {case_id!r} not found")
    return case


async def _load_media_by_client_id(
    session: AsyncSession, case_id: str, client_media_id: str
) -> StoryMediaORM:
    media = (
        await session.execute(
            select(StoryMediaORM).where(
                StoryMediaORM.case_id == case_id,
                StoryMediaORM.client_media_id == client_media_id,
            )
        )
    ).scalar_one_or_none()
    if media is None:
        raise HTTPException(status_code=404, detail="media asset not found")
    return media


class _NullTenantFlags:
    """Tenant flags that are all ``None`` — the legacy safe default."""

    story_experience_enabled: bool | None = None
    video_processing_enabled: bool | None = None


async def _tenant_for_case(session: AsyncSession, case) -> Any:
    """Return the tenant controls row for a case (or the null-safe default)."""
    from app.admin_repo import AdminRepository

    tenant_id = getattr(case, "company_id", None)
    if tenant_id is None:
        return _NullTenantFlags()
    repo = AdminRepository(session)
    return await repo.get_tenant_controls(tenant_id)


async def _media_capabilities(session: AsyncSession, case) -> Any:
    settings = get_settings()
    tenant = await _tenant_for_case(session, case)
    return media_pipeline_capabilities(settings, tenant)


def _variant_content_type(variant: str, media: StoryMediaORM) -> str:
    if variant == "poster":
        return "image/jpeg"
    if media.media_kind == "photo":
        return "image/webp"
    return "video/mp4"


def _ensure_pipeline_enabled(caps) -> None:
    if not caps.enabled:
        raise HTTPException(
            status_code=503, detail="media pipeline is not enabled for this tenant"
        )


def _scope_for_admin(principal: Principal, tenant_id: str | None) -> None:
    """Reject staff callers outside the media tenant (super-admin bypasses)."""
    if principal.company_id == "*":
        return
    if tenant_id is None or principal.company_id != tenant_id:
        raise HTTPException(status_code=403, detail="staff not authorized for this company")


# ---------------------------------------------------------------------------
# Client upload / status / streaming
# ---------------------------------------------------------------------------


@router.post("/api/cases/{case_id}/story-media/upload")
async def story_media_upload(
    case_id: str,
    body: StoryMediaUploadRequest,
    repo: CaseRepository = Depends(get_case_repo),  # replaced below
    session: AsyncSession = Depends(get_story_media_session),
    media_storage: MediaStorage = Depends(get_media_storage_dep),
    authorization: str | None = Header(default=None),
    t: str | None = Query(default=None),
) -> dict[str, Any]:
    """Admit a media upload, returning a signed (or direct) upload target."""
    case = await _load_case_or_404(repo, case_id)
    await require_case_access(case, authorization=authorization, token=t)
    caps = await _media_capabilities(session, case)
    _ensure_pipeline_enabled(caps)
    settings = get_settings()
    if body.byte_length > settings.STORY_MEDIA_MAX_BYTES:
        raise HTTPException(status_code=413, detail="media exceeds the size limit")
    if body.media_kind == "video" and not caps.video_enabled:
        raise HTTPException(
            status_code=503, detail="video processing is not enabled for this tenant"
        )

    storage_ref = media_storage.resolve_object_key(
        case_id, body.client_media_id, body.content_type
    )
    media, _created = await admit_story_media(
        session,
        case_id=case_id,
        tenant_id=getattr(case, "company_id", None),
        client_media_id=body.client_media_id,
        media_kind=body.media_kind,
        content_type=body.content_type,
        storage_ref=storage_ref,
        byte_length=body.byte_length,
        sha256=body.sha256,
        license_url=body.license_url,
        rights=body.rights,
        caption=body.caption,
    )

    signed = media_storage.signed_upload_url(
        case_id,
        body.client_media_id,
        body.content_type,
        expires_in=settings.MEDIA_UPLOAD_URL_TTL_SECONDS,
    )
    if signed:
        upload = {
            "method": "PUT",
            "url": signed,
            "expires_in": settings.MEDIA_UPLOAD_URL_TTL_SECONDS,
            "direct": False,
        }
    else:
        upload = {
            "method": "PUT",
            "url": f"/api/cases/{case_id}/story-media/{body.client_media_id}/file",
            "direct": True,
        }
    return {
        "media_id": media.id,
        "client_media_id": body.client_media_id,
        "status": media.status,
        "upload": upload,
        "finalize": f"/api/cases/{case_id}/story-media/{body.client_media_id}/finalize",
    }


@router.put("/api/cases/{case_id}/story-media/{client_media_id}/file")
async def story_media_direct_upload(
    case_id: str,
    client_media_id: str,
    request: Request,
    repo: CaseRepository = Depends(get_case_repo),
    session: AsyncSession = Depends(get_story_media_session),
    media_storage: MediaStorage = Depends(get_media_storage_dep),
    authorization: str | None = Header(default=None),
    t: str | None = Query(default=None),
) -> dict[str, Any]:
    """Stream source bytes through the server for providers without signed PUT."""
    case = await _load_case_or_404(repo, case_id)
    await require_case_access(case, authorization=authorization, token=t)
    caps = await _media_capabilities(session, case)
    _ensure_pipeline_enabled(caps)
    media = await _load_media_by_client_id(session, case_id, client_media_id)
    data = await request.body()
    settings = get_settings()
    if len(data) > settings.STORY_MEDIA_MAX_BYTES:
        raise HTTPException(status_code=413, detail="media exceeds the size limit")
    digest = sha256_hex(data)
    if media.status == "rejected":
        raise HTTPException(status_code=409, detail="rejected media cannot be re-uploaded")
    storage_ref = await media_storage.put(
        case_id, client_media_id, data, media.content_type
    )
    media.storage_ref = storage_ref
    media.byte_length = len(data)
    media.sha256 = digest
    await session.commit()
    await enqueue_story_media_jobs(session, media)
    return story_media_payload(media, media_storage=media_storage, settings=settings)


@router.post("/api/cases/{case_id}/story-media/{client_media_id}/finalize")
async def story_media_finalize(
    case_id: str,
    client_media_id: str,
    body: StoryMediaFinalizeRequest | None = None,
    repo: CaseRepository = Depends(get_case_repo),
    session: AsyncSession = Depends(get_story_media_session),
    media_storage: MediaStorage = Depends(get_media_storage_dep),
    authorization: str | None = Header(default=None),
    t: str | None = Query(default=None),
) -> dict[str, Any]:
    """Confirm a signed upload landed and admit the processing jobs."""
    case = await _load_case_or_404(repo, case_id)
    await require_case_access(case, authorization=authorization, token=t)
    caps = await _media_capabilities(session, case)
    _ensure_pipeline_enabled(caps)
    media = await _load_media_by_client_id(session, case_id, client_media_id)
    if media.status == "rejected":
        raise HTTPException(status_code=409, detail="rejected media cannot be finalized")
    if body is not None:
        if body.byte_length is not None:
            settings = get_settings()
            if body.byte_length > settings.STORY_MEDIA_MAX_BYTES:
                raise HTTPException(status_code=413, detail="media exceeds the size limit")
            media.byte_length = body.byte_length
        if body.sha256 is not None:
            media.sha256 = body.sha256.lower()
        await session.commit()
    await enqueue_story_media_jobs(session, media)
    return story_media_payload(
        media, media_storage=media_storage, settings=get_settings()
    )


@router.get("/api/cases/{case_id}/story-media")
async def story_media_list(
    case_id: str,
    repo: CaseRepository = Depends(get_case_repo),
    session: AsyncSession = Depends(get_story_media_session),
    media_storage: MediaStorage = Depends(get_media_storage_dep),
    authorization: str | None = Header(default=None),
    t: str | None = Query(default=None),
) -> dict[str, Any]:
    """List the case's admitted media with private status (no object bytes)."""
    case = await _load_case_or_404(repo, case_id)
    await require_case_access(case, authorization=authorization, token=t)
    settings = get_settings()
    rows = (
        (
            await session.execute(
                select(StoryMediaORM)
                .where(StoryMediaORM.case_id == case_id)
                .order_by(StoryMediaORM.created_at)
            )
        )
        .scalars()
        .all()
    )
    return {
        "media": [
            story_media_payload(row, media_storage=media_storage, settings=settings)
            for row in rows
        ]
    }


@router.get("/api/cases/{case_id}/story-media/{client_media_id}")
async def story_media_get(
    case_id: str,
    client_media_id: str,
    repo: CaseRepository = Depends(get_case_repo),
    session: AsyncSession = Depends(get_story_media_session),
    media_storage: MediaStorage = Depends(get_media_storage_dep),
    authorization: str | None = Header(default=None),
    t: str | None = Query(default=None),
) -> dict[str, Any]:
    case = await _load_case_or_404(repo, case_id)
    await require_case_access(case, authorization=authorization, token=t)
    media = await _load_media_by_client_id(session, case_id, client_media_id)
    return story_media_payload(media, media_storage=media_storage, settings=get_settings())


@router.get("/api/cases/{case_id}/story-media/{client_media_id}/file")
async def story_media_source_file(
    case_id: str,
    client_media_id: str,
    repo: CaseRepository = Depends(get_case_repo),
    session: AsyncSession = Depends(get_story_media_session),
    media_storage: MediaStorage = Depends(get_media_storage_dep),
    authorization: str | None = Header(default=None),
    t: str | None = Query(default=None),
) -> Response:
    case = await _load_case_or_404(repo, case_id)
    await require_case_access(case, authorization=authorization, token=t)
    media = await _load_media_by_client_id(session, case_id, client_media_id)
    try:
        data, _content_type = await media_storage.get(case_id, client_media_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="media bytes not found") from exc
    return Response(
        content=data,
        media_type=media.content_type,
        headers={"Cache-Control": "private, no-store"},
    )


@router.get("/api/cases/{case_id}/story-media/{client_media_id}/variants/{variant}/file")
async def story_media_variant_file(
    case_id: str,
    client_media_id: str,
    variant: str,
    repo: CaseRepository = Depends(get_case_repo),
    session: AsyncSession = Depends(get_story_media_session),
    media_storage: MediaStorage = Depends(get_media_storage_dep),
    authorization: str | None = Header(default=None),
    t: str | None = Query(default=None),
) -> Response:
    case = await _load_case_or_404(repo, case_id)
    await require_case_access(case, authorization=authorization, token=t)
    media = await _load_media_by_client_id(session, case_id, client_media_id)
    allowed = set(media.derivatives)
    if media.poster_ref:
        allowed.add(media.poster_ref)
    if variant not in allowed:
        raise HTTPException(status_code=404, detail="variant not found")
    try:
        data, _content_type = await media_storage.get(
            case_id, f"{client_media_id}.{variant}"
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="variant bytes not found") from exc
    cache_control = (
        "public, max-age=86400"
        if media.status == "approved"
        else "private, no-store"
    )
    return Response(
        content=data,
        media_type=_variant_content_type(variant, media),
        headers={"Cache-Control": cache_control},
    )


# ---------------------------------------------------------------------------
# Admin moderation
# ---------------------------------------------------------------------------


@router.get("/api/admin/cases/{case_id}/story-media")
async def admin_story_media_list(
    case_id: str,
    principal: Principal = Depends(require_staff),
    session: AsyncSession = Depends(get_story_media_session),
    media_storage: MediaStorage = Depends(get_media_storage_dep),
) -> dict[str, Any]:
    """List a case's media for moderation (staff, tenant-scoped)."""
    from app.db import CaseORM  # local import avoids module-load circularity

    case_row = await session.get(CaseORM, case_id)
    if case_row is None:
        raise HTTPException(status_code=404, detail=f"case {case_id!r} not found")
    _scope_for_admin(principal, case_row.company_id)
    settings = get_settings()
    rows = (
        (
            await session.execute(
                select(StoryMediaORM)
                .where(StoryMediaORM.case_id == case_id)
                .order_by(StoryMediaORM.created_at)
            )
        )
        .scalars()
        .all()
    )
    return {
        "media": [
            story_media_payload(row, media_storage=media_storage, settings=settings)
            for row in rows
        ]
    }


@router.post("/api/admin/story-media/{media_id}/actions/{action}")
async def admin_story_media_action(
    media_id: str,
    action: str,
    principal: Principal = Depends(require_staff),
    session: AsyncSession = Depends(get_story_media_session),
    media_storage: MediaStorage = Depends(get_media_storage_dep),
    body: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Approve/reject a media asset (staff, tenant-scoped, fail closed)."""
    media = await session.get(StoryMediaORM, media_id)
    if media is None:
        raise HTTPException(status_code=404, detail="media asset not found")
    _scope_for_admin(principal, media.tenant_id)
    note = None
    if body and isinstance(body.get("note"), str):
        note = body["note"]
    actor = ModerationActor(
        staff_id=principal.uid,
        role="moderation_owner" if principal.company_id == "*" else "moderator",
    )
    decision, reviewed = await review_media(
        session,
        media_id=media_id,
        action=action,
        actor=actor,
        note=note,
        audit_sink_available=True,
    )
    if not decision.ok:
        raise HTTPException(status_code=400, detail=";".join(decision.reasons))
    assert reviewed is not None  # media was loaded above; decision.ok implies a row
    return story_media_payload(reviewed, media_storage=media_storage, settings=get_settings())
