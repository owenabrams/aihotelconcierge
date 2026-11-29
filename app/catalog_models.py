"""Forward-only, tenant-owned catalogue publication models.

These tables intentionally do not replace ``PointOfInterestORM``.  The old
row remains a compatibility read projection while curators work against the
versioned catalogue aggregate defined here.  Tourist sightings continue to
live in ``SafariCase.sightings`` and never enter this workflow.
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Index, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.state_schema import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class ParkORM(Base):
    __tablename__ = "catalog_parks"
    __table_args__ = (UniqueConstraint("company_id", "slug", name="uq_catalog_parks_company_slug"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    company_id: Mapped[str] = mapped_column(String(64), ForeignKey("companies.id"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    slug: Mapped[str] = mapped_column(String(100), nullable=False)
    country: Mapped[str | None] = mapped_column(String(64), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow)


class ParkGeofenceVersionORM(Base):
    __tablename__ = "catalog_park_geofence_versions"
    __table_args__ = (
        UniqueConstraint("park_id", "version", name="uq_catalog_geofence_park_version"),
        Index("ix_catalog_geofence_park_status", "park_id", "status"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    company_id: Mapped[str] = mapped_column(String(64), ForeignKey("companies.id"), nullable=False, index=True)
    park_id: Mapped[str] = mapped_column(String(64), ForeignKey("catalog_parks.id"), nullable=False, index=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    geometry: Mapped[dict] = mapped_column(JSON, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="draft")
    created_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class CatalogPoiORM(Base):
    __tablename__ = "catalog_pois"
    __table_args__ = (
        Index("ix_catalog_pois_company_status", "company_id", "status"),
        Index("ix_catalog_pois_company_park", "company_id", "park_id"),
        Index("ix_catalog_pois_duplicate_lookup", "company_id", "park_id", "normalized_name"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    company_id: Mapped[str] = mapped_column(String(64), ForeignKey("companies.id"), nullable=False, index=True)
    park_id: Mapped[str | None] = mapped_column(String(64), ForeignKey("catalog_parks.id"), nullable=True)
    geofence_version_id: Mapped[str | None] = mapped_column(String(64), ForeignKey("catalog_park_geofence_versions.id"), nullable=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    normalized_name: Mapped[str] = mapped_column(String(255), nullable=False)
    category_slug: Mapped[str] = mapped_column(String(64), nullable=False)
    description: Mapped[str | None] = mapped_column(String(4000), nullable=True)
    tags: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    location: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    location_precision: Mapped[str] = mapped_column(String(32), nullable=False, default="exact")
    safety_radius_m: Mapped[float | None] = mapped_column(Float, nullable=True)
    is_sensitive: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    provenance: Mapped[str] = mapped_column(String(32), nullable=False, default="operator")
    species_slugs: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="draft")
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    scheduled_for: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow)


class CatalogEventORM(Base):
    __tablename__ = "catalog_events"
    __table_args__ = (
        Index("ix_catalog_events_company_status", "company_id", "status"),
        Index("ix_catalog_events_company_park", "company_id", "park_id"),
        Index("ix_catalog_events_window", "company_id", "starts_at", "ends_at"),
        Index("ix_catalog_events_duplicate_lookup", "company_id", "park_id", "normalized_name"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    company_id: Mapped[str] = mapped_column(String(64), ForeignKey("companies.id"), nullable=False, index=True)
    park_id: Mapped[str | None] = mapped_column(String(64), ForeignKey("catalog_parks.id"), nullable=True)
    geofence_version_id: Mapped[str | None] = mapped_column(String(64), ForeignKey("catalog_park_geofence_versions.id"), nullable=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    normalized_name: Mapped[str] = mapped_column(String(255), nullable=False)
    category_slug: Mapped[str] = mapped_column(String(64), nullable=False, default="event")
    description: Mapped[str | None] = mapped_column(String(4000), nullable=True)
    tags: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    location: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    location_precision: Mapped[str] = mapped_column(String(32), nullable=False, default="exact")
    safety_radius_m: Mapped[float | None] = mapped_column(Float, nullable=True)
    is_sensitive: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    provenance: Mapped[str] = mapped_column(String(32), nullable=False, default="operator")
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="draft")
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    scheduled_for: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow)


class CatalogNoticeORM(Base):
    """Operator-posted safety notice (urgency-coded, optionally expiring).

    Shares the curated publication lifecycle and privacy projection fields with
    ``CatalogPoiORM`` (park scoping, location precision, sensitivity) but adds
    an ``urgency`` level (info/warning/danger) and an optional ``expires_at``
    after which ``publish_due()`` auto-archives it. Notices are not wildlife
    POIs, so they carry no ``species_slugs`` or ``safety_radius_m``.
    """

    __tablename__ = "catalog_notices"
    __table_args__ = (
        Index("ix_catalog_notices_company_status", "company_id", "status"),
        Index("ix_catalog_notices_company_park", "company_id", "park_id"),
        Index("ix_catalog_notices_duplicate_lookup", "company_id", "park_id", "normalized_name"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    company_id: Mapped[str] = mapped_column(String(64), ForeignKey("companies.id"), nullable=False, index=True)
    park_id: Mapped[str | None] = mapped_column(String(64), ForeignKey("catalog_parks.id"), nullable=True)
    geofence_version_id: Mapped[str | None] = mapped_column(String(64), ForeignKey("catalog_park_geofence_versions.id"), nullable=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    normalized_name: Mapped[str] = mapped_column(String(255), nullable=False)
    category_slug: Mapped[str] = mapped_column(String(64), nullable=False, default="notice")
    description: Mapped[str | None] = mapped_column(String(4000), nullable=True)
    tags: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    location: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    location_precision: Mapped[str] = mapped_column(String(32), nullable=False, default="exact")
    is_sensitive: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    provenance: Mapped[str] = mapped_column(String(32), nullable=False, default="operator")
    urgency: Mapped[str] = mapped_column(String(16), nullable=False, default="info")
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="draft")
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    scheduled_for: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow)


class CatalogRevisionORM(Base):
    __tablename__ = "catalog_revisions"
    __table_args__ = (
        UniqueConstraint("entity_type", "entity_id", "sequence", name="uq_catalog_revisions_entity_sequence"),
        Index("ix_catalog_revisions_company_entity", "company_id", "entity_type", "entity_id"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    company_id: Mapped[str] = mapped_column(String(64), ForeignKey("companies.id"), nullable=False, index=True)
    entity_type: Mapped[str] = mapped_column(String(32), nullable=False)
    entity_id: Mapped[str] = mapped_column(String(64), nullable=False)
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    action: Mapped[str] = mapped_column(String(32), nullable=False)
    snapshot: Mapped[dict] = mapped_column(JSON, nullable=False)
    created_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)


class MediaObjectORM(Base):
    __tablename__ = "catalog_media_objects"
    __table_args__ = (UniqueConstraint("company_id", "checksum_sha256", name="uq_catalog_media_company_checksum"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    company_id: Mapped[str] = mapped_column(String(64), ForeignKey("companies.id"), nullable=False, index=True)
    source_media_asset_id: Mapped[str] = mapped_column(String(64), ForeignKey("media_assets.id"), nullable=False, index=True)
    storage_key: Mapped[str] = mapped_column(String(2048), nullable=False)
    media_type: Mapped[str] = mapped_column(String(100), nullable=False)
    byte_size: Mapped[int] = mapped_column(Integer, nullable=False)
    checksum_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    source: Mapped[str | None] = mapped_column(String(255), nullable=True)
    creator: Mapped[str | None] = mapped_column(String(255), nullable=True)
    license: Mapped[str | None] = mapped_column(String(255), nullable=True)
    credit: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    moderation_status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")
    created_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    approved_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)


class MediaRenditionORM(Base):
    __tablename__ = "catalog_media_renditions"
    __table_args__ = (UniqueConstraint("media_object_id", "kind", name="uq_catalog_rendition_object_kind"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    media_object_id: Mapped[str] = mapped_column(String(64), ForeignKey("catalog_media_objects.id"), nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    storage_key: Mapped[str] = mapped_column(String(2048), nullable=False)
    width: Mapped[int | None] = mapped_column(Integer, nullable=True)
    height: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)


class CatalogMediaLinkORM(Base):
    __tablename__ = "catalog_media_links"
    __table_args__ = (
        UniqueConstraint("entity_type", "entity_id", "media_object_id", name="uq_catalog_media_entity_object"),
        Index("ix_catalog_media_links_entity_order", "company_id", "entity_type", "entity_id", "sort_order"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    company_id: Mapped[str] = mapped_column(String(64), ForeignKey("companies.id"), nullable=False, index=True)
    entity_type: Mapped[str] = mapped_column(String(32), nullable=False)
    entity_id: Mapped[str] = mapped_column(String(64), nullable=False)
    media_object_id: Mapped[str] = mapped_column(String(64), ForeignKey("catalog_media_objects.id"), nullable=False)
    is_primary: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    focal_point: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    crop: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    alt_text: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    caption: Mapped[str | None] = mapped_column(String(2000), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)


class CatalogAuditORM(Base):
    __tablename__ = "catalog_audit_log"
    __table_args__ = (Index("ix_catalog_audit_entity", "company_id", "entity_type", "entity_id", "created_at"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    company_id: Mapped[str] = mapped_column(String(64), ForeignKey("companies.id"), nullable=False, index=True)
    entity_type: Mapped[str] = mapped_column(String(32), nullable=False)
    entity_id: Mapped[str] = mapped_column(String(64), nullable=False)
    action: Mapped[str] = mapped_column(String(32), nullable=False)
    actor_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    detail: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)
