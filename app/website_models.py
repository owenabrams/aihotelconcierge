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
"""SQLAlchemy ORM models for the tenant-scoped Website CMS.

Mirrors the explicit-column style of ``app/admin_models.py``: every field is a
queryable column rather than a single JSON ``payload`` blob. Import this module
from ``app/db.py`` and ``alembic/env.py`` so both ``create_all_tables()`` and
Alembic autogenerate see the tables. Index definitions must stay byte-for-byte
consistent with ``alembic/versions/20260917_01_website_cms.py`` because the
migration tests compare migration output against this metadata.
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.state_schema import Base


def _utcnow() -> datetime:
    """Timezone-aware UTC now, used for all timestamp defaults/onupdates."""
    return datetime.now(timezone.utc)


class WebsiteLandingRevisionORM(Base):
    """One versioned landing-content row for a company (draft or published)."""

    __tablename__ = "website_landing_revisions"
    __table_args__ = (
        Index("ix_website_landing_revisions_company_status", "company_id", "status"),
        Index("ix_website_landing_revisions_company_version", "company_id", "version", unique=True),
        Index(
            "ux_website_landing_revisions_one_draft",
            "company_id",
            unique=True,
            postgresql_where=text("status = 'draft'"),
            sqlite_where=text("status = 'draft'"),
        ),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    company_id: Mapped[str] = mapped_column(String(64), ForeignKey("companies.id"), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    content: Mapped[dict] = mapped_column(JSON, nullable=False)
    row_version: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    change_note: Mapped[str | None] = mapped_column(String(500), nullable=True)
    publish_requested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    publish_requested_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    published_by: Mapped[str | None] = mapped_column(String(255), nullable=True)


class WebsiteMediaORM(Base):
    """A website media object and its generated rendition storage keys.

    Table and ORM are created in Phase 1 so the migration is complete; the
    upload/serving pipeline lands in Phase 2.
    """

    __tablename__ = "website_media"
    __table_args__ = (
        Index("ix_website_media_company_kind", "company_id", "kind"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    company_id: Mapped[str] = mapped_column(String(64), ForeignKey("companies.id"), nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(100), nullable=False)
    byte_size: Mapped[int] = mapped_column(Integer, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    width: Mapped[int | None] = mapped_column(Integer, nullable=True)
    height: Mapped[int | None] = mapped_column(Integer, nullable=True)
    renditions: Mapped[dict] = mapped_column(JSON, nullable=False)
    alt_text: Mapped[str | None] = mapped_column(String(512), nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class WebsiteGoogleSyncORM(Base):
    """Per-company Google Places review sync state and last-good snapshot."""

    __tablename__ = "website_google_sync"

    company_id: Mapped[str] = mapped_column(String(64), ForeignKey("companies.id"), primary_key=True)
    place_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    live_rating: Mapped[float | None] = mapped_column(Float, nullable=True)
    live_review_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    latest_reviews: Mapped[list | None] = mapped_column(JSON, nullable=True)
    sync_status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    last_error: Mapped[str | None] = mapped_column(String(2000), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False
    )


__all__ = [
    "WebsiteGoogleSyncORM",
    "WebsiteLandingRevisionORM",
    "WebsiteMediaORM",
]
