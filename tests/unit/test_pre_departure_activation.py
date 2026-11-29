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
"""Tests for Phase A Task 2: PRE_DEPARTURE auto-advance + checklist seeding.

Covers what `tests/unit/test_state_machine.py` does not:
- a single sandbox payment webhook lands the case at PRE_DEPARTURE with
  BOTH `state_transition` audit events plus a seeded checklist and a
  `checklist_updated` event;
- exactly one wake-up turn is attempted for the whole chain
  (`suppress_wake_up=True` on the first leg);
- duplicate stripe deliveries are a full no-op (no second seed, no second
  wake-up);
- checklist seeding happens exactly once ("seed-once"), including on an
  ops manual override into PRE_DEPARTURE;
- checklist seeding resolves the booked package's extras from the latest
  proposal, falling back to the baseline six when no package can be
  resolved;
- auto-advance failure fallback: the case stays at DEPOSIT_PAID, an
  `auto_advance_failed` event is appended, and the stripe webhook dedupe
  row is NOT unmarked (so a naive retry would be a no-op, matching the
  plan's "best-effort, not transactional" design call).
"""

from __future__ import annotations

import uuid

import pytest

from app.checklist import DEFAULT_CHECKLIST_ITEMS
from app.db import CaseRepository, create_all_tables, get_session_factory
from app.resume_handler import SafariResumeHandler
from app.state_schema import (
    ClientProfile,
    PaymentRecord,
    ProposalRecord,
    SafariCase,
    SafariJourneyStep,
)


@pytest.fixture
async def db_url(tmp_path) -> str:
    path = tmp_path / f"test_{uuid.uuid4().hex}.db"
    url = f"sqlite+aiosqlite:///{path}"
    await create_all_tables(url)
    return url


@pytest.fixture
async def repo(db_url: str) -> CaseRepository:
    factory = get_session_factory(db_url)
    async with factory() as session:
        yield CaseRepository(session)


class FakeRunner:
    """Minimal `google.adk.runners.Runner` stand-in that just counts calls."""

    def __init__(self) -> None:
        self.run_calls: list[dict] = []

    async def run_async(self, **kwargs):  # noqa: ANN003 - test double
        self.run_calls.append(kwargs)
        return
        yield  # pragma: no cover - makes this an async generator


def _make_runner_factory():
    """Build a `runner_factory` callable and expose the underlying `FakeRunner` for assertions."""
    fake_runner = FakeRunner()

    def factory():
        return fake_runner

    return factory, fake_runner


def _make_case(**overrides) -> SafariCase:
    defaults: dict = dict(
        user_id="user-1",
        session_id="session-1",
        client=ClientProfile(name="Jane Client", email="jane@example.com"),
    )
    defaults.update(overrides)
    return SafariCase(**defaults)


def _proposal(package_id: str = "tz-serengeti-classic-7d", version: int = 1) -> ProposalRecord:
    return ProposalRecord(
        version=version,
        package_id=package_id,
        price_usd=4850.0,
        html_artifact_id=f"artifact-{version}",
        token="tok",
    )


def _payment(event_id: str = "evt_1") -> PaymentRecord:
    return PaymentRecord(
        checkout_session_id="cs_test_1",
        amount=145500,
        currency="usd",
        event_id=event_id,
    )


async def _seed_negotiating_case_with_proposal(
    repo: CaseRepository, package_id: str = "tz-serengeti-classic-7d"
) -> SafariCase:
    case = _make_case(
        current_step=SafariJourneyStep.NEGOTIATING,
        proposals=[_proposal(package_id=package_id)],
    )
    return await repo.create(case)


# ---------------------------------------------------------------------------
# Full webhook chain: NEGOTIATING -> DEPOSIT_PAID -> PRE_DEPARTURE.
# ---------------------------------------------------------------------------


