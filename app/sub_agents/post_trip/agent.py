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
"""Post-trip sub-agent (plan §2.6) — the Campfire Agent: a warm reflection
companion that helps clients reminisce over their safari memories, search
their semantic memory, and regenerate their memoir keepsake.

`fast_model()` — memory recall and reflective conversation is low
reasoning-load. Tools: `get_memories`, `get_trip_stats`,
`regenerate_memoir`, `get_campfire_history`, plus the shared
`get_case_status` (case-snapshot questions).
"""

from __future__ import annotations

import logging

from google.adk.agents import Agent
from google.adk.tools import FunctionTool

from app.agent_models import fast_model
from app.sub_agents.post_trip import prompt
from app.tools.campfire_sage_tool import evaluate_campfire_reflection
from app.tools.escalation_tools import notify_salesperson
from app.tools.faq_tools import get_outfitter_faq
from app.tools.post_trip_tools import (
    get_campfire_history,
    get_memories,
    get_trip_stats,
    regenerate_memoir,
)
from app.tools.state_tools import get_case_status

logger = logging.getLogger(__name__)

post_trip_agent = Agent(
    model=fast_model(),
    name="post_trip_agent",
    description="Campfire reflection companion — helps clients reminisce, "
    "search safari memories, and regenerate their memoir.",
    instruction=prompt.POST_TRIP_INSTR,
    tools=[
        FunctionTool(get_case_status),
        FunctionTool(get_memories),
        FunctionTool(get_trip_stats),
        FunctionTool(regenerate_memoir),
        FunctionTool(get_campfire_history),
        FunctionTool(get_outfitter_faq),
        FunctionTool(evaluate_campfire_reflection),
        FunctionTool(notify_salesperson),
    ],
)

__all__ = ["post_trip_agent"]
