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
"""Tests for `app/resume_handler.py::SafariResumeHandler` (Task 2).

Covers:
- every allowed transition succeeds once its gate is satisfied;
- every disallowed/skip/backward transition raises `InvalidStateTransitionError`;
- each gate predicate's failure case;
- webhook idempotency (duplicate event_id -> single state change + single audit event);
- `client_action_callback` transitions PROPOSAL_SENT -> NEGOTIATING on
  `proposal_accepted` but not on `proposal_viewed`;
- escalation resolve unblocks the thread.

Runs against a fresh tmp-file sqlite DB per test (async, pytest-asyncio),
mirroring `tests/unit/test_repository.py`'s fixture style. `SafariResumeHandler`
is constructed with `runner_factory=None` so no ADK runner/session is needed.
"""

from __future__ import annotations

import uuid
from datetime import date, timedelta

import pytest

from app.db import CaseRepository, create_all_tables, get_session_factory
from app.resume_handler import InvalidStateTransitionError, SafariResumeHandler
from app.state_schema import (
    ALLOWED_TRANSITIONS,
    ClientProfile,
    EscalationRecord,
    PaymentRecord,
    ProposalRecord,
    SafariCase,
    SafariJourneyStep,
    TripPreferences,
)

_LINEAR_ORDER = [
    SafariJourneyStep.INQUIRY_RECEIVED,
    SafariJourneyStep.QUALIFYING,
    SafariJourneyStep.PROPOSAL_SENT,
    SafariJourneyStep.NEGOTIATING,
    SafariJourneyStep.DEPOSIT_PAID,
    SafariJourneyStep.PRE_DEPARTURE,
    SafariJourneyStep.IN_TRIP,
    SafariJourneyStep.POST_TRIP,
]


@pytest.fixture
async def db_url(tmp_path) -> str:
    """A fresh sqlite+aiosqlite URL backed by a tmp file, tables created."""
    path = tmp_path / f"test_{uuid.uuid4().hex}.db"
    url = f"sqlite+aiosqlite:///{path}"
    await create_all_tables(url)
    return url


@pytest.fixture
async def repo(db_url: str) -> CaseRepository:
    """A `CaseRepository` bound to a fresh session on `db_url`."""
    factory = get_session_factory(db_url)
    async with factory() as session:
        yield CaseRepository(session)


@pytest.fixture
def handler(repo: CaseRepository) -> SafariResumeHandler:
    """A `SafariResumeHandler` with no ADK runner (unit-test friendly)."""
    return SafariResumeHandler(repo, runner_factory=None)


def _make_case(**overrides) -> SafariCase:
    defaults: dict = dict(
        user_id="user-1",
        client=ClientProfile(name="Jane Client", email="jane@example.com"),
    )
    defaults.update(overrides)
    return SafariCase(**defaults)


