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
"""Transition-table integrity tests for `app/state_schema.py`.

These do not exercise `SafariResumeHandler` (Task 2) — just the raw data
in `SafariJourneyStep` / `MVP_ACTIVE_STEPS` / `ALLOWED_TRANSITIONS` that the
resume handler will consult.
"""

from app.state_schema import (
    ALLOWED_TRANSITIONS,
    MVP_ACTIVE_STEPS,
    PHASE_A_ACTIVE_STEPS,
    PHASE_B_ACTIVE_STEPS,
    SafariJourneyStep,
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


def test_enum_has_exactly_eight_values() -> None:
    assert len(list(SafariJourneyStep)) == 8
    assert [step for step in SafariJourneyStep] == _LINEAR_ORDER


def test_mvp_active_steps_is_first_five() -> None:
    assert MVP_ACTIVE_STEPS == frozenset(_LINEAR_ORDER[:5])
    assert SafariJourneyStep.PRE_DEPARTURE not in MVP_ACTIVE_STEPS
    assert SafariJourneyStep.IN_TRIP not in MVP_ACTIVE_STEPS
    assert SafariJourneyStep.POST_TRIP not in MVP_ACTIVE_STEPS


def test_phase_a_active_steps_is_first_six() -> None:
    assert PHASE_A_ACTIVE_STEPS == frozenset(_LINEAR_ORDER[:6])
    assert SafariJourneyStep.PRE_DEPARTURE in PHASE_A_ACTIVE_STEPS
    assert SafariJourneyStep.IN_TRIP not in PHASE_A_ACTIVE_STEPS
    assert SafariJourneyStep.POST_TRIP not in PHASE_A_ACTIVE_STEPS


def test_phase_b_active_steps_is_first_seven() -> None:
    assert isinstance(PHASE_B_ACTIVE_STEPS, frozenset)
    assert PHASE_B_ACTIVE_STEPS == frozenset(_LINEAR_ORDER[:7])
    assert len(PHASE_B_ACTIVE_STEPS) == 7
    assert SafariJourneyStep.IN_TRIP in PHASE_B_ACTIVE_STEPS
    assert SafariJourneyStep.POST_TRIP not in PHASE_B_ACTIVE_STEPS


def test_every_step_has_a_table_entry() -> None:
    assert set(ALLOWED_TRANSITIONS.keys()) == set(SafariJourneyStep)


def test_transitions_are_strictly_linear_never_skip() -> None:
    """Every step's allowed successors are exactly {next-in-line}, except the terminal step."""
    for index, step in enumerate(_LINEAR_ORDER):
        expected_successors: set[SafariJourneyStep] = set()
        if index + 1 < len(_LINEAR_ORDER):
            expected_successors = {_LINEAR_ORDER[index + 1]}
        assert ALLOWED_TRANSITIONS[step] == expected_successors, (
            f"{step} allows {ALLOWED_TRANSITIONS[step]}, expected {expected_successors}"
        )


def test_no_step_allows_skipping_ahead() -> None:
    for index, step in enumerate(_LINEAR_ORDER):
        for skip_ahead in _LINEAR_ORDER[index + 2 :]:
            assert skip_ahead not in ALLOWED_TRANSITIONS[step], (
                f"{step} must not be able to skip directly to {skip_ahead}"
            )


def test_no_step_allows_going_backward() -> None:
    for index, step in enumerate(_LINEAR_ORDER):
        for earlier in _LINEAR_ORDER[:index]:
            assert earlier not in ALLOWED_TRANSITIONS[step], (
                f"{step} must not be able to go backward to {earlier}"
            )


def test_proposal_sent_cannot_skip_directly_to_deposit_paid() -> None:
    """Explicit regression test for the plan's documented non-obvious rule."""
    proposal_sent_transitions = ALLOWED_TRANSITIONS[SafariJourneyStep.PROPOSAL_SENT]
    assert SafariJourneyStep.DEPOSIT_PAID not in proposal_sent_transitions
    assert proposal_sent_transitions == {SafariJourneyStep.NEGOTIATING}


def test_terminal_step_has_no_successors() -> None:
    assert ALLOWED_TRANSITIONS[SafariJourneyStep.POST_TRIP] == set()
