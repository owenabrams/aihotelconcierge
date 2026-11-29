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
"""`POST /api/cases/{id}/chat` SSE stream shape + escalation enforcement (Task 8).

Fully offline and deterministic: `app.chat_service._get_local_runtime` is
monkeypatched to a `FakeRunner`/`FakeSessionService` pair (never a real
`google.adk.runners.Runner`, never a network call, never `GOOGLE_API_KEY`),
so these tests exercise the real `run_chat_turn` / SSE-framing /
escalation-short-circuit code paths against a fake agent turn.
"""

from __future__ import annotations

import importlib
import json
import uuid
from collections.abc import AsyncIterator
from types import SimpleNamespace

import httpx
import pytest

import app.chat_service as chat_service
from app.db import get_engine
from app.settings import get_settings

from .conftest import INTERNAL_TOKEN, PROPOSAL_SECRET, internal_headers


def _fake_text_event(text: str) -> SimpleNamespace:
    """A minimal object shaped enough for `chat_service._frames_from_event`."""
    part = SimpleNamespace(text=text, function_call=None)
    return SimpleNamespace(content=SimpleNamespace(parts=[part]))


def _fake_tool_call_event(name: str) -> SimpleNamespace:
    function_call = SimpleNamespace(name=name)
    part = SimpleNamespace(text=None, function_call=function_call)
    return SimpleNamespace(content=SimpleNamespace(parts=[part]))


class FakeSessionService:
    """Minimal stand-in for `DatabaseSessionService`, in-memory only."""

    def __init__(self) -> None:
        self._sessions: dict[str, SimpleNamespace] = {}
        self.create_calls: list[dict] = []

    async def get_session(self, *, app_name, user_id, session_id):  # noqa: ANN001 - test double
        return self._sessions.get(session_id)

    async def create_session(self, *, app_name, user_id, session_id=None, state=None):  # noqa: ANN001
        self.create_calls.append(
            {"app_name": app_name, "user_id": user_id, "session_id": session_id, "state": state}
        )
        resolved_id = session_id or f"fake-session-{len(self._sessions) + 1}"
        session = SimpleNamespace(id=resolved_id, state=state or {})
        self._sessions[resolved_id] = session
        return session


class FakeRunner:
    """Stand-in for `google.adk.runners.Runner`: yields canned events, records calls."""

    def __init__(self, events: list) -> None:
        self._events = events
        self.run_calls: list[dict] = []

    async def run_async(self, **kwargs):  # noqa: ANN003 - test double, mirrors Runner.run_async
        self.run_calls.append(kwargs)
        for event in self._events:
            yield event


def _parse_sse_frames(body: str) -> list[dict]:
    """Parse `data: <json>\\n\\n` SSE frames out of a fully-buffered response body."""
    frames = []
    for chunk in body.split("\n\n"):
        chunk = chunk.strip()
        if not chunk:
            continue
        assert chunk.startswith("data: ")
        frames.append(json.loads(chunk[len("data: ") :]))
    return frames


async def _create_case(api_client, name: str, email: str) -> str:
    resp = await api_client.post("/api/cases", json={"name": name, "email": email})
    assert resp.status_code == 200
    return resp.json()["case"]["id"]


def _install_fake_runtime(monkeypatch, events: list) -> tuple[FakeRunner, FakeSessionService]:
    """Monkeypatch `chat_service._get_local_runtime` to a fake runner/session-service pair."""
    fake_runner = FakeRunner(events)
    fake_session_service = FakeSessionService()
    fake_runtime = chat_service._LocalRuntime(
        runner=fake_runner, session_service=fake_session_service
    )
    monkeypatch.setattr(chat_service, "_get_local_runtime", lambda: fake_runtime)
    return fake_runner, fake_session_service


