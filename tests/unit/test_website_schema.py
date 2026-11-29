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
"""Unit tests for the Website CMS landing-content schema validators."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.website_schema import (
    LandingBrand,
    LandingChapter,
    LandingChip,
    LandingContent,
    LandingImage,
    GuideStory,
    Review,
)


def _card(**overrides: object) -> dict[str, object]:
    card: dict[str, object] = {
        "id": "card-1",
        "kicker": "Kicker",
        "title": "Title",
        "body": "Body text.",
        "chip": {"label": "Ask", "message": "Tell me more."},
    }
    card.update(overrides)
    return card


def _chapter(**overrides: object) -> dict[str, object]:
    chapter: dict[str, object] = {
        "id": "chapter-1",
        "number": "01",
        "navLabel": "Nav",
        "title": "Chapter",
        "kicker": "Chapter 01",
        "intro": "Intro.",
        "cards": [_card()],
    }
    chapter.update(overrides)
    return chapter


def _content(**overrides: object) -> dict[str, object]:
    content: dict[str, object] = {
        "brand": {},
        "chapters": [_chapter()],
        "guideStories": [],
        "reviews": [],
        "stats": [],
        "zuriSuggestedQuestions": [],
        "zuriExplainer": "Explain.",
        "google": {},
    }
    content.update(overrides)
    return content


def test_minimal_content_is_valid() -> None:
    assert LandingContent.model_validate(_content()).brand == LandingBrand()


def test_review_rating_must_be_between_one_and_five() -> None:
    Review.model_validate({"id": "r", "name": "N", "trip": "T", "rating": 1, "quote": "Q"})
    Review.model_validate({"id": "r", "name": "N", "trip": "T", "rating": 5, "quote": "Q"})
    with pytest.raises(ValidationError):
        Review.model_validate({"id": "r", "name": "N", "trip": "T", "rating": 0, "quote": "Q"})
    with pytest.raises(ValidationError):
        Review.model_validate({"id": "r", "name": "N", "trip": "T", "rating": 6, "quote": "Q"})


def test_raw_html_is_rejected_in_text_fields() -> None:
    with pytest.raises(ValidationError):
        LandingChip.model_validate({"label": "<b>bold</b>", "message": "hi"})
    with pytest.raises(ValidationError):
        LandingContent.model_validate(_content(chapters=[_chapter(intro="<script>alert(1)</script>")]))


def test_media_references_allow_only_safe_schemes() -> None:
    # Absolute https/http URLs are fine.
    assert LandingImage.model_validate(
        {"src800": "https://example.com/a.webp", "src1600": "https://example.com/b.webp", "alt": "alt"}
    )
    # Root-relative static or internal media paths are fine.
    assert LandingImage.model_validate(
        {"src800": "/client/landing/a-800.webp", "src1600": "/client/landing/a.webp", "alt": "alt"}
    )
    with pytest.raises(ValidationError):
        LandingImage.model_validate(
            {"src800": "javascript:alert(1)", "src1600": "/client/landing/a.webp", "alt": "alt"}
        )
    with pytest.raises(ValidationError):
        LandingImage.model_validate(
            {"src800": "data:text/html,x", "src1600": "/client/landing/a.webp", "alt": "alt"}
        )
    with pytest.raises(ValidationError):
        LandingBrand.model_validate({"logoUrl": "file:///etc/passwd"})


def test_media_references_reject_backslash_and_markup() -> None:
    with pytest.raises(ValidationError):
        LandingImage.model_validate(
            {"src800": "/client/landing/a\\b.webp", "src1600": "/client/landing/a.webp", "alt": "alt"}
        )
    with pytest.raises(ValidationError):
        LandingImage.model_validate(
            {"src800": "/client/landing/<x>.webp", "src1600": "/client/landing/a.webp", "alt": "alt"}
        )


def test_duplicate_ids_are_rejected() -> None:
    with pytest.raises(ValidationError):
        LandingContent.model_validate(_content(chapters=[_chapter(id="same"), _chapter(id="same")]))
    with pytest.raises(ValidationError):
        LandingContent.model_validate(_content(chapters=[_chapter(cards=[_card(id="dup"), _card(id="dup")])]))


def test_chapter_number_is_two_digits() -> None:
    LandingChapter.model_validate(_chapter(number="02"))
    with pytest.raises(ValidationError):
        LandingChapter.model_validate(_chapter(number="2"))


def test_guide_initials_are_word_characters() -> None:
    GuideStory.model_validate(
        {"id": "g", "name": "Name", "initials": "MO", "role": "Guide", "years": "5", "quote": "Q"}
    )
    with pytest.raises(ValidationError):
        GuideStory.model_validate(
            {"id": "g", "name": "Name", "initials": "MO!", "role": "Guide", "years": "5", "quote": "Q"}
        )
    with pytest.raises(ValidationError):
        GuideStory.model_validate(
            {"id": "g", "name": "Name", "initials": "ABCDE", "role": "Guide", "years": "5", "quote": "Q"}
        )


def test_content_canonical_json_is_stable() -> None:
    import json

    from app.website_schema import content_canonical_json

    model = LandingContent.model_validate(_content())
    dumped = model.model_dump(mode="json")
    assert content_canonical_json(dumped) == content_canonical_json(json.loads(json.dumps(dumped)))
