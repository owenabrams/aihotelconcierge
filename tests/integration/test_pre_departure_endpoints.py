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
"""Phase A Task 3: checklist / travel-date / trip-brief endpoint suite.

Covers §3 of the plan: the public `PATCH .../checklist/{item_key}`,
`PUT .../travel-date`, `GET .../trip-brief` routes, their internal
(`INTERNAL_API_TOKEN` bearer) counterparts, and the auth/404/409 matrix.

Cases are driven to PRE_DEPARTURE the same way `test_case_flow.py` does —
through the real create -> lead -> proposal -> accept -> sandbox-stripe-webhook
chain — so this suite exercises the actual seeded checklist produced by
`app/resume_handler.py`'s auto-advance (Task 2) rather than a hand-built
fixture, without needing to import or monkeypatch that module directly.
"""

from __future__ import annotations

import pytest

from app.adapters.payments import make_sandbox_event

from .conftest import internal_headers

pytestmark = pytest.mark.usefixtures("published_package")

PACKAGE_ID = "tz-serengeti-budget-camping-6d"  # no pre_departure_checklist_extras


async def _create_case_at_pre_departure(api_client) -> str:
    """Walk a fresh case through the full flow to PRE_DEPARTURE; return its id."""
    resp = await api_client.post(
        "/api/cases", json={"name": "Brief Client", "email": "brief@example.com"}
    )
    case_id = resp.json()["case"]["id"]

    resp = await api_client.post(
        f"/internal/cases/{case_id}/lead",
        json={"name": "Brief Client", "email": "brief@example.com", "party_size": 2},
        headers=internal_headers(),
    )
    assert resp.status_code == 200

    resp = await api_client.post(
        f"/internal/cases/{case_id}/proposals",
        json={"package_id": PACKAGE_ID, "party_size": 2, "month": "jul"},
        headers=internal_headers(),
    )
    assert resp.status_code == 200

    resp = await api_client.post(
        "/api/webhooks/client-action",
        json={"case_id": case_id, "action": "proposal_accepted", "event_id": "evt-accept-1"},
    )
    assert resp.status_code == 200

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
    assert case["checklist"], "expected the auto-advance chain to seed the checklist"
    return case_id


# ---------------------------------------------------------------------------
# PATCH /api/cases/{id}/checklist/{item_key}
# ---------------------------------------------------------------------------


async def test_checklist_patch_happy_path_client(api_client) -> None:
    case_id = await _create_case_at_pre_departure(api_client)

    resp = await api_client.patch(
        f"/api/cases/{case_id}/checklist/visa",
        json={"status": "done", "note": "Visa on arrival confirmed"},
    )
    assert resp.status_code == 200
    checklist = resp.json()["case"]["checklist"]
    item = next(i for i in checklist if i["key"] == "visa")
    assert item["status"] == "done"
    assert item["note"] == "Visa on arrival confirmed"
    assert item["updated_by"] == "client"
    assert item["updated_at"] is not None


async def test_checklist_patch_unknown_key_404(api_client) -> None:
    case_id = await _create_case_at_pre_departure(api_client)

    resp = await api_client.patch(
        f"/api/cases/{case_id}/checklist/not-a-real-item",
        json={"status": "done"},
    )
    assert resp.status_code == 404


async def test_checklist_patch_invalid_status_400(api_client) -> None:
    case_id = await _create_case_at_pre_departure(api_client)

    resp = await api_client.patch(
        f"/api/cases/{case_id}/checklist/visa",
        json={"status": "not-a-real-status"},
    )
    assert resp.status_code == 400


async def test_checklist_patch_unseeded_case_409(api_client) -> None:
    """A case that hasn't reached PRE_DEPARTURE yet has no checklist -> 409."""
    resp = await api_client.post(
        "/api/cases", json={"name": "Too Early", "email": "early@example.com"}
    )
    case_id = resp.json()["case"]["id"]

    resp = await api_client.patch(
        f"/api/cases/{case_id}/checklist/visa",
        json={"status": "done"},
    )
    assert resp.status_code == 409


# ---------------------------------------------------------------------------
# PUT /api/cases/{id}/travel-date
# ---------------------------------------------------------------------------


