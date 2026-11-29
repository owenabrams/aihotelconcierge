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
"""Tenant-scoped persistence commands for the Website CMS content system."""

from __future__ import annotations

import json
import re
import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.website_models import WebsiteLandingRevisionORM, WebsiteMediaORM

# Matches the internal root-relative media reference the renderer/schema emit:
# ``/api/landing/media/<32-hex-id>/<variant>``.
_MEDIA_ID_IN_REF_RE = re.compile(r"/api/landing/media/([a-f0-9]{32})/")


def _id() -> str:
    return uuid.uuid4().hex


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class WebsiteNotFound(Exception):
    """Raised when a tenant-scoped website row cannot be found."""


class WebsiteDraftConflict(Exception):
    """A safe domain error for stale draft ETags."""


class WebsiteValidationError(Exception):
    """Raised when stored content fails re-validation before publish."""


class WebsiteForbidden(Exception):
    """Raised when a caller lacks the scope to make the requested change."""


class WebsiteRepository:
    """Low-level tenant-scoped CRUD; callers own transaction boundaries."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_draft(self, company_id: str) -> WebsiteLandingRevisionORM | None:
        result = await self._session.execute(
            select(WebsiteLandingRevisionORM).where(
                WebsiteLandingRevisionORM.company_id == company_id,
                WebsiteLandingRevisionORM.status == "draft",
            )
        )
        return result.scalar_one_or_none()

    async def get_published(self, company_id: str) -> WebsiteLandingRevisionORM | None:
        result = await self._session.execute(
            select(WebsiteLandingRevisionORM)
            .where(
                WebsiteLandingRevisionORM.company_id == company_id,
                WebsiteLandingRevisionORM.status == "published",
            )
            .order_by(WebsiteLandingRevisionORM.version.desc())
            .limit(1)
        )
        return result.scalar_one_or_none()

    async def get_revision(self, company_id: str, version: int) -> WebsiteLandingRevisionORM | None:
        result = await self._session.execute(
            select(WebsiteLandingRevisionORM).where(
                WebsiteLandingRevisionORM.company_id == company_id,
                WebsiteLandingRevisionORM.version == version,
            )
        )
        return result.scalar_one_or_none()

    async def list_revisions(self, company_id: str) -> list[WebsiteLandingRevisionORM]:
        result = await self._session.execute(
            select(WebsiteLandingRevisionORM)
            .where(WebsiteLandingRevisionORM.company_id == company_id)
            .order_by(WebsiteLandingRevisionORM.version.desc())
        )
        return list(result.scalars())

    async def next_version(self, company_id: str) -> int:
        result = await self._session.execute(
            select(func.max(WebsiteLandingRevisionORM.version)).where(
                WebsiteLandingRevisionORM.company_id == company_id
            )
        )
        return (result.scalar_one_or_none() or 0) + 1

    async def create_row(
        self,
        *,
        company_id: str,
        version: int,
        status: str,
        content: dict[str, Any],
        row_version: int = 0,
        change_note: str | None = None,
        created_by: str | None = None,
        publish_requested_at: datetime | None = None,
        publish_requested_by: str | None = None,
        published_at: datetime | None = None,
        published_by: str | None = None,
    ) -> WebsiteLandingRevisionORM:
        row = WebsiteLandingRevisionORM(
            id=_id(),
            company_id=company_id,
            version=version,
            status=status,
            content=content,
            row_version=row_version,
            change_note=change_note,
            created_by=created_by,
            publish_requested_at=publish_requested_at,
            publish_requested_by=publish_requested_by,
            published_at=published_at,
            published_by=published_by,
        )
        self._session.add(row)
        return row

    async def save_draft_content(
        self, company_id: str, expected_row_version: int, content: dict[str, Any]
    ) -> WebsiteLandingRevisionORM:
        result = await self._session.execute(
            update(WebsiteLandingRevisionORM)
            .where(
                WebsiteLandingRevisionORM.company_id == company_id,
                WebsiteLandingRevisionORM.status == "draft",
                WebsiteLandingRevisionORM.row_version == expected_row_version,
            )
            .values(content=content, row_version=expected_row_version + 1)
        )
        if result.rowcount != 1:
            existing = await self.get_draft(company_id)
            if existing is None:
                raise WebsiteNotFound("website draft does not exist in this tenant")
            raise WebsiteDraftConflict("draft ETag does not match the current row version")
        saved = await self.get_draft(company_id)
        assert saved is not None
        return saved

    async def archive_status(self, company_id: str, status: str) -> None:
        await self._session.execute(
            update(WebsiteLandingRevisionORM)
            .where(
                WebsiteLandingRevisionORM.company_id == company_id,
                WebsiteLandingRevisionORM.status == status,
            )
            .values(status="archived")
        )

    async def archive_versions_above(self, company_id: str, version: int, *, exclude_id: str | None = None) -> None:
        statement = (
            update(WebsiteLandingRevisionORM)
            .where(
                WebsiteLandingRevisionORM.company_id == company_id,
                WebsiteLandingRevisionORM.version > version,
            )
            .values(status="archived")
        )
        if exclude_id is not None:
            statement = statement.where(WebsiteLandingRevisionORM.id != exclude_id)
        await self._session.execute(statement)

    async def get_media(self, media_id: str) -> WebsiteMediaORM | None:
        """Fetch a single media row by its public id (any company)."""
        result = await self._session.execute(
            select(WebsiteMediaORM).where(WebsiteMediaORM.id == media_id)
        )
        return result.scalar_one_or_none()

    async def list_media(
        self,
        company_id: str,
        *,
        kind: str | None = None,
        include_inactive: bool = False,
    ) -> list[WebsiteMediaORM]:
        """Active media for a company, newest first, optionally filtered by kind."""
        statement = select(WebsiteMediaORM).where(
            WebsiteMediaORM.company_id == company_id
        )
        if kind is not None:
            statement = statement.where(WebsiteMediaORM.kind == kind)
        if not include_inactive:
            statement = statement.where(WebsiteMediaORM.is_active.is_(True))
        statement = statement.order_by(WebsiteMediaORM.created_at.desc())
        result = await self._session.execute(statement)
        return list(result.scalars())

    async def create_media(
        self,
        *,
        media_id: str | None = None,
        company_id: str,
        kind: str,
        mime_type: str,
        byte_size: int,
        sha256: str,
        width: int | None,
        height: int | None,
        renditions: dict,
        alt_text: str | None,
        created_by: str | None,
    ) -> WebsiteMediaORM:
        """Insert a website media row. Caller still owns the commit.

        ``media_id`` is normally generated up front by the caller (the upload
        route needs it to build rendition storage keys *before* the row
        exists); when omitted an id is minted here.
        """
        row = WebsiteMediaORM(
            id=media_id or _id(),
            company_id=company_id,
            kind=kind,
            mime_type=mime_type,
            byte_size=byte_size,
            sha256=sha256,
            width=width,
            height=height,
            renditions=renditions,
            alt_text=alt_text or None,
            created_by=created_by,
            is_active=True,
        )
        self._session.add(row)
        return row

    async def update_media(
        self,
        media_id: str,
        *,
        alt_text: str | None = None,
    ) -> WebsiteMediaORM | None:
        row = await self.get_media(media_id)
        if row is None:
            return None
        if alt_text is not None:
            row.alt_text = alt_text.strip() or None
        return row

    async def delete_media(self, media_id: str) -> WebsiteMediaORM | None:
        """Soft-delete a website media row (keeps the row for audit/reference)."""
        row = await self.get_media(media_id)
        if row is None:
            return None
        row.is_active = False
        return row

    async def media_usage_ids(self, company_id: str) -> set[str]:
        """Ids of media referenced by the tenant's draft/published content.

        One query + one JSON scan per call; cheaper than a per-asset probe and
        used to populate the library's "in use" badge and delete guard.
        """
        result = await self._session.execute(
            select(WebsiteLandingRevisionORM.content).where(
                WebsiteLandingRevisionORM.company_id == company_id,
                WebsiteLandingRevisionORM.status.in_(["draft", "published"]),
            )
        )
        used: set[str] = set()
        for (content,) in result:
            used.update(_MEDIA_ID_IN_REF_RE.findall(json.dumps(content)))
        return used

    async def media_in_use(self, company_id: str, media_id: str) -> bool:
        """True when a draft/published landing revision references ``media_id``.

        Deleting an asset the published landing still references would 404 a
        hero or card for end users, so the delete route refuses in that case
        until the reference is first removed from the content.
        """
        return media_id in await self.media_usage_ids(company_id)


__all__ = [
    "WebsiteDraftConflict",
    "WebsiteForbidden",
    "WebsiteNotFound",
    "WebsiteRepository",
    "WebsiteValidationError",
]