async def test_chat_stream_yields_agent_events_then_one_case_update(
    api_client, monkeypatch
) -> None:
    case_id = await _create_case(api_client, "Chat Case", "chat@example.com")

    fake_runner, _ = _install_fake_runtime(
        monkeypatch,
        [_fake_text_event("Hi! Tell me about your trip."), _fake_tool_call_event("capture_lead")],
    )

    resp = await api_client.post(f"/api/cases/{case_id}/chat", json={"message": "hi"})
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/event-stream")

    frames = _parse_sse_frames(resp.text)

    # Exactly the two agent_event frames, in order, then exactly one terminal case_update.
    assert frames[0] == {"type": "agent_event", "text": "Hi! Tell me about your trip."}
    assert frames[1] == {"type": "agent_event", "tool_call": "capture_lead"}
    assert len(frames) == 3
    assert frames[2]["type"] == "case_update"

    # The runner was actually invoked exactly once for this turn.
    assert len(fake_runner.run_calls) == 1

    # Terminal frame's current_step matches the authoritative DB state.
    resp = await api_client.get(f"/api/cases/{case_id}")
    db_case = resp.json()["case"]
    assert frames[2]["case"]["current_step"] == db_case["current_step"]
    assert frames[2]["case"]["id"] == case_id


async def test_chat_stream_blocked_by_open_escalation_never_calls_runner(
    api_client, monkeypatch
) -> None:
    case_id = await _create_case(api_client, "Blocked Case", "blocked@example.com")

    await api_client.post(
        f"/internal/cases/{case_id}/escalations",
        json={"reason": "legal_or_refund_question", "context": "..."},
        headers=internal_headers(),
    )

    fake_runner, _ = _install_fake_runtime(
        monkeypatch, [_fake_text_event("this should never be reached")]
    )

    resp = await api_client.post(f"/api/cases/{case_id}/chat", json={"message": "hi"})
    assert resp.status_code == 200
    frames = _parse_sse_frames(resp.text)

    assert len(frames) == 2
    assert frames[0]["type"] == "agent_event"
    assert "hold" in frames[0]["text"].lower() or "team" in frames[0]["text"].lower()
    assert frames[1]["type"] == "case_update"
    assert frames[1]["case"]["escalation_blocked"] is True

    # The escalation block is enforced server-side, before the runner would
    # ever be invoked — the fake runner must never have been called.
    assert fake_runner.run_calls == []


async def test_chat_stream_not_available_yields_error_then_case_update(
    api_client, monkeypatch
) -> None:
    case_id = await _create_case(api_client, "Unavailable Case", "unavailable@example.com")

    def _raise_not_available():
        raise chat_service.ChatNotAvailableError("no credentials configured for local dev")

    monkeypatch.setattr(chat_service, "_get_local_runtime", _raise_not_available)

    resp = await api_client.post(f"/api/cases/{case_id}/chat", json={"message": "hi"})
    assert resp.status_code == 200
    frames = _parse_sse_frames(resp.text)

    assert len(frames) == 2
    assert frames[0] == {
        "type": "error",
        "message": "The concierge is unavailable right now. Please try again shortly.",
    }
    assert frames[1]["type"] == "case_update"
    assert frames[1]["case"]["id"] == case_id


async def test_chat_stream_hides_unexpected_runtime_detail_from_client(
    api_client, monkeypatch
) -> None:
    case_id = await _create_case(api_client, "Runtime Error Case", "runtime-error@example.com")

    async def _failing_turn(**_kwargs):
        raise RuntimeError("provider diagnostic that must stay in logs")
        yield  # pragma: no cover - keeps this test seam an async generator

    monkeypatch.setattr(chat_service, "_run_local_turn", _failing_turn)

    resp = await api_client.post(f"/api/cases/{case_id}/chat", json={"message": "hi"})
    assert resp.status_code == 200
    frames = _parse_sse_frames(resp.text)

    assert frames[0] == {
        "type": "error",
        "message": "We couldn’t complete that message. Please try again.",
    }
    assert "provider diagnostic" not in frames[0]["message"]
    assert frames[1]["type"] == "case_update"


