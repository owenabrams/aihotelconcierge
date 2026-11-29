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
"""Tests for `app/tools/faq_tools.py` (Item D) — get_outfitter_faq — using
`httpx.MockTransport` to stand in for the internal API, mirroring
`tests/unit/test_in_trip_tools.py`.
"""

from __future__ import annotations

import httpx
import pytest

from app.tools import _internal_client, faq_tools
from app.tools.faq_tools import (
    GetOutfitterFaqInput,
    _filter_faqs,
    _looks_like_testimonial_question,
    get_outfitter_faq,
)


class _FakeToolContext:
    def __init__(self, state: dict) -> None:
        self.state = state


_FAQ_ROWS = [
    {"id": "f-1", "question": "Is gorilla trekking difficult?", "answer": "It can be strenuous."},
    {"id": "f-2", "question": "What should I pack", "answer": "Neutral colors, layers."},
    {"id": "f-3", "question": "What do previous clients say", "answer": "Real feedback below."},
]

_TESTIMONIALS = [
    {"stars": 5, "comment": "Incredible trip, saw everything we hoped for."},
    {"stars": 4, "comment": "Great guides, would book again."},
]


def _handler_for(case_id: str, company_id: str, faqs: list[dict], testimonials: list[dict]):
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == f"/internal/cases/{case_id}/status":
            return httpx.Response(200, json={"case_id": case_id, "company_id": company_id})
        if path == f"/internal/companies/{company_id}/faq":
            return httpx.Response(200, json={"faqs": faqs})
        if path == f"/internal/companies/{company_id}/testimonials":
            return httpx.Response(200, json={"testimonials": testimonials})
        raise AssertionError(f"unexpected path {path}")

    return handler


def _patch_internal_request(monkeypatch, handler) -> None:
    transport = httpx.MockTransport(handler)

    async def fake_internal_request(method, path, *, json=None, params=None, timeout=10.0):
        return await _internal_client.internal_request(
            method, path, json=json, params=params, transport=transport, timeout=timeout
        )

    monkeypatch.setattr(faq_tools, "internal_request", fake_internal_request)


async def test_get_outfitter_faq_returns_full_list_when_no_question(monkeypatch) -> None:
    case_id = "case-1"
    handler = _handler_for(case_id, "default", _FAQ_ROWS, [])
    _patch_internal_request(monkeypatch, handler)

    ctx = _FakeToolContext({"case_id": case_id})
    result = await get_outfitter_faq(GetOutfitterFaqInput(question=None), ctx)

    assert len(result.faqs) == 3
    assert result.testimonials == []


async def test_get_outfitter_faq_filters_by_question_overlap(monkeypatch) -> None:
    case_id = "case-1"
    handler = _handler_for(case_id, "default", _FAQ_ROWS, [])
    _patch_internal_request(monkeypatch, handler)

    ctx = _FakeToolContext({"case_id": case_id})
    result = await get_outfitter_faq(
        GetOutfitterFaqInput(question="is gorilla trekking difficult?"), ctx
    )

    assert len(result.faqs) == 1
    assert result.faqs[0].id == "f-1"
    assert result.testimonials == []


async def test_get_outfitter_faq_fetches_testimonials_for_testimonial_question(
    monkeypatch,
) -> None:
    case_id = "case-1"
    handler = _handler_for(case_id, "default", _FAQ_ROWS, _TESTIMONIALS)
    _patch_internal_request(monkeypatch, handler)

    ctx = _FakeToolContext({"case_id": case_id})
    result = await get_outfitter_faq(
        GetOutfitterFaqInput(question="what do previous clients say"), ctx
    )

    assert len(result.testimonials) == 2
    assert result.testimonials[0].stars == 5
    assert "Incredible trip" in result.testimonials[0].comment


async def test_get_outfitter_faq_no_testimonial_fetch_for_unrelated_question(
    monkeypatch,
) -> None:
    case_id = "case-1"
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        if request.url.path == f"/internal/cases/{case_id}/status":
            return httpx.Response(200, json={"case_id": case_id, "company_id": "default"})
        if request.url.path == "/internal/companies/default/faq":
            return httpx.Response(200, json={"faqs": _FAQ_ROWS})
        raise AssertionError(f"unexpected path {request.url.path}")

    _patch_internal_request(monkeypatch, handler)

    ctx = _FakeToolContext({"case_id": case_id})
    await get_outfitter_faq(GetOutfitterFaqInput(question="what should I pack"), ctx)

    assert not any("testimonials" in c for c in calls)


async def test_get_outfitter_faq_raises_without_case_id(monkeypatch) -> None:
    ctx = _FakeToolContext({})
    with pytest.raises(ValueError):
        await get_outfitter_faq(GetOutfitterFaqInput(question=None), ctx)


def test_looks_like_testimonial_question_matches_keywords() -> None:
    assert _looks_like_testimonial_question("What do previous clients say?")
    assert _looks_like_testimonial_question("any reviews from past clients")
    assert not _looks_like_testimonial_question("is gorilla trekking difficult?")
    assert not _looks_like_testimonial_question(None)


def test_filter_faqs_falls_back_to_full_list_on_no_overlap() -> None:
    result = _filter_faqs(_FAQ_ROWS, "completely unrelated wording xyz")
    assert result == _FAQ_ROWS


def test_filter_faqs_returns_full_list_when_question_is_none() -> None:
    assert _filter_faqs(_FAQ_ROWS, None) == _FAQ_ROWS
