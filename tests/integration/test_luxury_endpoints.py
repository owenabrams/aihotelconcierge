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
"""Integration tests for the luxury personalization internal endpoints + the
named-specialist / What-to-Expect proposal fields (Features 1, 3, 4, 5).

Exercises the FastAPI app over httpx `ASGITransport` (fresh tmp sqlite DB per
test, `AUTH_DISABLED=true`):

- Feature 3: ``POST /internal/cases/{id}/matches`` persists ``latest_matches``
  (surfaced in the case payload) + records a ``package_matches`` audit event.
- Feature 4: ``POST /internal/cases/{id}/wishlist`` appends + de-dupes items
  (surfaced in the case payload) + records a ``wishlist_add`` audit event.
- Feature 1 + 5: ``POST /internal/cases/{id}/proposals`` resolves the assigned
  specialist's name (``First L.``) from the company's active escalation agents
  and builds the ``follow_up`` What-to-Expect card; both ride on the proposal
  record into the case payload.
- ``_format_specialist_name`` direct edge cases (Feature 1).
"""

from __future__ import annotations

import pytest

from .conftest import internal_headers

pytestmark = pytest.mark.usefixtures("published_package")

PACKAGE_ID = "tz-serengeti-budget-camping-6d"


async def _create_case(api_client) -> str:
    resp = await api_client.post(
        "/api/cases",
        json={"name": "Amara Lux", "email": "amara@example.com", "source": "website"},
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["case"]["id"]


# ---------------------------------------------------------------------------
# Feature 3 — internal matches endpoint
# ---------------------------------------------------------------------------


async def test_internal_record_matches_persists_and_surfaces(api_client) -> None:
    case_id = await _create_case(api_client)
    summaries = [
        {
            "package_id": "p1",
            "name": "Serengeti Classic",
            "tier": "classic",
            "duration_days": 7,
            "lodges_count": 2,
            "parks": ["Serengeti"],
            "best_for": "The Great Migration",
            "score": 88.0,
            "reasons": ["within budget"],
        }
    ]

    resp = await api_client.post(
        f"/internal/cases/{case_id}/matches",
        json={"matches": summaries},
        headers=internal_headers(),
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["matches"] == summaries

    # The authoritative case payload surfaces them (client-redacted view keeps
    # latest_matches — it is the client's own matched options).
    case = (await api_client.get(f"/api/cases/{case_id}")).json()["case"]
    assert case["latest_matches"] == summaries

    # A package_matches audit event was recorded.
    events = (await api_client.get(f"/api/cases/{case_id}/events")).json()["events"]
    assert any(e["kind"] == "package_matches" for e in events)


async def test_internal_record_matches_404_unknown_case(api_client) -> None:
    resp = await api_client.post(
        "/internal/cases/no-such-case/matches",
        json={"matches": []},
        headers=internal_headers(),
    )
    assert resp.status_code == 404


async def test_internal_record_matches_requires_token(api_client) -> None:
    case_id = await _create_case(api_client)
    resp = await api_client.post(
        f"/internal/cases/{case_id}/matches",
        json={"matches": []},
    )
    assert resp.status_code == 401


# ---------------------------------------------------------------------------
# Feature 4 — internal wishlist endpoint
# ---------------------------------------------------------------------------


async def test_internal_add_wishlist_appends_and_dedupes(api_client) -> None:
    case_id = await _create_case(api_client)

    resp = await api_client.post(
        f"/internal/cases/{case_id}/wishlist",
        json={"item": "mountain gorillas"},
        headers=internal_headers(),
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["wishlist"] == ["mountain gorillas"]

    # A second, different item is appended.
    resp = await api_client.post(
        f"/internal/cases/{case_id}/wishlist",
        json={"item": "hot air balloon over the Mara"},
        headers=internal_headers(),
    )
    assert resp.status_code == 200
    assert resp.json()["wishlist"] == ["mountain gorillas", "hot air balloon over the Mara"]

    # A duplicate is de-duped (insertion order preserved).
    resp = await api_client.post(
        f"/internal/cases/{case_id}/wishlist",
        json={"item": "mountain gorillas"},
        headers=internal_headers(),
    )
    assert resp.status_code == 200
    assert resp.json()["wishlist"] == ["mountain gorillas", "hot air balloon over the Mara"]

    # The case payload surfaces the list.
    case = (await api_client.get(f"/api/cases/{case_id}")).json()["case"]
    assert case["wishlist"] == ["mountain gorillas", "hot air balloon over the Mara"]

    # A wishlist_add audit event was recorded.
    events = (await api_client.get(f"/api/cases/{case_id}/events")).json()["events"]
    assert any(e["kind"] == "wishlist_add" for e in events)


async def test_internal_add_wishlist_rejects_empty_item(api_client) -> None:
    case_id = await _create_case(api_client)
    resp = await api_client.post(
        f"/internal/cases/{case_id}/wishlist",
        json={"item": "   "},
        headers=internal_headers(),
    )
    assert resp.status_code == 400


async def test_internal_add_wishlist_requires_token(api_client) -> None:
    case_id = await _create_case(api_client)
    resp = await api_client.post(
        f"/internal/cases/{case_id}/wishlist",
        json={"item": "lions"},
    )
    assert resp.status_code == 401


# ---------------------------------------------------------------------------
# Feature 1 + 5 — proposal resolves specialist + builds What to Expect
# ---------------------------------------------------------------------------


async def _qualify(api_client, case_id: str) -> None:
    """Advance a fresh case to QUALIFYING so a proposal can be generated."""
    resp = await api_client.post(
        f"/internal/cases/{case_id}/lead",
        json={"name": "Amara Lux", "email": "amara@example.com", "party_size": 2},
        headers=internal_headers(),
    )
    assert resp.status_code == 200, resp.text


async def test_proposal_includes_specialist_name_and_follow_up(api_client) -> None:
    # Configure one active escalation agent for the default company.
    r = await api_client.post(
        "/api/admin/escalation-agents",
        json={"user_id": "uid-sarah", "email": "sarah@example.com", "name": "Sarah Mwangi"},
    )
    assert r.status_code == 201, r.text

    case_id = await _create_case(api_client)
    await _qualify(api_client, case_id)

    resp = await api_client.post(
        f"/internal/cases/{case_id}/proposals",
        json={"package_id": PACKAGE_ID, "party_size": 2, "month": "jul"},
        headers=internal_headers(),
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    # Feature 1: the specialist's name is rendered in "First L." form.
    assert body["assigned_specialist"] == "Sarah M."
    # Feature 5: the What to Expect card is built for the travel month.
    assert body["follow_up"] is not None
    assert set(body["follow_up"].keys()) == {"park", "weather", "packing_tips", "did_you_know"}

    # Both ride on the proposal record into the authoritative case payload.
    case = (await api_client.get(f"/api/cases/{case_id}")).json()["case"]
    proposal = case["latest_proposal"]
    assert proposal["assigned_specialist"] == "Sarah M."
    assert proposal["follow_up"]["park"] == "Serengeti"


async def test_proposal_specialist_none_when_no_agent_configured(api_client) -> None:
    """A company with no escalation agents → assigned_specialist is None, follow_up still built."""
    case_id = await _create_case(api_client)
    await _qualify(api_client, case_id)

    resp = await api_client.post(
        f"/internal/cases/{case_id}/proposals",
        json={"package_id": PACKAGE_ID, "party_size": 2, "month": "aug"},
        headers=internal_headers(),
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["assigned_specialist"] is None
    assert body["follow_up"] is not None


async def test_format_specialist_name_edge_cases(api_client) -> None:
    """Feature 1: the pure name formatter covers the documented cases."""
    from app.fast_api_app import _format_specialist_name

    assert _format_specialist_name("Sarah Mwangi") == "Sarah M."
    assert _format_specialist_name("Sarah") == "Sarah"
    assert _format_specialist_name("Jane Mary Doe") == "Jane D."
    assert _format_specialist_name("") == ""
    assert _format_specialist_name("   ") == ""