def _proposal(version: int = 1) -> ProposalRecord:
    return ProposalRecord(
        version=version,
        package_id="tz-serengeti-classic-7d",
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


async def _seed_case_at(
    repo: CaseRepository,
    step: SafariJourneyStep,
    *,
    with_proposal: bool = False,
    with_payment: bool = False,
) -> SafariCase:
    """Create a case already sitting at `step`, satisfying any gates it needed to get there.

    Does not itself use `SafariResumeHandler.transition` (that would be
    circular for these tests) — writes `current_step` + supporting fixtures
    directly via the repository, exactly like a real case that already
    progressed through earlier, already-tested transitions.
    """
    case = _make_case(current_step=step)
    if with_proposal or step in (
        SafariJourneyStep.PROPOSAL_SENT,
        SafariJourneyStep.NEGOTIATING,
        SafariJourneyStep.DEPOSIT_PAID,
        SafariJourneyStep.PRE_DEPARTURE,
        SafariJourneyStep.IN_TRIP,
        SafariJourneyStep.POST_TRIP,
    ):
        case = case.model_copy(update={"proposals": [_proposal()]})
    if with_payment or step in (
        SafariJourneyStep.DEPOSIT_PAID,
        SafariJourneyStep.PRE_DEPARTURE,
        SafariJourneyStep.IN_TRIP,
        SafariJourneyStep.POST_TRIP,
    ):
        case = case.model_copy(update={"payment": _payment()})
    return await repo.create(case)


# ---------------------------------------------------------------------------
# Allowed transitions succeed once their gate is satisfied.
# ---------------------------------------------------------------------------


async def test_inquiry_received_to_qualifying_succeeds(
    repo: CaseRepository, handler: SafariResumeHandler
) -> None:
    case = await repo.create(_make_case())

    updated = await handler.transition(
        case.id,
        SafariJourneyStep.QUALIFYING,
        actor="agent",
        reason="lead captured",
    )

    assert updated.current_step == SafariJourneyStep.QUALIFYING
    events = await repo.list_events(case.id)
    assert [e.kind for e in events] == ["state_transition"]
    assert events[0].payload["from"] == "INQUIRY_RECEIVED"
    assert events[0].payload["to"] == "QUALIFYING"


async def test_qualifying_to_proposal_sent_succeeds_with_proposal(
    repo: CaseRepository, handler: SafariResumeHandler
) -> None:
    case = await repo.create(_make_case(current_step=SafariJourneyStep.QUALIFYING))
    case = case.model_copy(update={"proposals": [_proposal()]})
    await repo.save(case)

    updated = await handler.transition(
        case.id,
        SafariJourneyStep.PROPOSAL_SENT,
        actor="agent",
        reason="proposal generated",
    )

    assert updated.current_step == SafariJourneyStep.PROPOSAL_SENT


async def test_proposal_sent_to_negotiating_succeeds_with_client_action(
    repo: CaseRepository, handler: SafariResumeHandler
) -> None:
    case = await _seed_case_at(repo, SafariJourneyStep.PROPOSAL_SENT)
    await handler.client_action_callback(
        case.id, "proposal_accepted", event_id="evt_action_1", detail={}
    )

    fetched = await repo.get(case.id)
    assert fetched is not None
    assert fetched.current_step == SafariJourneyStep.NEGOTIATING


async def test_negotiating_to_deposit_paid_succeeds_with_verified_payment(
    repo: CaseRepository, handler: SafariResumeHandler
) -> None:
    case = await _seed_case_at(repo, SafariJourneyStep.NEGOTIATING)

    await handler.payment_confirmed_callback(
        case.id,
        checkout_session_id="cs_test_1",
        amount=145500,
        currency="usd",
        event_id="evt_pay_1",
    )

    # Payment auto-advances DEPOSIT_PAID -> PRE_DEPARTURE (Task 2); the payment
    # record itself is unaffected by the second leg.
    fetched = await repo.get(case.id)
    assert fetched is not None
    assert fetched.current_step == SafariJourneyStep.PRE_DEPARTURE
    assert fetched.payment is not None
    assert fetched.payment.event_id == "evt_pay_1"


async def test_deposit_paid_to_pre_departure_succeeds_with_verified_payment(
    repo: CaseRepository, handler: SafariResumeHandler
) -> None:
    """PRE_DEPARTURE's gate passes once a verified payment is on file (Task 2)."""
    case = await _seed_case_at(repo, SafariJourneyStep.DEPOSIT_PAID)

    updated = await handler.transition(
        case.id,
        SafariJourneyStep.PRE_DEPARTURE,
        actor="ops:staff@example.com",
        reason="manual override",
    )

    assert updated.current_step == SafariJourneyStep.PRE_DEPARTURE


async def test_deposit_paid_to_pre_departure_blocked_without_payment(
    repo: CaseRepository, handler: SafariResumeHandler
) -> None:
    """PRE_DEPARTURE's gate still fails when there is no verified payment."""
    case = await repo.create(
        _make_case(current_step=SafariJourneyStep.DEPOSIT_PAID, proposals=[_proposal()])
    )

    with pytest.raises(InvalidStateTransitionError, match="no verified payment record present"):
        await handler.transition(
            case.id,
            SafariJourneyStep.PRE_DEPARTURE,
            actor="ops:staff@example.com",
            reason="manual override attempt",
        )


# ---------------------------------------------------------------------------
# Disallowed / skip / backward transitions raise InvalidStateTransitionError.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("from_step", "to_step"),
    [
        (SafariJourneyStep.INQUIRY_RECEIVED, SafariJourneyStep.PROPOSAL_SENT),  # skip
        (SafariJourneyStep.INQUIRY_RECEIVED, SafariJourneyStep.DEPOSIT_PAID),  # skip far
        (SafariJourneyStep.PROPOSAL_SENT, SafariJourneyStep.DEPOSIT_PAID),  # non-skip rule
        (SafariJourneyStep.QUALIFYING, SafariJourneyStep.INQUIRY_RECEIVED),  # backward
        (SafariJourneyStep.DEPOSIT_PAID, SafariJourneyStep.QUALIFYING),  # backward far
        (SafariJourneyStep.POST_TRIP, SafariJourneyStep.PRE_DEPARTURE),  # backward from terminal
    ],
)
async def test_disallowed_transitions_raise(
    repo: CaseRepository,
    handler: SafariResumeHandler,
    from_step: SafariJourneyStep,
    to_step: SafariJourneyStep,
) -> None:
    case = await _seed_case_at(repo, from_step)

    with pytest.raises(InvalidStateTransitionError):
        await handler.transition(case.id, to_step, actor="ops:staff@example.com", reason="test")

    # No audit event written for a rejected transition.
    events = await repo.list_events(case.id)
    assert events == []