async def test_travel_date_put_valid_date(api_client) -> None:
    case_id = await _create_case_at_pre_departure(api_client)

    resp = await api_client.put(
        f"/api/cases/{case_id}/travel-date", json={"travel_date": "2027-06-15"}
    )
    assert resp.status_code == 200
    case = resp.json()["case"]
    assert case["travel_date"] == "2027-06-15"


async def test_travel_date_put_past_date_400(api_client) -> None:
    case_id = await _create_case_at_pre_departure(api_client)

    resp = await api_client.put(
        f"/api/cases/{case_id}/travel-date", json={"travel_date": "2020-01-01"}
    )
    assert resp.status_code == 400


async def test_travel_date_put_past_date_client_still_400(
    api_client, monkeypatch
) -> None:
    """A non-staff (client) caller is still hard-blocked from a past date.

    Regression guard for the ops-bypass added to `_validate_travel_date`:
    the bypass must only ever trigger for a staff/`ops`-prefixed actor.
    """
    import app.fast_api_app as fast_api_app_module

    case_id = await _create_case_at_pre_departure(api_client)

    async def _fake_client_access(case, *, authorization=None, token=None):
        from app.auth import Principal

        return Principal(uid="dev-client", email=case.client.email, is_staff=False)

    monkeypatch.setattr(fast_api_app_module, "require_case_access", _fake_client_access)

    resp = await api_client.put(
        f"/api/cases/{case_id}/travel-date", json={"travel_date": "2020-01-01"}
    )
    assert resp.status_code == 400


async def test_travel_date_put_past_date_staff_backfill_succeeds(
    api_client, monkeypatch
) -> None:
    """A staff caller may backfill a genuinely past `travel_date` (e.g. an
    ops repair of an already-completed demo case — see known-issues.md #1).
    """
    import app.fast_api_app as fast_api_app_module

    case_id = await _create_case_at_pre_departure(api_client)

    async def _fake_staff_access(case, *, authorization=None, token=None):
        from app.auth import Principal

        return Principal(uid="dev-staff", email="staff@example.com", is_staff=True)

    monkeypatch.setattr(fast_api_app_module, "require_case_access", _fake_staff_access)

    resp = await api_client.put(
        f"/api/cases/{case_id}/travel-date", json={"travel_date": "2020-01-01"}
    )
    assert resp.status_code == 200
    case = resp.json()["case"]
    assert case["travel_date"] == "2020-01-01"


async def test_travel_date_put_reduces_pending_signals(api_client) -> None:
    case_id = await _create_case_at_pre_departure(api_client)

    resp = await api_client.get(f"/api/cases/{case_id}")
    before = resp.json()["case"]["pending_signals"]
    assert "travel_date_missing" in before

    resp = await api_client.put(
        f"/api/cases/{case_id}/travel-date", json={"travel_date": "2027-06-15"}
    )
    after = resp.json()["case"]["pending_signals"]
    assert "travel_date_missing" not in after


# ---------------------------------------------------------------------------
# Internal checklist + travel-date routes
# ---------------------------------------------------------------------------


async def test_internal_get_checklist_shape(api_client) -> None:
    case_id = await _create_case_at_pre_departure(api_client)
    await api_client.put(f"/api/cases/{case_id}/travel-date", json={"travel_date": "2027-06-15"})

    resp = await api_client.get(f"/internal/cases/{case_id}/checklist", headers=internal_headers())
    assert resp.status_code == 200
    body = resp.json()
    assert body["travel_date"] == "2027-06-15"
    assert isinstance(body["days_to_departure"], int)
    assert body["days_to_departure"] > 0
    assert body["trip_brief"] is None
    assert body["progress"]["total"] == len(body["checklist"])
    assert body["progress"]["done"] == 0


