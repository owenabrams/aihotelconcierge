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
"""generate_payment_link, confirm_payment, lock_reservation — Stripe checkout +
reservation locking tools.

Like the other tool modules, these never touch the DB / payment adapter
directly: they POST/GET the FastAPI app's `/internal/*` routes (Task 6) over
HTTP. `confirm_payment` in particular must never trust anything the LLM
believes about payment state — it always re-reads the authoritative status
from the server.
"""

from __future__ import annotations

from google.adk.tools import ToolContext
from pydantic import BaseModel, Field

from app.tools._internal_client import case_id_from_context, internal_request

# ---------------------------------------------------------------------------
# generate_payment_link
# ---------------------------------------------------------------------------


class GeneratePaymentLinkInput(BaseModel):
    """Input for `generate_payment_link`."""

    amount_usd: int = Field(gt=0, description="Deposit amount to charge, in whole USD dollars.")


class GeneratePaymentLinkOutput(BaseModel):
    """Result of `generate_payment_link`."""

    checkout_url: str = Field(description="Stripe (or sandbox) hosted checkout URL.")
    checkout_session_id: str


async def generate_payment_link(
    input: GeneratePaymentLinkInput, tool_context: "ToolContext"
) -> GeneratePaymentLinkOutput:
    """Create a hosted checkout link for the client's deposit payment.

    Call this once the client has accepted a proposal and you need to send
    them a way to pay their deposit. The server creates the checkout session
    with an idempotency key derived from the case and proposal version, so
    calling this again for the same proposal/amount is safe and will not
    double-charge.

    Args:
        input: The deposit amount to charge, in whole USD dollars.
        tool_context: ADK tool context; `case_id` is read from session state.

    Returns:
        `GeneratePaymentLinkOutput` with the hosted checkout URL and session id.
    """
    case_id = case_id_from_context(tool_context)
    body = await internal_request(
        "POST", f"/internal/cases/{case_id}/payment-link", json=input.model_dump()
    )
    return GeneratePaymentLinkOutput(
        checkout_url=body["checkout_url"], checkout_session_id=body["checkout_session_id"]
    )


# ---------------------------------------------------------------------------
# confirm_payment
# ---------------------------------------------------------------------------


class ConfirmPaymentOutput(BaseModel):
    """Authoritative payment status, read from the server — never inferred by the model."""

    case_id: str
    current_step: str
    paid: bool = Field(description="True only if a verified PaymentRecord is present.")
    amount: int | None = None
    currency: str | None = None


async def confirm_payment(tool_context: "ToolContext") -> ConfirmPaymentOutput:
    """Check whether the client's deposit has actually been paid.

    Never assume a payment succeeded just because the client says so in
    chat — always call this tool, which reads the authoritative payment
    state from the server (set only by the verified Stripe webhook path).
    If `paid` is False, tell the client you have not received confirmation
    yet and to try the checkout link again if needed.

    Args:
        tool_context: ADK tool context; `case_id` is read from session state.

    Returns:
        `ConfirmPaymentOutput` reflecting the server's authoritative record.
    """
    case_id = case_id_from_context(tool_context)
    body = await internal_request("GET", f"/internal/cases/{case_id}/status")
    payment = body.get("payment")
    return ConfirmPaymentOutput(
        case_id=case_id,
        current_step=body["current_step"],
        paid=payment is not None,
        amount=payment.get("amount") if payment else None,
        currency=payment.get("currency") if payment else None,
    )


# ---------------------------------------------------------------------------
# lock_reservation
# ---------------------------------------------------------------------------


class LockReservationOutput(BaseModel):
    """Result of `lock_reservation`."""

    confirmation_no: str
    expires_at: str


async def lock_reservation(tool_context: "ToolContext") -> LockReservationOutput:
    """Lock in the lodge reservations for this case's accepted proposal.

    Call this only after `confirm_payment` shows the deposit has actually
    been paid (DEPOSIT_PAID). The server calls the reservation adapter's
    `hold(...)` with the proposal's package/lodges/dates/party size and
    returns a confirmation number to relay to the client.

    Args:
        tool_context: ADK tool context; `case_id` is read from session state.

    Returns:
        `LockReservationOutput` with the confirmation number and hold expiry.
    """
    case_id = case_id_from_context(tool_context)
    body = await internal_request("POST", f"/internal/cases/{case_id}/lock-reservation")
    return LockReservationOutput(
        confirmation_no=body["confirmation_no"], expires_at=body["expires_at"]
    )


__all__ = [
    "ConfirmPaymentOutput",
    "GeneratePaymentLinkInput",
    "GeneratePaymentLinkOutput",
    "LockReservationOutput",
    "confirm_payment",
    "generate_payment_link",
    "lock_reservation",
]
