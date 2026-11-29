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
"""notify_salesperson — creates a blocking EscalationRecord and notifies every escalation agent.

POSTs to the FastAPI app's `/internal/cases/{id}/escalations` route (Task 6),
which creates an `EscalationRecord(status="open", thread_blocked=True)`,
appends an audit event, and fans the notification email out to every active
`EscalationAgentORM` row for the case's company (Task 16) — replacing the
single hardcoded `settings.SALESPERSON_EMAIL` recipient with a multi-agent
fan-out. When no agents are configured for the company it falls back to
`settings.SALESPERSON_EMAIL` (backward-compat). The tool itself never touches
the DB — it delegates to that internal route, which resolves the case's
company and the agent rows server-side. While an escalation on a case is open
and blocking, the coordinator's `initialize_safari_state` callback + the
`/api/cases/{id}/chat` route (Task 7/6) both refuse to delegate to sub-agents
until ops resolves it.
"""

from __future__ import annotations

from google.adk.tools import ToolContext
from pydantic import BaseModel, Field

from app.tools._internal_client import case_id_from_context, internal_request


class NotifySalespersonInput(BaseModel):
    """Input for `notify_salesperson`."""

    reason: str = Field(
        description=(
            "Short reason category, e.g. 'discount_over_policy', 'custom_extension', "
            "'legal_or_refund_question'."
        )
    )
    context: str = Field(
        description=(
            "Free-text summary of the situation for the salesperson: what the client asked "
            "for and why it's out of policy."
        )
    )


class NotifySalespersonOutput(BaseModel):
    """Result of `notify_salesperson`."""

    escalation_id: str


async def notify_salesperson(
    input: NotifySalespersonInput, tool_context: "ToolContext"
) -> NotifySalespersonOutput:
    """Escalate to a human salesperson and block the agent thread until resolved.

    Call this whenever a client's request falls outside what you are allowed
    to handle autonomously:
      - a requested discount greater than the policy maximum
        (`settings.MAX_DISCOUNT_PCT`);
      - a custom itinerary extension not covered by the catalogue;
      - any legal, refund, or cancellation question.

    After calling this, tell the client a member of the team will follow up
    shortly — do NOT keep negotiating or promise anything the escalation
    hasn't been approved for. The thread stays blocked (the coordinator will
    not delegate further) until ops resolves the escalation.

    Args:
        input: The escalation reason category and a free-text summary for
            the salesperson.
        tool_context: ADK tool context; `case_id` is read from session state.

    Returns:
        `NotifySalespersonOutput` with the new escalation's id.
    """
    case_id = case_id_from_context(tool_context)
    body = await internal_request(
        "POST", f"/internal/cases/{case_id}/escalations", json=input.model_dump()
    )
    return NotifySalespersonOutput(escalation_id=body["escalation_id"])


__all__ = ["NotifySalespersonInput", "NotifySalespersonOutput", "notify_salesperson"]
