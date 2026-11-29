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
"""Tests for bounded nested destination-research retries."""

from __future__ import annotations

import logging

import pytest
from google.adk.tools.agent_tool import AgentTool

from app.tools.research_tool import RESEARCH_UNAVAILABLE_RESPONSE, ResilientResearchTool


def _tool_without_initialization() -> ResilientResearchTool:
    """The resilience behavior does not need a live child agent or ToolContext."""
    return object.__new__(ResilientResearchTool)


@pytest.mark.asyncio
async def test_research_returns_trimmed_first_response(monkeypatch) -> None:
    calls: list[dict[str, str]] = []

    async def child_run(self, *, args, tool_context):  # noqa: ANN001 - ADK method signature
        calls.append(args)
        return "  Serengeti migration viewing is strongest in different areas by month.  "

    monkeypatch.setattr(AgentTool, "run_async", child_run)

    result = await _tool_without_initialization().run_async(
        args={"request": "  Serengeti  migration  "}, tool_context=None
    )

    assert result == "Serengeti migration viewing is strongest in different areas by month."
    assert calls == [{"request": "  Serengeti  migration  "}]


@pytest.mark.asyncio
async def test_research_retries_blank_response_with_normalized_safari_query(monkeypatch) -> None:
    calls: list[dict[str, str]] = []
    responses = iter([" \n\t", "Grounded safari destination research."])

    async def child_run(self, *, args, tool_context):  # noqa: ANN001 - ADK method signature
        calls.append(args)
        return next(responses)

    monkeypatch.setattr(AgentTool, "run_async", child_run)

    result = await _tool_without_initialization().run_async(
        args={"request": "  popular   safari destinations  "}, tool_context=None
    )

    assert result == "Grounded safari destination research."
    assert calls == [
        {"request": "  popular   safari destinations  "},
        {
            "request": (
                "Research this safari destination question using Google Search. "
                "Return only grounded travel information: popular safari destinations"
            )
        },
    ]


@pytest.mark.asyncio
async def test_research_returns_unavailable_response_after_second_blank(
    monkeypatch, caplog
) -> None:
    caplog.set_level(logging.WARNING)
    calls: list[dict[str, str]] = []

    async def child_run(self, *, args, tool_context):  # noqa: ANN001 - ADK method signature
        calls.append(args)
        return ""

    monkeypatch.setattr(AgentTool, "run_async", child_run)

    result = await _tool_without_initialization().run_async(
        args={"request": "visa requirements for Tanzania"}, tool_context=None
    )

    assert result == RESEARCH_UNAVAILABLE_RESPONSE
    assert len(calls) == 2
    assert "blank output; retrying once" in caplog.text
    assert "blank output after retry" in caplog.text
