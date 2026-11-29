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
"""Phase A Task 6: the full Explorer-Lite journey, one flow, PRE_DEPARTURE onward.

Complements `test_case_flow.py` (create -> ... -> DEPOSIT_PAID/PRE_DEPARTURE
auto-advance) and `test_pre_departure_endpoints.py` (per-route auth/404/409
matrix) with a single, story-shaped walk through everything Phase A adds
once a case lands in PRE_DEPARTURE: seeded checklist, two client checklist
ticks, a travel date, an agent-generated trip brief, the resulting
`pending_signals` shrinkage, and both portals' read surfaces (ops
list/pipeline filter, conversion metrics) picking the case up. Also pins the
`redact_for_client` contract for the new Phase A fields.
"""

from __future__ import annotations

import pytest

from app.adapters.payments import make_sandbox_event

from .conftest import internal_headers

pytestmark = pytest.mark.usefixtures("published_package")

PACKAGE_ID = "tz-serengeti-budget-camping-6d"  # no pre_departure_checklist_extras


async def test_pre_departure_uses_frozen_extras_and_package_scoped_definitions(api_client) -> None:
    package_id = PACKAGE_ID
    # This fixture's package is published; give it an extra before proposal
    # creation so acceptance can freeze it into the booking snapshot.
    prepared = await api_client.put(
        f"/api/admin/packages/{package_id}",
        json={"pre_departure_checklist_extras": [{"key": "frozen_extra", "label": "Frozen extra"}]},
    )
    assert prepared.status_code == 200
    definition = await api_client.post(
        "/api/admin/checklist-definitions",
        json={
            "key": "operator_package_item",
            "label": "Operator package-specific item",
            "sort_order": 50,
            "applies_to_package_ids": [package_id],
        },
    )
    assert definition.status_code == 200

    case = (
        await api_client.post("/api/cases", json={"name": "Nia", "email": "nia@example.com"})
    ).json()["case"]
    case_id = case["id"]
    assert (
        await api_client.post(
            f"/internal/cases/{case_id}/lead",
            json={"name": "Nia", "email": "nia@example.com", "party_size": 2},
            headers=internal_headers(),
        )
    ).status_code == 200
    assert (await api_client.post(
        f"/internal/cases/{case_id}/proposals",
        json={"package_id": package_id, "party_size": 2, "month": "jul"}, headers=internal_headers()
    )).status_code == 200
    assert (await api_client.post(
        "/api/webhooks/client-action",
        json={"case_id": case_id, "action": "proposal_accepted", "event_id": "freeze-extras"},
    )).status_code == 200

    # Mutate the mutable catalogue after acceptance; the booking contract wins.
    changed = await api_client.put(
        f"/api/admin/packages/{package_id}",
        json={"pre_departure_checklist_extras": [{"key": "later", "label": "Later edit"}]},
    )
    assert changed.status_code == 200

    payment = await api_client.post(
        f"/internal/cases/{case_id}/payment-link",
        json={"amount_usd": 500},
        headers=internal_headers(),
    )
    payload, signature = make_sandbox_event(
        case_id,
        amount=50000,
        checkout_session_id=payment.json()["checkout_session_id"],
        secret="test-internal-token",
    )
    assert (await api_client.post(
        "/api/webhooks/stripe", content=payload,
        headers={"Stripe-Signature": signature, "Content-Type": "application/json"},
    )).status_code == 200

    seeded = (await api_client.get(f"/api/cases/{case_id}")).json()["case"]["checklist"]
    keys = {item["key"] for item in seeded}
    assert "operator_package_item" in keys
    assert "frozen_extra" in keys
    assert "later" not in keys


