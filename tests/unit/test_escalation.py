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
"""Tests for `app/tools/escalation_tools.py::notify_salesperson` (Task 5).

Uses `httpx.MockTransport` to stand in for the internal API (Task 6 builds
the real `/internal/cases/{id}/escalations` route) — see
`app/tools/_internal_client.py::internal_request`, which accepts a
`transport` override purely for tests.
"""

from __future__ import annotations

import json

import httpx
import pytest

from app.tools import _internal_client, escalation_tools
from app.tools.escalation_tools import NotifySalespersonInput, notify_salesperson


class _FakeToolContext:
    """Minimal stand-in for `google.adk.tools.ToolContext` exposing `.state`."""

    def __init__(self, state: dict) -> None:
        self.state = state


def _mock_transport(expected_path: str, response_json: dict, expected_body: dict | None = None):
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == expected_path
        assert request.headers.get("Authorization") == "Bearer test-internal-token"
        if expected_body is not None:
            assert json.loads(request.content) == expected_body
        return httpx.Response(200, json=response_json)

    return httpx.MockTransport(handler)


@pytest.fixture(autouse=True)
def _internal_api_settings(monkeypatch) -> None:
    from app.settings import Settings, get_settings

    monkeypatch.setattr(
        "app.tools._internal_client.get_settings",
        lambda: Settings(
            INTERNAL_API_TOKEN="test-internal-token",  # noqa: S106
            INTERNAL_API_BASE="http://internal.test",
        ),
    )
    get_settings.cache_clear()


async def test_notify_salesperson_posts_and_returns_escalation_id(monkeypatch) -> None:
    case_id = "case-777"
    body = {"reason": "discount_over_policy", "context": "client asked for 40% off"}
    transport = _mock_transport(
        f"/internal/cases/{case_id}/escalations",
        {"escalation_id": "esc-1"},
        expected_body=body,
    )

    async def fake_internal_request(method, path, *, json=None, params=None, timeout=10.0):
        return await _internal_client.internal_request(
            method, path, json=json, params=params, transport=transport, timeout=timeout
        )

    monkeypatch.setattr(escalation_tools, "internal_request", fake_internal_request)

    tool_context = _FakeToolContext({"case_id": case_id})
    result = await notify_salesperson(
        NotifySalespersonInput(reason=body["reason"], context=body["context"]), tool_context
    )

    assert result.escalation_id == "esc-1"


async def test_notify_salesperson_raises_without_case_id_in_state() -> None:
    tool_context = _FakeToolContext({})
    with pytest.raises(ValueError, match="case_id"):
        await notify_salesperson(
            NotifySalespersonInput(reason="legal_or_refund_question", context="refund ask"),
            tool_context,
        )
