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
"""Durable schema for live community presence (Task 15).

Policy boundary lives in ``app.community_moderation``; these tables are the
*durable* surfaces that policy reads and writes. Active coordinates are
ephemeral: they live either in Redis GEO or, when ``Settings.REDIS_URL`` is
unset, in short-lived Postgres rows purged after ``Settings.PRESENCE_TTL_SECONDS``.
Coordinates are never written to logs, URLs, share cards, or analytics.

Table tour:
- ``presence_memberships`` — one row per (tenant, reserve, participant). Holds
  the exact-location consent state, consent epoch, pseudonym and restricted
  eligibility (``adult_status`` / ``booking_active`` / ``suspended_until``).
- ``presence_active`` — ephemeral heartbeat rows keyed by community + member.
  ``hidden`` honours the emergency hide (and admin hide); ``expires_at`` is the
  short TTL that the store family purges.
- ``presence_blocks`` — symmetric-blocks analog; pairs are stored one row per
  (blocker, blocked) and mirrored on write so lookups stay cheap.
- ``presence_exclusion_zones`` — server-side lodge / private-site /
  sensitive-wildlife exclusion circles; anyone inside a zone is suppressed
  from nearby visibility. Bounded (center + radius + label) on purpose — no
  arbitrary polygons or raw coordinates beyond a single center.
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.state_schema import Base, _new_id


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


ADULT_STATUSES = ("unknown", "verified", "minor", "vulnerable", "excluded")


class PresenceMembershipORM(Base):
    """Exact-location presence consent + identity for one participant.

    ``participant_ref`` is an opaque, non-personally-identifiable reference to
    the authenticated actor; identities surface only as ``pseudonym``. Consent
    is separate from private specialist tracking: opt-in advances ``consent_epoch``
    via ``community_moderation.next_consent_epoch``, and revoke advances it again
    so any already-issued presence tickets become stale.
    """

    __tablename__ = "presence_memberships"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "reserve_id",
            "participant_ref",
            name="uq_presence_memberships_tenant_reserve_ref",
        ),
        Index("ix_presence_memberships_tenant_reserve", "tenant_id", "reserve_id"),
        CheckConstraint(
            "adult_status IN ('unknown', 'verified', 'minor', 'vulnerable', 'excluded')",
            name="ck_presence_memberships_adult_status",
        ),
        CheckConstraint(
            "status IN ('active', 'revoked')",
            name="ck_presence_memberships_status",
        ),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=_new_id)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    reserve_id: Mapped[str] = mapped_column(String(64), nullable=False)
    operator_id: Mapped[str] = mapped_column(String(64), nullable=False)
    account_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    participant_ref: Mapped[str] = mapped_column(String(128), nullable=False)
    pseudonym: Mapped[str] = mapped_column(String(64), nullable=False)
    adult_status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="unknown"
    )
    booking_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    consent_epoch: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")
    window_start: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    window_end: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    suspended_until: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    emergency_hidden: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    emergency_hidden_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )


class PresenceActiveORM(Base):
    """Ephemeral heartbeat row for one member in one community."""

    __tablename__ = "presence_active"
    __table_args__ = (
        UniqueConstraint(
            "community_key",
            "membership_id",
            name="uq_presence_active_key_member",
        ),
        Index("ix_presence_active_key_hidden", "community_key", "hidden"),
        Index("ix_presence_active_expires", "expires_at"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=_new_id)
    community_key: Mapped[str] = mapped_column(String(140), nullable=False, index=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    reserve_id: Mapped[str] = mapped_column(String(64), nullable=False)
    membership_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("presence_memberships.id"), nullable=False
    )
    pseudonym: Mapped[str] = mapped_column(String(64), nullable=False)
    lat: Mapped[float] = mapped_column(Float, nullable=False)
    lng: Mapped[float] = mapped_column(Float, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    hidden: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )


class PresenceBlockORM(Base):
    """One directional block between two presence memberships.

    ``blocks_prevent_visibility`` in ``app.community_moderation`` treats blocks
    as symmetric; the repository mirrors each (a,b) pair as (b,a) on write so a
    single indexed lookup clears both directions.
    """

    __tablename__ = "presence_blocks"
    __table_args__ = (
        UniqueConstraint(
            "blocker_membership_id",
            "blocked_membership_id",
            name="uq_presence_blocks_pair",
        ),
        Index("ix_presence_blocks_blocked", "blocked_membership_id"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=_new_id)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    blocker_membership_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("presence_memberships.id"), nullable=False
    )
    blocked_membership_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("presence_memberships.id"), nullable=False
    )
    reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class PresenceExclusionZoneORM(Base):
    """Server-side lodge / private-site / sensitive-wildlife exclusion circle.

    ``tenant_id IS NULL`` means a platform-wide zone; ``active=False`` retires
    it without deleting history. A member (or a would-be contact) whose
    coordinates fall inside an active zone is suppressed from nearby visibility.
    """

    __tablename__ = "presence_exclusion_zones"
    __table_args__ = (
        CheckConstraint(
            "category IN ('lodge', 'private_site', 'sensitive_wildlife')",
            name="ck_presence_exclusion_zones_category",
        ),
        Index("ix_presence_exclusion_zones_tenant_active", "tenant_id", "active"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=_new_id)
    tenant_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    label: Mapped[str] = mapped_column(String(128), nullable=False)
    category: Mapped[str] = mapped_column(String(32), nullable=False, default="lodge")
    lat: Mapped[float] = mapped_column(Float, nullable=False)
    lng: Mapped[float] = mapped_column(Float, nullable=False)
    radius_m: Mapped[float] = mapped_column(Float, nullable=False, default=250.0)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