async def test_full_pre_departure_journey(api_client) -> None:
    # 1. Create case.
    resp = await api_client.post(
        "/api/cases", json={"name": "Nia Traveler", "email": "nia@example.com"}
    )
    assert resp.status_code == 200
    case_id = resp.json()["case"]["id"]

    # 2. Internal lead capture -> QUALIFYING.
    resp = await api_client.post(
        f"/internal/cases/{case_id}/lead",
        json={"name": "Nia Traveler", "email": "nia@example.com", "party_size": 2},
        headers=internal_headers(),
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "QUALIFYING"

    # 3. Internal proposal -> PROPOSAL_SENT.
    resp = await api_client.post(
        f"/internal/cases/{case_id}/proposals",
        json={"package_id": PACKAGE_ID, "party_size": 2, "month": "jul"},
        headers=internal_headers(),
    )
    assert resp.status_code == 200

    # 4. Client accepts -> NEGOTIATING.
    resp = await api_client.post(
        "/api/webhooks/client-action",
        json={"case_id": case_id, "action": "proposal_accepted", "event_id": "evt-pd-accept"},
    )
    assert resp.status_code == 200
    assert resp.json()["case"]["current_step"] == "NEGOTIATING"

    # 5. Internal payment-link, then the sandbox-signed stripe webhook that
    # confirms payment (-> DEPOSIT_PAID) and auto-advances the case
    # (-> PRE_DEPARTURE) in one delivery.
    resp = await api_client.post(
        f"/internal/cases/{case_id}/payment-link",
        json={"amount_usd": 500},
        headers=internal_headers(),
    )
    assert resp.status_code == 200
    checkout_session_id = resp.json()["checkout_session_id"]

    payload, sig_header = make_sandbox_event(
        case_id, amount=50000, checkout_session_id=checkout_session_id, secret="test-internal-token"
    )
    resp = await api_client.post(
        "/api/webhooks/stripe",
        content=payload,
        headers={"Stripe-Signature": sig_header, "Content-Type": "application/json"},
    )
    assert resp.status_code == 200

    resp = await api_client.get(f"/api/cases/{case_id}")
    case = resp.json()["case"]
    assert case["current_step"] == "PRE_DEPARTURE"
    assert len(case["checklist"]) == 6, "expected the six baseline checklist items seeded"
    assert all(item["status"] == "pending" for item in case["checklist"])

    # Both legs of the auto-advance chain (NEGOTIATING->DEPOSIT_PAID webhook,
    # DEPOSIT_PAID->PRE_DEPARTURE system:auto_advance) plus the checklist
    # seed are on the audit trail before any client interaction happens.
    # (Three earlier transitions — INQUIRY_RECEIVED->QUALIFYING,
    # QUALIFYING->PROPOSAL_SENT, PROPOSAL_SENT->NEGOTIATING — precede them.)
    # `GET /api/cases/{id}/events` resolves a client (non-staff) principal
    # under AUTH_DISABLED, so this is the redacted id/ts/kind-only shape
    # (see test_ops_endpoints.py) — only `kind` counts are asserted here.
    resp = await api_client.get(f"/api/cases/{case_id}/events")
    events = resp.json()["events"]
    kinds = [e["kind"] for e in events]
    assert kinds.count("state_transition") == 5
    assert kinds.count("checklist_updated") == 1

    # 6. Client ticks two checklist items done.
    resp = await api_client.patch(
        f"/api/cases/{case_id}/checklist/visa",
        json={"status": "done", "note": "Visa on arrival confirmed"},
    )
    assert resp.status_code == 200
    visa_item = next(i for i in resp.json()["case"]["checklist"] if i["key"] == "visa")
    assert visa_item["status"] == "done"
    assert visa_item["updated_by"] == "client"

    resp = await api_client.patch(
        f"/api/cases/{case_id}/checklist/packing",
        json={"status": "done"},
    )
    assert resp.status_code == 200
    packing_item = next(i for i in resp.json()["case"]["checklist"] if i["key"] == "packing")
    assert packing_item["status"] == "done"
    assert packing_item["updated_by"] == "client"

    resp = await api_client.get(f"/internal/cases/{case_id}/checklist", headers=internal_headers())
    assert resp.status_code == 200
    progress = resp.json()["progress"]
    assert progress == {"done": 2, "total": 6}

    # 7. Client sets a travel date -> travel_date_missing drops out of
    # pending_signals; checklist_incomplete:4 and trip_brief_missing remain.
    resp = await api_client.put(
        f"/api/cases/{case_id}/travel-date", json={"travel_date": "2027-06-15"}
    )
    assert resp.status_code == 200
    after_travel_date = resp.json()["case"]
    assert after_travel_date["travel_date"] == "2027-06-15"
    signals = set(after_travel_date["pending_signals"])
    assert "travel_date_missing" not in signals
    assert "checklist_incomplete:4" in signals
    assert "trip_brief_missing" in signals

    # 8. Internal (agent-side) trip-brief generation persists version 1 and
    # a `trip_brief_generated` audit event.
    resp = await api_client.post(
        f"/internal/cases/{case_id}/trip-brief",
        json={
            "summary": "A week among the plains of the Serengeti, tailored to your dates.",
            "sections": [
                {"heading": "Weather", "body": "Expect warm days and cool nights in June."},
                {"heading": "Getting there", "body": "Fly into Kilimanjaro International."},
            ],
        },
        headers=internal_headers(),
    )
    assert resp.status_code == 200
    brief_body = resp.json()
    assert brief_body["version"] == 1
    assert brief_body["url"] == f"/api/cases/{case_id}/trip-brief"

    resp = await api_client.get(f"/api/cases/{case_id}/events")
    events = resp.json()["events"]
    assert "trip_brief_generated" in [e["kind"] for e in events]

    # 9. GET .../trip-brief serves the rendered HTML, escaped, with the
    # client's name in it.
    resp = await api_client.get(f"/api/cases/{case_id}/trip-brief")
    assert resp.status_code == 200
    assert "text/html" in resp.headers["content-type"]
    assert "Nia Traveler" in resp.text
    assert "A week among the plains" in resp.text
    assert "Expect warm days" in resp.text

    # 10. pending_signals now only reflects the remaining incomplete items —
    # travel_date_missing and trip_brief_missing are both gone.
    resp = await api_client.get(f"/api/cases/{case_id}")
    case = resp.json()["case"]
    assert case["pending_signals"] == ["checklist_incomplete:4"]
    assert case["trip_brief"]["version"] == 1
    assert case["trip_brief"]["url"] == f"/api/cases/{case_id}/trip-brief"

    # 11. redact_for_client keeps the Phase A fields visible to the client —
    # they are not internal-only like escalation detail. Under
    # AUTH_DISABLED, `require_case_access` on the public GET route resolves
    # a synthetic *client* (non-staff) principal, so this response is
    # already the redacted variant.
    assert case["redacted_for_client"] is True
    assert case["checklist"], "checklist must survive redaction"
    assert case["trip_brief"] is not None, "trip_brief must survive redaction"
    assert case["travel_date"] == "2027-06-15", "travel_date must survive redaction"
    assert case["pending_signals"] == ["checklist_incomplete:4"], (
        "pending_signals must survive redaction"
    )

    # 12. Ops list/pipeline (staff route) includes the PRE_DEPARTURE case,
    # both unfiltered and filtered by step.
    resp = await api_client.get("/api/cases")
    assert resp.status_code == 200
    all_case_ids = [c["id"] for c in resp.json()["cases"]]
    assert case_id in all_case_ids

    resp = await api_client.get("/api/cases", params={"step": "PRE_DEPARTURE"})
    assert resp.status_code == 200
    pre_departure_ids = [c["id"] for c in resp.json()["cases"]]
    assert case_id in pre_departure_ids
    pre_departure_case = next(c for c in resp.json()["cases"] if c["id"] == case_id)
    assert pre_departure_case["checklist"]
    assert pre_departure_case["trip_brief"]["version"] == 1

    # 13. GET /api/metrics/conversion includes the case: it counts toward
    # PRE_DEPARTURE and toward deposit conversion (payment is on file).
    resp = await api_client.get("/api/metrics/conversion")
    assert resp.status_code == 200
    metrics = resp.json()
    assert metrics["total_cases"] >= 1
    assert metrics["counts_by_step"].get("PRE_DEPARTURE", 0) >= 1
    assert metrics["deposit_conversion_rate"] > 0.0
