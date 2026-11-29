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
"""Persona split (Hype-Man vs Storyteller) — Phase A follow-up.

The persona is a pure function of the authoritative journey step, injected
into the coordinator instruction as `{persona_style}` session state. These
tests pin the step→persona mapping and the tone/guardrail invariants of the
templates themselves.
"""

from __future__ import annotations

import pytest

from app.safari_coordinator.personas import (
    PERSONA_HYPE_MAN,
    PERSONA_STORYTELLER,
    persona_for_step,
)
from app.state_schema import SafariJourneyStep

HYPE_MAN_STEPS = [
    SafariJourneyStep.INQUIRY_RECEIVED,
    SafariJourneyStep.QUALIFYING,
    SafariJourneyStep.PROPOSAL_SENT,
    SafariJourneyStep.NEGOTIATING,
    SafariJourneyStep.DEPOSIT_PAID,
]
STORYTELLER_STEPS = [
    SafariJourneyStep.PRE_DEPARTURE,
    SafariJourneyStep.IN_TRIP,
    SafariJourneyStep.POST_TRIP,
]


@pytest.mark.parametrize("step", HYPE_MAN_STEPS)
def test_selling_half_gets_hype_man(step: SafariJourneyStep) -> None:
    assert persona_for_step(step) == PERSONA_HYPE_MAN


@pytest.mark.parametrize("step", STORYTELLER_STEPS)
def test_booked_half_gets_storyteller(step: SafariJourneyStep) -> None:
    assert persona_for_step(step) == PERSONA_STORYTELLER


def test_every_step_maps_to_exactly_one_persona() -> None:
    """No step may fall through the mapping (guards future step additions)."""
    for step in SafariJourneyStep:
        assert persona_for_step(step) in (PERSONA_HYPE_MAN, PERSONA_STORYTELLER)


def test_accepts_string_step_values() -> None:
    """Session state may carry the enum's string value rather than the enum."""
    assert persona_for_step("PRE_DEPARTURE") == PERSONA_STORYTELLER
    assert persona_for_step("NEGOTIATING") == PERSONA_HYPE_MAN


def test_unknown_step_falls_back_to_hype_man() -> None:
    """Matches the fresh-session default of INQUIRY_RECEIVED."""
    assert persona_for_step("NOT_A_REAL_STEP") == PERSONA_HYPE_MAN


def test_personas_are_distinct_and_labeled() -> None:
    assert PERSONA_HYPE_MAN != PERSONA_STORYTELLER
    assert "HYPE-MAN" in PERSONA_HYPE_MAN
    assert "STORYTELLER" in PERSONA_STORYTELLER


def test_personas_do_not_weaken_guardrails() -> None:
    """Tone templates must reinforce (never contradict) the fact guardrails:
    both explicitly bind claims to tool/catalogue/case data.
    """
    for persona in (PERSONA_HYPE_MAN, PERSONA_STORYTELLER):
        lowered = persona.lower()
        assert "invent" in lowered or "tools actually returned" in lowered


async def test_initialize_safari_state_flips_persona_with_step() -> None:
    """A mid-session transition (e.g. payment webhook → PRE_DEPARTURE) must
    flip the persona on the next turn, since the callback recomputes it from
    the current step every time.
    """
    from app.safari_coordinator.agent import initialize_safari_state

    class _FakeCallbackContext:
        def __init__(self, state: dict) -> None:
            self.state = state

    state: dict = {"current_step": SafariJourneyStep.NEGOTIATING}
    await initialize_safari_state(_FakeCallbackContext(state))
    assert state["persona_style"] == PERSONA_HYPE_MAN

    state["current_step"] = SafariJourneyStep.PRE_DEPARTURE
    await initialize_safari_state(_FakeCallbackContext(state))
    assert state["persona_style"] == PERSONA_STORYTELLER