async def test_internal_checklist_patch_sets_updated_by_agent(api_client) -> None:
    case_id = await _create_case_at_pre_departure(api_client)

    resp = await api_client.patch(
        f"/internal/cases/{case_id}/checklist/packing",
        json={"status": "done"},
        headers=internal_headers(),
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["item"]["status"] == "done"
    assert body["item"]["updated_by"] == "agent"
    assert body["progress"]["done"] == 1


async def test_internal_travel_date_put(api_client) -> None:
    case_id = await _create_case_at_pre_departure(api_client)

    resp = await api_client.put(
        f"/internal/cases/{case_id}/travel-date",
        json={"travel_date": "2027-06-15"},
        headers=internal_headers(),
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["travel_date"] == "2027-06-15"
    assert isinstance(body["days_to_departure"], int)


async def test_internal_routes_require_bearer_token(api_client) -> None:
    """All four `/internal/cases/{id}/...` Phase A routes 401 without the bearer token."""
    case_id = await _create_case_at_pre_departure(api_client)

    resp = await api_client.get(f"/internal/cases/{case_id}/checklist")
    assert resp.status_code == 401

    resp = await api_client.patch(
        f"/internal/cases/{case_id}/checklist/visa", json={"status": "done"}
    )
    assert resp.status_code == 401

    resp = await api_client.put(
        f"/internal/cases/{case_id}/travel-date", json={"travel_date": "2027-06-15"}
    )
    assert resp.status_code == 401

    resp = await api_client.post(
        f"/internal/cases/{case_id}/trip-brief",
        json={"summary": "x", "sections": []},
    )
    assert resp.status_code == 401


# ---------------------------------------------------------------------------
# POST /internal/cases/{id}/trip-brief + GET /api/cases/{id}/trip-brief
# ---------------------------------------------------------------------------


async def test_trip_brief_generate_then_serve(api_client) -> None:
    case_id = await _create_case_at_pre_departure(api_client)

    resp = await api_client.get(f"/api/cases/{case_id}/trip-brief")
    assert resp.status_code == 404

    resp = await api_client.post(
        f"/internal/cases/{case_id}/trip-brief",
        json={
            "summary": "A week among the plains of the Serengeti.",
            "sections": [
                {"heading": "Weather", "body": "Expect warm days and cool nights."},
            ],
        },
        headers=internal_headers(),
    )
    assert resp.status_code == 200
    brief_body = resp.json()
    assert brief_body["version"] == 1
    assert brief_body["url"] == f"/api/cases/{case_id}/trip-brief"

    resp = await api_client.get(f"/api/cases/{case_id}/trip-brief")
    assert resp.status_code == 200
    assert "text/html" in resp.headers["content-type"]
    assert "A week among the plains" in resp.text
    assert "Expect warm days" in resp.text

    resp = await api_client.get(f"/api/cases/{case_id}")
    case = resp.json()["case"]
    assert case["trip_brief"]["version"] == 1
    assert case["trip_brief"]["url"] == f"/api/cases/{case_id}/trip-brief"
    assert "trip_brief_missing" not in case["pending_signals"]


async def test_trip_brief_escapes_script_in_section_body(api_client) -> None:
    case_id = await _create_case_at_pre_departure(api_client)

    resp = await api_client.post(
        f"/internal/cases/{case_id}/trip-brief",
        json={
            "summary": "<script>alert(1)</script>",
            "sections": [
                {"heading": "Notes", "body": "<script>alert('xss')</script>"},
            ],
        },
        headers=internal_headers(),
    )
    assert resp.status_code == 200

    resp = await api_client.get(f"/api/cases/{case_id}/trip-brief")
    assert resp.status_code == 200
    assert "<script>alert('xss')</script>" not in resp.text
    assert "&lt;script&gt;" in resp.text


async def test_trip_brief_version_increments_on_regeneration(api_client) -> None:
    case_id = await _create_case_at_pre_departure(api_client)

    resp = await api_client.post(
        f"/internal/cases/{case_id}/trip-brief",
        json={"summary": "First brief.", "sections": []},
        headers=internal_headers(),
    )
    assert resp.json()["version"] == 1

    resp = await api_client.post(
        f"/internal/cases/{case_id}/trip-brief",
        json={"summary": "Regenerated brief.", "sections": []},
        headers=internal_headers(),
    )
    assert resp.json()["version"] == 2

    resp = await api_client.get(f"/api/cases/{case_id}/trip-brief")
    assert resp.status_code == 200
    assert "Regenerated brief." in resp.text
    assert "First brief." not in resp.text


async def test_trip_brief_get_404_when_absent(api_client) -> None:
    case_id = await _create_case_at_pre_departure(api_client)

    resp = await api_client.get(f"/api/cases/{case_id}/trip-brief")
    assert resp.status_code == 404