async def test_every_non_successor_step_is_rejected_for_every_step(
    repo: CaseRepository, handler: SafariResumeHandler
) -> None:
    """Exhaustive check mirroring `ALLOWED_TRANSITIONS`: only the documented successor is legal."""
    for from_step in _LINEAR_ORDER:
        case = await _seed_case_at(repo, from_step)
        allowed = ALLOWED_TRANSITIONS[from_step]
        illegal_targets = [step for step in SafariJourneyStep if step not in allowed]
        for to_step in illegal_targets:
            with pytest.raises(InvalidStateTransitionError):
                await handler.transition(
                    case.id, to_step, actor="ops:staff@example.com", reason="exhaustive check"
                )


async def test_transition_on_unknown_case_raises(handler: SafariResumeHandler) -> None:
    with pytest.raises(InvalidStateTransitionError, match="not found"):
        await handler.transition(
            "no-such-case", SafariJourneyStep.QUALIFYING, actor="agent", reason="test"
        )


# ---------------------------------------------------------------------------
# Gate predicate failure cases.
# ---------------------------------------------------------------------------


async def test_qualifying_gate_blocks_without_full_client_profile(
    repo: CaseRepository, handler: SafariResumeHandler
) -> None:
    case = await repo.create(
        SafariCase(user_id="user-1", client=ClientProfile(name="No Email Yet"))
    )

    with pytest.raises(InvalidStateTransitionError, match="lead not captured"):
        await handler.transition(
            case.id, SafariJourneyStep.QUALIFYING, actor="agent", reason="attempt"
        )


async def test_proposal_sent_gate_blocks_without_proposal(
    repo: CaseRepository, handler: SafariResumeHandler
) -> None:
    case = await repo.create(_make_case(current_step=SafariJourneyStep.QUALIFYING))

    with pytest.raises(InvalidStateTransitionError, match="no proposal has been rendered"):
        await handler.transition(
            case.id, SafariJourneyStep.PROPOSAL_SENT, actor="agent", reason="attempt"
        )


async def test_negotiating_gate_blocks_without_recorded_client_action(
    repo: CaseRepository, handler: SafariResumeHandler
) -> None:
    case = await _seed_case_at(repo, SafariJourneyStep.PROPOSAL_SENT)

    with pytest.raises(InvalidStateTransitionError, match="no client action recorded"):
        await handler.transition(
            case.id, SafariJourneyStep.NEGOTIATING, actor="agent", reason="attempt"
        )


async def test_deposit_paid_gate_blocks_without_payment(
    repo: CaseRepository, handler: SafariResumeHandler
) -> None:
    case = await _seed_case_at(repo, SafariJourneyStep.NEGOTIATING)

    with pytest.raises(InvalidStateTransitionError, match="no verified payment"):
        await handler.transition(
            case.id, SafariJourneyStep.DEPOSIT_PAID, actor="agent", reason="attempt"
        )


_NO_PREFS_REASON = "no trip preferences set — cannot determine trip end"
_NO_DATE_REASON = "no travel date set — cannot determine trip end"
_OPS_NO_DATE_REASON = "ops manual override (no travel date set)"
_TRIP_ENDED_REASON = "trip has ended (travel_date + duration in the past)"
_OPS_OVERRIDE_REASON = "ops manual override before trip end"
# travel_date=today, duration_days=7 -> trip_end = today + 7 days (still future).
_IN_PROGRESS_REASON = (
    f"trip still in progress (ends {(date.today() + timedelta(days=7)).isoformat()})"
    " — ops can override"
)


