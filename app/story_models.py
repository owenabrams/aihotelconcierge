"""Durable, case-scoped safari story records.

These tables deliberately keep threads, editions, jobs, progress and ratings out
of ``cases.payload``.  The payload can carry small summary mirrors later, but it
is never the source of truth for a conversation, a route, or an artifact.
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.state_schema import Base, _new_id


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class CampfireTurnORM(Base):
    __tablename__ = "campfire_turns"
    __table_args__ = (
        UniqueConstraint("case_id", "client_turn_id", name="uq_campfire_turns_case_client"),
        Index(
            "uq_campfire_turns_case_active",
            "case_id",
            unique=True,
            sqlite_where=text("status IN ('accepted', 'running')"),
            postgresql_where=text("status IN ('accepted', 'running')"),
        ),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=_new_id)
    case_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("cases.id"), nullable=False, index=True
    )
    tenant_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    client_turn_id: Mapped[str] = mapped_column(String(128), nullable=False)
    request_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="accepted")
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    lease_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )


class CampfireMessageORM(Base):
    __tablename__ = "campfire_messages"
    __table_args__ = (
        UniqueConstraint(
            "turn_id", "role", "ordinal", name="uq_campfire_messages_turn_role_ordinal"
        ),
        UniqueConstraint("case_id", "prompt_id", name="uq_campfire_messages_case_prompt"),
        Index("ix_campfire_messages_case_created", "case_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=_new_id)
    case_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("cases.id"), nullable=False, index=True
    )
    turn_id: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("campfire_turns.id"), nullable=True, index=True
    )
    ordinal: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    reviewed_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    attachment_ids: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    stop_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    prompt_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="final")
    include_in_memoir: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    inclusion_revision: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    card_hidden: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    source_event_id: Mapped[str | None] = mapped_column(String(64), nullable=True, unique=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )


class MemoirEditionORM(Base):
    __tablename__ = "memoir_editions"
    __table_args__ = (
        UniqueConstraint("case_id", "version", name="uq_memoir_editions_case_version"),
        UniqueConstraint(
            "case_id", "source_revision", "source_purpose", name="uq_memoir_editions_source"
        ),
        Index("ix_memoir_editions_case_generated", "case_id", "generated_at"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=_new_id)
    case_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("cases.id"), nullable=False, index=True
    )
    tenant_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    source_revision: Mapped[str] = mapped_column(String(64), nullable=False)
    source_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    source_purpose: Mapped[str] = mapped_column(String(32), nullable=False, default="memoir")
    schema_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    html_artifact_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    pdf_artifact_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    preview_artifact_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    generated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completeness: Mapped[str] = mapped_column(String(32), nullable=False, default="unknown")
    completeness_reasons: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    provenance_summary: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    is_current: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class MemoirJobORM(Base):
    __tablename__ = "memoir_jobs"
    __table_args__ = (
        UniqueConstraint("request_key", name="uq_memoir_jobs_request_key"),
        Index("ix_memoir_jobs_case_status", "case_id", "status"),
        Index(
            "uq_memoir_jobs_case_active",
            "case_id",
            unique=True,
            sqlite_where=text("status IN ('queued', 'running')"),
            postgresql_where=text("status IN ('queued', 'running')"),
        ),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=_new_id)
    case_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("cases.id"), nullable=False, index=True
    )
    source_revision: Mapped[str] = mapped_column(String(64), nullable=False)
    # Canonical, sanitized source captured at admission. Workers must never
    # reconstruct a requested edition from mutable case state.
    source_snapshot: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    request_key: Mapped[str] = mapped_column(String(128), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="queued")
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    enqueue_attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    next_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    lease_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    failure_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    edition_id: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("memoir_editions.id"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class CaseStoryProgressORM(Base):
    __tablename__ = "case_story_progress"

    case_id: Mapped[str] = mapped_column(String(64), ForeignKey("cases.id"), primary_key=True)
    last_stop_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    replay_completed_revision: Mapped[str | None] = mapped_column(String(64), nullable=True)
    previewed_edition_id: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("memoir_editions.id"), nullable=True
    )
    reflection_dismissed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    reflection_snoozed_until: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )


class CaseRatingORM(Base):
    __tablename__ = "case_ratings"
    __table_args__ = (CheckConstraint("stars >= 1 AND stars <= 5", name="ck_case_ratings_stars"),)

    case_id: Mapped[str] = mapped_column(String(64), ForeignKey("cases.id"), primary_key=True)
    stars: Mapped[int] = mapped_column(Integer, nullable=False)
    comment: Mapped[str | None] = mapped_column(String(500), nullable=True)
    route_consent: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    original_submission_event_id: Mapped[str] = mapped_column(
        String(64), nullable=False, unique=True
    )
    submitted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class JourneyReplayORM(Base):
    """Immutable replay source snapshot; display geometry stays in authorized reads."""

    __tablename__ = "journey_replays"
    __table_args__ = (
        UniqueConstraint("case_id", "source_revision", name="uq_journey_replays_case_source"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=_new_id)
    case_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("cases.id"), nullable=False, index=True
    )
    source_revision: Mapped[str] = mapped_column(String(64), nullable=False)
    schema_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    source_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="draft")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class JourneyReplayShotORM(Base):
    """Renderer-neutral, private shot records. Camera intent is never public URL data."""

    __tablename__ = "journey_replay_shots"
    __table_args__ = (
        UniqueConstraint("replay_id", "ordinal", name="uq_journey_replay_shots_ordinal"),
        Index("ix_journey_replay_shots_replay", "replay_id", "ordinal"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=_new_id)
    replay_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("journey_replays.id"), nullable=False
    )
    ordinal: Mapped[int] = mapped_column(Integer, nullable=False)
    stop_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    camera_intent: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    source_refs: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class MapProviderConfigORM(Base):
    __tablename__ = "map_provider_configs"
    __table_args__ = (
        UniqueConstraint("scope", "tenant_id", "provider_id", name="uq_map_provider_config_scope"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=_new_id)
    scope: Mapped[str] = mapped_column(String(16), nullable=False, default="tenant")
    tenant_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    provider_id: Mapped[str] = mapped_column(String(64), nullable=False)
    precedence: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    secret_reference: Mapped[str | None] = mapped_column(String(512), nullable=True)
    approved_endpoints: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    entitlement_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="unconfigured"
    )
    budget_config: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    config_revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    updated_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )
    # Probe bookkeeping (immersive-map Task 12). Failures are stored redacted —
    # never a provider-error URL or credential material. Appended last so the
    # additive ALTER in 20260924_02_immersive_maps keeps physical order parity.
    last_probe_status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    """ok | invalid_reference | probe_failed — redacted category only."""
    last_probe_detail: Mapped[str | None] = mapped_column(String(500), nullable=True)
    last_probe_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class MapLayerConfigORM(Base):
    __tablename__ = "map_layer_configs"
    __table_args__ = (
        UniqueConstraint("tenant_id", "layer_id", name="uq_map_layer_config_tenant_layer"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=_new_id)
    tenant_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    layer_id: Mapped[str] = mapped_column(String(64), nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    config: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )


class MapVisualPresetORM(Base):
    __tablename__ = "map_visual_presets"
    __table_args__ = (
        UniqueConstraint("tenant_id", "preset_id", name="uq_map_visual_preset_tenant_preset"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=_new_id)
    tenant_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    preset_id: Mapped[str] = mapped_column(String(64), nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    values: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )


class MapAssetRegistryORM(Base):
    __tablename__ = "map_asset_registry"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=_new_id)
    tenant_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    asset_type: Mapped[str] = mapped_column(String(32), nullable=False)
    storage_ref: Mapped[str] = mapped_column(String(512), nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    license_url: Mapped[str] = mapped_column(String(2048), nullable=False)
    rights: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    asset_metadata: Mapped[dict] = mapped_column("metadata", JSON, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="draft")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class StoryBackfillCheckpointORM(Base):
    __tablename__ = "story_backfill_checkpoints"

    name: Mapped[str] = mapped_column(String(64), primary_key=True)
    last_case_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    counts: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )


# ---------------------------------------------------------------------------
# Story media pipeline (Task 17): source media + durable processing jobs
# ---------------------------------------------------------------------------


class StoryMediaORM(Base):
    """A private case-owned photo/video admitted through the media pipeline.

    ``status`` fails closed: uploads default to ``draft`` and are never
    publicly delivered until a moderator approves them. ``storage_ref`` is the
    source object key/location owned by ``app/adapters/media.py``; derivatives
    and the poster are separate rows in ``CaseMediaVariantORM`` referenced from
    ``derivatives`` / ``poster_ref``. Rights/license/caption metadata live here
    so publication decisions are auditable without the object bytes.
    """

    __tablename__ = "story_media"
    __table_args__ = (
        UniqueConstraint("case_id", "client_media_id", name="uq_story_media_case_client_media"),
        Index("ix_story_media_case_status", "case_id", "status"),
        CheckConstraint("media_kind IN ('photo', 'video')", name="ck_story_media_kind"),
        CheckConstraint(
            "status IN ('draft', 'moderating', 'approved', 'rejected')",
            name="ck_story_media_status",
        ),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=_new_id)
    case_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("cases.id"), nullable=False, index=True
    )
    tenant_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    client_media_id: Mapped[str] = mapped_column(String(64), nullable=False)
    media_kind: Mapped[str] = mapped_column(String(16), nullable=False)
    content_type: Mapped[str] = mapped_column(String(128), nullable=False)
    storage_ref: Mapped[str] = mapped_column(String(512), nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    byte_length: Mapped[int] = mapped_column(Integer, nullable=False)
    width: Mapped[int | None] = mapped_column(Integer, nullable=True)
    height: Mapped[int | None] = mapped_column(Integer, nullable=True)
    duration_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="draft")
    license_url: Mapped[str | None] = mapped_column(String(2048), nullable=True)
    rights: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    caption: Mapped[str | None] = mapped_column(Text, nullable=True)
    poster_ref: Mapped[str | None] = mapped_column(String(64), nullable=True)
    derivatives: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    moderated_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    moderated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    moderation_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )


# The five processing stages admitted as durable claim jobs. Poster/captions
# are separate jobs for videos so a poster or transcript failure never blocks
# transcoding (and they update disjoint media columns, so no lost updates).
STORY_MEDIA_JOB_KINDS: tuple[str, ...] = (
    "photo_derivatives",
    "video_transcode",
    "poster_frame",
    "captions",
)


class StoryMediaJobORM(Base):
    """One durable media-processing job, mirroring ``MemoirJobORM``.

    Workers claim the row with a conditional update (status + attempt_count +
    lease), run the processor, then mark succeeded/failed. Idempotent by
    ``request_key``; terminal rows are never revived.
    """

    __tablename__ = "story_media_jobs"
    __table_args__ = (
        UniqueConstraint("request_key", name="uq_story_media_jobs_request_key"),
        Index("ix_story_media_jobs_media_status", "media_id", "status"),
        Index("ix_story_media_jobs_due", "status", "next_attempt_at"),
        CheckConstraint(
            "kind IN ('photo_derivatives', 'video_transcode', 'poster_frame', 'captions')",
            name="ck_story_media_jobs_kind",
        ),
        CheckConstraint(
            "status IN ('queued', 'running', 'succeeded', 'failed')",
            name="ck_story_media_jobs_status",
        ),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=_new_id)
    media_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("story_media.id"), nullable=False, index=True
    )
    case_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("cases.id"), nullable=False, index=True
    )
    request_key: Mapped[str] = mapped_column(String(128), nullable=False)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="queued")
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    enqueue_attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    next_attempt_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    lease_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    failure_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