async def test_payment_webhook_auto_advances_to_pre_departure_with_seeded_checklist(
    repo: CaseRepository,
) -> None:
    runner_factory, fake_runner = _make_runner_factory()
    handler = SafariResumeHandler(repo, runner_factory=runner_factory)
    case = await _seed_negotiating_case_with_proposal(repo)

    await handler.payment_confirmed_callback(
        case.id,
        checkout_session_id="cs_1",
        amount=145500,
        currency="usd",
        event_id="evt_pay_1",
    )

    fetched = await repo.get(case.id)
    assert fetched is not None
    assert fetched.current_step == SafariJourneyStep.PRE_DEPARTURE
    assert len(fetched.checklist) == len(DEFAULT_CHECKLIST_ITEMS)
    assert all(item.status == "pending" for item in fetched.checklist)

    events = await repo.list_events(case.id)
    kinds = [e.kind for e in events]
    assert kinds.count("payment_confirmed") == 1
    assert kinds.count("state_transition") == 2
    assert kinds.count("checklist_updated") == 1

    transitions = [e for e in events if e.kind == "state_transition"]
    assert transitions[0].payload["from"] == "NEGOTIATING"
    assert transitions[0].payload["to"] == "DEPOSIT_PAID"
    assert transitions[0].payload["actor"] == "webhook:stripe"
    assert transitions[1].payload["from"] == "DEPOSIT_PAID"
    assert transitions[1].payload["to"] == "PRE_DEPARTURE"
    assert transitions[1].payload["actor"] == "system:auto_advance"

    checklist_event = next(e for e in events if e.kind == "checklist_updated")
    assert checklist_event.actor == "system"
    assert checklist_event.detail == "checklist seeded"

    # Exactly one wake-up attempt for the whole chain (suppress_wake_up=True
    # on the DEPOSIT_PAID leg; the PRE_DEPARTURE leg sends the single turn).
    assert len(fake_runner.run_calls) == 1


async def test_payment_webhook_seeds_package_specific_checklist_extras(
    repo: CaseRepository,
) -> None:
    """A booked gorilla-trek package layers its extra checklist item on top of the baseline."""
    handler = SafariResumeHandler(repo, runner_factory=None)
    case = await _seed_negotiating_case_with_proposal(
        repo, package_id="ug-bwindi-gorilla-classic-5d"
    )

    await handler.payment_confirmed_callback(
        case.id,
        checkout_session_id="cs_1",
        amount=145500,
        currency="usd",
        event_id="evt_pay_gorilla",
    )

    fetched = await repo.get(case.id)
    assert fetched is not None
    keys = [item.key for item in fetched.checklist]
    assert "gorilla_permit_confirmation" in keys
    assert len(fetched.checklist) == len(DEFAULT_CHECKLIST_ITEMS) + 1


async def test_payment_webhook_falls_back_to_baseline_checklist_without_a_resolvable_package(
    repo: CaseRepository,
) -> None:
    """No proposal on the case -> checklist still seeds with the baseline six items."""
    handler = SafariResumeHandler(repo, runner_factory=None)
    case = await repo.create(
        _make_case(current_step=SafariJourneyStep.NEGOTIATING, proposals=[])
    )

    await handler.payment_confirmed_callback(
        case.id,
        checkout_session_id="cs_1",
        amount=145500,
        currency="usd",
        event_id="evt_pay_no_pkg",
    )

    fetched = await repo.get(case.id)
    assert fetched is not None
    assert fetched.current_step == SafariJourneyStep.PRE_DEPARTURE
    assert len(fetched.checklist) == len(DEFAULT_CHECKLIST_ITEMS)


async def test_duplicate_payment_webhook_delivery_is_a_full_no_op(
    repo: CaseRepository,
) -> None:
    runner_factory, fake_runner = _make_runner_factory()
    handler = SafariResumeHandler(repo, runner_factory=runner_factory)
    case = await _seed_negotiating_case_with_proposal(repo)

    await handler.payment_confirmed_callback(
        case.id, checkout_session_id="cs_1", amount=145500, currency="usd", event_id="evt_dup"
    )
    await handler.payment_confirmed_callback(
        case.id, checkout_session_id="cs_1", amount=145500, currency="usd", event_id="evt_dup"
    )

    fetched = await repo.get(case.id)
    assert fetched is not None
    assert fetched.current_step == SafariJourneyStep.PRE_DEPARTURE

    events = await repo.list_events(case.id)
    kinds = [e.kind for e in events]
    assert kinds.count("payment_confirmed") == 1
    assert kinds.count("state_transition") == 2
    assert kinds.count("checklist_updated") == 1
    # The duplicate delivery never re-enters transition()/wake-up at all.
    assert len(fake_runner.run_calls) == 1


async def test_manual_override_into_pre_departure_also_seeds_checklist_once(
    repo: CaseRepository,
) -> None:
    """Ops overriding DEPOSIT_PAID -> PRE_DEPARTURE also seeds the checklist."""
    handler = SafariResumeHandler(repo, runner_factory=None)
    case = await repo.create(
        _make_case(
            current_step=SafariJourneyStep.DEPOSIT_PAID,
            proposals=[_proposal()],
            payment=_payment(),
        )
    )

    updated = await handler.transition(
        case.id,
        SafariJourneyStep.PRE_DEPARTURE,
        actor="ops:staff@example.com",
        reason="manual override",
    )
    assert len(updated.checklist) == len(DEFAULT_CHECKLIST_ITEMS)

    events = await repo.list_events(case.id)
    assert [e.kind for e in events].count("checklist_updated") == 1