@pytest.mark.parametrize(
    ("preferences", "actor", "expected_ok", "expected_reason"),
    [
        # No preferences at all — the gate cannot determine the trip end for
        # any actor (not even an ops override).
        (None, "client", False, _NO_PREFS_REASON),
        (None, "ops:staff@example.com", False, _NO_PREFS_REASON),
        (None, None, False, _NO_PREFS_REASON),
        # Preferences present but no travel_date — blocked for non-ops actors;
        # an ops actor may force POST_TRIP anyway (e.g. backfilling an
        # already-completed case that never had a travel_date recorded).
        (TripPreferences(duration_days=7), "client", False, _NO_DATE_REASON),
        (
            TripPreferences(duration_days=7),
            "ops:staff@example.com",
            True,
            _OPS_NO_DATE_REASON,
        ),
        # Trip has ended (travel_date + duration in the past) — gate opens for everyone.
        (
            TripPreferences(travel_date=date.today() - timedelta(days=10), duration_days=7),
            "client",
            True,
            _TRIP_ENDED_REASON,
        ),
        (
            TripPreferences(travel_date=date.today() - timedelta(days=10), duration_days=7),
            "ops:staff@example.com",
            True,
            _TRIP_ENDED_REASON,
        ),
        (
            TripPreferences(travel_date=date.today() - timedelta(days=10), duration_days=7),
            "system",
            True,
            _TRIP_ENDED_REASON,
        ),
        # Trip still in progress — only an ops override opens the gate.
        (
            TripPreferences(travel_date=date.today(), duration_days=7),
            "client",
            False,
            _IN_PROGRESS_REASON,
        ),
        (
            TripPreferences(travel_date=date.today(), duration_days=7),
            "ops:staff@example.com",
            True,
            _OPS_OVERRIDE_REASON,
        ),
        (
            TripPreferences(travel_date=date.today(), duration_days=7),
            "system",
            False,
            _IN_PROGRESS_REASON,
        ),
    ],
)
def test_post_trip_gate_is_actor_aware(
    handler: SafariResumeHandler,
    preferences: TripPreferences | None,
    actor: str | None,
    expected_ok: bool,
    expected_reason: str,
) -> None:
    """POST_TRIP gate matrix (Phase C): trip ended / in-progress / no-date / no-prefs × actors."""
    case = _make_case(preferences=preferences)
    ok, reason = handler.gate_ok(case, SafariJourneyStep.POST_TRIP, actor=actor)
    assert ok is expected_ok
    assert reason == expected_reason


@pytest.mark.parametrize(
    ("travel_date", "actor", "expected_ok", "expected_reason"),
    [
        # travel date reached (today) — the gate opens for everyone, ops included.
        (date.today(), "client", True, "travel date reached"),
        (date.today(), "ops:staff@example.com", True, "travel date reached"),
        (date.today(), "system", True, "travel date reached"),
        # travel date not set — only an ops override opens the gate.
        (None, "client", False, "travel date not reached (or not set) — ops can override"),
        (None, "ops:staff@example.com", True, "ops manual override before travel date"),
        (None, "system", False, "travel date not reached (or not set) — ops can override"),
        # travel date in the future — only an ops override opens the gate.
        (
            date.today() + timedelta(days=7),
            "client",
            False,
            "travel date not reached (or not set) — ops can override",
        ),
        (
            date.today() + timedelta(days=7),
            "ops:staff@example.com",
            True,
            "ops manual override before travel date",
        ),
        (
            date.today() + timedelta(days=7),
            "system",
            False,
            "travel date not reached (or not set) — ops can override",
        ),
    ],
)
def test_in_trip_gate_is_actor_aware(
    handler: SafariResumeHandler,
    travel_date: date | None,
    actor: str | None,
    expected_ok: bool,
    expected_reason: str,
) -> None:
    """IN_TRIP gate matrix: date reached / not-set / future × client / ops / system actors."""
    case = _make_case(preferences=TripPreferences(travel_date=travel_date))
    ok, reason = handler.gate_ok(case, SafariJourneyStep.IN_TRIP, actor=actor)
    assert ok is expected_ok
    assert reason == expected_reason


# ---------------------------------------------------------------------------
# Webhook idempotency.
# ---------------------------------------------------------------------------


async def test_payment_confirmed_callback_is_idempotent(
    repo: CaseRepository, handler: SafariResumeHandler
) -> None:
    case = await _seed_case_at(repo, SafariJourneyStep.NEGOTIATING)

    await handler.payment_confirmed_callback(
        case.id, checkout_session_id="cs_1", amount=100000, currency="usd", event_id="evt_dup"
    )
    # Duplicate delivery of the exact same Stripe event.
    await handler.payment_confirmed_callback(
        case.id, checkout_session_id="cs_1", amount=100000, currency="usd", event_id="evt_dup"
    )

    fetched = await repo.get(case.id)
    assert fetched is not None
    assert fetched.current_step == SafariJourneyStep.PRE_DEPARTURE

    events = await repo.list_events(case.id)
    kinds = [e.kind for e in events]
    # Exactly one payment_confirmed + two state_transitions (DEPOSIT_PAID then
    # auto-advanced to PRE_DEPARTURE), not duplicated by the second delivery.
    assert kinds.count("payment_confirmed") == 1
    assert kinds.count("state_transition") == 2


async def test_client_action_callback_is_idempotent(
    repo: CaseRepository, handler: SafariResumeHandler
) -> None:
    case = await _seed_case_at(repo, SafariJourneyStep.PROPOSAL_SENT)

    await handler.client_action_callback(
        case.id, "proposal_accepted", event_id="evt_action_dup", detail={}
    )
    await handler.client_action_callback(
        case.id, "proposal_accepted", event_id="evt_action_dup", detail={}
    )

    fetched = await repo.get(case.id)
    assert fetched is not None
    assert fetched.current_step == SafariJourneyStep.NEGOTIATING

    events = await repo.list_events(case.id)
    kinds = [e.kind for e in events]
    assert kinds.count("client_action") == 1
    assert kinds.count("state_transition") == 1