async def test_chat_stream_with_context_prepends_preamble_to_new_message(
    api_client, monkeypatch
) -> None:
    """A `context` sent with the turn is turned into a capped preamble and prepended to
    `body.message` exactly once, before the (fake) runner is invoked — the FakeRunner
    records `new_message`, so we can assert on its actual text content."""
    case_id = await _create_case(api_client, "Context Case", "context@example.com")

    fake_runner, _ = _install_fake_runtime(monkeypatch, [_fake_text_event("hello")])

    resp = await api_client.post(
        f"/api/cases/{case_id}/chat",
        json={
            "message": "what's next?",
            "context": {"view": "payment", "proposal_version": 2},
        },
    )
    assert resp.status_code == 200

    assert len(fake_runner.run_calls) == 1
    new_message = fake_runner.run_calls[0]["new_message"]
    sent_text = new_message.parts[0].text

    resp = await api_client.get(f"/api/cases/{case_id}")
    server_step = resp.json()["case"]["current_step"]

    assert sent_text == (
        f"[Portal context — view: payment; viewing proposal v2; server step: {server_step}]"
        "\n\nwhat's next?"
    )


async def test_chat_stream_without_context_leaves_message_byte_identical(
    api_client, monkeypatch
) -> None:
    """Absent `context` must not alter `body.message` at all — the FakeRunner's recorded
    `new_message` text is byte-identical to what the client sent."""
    case_id = await _create_case(api_client, "No Context Case", "nocontext@example.com")

    fake_runner, _ = _install_fake_runtime(monkeypatch, [_fake_text_event("hello")])

    resp = await api_client.post(
        f"/api/cases/{case_id}/chat", json={"message": "what's next?"}
    )
    assert resp.status_code == 200

    assert len(fake_runner.run_calls) == 1
    new_message = fake_runner.run_calls[0]["new_message"]
    assert new_message.parts[0].text == "what's next?"


async def test_chat_stream_with_unknown_view_and_no_proposal_version_is_byte_identical(
    api_client, monkeypatch
) -> None:
    """An unrecognized `view` with no `proposal_version` produces an empty preamble, so
    the message is left byte-identical (same guarantee as an absent context)."""
    case_id = await _create_case(api_client, "Unknown View Case", "unknownview@example.com")

    fake_runner, _ = _install_fake_runtime(monkeypatch, [_fake_text_event("hello")])

    resp = await api_client.post(
        f"/api/cases/{case_id}/chat",
        json={"message": "what's next?", "context": {"view": "scraped-from-dom"}},
    )
    assert resp.status_code == 200

    new_message = fake_runner.run_calls[0]["new_message"]
    assert new_message.parts[0].text == "what's next?"


async def test_chat_stream_redacts_case_update_for_client_callers(api_client, monkeypatch) -> None:
    """Client-token callers (AUTH_DISABLED synthesizes a non-staff principal here) get a
    redacted `case_update` payload — mirrors the redaction already applied by GET
    /api/cases/{id}. Staff callers would get the full payload (not exercised here since
    the fixture's AUTH_DISABLED bypass always synthesizes a client principal for
    require_case_access; require_staff is a separate dependency this route does not use).
    """
    case_id = await _create_case(api_client, "Redaction Case", "redact@example.com")
    _install_fake_runtime(monkeypatch, [_fake_text_event("hello")])

    resp = await api_client.post(f"/api/cases/{case_id}/chat", json={"message": "hi"})
    frames = _parse_sse_frames(resp.text)
    case_update = frames[-1]["case"]
    assert case_update["redacted_for_client"] is True


# ---------------------------------------------------------------------------
# strict_auth_client — AUTH_DISABLED=false, for the require_case_access
# case-access-token matrix (brand-new, proposal-less case chat access).
# ---------------------------------------------------------------------------


