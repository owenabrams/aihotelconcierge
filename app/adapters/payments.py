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
"""Payment provider adapter — `PaymentProvider` protocol, `StripeCheckoutProvider`,
`SandboxPaymentProvider`.

`app/resume_handler.py::payment_confirmed_callback` is the only caller allowed
to act on a verified `PaymentEvent`; this module only creates checkout
sessions and verifies/parses webhook payloads. Selected by
`settings.PAYMENT_PROVIDER` ("stripe" | "sandbox") via `get_payment_provider()`.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import time
import uuid
from typing import Protocol

import stripe
from pydantic import BaseModel

from app.settings import Settings, get_settings


class CheckoutSession(BaseModel):
    """A created checkout session — where the client pays their deposit."""

    id: str
    url: str


class PaymentEvent(BaseModel):
    """A verified payment webhook event, normalised across providers."""

    event_id: str
    type: str
    checkout_session_id: str
    amount: int
    currency: str
    case_id: str
    payment_kind: str = "deposit"


class PaymentProvider(Protocol):
    """External payment boundary: create a checkout session, verify webhooks."""

    async def create_checkout(
        self, case_id: str, amount_usd: int, currency: str, idempotency_key: str
    ) -> CheckoutSession:
        """Create a hosted checkout session for `amount_usd` (whole dollars)."""
        ...

    def verify_webhook(self, payload: bytes, sig_header: str) -> PaymentEvent:
        """Verify `payload`'s signature and return the normalised `PaymentEvent`.

        Raises `ValueError` if the signature is invalid or the event is not a
        recognised payment-completion event.
        """
        ...


def _kind_from_idempotency_key(idempotency_key: str) -> str:
    if ":extra_settlement" in idempotency_key:
        return "extra_settlement"
    if ":balance" in idempotency_key:
        return "balance"
    return "deposit"


class StripeCheckoutProvider:
    """Real Stripe Checkout implementation, via the `stripe` SDK."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        stripe.api_key = settings.STRIPE_API_KEY

    async def create_checkout(
        self, case_id: str, amount_usd: int, currency: str, idempotency_key: str
    ) -> CheckoutSession:
        """Create a Stripe Checkout Session for a safari deposit or installment.

        `metadata={"case_id": case_id, "proposal_version": ..., "payment_kind": ...}`
        is threaded through `idempotency_key`.
        """
        base_url = self._settings.PUBLIC_BASE_URL.rstrip("/")
        proposal_version = idempotency_key.split(":")[1] if ":" in idempotency_key else ""
        payment_kind = _kind_from_idempotency_key(idempotency_key)
        kind_labels = {
            "deposit": "Safari deposit",
            "balance": "Safari balance payment",
            "extra_settlement": "Safari extra charges settlement",
        }
        session = await stripe.checkout.Session.create_async(
            mode="payment",
            line_items=[
                {
                    "price_data": {
                        "currency": currency.lower(),
                        "unit_amount": amount_usd * 100,
                        "product_data": {
                            "name": f"{kind_labels.get(payment_kind, 'Safari payment')} — case {case_id}"
                        },
                    },
                    "quantity": 1,
                }
            ],
            metadata={
                "case_id": case_id,
                "proposal_version": proposal_version,
                "payment_kind": payment_kind,
            },
            success_url=f"{base_url}/client/?case_id={case_id}&payment=success",
            cancel_url=f"{base_url}/client/?case_id={case_id}&payment=cancelled",
            idempotency_key=idempotency_key,
        )
        return CheckoutSession(id=session.id, url=session.url)

    def verify_webhook(self, payload: bytes, sig_header: str) -> PaymentEvent:
        """Verify a Stripe webhook signature and map `checkout.session.completed`.

        Raises `ValueError` on a bad signature or an event type we don't handle.
        """
        secret = self._settings.STRIPE_WEBHOOK_SECRET
        if not secret:
            raise ValueError("STRIPE_WEBHOOK_SECRET is not configured")
        try:
            event = stripe.Webhook.construct_event(payload, sig_header, secret)
        except stripe.SignatureVerificationError as exc:
            raise ValueError(f"invalid Stripe webhook signature: {exc}") from exc

        event_dict = event.to_dict()
        if event_dict["type"] != "checkout.session.completed":
            raise ValueError(f"unsupported Stripe event type: {event_dict['type']}")

        session = event_dict["data"]["object"]
        metadata = session.get("metadata") or {}
        case_id = metadata.get("case_id")
        if not case_id:
            raise ValueError("checkout.session.completed missing metadata.case_id")

        return PaymentEvent(
            event_id=event_dict["id"],
            type=event_dict["type"],
            checkout_session_id=session["id"],
            amount=int(session.get("amount_total") or 0),
            currency=str(session.get("currency") or "usd"),
            case_id=case_id,
            payment_kind=str(metadata.get("payment_kind") or "deposit"),
        )