async def test_escalation_resolved_callback_is_idempotent(
    repo: CaseRepository, handler: SafariResumeHandler
) -> None:
    escalation = EscalationRecord(reason="discount request", created_by="planning_agent")
    case = await repo.create(
        _make_case(
            current_step=SafariJourneyStep.NEGOTIATING,
            proposals=[_proposal()],
            escalations=[escalation],
        )
    )

    await handler.escalation_resolved_callback(
        case.id,
        escalation.id,
        resolved_by="jane@ops.example.com",
        resolution="approved 12% discount",
        approved_discount_pct=12,
    )
    await handler.escalation_resolved_callback(
        case.id,
        escalation.id,
        resolved_by="jane@ops.example.com",
        resolution="approved 12% discount",
    )

    fetched = await repo.get(case.id)
    assert fetched is not None
    assert fetched.escalations[0].status == "resolved"
    assert fetched.escalations[0].thread_blocked is False
    assert fetched.escalations[0].approved_discount_pct == 12

    events = await repo.list_events(case.id)
    assert [e.kind for e in events].count("escalation_resolved") == 1


async def test_failed_webhook_delivery_is_retryable(
    repo: CaseRepository, handler: SafariResumeHandler
) -> None:
    """Mark-then-act rollback: a genuinely-failed delivery must not be
    misclassified as a duplicate on retry (the dedupe row is unmarked)."""
    # First delivery fails: the case does not exist yet.
    with pytest.raises(ValueError, match="not found"):
        await handler.payment_confirmed_callback(
            "missing-case", checkout_session_id="cs_1", amount=1, currency="usd", event_id="evt_r"
        )

    # Retry of the SAME event id after the failure cause is fixed must succeed.
    case = await _seed_case_at(repo, SafariJourneyStep.NEGOTIATING)
    await handler.payment_confirmed_callback(
        case.id, checkout_session_id="cs_1", amount=100000, currency="usd", event_id="evt_r"
    )

    fetched = await repo.get(case.id)
    assert fetched is not None
    # Auto-advance chains straight through to PRE_DEPARTURE (Task 2).
    assert fetched.current_step == SafariJourneyStep.PRE_DEPARTURE


async def test_failed_client_action_delivery_is_retryable(
    repo: CaseRepository, handler: SafariResumeHandler
) -> None:
    with pytest.raises(ValueError, match="not found"):
        await handler.client_action_callback(
            "missing-case", "proposal_accepted", event_id="evt_ca_r", detail={}
        )

    case = await _seed_case_at(repo, SafariJourneyStep.PROPOSAL_SENT)
    await handler.client_action_callback(
        case.id, "proposal_accepted", event_id="evt_ca_r", detail={}
    )

    fetched = await repo.get(case.id)
    assert fetched is not None
    assert fetched.current_step == SafariJourneyStep.NEGOTIATING


# ---------------------------------------------------------------------------
# client_action_callback: only proposal_accepted / revision_requested trigger
# PROPOSAL_SENT -> NEGOTIATING; proposal_viewed does not.
# ---------------------------------------------------------------------------


async def test_proposal_viewed_records_event_but_does_not_transition(
    repo: CaseRepository, handler: SafariResumeHandler
) -> None:
    case = await _seed_case_at(repo, SafariJourneyStep.PROPOSAL_SENT)

    await handler.client_action_callback(
        case.id, "proposal_viewed", event_id="evt_view_1", detail={}
    )

    fetched = await repo.get(case.id)
    assert fetched is not None
    assert fetched.current_step == SafariJourneyStep.PROPOSAL_SENT

    events = await repo.list_events(case.id)
    assert [e.kind for e in events] == ["client_action"]
    assert events[0].payload["action"] == "proposal_viewed"


async def test_proposal_accepted_transitions_to_negotiating(
    repo: CaseRepository, handler: SafariResumeHandler
) -> None:
    case = await _seed_case_at(repo, SafariJourneyStep.PROPOSAL_SENT)

    await handler.client_action_callback(
        case.id, "proposal_accepted", event_id="evt_accept_1", detail={"note": "looks great"}
    )

    fetched = await repo.get(case.id)
    assert fetched is not None
    assert fetched.current_step == SafariJourneyStep.NEGOTIATING

    events = await repo.list_events(case.id)
    assert [e.kind for e in events] == ["client_action", "state_transition"]


async def test_revision_requested_transitions_to_negotiating(
    repo: CaseRepository, handler: SafariResumeHandler
) -> None:
    case = await _seed_case_at(repo, SafariJourneyStep.PROPOSAL_SENT)

    await handler.client_action_callback(
        case.id,
        "revision_requested",
        event_id="evt_revise_1",
        detail={"note": "please add Zanzibar"},
    )

    fetched = await repo.get(case.id)
    assert fetched is not None
    assert fetched.current_step == SafariJourneyStep.NEGOTIATING


