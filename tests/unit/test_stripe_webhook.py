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
"""Stripe webhook signature verification + event mapping tests.

Builds signed payloads by hand using the same HMAC scheme Stripe's SDK uses
(`t=<timestamp>,v1=hmac_sha256(secret, f"{t}.{payload}")`), so no network
access or Stripe test keys are required.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import time

import pytest

from app.adapters.payments import StripeCheckoutProvider
from app.settings import Settings

WEBHOOK_SECRET = "whsec_test_secret"


def _sign(payload: bytes, secret: str, timestamp: int | None = None) -> str:
    ts = timestamp if timestamp is not None else int(time.time())
    signed_payload = f"{ts}.{payload.decode('utf-8')}"
    signature = hmac.new(secret.encode("utf-8"), signed_payload.encode("utf-8"), hashlib.sha256)
    return f"t={ts},v1={signature.hexdigest()}"


def _checkout_completed_payload(
    *,
    event_id: str = "evt_test_1",
    case_id: str = "case-123",
    proposal_version: str = "2",
    checkout_session_id: str = "cs_test_1",
    amount_total: int = 145000,
    currency: str = "usd",
) -> bytes:
    body = {
        "id": event_id,
        "type": "checkout.session.completed",
        "data": {
            "object": {
                "id": checkout_session_id,
                "amount_total": amount_total,
                "currency": currency,
                "metadata": {"case_id": case_id, "proposal_version": proposal_version},
            }
        },
    }
    return json.dumps(body).encode("utf-8")


@pytest.fixture
def provider() -> StripeCheckoutProvider:
    settings = Settings(
        STRIPE_API_KEY="sk_test_dummy",
        STRIPE_WEBHOOK_SECRET=WEBHOOK_SECRET,
        _env_file=None,
    )
    return StripeCheckoutProvider(settings)


def test_valid_signature_maps_event_correctly(provider: StripeCheckoutProvider) -> None:
    payload = _checkout_completed_payload()
    sig_header = _sign(payload, WEBHOOK_SECRET)

    event = provider.verify_webhook(payload, sig_header)

    assert event.event_id == "evt_test_1"
    assert event.type == "checkout.session.completed"
    assert event.checkout_session_id == "cs_test_1"
    assert event.amount == 145000
    assert event.currency == "usd"
    assert event.case_id == "case-123"


def test_invalid_signature_raises_value_error(provider: StripeCheckoutProvider) -> None:
    payload = _checkout_completed_payload()
    bad_sig_header = _sign(payload, "wrong_secret")

    with pytest.raises(ValueError):
        provider.verify_webhook(payload, bad_sig_header)


def test_tampered_payload_is_rejected(provider: StripeCheckoutProvider) -> None:
    payload = _checkout_completed_payload()
    sig_header = _sign(payload, WEBHOOK_SECRET)

    tampered_payload = _checkout_completed_payload(amount_total=1)

    with pytest.raises(ValueError):
        provider.verify_webhook(tampered_payload, sig_header)


def test_replayed_payload_still_verifies_but_caller_must_dedupe(
    provider: StripeCheckoutProvider,
) -> None:
    """Signature verification alone doesn't dedupe — that's `CaseRepository`'s job
    (`was_webhook_processed`/`mark_webhook_processed`). Confirm replays verify
    identically to the original so the dedupe layer sees the same `event_id`.
    """
    payload = _checkout_completed_payload(event_id="evt_replayed")
    sig_header = _sign(payload, WEBHOOK_SECRET)

    first = provider.verify_webhook(payload, sig_header)
    second = provider.verify_webhook(payload, sig_header)

    assert first.event_id == second.event_id == "evt_replayed"


def test_missing_case_id_metadata_raises_value_error(provider: StripeCheckoutProvider) -> None:
    payload = json.dumps(
        {
            "id": "evt_no_case",
            "type": "checkout.session.completed",
            "data": {
                "object": {
                    "id": "cs_no_case",
                    "amount_total": 1000,
                    "currency": "usd",
                    "metadata": {},
                }
            },
        }
    ).encode("utf-8")
    sig_header = _sign(payload, WEBHOOK_SECRET)

    with pytest.raises(ValueError):
        provider.verify_webhook(payload, sig_header)


def test_unsupported_event_type_raises_value_error(provider: StripeCheckoutProvider) -> None:
    payload = json.dumps(
        {
            "id": "evt_other",
            "type": "checkout.session.expired",
            "data": {"object": {"id": "cs_x", "metadata": {"case_id": "case-1"}}},
        }
    ).encode("utf-8")
    sig_header = _sign(payload, WEBHOOK_SECRET)

    with pytest.raises(ValueError):
        provider.verify_webhook(payload, sig_header)
