"""Durable memoir job coordinator.

Workers claim a database row before rendering.  This makes retries and task
delivery at-least-once safe without trusting an in-process background task.
"""

from __future__ import annotations

import hashlib
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.live_safari import LiveSafariManager
from app.memoir import generate_memoir
from app.memoir_preview import build_memoir_preview
from app.state_schema import SafariCase
from app.story_models import CampfireMessageORM, MemoirEditionORM, MemoirJobORM

MAX_WORKER_ATTEMPTS = 3
LEASE_SECONDS = 10 * 60


def source_revision_for(case: SafariCase) -> str:
    payload = f"{case.id}:{case.updated_at.isoformat()}:{case.memoir_version}:{len(case.sightings)}"
    return hashlib.sha256(payload.encode()).hexdigest()[:64]


async def current_source_revision(session: AsyncSession, case: SafariCase) -> str:
    """Include durable reflection choices that do not update the case payload."""
    reflections = (
        await session.execute(
            select(
                CampfireMessageORM.id,
                CampfireMessageORM.inclusion_revision,
                CampfireMessageORM.reviewed_text,
                CampfireMessageORM.text,
            )
            .where(
                CampfireMessageORM.case_id == case.id,
                CampfireMessageORM.include_in_memoir.is_(True),
            )
            .order_by(CampfireMessageORM.id.asc())
        )
    ).all()
    digest = hashlib.sha256(source_revision_for(case).encode())
    for message_id, revision, reviewed_text, text in reflections:
        digest.update(f"{message_id}:{revision}:{reviewed_text or text}".encode("utf-8"))
    return digest.hexdigest()


def _now() -> datetime:
    return datetime.now(timezone.utc)


async def memoir_status(
    session: AsyncSession, case_id: str, source_revision: str | None = None
) -> dict:
    edition = (
        (
            await session.execute(
                select(MemoirEditionORM)
                .where(MemoirEditionORM.case_id == case_id)
                .order_by(MemoirEditionORM.version.desc())
            )
        )
        .scalars()
        .first()
    )
    job = (
        (
            await session.execute(
                select(MemoirJobORM)
                .where(MemoirJobORM.case_id == case_id)
                .order_by(MemoirJobORM.created_at.desc())
            )
        )
        .scalars()
        .first()
    )
    if edition is not None:
        state = "ready_partial" if edition.completeness == "partial" else "ready"
    elif job is not None:
        state = "generating" if job.status == "running" else job.status
    else:
        state = "not_requested"
    return {
        "state": state,
        "job_id": job.id if job else None,
        "job_status": job.status if job else None,
        "version": edition.version if edition else None,
        "edition_id": edition.id if edition else None,
        "generated_at": edition.generated_at.isoformat()
        if edition and edition.generated_at
        else None,
        "outdated": bool(
            edition and source_revision and edition.source_revision != source_revision
        ),
        "failure_code": job.failure_code if job and job.status == "failed" else None,
        "source_revision": source_revision,
    }


async def create_job(
    session: AsyncSession, *, case: SafariCase, source_revision: str, request_key: str
) -> MemoirJobORM:
    existing = (
        await session.execute(select(MemoirJobORM).where(MemoirJobORM.request_key == request_key))
    ).scalar_one_or_none()
    if existing is not None:
        return existing
    snapshot = await memoir_source_snapshot(session, case, source_revision)
    # One unfinished edition per case. A different idempotency key recovers the
    # current work rather than fanning out duplicate render tasks.
    active = (
        (
            await session.execute(
                select(MemoirJobORM).where(
                    MemoirJobORM.case_id == case.id, MemoirJobORM.status.in_(("queued", "running"))
                )
            )
        )
        .scalars()
        .first()
    )
    if active is not None:
        return active
    job = MemoirJobORM(
        case_id=case.id,
        source_revision=source_revision,
        source_snapshot=snapshot,
        request_key=request_key,
    )
    session.add(job)
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        # Partial unique index wins concurrent requests on PostgreSQL/SQLite.
        return (
            (
                await session.execute(
                    select(MemoirJobORM).where(
                        MemoirJobORM.case_id == case.id,
                        MemoirJobORM.status.in_(("queued", "running")),
                    )
                )
            )
            .scalars()
            .one()
        )
    return job


async def memoir_source_snapshot(
    session: AsyncSession, case: SafariCase, source_revision: str
) -> dict:
    """Capture the authorized source once, including exact chosen reflections."""
    included = (
        (
            await session.execute(
                select(CampfireMessageORM)
                .where(
                    CampfireMessageORM.case_id == case.id,
                    CampfireMessageORM.include_in_memoir.is_(True),
                )
                .order_by(CampfireMessageORM.created_at.asc())
            )
        )
        .scalars()
        .all()
    )
    return {
        "schema_version": 1,
        "source_revision": source_revision,
        "captured_at": _now().isoformat(),
        "sightings": [
            {
                "id": item.id,
                "note": item.note,
                "captured_at": item.captured_at.isoformat(),
                "has_photo": bool(item.photo is not None and getattr(item.photo, "has_photo", True)),
            }
            for item in case.sightings
        ],
        "reflections": [
            {
                "id": message.id,
                "text": message.reviewed_text or message.text,
                "inclusion_revision": message.inclusion_revision,
                "created_at": message.created_at.isoformat(),
            }
            for message in included
        ],
    }


