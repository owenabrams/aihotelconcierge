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
"""evaluate_campfire_reflection — fast Sage2 memory & reflection coprocessor tool for Zaabu.

ADK FunctionTool that uses Levanto AI Sage-2 decision & extraction model to extract
standout memories, species spotted, guide appreciation, emotional sentiment, and memoir
regeneration requests from traveler reflections in ~150ms.
"""

from __future__ import annotations

import logging
from typing import Any

from google.adk.tools import ToolContext
from pydantic import BaseModel, Field

from app.services.campfire_sage_engine import get_campfire_sage_engine
from app.tools._internal_client import case_id_from_context, internal_request

logger = logging.getLogger(__name__)


class EvaluateCampfireReflectionInput(BaseModel):
    """Input for `evaluate_campfire_reflection`."""

    message: str = Field(
        description=(
            "The client's campfire reflection message sharing memories, favorite moments, "
            "guide feedback, photos, or requests regarding their keepsake memoir."
        )
    )
    case_id: str | None = Field(
        default=None,
        description="Case id to evaluate for; defaults to the session's active case.",
    )


class EvaluateCampfireReflectionOutput(BaseModel):
    """Result of `evaluate_campfire_reflection`."""

    favorite_moments: list[str] = Field(default_factory=list, description="Standout memories.")
    species_highlighted: list[str] = Field(default_factory=list, description="Species recalled.")
    parks_highlighted: list[str] = Field(default_factory=list, description="Parks/lodges mentioned.")
    guide_shoutouts: list[str] = Field(default_factory=list, description="Guides or staff praised.")
    sentiment: str = Field(description="Emotional tone: ecstatic, positive, reflective, mixed, disappointed.")
    sentiment_score: float = Field(description="Delight score from 0.0 to 1.0.")
    memoir_action: str = Field(
        description="Memoir action: none, regenerate_memoir, update_cover, add_caption, print_copy."
    )
    service_issue_flag: bool = Field(
        description="True if client reported a complaint or incident requiring staff attention."
    )
    service_issue_description: str | None = Field(default=None, description="Issue description if flagged.")
    summary: str = Field(description="Human-readable summary of the reflection evaluation.")


async def evaluate_campfire_reflection(
    input: EvaluateCampfireReflectionInput,
    tool_context: "ToolContext | None" = None,
) -> EvaluateCampfireReflectionOutput:
    """Analyze a traveler's campfire reflection with Sage2 to extract experiential memories,
    species spotted, guide praise, and memoir album commands in ~150ms.

    Call this tool during post-trip campfire conversations (POST_TRIP) whenever the traveler
    shares memories of their journey, mentions guides, or asks about updating their memoir album.
    It instantly categorizes their emotional highlights, flags any service concerns, and determines
    whether memoir regeneration is requested.

    Args:
        input: The traveler's reflection message and optional explicit case id.
        tool_context: ADK tool context; `case_id` is read from session state if omitted.

    Returns:
        `EvaluateCampfireReflectionOutput` containing extracted memories, guide shoutouts,
        sentiment score, memoir action, and service issue flags.
    """
    engine = get_campfire_sage_engine()
    triage = await engine.evaluate_reflection(input.message)

    summary_parts = []
    if triage.favorite_moments:
        summary_parts.append(f"Moments: {', '.join(triage.favorite_moments)}")
    if triage.species_highlighted:
        summary_parts.append(f"Species: {', '.join(triage.species_highlighted)}")
    if triage.guide_shoutouts:
        summary_parts.append(f"Guides: {', '.join(triage.guide_shoutouts)}")
    summary_parts.append(f"Sentiment: {triage.sentiment} ({triage.sentiment_score:.2f})")
    if triage.memoir_action != "none":
        summary_parts.append(f"Memoir Action: {triage.memoir_action}")
    if triage.service_issue_flag:
        summary_parts.append(f"Service Issue: {triage.service_issue_description}")

    summary = " | ".join(summary_parts) if summary_parts else "Quiet campfire reflection recorded."

    return EvaluateCampfireReflectionOutput(
        favorite_moments=triage.favorite_moments,
        species_highlighted=triage.species_highlighted,
        parks_highlighted=triage.parks_highlighted,
        guide_shoutouts=triage.guide_shoutouts,
        sentiment=triage.sentiment,
        sentiment_score=triage.sentiment_score,
        memoir_action=triage.memoir_action,
        service_issue_flag=triage.service_issue_flag,
        service_issue_description=triage.service_issue_description,
        summary=summary,
    )


__all__ = [
    "EvaluateCampfireReflectionInput",
    "EvaluateCampfireReflectionOutput",
    "evaluate_campfire_reflection",
]
