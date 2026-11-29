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
"""Validated structured contracts for the Website CMS landing content.

The landing page content is plain text (no rich text / raw HTML), so every
scalar string rejects raw ``<``/``>`` and media references are allow-listed to
``https``/``http`` absolute URLs, the internal media proxy path
(``/api/landing/media/{id}/{variant}``), or the static ``/client/landing/...``
asset path used by the day-one seed (see ``app/profiles/website_landing_seed.json``)
so the first published revision renders exactly like the checked-in TypeScript
source. Rejecting ``javascript:``/``data:``/``file:`` schemes and raw markup is
defense-in-depth; the renderer still escapes text contextually.
"""

from __future__ import annotations

import json
import re
from typing import Any
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

_ID_RE = r"^[a-z0-9][a-z0-9-]{0,99}$"
_SAFE_URL_SCHEMES = frozenset({"https", "http"})
_VARIANT_RE = r"(src800|src1600|poster|original|logo)"
_API_MEDIA_REF_RE = re.compile(rf"^/api/landing/media/[a-f0-9]{{32}}/{_VARIANT_RE}$")
_STATIC_LANDING_REF_RE = re.compile(r"^/client/landing/[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")


def _plain_text(value: str | None) -> str | None:
    """Reject markup from scalar text fields; rendering owns all HTML generation."""
    if value is None:
        return None
    if "<" in value or ">" in value:
        raise ValueError("raw HTML is not allowed in website content")
    return value


def _valid_media_ref(value: str) -> str:
    """Allow only https/http URLs or trusted internal root-relative media paths."""
    if any(char in value for char in ("<", ">", "\\", "\n", "\r", "\t", "\x00")):
        raise ValueError("media references must not contain raw markup or control characters")
    if value.startswith("/"):
        if _API_MEDIA_REF_RE.match(value) or _STATIC_LANDING_REF_RE.match(value):
            return value
        raise ValueError("media reference path is not allowed")
    parsed = urlparse(value)
    if parsed.scheme.lower() not in _SAFE_URL_SCHEMES or not parsed.netloc:
        raise ValueError("media references must be https/http URLs or an allowed internal media path")
    return value


def _optional_media_ref(value: str | None) -> str | None:
    """``_valid_media_ref`` for optional brand media fields."""
    if value is None:
        return None
    return _valid_media_ref(value)


class LandingImage(BaseModel):
    src800: str = Field(min_length=1, max_length=2048)
    src1600: str = Field(min_length=1, max_length=2048)
    alt: str = Field(min_length=1, max_length=512)

    model_config = ConfigDict(extra="forbid")
    _validate_src800 = field_validator("src800")(_valid_media_ref)
    _validate_src1600 = field_validator("src1600")(_valid_media_ref)
    _validate_alt = field_validator("alt")(_plain_text)


class LandingChip(BaseModel):
    label: str = Field(min_length=1, max_length=120)
    message: str = Field(min_length=1, max_length=1000)

    model_config = ConfigDict(extra="forbid")
    _validate_label = field_validator("label")(_plain_text)
    _validate_message = field_validator("message")(_plain_text)


class LandingCard(BaseModel):
    id: str = Field(pattern=_ID_RE)
    kicker: str = Field(max_length=160)
    title: str = Field(min_length=1, max_length=200)
    body: str = Field(min_length=1, max_length=4000)
    image: LandingImage | None = None
    gallery: list[LandingImage] = Field(default_factory=list, max_length=12)
    chip: LandingChip

    model_config = ConfigDict(extra="forbid")
    _validate_kicker = field_validator("kicker")(_plain_text)
    _validate_title = field_validator("title")(_plain_text)
    _validate_body = field_validator("body")(_plain_text)


class LandingChapter(BaseModel):
    id: str = Field(pattern=_ID_RE)
    number: str = Field(pattern=r"^\d{2}$")
    navLabel: str = Field(min_length=1, max_length=80)
    title: str = Field(min_length=1, max_length=200)
    kicker: str = Field(max_length=160)
    intro: str = Field(max_length=4000)
    cards: list[LandingCard] = Field(min_length=1, max_length=20)

    model_config = ConfigDict(extra="forbid")
    _validate_nav_label = field_validator("navLabel")(_plain_text)
    _validate_title = field_validator("title")(_plain_text)
    _validate_kicker = field_validator("kicker")(_plain_text)
    _validate_intro = field_validator("intro")(_plain_text)


class GuideStory(BaseModel):
    id: str = Field(pattern=_ID_RE)
    name: str = Field(min_length=1, max_length=160)
    initials: str = Field(pattern=r"^\w{1,4}$", max_length=4)
    role: str = Field(max_length=120)
    years: str = Field(max_length=80)
    quote: str = Field(min_length=1, max_length=1000)

    model_config = ConfigDict(extra="forbid")
    _validate_name = field_validator("name")(_plain_text)
    _validate_role = field_validator("role")(_plain_text)
    _validate_years = field_validator("years")(_plain_text)
    _validate_quote = field_validator("quote")(_plain_text)


