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
"""capture_lead, send_welcome, get_case_status — client-profile capture and
authoritative status lookup tools.

These are async ADK tool functions with pydantic I/O models and full
docstrings (the ADK uses the docstring as the tool description for the LLM).
Every tool reads `case_id` from `tool_context.state["case_id"]` — the
coordinator's `initialize_safari_state` callback (Task 7) seeds this on every
turn, so sub-agent tools never need the case id passed to them explicitly by
the model. Tools never touch `CaseRepository` / `SafariResumeHandler`
directly: agents run remotely on Agent Runtime, so every state-changing call
goes over HTTP to the FastAPI app's `/internal/*` routes (Task 6), protected
by a shared bearer token (see `app/tools/_internal_client.py`).
"""

from __future__ import annotations

from google.adk.tools import ToolContext
from pydantic import BaseModel, Field

from app.tools._internal_client import case_id_from_context, internal_request

# ---------------------------------------------------------------------------
# capture_lead
# ---------------------------------------------------------------------------


class CaptureLeadInput(BaseModel):
    """Input for `capture_lead`."""

    name: str = Field(description="The client's full name.")
    email: str = Field(description="The client's email address.")
    phone: str | None = Field(default=None, description="The client's phone number, if given.")
    country: str | None = Field(
        default=None, description="The client's country of residence, if given."
    )
    party_size: int | None = Field(
        default=None, description="Number of travelers, if already mentioned."
    )
    source: str | None = Field(
        default=None, description="How the client found us, e.g. 'website', 'referral'."
    )


class CaptureLeadOutput(BaseModel):
    """Result of `capture_lead`."""

    case_id: str
    status: str = Field(description="The case's current_step after the server updates it.")


async def capture_lead(
    input: CaptureLeadInput, tool_context: "ToolContext"
) -> CaptureLeadOutput:
    """Record the client's name, email, and other captured lead details.

    Call this as soon as you have the client's name AND email during the
    initial discovery conversation — capturing the lead is the gate that
    moves the case from INQUIRY_RECEIVED to QUALIFYING. It is safe to call
    again later if the client gives you additional details (phone, country,
    party size); the server updates the profile/preferences in place.

    Args:
        input: The client contact details captured so far.
        tool_context: ADK tool context; `case_id` is read from session state.

    Returns:
        `CaptureLeadOutput` with the case id and its current step after the
        server processes the update.
    """
    case_id = case_id_from_context(tool_context)
    body = await internal_request(
        "POST", f"/internal/cases/{case_id}/lead", json=input.model_dump(exclude_none=True)
    )
    return CaptureLeadOutput(case_id=body.get("case_id", case_id), status=body["status"])


# ---------------------------------------------------------------------------
# send_welcome
# ---------------------------------------------------------------------------


class SendWelcomeOutput(BaseModel):
    """Result of `send_welcome`.

    `delivered` is the field the caller (the LLM, via this tool's docstring
    instruction) must check before saying anything like "I've sent you an
    email" to the client. It is only `True` when a real, non-console email
    provider actually accepted the send. It is `False` both when the send
    outright failed (`status="failed"`) AND when it "succeeded" against the
    `console` provider — which never delivers anything, it only writes an
    HTML file to `local_artifacts/outbox/` for local inspection. Do not infer
    delivery from `status == "sent"` alone; `status` only reflects whether
    the server-side call completed without raising, not whether a client
    inbox was actually reached.
    """

    case_id: str
    status: str = Field(description="'sent' once the welcome email call completed without error.")
    message_id: str | None = Field(
        default=None, description="The email provider's message id, if available."
    )
    provider: str | None = Field(
        default=None, description="The configured EMAIL_PROVIDER ('console', 'sendgrid', 'resend')."
    )
    delivered: bool = Field(
        default=False,
        description=(
            "True only when a real (non-console) provider actually accepted the send. "
            "False if the provider is 'console' (nothing left the server) or the send failed."
        ),
    )


async def send_welcome(tool_context: "ToolContext") -> SendWelcomeOutput:
    """Send the client a warm welcome email after their lead has been captured.

    Renders `app/templates/emails/welcome.html.j2` server-side and sends it
    via the configured email provider. Call this once, right after
    `capture_lead` succeeds, to confirm receipt of the client's inquiry while
    the qualifying conversation continues.

    IMPORTANT — check `delivered` before telling the client anything about an
    email. When `delivered` is `False` (the provider is `console`/sandboxed,
    or the send failed), you must NOT say "I've sent you a welcome email" or
    anything implying delivery — that would not be true. Instead, say
    something honest like "I've noted your email for our records" or "I've
    got your email on file and we'll be in touch." Only say you've sent an
    email when `delivered` is `True`.

    Args:
        tool_context: ADK tool context; `case_id` is read from session state.

    Returns:
        `SendWelcomeOutput` confirming dispatch, with a `delivered` signal
        the caller must use to avoid overclaiming.
    """
    case_id = case_id_from_context(tool_context)
    body = await internal_request("POST", f"/internal/cases/{case_id}/send-welcome")
    return SendWelcomeOutput(
        case_id=case_id,
        status=body.get("status", "sent"),
        message_id=body.get("message_id"),
        provider=body.get("provider"),
        delivered=bool(body.get("delivered", False)),
    )


# ---------------------------------------------------------------------------
# get_case_status
# ---------------------------------------------------------------------------


class GetCaseStatusOutput(BaseModel):
    """Authoritative case status, as read from the server (never trust the LLM's memory)."""

    case_id: str
    current_step: str
    pending_signals: list[str] = Field(default_factory=list)
    latest_proposal: dict | None = Field(
        default=None, description="The most recent proposal record, if any proposal exists."
    )


async def get_case_status(tool_context: "ToolContext") -> GetCaseStatusOutput:
    """Fetch the authoritative current status of this case from the server.

    Use this whenever you are unsure what step the case is in, whether a
    proposal has already been sent, or what the client is waiting on — never
    guess or rely on earlier conversation turns, since the case may have
    moved (e.g. via a webhook) since you last checked.

    Args:
        tool_context: ADK tool context; `case_id` is read from session state.

    Returns:
        `GetCaseStatusOutput` with the current step, pending signals, and the
        latest proposal record (if any).
    """
    case_id = case_id_from_context(tool_context)
    body = await internal_request("GET", f"/internal/cases/{case_id}/status")
    return GetCaseStatusOutput(
        case_id=case_id,
        current_step=body["current_step"],
        pending_signals=body.get("pending_signals", []),
        latest_proposal=body.get("latest_proposal"),
    )


__all__ = [
    "CaptureLeadInput",
    "CaptureLeadOutput",
    "GetCaseStatusOutput",
    "SendWelcomeOutput",
    "capture_lead",
    "get_case_status",
    "send_welcome",
]