async def test_checklist_seeds_only_once_even_if_re_entered(repo: CaseRepository) -> None:
    """A case that already has a checklist keeps it verbatim (seed-once, no re-seed/duplication)."""
    handler = SafariResumeHandler(repo, runner_factory=None)
    case = await repo.create(
        _make_case(
            current_step=SafariJourneyStep.DEPOSIT_PAID,
            proposals=[_proposal()],
            payment=_payment(),
        )
    )
    await handler.transition(
        case.id,
        SafariJourneyStep.PRE_DEPARTURE,
        actor="ops:staff@example.com",
        reason="first entry",
    )
    fetched = await repo.get(case.id)
    assert fetched is not None
    # Simulate the client having ticked an item after the checklist was seeded.
    ticked_checklist = [item.model_copy() for item in fetched.checklist]
    ticked_checklist[0].status = "done"
    fetched = fetched.model_copy(update={"checklist": ticked_checklist})
    await repo.save(fetched)

    # Calling the seed guard again (e.g. a second, hypothetical on-enter
    # invocation) must be a no-op: the client's tick must not be clobbered.
    reloaded = await repo.get(case.id)
    assert reloaded is not None
    guarded = await handler._seed_checklist_if_entering_pre_departure(reloaded)
    assert guarded.checklist[0].status == "done"

    events = await repo.list_events(case.id)
    assert [e.kind for e in events].count("checklist_updated") == 1


# ---------------------------------------------------------------------------
# Auto-advance failure fallback (best-effort, not transactional).
# ---------------------------------------------------------------------------


async def test_auto_advance_failure_leaves_case_at_deposit_paid_and_keeps_dedupe_marked(
    repo: CaseRepository, monkeypatch
) -> None:
    """If the chained PRE_DEPARTURE leg fails, DEPOSIT_PAID sticks and the stripe

    dedupe row stays marked (so a naive Stripe retry of the same event is a
    no-op, per the plan's explicit "do NOT unmark" design call).
    """
    handler = SafariResumeHandler(repo, runner_factory=None)
    case = await _seed_negotiating_case_with_proposal(repo)

    real_transition = handler.transition
    call_count = {"n": 0}

    async def failing_transition(case_id, to_step, **kwargs):
        call_count["n"] += 1
        if to_step == SafariJourneyStep.PRE_DEPARTURE:
            raise RuntimeError("simulated auto-advance failure")
        return await real_transition(case_id, to_step, **kwargs)

    monkeypatch.setattr(handler, "transition", failing_transition)

    await handler.payment_confirmed_callback(
        case.id,
        checkout_session_id="cs_1",
        amount=145500,
        currency="usd",
        event_id="evt_fail",
    )

    fetched = await repo.get(case.id)
    assert fetched is not None
    assert fetched.current_step == SafariJourneyStep.DEPOSIT_PAID
    assert fetched.checklist == []

    events = await repo.list_events(case.id)
    kinds = [e.kind for e in events]
    assert kinds.count("payment_confirmed") == 1
    assert kinds.count("state_transition") == 1
    assert kinds.count("auto_advance_failed") == 1

    # The stripe dedupe row must still be marked: a retry of the exact same
    # event is treated as a duplicate no-op, not a fresh attempt.
    first_delivery_again = await repo.mark_webhook_processed("stripe", "evt_fail")
    assert first_delivery_again is False


async def test_auto_advance_failure_event_append_is_best_effort(
    repo: CaseRepository, monkeypatch
) -> None:
    """Even if appending the `auto_advance_failed` event itself fails, nothing raises."""
    handler = SafariResumeHandler(repo, runner_factory=None)
    case = await _seed_negotiating_case_with_proposal(repo)

    real_transition = handler.transition

    async def failing_transition(case_id, to_step, **kwargs):
        if to_step == SafariJourneyStep.PRE_DEPARTURE:
            raise RuntimeError("simulated auto-advance failure")
        return await real_transition(case_id, to_step, **kwargs)

    real_append_event = handler._repo.append_event
    call_count = {"n": 0}

    async def flaky_append_event(case_id, event):
        call_count["n"] += 1
        if event.kind == "auto_advance_failed":
            raise RuntimeError("simulated audit-log outage")
        return await real_append_event(case_id, event)

    monkeypatch.setattr(handler, "transition", failing_transition)
    monkeypatch.setattr(handler._repo, "append_event", flaky_append_event)

    # Must not raise despite both the auto-advance and the audit append failing.
    await handler.payment_confirmed_callback(
        case.id,
        checkout_session_id="cs_1",
        amount=145500,
        currency="usd",
        event_id="evt_fail_append",
    )

    fetched = await repo.get(case.id)
    assert fetched is not None
    assert fetched.current_step == SafariJourneyStep.DEPOSIT_PAID
