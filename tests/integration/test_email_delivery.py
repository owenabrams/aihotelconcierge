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
"""Delivery metadata for proposal-ready transactional email."""

from __future__ import annotations

import asyncio

import pytest

from .conftest import internal_headers

pytestmark = pytest.mark.usefixtures("published_package")


async def test_proposal_delivery_persists_provider_message_and_idempotency_key(api_client) -> None:
    create = await api_client.post(
        "/api/cases",
        json={"name": "Delivery Test", "email": "delivery@example.com"},
    )
    assert create.status_code == 200
    case_id = create.json()["case"]["id"]

    lead = await api_client.post(
        f"/internal/cases/{case_id}/lead",
        json={"name": "Delivery Test", "email": "delivery@example.com"},
        headers=internal_headers(),
    )
    assert lead.status_code == 200

    proposal = await api_client.post(
        f"/internal/cases/{case_id}/proposals",
        json={"package_id": "tz-serengeti-budget-camping-6d", "month": "jul"},
        headers=internal_headers(),
    )
    assert proposal.status_code == 200, proposal.text

    case = (await api_client.get(f"/api/cases/{case_id}")).json()["case"]
    delivery = case["proposals"][0]
    assert delivery["delivery_idempotency_key"] == f"proposal-ready:{case_id}:v1"
    assert delivery["delivery_provider"] == "console"
    assert delivery["delivery_message_id"].startswith("console_")
    assert delivery["delivery_status"] == "sent"
    assert delivery["delivery_attempt_count"] == 1
    assert delivery["delivery_error_category"] is None
    assert delivery["delivery_attempted_at"] is not None

    import app.fast_api_app as fast_api_app_module

    async with fast_api_app_module.get_session_factory()() as session:
        events = await fast_api_app_module.CaseRepository(session).list_events(case_id)
    event = next(event for event in events if event.kind == "proposal_delivery_sent")
    assert event.payload["idempotency_key"] == f"proposal-ready:{case_id}:v1"
    assert event.payload["message_id"] == delivery["delivery_message_id"]


async def test_failed_proposal_delivery_is_audited_and_does_not_advance_or_retry(
    api_client, monkeypatch
) -> None:
    import app.fast_api_app as fast_api_app_module

    class FailingProvider:
        calls = 0

        async def send(self, **kwargs) -> str:
            self.calls += 1
            raise RuntimeError("provider rejected delivery")

    provider = FailingProvider()
    monkeypatch.setattr(fast_api_app_module.app.state.services, "email_provider", provider)

    create = await api_client.post(
        "/api/cases",
        json={"name": "Failure Test", "email": "failure@example.com"},
    )
    case_id = create.json()["case"]["id"]
    lead = await api_client.post(
        f"/internal/cases/{case_id}/lead",
        json={"name": "Failure Test", "email": "failure@example.com"},
        headers=internal_headers(),
    )
    assert lead.status_code == 200
    provider.calls = 0  # Case creation's best-effort welcome email is unrelated.

    proposal_path = f"/internal/cases/{case_id}/proposals"
    first = await api_client.post(
        proposal_path,
        json={"package_id": "tz-serengeti-budget-camping-6d", "month": "jul"},
        headers=internal_headers(),
    )
    assert first.status_code == 503
    retry = await api_client.post(
        proposal_path,
        json={"package_id": "tz-serengeti-budget-camping-6d", "month": "jul"},
        headers=internal_headers(),
    )
    assert retry.status_code == 409
    assert provider.calls == 1

    case = (await api_client.get(f"/api/cases/{case_id}")).json()["case"]
    assert case["current_step"] == "QUALIFYING"
    delivery = case["proposals"][0]
    assert delivery["delivery_status"] == "failed"
    assert delivery["delivery_attempt_count"] == 1
    assert delivery["delivery_error_category"] == "provider_rejected"

    async with fast_api_app_module.get_session_factory()() as session:
        events = await fast_api_app_module.CaseRepository(session).list_events(case_id)
    failure = next(event for event in events if event.kind == "proposal_delivery_failed")
    assert failure.payload["error_category"] == "provider_rejected"
    assert "provider rejected delivery" not in failure.detail


