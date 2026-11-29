"""Safari-story media pipeline (Task 17): admission, processing jobs, moderation, delivery.

Storage stays in ``app/adapters/media.py`` (the shared ``MediaStorage`` object
adapter). This module owns the durable decision logic only:

* ``admit_story_media`` creates the source ``StoryMediaORM`` row (status
  ``draft``, never public).
* ``enqueue_story_media_jobs`` / ``jobs_due_for_processing`` /
  ``run_story_media_job`` mirror the memoir-job claim pattern
  (``app/memoir_jobs.py``): claim the row, lease it, run, then mark
  succeeded/failed. Processors are injected so tests never touch ffmpeg/GCS.
* ``review_media`` applies the fail-closed moderation transitions from
  ``app/story_media_moderation.py``.
* ``story_media_payload`` / ``delivery_variants`` project authorized,
  non-secret records and pick CDN/signed/authorized-route delivery URLs.

Exact coordinates never enter this module's payloads, logs, or share cards.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Protocol

from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.media import MediaStorage
from app.map_models import CaseMediaVariantORM
from app.settings import Settings
from app.story_media_moderation import (
    ModerationActor,
    ModerationDecision,
    review_story_media,
)
from app.story_media_processing import (
    DefaultMediaProcessors,
    MediaProcessingUnavailableError,
    MediaProcessors,
    ProcessingBudget,
    budget_reasons,
    processing_budget_from_settings,
    sha256_hex,
)
from app.story_models import StoryMediaJobORM, StoryMediaORM

MAX_WORKER_ATTEMPTS = 3
LEASE_SECONDS = 10 * 60

_PHOTO_DERIVATIVE_NAMES: tuple[str, ...] = ("src480", "src800", "src1600")
_VIDEO_DERIVATIVE_NAMES: tuple[str, ...] = ("transcoded", "poster")

_SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")
_PHOTO_CONTENT_TYPE_RE = re.compile(r"^image/(jpeg|png|webp)$")
_VIDEO_CONTENT_TYPE_RE = re.compile(r"^video/(mp4|quicktime|webm)$")


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


# ---------------------------------------------------------------------------
# Fail-closed capability gates
# ---------------------------------------------------------------------------


class TenantMediaFlags(Protocol):
    """The two tenant flags the media pipeline consults."""

    story_experience_enabled: bool | None
    video_processing_enabled: bool | None


@dataclass(frozen=True, slots=True)
class MediaPipelineCapabilities:
    enabled: bool
    video_enabled: bool

    def as_dict(self) -> dict[str, bool]:
        return {"enabled": self.enabled, "video_enabled": self.video_enabled}


def media_pipeline_capabilities(
    settings: Settings, tenant: TenantMediaFlags
) -> MediaPipelineCapabilities:
    """Combine the global kill with the existing story/video tenant gates.

    Media is part of the story experience, so it requires the tenant's staged
    story flag in addition to the global ``MEDIA_PIPELINE_ENABLED``. The video
    leg further requires the existing global/tenant video-processing switches.
    """

    pipeline = bool(settings.MEDIA_PIPELINE_ENABLED and tenant.story_experience_enabled)
    video = bool(
        pipeline
        and settings.VIDEO_PROCESSING_ENABLED
        and tenant.video_processing_enabled
    )
    return MediaPipelineCapabilities(enabled=pipeline, video_enabled=video)


# ---------------------------------------------------------------------------
# Request contracts
# ---------------------------------------------------------------------------


class StoryMediaUploadRequest(BaseModel):
    """Admisison request for a signed (GCS) or direct upload."""

    client_media_id: str = Field(min_length=1, max_length=64)
    media_kind: str = Field(pattern="^(photo|video)$")
    content_type: str = Field(min_length=1, max_length=128)
    byte_length: int = Field(gt=0)
    sha256: str = Field(min_length=64, max_length=64)
    license_url: str | None = Field(default=None, max_length=2048)
    rights: dict[str, Any] = Field(default_factory=dict)
    caption: str | None = Field(default=None, max_length=4000)

    @field_validator("sha256")
    @classmethod
    def sha256_is_hex(cls, value: str) -> str:
        if not _SHA256_RE.match(value):
            raise ValueError("sha256 must be a 64-character hex digest")
        return value.lower()

    @field_validator("content_type")
    @classmethod
    def content_type_is_allowed(cls, value: str) -> str:
        if not (
            _PHOTO_CONTENT_TYPE_RE.match(value) or _VIDEO_CONTENT_TYPE_RE.match(value)
        ):
            raise ValueError("content_type must be an allowed image/ or video/ type")
        return value

    @field_validator("media_kind")
    @classmethod
    def kind_matches_content_type(cls, value: str, info: Any) -> str:
        content_type = str(info.data.get("content_type", ""))
        if value == "photo" and not _PHOTO_CONTENT_TYPE_RE.match(content_type):
            raise ValueError("photo media require an image/* content type")
        if value == "video" and not _VIDEO_CONTENT_TYPE_RE.match(content_type):
            raise ValueError("video media require a video/* content type")
        return value


class StoryMediaFinalizeRequest(BaseModel):
    """Confirmation after a signed upload has reached the object store."""

    byte_length: int | None = Field(default=None, gt=0)
    sha256: str | None = Field(default=None, min_length=64, max_length=64)

    @field_validator("sha256")
    @classmethod
    def sha256_is_hex(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if not _SHA256_RE.match(value):
            raise ValueError("sha256 must be a 64-character hex digest")
        return value.lower()


class StoryMediaModerationBody(BaseModel):
    action: str = Field(pattern="^(approve|reject)$")
    note: str | None = Field(default=None, max_length=1000)


# ---------------------------------------------------------------------------
# Admission
# ---------------------------------------------------------------------------


async def admit_story_media(
    session: AsyncSession,
    *,
    case_id: str,
    tenant_id: str | None,
    client_media_id: str,
    media_kind: str,
    content_type: str,
    storage_ref: str,
    byte_length: int,
    sha256: str,
    license_url: str | None = None,
    rights: dict[str, Any] | None = None,
    caption: str | None = None,
) -> tuple[StoryMediaORM, bool]:
    """Create (or return) the draft source-media row. Idempotent per case+client id."""

    existing = (
        await session.execute(
            select(StoryMediaORM).where(
                StoryMediaORM.case_id == case_id,
                StoryMediaORM.client_media_id == client_media_id,
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        return existing, False
    record = StoryMediaORM(
        case_id=case_id,
        tenant_id=tenant_id,
        client_media_id=client_media_id,
        media_kind=media_kind,
        content_type=content_type,
        storage_ref=storage_ref,
        sha256=sha256,
        byte_length=byte_length,
        license_url=license_url,
        rights=rights or {},
        caption=caption,
    )
    session.add(record)
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        existing = (
            await session.execute(
                select(StoryMediaORM).where(
                    StoryMediaORM.case_id == case_id,
                    StoryMediaORM.client_media_id == client_media_id,
                )
            )
        ).scalar_one()
        return existing, False
    return record, True


# ---------------------------------------------------------------------------
# Durable processing jobs (mirrors app/memoir_jobs.py)
# ---------------------------------------------------------------------------


def _job_kinds_for(media_kind: str) -> tuple[str, ...]:
    if media_kind == "photo":
        return ("photo_derivatives",)
    return ("video_transcode", "poster_frame", "captions")


async def enqueue_story_media_jobs(
    session: AsyncSession, media: StoryMediaORM
) -> list[StoryMediaJobORM]:
    """Admit the processing jobs for a media asset (idempotent by request_key)."""

    jobs: list[StoryMediaJobORM] = []
    for kind in _job_kinds_for(media.media_kind):
        request_key = f"{media.id}:{kind}"
        existing = (
            await session.execute(
                select(StoryMediaJobORM).where(StoryMediaJobORM.request_key == request_key)
            )
        ).scalar_one_or_none()
        if existing is not None:
            jobs.append(existing)
            continue
        job = StoryMediaJobORM(
            media_id=media.id,
            case_id=media.case_id,
            request_key=request_key,
            kind=kind,
        )
        session.add(job)
        try:
            await session.commit()
        except IntegrityError:
            await session.rollback()
            job = (
                await session.execute(
                    select(StoryMediaJobORM).where(
                        StoryMediaJobORM.request_key == request_key
                    )
                )
            ).scalar_one()
        else:
            await session.refresh(job)
        jobs.append(job)
    return jobs


async def jobs_due_for_processing(
    session: AsyncSession, *, now: datetime | None = None
) -> list[StoryMediaJobORM]:
    """Return queued work and expired leases; terminal rows are never revived."""

    now = now or _utcnow()
    rows = (
        (
            await session.execute(
                select(StoryMediaJobORM).where(
                    (
                        (StoryMediaJobORM.status == "queued")
                        & (
                            (StoryMediaJobORM.next_attempt_at.is_(None))
                            | (StoryMediaJobORM.next_attempt_at <= now)
                        )
                    )
                    | (
                        (StoryMediaJobORM.status == "running")
                        & (StoryMediaJobORM.lease_expires_at <= now)
                    ),
                    StoryMediaJobORM.attempt_count < MAX_WORKER_ATTEMPTS,
                )
            )
        )
        .scalars()
        .all()
    )
    rows = list(rows)
    for job in rows:
        if job.status == "running":
            job.status = "queued"
            job.lease_expires_at = None
    await session.commit()
    return rows


async def _record_enqueue_result(
    session: AsyncSession, job_id: str, *, delivered: bool
) -> None:
    job = await session.get(StoryMediaJobORM, job_id)
    if job is None or job.status not in {"queued", "running"}:
        return
    attempts = job.enqueue_attempt_count + 1
    job.enqueue_attempt_count = attempts
    if delivered:
        job.next_attempt_at = None
    else:
        backoff = timedelta(seconds=min(300, 2**attempts))
        job.next_attempt_at = _utcnow() + backoff
    await session.commit()


async def _ensure_variant(
    session: AsyncSession,
    *,
    media: StoryMediaORM,
    variant: str,
    storage_ref: str,
    duration_seconds: float | None = None,
) -> CaseMediaVariantORM:
    existing = (
        await session.execute(
            select(CaseMediaVariantORM).where(
                CaseMediaVariantORM.media_asset_id == media.id,
                CaseMediaVariantORM.variant == variant,
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        return existing
    row = CaseMediaVariantORM(
        media_asset_id=media.id,
        case_id=media.case_id,
        variant=variant,
        storage_ref=storage_ref,
        duration_seconds=duration_seconds,
    )
    session.add(row)
    await session.flush()
    return row


def _check_budget(
    budget: ProcessingBudget,
    *,
    source_bytes: int,
    video_seconds: float | None = None,
    variant_count: int = 0,
    output_bytes: int = 0,
) -> None:
    reasons = budget_reasons(
        budget,
        source_bytes=source_bytes,
        video_seconds=video_seconds,
        variant_count=variant_count,
        output_bytes=output_bytes,
    )
    if reasons:
        raise MediaProcessingUnavailableError(f"budget_exceeded:{','.join(reasons)}")


async def _run_processing(
    session: AsyncSession,
    job: StoryMediaJobORM,
    media: StoryMediaORM,
    source: bytes,
    processors: MediaProcessors,
    budget: ProcessingBudget,
    media_storage: MediaStorage,
) -> None:
    if job.kind == "photo_derivatives":
        variants = processors.photo_derivatives(source)
        _check_budget(budget, source_bytes=len(source), variant_count=len(variants))
        names: list[str] = []
        for name in _PHOTO_DERIVATIVE_NAMES:
            data = variants[name]
            _check_budget(
                budget,
                source_bytes=len(source),
                variant_count=len(variants),
                output_bytes=len(data),
            )
            location = await media_storage.put(
                media.case_id, f"{media.client_media_id}.{name}", data, "image/webp"
            )
            await _ensure_variant(session, media=media, variant=name, storage_ref=location)
            names.append(name)
        media.derivatives = names
        media.poster_ref = "src800"
        return

    if job.kind == "video_transcode":
        if not processors.ffmpeg_available():
            raise MediaProcessingUnavailableError("ffmpeg_unavailable")
        if not processors.ffprobe_available():
            raise MediaProcessingUnavailableError("ffprobe_unavailable")
        duration = processors.probe_video_duration(source)
        _check_budget(budget, source_bytes=len(source), video_seconds=duration)
        output = processors.transcode_video(source)
        _check_budget(
            budget,
            source_bytes=len(source),
            video_seconds=duration,
            variant_count=len(media.derivatives) + 1,
            output_bytes=len(output),
        )
        location = await media_storage.put(
            media.case_id, f"{media.client_media_id}.transcoded", output, "video/mp4"
        )
        await _ensure_variant(
            session,
            media=media,
            variant="transcoded",
            storage_ref=location,
            duration_seconds=duration,
        )
        media.derivatives = [*media.derivatives, "transcoded"]
        media.duration_seconds = duration
        return

    if job.kind == "poster_frame":
        if not processors.ffmpeg_available():
            raise MediaProcessingUnavailableError("ffmpeg_unavailable")
        output = processors.poster_frame(source)
        _check_budget(
            budget,
            source_bytes=len(source),
            variant_count=len(media.derivatives),
            output_bytes=len(output),
        )
        location = await media_storage.put(
            media.case_id, f"{media.client_media_id}.poster", output, "image/jpeg"
        )
        await _ensure_variant(session, media=media, variant="poster", storage_ref=location)
        media.poster_ref = "poster"
        return

    if job.kind == "captions":
        caption = processors.transcribe(source)
        if caption:
            media.caption = caption
        return


async def claim_story_media_job(
    session: AsyncSession, *, job_id: str, now: datetime | None = None
) -> StoryMediaJobORM | None:
    """Conditionally claim a queued job row; returns ``None`` if not claimed."""

    now = now or _utcnow()
    claimed = await session.execute(
        update(StoryMediaJobORM)
        .where(
            StoryMediaJobORM.id == job_id,
            StoryMediaJobORM.status.in_(("queued", "running")),
            StoryMediaJobORM.attempt_count < MAX_WORKER_ATTEMPTS,
            (
                StoryMediaJobORM.lease_expires_at.is_(None)
                | (StoryMediaJobORM.lease_expires_at <= now)
            ),
        )
        .values(
            status="running",
            started_at=now,
            lease_expires_at=now + timedelta(seconds=LEASE_SECONDS),
            attempt_count=StoryMediaJobORM.attempt_count + 1,
        )
    )
    if claimed.rowcount != 1:  # type: ignore[attr-defined]
        return None
    await session.commit()
    job = await session.get(StoryMediaJobORM, job_id)
    return job


def _failure_code(exc: Exception) -> str:
    if isinstance(exc, MediaProcessingUnavailableError):
        message = str(exc)
        # Keep the redacted category; never the raw ffmpeg stderr (which may be
        # long and is already trimmed in the processor).
        if message.startswith("budget_exceeded:"):
            return "budget_exceeded"
        if message == "ffmpeg_unavailable":
            return "ffmpeg_unavailable"
        if message == "ffprobe_unavailable":
            return "ffprobe_unavailable"
        if "ffmpeg failed" in message:
            return "transcode_failed"
        if "not decodable" in message:
            return "source_not_decodable"
        return "processing_unavailable"
    return "processing_failed"


async def run_story_media_job(
    session: AsyncSession,
    *,
    job_id: str,
    media_storage: MediaStorage,
    settings: Settings,
    processors: MediaProcessors | None = None,
) -> StoryMediaJobORM:
    """Run one claimed processing job, failing closed without raising."""

    processors = processors or DefaultMediaProcessors()
    job = await session.get(StoryMediaJobORM, job_id)
    if job is None:
        raise KeyError(job_id)
    claimed = await claim_story_media_job(session, job_id=job_id)
    if claimed is None:
        return await session.get(StoryMediaJobORM, job_id)  # type: ignore[return-value]
    media = await session.get(StoryMediaORM, job.media_id)
    try:
        if media is None:
            raise MediaProcessingUnavailableError("media_missing")
        source, source_content_type = await media_storage.get(
            media.case_id, media.client_media_id
        )
        del source_content_type  # content type is owned by the media row
        if sha256_hex(source) != media.sha256:
            raise MediaProcessingUnavailableError("integrity_check_failed")
        budget = processing_budget_from_settings(settings)
        await _run_processing(
            session, job, media, source, processors, budget, media_storage
        )
        media.status = (
            "moderating" if media.status == "draft" else media.status
        )
        await session.execute(
            update(StoryMediaJobORM)
            .where(StoryMediaJobORM.id == job.id)
            .values(status="succeeded", finished_at=_utcnow(), lease_expires_at=None)
        )
        await session.commit()
    except Exception as exc:  # noqa: BLE001 - any failure fails closed
        await session.rollback()
        failure_code = _failure_code(exc)
        await session.execute(
            update(StoryMediaJobORM)
            .where(StoryMediaJobORM.id == job.id)
            .values(
                status="failed",
                failure_code=failure_code,
                finished_at=_utcnow(),
                lease_expires_at=None,
            )
        )
        await session.commit()
    return await session.get(StoryMediaJobORM, job.id)  # type: ignore[return-value]


# ---------------------------------------------------------------------------
# Moderation
# ---------------------------------------------------------------------------


async def review_media(
    session: AsyncSession,
    *,
    media_id: str,
    action: str,
    actor: ModerationActor,
    note: str | None = None,
    audit_sink_available: bool = True,
) -> tuple[ModerationDecision, StoryMediaORM | None]:
    """Apply an approved moderation decision to a media row (fail closed)."""

    media = await session.get(StoryMediaORM, media_id)
    if media is None:
        return ModerationDecision(ok=False, reasons=("media_unknown",)), None
    decision, new_status = review_story_media(
        media.status,
        action,
        actor,
        audit_sink_available=audit_sink_available,
    )
    if not decision.ok or new_status is None:
        return decision, media
    media.status = new_status
    media.moderated_by = actor.staff_id
    media.moderated_at = _utcnow()
    if note:
        media.moderation_note = note
    await session.commit()
    return decision, media


# ---------------------------------------------------------------------------
# Projection / delivery
# ---------------------------------------------------------------------------


def _authorized_file_url(case_id: str, client_media_id: str) -> str:
    return f"/api/cases/{case_id}/story-media/{client_media_id}/file"


def _authorized_variant_url(case_id: str, client_media_id: str, variant: str) -> str:
    return f"/api/cases/{case_id}/story-media/{client_media_id}/variants/{variant}/file"


def _content_type_for_variant(variant: str, media_kind: str) -> str:
    if variant == "poster":
        return "image/jpeg"
    if media_kind == "photo":
        return "image/webp"
    return "video/mp4"


def delivery_variants(
    media: StoryMediaORM,
    *,
    media_storage: MediaStorage,
    settings: Settings,
) -> list[dict[str, Any]]:
    """Build the non-secret delivery list for an authorized caller.

    Approved assets may be delivered as public CDN URLs (when configured) or
    short-lived signed URLs; every other state stays behind the authorized
    streaming route. ``cache_control`` reflects the chosen transport.
    """

    approved = media.status == "approved"
    variants: list[dict[str, Any]] = []
    names = list(media.derivatives)
    if media.poster_ref and media.poster_ref not in names:
        names.append(media.poster_ref)
    for variant in names:
        content_type = _content_type_for_variant(variant, media.media_kind)
        artifact_id = f"{media.client_media_id}.{variant}"
        cache_control = "public, max-age=86400" if approved else "private, no-store"
        if approved:
            if settings.MEDIA_CDN_PUBLIC:
                url = media_storage.public_url(
                    media.case_id, artifact_id, content_type=content_type
                )
                if url:
                    variants.append(
                        {"variant": variant, "url": url, "cache_control": cache_control}
                    )
                    continue
            signed = media_storage.signed_read_url(
                media.case_id,
                artifact_id,
                content_type=content_type,
                expires_in=settings.MEDIA_READ_URL_TTL_SECONDS,
            )
            if signed:
                variants.append(
                    {"variant": variant, "url": signed, "cache_control": cache_control}
                )
                continue
        variants.append(
            {
                "variant": variant,
                "url": _authorized_variant_url(media.case_id, media.client_media_id, variant),
                "cache_control": "private, max-age=3600" if approved else cache_control,
            }
        )
    return variants


def story_media_payload(
    media: StoryMediaORM,
    *,
    media_storage: MediaStorage,
    settings: Settings,
) -> dict[str, Any]:
    """Serialize a private media record for an authorized caller."""

    return {
        "id": media.id,
        "client_media_id": media.client_media_id,
        "media_kind": media.media_kind,
        "status": media.status,
        "content_type": media.content_type,
        "byte_length": media.byte_length,
        "width": media.width,
        "height": media.height,
        "duration_seconds": media.duration_seconds,
        "license_url": media.license_url,
        "rights": media.rights,
        "caption": media.caption,
        "poster_ref": media.poster_ref,
        "derivatives": media.derivatives,
        "moderated_by": media.moderated_by,
        "moderated_at": media.moderated_at.isoformat() if media.moderated_at else None,
        "created_at": media.created_at.isoformat(),
        "updated_at": media.updated_at.isoformat(),
        "file_url": _authorized_file_url(media.case_id, media.client_media_id),
        "variants": delivery_variants(media, media_storage=media_storage, settings=settings),
    }


__all__ = [
    "MediaPipelineCapabilities",
    "StoryMediaFinalizeRequest",
    "StoryMediaModerationBody",
    "StoryMediaUploadRequest",
    "TenantMediaFlags",
    "admit_story_media",
    "claim_story_media_job",
    "delivery_variants",
    "enqueue_story_media_jobs",
    "jobs_due_for_processing",
    "media_pipeline_capabilities",
    "review_media",
    "run_story_media_job",
    "story_media_payload",
]
