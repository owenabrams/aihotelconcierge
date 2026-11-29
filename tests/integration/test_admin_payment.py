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
"""Admin manual-payment marking (``POST /api/admin/manual-payment``).

Covers the staff "mark deposit paid out-of-band" contract used when a client
pays via bank transfer / cash / mobile money (common for African banks
receiving international payments) and Stripe is bypassed:

- a successful manual marking advances the case NEGOTIATING -> DEPOSIT_PAID ->
  PRE_DEPARTURE and records a ``provider="manual"`` payment (amount in cents,
  matching the Stripe path) with the method + reference the admin entered;
- 404 for an unknown ``case_id``;
- 400 when the case is at a step where payment does not make sense;
- 422 for missing required fields, a non-positive amount, or an unknown
  payment method;
- re-marking a payment on a case already advanced past the gate (PRE_DEPARTURE)
  records the new payment without re-transitioning.

The ``api_client`` fixture runs with ``AUTH_DISABLED=true`` (synthetic
super-admin), so the ``require_staff``-gated ``/api/admin/*`` route is
reachable without a bearer token — same as the other admin-route tests.
"""

from __future__ import annotations

import pytest

from .conftest import internal_headers

pytestmark = pytest.mark.usefixtures("published_package")

PACKAGE_ID = "tz-serengeti-budget-camping-6d"


async def _create_case(api_client) -> str:
    """Create a fresh case (INQUIRY_RECEIVED) and return its id."""
    resp = await api_client.post(
        "/api/cases",
        json={"name": "Kofi Bankwire", "email": "kofi@example.com", "source": "website"},
    )
    assert resp.status_code == 200
    return resp.json()["case"]["id"]


