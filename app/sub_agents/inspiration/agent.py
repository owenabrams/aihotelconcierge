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
"""Inspiration sub-agent (plan §2.6): discovery conversation, lead capture, and
package matching.

`AGENT_MODEL_REASONING` — this is a reasoning-heavy conversational agent.
Tools: `capture_lead`, `send_welcome`, `match_packages`, the Maps Grounding
Lite toolset (guarded — falls back to no Maps tool if `GOOGLE_MAPS_API_KEY`
is unset or the MCP connection fails), and `google_search` via a nested
`research_agent` wrapped in `AgentTool` — built-in tools (like
`google_search`) cannot be mixed with function tools on the same
`LlmAgent`, so we follow the travel-concierge pattern of putting
`google_search` on its own small agent and exposing that agent as a tool.
"""

from __future__ import annotations

import logging

from google.adk.agents import Agent
from google.adk.tools import FunctionTool
from google.adk.tools.google_search_tool import google_search
from google.genai import types

from app.adapters.apify_server_actor_client import get_apify_mcp_toolset
from app.agent_models import reasoning_model
from app.sub_agents.inspiration import prompt
from app.tools.catalogue_tools import (
    get_package_details,
    list_catalogue_packages,
    price_calculator,
)
from app.tools.faq_tools import get_outfitter_faq
from app.tools.maps_tools import get_maps_toolset, maps_tool_budget_callback
from app.tools.package_matcher import match_packages
from app.tools.research_tool import ResilientResearchTool
from app.tools.safari_sage_tool import evaluate_safari_intake
from app.tools.state_tools import capture_lead, send_welcome
from app.tools.wishlist_tools import add_to_wishlist

logger = logging.getLogger(__name__)


research_agent = Agent(
    model=reasoning_model(),
    name="research_agent",
    description="Answers destination/visa/season research questions using Google Search grounding.",
    instruction=prompt.RESEARCH_AGENT_INSTR,
    tools=[google_search],
)

_maps_tools: list = []
try:
    _maps_tools = [get_maps_toolset()]
except Exception:  # noqa: BLE001 - grounding is optional; agent must still start
    logger.warning(
        "Google Maps Grounding Lite tool is not available for inspiration_agent "
        "(GOOGLE_MAPS_API_KEY not set); falling back to catalogue-only answers."
    )

_apify_tools: list = []
try:
    _apify_ts = get_apify_mcp_toolset()
    if _apify_ts is not None:
        _apify_tools = [_apify_ts]
except Exception:  # noqa: BLE001 - Apify web-fetch enhancement is optional
    logger.warning("Apify MCP toolset could not be mounted for inspiration_agent.")

inspiration_agent = Agent(
    model=reasoning_model(),
    name="inspiration_agent",
    description=(
        "Discovery/qualification agent: captures the client's lead and trip preferences, "
        "and presents top-matched safari packages from the tour catalogue."
    ),
    instruction=prompt.INSPIRATION_INSTR,
    tools=[
        FunctionTool(capture_lead),
        FunctionTool(send_welcome),
        FunctionTool(evaluate_safari_intake),
        FunctionTool(match_packages),
        FunctionTool(list_catalogue_packages),
        FunctionTool(get_package_details),
        FunctionTool(price_calculator),
        FunctionTool(add_to_wishlist),
        FunctionTool(get_outfitter_faq),
        ResilientResearchTool(agent=research_agent),
        *_maps_tools,
        *_apify_tools,
    ],
    generate_content_config=types.GenerateContentConfig(temperature=0.4),
    before_tool_callback=maps_tool_budget_callback,
)

__all__ = ["inspiration_agent", "research_agent"]
