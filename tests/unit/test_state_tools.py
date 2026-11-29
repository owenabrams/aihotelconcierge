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
"""Tests for `app/tools/state_tools.py` (Task 5) — capture_lead, send_welcome,
get_case_status — using `httpx.MockTransport` to stand in for the internal API.
"""

from __future__ import annotations

import json

import httpx
import pytest

from app.tools import _internal_client, state_tools
from app.tools.state_tools import CaptureLeadInput, capture_lead, get_case_status, send_welcome


class _FakeToolContext:
    def __init__(self, state: dict) -> None:
        self.state = state


def _patched_internal_request(
    monkeypatch, module, expected_path, response_json, expected_body=None
):
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == expected_path
        if expected_body is not None:
            assert json.loads(request.content) == expected_body
        return httpx.Response(200, json=response_json)

    transport = httpx.MockTransport(handler)

    async def fake_internal_request(method, path, *, json=None, params=None, timeout=10.0):
        return await _internal_client.internal_request(
            method, path, json=json, params=params, transport=transport, timeout=timeout
        )

    monkeypatch.setattr(module, "internal_request", fake_internal_request)


async def test_capture_lead_posts_to_internal_api(monkeypatch) -> None:
    case_id = "case-1"
    _patched_internal_request(
        monkeypatch,
        state_tools,
        f"/internal/cases/{case_id}/lead",
        {"case_id": case_id, "status": "QUALIFYING"},
        expected_body={"name": "Jane", "email": "jane@example.com"},
    )

    result = await capture_lead(
        CaptureLeadInput(name="Jane", email="jane@example.com"),
        _FakeToolContext({"case_id": case_id}),
    )

    assert result.case_id == case_id
    assert result.status == "QUALIFYING"


async def test_send_welcome_posts_to_internal_api(monkeypatch) -> None:
    case_id = "case-2"
    _patched_internal_request(
        monkeypatch,
        state_tools,
        f"/internal/cases/{case_id}/send-welcome",
        {
            "status": "sent",
            "message_id": "console_abc",
            "provider": "console",
            "delivered": False,
        },
    )

    result = await send_welcome(_FakeToolContext({"case_id": case_id}))

    assert result.status == "sent"
    assert result.message_id == "console_abc"
    assert result.provider == "console"
    assert result.delivered is False


async def test_send_welcome_reports_delivered_true_for_real_provider(monkeypatch) -> None:
    case_id = "case-2b"
    _patched_internal_request(
        monkeypatch,
        state_tools,
        f"/internal/cases/{case_id}/send-welcome",
        {
            "status": "sent",
            "message_id": "resend_abc",
            "provider": "resend",
            "delivered": True,
        },
    )

    result = await send_welcome(_FakeToolContext({"case_id": case_id}))

    assert result.delivered is True
    assert result.provider == "resend"


async def test_get_case_status_reads_authoritative_status(monkeypatch) -> None:
    case_id = "case-3"
    _patched_internal_request(
        monkeypatch,
        state_tools,
        f"/internal/cases/{case_id}/status",
        {
            "current_step": "PROPOSAL_SENT",
            "pending_signals": [],
            "latest_proposal": {"version": 1},
        },
    )

    result = await get_case_status(_FakeToolContext({"case_id": case_id}))

    assert result.current_step == "PROPOSAL_SENT"
    assert result.latest_proposal == {"version": 1}


async def test_capture_lead_requires_case_id_in_state() -> None:
    with pytest.raises(ValueError, match="case_id"):
        await capture_lead(
            CaptureLeadInput(name="Jane", email="jane@example.com"), _FakeToolContext({})
        )
