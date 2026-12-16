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
"""Pre-departure sub-agent (plan §6): PRE_DEPARTURE readiness checklist,
departure-date countdown, and agent-composed trip brief.

`fast_model()` — checklist bookkeeping + brief composition is low
reasoning-load. Tools: `get_checklist`, `update_checklist_item`,
`generate_trip_brief`, `set_travel_date`, plus the existing `get_case_status`
(payment-confirmation questions) and the guarded Maps Grounding Lite toolset
(same `try/except OSError` pattern as `planning_agent`).
"""

from __future__ import annotations

import logging

from google.adk.agents import Agent
from google.adk.tools import FunctionTool

from app.adapters.apify_server_actor_client import get_apify_mcp_toolset
from app.agent_models import fast_model
from app.sub_agents.pre_departure import prompt
from app.tools.faq_tools import get_outfitter_faq
from app.tools.maps_tools import get_maps_toolset, maps_tool_budget_callback
from app.tools.pre_departure_tools import (
    generate_trip_brief,
    get_checklist,
    set_travel_date,
    update_checklist_item,
)
from app.tools.state_tools import get_case_status

logger = logging.getLogger(__name__)


_maps_tools: list = []
try:
    _maps_tools = [get_maps_toolset()]
except Exception:  # noqa: BLE001 - grounding is optional; agent must still start
    logger.warning(
        "Google Maps Grounding Lite tool is not available for pre_departure_agent "
        "(GOOGLE_MAPS_API_KEY not set); falling back to catalogue-only trip briefs."
    )

_apify_tools: list = []
try:
    _apify_ts = get_apify_mcp_toolset()
    if _apify_ts is not None:
        _apify_tools = [_apify_ts]
except Exception:  # noqa: BLE001 - Apify web-fetch enhancement is optional
    logger.warning("Apify MCP toolset could not be mounted for pre_departure_agent.")

pre_departure_agent = Agent(
    model=fast_model(),
    name="pre_departure_agent",
    description=(
        "Helps clients get ready for departure: readiness checklist, departure-date "
        "countdown, and a composed trip brief covering weather, packing, and lodge/route facts."
    ),
    instruction=prompt.PRE_DEPARTURE_INSTR,
    before_tool_callback=maps_tool_budget_callback,
    tools=[
        FunctionTool(get_checklist),
        FunctionTool(update_checklist_item),
        FunctionTool(generate_trip_brief),
        FunctionTool(set_travel_date),
        FunctionTool(get_case_status),
        FunctionTool(get_outfitter_faq),
        *_maps_tools,
        *_apify_tools,
    ],
)

__all__ = ["pre_departure_agent"]
