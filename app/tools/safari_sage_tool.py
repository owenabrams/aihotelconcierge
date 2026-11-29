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
"""evaluate_safari_intake — fast Sage2 discovery & intake coprocessor tool for Zuri.

ADK FunctionTool that uses Levanto AI Sage-2 decision & extraction model to parse
messy client safari wishes, party size, budget, travel timing, and wishlist dreams in
~150ms. Automatically updates client preferences, populates the wish list panel, and
pre-scores catalogue packages for immediate presentation.
"""

from __future__ import annotations

import logging
from typing import Any

from google.adk.tools import ToolContext
from pydantic import BaseModel, Field

from app.services.safari_sage_engine import evaluate_safari_sage_intake
from app.tools._internal_client import case_id_from_context, internal_request

logger = logging.getLogger(__name__)


class EvaluateSafariIntakeInput(BaseModel):
    """Input for `evaluate_safari_intake`."""

    message: str = Field(
        description=(
            "The client's message containing trip preferences, desires, party size, "
            "budget, dates, destination ideas, or specific wildlife dreams."
        )
    )
    case_id: str | None = Field(
        default=None,
        description="Case id to evaluate for; defaults to the session's active case.",
    )


class EvaluateSafariIntakeOutput(BaseModel):
    """Result of `evaluate_safari_intake`."""

    party_size: int | None = Field(default=None, description="Extracted party size.")
    budget_usd: int | None = Field(default=None, description="Extracted total budget in USD.")
    travel_month: str | None = Field(default=None, description="Extracted travel month.")
    duration_days: int | None = Field(default=None, description="Extracted duration in days.")
    tier: str | None = Field(default=None, description="Extracted tier (budget/classic/luxury).")
    destinations: list[str] = Field(default_factory=list, description="Extracted destinations.")
    interests: list[str] = Field(default_factory=list, description="Extracted interests.")
    wishlist_items: list[str] = Field(default_factory=list, description="Extracted wish-list items.")
    primary_interest: str = Field(description="Primary theme/focus of the inquiry.")
    requires_custom_operator_quote: bool = Field(
        description="True if inquiry requires custom outfitter quote (large group, private air charter, etc.)."
    )
    custom_quote_reason: str | None = Field(default=None, description="Reason if custom quote required.")
    top_matches: list[dict[str, Any]] = Field(default_factory=list, description="Top-scored package cards.")
    missing_fields: list[str] = Field(
        default_factory=list,
        description="Core trip fields not yet stated by the traveler (null).",
    )
    summary: str = Field(description="Human-readable summary of the intake evaluation.")


async def evaluate_safari_intake(
    input: EvaluateSafariIntakeInput,
    tool_context: "ToolContext | None" = None,
) -> EvaluateSafariIntakeOutput:
    """Analyze a client's safari inquiry with Sage2 to extract travel preferences,
    populate their wish list, and retrieve best-fit packages in ~150ms.

    Call this tool during the discovery and qualification conversation (INQUIRY_RECEIVED
    or QUALIFYING) whenever the client shares free-text details about their dream trip,
    dates, budget, party size, or specific desires. It eliminates tedious back-and-forth
    interrogation by instantly extracting structured trip dimensions and scoring top
    packages from the tour catalogue.

    Args:
        input: The client's message and optional explicit case id.
        tool_context: ADK tool context; `case_id` is read from session state if omitted.

    Returns:
        `EvaluateSafariIntakeOutput` containing extracted dimensions, wishlist items,
        top matched packages, and operator escalation flags.
    """
    triage = await evaluate_safari_sage_intake(input.message)

    # If running inside an ADK turn with tool_context, persist extracted wishlist and matches
    if tool_context is not None:
        try:
            case_id = input.case_id or case_id_from_context(tool_context)
            if case_id:
                # 1. Add each extracted wishlist item
                for wish in triage.wishlist_items:
                    try:
                        await internal_request(
                            "POST",
                            f"/internal/cases/{case_id}/wishlist",
                            json={"item": wish},
                        )
                    except Exception as e:
                        logger.warning("failed to persist wishlist item %r: %s", wish, e)

                # 2. Persist top matched packages if present
                if triage.matched_packages:
                    try:
                        await internal_request(
                            "POST",
                            f"/internal/cases/{case_id}/matches",
                            json={"matches": triage.matched_packages},
                        )
                    except Exception as e:
                        logger.warning("failed to persist package matches: %s", e)
        except Exception as exc:  # noqa: BLE001 - persistence is best-effort
            logger.warning("failed to sync intake extractions to case: %s", exc)

    # Build human-readable summary
    summary_parts = []
    if triage.party_size:
        summary_parts.append(f"Party: {triage.party_size} traveler(s)")
    if triage.budget_usd:
        summary_parts.append(f"Budget: ${triage.budget_usd:,} USD")
    if triage.travel_month:
        summary_parts.append(f"Month: {triage.travel_month.upper()}")
    if triage.duration_days:
        summary_parts.append(f"Duration: {triage.duration_days} days")
    if triage.tier:
        summary_parts.append(f"Tier: {triage.tier.title()}")
    if triage.wishlist_items:
        summary_parts.append(f"Wishes: {', '.join(triage.wishlist_items)}")

    if triage.requires_custom_operator_quote:
        summary_parts.append(f"[ESCALATION] Custom Operator Escalation: {triage.custom_quote_reason}")
    if triage.missing_fields:
        summary_parts.append(f"Missing (ask client naturally): {', '.join(triage.missing_fields)}")

    summary = " | ".join(summary_parts) if summary_parts else "No clear trip preferences captured yet."

    return EvaluateSafariIntakeOutput(
        party_size=triage.party_size,
        budget_usd=triage.budget_usd,
        travel_month=triage.travel_month,
        duration_days=triage.duration_days,
        tier=triage.tier,
        destinations=triage.destinations,
        interests=triage.interests,
        wishlist_items=triage.wishlist_items,
        primary_interest=triage.primary_interest,
        requires_custom_operator_quote=triage.requires_custom_operator_quote,
        custom_quote_reason=triage.custom_quote_reason,
        top_matches=triage.matched_packages,
        missing_fields=triage.missing_fields,
        summary=summary,
    )


__all__ = [
    "EvaluateSafariIntakeInput",
    "EvaluateSafariIntakeOutput",
    "evaluate_safari_intake",
]
