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
"""Additive durable schema for the immersive-map provider/admin control plane.

Task 12 of the safari-story plan. These tables are the *durable* surfaces only:
social/presence coordinates stay in ephemeral Redis and never land here. The
provider, layer, preset and asset tables extend ``app.story_models``' additive
map rows; scenes, media jobs/variants, dedicated GPS telemetry, community
memberships/consent, exclusion-zone policy versions, blocks/reports and the
coordinate-free security audit are new.

Case-owned rows (scenes, media jobs/variants, location samples, track
segments) are removed by ``CaseRepository.delete``; tenant control-plane rows
(provider configs, layers, presets, assets, safety records, audit) survive a
case deletion.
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


# ---------------------------------------------------------------------------
# Authored journey scenes (Task 12 durable surface; director playback is Task 16)
# ---------------------------------------------------------------------------


class JourneySceneORM(Base):
    """A private, versioned authored trip scene for one case.

    Camera geometry stored in ``config``/shots is private authorized content:
    it is served only on authenticated case routes and never logged or shared
    in public links. ``status`` follows draft → in_review → published → revoked;
    revocation is immediate for new reads and never rewrites history.
    """

    __tablename__ = "journey_scenes"
    __table_args__ = (
        UniqueConstraint("case_id", "scene_key", name="uq_journey_scenes_case_key"),
        Index("ix_journey_scenes_case_status", "case_id", "status"),
        CheckConstraint(
            "status IN ('draft', 'in_review', 'published', 'revoked')",
            name="ck_journey_scenes_status",
        ),
        CheckConstraint(
            "audience IN ('private', 'staff', 'community')",
            name="ck_journey_scenes_audience",
        ),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=_new_id)
    case_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("cases.id"), nullable=False, index=True
    )
    tenant_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    scene_key: Mapped[str] = mapped_column(String(128), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    source_revision: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="draft")
    audience: Mapped[str] = mapped_column(String(16), nullable=False, default="private")
    reviewer: Mapped[str | None] = mapped_column(String(255), nullable=True)
    config: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    """Bounded scene-level camera/layer intent. Private authorized content."""
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    published_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )


class JourneySceneShotORM(Base):
    """One ordered shot of an authored scene.

    Camera intent is validated against bounded ranges at the schema layer
    (``app.map_schema``); renderer adapters translate it per engine.
    """

    __tablename__ = "journey_scene_shots"
    __table_args__ = (
        UniqueConstraint("scene_id", "ordinal", name="uq_journey_scene_shots_ordinal"),
        Index("ix_journey_scene_shots_scene", "scene_id", "ordinal"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=_new_id)
    scene_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("journey_scenes.id"), nullable=False
    )
    ordinal: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    stop_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    title: Mapped[str | None] = mapped_column(String(255), nullable=True)
    camera_intent: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    layer_intent: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    media_asset_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    caption: Mapped[str | None] = mapped_column(Text, nullable=True)
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    provenance: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


# ---------------------------------------------------------------------------
# Real video pipeline durable surfaces (Task 12 schema only; workers are Task 17)
# ---------------------------------------------------------------------------


class MediaProcessingJobORM(Base):
    """One durable video processing job for a private case media asset.

    States: queued/running/ready/failed/rejected/canceled. Idempotent by
    ``request_key``; one active job per case at a time.
    """

    __tablename__ = "media_processing_jobs"
    __table_args__ = (
        UniqueConstraint("request_key", name="uq_media_processing_jobs_request_key"),
        Index("ix_media_processing_jobs_case_status", "case_id", "status"),
        Index(
            "uq_media_processing_jobs_case_active",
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
    media_asset_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    request_key: Mapped[str] = mapped_column(String(128), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="queued")
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    lease_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    failure_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    finished_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class CaseMediaVariantORM(Base):
    """A sanitized, case-private derivative of a media asset.

    Variants are never public catalogue media; delivery stays behind case
    authorization (Task 17). Poster/caption rows keep memoir compatibility.
    """

    __tablename__ = "case_media_variants"
    __table_args__ = (
        UniqueConstraint("media_asset_id", "variant", name="uq_case_media_variants_asset_variant"),
        Index("ix_case_media_variants_case", "case_id"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=_new_id)
    media_asset_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    case_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    variant: Mapped[str] = mapped_column(String(32), nullable=False)
    storage_ref: Mapped[str] = mapped_column(String(512), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="ready")
    duration_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


# ---------------------------------------------------------------------------
# Dedicated own-GPS telemetry (Task 12 schema only; recorder is Task 14)
# ---------------------------------------------------------------------------


class LocationSampleORM(Base):
    """One private own-GPS sample in dedicated storage (never case payload JSON).

    Private traveler telemetry, protected by case authorization. Social
    presence coordinates never enter this table — they live in ephemeral Redis
    only. Rows carry an expiry so retention stays bounded and revocable.
    """

    __tablename__ = "location_samples"
    __table_args__ = (
        UniqueConstraint("case_id", "sample_id", name="uq_location_samples_case_sample"),
        Index("ix_location_samples_case_captured", "case_id", "captured_at"),
        Index("ix_location_samples_expires", "expires_at"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=_new_id)
    case_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("cases.id"), nullable=False, index=True
    )
    sample_id: Mapped[str] = mapped_column(String(64), nullable=False)
    """Client-supplied UUID used for idempotent batch uploads."""
    participant_ref: Mapped[str | None] = mapped_column(String(128), nullable=True)
    source: Mapped[str] = mapped_column(String(32), nullable=False, default="own_gps")
    lat: Mapped[float] = mapped_column(Float, nullable=False)
    lng: Mapped[float] = mapped_column(Float, nullable=False)
    accuracy_m: Mapped[float | None] = mapped_column(Float, nullable=True)
    captured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class JourneyTrackSegmentORM(Base):
    """Consented replay-retention segment metadata over retained location samples.

    This is the separately approved lasting-replay consent surface — never
    populated from social presence. Coordinates stay in ``location_samples``;
    segments carry immutable source evidence metadata only.
    """

    __tablename__ = "journey_track_segments"
    __table_args__ = (
        UniqueConstraint("case_id", "ordinal", name="uq_journey_track_segments_case_ordinal"),
        Index("ix_journey_track_segments_case", "case_id"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=_new_id)
    case_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("cases.id"), nullable=False, index=True
    )
    consent_version_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    ordinal: Mapped[int] = mapped_column(Integer, nullable=False)
    starts_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    ends_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    sample_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    source_digest: Mapped[str | None] = mapped_column(String(64), nullable=True)
    retention_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


# ---------------------------------------------------------------------------
# Community membership / consent / safety (Task 12 schema; presence is Task 15)
# ---------------------------------------------------------------------------


class CommunityMembershipORM(Base):
    """Verified community participant for one tenant.

    ``participant_ref`` is opaque — never an email or document number. Adult
    eligibility is stored as a restricted status, not as evidence or traits.
    Unknown eligibility fails closed (``adult_status='unknown'``).
    """

    __tablename__ = "community_memberships"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "participant_ref", name="uq_community_memberships_tenant_ref"
        ),
        Index("ix_community_memberships_case", "case_id"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=_new_id)
    tenant_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("companies.id"), nullable=False, index=True
    )
    participant_ref: Mapped[str] = mapped_column(String(128), nullable=False)
    case_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    pseudonym: Mapped[str | None] = mapped_column(String(64), nullable=True)
    adult_status: Mapped[str] = mapped_column(String(16), nullable=False, default="unknown")
    """verified | unknown | excluded. Unknown fails closed."""
    verification_ref: Mapped[str | None] = mapped_column(String(255), nullable=True)
    """Opaque reference to verification evidence held by the approved process."""
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )


class CommunityConsentVersionORM(Base):
    """Append-only consent epoch for one membership and scope.

    Enabling 3D maps, GPS or a scene is never community consent: only rows here
    grant exact-presence participation, and a newer epoch always supersedes an
    older one. Withdrawal is a new epoch with ``status='withdrawn'``.
    """

    __tablename__ = "community_consent_versions"
    __table_args__ = (
        UniqueConstraint(
            "membership_id",
            "scope",
            "epoch",
            name="uq_community_consent_membership_scope_epoch",
        ),
        Index("ix_community_consent_versions_membership", "membership_id"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=_new_id)
    membership_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("community_memberships.id"), nullable=False
    )
    scope: Mapped[str] = mapped_column(String(32), nullable=False, default="exact_presence")
    epoch: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="granted")
    """granted | withdrawn. Anything else fails closed."""
    actor: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class ExclusionZonePolicyVersionORM(Base):
    """A versioned private exclusion-zone policy.

    References existing published ``ParkGeofenceVersionORM`` reserve boundaries
    and adds private suppression zones (lodges, sensitive wildlife areas) with
    a reviewed minimum buffer — a distinct private policy, never a competing
    park geometry source. Jurisdiction can tighten buffers, never weaken the
    platform minimum below ``MIN_EXCLUSION_BUFFER_M``.
    """

    __tablename__ = "exclusion_zone_policy_versions"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "name", "version", name="uq_exclusion_zone_policy_tenant_name_version"
        ),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=_new_id)
    tenant_id: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("companies.id"), nullable=True, index=True
    )
    """NULL = platform-wide policy applied to every tenant."""
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    policy: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    """Bounded: buffer_m, geofence_version_ids, zone labels. No coordinates."""
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")
    approved_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class CommunityBlockORM(Base):
    """A block between two community participants. Opaque references only."""

    __tablename__ = "community_blocks"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "actor_membership_id",
            "subject_membership_id",
            name="uq_community_blocks_pair",
        ),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=_new_id)
    tenant_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("companies.id"), nullable=False, index=True
    )
    actor_membership_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("community_memberships.id"), nullable=False
    )
    subject_membership_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("community_memberships.id"), nullable=False
    )
    reason: Mapped[str] = mapped_column(String(32), nullable=False, default="other")
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class CommunityReportORM(Base):
    """A moderation report. Binds opaque subject/session IDs — never a track."""

    __tablename__ = "community_reports"
    __table_args__ = (
        Index("ix_community_reports_tenant_status", "tenant_id", "status"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=_new_id)
    tenant_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("companies.id"), nullable=False, index=True
    )
    reporter_membership_id: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("community_memberships.id"), nullable=True
    )
    subject_ref: Mapped[str] = mapped_column(String(128), nullable=False)
    """Opaque participant/session/observation reference — no coordinates."""
    reason: Mapped[str] = mapped_column(String(32), nullable=False)
    detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="open")
    reviewed_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    resolution: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )


# ---------------------------------------------------------------------------
# Coordinate-free security audit
# ---------------------------------------------------------------------------


class MapSecurityAuditORM(Base):
    """Audit of provider/config/safety decisions.

    Records actor, action, object and bounded metadata — never coordinates,
    credentials or secret references in clear. Security access audit stays in
    this restricted store, separate from ordinary product telemetry.
    """

    __tablename__ = "map_security_audit"
    __table_args__ = (
        Index("ix_map_security_audit_tenant_created", "tenant_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=_new_id)
    tenant_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    actor: Mapped[str | None] = mapped_column(String(255), nullable=True)
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    object_type: Mapped[str] = mapped_column(String(32), nullable=False)
    object_id: Mapped[str] = mapped_column(String(255), nullable=False)
    detail: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    config_revision: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


__all__ = [
    "CaseMediaVariantORM",
    "CommunityBlockORM",
    "CommunityConsentVersionORM",
    "CommunityMembershipORM",
    "CommunityReportORM",
    "ExclusionZonePolicyVersionORM",
    "JourneySceneORM",
    "JourneySceneShotORM",
    "LocationSampleORM",
    "MapSecurityAuditORM",
    "MediaProcessingJobORM",
]