class Review(BaseModel):
    id: str = Field(pattern=_ID_RE)
    name: str = Field(min_length=1, max_length=160)
    trip: str = Field(max_length=200)
    rating: int = Field(ge=1, le=5)
    quote: str = Field(min_length=1, max_length=2000)

    model_config = ConfigDict(extra="forbid")
    _validate_name = field_validator("name")(_plain_text)
    _validate_trip = field_validator("trip")(_plain_text)
    _validate_quote = field_validator("quote")(_plain_text)


class LandingStat(BaseModel):
    value: str = Field(min_length=1, max_length=80)
    label: str = Field(min_length=1, max_length=200)

    model_config = ConfigDict(extra="forbid")
    _validate_value = field_validator("value")(_plain_text)
    _validate_label = field_validator("label")(_plain_text)


class LandingBrand(BaseModel):
    logoUrl: str | None = Field(default=None, max_length=2048)
    heroVideoWideUrl: str | None = Field(default=None, max_length=2048)
    heroVideoPortraitUrl: str | None = Field(default=None, max_length=2048)
    posterUrlWide: str | None = Field(default=None, max_length=2048)
    posterUrlPortrait: str | None = Field(default=None, max_length=2048)
    faviconUrl: str | None = Field(default=None, max_length=2048)

    model_config = ConfigDict(extra="forbid")
    _validate_urls = field_validator(
        "logoUrl",
        "heroVideoWideUrl",
        "heroVideoPortraitUrl",
        "posterUrlWide",
        "posterUrlPortrait",
        "faviconUrl",
    )(_optional_media_ref)


class WebsiteMediaUpdate(BaseModel):
    """Editable website-media metadata (alt text only for now)."""

    alt_text: str | None = Field(default=None, max_length=512)

    model_config = ConfigDict(extra="forbid")
    _validate_alt = field_validator("alt_text")(_plain_text)


class GoogleReviewEntry(BaseModel):
    """One normalised Google Places review entry stamped into a snapshot."""

    author_name: str = Field(max_length=160)
    rating: int = Field(ge=1, le=5)
    text: str = Field(max_length=2000)
    relative_time: str | None = Field(default=None, max_length=80)

    model_config = ConfigDict(extra="forbid")
    _validate_author = field_validator("author_name")(_plain_text)
    _validate_text = field_validator("text")(_plain_text)
    _validate_relative_time = field_validator("relative_time")(_plain_text)


class GoogleReviewsSnapshot(BaseModel):
    """Live Google data stamped into a published revision; reviewed on publish."""

    place_id: str | None = None
    rating: float | None = Field(default=None, ge=0, le=5)
    review_count: int | None = Field(default=None, ge=0)
    latest: list[GoogleReviewEntry] = Field(default_factory=list, max_length=5)

    model_config = ConfigDict(extra="forbid")
    _validate_place_id = field_validator("place_id")(_plain_text)


class LandingContent(BaseModel):
    brand: LandingBrand
    chapters: list[LandingChapter] = Field(min_length=1, max_length=20)
    guideStories: list[GuideStory] = Field(default_factory=list, max_length=50)
    reviews: list[Review] = Field(default_factory=list, max_length=50)
    stats: list[LandingStat] = Field(default_factory=list, max_length=20)
    zuriSuggestedQuestions: list[LandingChip] = Field(max_length=20)
    zuriExplainer: str = Field(max_length=4000)
    google: GoogleReviewsSnapshot = Field(default_factory=GoogleReviewsSnapshot)

    model_config = ConfigDict(extra="forbid")
    _validate_explainer = field_validator("zuriExplainer")(_plain_text)

    @model_validator(mode="after")
    def _reject_duplicate_ids(self) -> "LandingContent":
        if len({chapter.id for chapter in self.chapters}) != len(self.chapters):
            raise ValueError("chapter ids must be unique")
        cards = [card for chapter in self.chapters for card in chapter.cards]
        if len({card.id for card in cards}) != len(cards):
            raise ValueError("card ids must be unique")
        if len({story.id for story in self.guideStories}) != len(self.guideStories):
            raise ValueError("guide story ids must be unique")
        if len({review.id for review in self.reviews}) != len(self.reviews):
            raise ValueError("review ids must be unique")
        return self


class WebsitePublishRequest(BaseModel):
    """Body for ``POST /api/admin/website/publish``."""

    change_note: str | None = Field(default=None, max_length=500)

    model_config = ConfigDict(extra="forbid")


class WebsiteRollbackRequest(BaseModel):
    """Body for ``POST /api/admin/website/rollback``."""

    version: int = Field(ge=1)

    model_config = ConfigDict(extra="forbid")


def content_canonical_json(content: dict[str, Any]) -> str:
    """Canonical JSON of a validated landing content dict (stable key order)."""
    return json.dumps(content, sort_keys=True, separators=(",", ":"))


__all__ = [
    "GoogleReviewEntry",
    "GoogleReviewsSnapshot",
    "LandingBrand",
    "LandingCard",
    "LandingChapter",
    "LandingChip",
    "LandingContent",
    "LandingImage",
    "LandingStat",
    "GuideStory",
    "Review",
    "WebsitePublishRequest",
    "WebsiteRollbackRequest",
    "content_canonical_json",
]