async def test_delivery_reset_requires_internal_auth_and_is_audited_without_resending(
    api_client, monkeypatch
) -> None:
    import app.fast_api_app as fast_api_app_module

    class Provider:
        calls = 0
        fail = True

        async def send(self, **kwargs) -> str:
            self.calls += 1
            if self.fail:
                raise RuntimeError("provider rejected delivery")
            return f"message-{self.calls}"

    provider = Provider()
    monkeypatch.setattr(fast_api_app_module.app.state.services, "email_provider", provider)
    created = await api_client.post(
        "/api/cases", json={"name": "Recovery Test", "email": "recovery@example.com"}
    )
    case_id = created.json()["case"]["id"]
    await api_client.post(
        f"/internal/cases/{case_id}/lead",
        json={"name": "Recovery Test", "email": "recovery@example.com"},
        headers=internal_headers(),
    )
    provider.calls = 0
    proposal_path = f"/internal/cases/{case_id}/proposals"
    failed = await api_client.post(
        proposal_path,
        json={"package_id": "tz-serengeti-budget-camping-6d", "month": "jul"},
        headers=internal_headers(),
    )
    assert failed.status_code == 503
    assert provider.calls == 1

    reset_path = f"/internal/cases/{case_id}/proposals/1/delivery:reset"
    unauthenticated = await api_client.post(
        reset_path, json={"reason": "Provider incident reviewed", "operator": "ops@example.com"}
    )
    assert unauthenticated.status_code == 401
    reset = await api_client.post(
        reset_path,
        json={"reason": "  Provider incident reviewed  ", "operator": "  ops@example.com  "},
        headers=internal_headers(),
    )
    assert reset.status_code == 200, reset.text
    # Reset records a human recovery decision; it never replays the ambiguous send.
    assert provider.calls == 1

    case = (await api_client.get(f"/api/cases/{case_id}")).json()["case"]
    delivery = case["proposals"][0]
    assert delivery["delivery_status"] == "pending"
    assert delivery["delivery_attempt_count"] == 0
    assert delivery["delivery_idempotency_key"] is None
    assert delivery["delivery_error_category"] is None
    async with fast_api_app_module.get_session_factory()() as session:
        events = await fast_api_app_module.CaseRepository(session).list_events(case_id)
    reset_event = next(event for event in events if event.kind == "proposal_delivery_reset")
    assert reset_event.actor == "ops"
    assert reset_event.payload["reason"] == "Provider incident reviewed"
    assert reset_event.payload["operator"] == "ops@example.com"
    assert reset_event.payload["previous_status"] == "failed"
    assert reset_event.payload["previous_attempt_count"] == 1

    # Only a subsequent explicit proposal operation sends again, as a new version.
    provider.fail = False
    replacement = await api_client.post(
        proposal_path,
        json={"package_id": "tz-serengeti-budget-camping-6d", "month": "aug"},
        headers=internal_headers(),
    )
    assert replacement.status_code == 200, replacement.text
    assert provider.calls == 2
    case = (await api_client.get(f"/api/cases/{case_id}")).json()["case"]
    assert [proposal["version"] for proposal in case["proposals"]] == [1, 2]
    assert case["proposals"][1]["delivery_status"] == "sent"
    assert case["current_step"] == "PROPOSAL_SENT"

    acceptance = await api_client.post(
        "/api/webhooks/client-action",
        json={"case_id": case_id, "action": "proposal_accepted", "event_id": "evt-recovery-accept"},
    )
    assert acceptance.status_code == 200, acceptance.text
    assert acceptance.json()["case"]["current_step"] == "NEGOTIATING"