async def _lead_and_proposal(api_client, case_id: str) -> None:
    """Walk a case INQUIRY_RECEIVED -> QUALIFYING -> PROPOSAL_SENT."""
    resp = await api_client.post(
        f"/internal/cases/{case_id}/lead",
        json={"name": "Kofi Bankwire", "email": "kofi@example.com", "party_size": 2},
        headers=internal_headers(),
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "QUALIFYING"

    resp = await api_client.post(
        f"/internal/cases/{case_id}/proposals",
        json={"package_id": PACKAGE_ID, "party_size": 2, "month": "jul"},
        headers=internal_headers(),
    )
    assert resp.status_code == 200
    assert resp.json()["proposal_version"] == 1


async def _case_at_negotiating(api_client) -> str:
    """Create a case and advance it to NEGOTIATING (the payment-eligible step)."""
    case_id = await _create_case(api_client)
    await _lead_and_proposal(api_client, case_id)
    resp = await api_client.post(
        "/api/webhooks/client-action",
        json={"case_id": case_id, "action": "proposal_accepted", "event_id": "evt-accept-manual"},
    )
    assert resp.status_code == 200
    assert resp.json()["case"]["current_step"] == "NEGOTIATING"
    return case_id


async def test_manual_payment_advances_case(api_client) -> None:
    case_id = await _case_at_negotiating(api_client)

    resp = await api_client.post(
        "/api/admin/manual-payment",
        json={
            "case_id": case_id,
            "amount_paid_usd": 485.5,
            "payment_method": "bank_transfer",
            "reference": "BANK-REF-12345",
            "notes": "Wire from KCB Nairobi",
        },
    )
    assert resp.status_code == 200
    case = resp.json()["case"]
    # Same advance as a Stripe-confirmed deposit: NEGOTIATING -> DEPOSIT_PAID
    # -> PRE_DEPARTURE (auto-advance), reusing payment_confirmed_callback.
    assert case["current_step"] == "PRE_DEPARTURE"

    pay = case["payment"]
    assert pay is not None
    assert pay["provider"] == "manual"
    assert pay["status"] == "confirmed"
    assert pay["payment_method"] == "bank_transfer"
    assert pay["reference"] == "BANK-REF-12345"
    assert pay["currency"] == "USD"
    # amount is stored in cents (minor units), matching the Stripe webhook
    # path, so the ops portal's /100 display is uniform across providers.
    assert pay["amount"] == 48550

    # A payment_confirmed audit event was recorded for the manual marking.
    # (`GET /api/cases/{id}/events` resolves a non-staff principal under
    # AUTH_DISABLED, so the payload is redacted — the provider/method are
    # already asserted above via the case's `payment` record.)
    events = (await api_client.get(f"/api/cases/{case_id}/events")).json()["events"]
    assert any(e["kind"] == "payment_confirmed" for e in events)


async def test_manual_payment_invalid_case_id_returns_404(api_client) -> None:
    resp = await api_client.post(
        "/api/admin/manual-payment",
        json={
            "case_id": "no-such-case",
            "amount_paid_usd": 500.0,
            "payment_method": "bank_transfer",
        },
    )
    assert resp.status_code == 404


async def test_manual_payment_wrong_step_returns_400(api_client) -> None:
    # Walk to PROPOSAL_SENT but do NOT accept the proposal — payment is not
    # valid until the case reaches NEGOTIATING.
    case_id = await _create_case(api_client)
    await _lead_and_proposal(api_client, case_id)
    step = (await api_client.get(f"/api/cases/{case_id}")).json()["case"]["current_step"]
    assert step == "PROPOSAL_SENT"

    resp = await api_client.post(
        "/api/admin/manual-payment",
        json={
            "case_id": case_id,
            "amount_paid_usd": 500.0,
            "payment_method": "cash",
        },
    )
    assert resp.status_code == 400
    assert "PROPOSAL_SENT" in resp.json()["detail"]


async def test_manual_payment_missing_required_fields_returns_422(api_client) -> None:
    # Empty body -> every required field missing.
    resp = await api_client.post("/api/admin/manual-payment", json={})
    assert resp.status_code == 422

    # case_id present but amount + method missing.
    resp = await api_client.post(
        "/api/admin/manual-payment",
        json={"case_id": "some-case"},
    )
    assert resp.status_code == 422


async def test_manual_payment_amount_must_be_positive(api_client) -> None:
    case_id = await _case_at_negotiating(api_client)

    # Zero amount -> rejected by the gt=0 constraint (422, not a 400 step error).
    resp = await api_client.post(
        "/api/admin/manual-payment",
        json={"case_id": case_id, "amount_paid_usd": 0, "payment_method": "cash"},
    )
    assert resp.status_code == 422

    # Negative amount -> likewise rejected.
    resp = await api_client.post(
        "/api/admin/manual-payment",
        json={"case_id": case_id, "amount_paid_usd": -10.0, "payment_method": "cash"},
    )
    assert resp.status_code == 422

    # The case must be untouched (still NEGOTIATING, no payment recorded).
    case = (await api_client.get(f"/api/cases/{case_id}")).json()["case"]
    assert case["current_step"] == "NEGOTIATING"
    assert case["payment"] is None


async def test_manual_payment_unknown_method_returns_422(api_client) -> None:
    case_id = await _case_at_negotiating(api_client)
    resp = await api_client.post(
        "/api/admin/manual-payment",
        json={
            "case_id": case_id,
            "amount_paid_usd": 500.0,
            "payment_method": "cryptocurrency",
        },
    )
    assert resp.status_code == 422


async def test_manual_payment_remark_on_already_paid_case(api_client) -> None:
    """Re-marking a payment on a case already past the gate (PRE_DEPARTURE)
    records the new payment without re-transitioning — the callback's
    NEGOTIATING guard skips the (now-illegal) NEGOTIATING -> DEPOSIT_PAID
    transition instead of raising InvalidStateTransitionError.
    """
    case_id = await _case_at_negotiating(api_client)

    first = await api_client.post(
        "/api/admin/manual-payment",
        json={"case_id": case_id, "amount_paid_usd": 300.0, "payment_method": "cash"},
    )
    assert first.status_code == 200
    assert first.json()["case"]["current_step"] == "PRE_DEPARTURE"
    assert first.json()["case"]["payment"]["amount"] == 30000

    # A second marking with the real bank-transfer amount + reference.
    second = await api_client.post(
        "/api/admin/manual-payment",
        json={
            "case_id": case_id,
            "amount_paid_usd": 485.5,
            "payment_method": "bank_transfer",
            "reference": "BANK-REF-99999",
        },
    )
    assert second.status_code == 200
    case = second.json()["case"]
    # Still PRE_DEPARTURE — no second transition attempted.
    assert case["current_step"] == "PRE_DEPARTURE"
    pay = case["payment"]
    assert pay["amount"] == 48550
    assert pay["payment_method"] == "bank_transfer"
    assert pay["reference"] == "BANK-REF-99999"
