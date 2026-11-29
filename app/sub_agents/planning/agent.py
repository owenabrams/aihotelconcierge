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
"""Planning sub-agent (plan §2.6): builds/revises proposals, checks lodge
availability and pricing, and enforces the discount policy.

`AGENT_MODEL_REASONING` — reasoning-heavy (pricing math + policy judgment).
Tools: `generate_proposal`, `update_proposal`, `lodge_availability`,
`price_calculator`, `notify_salesperson`, plus the Maps Grounding Lite
toolset (guarded — falls back to no Maps tool if unavailable).
"""

from __future__ import annotations

import logging

from google.adk.agents import Agent
from google.adk.tools import FunctionTool
from google.genai import types

from app.agent_models import reasoning_model
from app.sub_agents.planning import prompt
from app.tools.booking_tools import generate_payment_link
from app.tools.catalogue_tools import (
    get_package_details,
    list_catalogue_packages,
    lodge_availability_tool,
    price_calculator,
)
from app.tools.escalation_tools import notify_salesperson
from app.tools.faq_tools import get_outfitter_faq
from app.tools.maps_tools import get_maps_toolset, maps_tool_budget_callback
from app.tools.package_matcher import match_packages
from app.tools.proposal_generator import generate_proposal, update_proposal
from app.tools.safari_sage_tool import evaluate_safari_intake

logger = logging.getLogger(__name__)


_maps_tools: list = []
try:
    _maps_tools = [get_maps_toolset()]
except Exception:  # noqa: BLE001 - grounding is optional; agent must still start
    logger.warning(
        "Google Maps Grounding Lite tool is not available for planning_agent "
        "(GOOGLE_MAPS_API_KEY not set); falling back to catalogue-only answers."
    )

planning_agent = Agent(
    model=reasoning_model(),
    name="planning_agent",
    description=(
        "Builds and revises safari proposals (pricing, itinerary, lodge availability) and "
        "enforces the discount policy, escalating out-of-policy requests to a human."
    ),
    instruction=prompt.PLANNING_INSTR,
    tools=[
        FunctionTool(generate_proposal),
        FunctionTool(update_proposal),
        FunctionTool(lodge_availability_tool),
        FunctionTool(price_calculator),
        FunctionTool(list_catalogue_packages),
        FunctionTool(get_package_details),
        FunctionTool(match_packages),
        FunctionTool(evaluate_safari_intake),
        FunctionTool(generate_payment_link),
        FunctionTool(notify_salesperson),
        FunctionTool(get_outfitter_faq),
        *_maps_tools,
    ],
    generate_content_config=types.GenerateContentConfig(temperature=0.1),
    before_tool_callback=maps_tool_budget_callback,
)

__all__ = ["planning_agent"]