async def test_client_action_on_wrong_step_records_event_without_transition(
    repo: CaseRepository, handler: SafariResumeHandler
) -> None:
    """`proposal_accepted` only transitions from PROPOSAL_SENT; elsewhere it's audit-only."""
    case = await repo.create(_make_case(current_step=SafariJourneyStep.QUALIFYING))

    await handler.client_action_callback(
        case.id, "proposal_accepted", event_id="evt_wrong_step", detail={}
    )

    fetched = await repo.get(case.id)
    assert fetched is not None
    assert fetched.current_step == SafariJourneyStep.QUALIFYING

    events = await repo.list_events(case.id)
    assert [e.kind for e in events] == ["client_action"]


# ---------------------------------------------------------------------------
# Escalation resolve unblocks the thread (and can optionally override-transition).
# ---------------------------------------------------------------------------


async def test_escalation_resolve_unblocks_thread(
    repo: CaseRepository, handler: SafariResumeHandler
) -> None:
    escalation = EscalationRecord(reason="custom itinerary request", created_by="planning_agent")
    case = await repo.create(
        _make_case(
            current_step=SafariJourneyStep.NEGOTIATING,
            proposals=[_proposal()],
            escalations=[escalation],
        )
    )
    assert case.escalations[0].thread_blocked is True

    await handler.escalation_resolved_callback(
        case.id,
        escalation.id,
        resolved_by="jane@ops.example.com",
        resolution="approved custom extension",
    )

    fetched = await repo.get(case.id)
    assert fetched is not None
    assert fetched.escalations[0].status == "resolved"
    assert fetched.escalations[0].thread_blocked is False
    assert fetched.escalations[0].resolved_by == "jane@ops.example.com"
    # No override_step supplied -> current_step is untouched.
    assert fetched.current_step == SafariJourneyStep.NEGOTIATING

    events = await repo.list_events(case.id)
    assert [e.kind for e in events] == ["escalation_resolved"]
    assert events[0].actor == "ops"


async def test_escalation_resolve_with_override_step_transitions_case(
    repo: CaseRepository, handler: SafariResumeHandler
) -> None:
    """Escalation override to PRE_DEPARTURE succeeds once a verified payment is on file."""
    escalation = EscalationRecord(reason="discount request", created_by="planning_agent")
    case = await _seed_case_at(repo, SafariJourneyStep.DEPOSIT_PAID)
    case = case.model_copy(update={"escalations": [escalation]})
    await repo.save(case)

    await handler.escalation_resolved_callback(
        case.id,
        escalation.id,
        resolved_by="jane@ops.example.com",
        resolution="approved",
        override_step=SafariJourneyStep.PRE_DEPARTURE,
    )

    fetched = await repo.get(case.id)
    assert fetched is not None
    assert fetched.current_step == SafariJourneyStep.PRE_DEPARTURE
    assert fetched.escalations[0].status == "resolved"


async def test_escalation_resolve_unknown_escalation_id_raises(
    repo: CaseRepository, handler: SafariResumeHandler
) -> None:
    case = await repo.create(_make_case(current_step=SafariJourneyStep.NEGOTIATING))

    with pytest.raises(ValueError, match="not found"):
        await handler.escalation_resolved_callback(
            case.id, "no-such-escalation", resolved_by="jane@ops.example.com", resolution="n/a"
        )


# ---------------------------------------------------------------------------
# gate_ok is a pure function (no DB access) and matches transition()'s outcomes.
# ---------------------------------------------------------------------------


def test_gate_ok_is_pure_and_matches_transition_semantics(handler: SafariResumeHandler) -> None:
    bare_case = _make_case()
    ok, _ = handler.gate_ok(bare_case, SafariJourneyStep.QUALIFYING)
    assert ok is True

    no_email_case = SafariCase(user_id="u", client=ClientProfile(name="No Email"))
    ok, _ = handler.gate_ok(no_email_case, SafariJourneyStep.QUALIFYING)
    assert ok is False

    ok, _ = handler.gate_ok(bare_case, SafariJourneyStep.PROPOSAL_SENT)
    assert ok is False

    proposal_case = bare_case.model_copy(update={"proposals": [_proposal()]})
    ok, _ = handler.gate_ok(proposal_case, SafariJourneyStep.PROPOSAL_SENT)
    assert ok is True

    ok, _ = handler.gate_ok(bare_case, SafariJourneyStep.DEPOSIT_PAID)
    assert ok is False

    paid_case = bare_case.model_copy(update={"payment": _payment()})
    ok, _ = handler.gate_ok(paid_case, SafariJourneyStep.DEPOSIT_PAID)
    assert ok is True

    ok, _ = handler.gate_ok(bare_case, SafariJourneyStep.PRE_DEPARTURE)
    assert ok is False

    ok, _ = handler.gate_ok(paid_case, SafariJourneyStep.PRE_DEPARTURE)
    assert ok is True

    # A bare case (no travel_date, default actor=None) is blocked from IN_TRIP
    # with the actor-aware "not reached" reason; POST_TRIP is blocked because a
    # bare case has no trip preferences to derive a trip end from (Phase C).
    ok, reason = handler.gate_ok(bare_case, SafariJourneyStep.IN_TRIP)
    assert ok is False
    assert reason == "travel date not reached (or not set) — ops can override"

    ok, reason = handler.gate_ok(bare_case, SafariJourneyStep.POST_TRIP)
    assert ok is False
    assert reason == "no trip preferences set — cannot determine trip end"


