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
"""Integration tests for Phase 3 Safari Multi-Installment Balance & Extra-Costs Folio Ledger."""

from __future__ import annotations

import re

import pytest

from app.adapters.payments import make_sandbox_event
from .conftest import internal_headers

pytestmark = pytest.mark.usefixtures("published_package")

PACKAGE_ID = "tz-serengeti-budget-camping-6d"
EMOJI_RE = re.compile(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]")


async def _setup_negotiating_case(api_client) -> tuple[str, int]:
    """Create a case, walk through lead + proposal, accept proposal -> NEGOTIATING."""
    resp = await api_client.post(
        "/api/cases",
        json={"name": "Amina Folio", "email": "amina.folio@example.com", "source": "website"},
    )
    assert resp.status_code == 200
    case_id = resp.json()["case"]["id"]

    lead = await api_client.post(
        f"/internal/cases/{case_id}/lead",
        json={"name": "Amina Folio", "email": "amina.folio@example.com", "party_size": 2},
        headers=internal_headers(),
    )
    assert lead.status_code == 200

    prop = await api_client.post(
        f"/internal/cases/{case_id}/proposals",
        json={"package_id": PACKAGE_ID, "party_size": 2, "month": "jul"},
        headers=internal_headers(),
    )
    assert prop.status_code == 200
    case_resp = await api_client.get(f"/api/cases/{case_id}")
    assert case_resp.status_code == 200
    price_usd = int(round(case_resp.json()["case"]["latest_proposal"]["price_usd"]))

    acc = await api_client.post(
        "/api/webhooks/client-action",
        json={"case_id": case_id, "action": "proposal_accepted", "event_id": "evt-acc-folio"},
    )
    assert acc.status_code == 200
    assert acc.json()["case"]["current_step"] == "NEGOTIATING"
    return case_id, price_usd


