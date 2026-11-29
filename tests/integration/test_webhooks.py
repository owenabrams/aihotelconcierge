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
"""Webhook + internal-API auth edge cases against `app/fast_api_app.py`."""

from __future__ import annotations

import json

import pytest

from app.adapters.payments import _sandbox_signature, make_sandbox_event

from .conftest import internal_headers

pytestmark = pytest.mark.usefixtures("published_package")



async def test_stripe_webhook_bad_signature_returns_400(api_client) -> None:
    payload = json.dumps({"scheme": "sandbox_v1", "event": {}}).encode("utf-8")
    bad_sig = _sandbox_signature(payload, "wrong-secret")
    resp = await api_client.post(
        "/api/webhooks/stripe",
        content=payload,
        headers={"Stripe-Signature": bad_sig, "Content-Type": "application/json"},
    )
    assert resp.status_code == 400


async def test_stripe_webhook_duplicate_event_is_noop(api_client) -> None:
    resp = await api_client.post(
        "/api/cases", json={"name": "Dup Case", "email": "dup@example.com"}
    )
    case_id = resp.json()["case"]["id"]
    await api_client.post(
        f"/internal/cases/{case_id}/lead",
        json={"name": "Dup Case", "email": "dup@example.com"},
        headers=internal_headers(),
    )
    await api_client.post(
        f"/internal/cases/{case_id}/proposals",
        json={"package_id": "tz-serengeti-budget-camping-6d", "party_size": 2, "month": "jul"},
        headers=internal_headers(),
    )
    await api_client.post(
        "/api/webhooks/client-action",
        json={"case_id": case_id, "action": "proposal_accepted", "event_id": "evt-dup-accept"},
    )

    payload, sig_header = make_sandbox_event(
        case_id, amount=12345, secret="test-internal-token"
    )
    headers = {"Stripe-Signature": sig_header, "Content-Type": "application/json"}

    resp = await api_client.post("/api/webhooks/stripe", content=payload, headers=headers)
    assert resp.status_code == 200

    resp = await api_client.get(f"/api/cases/{case_id}/events")
    events_after_first = resp.json()["events"]
    payment_events_after_first = [e for e in events_after_first if e["kind"] == "payment_confirmed"]
    assert len(payment_events_after_first) == 1

    # Duplicate delivery of the same signed event: 200, no-op, no extra audit entry.
    resp = await api_client.post("/api/webhooks/stripe", content=payload, headers=headers)
    assert resp.status_code == 200

    resp = await api_client.get(f"/api/cases/{case_id}/events")
    events_after_second = resp.json()["events"]
    payment_events_after_second = [
        e for e in events_after_second if e["kind"] == "payment_confirmed"
    ]
    assert len(payment_events_after_second) == 1
    assert len(events_after_second) == len(events_after_first)


async def test_client_action_from_wrong_state_returns_409(api_client) -> None:
    resp = await api_client.post(
        "/api/cases", json={"name": "Wrong State", "email": "ws@example.com"}
    )
    case_id = resp.json()["case"]["id"]

    # Case is still at INQUIRY_RECEIVED (no lead captured, no proposal yet) —
    # proposal_accepted is only valid from PROPOSAL_SENT.
    resp = await api_client.post(
        "/api/webhooks/client-action",
        json={"case_id": case_id, "action": "proposal_accepted", "event_id": "evt-wrong-state"},
    )
    assert resp.status_code == 409


async def test_internal_api_without_bearer_token_returns_401(api_client) -> None:
    resp = await api_client.post("/api/cases", json={"name": "No Token", "email": "nt@example.com"})
    case_id = resp.json()["case"]["id"]

    resp = await api_client.post(
        f"/internal/cases/{case_id}/lead", json={"name": "No Token", "email": "nt@example.com"}
    )
    assert resp.status_code == 401

    resp = await api_client.post(
        f"/internal/cases/{case_id}/lead",
        json={"name": "No Token", "email": "nt@example.com"},
        headers={"Authorization": "Bearer wrong-token"},
    )
    assert resp.status_code == 401


async def test_sandbox_pay_page_is_404_when_stripe_mode(api_client, monkeypatch) -> None:
    """`/client/pay-sandbox/*` must not exist (or hand out signed sandbox
    payloads) when a real payment provider is configured."""
    from app.settings import get_settings

    resp = await api_client.post(
        "/api/cases", json={"name": "Sbx Gate", "email": "sbx@example.com"}
    )
    case_id = resp.json()["case"]["id"]

    # Sandbox mode (fixture default): the page is served.
    resp = await api_client.get(f"/client/pay-sandbox/{case_id}")
    assert resp.status_code == 200

    # Flip to stripe mode: the page must 404.
    monkeypatch.setenv("PAYMENT_PROVIDER", "stripe")
    get_settings.cache_clear()
    try:
        resp = await api_client.get(f"/client/pay-sandbox/{case_id}")
        assert resp.status_code == 404
    finally:
        monkeypatch.setenv("PAYMENT_PROVIDER", "sandbox")
        get_settings.cache_clear()
