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
"""Tests for `app/tools/booking_tools.py` (Task 5) — generate_payment_link,
confirm_payment, lock_reservation — using `httpx.MockTransport`.
"""

from __future__ import annotations

import json

import httpx
import pytest

from app.tools import _internal_client, booking_tools
from app.tools.booking_tools import (
    GeneratePaymentLinkInput,
    confirm_payment,
    generate_payment_link,
    lock_reservation,
)


class _FakeToolContext:
    def __init__(self, state: dict) -> None:
        self.state = state


def _patched_internal_request(monkeypatch, expected_path, response_json, expected_body=None):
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

    monkeypatch.setattr(booking_tools, "internal_request", fake_internal_request)


async def test_generate_payment_link_posts_amount(monkeypatch) -> None:
    case_id = "case-10"
    _patched_internal_request(
        monkeypatch,
        f"/internal/cases/{case_id}/payment-link",
        {"checkout_url": "https://checkout.example.com/x", "checkout_session_id": "cs_1"},
        expected_body={"amount_usd": 1200},
    )

    result = await generate_payment_link(
        GeneratePaymentLinkInput(amount_usd=1200), _FakeToolContext({"case_id": case_id})
    )

    assert result.checkout_url == "https://checkout.example.com/x"
    assert result.checkout_session_id == "cs_1"


async def test_confirm_payment_never_trusts_llm_reads_from_server(monkeypatch) -> None:
    case_id = "case-11"
    _patched_internal_request(
        monkeypatch,
        f"/internal/cases/{case_id}/status",
        {
            "current_step": "DEPOSIT_PAID",
            "payment": {"amount": 150000, "currency": "usd"},
        },
    )

    result = await confirm_payment(_FakeToolContext({"case_id": case_id}))

    assert result.paid is True
    assert result.amount == 150000
    assert result.current_step == "DEPOSIT_PAID"


async def test_confirm_payment_reports_unpaid_when_no_payment_record(monkeypatch) -> None:
    case_id = "case-12"
    _patched_internal_request(
        monkeypatch,
        f"/internal/cases/{case_id}/status",
        {"current_step": "NEGOTIATING", "payment": None},
    )

    result = await confirm_payment(_FakeToolContext({"case_id": case_id}))

    assert result.paid is False
    assert result.amount is None


async def test_lock_reservation_returns_confirmation_number(monkeypatch) -> None:
    case_id = "case-13"
    _patched_internal_request(
        monkeypatch,
        f"/internal/cases/{case_id}/lock-reservation",
        {"confirmation_no": "SBX-ABCDEF1234", "expires_at": "2026-08-20T00:00:00Z"},
    )

    result = await lock_reservation(_FakeToolContext({"case_id": case_id}))

    assert result.confirmation_no == "SBX-ABCDEF1234"
    assert result.expires_at == "2026-08-20T00:00:00Z"


async def test_generate_payment_link_requires_case_id_in_state() -> None:
    with pytest.raises(ValueError, match="case_id"):
        await generate_payment_link(GeneratePaymentLinkInput(amount_usd=100), _FakeToolContext({}))
