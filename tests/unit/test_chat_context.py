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
"""Unit tests for `app/chat_service.py::ChatContext` / `format_chat_context` (Task 4).

Pure functions/models, no DB/HTTP — exercised directly against hand-built
`ChatContext` and `SafariCase` instances.
"""

from __future__ import annotations

import pytest

from app.chat_service import VALID_CONTEXT_VIEWS, ChatContext, format_chat_context
from app.state_schema import ClientProfile, SafariCase, SafariJourneyStep


def _make_case(**overrides) -> SafariCase:
    defaults = dict(
        user_id="user-1",
        client=ClientProfile(name="Jane Client", email="jane@example.com"),
    )
    defaults.update(overrides)
    return SafariCase(**defaults)


def test_all_valid_views_are_accepted_as_is() -> None:
    for view in VALID_CONTEXT_VIEWS:
        assert ChatContext(view=view).view == view


def test_unknown_view_is_dropped_to_none() -> None:
    context = ChatContext(view="not-a-real-view")
    assert context.view is None


def test_proposal_version_must_be_positive_int() -> None:
    with pytest.raises(Exception):
        ChatContext(proposal_version=0)
    with pytest.raises(Exception):
        ChatContext(proposal_version=-1)


def test_format_chat_context_none_returns_empty_string() -> None:
    case = _make_case(current_step=SafariJourneyStep.NEGOTIATING)
    assert format_chat_context(None, case) == ""


def test_format_chat_context_empty_context_returns_empty_string() -> None:
    """A `ChatContext` with no usable parts (both fields None) yields no preamble."""
    case = _make_case(current_step=SafariJourneyStep.NEGOTIATING)
    assert format_chat_context(ChatContext(), case) == ""


def test_format_chat_context_unknown_view_with_no_other_parts_is_empty() -> None:
    case = _make_case(current_step=SafariJourneyStep.NEGOTIATING)
    context = ChatContext(view="scraped-from-dom")
    assert format_chat_context(context, case) == ""


def test_format_chat_context_whitelisted_view_included() -> None:
    case = _make_case(current_step=SafariJourneyStep.NEGOTIATING)
    context = ChatContext(view="payment")
    preamble = format_chat_context(context, case)
    assert preamble == "[Portal context — view: payment; server step: NEGOTIATING]"


def test_format_chat_context_proposal_version_included() -> None:
    case = _make_case(current_step=SafariJourneyStep.NEGOTIATING)
    context = ChatContext(proposal_version=2)
    preamble = format_chat_context(context, case)
    assert preamble == (
        "[Portal context — viewing proposal v2; server step: NEGOTIATING]"
    )


def test_format_chat_context_both_parts_present() -> None:
    case = _make_case(current_step=SafariJourneyStep.NEGOTIATING)
    context = ChatContext(view="payment", proposal_version=2)
    preamble = format_chat_context(context, case)
    assert preamble == (
        "[Portal context — view: payment; viewing proposal v2; server step: NEGOTIATING]"
    )


def test_format_chat_context_server_step_always_from_case() -> None:
    """The server step is authoritative — always `case.current_step`, never client-supplied."""
    for step in (
        SafariJourneyStep.INQUIRY_RECEIVED,
        SafariJourneyStep.PROPOSAL_SENT,
        SafariJourneyStep.DEPOSIT_PAID,
        SafariJourneyStep.PRE_DEPARTURE,
    ):
        case = _make_case(current_step=step)
        preamble = format_chat_context(ChatContext(view="journey"), case)
        assert f"server step: {step.value}" in preamble


def test_format_chat_context_unknown_view_dropped_but_proposal_version_kept() -> None:
    case = _make_case(current_step=SafariJourneyStep.NEGOTIATING)
    context = ChatContext(view="not-a-real-view", proposal_version=3)
    preamble = format_chat_context(context, case)
    assert "view:" not in preamble
    assert "viewing proposal v3" in preamble


def test_format_chat_context_is_hard_capped_at_200_chars() -> None:
    """A long-but-valid construction (max proposal_version digits + longest whitelisted
    view + longest step name) still fits comfortably, so exercise the cap directly against
    the formatter rather than relying on hitting it "naturally"."""
    case = _make_case(current_step=SafariJourneyStep.NEGOTIATING)
    context = ChatContext(view="pre_departure", proposal_version=999999999)
    preamble = format_chat_context(context, case)
    assert len(preamble) <= 200


def test_format_chat_context_cap_enforced_via_monkeypatched_step(monkeypatch) -> None:
    """Force a pathologically long server-step value through the case to prove the
    200-char hard cap is actually enforced by `format_chat_context`, not just incidentally
    satisfied by the real (short) enum values."""
    case = _make_case(current_step=SafariJourneyStep.NEGOTIATING)
    long_step_value = "X" * 300

    class _FakeStep:
        value = long_step_value

    monkeypatch.setattr(case, "current_step", _FakeStep(), raising=False)
    preamble = format_chat_context(ChatContext(view="journey"), case)
    assert len(preamble) == 200
