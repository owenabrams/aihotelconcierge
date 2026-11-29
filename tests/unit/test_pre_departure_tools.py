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
"""Tests for `app/tools/pre_departure_tools.py` (Task 5) — get_checklist,
update_checklist_item, generate_trip_brief, set_travel_date — using
`httpx.MockTransport` to stand in for the internal API, mirroring
`tests/unit/test_state_tools.py`.
"""

from __future__ import annotations

import json

import httpx
import pytest

from app.tools import _internal_client, pre_departure_tools
from app.tools.pre_departure_tools import (
    GenerateTripBriefInput,
    SetTravelDateInput,
    TripBriefSectionInput,
    UpdateChecklistItemInput,
    generate_trip_brief,
    get_checklist,
    set_travel_date,
    update_checklist_item,
)


class _FakeToolContext:
    def __init__(self, state: dict) -> None:
        self.state = state


def _patched_internal_request(
    monkeypatch,
    module,
    expected_path,
    response_json,
    expected_body=None,
    expected_method=None,
    captured_headers=None,
):
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == expected_path
        if expected_method is not None:
            assert request.method == expected_method
        if captured_headers is not None:
            captured_headers["authorization"] = request.headers.get("authorization")
        if expected_body is not None:
            assert json.loads(request.content) == expected_body
        return httpx.Response(200, json=response_json)

    transport = httpx.MockTransport(handler)

    async def fake_internal_request(method, path, *, json=None, params=None, timeout=10.0):
        return await _internal_client.internal_request(
            method, path, json=json, params=params, transport=transport, timeout=timeout
        )

    monkeypatch.setattr(module, "internal_request", fake_internal_request)


async def test_get_checklist_reads_from_internal_api(monkeypatch) -> None:
    case_id = "case-1"
    captured: dict = {}
    _patched_internal_request(
        monkeypatch,
        pre_departure_tools,
        f"/internal/cases/{case_id}/checklist",
        {
            "checklist": [
                {
                    "key": "visa",
                    "label": "Confirm visa / entry requirements",
                    "status": "pending",
                    "required": True,
                    "note": None,
                    "updated_at": None,
                    "updated_by": None,
                }
            ],
            "travel_date": "2026-12-01",
            "days_to_departure": 30,
            "trip_brief": {"version": 1, "summary": "A great trip awaits."},
            "progress": {"done": 0, "total": 1},
        },
        expected_method="GET",
        captured_headers=captured,
    )

    result = await get_checklist(_FakeToolContext({"case_id": case_id}))

    assert "authorization" in captured
    assert result.progress.done == 0
    assert result.progress.total == 1
    assert result.checklist[0].key == "visa"
    assert result.checklist[0].status == "pending"
    assert result.travel_date == "2026-12-01"
    assert result.days_to_departure == 30
    assert result.trip_brief is not None
    assert result.trip_brief.version == 1
    assert result.trip_brief.summary == "A great trip awaits."


async def test_get_checklist_handles_no_travel_date_or_brief(monkeypatch) -> None:
    case_id = "case-1b"
    _patched_internal_request(
        monkeypatch,
        pre_departure_tools,
        f"/internal/cases/{case_id}/checklist",
        {
            "checklist": [],
            "travel_date": None,
            "days_to_departure": None,
            "trip_brief": None,
            "progress": {"done": 0, "total": 0},
        },
        expected_method="GET",
    )

    result = await get_checklist(_FakeToolContext({"case_id": case_id}))

    assert result.checklist == []
    assert result.travel_date is None
    assert result.days_to_departure is None
    assert result.trip_brief is None


async def test_update_checklist_item_patches_internal_api(monkeypatch) -> None:
    case_id = "case-2"
    _patched_internal_request(
        monkeypatch,
        pre_departure_tools,
        f"/internal/cases/{case_id}/checklist/visa",
        {
            "item": {
                "key": "visa",
                "label": "Confirm visa / entry requirements",
                "status": "done",
                "required": True,
                "note": "e-visa approved",
                "updated_at": "2026-08-18T00:00:00+00:00",
                "updated_by": "agent",
            },
            "progress": {"done": 1, "total": 6},
        },
        expected_body={"status": "done", "note": "e-visa approved"},
        expected_method="PATCH",
    )

    result = await update_checklist_item(
        UpdateChecklistItemInput(item_key="visa", status="done", note="e-visa approved"),
        _FakeToolContext({"case_id": case_id}),
    )

    assert result.item.key == "visa"
    assert result.item.status == "done"
    assert result.item.updated_by == "agent"
    assert result.progress.done == 1
    assert result.progress.total == 6


async def test_generate_trip_brief_posts_composed_sections(monkeypatch) -> None:
    case_id = "case-3"
    _patched_internal_request(
        monkeypatch,
        pre_departure_tools,
        f"/internal/cases/{case_id}/trip-brief",
        {"version": 1, "url": f"/api/cases/{case_id}/trip-brief"},
        expected_body={
            "summary": "Your October safari, at a glance.",
            "sections": [{"heading": "Weather", "body": "Expect mild, dry days."}],
        },
        expected_method="POST",
    )

    result = await generate_trip_brief(
        GenerateTripBriefInput(
            summary="Your October safari, at a glance.",
            sections=[TripBriefSectionInput(heading="Weather", body="Expect mild, dry days.")],
        ),
        _FakeToolContext({"case_id": case_id}),
    )

    assert result.version == 1
    assert result.url == f"/api/cases/{case_id}/trip-brief"


async def test_set_travel_date_puts_to_internal_api(monkeypatch) -> None:
    case_id = "case-4"
    _patched_internal_request(
        monkeypatch,
        pre_departure_tools,
        f"/internal/cases/{case_id}/travel-date",
        {"travel_date": "2026-12-01", "days_to_departure": 30},
        expected_body={"travel_date": "2026-12-01"},
        expected_method="PUT",
    )

    result = await set_travel_date(
        SetTravelDateInput(travel_date="2026-12-01"), _FakeToolContext({"case_id": case_id})
    )

    assert result.travel_date == "2026-12-01"
    assert result.days_to_departure == 30


async def test_get_checklist_requires_case_id_in_state() -> None:
    with pytest.raises(ValueError, match="case_id"):
        await get_checklist(_FakeToolContext({}))
