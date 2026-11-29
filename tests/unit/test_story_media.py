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
"""Media pipeline service: admission, job claim/run, projection, delivery."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from app.db import create_all_tables, get_session_factory
from app.settings import Settings
from app.state_schema import CaseORM
from app.story_media import (
    admit_story_media,
    claim_story_media_job,
    delivery_variants,
    enqueue_story_media_jobs,
    media_pipeline_capabilities,
    review_media,
    run_story_media_job,
    story_media_payload,
)
from app.story_media_processing import sha256_hex


@pytest.fixture
async def db_url(tmp_path) -> str:
    url = f"sqlite+aiosqlite:///{tmp_path / f'story_media_{uuid.uuid4().hex}.db'}"
    await create_all_tables(url)
    return url


async def _mk_case(session, case_id: str = "case-1") -> None:
    """Insert the minimal ``cases`` row the media FKs reference."""
    session.add(
        CaseORM(
            id=case_id,
            current_step="chat",
            updated_at=datetime.now(timezone.utc),
            payload={},
        )
    )
    await session.commit()


class _FakeMediaStorage:
    """In-memory MediaStorage: no GCS, no ffmpeg, no filesystem."""

    def __init__(self) -> None:
        self._items: dict[tuple[str, str], tuple[bytes, str]] = {}

    def _artifact_id(self, case_id: str, artifact_id: str) -> tuple[str, str]:
        return (case_id, artifact_id)

    async def put(self, case_id: str, artifact_id: str, data: bytes, content_type: str) -> str:
        self._items[(case_id, artifact_id)] = (data, content_type)
        return f"gs://fake/{case_id}/{artifact_id}"

    async def get(self, case_id: str, artifact_id: str) -> tuple[bytes, str]:
        try:
            return self._items[(case_id, artifact_id)]
        except KeyError as exc:
            raise FileNotFoundError(artifact_id) from exc

    async def exists(self, case_id: str, artifact_id: str) -> bool:
        return (case_id, artifact_id) in self._items

    def resolve_object_key(self, case_id: str, artifact_id: str, content_type: str) -> str:
        return f"gs://fake/{case_id}/{artifact_id}"

    def signed_upload_url(
        self, case_id: str, artifact_id: str, content_type: str, *, expires_in: int
    ) -> str | None:
        return None

    def signed_read_url(
        self, case_id: str, artifact_id: str, *, content_type: str, expires_in: int
    ) -> str | None:
        return None

    def public_url(self, case_id: str, artifact_id: str, *, content_type: str) -> str | None:
        return None

    async def set_cache_control(
        self, case_id: str, artifact_id: str, content_type: str, cache_control: str
    ) -> None:
        return None


class _FakeProcessors:
    def __init__(self, *, ffmpeg: bool = True, ffprobe: bool = True) -> None:
        self._ffmpeg = ffmpeg
        self._ffprobe = ffprobe

    def photo_derivatives(self, data: bytes) -> dict[str, bytes]:
        return {"src480": b"\x00" * 16, "src800": b"\x01" * 16, "src1600": b"\x02" * 16}

    def transcode_video(self, data: bytes) -> bytes:
        return b"transcoded"

    def poster_frame(self, data: bytes) -> bytes:
        return b"poster"

    def transcribe(self, data: bytes) -> str | None:
        return None

    def ffmpeg_available(self) -> bool:
        return self._ffmpeg

    def ffprobe_available(self) -> bool:
        return self._ffprobe

    def probe_video_duration(self, data: bytes) -> float | None:
        return 1.5


def _settings(**overrides) -> Settings:
    return Settings(MEDIA_PIPELINE_ENABLED=True, _env_file=None, **overrides)


def _tenant(story: bool = True, video: bool = True) -> SimpleNamespace:
    return SimpleNamespace(story_experience_enabled=story, video_processing_enabled=video)


# ---------------------------------------------------------------------------
# Capabilities
# ---------------------------------------------------------------------------


def test_pipeline_capabilities_fail_closed() -> None:
    assert media_pipeline_capabilities(Settings(_env_file=None), _tenant()).enabled is False
    assert media_pipeline_capabilities(Settings(_env_file=None), _tenant()).video_enabled is False


def test_pipeline_capabilities_require_both_global_and_tenant_gates() -> None:
    enabled = _settings()
    assert media_pipeline_capabilities(enabled, _tenant()).enabled is True
    assert media_pipeline_capabilities(enabled, _tenant(video=False)).video_enabled is False
    assert media_pipeline_capabilities(enabled, _tenant(story=False)).enabled is False


def test_video_leg_requires_global_video_processing_gate() -> None:
    caps = media_pipeline_capabilities(
        _settings(VIDEO_PROCESSING_ENABLED=False), _tenant(video=True)
    )
    assert caps.enabled is True
    assert caps.video_enabled is False


# ---------------------------------------------------------------------------
# Admission / jobs
# ---------------------------------------------------------------------------


async def test_admit_story_media_is_idempotent(db_url: str) -> None:
    factory = get_session_factory(db_url)
    async with factory() as session:
        await _mk_case(session)
        media, created = await admit_story_media(
            session,
            case_id="case-1",
            tenant_id="company-1",
            client_media_id="photo-1",
            media_kind="photo",
            content_type="image/jpeg",
            storage_ref="gs://fake/case-1/photo-1.jpg",
            byte_length=10,
            sha256=sha256_hex(b"x" * 10),
        )
        assert created is True
        assert media.status == "draft"

        again, created_again = await admit_story_media(
            session,
            case_id="case-1",
            tenant_id="company-1",
            client_media_id="photo-1",
            media_kind="photo",
            content_type="image/jpeg",
            storage_ref="gs://fake/case-1/photo-1.jpg",
            byte_length=10,
            sha256=sha256_hex(b"x" * 10),
        )
        assert created_again is False
        assert again.id == media.id


async def test_enqueue_photo_jobs_idempotent(db_url: str) -> None:
    factory = get_session_factory(db_url)
    async with factory() as session:
        await _mk_case(session)
        media, _ = await admit_story_media(
            session,
            case_id="case-1",
            tenant_id="company-1",
            client_media_id="photo-1",
            media_kind="photo",
            content_type="image/jpeg",
            storage_ref="gs://fake/photo-1.jpg",
            byte_length=10,
            sha256=sha256_hex(b"x" * 10),
        )
        jobs = await enqueue_story_media_jobs(session, media)
        assert {job.kind for job in jobs} == {"photo_derivatives"}
        second = await enqueue_story_media_jobs(session, media)
        assert [job.id for job in second] == [job.id for job in jobs]


async def test_claim_leases_a_queued_job_once(db_url: str) -> None:
    factory = get_session_factory(db_url)
    async with factory() as session:
        await _mk_case(session)
        media, _ = await admit_story_media(
            session,
            case_id="case-1",
            tenant_id="company-1",
            client_media_id="v-1",
            media_kind="video",
            content_type="video/mp4",
            storage_ref="gs://fake/v-1.mp4",
            byte_length=10,
            sha256=sha256_hex(b"x" * 10),
        )
        jobs = await enqueue_story_media_jobs(session, media)
        first = jobs[0]
        claimed = await claim_story_media_job(session, job_id=first.id)
        assert claimed is not None
        assert claimed.status == "running"
        assert claimed.attempt_count == 1
        # Lease is not yet expired, so a second claim must refuse.
        assert await claim_story_media_job(session, job_id=first.id) is None


# ---------------------------------------------------------------------------
# Processing run (fail closed, no real binary)
# ---------------------------------------------------------------------------


async def test_run_photo_job_produces_variants_and_marks_moderating(db_url: str) -> None:
    source = b"raw-photo-bytes"
    storage = _FakeMediaStorage()
    await storage.put("case-1", "photo-1", source, "image/jpeg")
    factory = get_session_factory(db_url)
    async with factory() as session:
        await _mk_case(session)
        media, _ = await admit_story_media(
            session,
            case_id="case-1",
            tenant_id="company-1",
            client_media_id="photo-1",
            media_kind="photo",
            content_type="image/jpeg",
            storage_ref="gs://fake/photo-1.jpg",
            byte_length=len(source),
            sha256=sha256_hex(source),
        )
        jobs = await enqueue_story_media_jobs(session, media)
        job = await run_story_media_job(
            session,
            job_id=jobs[0].id,
            media_storage=storage,
            settings=_settings(),
            processors=_FakeProcessors(),
        )
        assert job.status == "succeeded"
        await session.refresh(media)
        assert media.status == "moderating"
        assert media.derivatives == ["src480", "src800", "src1600"]
        assert media.poster_ref == "src800"
        # Derivatives landed as case_media_variants rows.
        from app.map_models import CaseMediaVariantORM

        variants = (
            (
                await session.execute(
                    select(CaseMediaVariantORM).where(
                        CaseMediaVariantORM.media_asset_id == media.id
                    )
                )
            )
            .scalars()
            .all()
        )
        assert len(variants) == 3


async def test_run_video_job_without_ffmpeg_fails_with_code(db_url: str) -> None:
    source = b"video-bytes"
    storage = _FakeMediaStorage()
    await storage.put("case-1", "v-1", source, "video/mp4")
    factory = get_session_factory(db_url)
    async with factory() as session:
        await _mk_case(session)
        media, _ = await admit_story_media(
            session,
            case_id="case-1",
            tenant_id="company-1",
            client_media_id="v-1",
            media_kind="video",
            content_type="video/mp4",
            storage_ref="gs://fake/v-1.mp4",
            byte_length=len(source),
            sha256=sha256_hex(source),
        )
        jobs = await enqueue_story_media_jobs(session, media)
        transcode = next(job for job in jobs if job.kind == "video_transcode")
        job = await run_story_media_job(
            session,
            job_id=transcode.id,
            media_storage=storage,
            settings=_settings(),
            processors=_FakeProcessors(ffmpeg=False, ffprobe=False),
        )
        assert job.status == "failed"
        assert job.failure_code == "ffmpeg_unavailable"


# ---------------------------------------------------------------------------
# Projection / delivery / moderation apply
# ---------------------------------------------------------------------------


async def test_payload_omits_secret_and_storage_fields(db_url: str) -> None:
    factory = get_session_factory(db_url)
    async with factory() as session:
        await _mk_case(session)
        media, _ = await admit_story_media(
            session,
            case_id="case-1",
            tenant_id="company-1",
            client_media_id="photo-1",
            media_kind="photo",
            content_type="image/jpeg",
            storage_ref="gs://fake/photo-1.jpg",
            byte_length=10,
            sha256=sha256_hex(b"x" * 10),
            license_url="https://example.test/license",
        )
        payload = story_media_payload(
            media, media_storage=_FakeMediaStorage(), settings=_settings()
        )
        assert payload["client_media_id"] == "photo-1"
        assert "storage_ref" not in payload
        assert "sha256" not in payload
        assert payload["variants"] == []  # draft has no approved/public delivery


async def test_delivery_variants_authorized_route_until_approved(db_url: str) -> None:
    factory = get_session_factory(db_url)
    async with factory() as session:
        await _mk_case(session)
        media, _ = await admit_story_media(
            session,
            case_id="case-1",
            tenant_id="company-1",
            client_media_id="photo-1",
            media_kind="photo",
            content_type="image/jpeg",
            storage_ref="gs://fake/photo-1.jpg",
            byte_length=10,
            sha256=sha256_hex(b"x" * 10),
        )
        media.derivatives = ["src480"]
        storage = _FakeMediaStorage()
        variants = delivery_variants(media, media_storage=storage, settings=_settings())
        # Not approved yet: delivery stays behind the authorized route.
        assert variants[0]["url"].startswith("/api/cases/case-1/story-media/photo-1/variants/")
        assert variants[0]["cache_control"] == "private, no-store"


async def test_review_media_applies_decision(db_url: str) -> None:
    from app.community_moderation import ModerationActor

    factory = get_session_factory(db_url)
    async with factory() as session:
        await _mk_case(session)
        media, _ = await admit_story_media(
            session,
            case_id="case-1",
            tenant_id="company-1",
            client_media_id="photo-1",
            media_kind="photo",
            content_type="image/jpeg",
            storage_ref="gs://fake/photo-1.jpg",
            byte_length=10,
            sha256=sha256_hex(b"x" * 10),
        )
        actor = ModerationActor(staff_id="staff-1", role="moderator")
        decision, reviewed = await review_media(
            session, media_id=media.id, action="approve", actor=actor
        )
        assert decision.ok
        assert reviewed is not None
        assert reviewed.status == "approved"
        assert reviewed.moderated_by == "staff-1"


async def test_review_media_unknown_media_fails_closed(db_url: str) -> None:
    from app.community_moderation import ModerationActor

    factory = get_session_factory(db_url)
    async with factory() as session:
        await _mk_case(session)
        decision, reviewed = await review_media(
            session,
            media_id="missing",
            action="approve",
            actor=ModerationActor(staff_id="staff-1", role="moderator"),
        )
        assert not decision.ok
        assert reviewed is None


async def test_jobs_due_respects_terminal_rows(db_url: str) -> None:
    from app.story_media import jobs_due_for_processing

    factory = get_session_factory(db_url)
    async with factory() as session:
        await _mk_case(session)
        media, _ = await admit_story_media(
            session,
            case_id="case-1",
            tenant_id="company-1",
            client_media_id="v-1",
            media_kind="video",
            content_type="video/mp4",
            storage_ref="gs://fake/v-1.mp4",
            byte_length=10,
            sha256=sha256_hex(b"x" * 10),
        )
        jobs = await enqueue_story_media_jobs(session, media)
        due = await jobs_due_for_processing(session)
        assert {job.id for job in due} == {job.id for job in jobs}
        # Mark one terminal and confirm it is never revived.
        first = jobs[0]
        first.status = "succeeded"
        await session.commit()
        due = await jobs_due_for_processing(session)
        assert first.id not in {job.id for job in due}