@pytest.fixture
async def strict_auth_client(tmp_path, monkeypatch) -> AsyncIterator[httpx.AsyncClient]:
    """Like `api_client` but with AUTH_DISABLED=false (no Firebase in CI).

    Lets the case-access-token / proposal-token / no-credentials branches of
    `require_case_access` be exercised: no credentials -> 401, a brand-new
    case's `access_token` grants chat access with no proposal required, a
    mismatched/invalid case-access token falls through to the standard
    401/403 handling.
    """
    db_path = tmp_path / f"test_{uuid.uuid4().hex}.db"
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("AUTH_DISABLED", "false")
    monkeypatch.setenv("DATABASE_URL", f"sqlite+aiosqlite:///{db_path}")
    monkeypatch.setenv("PROPOSAL_TOKEN_SECRET", PROPOSAL_SECRET)
    monkeypatch.setenv("PUBLIC_BASE_URL", "http://localhost:8000")
    monkeypatch.setenv("INTERNAL_API_TOKEN", INTERNAL_TOKEN)
    monkeypatch.setenv("PAYMENT_PROVIDER", "sandbox")
    monkeypatch.setenv("EMAIL_PROVIDER", "console")
    monkeypatch.setenv("CRM_PROVIDER", "sandbox")
    monkeypatch.setenv("RESERVATION_PROVIDER", "sandbox")
    monkeypatch.delenv("ALLOW_ORIGINS", raising=False)
    monkeypatch.delenv("GOOGLE_CLOUD_PROJECT", raising=False)

    get_settings.cache_clear()
    get_engine.cache_clear()

    import app.fast_api_app as fast_api_app_module

    importlib.reload(fast_api_app_module)

    async with fast_api_app_module.app.router.lifespan_context(fast_api_app_module.app):
        transport = httpx.ASGITransport(app=fast_api_app_module.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            yield client

    get_settings.cache_clear()
    get_engine.cache_clear()


async def test_chat_no_credentials_401_under_strict_auth(strict_auth_client) -> None:
    case_id = await _create_case(strict_auth_client, "Strict Case", "strict@example.com")
    resp = await strict_auth_client.post(
        f"/api/cases/{case_id}/chat", json={"message": "hi"}
    )
    assert resp.status_code == 401


async def test_chat_case_access_token_from_create_grants_access_to_new_case(
    strict_auth_client, monkeypatch
) -> None:
    """A brand-new, proposal-less case's `access_token` (returned by
    `POST /api/cases`) must grant immediate chat access — this is the bug
    this token exists to fix: no proposal, no bearer token, no login."""
    resp = await strict_auth_client.post(
        "/api/cases", json={"name": "Fresh Client", "email": "fresh@example.com"}
    )
    assert resp.status_code == 200
    case = resp.json()["case"]
    case_id = case["id"]
    access_token = case["access_token"]
    assert access_token.startswith("case-access:")

    _install_fake_runtime(monkeypatch, [_fake_text_event("Karibu! Tell me about your trip.")])

    resp = await strict_auth_client.post(
        f"/api/cases/{case_id}/chat",
        json={"message": "hi"},
        headers={"Authorization": f"Bearer {access_token}"},
    )
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/event-stream")
    frames = _parse_sse_frames(resp.text)
    assert frames[0] == {"type": "agent_event", "text": "Karibu! Tell me about your trip."}
    assert frames[-1]["type"] == "case_update"


async def test_chat_case_access_token_for_other_case_does_not_grant_access(
    strict_auth_client,
) -> None:
    """A case-access token minted for case A must not grant access to case B —
    it falls through to the standard no-credentials 401 rather than raising
    a hard 403, matching how an absent Authorization header would behave."""
    resp_a = await strict_auth_client.post(
        "/api/cases", json={"name": "Client A", "email": "a@example.com"}
    )
    token_a = resp_a.json()["case"]["access_token"]

    resp_b = await strict_auth_client.post(
        "/api/cases", json={"name": "Client B", "email": "b@example.com"}
    )
    case_id_b = resp_b.json()["case"]["id"]

    resp = await strict_auth_client.post(
        f"/api/cases/{case_id_b}/chat",
        json={"message": "hi"},
        headers={"Authorization": f"Bearer {token_a}"},
    )
    assert resp.status_code == 401


async def test_chat_malformed_case_access_token_falls_through_to_401(
    strict_auth_client,
) -> None:
    case_id = await _create_case(strict_auth_client, "Malformed Case", "malformed@example.com")
    resp = await strict_auth_client.post(
        f"/api/cases/{case_id}/chat",
        json={"message": "hi"},
        headers={"Authorization": "Bearer case-access:not-a-real-token"},
    )
    assert resp.status_code == 401
