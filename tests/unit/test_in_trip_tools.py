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
"""Tests for `app/tools/in_trip_tools.py` (Task 7) — get_trip_journal,
log_sighting — using `httpx.MockTransport` to stand in for the internal API,
mirroring `tests/unit/test_pre_departure_tools.py`.
"""

from __future__ import annotations

import json

import httpx
import pytest

from app.tools import _internal_client, in_trip_tools
from app.tools.in_trip_tools import LogSightingInput, get_trip_journal, log_sighting


class _FakeToolContext:
    def __init__(self, state: dict) -> None:
        self.state = state


def _patched_internal_request(
    monkeypatch,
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

    monkeypatch.setattr(in_trip_tools, "internal_request", fake_internal_request)


_JOURNAL_SIGHTING = {
    "id": "s-1",
    "captured_at": "2026-08-18T08:00:00+00:00",
    "note": "Lion at the watering hole",
    "lat": -2.333,
    "lng": 34.833,
    "accuracy_m": 12.0,
    "heading_deg": 180.0,
    "photo": {"has_photo": True, "exif_taken_at": "2026-08-18T08:00:00"},
    "location_source": "client_gps",
    "location_discrepancy": False,
    "recorded_by": "client",
    "synced_at": "2026-08-18T08:01:00+00:00",
}


async def test_get_trip_journal_reads_from_internal_api(monkeypatch) -> None:
    case_id = "case-1"
    captured: dict = {}
    _patched_internal_request(
        monkeypatch,
        f"/internal/cases/{case_id}/journal",
        {
            "sightings": [_JOURNAL_SIGHTING],
            "count": 1,
            "last_sighting_at": "2026-08-18T08:00:00+00:00",
            "gaps": [{"date": "2026-08-16", "park": "Serengeti", "lodge_name": "Serengeti Serena"}],
        },
        expected_method="GET",
        captured_headers=captured,
    )

    result = await get_trip_journal(_FakeToolContext({"case_id": case_id}))

    assert "authorization" in captured
    assert result.count == 1
    assert result.last_sighting_at == "2026-08-18T08:00:00+00:00"
    assert len(result.sightings) == 1
    sighting = result.sightings[0]
    assert sighting.id == "s-1"
    assert sighting.note == "Lion at the watering hole"
    assert sighting.lat == -2.333
    assert sighting.lng == 34.833
    assert sighting.photo.has_photo is True
    assert sighting.photo.exif_taken_at == "2026-08-18T08:00:00"
    assert sighting.location_source == "client_gps"
    assert sighting.recorded_by == "client"
    assert len(result.gaps) == 1
    assert result.gaps[0].date == "2026-08-16"
    assert result.gaps[0].park == "Serengeti"


async def test_get_trip_journal_handles_empty_journal(monkeypatch) -> None:
    case_id = "case-1b"
    _patched_internal_request(
        monkeypatch,
        f"/internal/cases/{case_id}/journal",
        {"sightings": [], "count": 0, "last_sighting_at": None, "gaps": []},
        expected_method="GET",
    )

    result = await get_trip_journal(_FakeToolContext({"case_id": case_id}))

    assert result.sightings == []
    assert result.count == 0
    assert result.last_sighting_at is None
    assert result.gaps == []


async def test_log_sighting_posts_to_internal_api(monkeypatch) -> None:
    case_id = "case-2"
    captured: dict = {}
    _patched_internal_request(
        monkeypatch,
        f"/internal/cases/{case_id}/sightings",
        {
            "sighting_id": "s-new",
            "captured_at": "2026-08-18T09:00:00+00:00",
            "has_photo": False,
            "location_source": "client_gps",
            "count": 3,
            "last_sighting_at": "2026-08-18T09:00:00+00:00",
        },
        expected_body={"note": "leopard near the river", "lat": -2.5, "lng": 35.0},
        expected_method="POST",
        captured_headers=captured,
    )

    result = await log_sighting(
        LogSightingInput(note="leopard near the river", lat=-2.5, lng=35.0),
        _FakeToolContext({"case_id": case_id}),
    )

    assert "authorization" in captured
    assert result.sighting_id == "s-new"
    assert result.captured_at == "2026-08-18T09:00:00+00:00"
    assert result.has_photo is False
    assert result.location_source == "client_gps"
    assert result.count == 3
    assert result.last_sighting_at == "2026-08-18T09:00:00+00:00"
    assert result.deduplicated is False


async def test_log_sighting_omits_none_fields(monkeypatch) -> None:
    case_id = "case-3"
    _patched_internal_request(
        monkeypatch,
        f"/internal/cases/{case_id}/sightings",
        {
            "sighting_id": "s-note-only",
            "captured_at": "2026-08-18T09:05:00+00:00",
            "has_photo": False,
            "location_source": "none",
            "count": 1,
            "last_sighting_at": "2026-08-18T09:05:00+00:00",
        },
        expected_body={"note": "elephant in the distance"},
        expected_method="POST",
    )

    result = await log_sighting(
        LogSightingInput(note="elephant in the distance"),
        _FakeToolContext({"case_id": case_id}),
    )

    assert result.sighting_id == "s-note-only"
    assert result.location_source == "none"
    assert result.count == 1


async def test_log_sighting_handles_deduplicated_response(monkeypatch) -> None:
    """The server's dedupe no-op returns only `deduplicated`/`sighting_id`/`count`
    (no `captured_at`/`last_sighting_at`); the tool must not KeyError on it.
    """
    case_id = "case-4"
    _patched_internal_request(
        monkeypatch,
        f"/internal/cases/{case_id}/sightings",
        {"deduplicated": True, "sighting_id": "s-dup", "count": 2},
        expected_method="POST",
    )

    result = await log_sighting(
        LogSightingInput(note="duplicate entry"),
        _FakeToolContext({"case_id": case_id}),
    )

    assert result.deduplicated is True
    assert result.sighting_id == "s-dup"
    assert result.count == 2
    assert result.captured_at is None
    assert result.last_sighting_at is None


async def test_log_sighting_propagates_api_error_as_text(monkeypatch) -> None:
    case_id = "case-err"

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(409, json={"detail": "case is not in IN_TRIP"})

    transport = httpx.MockTransport(handler)

    async def fake_internal_request(method, path, *, json=None, params=None, timeout=10.0):
        return await _internal_client.internal_request(
            method, path, json=json, params=params, transport=transport, timeout=timeout
        )

    monkeypatch.setattr(in_trip_tools, "internal_request", fake_internal_request)

    with pytest.raises(_internal_client.InternalApiError, match="409"):
        await log_sighting(
            LogSightingInput(note="lion"), _FakeToolContext({"case_id": case_id})
        )


async def test_get_trip_journal_propagates_api_error_as_text(monkeypatch) -> None:
    case_id = "case-err-2"

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"detail": "case not found"})

    transport = httpx.MockTransport(handler)

    async def fake_internal_request(method, path, *, json=None, params=None, timeout=10.0):
        return await _internal_client.internal_request(
            method, path, json=json, params=params, transport=transport, timeout=timeout
        )

    monkeypatch.setattr(in_trip_tools, "internal_request", fake_internal_request)

    with pytest.raises(_internal_client.InternalApiError, match="404"):
        await get_trip_journal(_FakeToolContext({"case_id": case_id}))


async def test_get_trip_journal_requires_case_id_in_state() -> None:
    with pytest.raises(ValueError, match="case_id"):
        await get_trip_journal(_FakeToolContext({}))


async def test_log_sighting_requires_case_id_in_state() -> None:
    with pytest.raises(ValueError, match="case_id"):
        await log_sighting(LogSightingInput(note="lion"), _FakeToolContext({}))