# ---------------------------------------------------------------------------
# IN_TRIP transition: actor-aware gate + trip_started on-enter hook.
# ---------------------------------------------------------------------------


async def _seed_pre_departure_with_travel_date(
    repo: CaseRepository, travel_date: date | None
) -> SafariCase:
    """A case sitting at PRE_DEPARTURE with `preferences.travel_date` set."""
    case = await _seed_case_at(repo, SafariJourneyStep.PRE_DEPARTURE)
    case = case.model_copy(update={"preferences": TripPreferences(travel_date=travel_date)})
    await repo.save(case)
    return case


async def test_pre_departure_to_in_trip_succeeds_when_travel_date_reached(
    repo: CaseRepository, handler: SafariResumeHandler
) -> None:
    """PRE_DEPARTURE -> IN_TRIP passes for a client once the travel date is reached."""
    case = await _seed_pre_departure_with_travel_date(repo, date.today())

    updated = await handler.transition(
        case.id,
        SafariJourneyStep.IN_TRIP,
        actor="client",
        reason="travel date reached — trip started by client",
    )

    assert updated.current_step == SafariJourneyStep.IN_TRIP

    events = await repo.list_events(case.id)
    # state_transition first, then exactly one trip_started on-enter event.
    assert [e.kind for e in events] == ["state_transition", "trip_started"]
    trip_started = next(e for e in events if e.kind == "trip_started")
    assert trip_started.actor == "client"
    assert trip_started.detail == "trip started"
    assert trip_started.payload["travel_date"] == date.today().isoformat()
    assert trip_started.payload["actor"] == "client"


async def test_in_trip_entry_appends_trip_started_exactly_once(
    repo: CaseRepository, handler: SafariResumeHandler
) -> None:
    """The on-enter hook writes a single trip_started event (no duplicate)."""
    case = await _seed_pre_departure_with_travel_date(repo, date.today())

    await handler.transition(
        case.id, SafariJourneyStep.IN_TRIP, actor="client", reason="trip started"
    )

    events = await repo.list_events(case.id)
    assert [e.kind for e in events].count("trip_started") == 1


async def test_pre_departure_to_in_trip_via_ops_override_before_travel_date(
    repo: CaseRepository, handler: SafariResumeHandler
) -> None:
    """An ops actor can start the trip before the travel date (manual override)."""
    case = await _seed_pre_departure_with_travel_date(
        repo, date.today() + timedelta(days=14)
    )

    updated = await handler.transition(
        case.id,
        SafariJourneyStep.IN_TRIP,
        actor="ops:staff@example.com",
        reason="ops manual override before travel date",
    )

    assert updated.current_step == SafariJourneyStep.IN_TRIP
    trip_started = next(
        e for e in await repo.list_events(case.id) if e.kind == "trip_started"
    )
    assert trip_started.actor == "ops"
    assert trip_started.payload["actor"] == "ops:staff@example.com"


async def test_pre_departure_to_in_trip_blocked_for_client_before_travel_date(
    repo: CaseRepository, handler: SafariResumeHandler
) -> None:
    """A client cannot start the trip before the travel date; the gate rejects
    and writes no state change or audit event."""
    case = await _seed_pre_departure_with_travel_date(
        repo, date.today() + timedelta(days=14)
    )

    with pytest.raises(InvalidStateTransitionError, match="travel date not reached"):
        await handler.transition(
            case.id, SafariJourneyStep.IN_TRIP, actor="client", reason="attempt"
        )

    fetched = await repo.get(case.id)
    assert fetched is not None
    assert fetched.current_step == SafariJourneyStep.PRE_DEPARTURE
    # Gate rejected before persisting — no audit events at all.
    assert await repo.list_events(case.id) == []


