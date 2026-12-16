"""Guard prompt instructions against nonexistent UI labels and PRE_DEPARTURE routing leaks."""

from __future__ import annotations

import re

from app.safari_coordinator.prompt import COORDINATOR_INSTR
from app.sub_agents.in_trip.prompt import IN_TRIP_INSTR
from app.sub_agents.pre_departure.prompt import PRE_DEPARTURE_INSTR

OBSOLETE_HALLUCINATED_LABELS = (
    "Start 3D Journey & Tracker Sharing",
    "toggle Live Tracker Sharing",
    "Log Wildlife Sighting",
)

EMOJI_PATTERN = re.compile(
    "["
    "\U0001F300-\U0001F5FF"
    "\U0001F600-\U0001F64F"
    "\U0001F680-\U0001F6FF"
    "\U0001F900-\U0001F9FF"
    "\U0001FA70-\U0001FAFF"
    "]+",
    flags=re.UNICODE,
)


def test_prompts_stay_on_real_rendered_ui_labels() -> None:
    # Coordinator enforces PRE_DEPARTURE isolation and directs clients to "Start my trip".
    assert "NEVER transfer a `PRE_DEPARTURE` case to `in_trip_agent`" in COORDINATOR_INSTR
    assert "Start my trip" in COORDINATOR_INSTR

    # Pre-departure describes real buttons and treats live companion buttons as post-start only.
    assert "Start my trip" in PRE_DEPARTURE_INSTR
    assert "Change date" in PRE_DEPARTURE_INSTR
    assert "Never reference nonexistent UI labels" in PRE_DEPARTURE_INSTR

    # In-trip cites only real LiveJourneyCompanionBar & InTripView buttons.
    for expected_label in (
        "Share 3D Trip",
        "Sharing Settings",
        "Choose Sharing Level",
        "Pin Sighting",
        "3D Map & Memoir",
        "Tracker Feed",
    ):
        assert expected_label in IN_TRIP_INSTR

    # Ban obsolete hallucinated strings from instructional directives.
    assert "toggle Live Tracker Sharing" not in COORDINATOR_INSTR
    assert "Never invent button names" in IN_TRIP_INSTR
    assert 'tap "Start 3D Journey' not in COORDINATOR_INSTR
    assert 'tap "Start 3D Journey' not in PRE_DEPARTURE_INSTR


def test_prompts_do_not_direct_users_to_obsolete_labels() -> None:
    # Ensure negative examples are only present inside explicit prohibition clauses.
    assert 'guide them to tap "Start 3D Journey' not in IN_TRIP_INSTR
    assert 'use "Log Wildlife Sighting"' not in IN_TRIP_INSTR
    assert "Never invent button names" in IN_TRIP_INSTR


def test_prompts_have_zero_unicode_emojis() -> None:
    for prompt_text in (COORDINATOR_INSTR, PRE_DEPARTURE_INSTR, IN_TRIP_INSTR):
        assert EMOJI_PATTERN.search(prompt_text) is None
