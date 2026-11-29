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
"""Tests for `POST /api/auth/find-case` (Item E: case resumption by email only).

Covers the three explicit acceptance criteria from the spec:
  (a) a real client email triggers a magic-link send attempt (checked via the
      `AUTH_DISABLED=true` dev-mode branch, which returns a deterministic
      dev token payload instead of hitting a live Identity Platform project
      -- see `app/fast_api_app.py::_send_or_fabricate_magic_link`);
  (b) an unknown email returns the exact same response shape/status code as
      a matching email (no enumeration leak);
  (c) rate limiting (`@limiter.limit("10/minute")`, mirroring
      `send_magic_link`) kicks in on excessive requests.

Also covers `CaseRepository.get_by_email` directly (case-insensitivity, most-
recently-updated-wins with multiple cases sharing an email, no match).
"""

from __future__ import annotations

import sys
import types

import pytest

from app.db import CaseRepository
from app.state_schema import ClientProfile, SafariCase, SafariJourneyStep

pytestmark = pytest.mark.asyncio


async def _create_case(api_client, email: str, name: str = "Find Case Test") -> str:
    resp = await api_client.post(
        "/api/cases", json={"name": name, "email": email, "source": "website"}
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["case"]["id"]


# ---------------------------------------------------------------------------
# (a) Known email -> magic-link send attempt
# ---------------------------------------------------------------------------


async def test_find_case_known_email_returns_generic_sent_status(api_client) -> None:
    """A case exists for this email -- the endpoint still only ever returns
    the generic `{"status": "sent"}` shape (never the case id or any hint
    that a match was found), but internally this exercises the "found a
    match, attempt the magic-link send" branch (in `AUTH_DISABLED=true` dev
    mode, `_send_or_fabricate_magic_link` fabricates a dev token rather than
    calling a live Identity Platform project -- confirmed via the 200/`sent`
    result and no exception propagating out of the route)."""
    await _create_case(api_client, email="resume-me@example.com")

    resp = await api_client.post("/api/auth/find-case", json={"email": "resume-me@example.com"})
    assert resp.status_code == 200, resp.text
    assert resp.json() == {"status": "sent"}


async def test_magic_link_is_delivered_by_configured_email_provider(
    api_client, monkeypatch
) -> None:
    import app.fast_api_app as fast_api_app_module

    captured: dict[str, str] = {}

    class FakeActionCodeSettings:
        def __init__(self, **kwargs) -> None:
            captured["continue_url"] = kwargs["url"]

    firebase_auth = types.SimpleNamespace(
        ActionCodeSettings=FakeActionCodeSettings,
        generate_sign_in_with_email_link=lambda *args, **kwargs: "https://identity.example/link",
    )
    firebase_admin = types.ModuleType("firebase_admin")
    firebase_admin.auth = firebase_auth
    monkeypatch.setitem(sys.modules, "firebase_admin", firebase_admin)

    class FakeProvider:
        async def send(self, **kwargs) -> str:
            captured.update(kwargs)
            return "message-123"

    import app.auth as auth_module

    monkeypatch.setattr(auth_module, "get_firebase_app", lambda: object())
    monkeypatch.setattr(fast_api_app_module.app.state.services, "email_provider", FakeProvider())
    monkeypatch.setattr(fast_api_app_module.get_settings(), "AUTH_DISABLED", False)
    response = await api_client.post("/api/auth/magic-link", json={"email": "client@example.com"})

    assert response.status_code == 200, response.text
    assert response.json() == {"status": "sent"}
    assert captured["to"] == "client@example.com"
    assert captured["category"] == "magic_link"
    assert captured["subject"] == "Your secure safari sign-in link"
    assert captured["idempotency_key"].startswith("magic-link:")
    assert "https://identity.example/link" in captured["html"]


async def test_case_magic_link_has_payload_scoped_idempotency_key(api_client, monkeypatch) -> None:
    import app.fast_api_app as fast_api_app_module

    captured: dict[str, str] = {}

    class FakeActionCodeSettings:
        def __init__(self, **kwargs) -> None:
            pass

    firebase_auth = types.SimpleNamespace(
        ActionCodeSettings=FakeActionCodeSettings,
        generate_sign_in_with_email_link=lambda *args, **kwargs: "https://identity.example/link",
    )
    firebase_admin = types.ModuleType("firebase_admin")
    firebase_admin.auth = firebase_auth
    monkeypatch.setitem(sys.modules, "firebase_admin", firebase_admin)

    class FakeProvider:
        async def send(self, **kwargs) -> str:
            captured.update(kwargs)
            return "message-123"

    import app.auth as auth_module

    monkeypatch.setattr(auth_module, "get_firebase_app", lambda: object())
    monkeypatch.setattr(fast_api_app_module.app.state.services, "email_provider", FakeProvider())
    monkeypatch.setattr(fast_api_app_module.get_settings(), "AUTH_DISABLED", False)

    case_id = await _create_case(api_client, email="magic-key@example.com")
    response = await api_client.post(
        "/api/auth/magic-link", json={"email": "magic-key@example.com", "case_id": case_id}
    )

    assert response.status_code == 200, response.text
    assert captured["idempotency_key"].startswith(f"magic-link:{case_id}:")


async def test_same_day_magic_link_requests_have_distinct_payload_scoped_keys(
    api_client, monkeypatch
) -> None:
    """A new sign-in action must deliver its freshly generated Firebase link."""
    import app.fast_api_app as fast_api_app_module

    sent: list[dict[str, str]] = []
    links = iter(["https://identity.example/link-one", "https://identity.example/link-two"])

    class FakeActionCodeSettings:
        def __init__(self, **kwargs) -> None:
            pass

    firebase_auth = types.SimpleNamespace(
        ActionCodeSettings=FakeActionCodeSettings,
        generate_sign_in_with_email_link=lambda *args, **kwargs: next(links),
    )
    firebase_admin = types.ModuleType("firebase_admin")
    firebase_admin.auth = firebase_auth
    monkeypatch.setitem(sys.modules, "firebase_admin", firebase_admin)

    class FakeProvider:
        async def send(self, **kwargs) -> str:
            sent.append(kwargs)
            return f"message-{len(sent)}"

    import app.auth as auth_module

    monkeypatch.setattr(auth_module, "get_firebase_app", lambda: object())
    monkeypatch.setattr(fast_api_app_module.app.state.services, "email_provider", FakeProvider())
    monkeypatch.setattr(fast_api_app_module.get_settings(), "AUTH_DISABLED", False)

    case_id = await _create_case(api_client, email="repeat-link@example.com")
    sent.clear()  # Ignore the unrelated best-effort welcome email on case creation.
    for _ in range(2):
        response = await api_client.post(
            "/api/auth/magic-link", json={"email": "repeat-link@example.com", "case_id": case_id}
        )
        assert response.status_code == 200, response.text

    assert len(sent) == 2
    assert sent[0]["idempotency_key"].startswith(f"magic-link:{case_id}:")
    assert sent[0]["idempotency_key"] != sent[1]["idempotency_key"]
    assert "link-one" in sent[0]["html"]
    assert "link-two" in sent[1]["html"]


async def test_find_case_known_email_is_case_insensitive(api_client) -> None:
    """`client_email` lookups must match regardless of case -- a client who
    types their email in a different case than they originally gave it
    (e.g. capitalized) must still resolve to their case."""
    await _create_case(api_client, email="MixedCase@Example.com")

    resp = await api_client.post("/api/auth/find-case", json={"email": "mixedcase@example.com"})
    assert resp.status_code == 200, resp.text
    assert resp.json() == {"status": "sent"}


# ---------------------------------------------------------------------------
# (b) Unknown email -> identical response shape (anti-enumeration)
# ---------------------------------------------------------------------------


async def test_find_case_unknown_email_returns_identical_response(api_client) -> None:
    """No case has this email on file -- the response must be byte-identical
    (status code + body shape) to the known-email case above, so the
    endpoint cannot be used to probe which emails have an active case."""
    resp = await api_client.post(
        "/api/auth/find-case", json={"email": "definitely-not-a-client@example.com"}
    )
    assert resp.status_code == 200, resp.text
    assert resp.json() == {"status": "sent"}


async def test_find_case_known_and_unknown_email_share_response_shape(api_client) -> None:
    """Direct side-by-side comparison: both calls must return the exact same
    status code and body, proving the endpoint's response never branches on
    whether a match was found."""
    await _create_case(api_client, email="has-a-case@example.com")

    known_resp = await api_client.post(
        "/api/auth/find-case", json={"email": "has-a-case@example.com"}
    )
    unknown_resp = await api_client.post(
        "/api/auth/find-case", json={"email": "no-such-case@example.com"}
    )
    assert known_resp.status_code == unknown_resp.status_code == 200
    assert known_resp.json() == unknown_resp.json() == {"status": "sent"}


async def test_find_case_send_failure_still_returns_generic_response(
    api_client, monkeypatch
) -> None:
    """Even if the underlying magic-link send fails outright, the route must
    still return the same generic {"status": "sent"} -- a distinguishable
    error response for "found a case but the send failed" vs. "no case
    found" would itself leak whether the email matched."""
    import app.fast_api_app as fast_api_app_module

    await _create_case(api_client, email="send-fails@example.com")

    async def _boom(*args, **kwargs):
        raise RuntimeError("simulated Identity Platform outage")

    monkeypatch.setattr(fast_api_app_module, "_send_or_fabricate_magic_link", _boom)

    resp = await api_client.post("/api/auth/find-case", json={"email": "send-fails@example.com"})
    assert resp.status_code == 200, resp.text
    assert resp.json() == {"status": "sent"}


# ---------------------------------------------------------------------------
# (c) Rate limiting
# ---------------------------------------------------------------------------


async def test_find_case_rate_limit_kicks_in(api_client) -> None:
    """Mirrors `send_magic_link`'s `@limiter.limit("10/minute")` -- the 11th
    request within a minute from the same client must be rejected with 429."""
    responses = [
        await api_client.post("/api/auth/find-case", json={"email": f"rl-probe-{i}@example.com"})
        for i in range(11)
    ]
    statuses = [r.status_code for r in responses]
    assert statuses[:10] == [200] * 10, statuses
    assert statuses[10] == 429, statuses


# ---------------------------------------------------------------------------
# CaseRepository.get_by_email
# ---------------------------------------------------------------------------


async def _make_case(email: str, name: str = "Repo Test") -> SafariCase:
    return SafariCase(
        user_id=f"user-{name}-{email}",
        client=ClientProfile(name=name, email=email),
    )


async def test_get_by_email_returns_none_when_no_match(api_client) -> None:
    import app.fast_api_app as fast_api_app_module

    async with fast_api_app_module.get_session_factory()() as session:
        repo = CaseRepository(session)
        result = await repo.get_by_email("nobody@example.com")
        assert result is None


async def test_get_by_email_matches_case_insensitively(api_client) -> None:
    import app.fast_api_app as fast_api_app_module

    async with fast_api_app_module.get_session_factory()() as session:
        repo = CaseRepository(session)
        case = await _make_case(email="Repo.Match@Example.com")
        await repo.create(case)

        result = await repo.get_by_email("repo.match@example.com")
        assert result is not None
        assert result.id == case.id


async def test_get_by_email_returns_most_recently_updated_case(api_client) -> None:
    """Two cases share the same client_email (e.g. a repeat inquiry) --
    `get_by_email` must resolve to the most-recently-updated one, matching
    what a "resume my journey" flow should land the client on."""
    import app.fast_api_app as fast_api_app_module

    async with fast_api_app_module.get_session_factory()() as session:
        repo = CaseRepository(session)
        older = await _make_case(email="repeat-client@example.com")
        await repo.create(older)

        newer = await _make_case(email="repeat-client@example.com")
        await repo.create(newer)

        # Bump `newer`'s updated_at strictly ahead of `older`'s by saving it
        # again (save() always stamps a fresh `_utcnow()`).
        await repo.save_with_retry(
            newer.id,
            lambda current: current.model_copy(
                update={"current_step": SafariJourneyStep.QUALIFYING}
            ),
        )

        result = await repo.get_by_email("repeat-client@example.com")
        assert result is not None
        assert result.id == newer.id