_SANDBOX_SCHEME = "sandbox_v1"


class SandboxPaymentProvider:
    """Local, no-external-calls payment provider for dev/tests/demos.

    `create_checkout` returns a local `/client/pay-sandbox/<case_id>` link.
    `verify_webhook` accepts payloads produced by `make_sandbox_event` and
    signed with `INTERNAL_API_TOKEN` using the same `t=<ts>,v1=<hmac>` scheme
    Stripe uses, so integration tests / demos can POST to the real webhook
    endpoint without talking to Stripe.
    """

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    async def create_checkout(
        self, case_id: str, amount_usd: int, currency: str, idempotency_key: str
    ) -> CheckoutSession:
        base_url = self._settings.PUBLIC_BASE_URL.rstrip("/")
        session_id = f"sandbox_cs_{uuid.uuid4().hex[:24]}"
        payment_kind = _kind_from_idempotency_key(idempotency_key)
        url = f"{base_url}/client/pay-sandbox/{case_id}?k={idempotency_key}"
        if payment_kind != "deposit":
            url += f"&amount_cents={amount_usd * 100}&kind={payment_kind}"
        return CheckoutSession(id=session_id, url=url)

    def verify_webhook(self, payload: bytes, sig_header: str) -> PaymentEvent:
        """Verify a sandbox-signed payload (see `make_sandbox_event`)."""
        secret = self._settings.INTERNAL_API_TOKEN or ""
        _verify_sandbox_signature(payload, sig_header, secret)
        data = json.loads(payload)
        if data.get("scheme") != _SANDBOX_SCHEME:
            raise ValueError("payload is not a recognised sandbox payment event")
        return PaymentEvent(**data["event"])


def _sandbox_signature(payload: bytes, secret: str, timestamp: int | None = None) -> str:
    """Build a Stripe-style `t=<ts>,v1=<hmac>` signature header for `payload`."""
    ts = timestamp if timestamp is not None else int(time.time())
    signed_payload = f"{ts}.{payload.decode('utf-8')}"
    signature = hmac.new(secret.encode("utf-8"), signed_payload.encode("utf-8"), hashlib.sha256)
    return f"t={ts},v1={signature.hexdigest()}"


def _verify_sandbox_signature(payload: bytes, sig_header: str, secret: str) -> None:
    """Verify a `_sandbox_signature`-shaped header, raising `ValueError` on mismatch."""
    parts = dict(item.split("=", 1) for item in sig_header.split(",") if "=" in item)
    timestamp = parts.get("t")
    signature = parts.get("v1")
    if not timestamp or not signature:
        raise ValueError("malformed sandbox signature header")

    signed_payload = f"{timestamp}.{payload.decode('utf-8')}"
    expected = hmac.new(
        secret.encode("utf-8"), signed_payload.encode("utf-8"), hashlib.sha256
    ).hexdigest()
    if not hmac.compare_digest(expected, signature):
        raise ValueError("sandbox signature mismatch")


def make_sandbox_event(
    case_id: str,
    amount: int,
    *,
    currency: str = "usd",
    checkout_session_id: str | None = None,
    secret: str | None = None,
    payment_kind: str = "deposit",
) -> tuple[bytes, str]:
    """Fabricate a `(payload, sig_header)` pair for a sandbox payment webhook.

    `secret` defaults to `settings.INTERNAL_API_TOKEN`; used by
    `SandboxPaymentProvider.verify_webhook` and by integration tests / demos
    to POST directly to `/api/webhooks/stripe` without talking to Stripe.
    """
    settings = get_settings()
    resolved_secret = secret if secret is not None else (settings.INTERNAL_API_TOKEN or "")
    event = PaymentEvent(
        event_id=f"sandbox_evt_{uuid.uuid4().hex[:24]}",
        type="checkout.session.completed",
        checkout_session_id=checkout_session_id or f"sandbox_cs_{uuid.uuid4().hex[:24]}",
        amount=amount,
        currency=currency,
        case_id=case_id,
        payment_kind=payment_kind,
    )
    body = json.dumps({"scheme": _SANDBOX_SCHEME, "event": event.model_dump()}).encode("utf-8")
    sig_header = _sandbox_signature(body, resolved_secret)
    return body, sig_header


def get_payment_provider(settings: Settings | None = None) -> PaymentProvider:
    """Return the configured `PaymentProvider` (`settings.PAYMENT_PROVIDER`)."""
    settings = settings or get_settings()
    if settings.PAYMENT_PROVIDER == "stripe":
        return StripeCheckoutProvider(settings)
    if settings.PAYMENT_PROVIDER == "sandbox":
        return SandboxPaymentProvider(settings)
    raise ValueError(f"unknown PAYMENT_PROVIDER: {settings.PAYMENT_PROVIDER!r}")
