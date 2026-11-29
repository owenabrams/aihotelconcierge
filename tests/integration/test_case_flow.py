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
"""End-to-end case flow through `app/fast_api_app.py`, httpx `ASGITransport`.

Walks the full MVP journey: create case -> internal lead capture (->
QUALIFYING) -> internal proposal (-> PROPOSAL_SENT, tokenized artifact
serves) -> client-action proposal_accepted (-> NEGOTIATING) -> internal
payment-link -> sandbox-signed stripe webhook (-> DEPOSIT_PAID). Asserts the
honest-UI contract (`current_step` in every response matches the DB) and
that the full audit trail is ordered and complete.
"""

from __future__ import annotations

import pytest

from app.adapters.payments import make_sandbox_event
from app.settings import get_settings

from .conftest import internal_headers

pytestmark = pytest.mark.usefixtures("published_package")

PACKAGE_ID = "tz-serengeti-budget-camping-6d"


async def test_full_case_flow_to_deposit_paid(api_client) -> None:
    # 1. Create case (no auth required, rate-limited).
    resp = await api_client.post(
        "/api/cases", json={"name": "Amara Test", "email": "amara@example.com", "source": "website"}
    )
    assert resp.status_code == 200
    case = resp.json()["case"]
    case_id = case["id"]
    assert case["current_step"] == "INQUIRY_RECEIVED"

    # 2. Internal lead capture -> QUALIFYING.
    resp = await api_client.post(
        f"/internal/cases/{case_id}/lead",
        json={"name": "Amara Test", "email": "amara@example.com", "party_size": 2},
        headers=internal_headers(),
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "QUALIFYING"

    resp = await api_client.get(f"/api/cases/{case_id}")
    assert resp.status_code == 200
    assert resp.json()["case"]["current_step"] == "QUALIFYING"

    # 3. Internal proposal creation -> PROPOSAL_SENT, artifact exists + is tokenized.
    resp = await api_client.post(
        f"/internal/cases/{case_id}/proposals",
        json={"package_id": PACKAGE_ID, "party_size": 2, "month": "jul"},
        headers=internal_headers(),
    )
    assert resp.status_code == 200
    proposal_body = resp.json()
    assert proposal_body["proposal_version"] == 1
    proposal_url = proposal_body["url"]

    resp = await api_client.get(f"/api/cases/{case_id}")
    case_after_proposal = resp.json()["case"]
    assert case_after_proposal["current_step"] == "PROPOSAL_SENT"
    assert len(case_after_proposal["proposals"]) == 1

    # Fetch the tokenized proposal artifact directly (relative path, same app).
    proposal_path = proposal_url.split("://", 1)[1].split("/", 1)[1]
    resp = await api_client.get(f"/{proposal_path}")
    assert resp.status_code == 200
    assert "text/html" in resp.headers["content-type"]

    # Bad/missing token -> 403.
    resp = await api_client.get(f"/api/proposals/{case_id}/1", params={"t": "not-the-real-token"})
    assert resp.status_code == 403
    resp = await api_client.get(f"/api/proposals/{case_id}/1")
    assert resp.status_code == 403

    # Unknown version -> 404 (valid-shaped but wrong token still 403 first; check missing file).
    resp = await api_client.get(f"/api/proposals/{case_id}/99", params={"t": "x"})
    assert resp.status_code == 403  # token won't verify for version 99 either

    # 4. Client action: proposal_accepted -> NEGOTIATING.
    resp = await api_client.post(
        "/api/webhooks/client-action",
        json={"case_id": case_id, "action": "proposal_accepted", "event_id": "evt-accept-1"},
    )
    assert resp.status_code == 200
    assert resp.json()["case"]["current_step"] == "NEGOTIATING"

    # 5. Internal payment-link -> sandbox checkout URL.
    resp = await api_client.post(
        f"/internal/cases/{case_id}/payment-link",
        json={"amount_usd": 500},
        headers=internal_headers(),
    )
    assert resp.status_code == 200
    payment_link_body = resp.json()
    assert "pay-sandbox" in payment_link_body["checkout_url"]
    checkout_session_id = payment_link_body["checkout_session_id"]

    # 5b. Client-facing GET /api/cases/{id}/payment-link (Task 9's public,
    # client-token-gated equivalent) also returns a usable sandbox checkout
    # URL, with the amount derived server-side from the proposal price and
    # DEPOSIT_PCT (never trusting client input).
    resp = await api_client.get(f"/api/cases/{case_id}/payment-link")
    assert resp.status_code == 200
    client_payment_link_body = resp.json()
    assert "pay-sandbox" in client_payment_link_body["checkout_url"]
    expected_deposit_usd = round(
        case_after_proposal["proposals"][-1]["price_usd"]
        * get_settings().DEPOSIT_PCT
        / 100
    )
    assert client_payment_link_body["amount_usd"] == expected_deposit_usd

    # 6. Sandbox-signed stripe webhook -> DEPOSIT_PAID, then auto-advanced to
    # PRE_DEPARTURE by the resume handler (Phase A Task 2).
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
    final_case = resp.json()["case"]
    assert final_case["current_step"] == "PRE_DEPARTURE"
    assert final_case["payment"] is not None
    assert final_case["payment"]["amount"] == 50000

    # 7. Full audit trail exists, ordered, and honest-UI: current_step always matched DB.
    resp = await api_client.get(f"/api/cases/{case_id}/events")
    assert resp.status_code == 200
    events = resp.json()["events"]
    kinds = [e["kind"] for e in events]
    assert "state_transition" in kinds
    assert "proposal_created" in kinds
    assert "client_action" in kinds
    assert "payment_confirmed" in kinds
    # Both legs of the auto-advance chain: NEGOTIATING->DEPOSIT_PAID (webhook)
    # and DEPOSIT_PAID->PRE_DEPARTURE (system:auto_advance).
    assert kinds.count("state_transition") >= 2
    timestamps = [e["ts"] for e in events]
    assert timestamps == sorted(timestamps)


async def test_metrics_conversion_reflects_deposit_paid_case(api_client) -> None:
    resp = await api_client.post(
        "/api/cases", json={"name": "Metrics Case", "email": "m@example.com"}
    )
    case_id = resp.json()["case"]["id"]
    await api_client.post(
        f"/internal/cases/{case_id}/lead",
        json={"name": "Metrics Case", "email": "m@example.com"},
        headers=internal_headers(),
    )

    resp = await api_client.get("/api/metrics/conversion")
    assert resp.status_code == 200
    body = resp.json()
    assert body["total_cases"] == 1
    assert "QUALIFYING" in body["counts_by_step"]
    assert body["deposit_conversion_rate"] == 0.0


async def test_escalation_create_and_resolve_unblocks_thread(api_client) -> None:
    resp = await api_client.post(
        "/api/cases", json={"name": "Esc Case", "email": "esc@example.com"}
    )
    case_id = resp.json()["case"]["id"]

    resp = await api_client.post(
        f"/internal/cases/{case_id}/escalations",
        json={"reason": "discount_over_policy", "context": "client wants 50% off"},
        headers=internal_headers(),
    )
    assert resp.status_code == 200
    escalation_id = resp.json()["escalation_id"]

    resp = await api_client.get(f"/api/cases/{case_id}")
    assert resp.json()["case"]["escalation_blocked"] is True

    resp = await api_client.post(
        f"/api/cases/{case_id}/escalations/{escalation_id}/resolve",
        json={"resolution": "approved 15% one-time discount"},
    )
    assert resp.status_code == 200
    assert resp.json()["case"]["escalation_blocked"] is False


async def test_concurrent_internal_tool_calls_do_not_lose_updates(api_client) -> None:
    """Covers a real prod bug found live: ADK dispatches every tool call the
    model requests in a single turn concurrently (`asyncio.gather` in
    `google.adk.flows.llm_flows.functions`), so e.g. `capture_lead` and
    `add_to_wishlist` (both plausible in the same `transfer_to_agent` turn)
    fire their `/internal/*` requests to this FastAPI app at the same time.
    Before `CaseRepository.save_with_retry`, whichever request's `repo.save()`
    lost the optimistic-concurrency race raised an unhandled `ValueError` that
    surfaced to the client as an uncaught 500 and silently dropped that
    request's update. Both requests here must succeed (200) and both of their
    writes must be visible on the final case -- nothing lost.
    """
    import asyncio

    resp = await api_client.post(
        "/api/cases", json={"name": "Concurrent Test", "email": "concurrent@example.com"}
    )
    case_id = resp.json()["case"]["id"]

    lead_call = api_client.post(
        f"/internal/cases/{case_id}/lead",
        json={"name": "Concurrent Test", "email": "concurrent@example.com", "party_size": 4},
        headers=internal_headers(),
    )
    wishlist_call = api_client.post(
        f"/internal/cases/{case_id}/wishlist",
        json={"item": "hot air balloon safari"},
        headers=internal_headers(),
    )
    matches_call = api_client.post(
        f"/internal/cases/{case_id}/matches",
        json={"matches": [{"package_id": PACKAGE_ID, "score": 0.9}]},
        headers=internal_headers(),
    )

    lead_resp, wishlist_resp, matches_resp = await asyncio.gather(
        lead_call, wishlist_call, matches_call
    )

    assert lead_resp.status_code == 200, lead_resp.text
    assert wishlist_resp.status_code == 200, wishlist_resp.text
    assert matches_resp.status_code == 200, matches_resp.text

    resp = await api_client.get(f"/api/cases/{case_id}")
    case = resp.json()["case"]
    # All three concurrent writers' updates landed -- none lost the race.
    assert case["preferences"]["party_size"] == 4
    assert case["wishlist"] == ["hot air balloon safari"]
    assert len(case["latest_matches"]) == 1
    assert case["latest_matches"][0]["package_id"] == PACKAGE_ID


async def test_root_path_redirects_to_client_portal(api_client) -> None:
    """A bare visit to the service URL (no path) should not 404.

    There is no route mounted at `/` itself -- the real entry points are the
    static-mounted portals (`/client/`, `/ops/`, `/admin/`). Confirmed live:
    visiting the bare Cloud Run service URL returned `{"detail":"Not
    Found"}`, which looks like a broken deployment. `/` now redirects to the
    client portal instead.
    """
    resp = await api_client.get("/", follow_redirects=False)
    assert resp.status_code in (302, 307)
    assert resp.headers["location"] == "/client/"


# Chat-turn behavior (offline+deterministic, real agent runner wiring) is
# covered end-to-end by tests/integration/test_chat_stream.py (Task 8).
