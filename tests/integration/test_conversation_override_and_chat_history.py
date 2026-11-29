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
"""Integration tests for auto-qualifying chat turns, clean chat history, and conversation-respecting ops overrides."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

import app.chat_service as chat_service

from .conftest import internal_headers, publish_test_package


class _SessionWithEvents(SimpleNamespace):
    pass


class _InMemorySessionService:
    def __init__(self) -> None:
        self._sessions: dict[str, _SessionWithEvents] = {}

    async def get_session(self, *, app_name, user_id, session_id):  # noqa: ANN001
        return self._sessions.get(session_id)

    async def create_session(self, *, app_name, user_id, session_id=None, state=None):  # noqa: ANN001
        resolved_id = session_id or f"mem-session-{len(self._sessions) + 1}"
        sess = _SessionWithEvents(
            id=resolved_id,
            state=dict(state or {}),
            events=[],
        )
        self._sessions[resolved_id] = sess
        return sess


class _RecordingRunner:
    def __init__(self, session_service: _InMemorySessionService, reply_text: str) -> None:
        self._session_service = session_service
        self._reply_text = reply_text

    async def run_async(self, *, user_id, session_id, new_message, state_delta=None):  # noqa: ANN001
        sess = self._session_service._sessions[session_id]
        sess.events.append(
            SimpleNamespace(
                id=f"ev-u-{len(sess.events)}",
                author="user",
                timestamp=1700000000.0 + len(sess.events),
                content=new_message,
            )
        )
        reply_content = SimpleNamespace(
            role="model",
            parts=[
                SimpleNamespace(text="internal reasoning", thought=True, function_call=None),
                SimpleNamespace(text=self._reply_text, thought=False, function_call=None),
            ],
        )
        sess.events.append(
            SimpleNamespace(
                id=f"ev-a-{len(sess.events)}",
                author="safari_coordinator",
                timestamp=1700000001.0 + len(sess.events),
                content=reply_content,
            )
        )
        yield SimpleNamespace(content=SimpleNamespace(parts=[SimpleNamespace(text=self._reply_text, function_call=None)]))


def _parse_sse(text: str) -> list[dict]:
    frames = []
    for chunk in text.split("\n\n"):
        line = chunk.strip()
        if line.startswith("data: "):
            frames.append(json.loads(line[len("data: ") :]))
    return frames


@pytest.mark.asyncio
async def test_first_chat_turn_auto_qualifies_and_returns_clean_chat_history(
    api_client, monkeypatch
) -> None:
    await publish_test_package("ug-bwindi-gorilla-classic-5d")
    session_service = _InMemorySessionService()
    runner = _RecordingRunner(
        session_service,
        "Bwindi Gorilla Trek is an extraordinary fit for two travelers in July.",
    )
    monkeypatch.setattr(
        chat_service,
        "_get_local_runtime",
        lambda: chat_service._LocalRuntime(runner=runner, session_service=session_service),
    )

    created = await api_client.post(
        "/api/cases",
        json={"name": "Amara Patel", "email": "amara.patel@example.com"},
    )
    assert created.status_code == 200
    case_id = created.json()["case"]["id"]
    assert created.json()["case"]["current_step"] == "INQUIRY_RECEIVED"

    # Simulate an internal system wake-up event mixed into session history as well.
    chat_resp = await api_client.post(
        f"/api/cases/{case_id}/chat",
        json={
            "message": "We are 2 adults in July with $11000 looking for mountain gorillas in Bwindi Uganda",
            "context": {"view": "journey", "wishlist": ["Mountain gorillas"]},
        },
    )
    assert chat_resp.status_code == 200
    frames = _parse_sse(chat_resp.text)
    case_update = next(f for f in reversed(frames) if f.get("type") == "case_update")
    assert case_update["case"]["current_step"] == "QUALIFYING"
    assert any("bwindi" in str(m).lower() for m in (case_update["case"].get("latest_matches") or []))

    # Append a simulated system stage wake-up prompt into the session and ensure history strips preambles & wake-ups.
    case_after = (await api_client.get(f"/api/cases/{case_id}")).json()["case"]
    sess = session_service._sessions[case_after["session_id"]]
    sess.events.append(
        SimpleNamespace(
            id="ev-sys-wake",
            author="user",
            timestamp=1700000100.0,
            content=SimpleNamespace(
                role="user",
                parts=[SimpleNamespace(text="[System stage update — stage=PROPOSAL_SENT] Internal wake", thought=False)],
            ),
        )
    )

    hist_resp = await api_client.get(f"/api/cases/{case_id}/chat/messages")
    assert hist_resp.status_code == 200
    hist = hist_resp.json()["messages"]
    assert len(hist) == 2
    assert hist[0]["role"] == "user"
    assert hist[0]["text"] == "We are 2 adults in July with $11000 looking for mountain gorillas in Bwindi Uganda"
    assert "[Portal context" not in hist[0]["text"]
    assert hist[1]["role"] == "assistant"
    assert hist[1]["text"] == "Bwindi Gorilla Trek is an extraordinary fit for two travelers in July."
    assert "internal reasoning" not in hist[1]["text"]

    # Now generating a proposal succeeds directly without 409!
    prop_resp = await api_client.post(
        f"/internal/cases/{case_id}/proposals",
        headers=internal_headers(),
        json={"package_id": "ug-bwindi-gorilla-classic-5d", "party_size": 2, "month": "jul"},
    )
    assert prop_resp.status_code == 200


@pytest.mark.asyncio
async def test_ops_override_builds_conversation_tailored_proposal_not_serengeti(
    api_client, monkeypatch
) -> None:
    await publish_test_package("tz-serengeti-budget-camping-6d")
    await publish_test_package("ug-bwindi-gorilla-classic-5d")
    session_service = _InMemorySessionService()
    runner = _RecordingRunner(
        session_service,
        "I have matched Bwindi Gorilla Trek for your July Uganda trip.",
    )
    monkeypatch.setattr(
        chat_service,
        "_get_local_runtime",
        lambda: chat_service._LocalRuntime(runner=runner, session_service=session_service),
    )

    created = await api_client.post(
        "/api/cases",
        json={"name": "Kato Isaac", "email": "kato@example.com"},
    )
    assert created.status_code == 200
    case_id = created.json()["case"]["id"]

    # Client chats about Uganda mountain gorillas -> advances INQUIRY_RECEIVED -> QUALIFYING
    chat_resp = await api_client.post(
        f"/api/cases/{case_id}/chat",
        json={
            "message": "Please match Uganda mountain gorillas in Bwindi for 2 travelers in July budget $10000"
        },
    )
    assert chat_resp.status_code == 200

    # Admin overrides QUALIFYING -> PROPOSAL_SENT WITHOUT specifying package_id -> must match conversation!
    ov_prop = await api_client.post(
        f"/api/cases/{case_id}/transition",
        json={"to_step": "PROPOSAL_SENT", "reason": "Guest approved on phone"},
    )
    assert ov_prop.status_code == 200
    ov_case = ov_prop.json()["case"]
    assert ov_case["current_step"] == "PROPOSAL_SENT"
    latest_prop = ov_case["latest_proposal"]
    assert latest_prop is not None
    assert latest_prop["package_id"] == "ug-bwindi-gorilla-classic-5d"

    # Real HTML artifact must exist (200 OK) and describe Bwindi, NEVER "Classic Serengeti Safari".
    html_resp = await api_client.get(
        f"/api/proposals/{case_id}/{latest_prop['version']}?t={latest_prop['token']}"
    )
    assert html_resp.status_code == 200
    assert "Bwindi" in html_resp.text
    assert "Classic Serengeti Safari" not in html_resp.text

    # Admin continues manual overrides through NEGOTIATING -> DEPOSIT_PAID: booking must preserve Bwindi!
    ov_neg = await api_client.post(
        f"/api/cases/{case_id}/transition",
        json={"to_step": "NEGOTIATING", "reason": "Client ready to pay"},
    )
    assert ov_neg.status_code == 200

    # Bare transition to DEPOSIT_PAID without payment record must still be rejected (gate integrity).
    unpaid_ov = await api_client.post(
        f"/api/cases/{case_id}/transition",
        json={"to_step": "DEPOSIT_PAID", "reason": "No payment yet"},
    )
    assert unpaid_ov.status_code == 409

    # Staff records manual deposit -> DEPOSIT_PAID -> PRE_DEPARTURE, preserving Bwindi booking!
    expected_deposit_usd = round(latest_prop["price_usd"] * 0.30, 2)
    ov_paid = await api_client.post(
        "/api/admin/manual-payment",
        json={
            "case_id": case_id,
            "amount_paid_usd": expected_deposit_usd,
            "payment_method": "bank_transfer",
            "reference": "WIRE-BWINDI-01",
            "notes": "Manual wire verified",
        },
    )
    assert ov_paid.status_code == 200
    paid_case = ov_paid.json()["case"]
    assert paid_case["current_step"] == "PRE_DEPARTURE"
    assert paid_case["booking"]["package_id"] == "ug-bwindi-gorilla-classic-5d"
    assert "Serengeti" not in (paid_case["booking"]["package_name"] or "")
    expected_deposit_cents = int(round(expected_deposit_usd * 100))
    assert paid_case["payment"]["amount"] == expected_deposit_cents