async def jobs_due_for_delivery(
    session: AsyncSession, *, now: datetime | None = None
) -> list[MemoirJobORM]:
    """Return queued work and expired leases; terminal rows are never revived."""
    now = now or _now()
    rows = (
        (
            await session.execute(
                select(MemoirJobORM).where(
                    (
                        (MemoirJobORM.status == "queued")
                        & (
                            (MemoirJobORM.next_attempt_at.is_(None))
                            | (MemoirJobORM.next_attempt_at <= now)
                        )
                    )
                    | ((MemoirJobORM.status == "running") & (MemoirJobORM.lease_expires_at <= now)),
                    MemoirJobORM.attempt_count < MAX_WORKER_ATTEMPTS,
                )
            )
        )
        .scalars()
        .all()
    )
    for job in rows:
        if job.status == "running":
            job.status = "queued"
            job.lease_expires_at = None
    await session.commit()
    return rows


async def record_enqueue_result(session: AsyncSession, job_id: str, *, delivered: bool) -> None:
    job = await session.get(MemoirJobORM, job_id)
    if job is None or job.status not in {"queued", "running"}:
        return
    attempts = job.enqueue_attempt_count + 1
    job.enqueue_attempt_count = attempts
    job.next_attempt_at = None if delivered else _now() + timedelta(seconds=min(300, 2**attempts))
    await session.commit()


async def run_job(
    session: AsyncSession, *, job_id: str, case: SafariCase, manager: LiveSafariManager
) -> MemoirJobORM:
    job = await session.get(MemoirJobORM, job_id)
    if job is None:
        raise KeyError(job_id)
    now = _now()
    if job.source_revision != await current_source_revision(session, case):
        await session.execute(
            update(MemoirJobORM)
            .where(MemoirJobORM.id == job.id)
            .values(
                status="failed",
                failure_code="source_changed",
                finished_at=now,
                lease_expires_at=None,
            )
        )
        await session.commit()
        return await session.get(MemoirJobORM, job.id)  # type: ignore[return-value]
    claimed = await session.execute(
        update(MemoirJobORM)
        .where(
            MemoirJobORM.id == job_id,
            MemoirJobORM.status.in_(("queued", "running")),
            MemoirJobORM.attempt_count < MAX_WORKER_ATTEMPTS,
            (MemoirJobORM.lease_expires_at.is_(None) | (MemoirJobORM.lease_expires_at <= now)),
        )
        .values(
            status="running",
            started_at=now,
            lease_expires_at=now + timedelta(seconds=LEASE_SECONDS),
            attempt_count=MemoirJobORM.attempt_count + 1,
        )
    )
    if claimed.rowcount != 1:
        return job
    await session.commit()
    try:
        previous = (
            await session.execute(
                select(MemoirEditionORM.version)
                .where(MemoirEditionORM.case_id == case.id)
                .order_by(MemoirEditionORM.version.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        # The legacy renderer calculates its artifact version from the case's
        # legacy fields.  Pass it an in-memory copy so durable editions advance
        # without overwriting an existing legacy HTML/PDF pointer.
        render_case = case
        if previous is not None:
            render_case = case.model_copy(
                update={"memoir_artifact_id": "durable-edition", "memoir_version": previous}
            )
        artifact_id = await generate_memoir(render_case, manager, session)
        version = int(artifact_id.removeprefix("memoir-v").split("-", 1)[0])
        edition = MemoirEditionORM(
            case_id=case.id,
            tenant_id=case.company_id,
            version=version,
            source_revision=job.source_revision,
            source_digest=job.source_revision,
            html_artifact_id=artifact_id,
            pdf_artifact_id=f"{artifact_id}-pdf",
            preview_artifact_id=None,
            generated_at=_now(),
            completeness="complete",
            provenance_summary={
                "preview": build_memoir_preview(
                    job.source_snapshot, version=version, generated_at=None
                )
            },
            is_current=True,
        )
        await session.execute(
            update(MemoirEditionORM)
            .where(MemoirEditionORM.case_id == case.id)
            .values(is_current=False)
        )
        session.add(edition)
        await session.flush()
        await session.execute(
            update(MemoirJobORM)
            .where(MemoirJobORM.id == job.id)
            .values(
                status="succeeded", finished_at=_now(), lease_expires_at=None, edition_id=edition.id
            )
        )
        await session.commit()
    except Exception:
        await session.rollback()
        await session.execute(
            update(MemoirJobORM)
            .where(MemoirJobORM.id == job.id)
            .values(
                status="failed",
                failure_code="render_failed",
                finished_at=_now(),
                lease_expires_at=None,
            )
        )
        await session.commit()
        raise
    return await session.get(MemoirJobORM, job.id)  # type: ignore[return-value]