async def _seed_in_trip_with_preferences(
    repo: CaseRepository, *, travel_date: date | None, duration_days: int = 7
) -> SafariCase:
    """A case at IN_TRIP with trip preferences (so POST_TRIP's gate can be evaluated)."""
    case = await _seed_case_at(repo, SafariJourneyStep.IN_TRIP)
    case = case.model_copy(
        update={
            "preferences": TripPreferences(
                travel_date=travel_date, duration_days=duration_days
            )
        }
    )
    await repo.save(case)
    return case


async def test_in_trip_to_post_trip_succeeds_when_trip_ended(
    repo: CaseRepository, handler: SafariResumeHandler
) -> None:
    """IN_TRIP -> POST_TRIP passes for a client once travel_date + duration is in the past."""
    case = await _seed_in_trip_with_preferences(repo, travel_date=date.today() - timedelta(days=10))

    updated = await handler.transition(
        case.id,
        SafariJourneyStep.POST_TRIP,
        actor="client",
        reason="trip ended — travel_date + duration in the past",
    )

    assert updated.current_step == SafariJourneyStep.POST_TRIP

    events = await repo.list_events(case.id)
    # state_transition first, then exactly one trip_ended on-enter event.
    assert [e.kind for e in events] == ["state_transition", "trip_ended"]
    trip_ended = next(e for e in events if e.kind == "trip_ended")
    assert trip_ended.actor == "client"
    assert trip_ended.detail == "trip ended — entered POST_TRIP"
    assert trip_ended.payload["actor"] == "client"
    assert trip_ended.payload["trip_ended_at"] is not None

    # Phase C fields seeded on the case.
    fetched = await repo.get(case.id)
    assert fetched is not None
    assert fetched.trip_ended_at is not None
    assert fetched.memoir_version == 1

    # First campfire prompt scheduled (schedule_kind="2h", undelivered).
    prompts = await repo.get_campfire_prompts(case.id)
    assert len(prompts) == 1
    assert prompts[0]["schedule_kind"] == "2h"
    assert prompts[0]["delivered_at"] is None


async def test_post_trip_entry_appends_trip_ended_exactly_once(
    repo: CaseRepository, handler: SafariResumeHandler
) -> None:
    """The on-enter hook writes a single trip_ended event (no duplicate)."""
    case = await _seed_in_trip_with_preferences(repo, travel_date=date.today() - timedelta(days=10))

    await handler.transition(
        case.id, SafariJourneyStep.POST_TRIP, actor="client", reason="trip ended"
    )

    events = await repo.list_events(case.id)
    assert [e.kind for e in events].count("trip_ended") == 1


async def test_in_trip_to_post_trip_via_ops_override_before_trip_end(
    repo: CaseRepository, handler: SafariResumeHandler
) -> None:
    """An ops actor can end the trip before travel_date + duration (manual override)."""
    case = await _seed_in_trip_with_preferences(
        repo, travel_date=date.today(), duration_days=7
    )

    updated = await handler.transition(
        case.id,
        SafariJourneyStep.POST_TRIP,
        actor="ops:staff@example.com",
        reason="ops manual override before trip end",
    )

    assert updated.current_step == SafariJourneyStep.POST_TRIP
    trip_ended = next(
        e for e in await repo.list_events(case.id) if e.kind == "trip_ended"
    )
    assert trip_ended.actor == "ops"
    assert trip_ended.payload["actor"] == "ops:staff@example.com"


async def test_in_trip_to_post_trip_blocked_for_client_while_in_progress(
    repo: CaseRepository, handler: SafariResumeHandler
) -> None:
    """A client cannot end the trip while it is still in progress; the gate rejects."""
    case = await _seed_in_trip_with_preferences(repo, travel_date=date.today(), duration_days=7)

    with pytest.raises(InvalidStateTransitionError, match="trip still in progress"):
        await handler.transition(
            case.id, SafariJourneyStep.POST_TRIP, actor="client", reason="attempt"
        )

    fetched = await repo.get(case.id)
    assert fetched is not None
    assert fetched.current_step == SafariJourneyStep.IN_TRIP
    # Gate rejected before persisting — no audit events or campfire prompts.
    assert await repo.list_events(case.id) == []
    assert await repo.get_campfire_prompts(case.id) == []


async def test_in_trip_to_post_trip_blocked_without_preferences(
    repo: CaseRepository, handler: SafariResumeHandler
) -> None:
    """Without trip preferences the gate cannot derive a trip end — even ops is blocked."""
    case = await _seed_case_at(repo, SafariJourneyStep.IN_TRIP)

    with pytest.raises(
        InvalidStateTransitionError, match="no trip preferences set — cannot determine trip end"
    ):
        await handler.transition(
            case.id,
            SafariJourneyStep.POST_TRIP,
            actor="ops:staff@example.com",
            reason="attempt to end trip",
        )

    fetched = await repo.get(case.id)
    assert fetched is not None
    assert fetched.current_step == SafariJourneyStep.IN_TRIP
    assert await repo.list_events(case.id) == []