async def test_multi_installment_balance_and_extra_charges_lifecycle(api_client) -> None:
    case_id, pkg_price_usd = await _setup_negotiating_case(api_client)
    pkg_total_cents = pkg_price_usd * 100
    deposit_cents = round(pkg_price_usd * 0.30) * 100

    # 1. Deposit payment via sandbox webhook -> auto-advances to PRE_DEPARTURE
    dep_payload, dep_sig = make_sandbox_event(case_id, amount=deposit_cents, payment_kind="deposit")
    wh_dep = await api_client.post(
        "/api/webhooks/stripe",
        content=dep_payload,
        headers={"Content-Type": "application/json", "Stripe-Signature": dep_sig},
    )
    assert wh_dep.status_code == 200

    c1 = (await api_client.get(f"/api/cases/{case_id}")).json()["case"]
    assert c1["current_step"] == "PRE_DEPARTURE"
    assert c1["folio"]["status"] == "deposit_paid"
    assert c1["folio"]["installment_count"] == 1
    assert c1["folio"]["paid_total_cents"] == deposit_cents
    assert c1["folio"]["balance_due_cents"] == pkg_total_cents - deposit_cents

    # 2. Client requests a partial balance installment checkout link
    partial_usd = 500
    link_ok = await api_client.get(
        f"/api/cases/{case_id}/payment-link",
        params={"kind": "balance", "amount_usd": partial_usd},
    )
    assert link_ok.status_code == 200
    body_link = link_ok.json()
    assert body_link["amount_usd"] == partial_usd
    assert body_link["kind"] == "balance"
    assert f"amount_cents={partial_usd * 100}" in body_link["checkout_url"]

    # Over-balance requests must be rejected cleanly with 400
    link_over = await api_client.get(
        f"/api/cases/{case_id}/payment-link",
        params={"kind": "balance", "amount_usd": 999999},
    )
    assert link_over.status_code == 400

    # Confirm the partial balance installment via sandbox webhook (stays PRE_DEPARTURE)
    bal_payload, bal_sig = make_sandbox_event(case_id, amount=partial_usd * 100, payment_kind="balance")
    wh_bal = await api_client.post(
        "/api/webhooks/stripe",
        content=bal_payload,
        headers={"Content-Type": "application/json", "Stripe-Signature": bal_sig},
    )
    assert wh_bal.status_code == 200

    c2 = (await api_client.get(f"/api/cases/{case_id}")).json()["case"]
    assert c2["current_step"] == "PRE_DEPARTURE"
    assert c2["folio"]["status"] == "partially_paid"
    assert c2["folio"]["installment_count"] == 2
    assert c2["folio"]["paid_total_cents"] == deposit_cents + partial_usd * 100

    # 3. Staff adds an extra charge during PRE_DEPARTURE -> balance increases
    chg_resp = await api_client.post(
        f"/api/cases/{case_id}/folio/charges",
        json={
            "category": "activity",
            "title": "Seronera Dawn Balloon Flight",
            "description": "Shared sunrise basket flight for 2 guests",
            "amount_usd": 1100.0,
        },
    )
    assert chg_resp.status_code == 200
    c3 = chg_resp.json()["case"]
    balloon_charge = c3["folio"]["extra_charges"][0]
    assert balloon_charge["status"] == "open"
    assert c3["folio"]["extras_open_cents"] == 110000
    expected_due_after_extra = (pkg_total_cents + 110000) - (deposit_cents + partial_usd * 100)
    assert c3["folio"]["balance_due_cents"] == expected_due_after_extra

    # 4. Honest-UI check: client submits a non-card Mobile Money notice; paid_total must NOT change
    notice_resp = await api_client.post(
        f"/api/cases/{case_id}/payment-submission",
        json={
            "method": "mobile_money",
            "kind": "balance",
            "amount_usd": expected_due_after_extra / 100,
            "provider_label": "MTN Mobile Money",
            "phone_number": "+256 772 555 010",
            "reference": "MOMO-REF-772",
        },
    )
    assert notice_resp.status_code == 200
    assert notice_resp.json()["status"] == "pending_verification"
    c4 = notice_resp.json()["case"]
    assert c4["folio"]["paid_total_cents"] == deposit_cents + partial_usd * 100

    # 5. Ops settles exact remaining package + extra charge -> balloon charge auto-settles
    manual_resp = await api_client.post(
        "/api/admin/manual-payment",
        json={
            "case_id": case_id,
            "amount_paid_usd": expected_due_after_extra / 100,
            "payment_method": "mobile_money",
            "payment_kind": "extra_settlement",
            "reference": "MOMO-REF-772",
        },
    )
    assert manual_resp.status_code == 200
    c5 = manual_resp.json()["case"]
    assert c5["folio"]["balance_due_cents"] == 0
    assert c5["folio"]["status"] == "paid_in_full"
    assert c5["folio"]["installment_count"] == 3
    assert c5["folio"]["extra_charges"][0]["status"] == "settled"
    assert c5["folio"]["extras_open_cents"] == 0

    # 6. Transition into IN_TRIP, add lodge extra -> status becomes balance_due_extras, then void it
    tr_resp = await api_client.post(
        f"/api/cases/{case_id}/transition",
        json={"to_step": "IN_TRIP", "reason": "Expedition departed"},
    )
    assert tr_resp.status_code == 200

    lodge_chg = await api_client.post(
        f"/api/cases/{case_id}/folio/charges",
        json={
            "category": "lodge_incidentals",
            "title": "Lodge Sundowner & Laundry Tab",
            "amount_usd": 95.0,
        },
    )
    assert lodge_chg.status_code == 200
    lodge_chg_id = lodge_chg.json()["charge"]["id"]
    assert lodge_chg.json()["folio"]["status"] == "balance_due_extras"
    assert lodge_chg.json()["folio"]["balance_due_cents"] == 9500

    void_resp = await api_client.post(
        f"/api/cases/{case_id}/folio/charges/{lodge_chg_id}/void",
        json={"reason": "Complimentary GM waiver for honeymoon upgrade"},
    )
    assert void_resp.status_code == 200
    void_folio = void_resp.json()["folio"]
    assert void_folio["status"] == "paid_in_full"
    assert void_folio["balance_due_cents"] == 0
    # Charge is never deleted — audit trail preserves status='voided' + reason
    voided_row = next(c for c in void_folio["extra_charges"] if c["id"] == lodge_chg_id)
    assert voided_row["status"] == "voided"
    assert "GM waiver" in voided_row["void_reason"]

    events = (await api_client.get(f"/api/cases/{case_id}/events")).json()["events"]
    assert any(e["kind"] == "folio_charge_added" for e in events)
    assert any(e["kind"] == "folio_charge_voided" for e in events)

    # 7. Editorial HTML & PDF Statement / Receipt checks (and zero raw Unicode emojis)
    html_stmt = await api_client.get(f"/api/cases/{case_id}/folio/statement")
    assert html_stmt.status_code == 200
    assert "text/html" in html_stmt.headers.get("content-type", "")
    html_text = html_stmt.text
    assert "Seronera Dawn Balloon Flight" in html_text
    assert "Lodge Sundowner &amp; Laundry Tab" in html_text
    assert "MOMO-REF-772" in html_text
    assert not EMOJI_RE.search(html_text)

    pdf_stmt = await api_client.get(f"/api/cases/{case_id}/folio/statement/pdf")
    assert pdf_stmt.status_code == 200
    assert "application/pdf" in pdf_stmt.headers.get("content-type", "")
    assert pdf_stmt.content.startswith(b"%PDF-")
