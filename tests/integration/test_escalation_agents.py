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
"""Escalation-agent admin CRUD + multi-agent notification fan-out (Task 16).

Covers the Task 16 contract:
- `GET/POST/DELETE /api/admin/escalation-agents` lifecycle;
- `POST /internal/escalation/notify-agents` fans an escalation email out to
  every active agent for the case's company;
- no agents configured -> graceful fallback to `settings.SALESPERSON_EMAIL`
  (backward-compat with the pre-multi-agent single-salesperson flow).

The `api_client` fixture runs with `AUTH_DISABLED=true` (synthetic super-admin
staff principal) and a `console` email provider that writes each send to
`local_artifacts/outbox/`, so the fan-out is asserted by counting outbox
artifacts tagged `escalation`.
"""

from __future__ import annotations

from pathlib import Path

from app.settings import get_settings

from .conftest import internal_headers


def _escalation_outbox(tmp_path: Path) -> list[Path]:
    """Return the escalation-category email artifacts written by the console provider."""
    outbox = tmp_path / "local_artifacts" / "outbox"
    if not outbox.exists():
        return []
    return sorted(outbox.glob("*escalation*.html"))


async def test_escalation_agent_admin_crud_lifecycle(api_client) -> None:
    # POST -> create two agents for the default company (super-admin defaults
    # to DEFAULT_COMPANY_ID when no company_id is supplied).
    r1 = await api_client.post(
        "/api/admin/escalation-agents",
        json={"user_id": "uid-1", "email": "a@example.com", "name": "Agent A"},
    )
    assert r1.status_code == 201, r1.text
    agent_a = r1.json()
    assert agent_a["email"] == "a@example.com"
    assert agent_a["company_id"] == get_settings().DEFAULT_COMPANY_ID
    assert agent_a["is_active"] is True

    r2 = await api_client.post(
        "/api/admin/escalation-agents",
        json={"user_id": "uid-2", "email": "b@example.com", "name": "Agent B"},
    )
    assert r2.status_code == 201, r2.text

    # GET -> both agents listed.
    listed = await api_client.get("/api/admin/escalation-agents")
    assert listed.status_code == 200
    emails = {a["email"] for a in listed.json()["agents"]}
    assert {"a@example.com", "b@example.com"} <= emails

    # DELETE -> hard delete one; 404 for an unknown id.
    deleted = await api_client.delete(f"/api/admin/escalation-agents/{agent_a['id']}")
    assert deleted.status_code == 204
    missing = await api_client.delete("/api/admin/escalation-agents/no-such-agent")
    assert missing.status_code == 404

    listed_after = await api_client.get("/api/admin/escalation-agents")
    after_emails = {a["email"] for a in listed_after.json()["agents"]}
    assert "a@example.com" not in after_emails
    assert "b@example.com" in after_emails


async def test_notify_agents_fans_out_to_all_active_agents(
    api_client, tmp_path
) -> None:
    # A case created with no company_id belongs to the default company.
    case = (
        await api_client.post(
            "/api/cases", json={"name": "Fan Out", "email": "client@example.com"}
        )
    ).json()["case"]
    case_id = case["id"]

    # Two active escalation agents for that company.
    for uid, email, name in [
        ("uid-a", "agent-a@example.com", "Agent A"),
        ("uid-b", "agent-b@example.com", "Agent B"),
    ]:
        resp = await api_client.post(
            "/api/admin/escalation-agents",
            json={"user_id": uid, "email": email, "name": name},
        )
        assert resp.status_code == 201

    notified = await api_client.post(
        "/internal/escalation/notify-agents",
        json={"case_id": case_id, "reason": "discount_over_policy", "context": "40% off"},
        headers=internal_headers(),
    )
    assert notified.status_code == 200, notified.text
    recipients = set(notified.json()["notified"])
    assert recipients == {"agent-a@example.com", "agent-b@example.com"}
    # One console-email artifact per recipient.
    assert len(_escalation_outbox(tmp_path)) == 2


async def test_notify_agents_falls_back_to_salesperson_email_when_no_agents(
    api_client, tmp_path, monkeypatch
) -> None:
    # No agents configured for the default company, so the fan-out falls back
    # to settings.SALESPERSON_EMAIL (backward-compat).
    monkeypatch.setattr(get_settings(), "SALESPERSON_EMAIL", "sales@example.com")

    case = (
        await api_client.post(
            "/api/cases", json={"name": "Fallback", "email": "client2@example.com"}
        )
    ).json()["case"]

    notified = await api_client.post(
        "/internal/escalation/notify-agents",
        json={"case_id": case["id"], "reason": "legal_or_refund_question", "context": "refund"},
        headers=internal_headers(),
    )
    assert notified.status_code == 200, notified.text
    assert notified.json()["notified"] == ["sales@example.com"]
    assert len(_escalation_outbox(tmp_path)) == 1


async def test_notify_agents_sends_nothing_without_agents_or_fallback(
    api_client, tmp_path
) -> None:
    case = (
        await api_client.post(
            "/api/cases", json={"name": "Nobody", "email": "client3@example.com"}
        )
    ).json()["case"]

    notified = await api_client.post(
        "/internal/escalation/notify-agents",
        json={"case_id": case["id"], "reason": "discount_over_policy", "context": "x"},
        headers=internal_headers(),
    )
    assert notified.status_code == 200, notified.text
    assert notified.json()["notified"] == []
    assert _escalation_outbox(tmp_path) == []


async def test_create_escalation_endpoint_fans_out_to_agents(
    api_client, tmp_path
) -> None:
    """The tool-facing escalation-creation route also fans out (Task 16 wiring)."""
    case = (
        await api_client.post(
            "/api/cases", json={"name": "Create Esc", "email": "client4@example.com"}
        )
    ).json()["case"]

    await api_client.post(
        "/api/admin/escalation-agents",
        json={"user_id": "uid-x", "email": "ops-x@example.com", "name": "Ops X"},
    )

    created = await api_client.post(
        f"/internal/cases/{case['id']}/escalations",
        json={"reason": "custom_extension", "context": "extra night"},
        headers=internal_headers(),
    )
    assert created.status_code == 200, created.text
    assert "escalation_id" in created.json()
    # The escalation record was created AND the agent was notified.
    assert len(_escalation_outbox(tmp_path)) == 1
