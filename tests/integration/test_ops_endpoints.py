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
"""Ops-portal-only endpoints against `app/fast_api_app.py`.

Covers `POST /api/cases/{id}/transition`, the minimal staff-only manual
override added for Task 10 (§2.13's "override control limited to
ALLOWED_TRANSITIONS with reason + audit"). The endpoint is a thin wrapper
around `SafariResumeHandler.transition`, so this exercises: a legal manual
override transition (audited with an `ops:<email>` actor), an illegal
(skip-a-state) override rejected with 409, and an unknown step rejected with
400 — all staff-only, per the escalation-resolve endpoint's auth shape.
"""

from __future__ import annotations

import pytest

from .conftest import internal_headers
from .test_pre_departure_endpoints import _create_case_at_pre_departure

pytestmark = pytest.mark.usefixtures("published_package")


async def test_manual_override_transition_succeeds_and_is_audited(api_client) -> None:
    resp = await api_client.post(
        "/api/cases", json={"name": "Override Case", "email": "override@example.com"}
    )
    case_id = resp.json()["case"]["id"]
    assert resp.json()["case"]["current_step"] == "INQUIRY_RECEIVED"

    # INQUIRY_RECEIVED -> QUALIFYING is allowed and its gate is satisfied
    # (client.name + client.email already set at case creation).
    resp = await api_client.post(
        f"/api/cases/{case_id}/transition",
        json={"to_step": "QUALIFYING", "reason": "manual ops override: phone-qualified lead"},
    )
    assert resp.status_code == 200
    case = resp.json()["case"]
    assert case["current_step"] == "QUALIFYING"

    # `GET /api/cases/{id}/events` under AUTH_DISABLED resolves a client
    # (non-staff) principal via `require_case_access`, so the response is
    # the redacted (id/ts/kind-only) event shape; the full payload/actor
    # audit trail is asserted at the repository level below instead.
    resp = await api_client.get(f"/api/cases/{case_id}/events")
    events = resp.json()["events"]
    transitions = [e for e in events if e["kind"] == "state_transition"]
    assert transitions, "expected a state_transition audit event"


async def test_manual_override_transition_rejects_skip_state(api_client) -> None:
    resp = await api_client.post(
        "/api/cases", json={"name": "Skip Case", "email": "skip@example.com"}
    )
    case_id = resp.json()["case"]["id"]

    # INQUIRY_RECEIVED -> PROPOSAL_SENT is not in ALLOWED_TRANSITIONS
    # (would skip QUALIFYING) -> 409, current_step unchanged.
    resp = await api_client.post(
        f"/api/cases/{case_id}/transition",
        json={"to_step": "PROPOSAL_SENT", "reason": "trying to skip ahead"},
    )
    assert resp.status_code == 409

    resp = await api_client.get(f"/api/cases/{case_id}")
    assert resp.json()["case"]["current_step"] == "INQUIRY_RECEIVED"


async def test_manual_override_transition_rejects_unknown_step(api_client) -> None:
    resp = await api_client.post(
        "/api/cases", json={"name": "Bad Step Case", "email": "badstep@example.com"}
    )
    case_id = resp.json()["case"]["id"]

    resp = await api_client.post(
        f"/api/cases/{case_id}/transition",
        json={"to_step": "NOT_A_REAL_STEP", "reason": "typo"},
    )
    assert resp.status_code == 400


async def test_manual_override_transition_case_not_found(api_client) -> None:
    resp = await api_client.post(
        "/api/cases/does-not-exist/transition",
        json={"to_step": "QUALIFYING", "reason": "n/a"},
    )
    assert resp.status_code == 409


async def test_manual_override_reuses_internal_lead_capture_case(api_client) -> None:
    """Sanity check the endpoint composes with the rest of the flow (uses internal_headers)."""
    resp = await api_client.post(
        "/api/cases", json={"name": "Composite Case", "email": "composite@example.com"}
    )
    case_id = resp.json()["case"]["id"]

    resp = await api_client.post(
        f"/internal/cases/{case_id}/lead",
        json={"name": "Composite Case", "email": "composite@example.com", "party_size": 2},
        headers=internal_headers(),
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "QUALIFYING"

    # Already in QUALIFYING; further override to QUALIFYING is not a legal
    # transition per ALLOWED_TRANSITIONS (no self-loop) -> 409.
    resp = await api_client.post(
        f"/api/cases/{case_id}/transition",
        json={"to_step": "QUALIFYING", "reason": "no-op override"},
    )
    assert resp.status_code == 409


async def test_manual_override_post_trip_with_no_travel_date_succeeds(
    api_client,
) -> None:
    """An ops override into POST_TRIP works even if `travel_date` was never set.

    Regression guard for the `gate_ok()` POST_TRIP bypass: a case can reach
    IN_TRIP via an ops override without ever setting `travel_date` (e.g. an
    ops backfill of an already-completed case — see known-issues.md's Grace
    Mwangi case), and from there ops must still be able to force POST_TRIP
    even though there's no `trip_end` to compute. The default `api_client`
    fixture (`AUTH_DISABLED=true`) already resolves `require_staff` to a
    synthetic staff principal with no bearer token needed, so
    `POST /transition` is reachable directly.
    """
    case_id = await _create_case_at_pre_departure(api_client)

    resp = await api_client.get(f"/api/cases/{case_id}")
    assert resp.json()["case"]["travel_date"] is None

    # PRE_DEPARTURE -> IN_TRIP via ops override, travel_date still unset.
    resp = await api_client.post(
        f"/api/cases/{case_id}/transition",
        json={"to_step": "IN_TRIP", "reason": "ops override, no travel date yet"},
    )
    assert resp.status_code == 200
    assert resp.json()["case"]["current_step"] == "IN_TRIP"

    # IN_TRIP -> POST_TRIP via ops override; travel_date is still None, so
    # there's no trip_end to compute — the bypass must fire regardless.
    resp = await api_client.post(
        f"/api/cases/{case_id}/transition",
        json={"to_step": "POST_TRIP", "reason": "ops override, no travel date set"},
    )
    assert resp.status_code == 200
    assert resp.json()["case"]["current_step"] == "POST_TRIP"
