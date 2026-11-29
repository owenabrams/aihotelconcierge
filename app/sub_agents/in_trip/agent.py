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
"""In-trip sub-agent (plan §7): live field-companion support during the trip
itself — the client's sighting journal, logging sightings from chat, and
lodge/route/weather help.

`fast_model()` — journal reads + text-sighting logging + maps lookups are
low reasoning-load. Tools: `get_trip_journal`, `log_sighting`, the existing
`get_case_status`, plus the guarded Maps Grounding Lite toolset (same
`try/except OSError` pattern as `pre_departure_agent`) for "what's near our
lodge / weather tomorrow" questions.
"""

from __future__ import annotations

import logging

from google.adk.agents import Agent
from google.adk.tools import FunctionTool

from app.agent_models import fast_model
from app.sub_agents.in_trip import prompt
from app.tools.faq_tools import get_outfitter_faq
from app.tools.in_trip_tools import get_trip_journal, log_sighting
from app.tools.map_command_tools import (
    fly_to_poi,
    list_curated_pois,
    show_wildlife_location,
    track_tourist_trail,
)
from app.tools.maps_tools import get_maps_toolset, maps_tool_budget_callback
from app.tools.state_tools import get_case_status

logger = logging.getLogger(__name__)


_maps_tools: list = []
try:
    _maps_tools = [get_maps_toolset()]
except Exception:  # noqa: BLE001 - grounding is optional; agent must still start
    logger.warning(
        "Google Maps Grounding Lite tool is not available for in_trip_agent "
        "(GOOGLE_MAPS_API_KEY not set); falling back to catalogue-only answers."
    )

in_trip_agent = Agent(
    model=fast_model(),
    name="in_trip_agent",
    description=(
        "Live in-trip field companion: reads the client's sighting journal, logs sightings the "
        "client describes in chat, and helps with lodge, route, and weather questions during the "
        "trip."
    ),
    instruction=prompt.IN_TRIP_INSTR,
    before_tool_callback=maps_tool_budget_callback,
    tools=[
        FunctionTool(get_trip_journal),
        FunctionTool(log_sighting),
        FunctionTool(list_curated_pois),
        FunctionTool(show_wildlife_location),
        FunctionTool(fly_to_poi),
        FunctionTool(track_tourist_trail),
        FunctionTool(get_case_status),
        FunctionTool(get_outfitter_faq),
        *_maps_tools,
    ],
)

__all__ = ["in_trip_agent"]