async def test_concurrent_proposal_requests_cannot_create_duplicate_versions(
    api_client, monkeypatch
) -> None:
    import app.fast_api_app as fast_api_app_module

    class Provider:
        async def send(self, **kwargs) -> str:
            return "accepted"

    monkeypatch.setattr(fast_api_app_module.app.state.services, "email_provider", Provider())
    created = await api_client.post(
        "/api/cases", json={"name": "Proposal Race", "email": "race@example.com"}
    )
    case_id = created.json()["case"]["id"]
    await api_client.post(
        f"/internal/cases/{case_id}/lead",
        json={"name": "Proposal Race", "email": "race@example.com"},
        headers=internal_headers(),
    )
    proposal_path = f"/internal/cases/{case_id}/proposals"
    first, second = await asyncio.gather(
        api_client.post(
            proposal_path,
            json={"package_id": "tz-serengeti-budget-camping-6d", "month": "jul"},
            headers=internal_headers(),
        ),
        api_client.post(
            proposal_path,
            json={"package_id": "tz-serengeti-budget-camping-6d", "month": "jul"},
            headers=internal_headers(),
        ),
    )
    assert sorted([first.status_code, second.status_code]) == [200, 409]
    case = (await api_client.get(f"/api/cases/{case_id}")).json()["case"]
    assert [proposal["version"] for proposal in case["proposals"]] == [1]


async def test_proposal_rejects_pre_lead_case_without_artifact_delivery_or_state_mutation(
    api_client, monkeypatch, tmp_path
) -> None:
    """A proposal cannot bypass lead qualification or reach side-effecting work."""
    import app.fast_api_app as fast_api_app_module

    class Provider:
        calls = 0

        async def send(self, **kwargs) -> str:
            self.calls += 1
            return "unexpected"

    provider = Provider()
    monkeypatch.setattr(fast_api_app_module.app.state.services, "email_provider", provider)
    created = await api_client.post(
        "/api/cases", json={"name": "Pre Lead", "email": "pre-lead@example.com"}
    )
    case_id = created.json()["case"]["id"]
    provider.calls = 0  # Exclude the unrelated best-effort welcome email.

    response = await api_client.post(
        f"/internal/cases/{case_id}/proposals",
        json={"package_id": "tz-serengeti-budget-camping-6d", "month": "jul"},
        headers=internal_headers(),
    )

    assert response.status_code == 409
    assert "proposal-eligible" in response.json()["detail"]
    assert provider.calls == 0
    assert not (tmp_path / "local_artifacts" / "safari" / case_id).exists()
    case = (await api_client.get(f"/api/cases/{case_id}")).json()["case"]
    assert case["current_step"] == "INQUIRY_RECEIVED"
    assert case["proposals"] == []


async def test_proposals_remain_allowed_for_qualifying_and_negotiating_revisions(
    api_client, monkeypatch
) -> None:
    """The guard preserves first sends and explicit negotiation revisions."""
    import app.fast_api_app as fast_api_app_module

    class Provider:
        async def send(self, **kwargs) -> str:
            return "accepted"

    monkeypatch.setattr(fast_api_app_module.app.state.services, "email_provider", Provider())
    created = await api_client.post(
        "/api/cases", json={"name": "Revision Path", "email": "revision-path@example.com"}
    )
    case_id = created.json()["case"]["id"]
    proposal_path = f"/internal/cases/{case_id}/proposals"
    lead = await api_client.post(
        f"/internal/cases/{case_id}/lead",
        json={"name": "Revision Path", "email": "revision-path@example.com"},
        headers=internal_headers(),
    )
    assert lead.status_code == 200

    first = await api_client.post(
        proposal_path,
        json={"package_id": "tz-serengeti-budget-camping-6d", "month": "jul"},
        headers=internal_headers(),
    )
    assert first.status_code == 200, first.text
    accepted = await api_client.post(
        "/api/webhooks/client-action",
        json={"case_id": case_id, "action": "proposal_accepted", "event_id": "evt-guard-accept"},
    )
    assert accepted.status_code == 200
    assert accepted.json()["case"]["current_step"] == "NEGOTIATING"

    revision = await api_client.post(
        proposal_path,
        json={"changes": {"month": "aug"}},
        headers=internal_headers(),
    )
    assert revision.status_code == 200, revision.text
    case = (await api_client.get(f"/api/cases/{case_id}")).json()["case"]
    assert [proposal["version"] for proposal in case["proposals"]] == [1, 2]
    assert case["current_step"] == "NEGOTIATING"
