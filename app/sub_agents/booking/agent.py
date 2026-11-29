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
"""Booking sub-agent (plan §2.6): issues the Stripe (or sandbox) checkout
link, confirms payment, and locks the reservation.

`AGENT_MODEL_FAST` — this is a straightforward, low-reasoning conversational
handoff. Tools: `generate_payment_link`, `confirm_payment`,
`lock_reservation`. No Maps toolset — booking doesn't need geospatial
grounding.
"""

from __future__ import annotations

from google.adk.agents import Agent
from google.adk.tools import FunctionTool

from app.agent_models import fast_model
from app.sub_agents.booking import prompt
from app.tools.booking_tools import confirm_payment, generate_payment_link, lock_reservation
from app.tools.faq_tools import get_outfitter_faq

booking_agent = Agent(
    model=fast_model(),
    name="booking_agent",
    description=(
        "Issues the deposit checkout link, confirms payment against the authoritative server "
        "record, and locks the client's reservation once the deposit is paid."
    ),
    instruction=prompt.BOOKING_INSTR,
    tools=[
        FunctionTool(generate_payment_link),
        FunctionTool(confirm_payment),
        FunctionTool(lock_reservation),
        FunctionTool(get_outfitter_faq),
    ],
)

__all__ = ["booking_agent"]
