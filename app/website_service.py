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
"""Domain logic for the Website CMS: drafts, publish, rollback, and ETags."""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from typing import Any

from pydantic import ValidationError

from app.website_models import WebsiteLandingRevisionORM
from app.website_repo import (
    WebsiteDraftConflict,
    WebsiteForbidden,
    WebsiteNotFound,
    WebsiteRepository,
    WebsiteValidationError,
)
from app.website_schema import LandingContent, content_canonical_json


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def content_etag(version: int, content: dict[str, Any]) -> str:
    """Version-stable ETag for the public landing endpoint."""
    digest = hashlib.sha256(content_canonical_json(content).encode()).hexdigest()[:12]
    return f'"v{version}:{digest}"'


class WebsiteService:
    def __init__(self, repository: WebsiteRepository) -> None:
        self._repository = repository

    @staticmethod
    def etag(row: WebsiteLandingRevisionORM) -> str:
        return f'"{row.row_version}"'

    @staticmethod
    def _parse_etag(value: str) -> int:
        token = value.strip()
        if len(token) >= 2 and token[0] == '"' and token[-1] == '"':
            token = token[1:-1]
        try:
            return int(token)
        except ValueError as exc:
            raise WebsiteDraftConflict("draft ETag must be a quoted integer") from exc

    def _model_dump(self, content: LandingContent) -> dict[str, Any]:
        return content.model_dump(mode="json")

    @staticmethod
    def _edit_people_only_allowed(draft_content: dict[str, Any], new_content: dict[str, Any]) -> bool:
        """A Contributor payload may only change ``guideStories``/``reviews``."""

        def _rest(c: dict[str, Any]) -> str:
            stripped = dict(c)
            stripped.pop("guideStories", None)
            stripped.pop("reviews", None)
            return content_canonical_json(stripped)

        # Canonicalise the stored draft the same way the incoming payload was
        # produced, so an older seed row (with omitted optional fields) still
        # diffs cleanly against a freshly serialised edit.
        canonical_draft = LandingContent.model_validate(draft_content).model_dump(mode="json")
        return _rest(canonical_draft) == _rest(new_content)

    async def save_draft(
        self,
        company_id: str,
        payload: LandingContent,
        if_match: str,
        actor: str | None,
        *,
        edit_people_only: bool = False,
    ) -> WebsiteLandingRevisionORM:
        content = self._model_dump(payload)
        draft = await self._repository.get_draft(company_id)
        if draft is None:
            if edit_people_only:
                # A Contributor may only edit guideStories/reviews; without an
                # existing draft there is nothing to diff against, so they cannot
                # bootstrap full content (which an admin could later publish).
                raise WebsiteForbidden("contributors may only edit guideStories and reviews")
            # Bootstrap the very first draft so editors can start immediately.
            # No If-Match is expected for the first save (there is no ETag yet).
            version = await self._repository.next_version(company_id)
            return await self._repository.create_row(
                company_id=company_id, version=version, status="draft", content=content, created_by=actor
            )
        expected = self._parse_etag(if_match or "")
        if edit_people_only and not self._edit_people_only_allowed(draft.content, content):
            raise WebsiteForbidden("contributors may only edit guideStories and reviews")
        if draft.row_version != expected:
            raise WebsiteDraftConflict("draft ETag does not match the current row version")
        await self._repository.save_draft_content(company_id, expected, content)
        return await self._repository.get_draft(company_id)

    async def publish(
        self, company_id: str, change_note: str | None, actor: str | None
    ) -> WebsiteLandingRevisionORM:
        draft = await self._repository.get_draft(company_id)
        if draft is None:
            raise WebsiteNotFound("there is no draft to publish in this tenant")
        try:
            validated = LandingContent.model_validate(draft.content)
        except ValidationError as exc:
            raise WebsiteValidationError(f"draft content failed validation: {exc}") from exc
        content = self._model_dump(validated)

        published_version = draft.version
        await self._repository.archive_status(company_id, "published")

        draft.status = "published"
        draft.published_at = _utcnow()
        draft.published_by = actor
        draft.publish_requested_at = None
        draft.publish_requested_by = None
        if change_note:
            draft.change_note = change_note

        # Seed a fresh draft from the just-published content.
        await self._repository.create_row(
            company_id=company_id,
            version=published_version + 1,
            status="draft",
            content=content,
            created_by=actor,
            change_note="Derived from published content",
        )
        return draft

    async def rollback(self, company_id: str, version: int, actor: str | None) -> WebsiteLandingRevisionORM:
        target = await self._repository.get_revision(company_id, version)
        if target is None:
            raise WebsiteNotFound(f"no website revision found with version {version}")
        try:
            validated = LandingContent.model_validate(target.content)
        except ValidationError as exc:
            raise WebsiteValidationError(f"revision content failed validation: {exc}") from exc

        new_version = await self._repository.next_version(company_id)
        new_row = await self._repository.create_row(
            company_id=company_id,
            version=new_version,
            status="published",
            content=self._model_dump(validated),
            created_by=actor,
            published_at=_utcnow(),
            published_by=actor,
            change_note=f"Rollback to version {version}",
        )
        await self._repository.archive_versions_above(company_id, version, exclude_id=new_row.id)
        return new_row

    async def request_publish(self, company_id: str, actor: str | None) -> WebsiteLandingRevisionORM:
        draft = await self._repository.get_draft(company_id)
        if draft is None:
            raise WebsiteNotFound("there is no draft to request publish for in this tenant")
        draft.publish_requested_at = _utcnow()
        draft.publish_requested_by = actor
        return draft

    @staticmethod
    def build_public_response(version: int, content: dict[str, Any]) -> dict[str, str]:
        """Cache/ETag headers for a published landing response."""
        return {
            "ETag": content_etag(version, content),
            "Cache-Control": "public, max-age=300, must-revalidate",
        }


__all__ = [
    "WebsiteDraftConflict",
    "WebsiteForbidden",
    "WebsiteNotFound",
    "WebsiteService",
    "WebsiteValidationError",
    "content_etag",
]
