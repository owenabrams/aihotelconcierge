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
"""Regression tests for `suppress_wake_up` on `capture_lead` / `generate_proposal`.

Bug: `internal_capture_lead` (hit by the `capture_lead` ADK tool) and
`internal_create_proposal` (hit by the `generate_proposal` ADK tool) are both
invoked *from inside* an already-running ADK turn on the same `session_id`
(the model called the tool; that turn's `runner.run_async()` is still
consuming events for the session when the route executes). Before this fix,
their `handler.transition(...)` calls did not pass `suppress_wake_up=True`,
so `transition()`'s usual best-effort wake-up turn fired a *second*,
concurrent `runner.run_async()` against the exact same session -- both
writers then raced to append events via ADK's `DatabaseSessionService`, and
whichever committed last hit ADK's own optimistic-concurrency guard
(`StaleSessionError: The session has been modified in storage since it was
loaded`), crashing the outer (real) turn the client was waiting on. This was
confirmed live in production via the raw ADK `events` table and Cloud Run
logs.

These tests override `get_resume_handler` with a handler wired to a
`FakeRunner` (same pattern as `tests/unit/test_pre_departure_activation.py`)
so we can assert *no* wake-up turn is attempted for either route, proving the
`suppress_wake_up=True` fix sticks at the HTTP-route level (not just as a
unit-level flag on `transition()`).
"""

from __future__ import annotations

import pytest
from fastapi import Depends

from app.db import CaseRepository, get_session_factory
from app.resume_handler import SafariResumeHandler

from .conftest import internal_headers

pytestmark = pytest.mark.usefixtures("published_package")

PACKAGE_ID = "tz-serengeti-budget-camping-6d"


async def _seed_session_id(case_id: str, session_id: str = "fake-adk-session-1") -> None:
    """Give the case a `session_id` so `_wake_agent` doesn't short-circuit.

    `_wake_agent` returns early (no runner call at all) when
    `case.session_id` is falsy, regardless of `suppress_wake_up` -- a fresh
    case from `POST /api/cases` has no session_id yet (it's only set once a
    chat turn runs). Without this, the regression tests below would pass
    trivially even with the bug reintroduced, because no wake-up would ever
    be attempted either way.
    """
    factory = get_session_factory()
    async with factory() as session:
        repo = CaseRepository(session)
        await repo.save_with_retry(
            case_id, lambda current: current.model_copy(update={"session_id": session_id})
        )


class FakeRunner:
    """Minimal `google.adk.runners.Runner` stand-in that just counts calls."""

    def __init__(self) -> None:
        self.run_calls: list[dict] = []

    async def run_async(self, **kwargs):  # noqa: ANN003 - test double
        self.run_calls.append(kwargs)
        return
        yield  # pragma: no cover - makes this an async generator


def _install_fake_resume_handler(fast_api_app_module) -> FakeRunner:
    """Override `get_resume_handler` with one wired to a `FakeRunner`.

    Keeps the real per-request `CaseRepository` (via `Depends(get_repo)`) so
    the route's actual DB writes are unaffected -- only the wake-up-turn
    runner is faked out, so we can assert whether it was invoked.

    Must resolve `get_repo`/`get_resume_handler` off the *reloaded* module
    passed in (`fast_api_app_module`), not a module-level import in this test
    file: the `api_client` fixture does `importlib.reload(fast_api_app_module)`
    per test, which creates brand-new function objects, so
    `app.dependency_overrides[key]` only takes effect for a `key` that is
    `is`-identical to what the routes actually `Depends()` on post-reload.
    """
    fake_runner = FakeRunner()

    def factory():
        return fake_runner

    async def _fake_get_resume_handler(
        repo: CaseRepository = Depends(fast_api_app_module.get_repo),
    ) -> SafariResumeHandler:
        return SafariResumeHandler(repo, runner_factory=factory)

    fast_api_app_module.app.dependency_overrides[fast_api_app_module.get_resume_handler] = (
        _fake_get_resume_handler
    )
    return fake_runner


async def test_capture_lead_does_not_trigger_wake_up_turn(api_client) -> None:
    """`capture_lead`'s route must not race the live turn that called it."""
    import app.fast_api_app as fast_api_app_module

    fake_runner = _install_fake_resume_handler(fast_api_app_module)
    try:
        resp = await api_client.post(
            "/api/cases", json={"name": "Abe", "email": "abe@example.com", "source": "website"}
        )
        assert resp.status_code == 200
        case_id = resp.json()["case"]["id"]
        await _seed_session_id(case_id)

        resp = await api_client.post(
            f"/internal/cases/{case_id}/lead",
            json={"name": "Abe", "email": "abe@example.com", "party_size": 2},
            headers=internal_headers(),
        )
        assert resp.status_code == 200
        assert resp.json()["status"] == "QUALIFYING"

        # The whole point of `suppress_wake_up=True` here: no second
        # concurrent `runner.run_async()` call against the same session as
        # the live turn that invoked `capture_lead` in the first place.
        assert fake_runner.run_calls == []
    finally:
        overrides = fast_api_app_module.app.dependency_overrides
        overrides.pop(fast_api_app_module.get_resume_handler, None)


async def test_generate_proposal_does_not_trigger_wake_up_turn(api_client) -> None:
    """`generate_proposal`'s route must not race the live turn that called it."""
    import app.fast_api_app as fast_api_app_module

    fake_runner = _install_fake_resume_handler(fast_api_app_module)
    try:
        resp = await api_client.post(
            "/api/cases", json={"name": "Abe", "email": "abe@example.com", "source": "website"}
        )
        assert resp.status_code == 200
        case_id = resp.json()["case"]["id"]
        await _seed_session_id(case_id)

        resp = await api_client.post(
            f"/internal/cases/{case_id}/lead",
            json={"name": "Abe", "email": "abe@example.com", "party_size": 2},
            headers=internal_headers(),
        )
        assert resp.status_code == 200

        resp = await api_client.post(
            f"/internal/cases/{case_id}/proposals",
            json={"package_id": PACKAGE_ID, "party_size": 2, "month": "jul"},
            headers=internal_headers(),
        )
        assert resp.status_code == 200
        assert resp.json()["proposal_version"] == 1

        # First proposal (version == 1) advances to PROPOSAL_SENT -- must
        # also not trigger a wake-up turn, for the same reason as
        # `capture_lead` above.
        assert fake_runner.run_calls == []
    finally:
        overrides = fast_api_app_module.app.dependency_overrides
        overrides.pop(fast_api_app_module.get_resume_handler, None)
