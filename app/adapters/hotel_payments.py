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
"""Multi-gateway hosted payment link & webhook adapter for hotels.

Supports five configurable property/platform gateways alongside out-of-band
Bank Wire / Mobile Money instructions:
1. Stripe Checkout (`stripe`)
2. Flutterwave East Africa Standard Hosted Payment (`flutterwave`)
3. Pesapal v3 API (`pesapal`)
4. Stanbic FlexiPay Uganda (`stanbic_flexipay`)
5. External Bank / Hosted Merchant Payment Link (`external_bank_link`)

When a property has not yet configured gateway API credentials in Settings, the
adapter fails closed (`configured=False`) instead of faking a card charge, and
routes guests cleanly to verified Bank Wire / Mobile Money proof submission.
"""

from __future__ import annotations

import hmac
import json
import logging
import os
import urllib.parse
from dataclasses import dataclass
from typing import Any

import httpx
import stripe

from app.settings import get_settings

logger = logging.getLogger(__name__)

GATEWAY_CHOICES: tuple[str, ...] = (
    "stripe",
    "flutterwave",
    "pesapal",
    "stanbic_flexipay",
    "external_bank_link",
)


@dataclass(frozen=True, slots=True)
class HostedLinkResult:
    configured: bool
    gateway_vendor: str
    checkout_url: str | None
    gateway_session_id: str | None
    requires_manual_proof: bool
    message: str


def _is_nonempty(val: Any) -> bool:
    return bool(val and str(val).strip())


def build_hotel_payment_capabilities(eff: dict[str, Any]) -> dict[str, Any]:
    """Return non-secret payment rail readiness summary from effective hotel settings."""
    global_settings = get_settings()

    stripe_secret = str(eff.get("stripe_secret_key") or getattr(global_settings, "STRIPE_API_KEY", "") or "").strip()
    stripe_pub = str(eff.get("stripe_publishable_key") or "").strip()
    stripe_ready = bool(stripe_secret)

    flw_secret = str(eff.get("flutterwave_secret_key") or "").strip()
    flw_pub = str(eff.get("flutterwave_public_key") or "").strip()
    flw_ready = bool(flw_secret or flw_pub)

    pesapal_key = str(eff.get("pesapal_consumer_key") or "").strip()
    pesapal_secret = str(eff.get("pesapal_consumer_secret") or "").strip()
    pesapal_ready = bool(pesapal_key and pesapal_secret)

    flexipay_code = str(eff.get("flexipay_merchant_code") or "").strip()
    flexipay_client = str(eff.get("flexipay_client_id") or "").strip()
    flexipay_secret = str(eff.get("flexipay_client_secret") or "").strip()
    flexipay_ready = bool((flexipay_client and flexipay_secret) or flexipay_code)

    ext_link = str(eff.get("payment_gateway_link") or "").strip()
    ext_ready = bool(eff.get("payment_gateway_configured") and ext_link)

    wire_configured = _is_nonempty(eff.get("bank_wire_details"))
    momo_configured = _is_nonempty(eff.get("momo_merchant_code")) or _is_nonempty(eff.get("airtel_merchant_code"))
    allow_pay_on_arrival = bool(eff.get("allow_pay_on_arrival", False))

    sandbox_enabled = (
        (global_settings.ENVIRONMENT or "local").strip().lower() == "local"
        or os.getenv("HOTEL_PAYMENT_SANDBOX", "").strip().lower() == "true"
    )

    gateways = {
        "stripe": {
            "label": "Stripe Checkout (Cards / Apple Pay)",
            "configured": stripe_ready,
            "publishable_key_set": bool(stripe_pub),
            "requires_manual_proof": False,
        },
        "flutterwave": {
            "label": "Flutterwave East Africa (Cards / MoMo / Bank)",
            "configured": flw_ready,
            "live_api": bool(flw_secret),
            "requires_manual_proof": False,
        },
        "pesapal": {
            "label": "Pesapal Uganda v3 (Visa / MC / MoMo / Airtel)",
            "configured": pesapal_ready,
            "requires_manual_proof": False,
        },
        "stanbic_flexipay": {
            "label": "Stanbic FlexiPay Uganda",
            "configured": flexipay_ready,
            "requires_manual_proof": not (flexipay_client and flexipay_secret),
        },
        "external_bank_link": {
            "label": "External Bank / Hosted Payment URL",
            "configured": ext_ready,
            "checkout_url": ext_link if ext_ready else None,
            "requires_manual_proof": True,
        },
    }

    preferred_online = next(
        (key for key in ("stripe", "flutterwave", "pesapal", "stanbic_flexipay", "external_bank_link") if gateways[key]["configured"]),
        None,
    )

    return {
        "gateways": gateways,
        "preferred_online_gateway": preferred_online,
        "any_online_gateway": preferred_online is not None,
        "bank_wire_configured": wire_configured,
        "momo_merchant_configured": momo_configured,
        "allow_pay_on_arrival": allow_pay_on_arrival,
        "sandbox_enabled": sandbox_enabled,
    }


class HotelPaymentGatewayAdapter:
    """Create hosted payment sessions and verify webhook callbacks for hotel stays."""

    @classmethod
    async def create_hosted_link(
        cls,
        *,
        eff: dict[str, Any],
        property_id: str,
        property_slug: str,
        stay_ref: str,
        link_id: str,
        payment_kind: str,
        amount_usd: float,
        amount_ugx: float,
        guest_name: str,
        guest_email: str | None,
        guest_phone: str | None,
        public_base_url: str,
        requested_gateway: str | None = None,
    ) -> HostedLinkResult:
        caps = build_hotel_payment_capabilities(eff)
        gateways = caps["gateways"]
        base_clean = public_base_url.rstrip("/")
        guest_return_url = (
            f"{base_clean}/hotel/{property_slug}/guest?ref={urllib.parse.quote(stay_ref)}&payment=submitted&link_id={urllib.parse.quote(link_id)}"
        )
        checkout_fallback_url = (
            f"{base_clean}/hotel/{property_slug}/checkout?property_id={urllib.parse.quote(property_id)}"
            f"&ref={urllib.parse.quote(stay_ref)}&amount={amount_usd:.2f}&kind={urllib.parse.quote(payment_kind)}"
        )

        target = (requested_gateway or "auto").strip().lower()
        if target in ("auto", ""):
            vendor = str(eff.get("payment_gateway_vendor") or "").strip().lower()
            if "stripe" in vendor and gateways["stripe"]["configured"]:
                target = "stripe"
            elif "flutterwave" in vendor and gateways["flutterwave"]["configured"]:
                target = "flutterwave"
            elif "pesapal" in vendor and gateways["pesapal"]["configured"]:
                target = "pesapal"
            elif "flexipay" in vendor and gateways["stanbic_flexipay"]["configured"]:
                target = "stanbic_flexipay"
            elif "external" in vendor and gateways["external_bank_link"]["configured"]:
                target = "external_bank_link"
            else:
                target = caps["preferred_online_gateway"] or "unconfigured"

        if target == "stripe" and gateways["stripe"]["configured"]:
            return await cls._create_stripe_link(
                eff=eff,
                property_id=property_id,
                property_slug=property_slug,
                stay_ref=stay_ref,
                link_id=link_id,
                payment_kind=payment_kind,
                amount_usd=amount_usd,
                guest_email=guest_email,
                return_url=guest_return_url,
                cancel_url=checkout_fallback_url,
            )

        if target == "flutterwave" and gateways["flutterwave"]["configured"]:
            return await cls._create_flutterwave_link(
                eff=eff,
                property_id=property_id,
                stay_ref=stay_ref,
                link_id=link_id,
                payment_kind=payment_kind,
                amount_usd=amount_usd,
                guest_name=guest_name,
                guest_email=guest_email,
                guest_phone=guest_phone,
                redirect_url=guest_return_url,
            )

        if target == "pesapal" and gateways["pesapal"]["configured"]:
            return await cls._create_pesapal_link(
                eff=eff,
                property_id=property_id,
                stay_ref=stay_ref,
                link_id=link_id,
                payment_kind=payment_kind,
                amount_usd=amount_usd,
                guest_name=guest_name,
                guest_email=guest_email,
                guest_phone=guest_phone,
                callback_url=guest_return_url,
            )

        if target == "stanbic_flexipay" and gateways["stanbic_flexipay"]["configured"]:
            return await cls._create_flexipay_link(
                eff=eff,
                property_id=property_id,
                stay_ref=stay_ref,
                link_id=link_id,
                payment_kind=payment_kind,
                amount_usd=amount_usd,
                amount_ugx=amount_ugx,
                guest_name=guest_name,
                guest_phone=guest_phone,
                callback_url=guest_return_url,
            )

        if target == "external_bank_link" and gateways["external_bank_link"]["configured"]:
            raw_link = str(eff.get("payment_gateway_link") or "").strip()
            sep = "&" if "?" in raw_link else "?"
            enriched = f"{raw_link}{sep}ref={urllib.parse.quote(stay_ref)}&amount={amount_usd:.2f}&kind={urllib.parse.quote(payment_kind)}"
            return HostedLinkResult(
                configured=True,
                gateway_vendor="external_bank_link",
                checkout_url=enriched,
                gateway_session_id=link_id,
                requires_manual_proof=True,
                message="External hosted bank/merchant link generated. Guest submits transfer reference for Ops verification.",
            )

        return HostedLinkResult(
            configured=False,
            gateway_vendor="bank_wire_and_momo",
            checkout_url=checkout_fallback_url,
            gateway_session_id=None,
            requires_manual_proof=True,
            message="No online card/API gateway keys configured yet. Direct guest to Bank Wire or Mobile Money instructions + proof submission.",
        )

    @classmethod
    async def _create_stripe_link(
        cls,
        *,
        eff: dict[str, Any],
        property_id: str,
        property_slug: str,
        stay_ref: str,
        link_id: str,
        payment_kind: str,
        amount_usd: float,
        guest_email: str | None,
        return_url: str,
        cancel_url: str,
    ) -> HostedLinkResult:
        global_settings = get_settings()
        secret = str(eff.get("stripe_secret_key") or getattr(global_settings, "STRIPE_API_KEY", "") or "").strip()
        if not secret:
            return HostedLinkResult(
                configured=False,
                gateway_vendor="stripe",
                checkout_url=cancel_url,
                gateway_session_id=None,
                requires_manual_proof=True,
                message="Stripe Secret Key is not configured.",
            )
        amount_cents = max(100, int(round(amount_usd * 100)))
        kind_label = payment_kind.replace("_", " ").title()
        prop_name = eff.get("property_name") or property_slug
        try:
            session_obj = stripe.checkout.Session.create(
                api_key=secret,
                mode="payment",
                customer_email=guest_email or None,
                line_items=[
                    {
                        "quantity": 1,
                        "price_data": {
                            "currency": "usd",
                            "unit_amount": amount_cents,
                            "product_data": {
                                "name": f"{prop_name} — {kind_label} ({stay_ref})",
                            },
                        },
                    }
                ],
                metadata={
                    "domain": "hotel",
                    "property_id": property_id,
                    "stay_ref": stay_ref,
                    "payment_link_id": link_id,
                    "payment_kind": payment_kind,
                },
                success_url=return_url,
                cancel_url=cancel_url,
                idempotency_key=f"hotel:{property_id}:{stay_ref}:{link_id}",
            )
            return HostedLinkResult(
                configured=True,
                gateway_vendor="stripe",
                checkout_url=str(session_obj.url),
                gateway_session_id=str(session_obj.id),
                requires_manual_proof=False,
                message="Stripe Checkout session created.",
            )
        except Exception as exc:
            logger.warning("Stripe checkout creation failed for %s: %s", stay_ref, exc)
            return HostedLinkResult(
                configured=False,
                gateway_vendor="stripe",
                checkout_url=cancel_url,
                gateway_session_id=None,
                requires_manual_proof=True,
                message=f"Stripe gateway unavailable ({exc}); use Bank Wire or Mobile Money instead.",
            )

    @classmethod
    async def _create_flutterwave_link(
        cls,
        *,
        eff: dict[str, Any],
        property_id: str,
        stay_ref: str,
        link_id: str,
        payment_kind: str,
        amount_usd: float,
        guest_name: str,
        guest_email: str | None,
        guest_phone: str | None,
        redirect_url: str,
    ) -> HostedLinkResult:
        secret = str(eff.get("flutterwave_secret_key") or "").strip()
        if not secret:
            return HostedLinkResult(
                configured=False,
                gateway_vendor="flutterwave",
                checkout_url=None,
                gateway_session_id=None,
                requires_manual_proof=True,
                message="Flutterwave Secret Key is missing in Property Settings.",
            )
        payload = {
            "tx_ref": link_id,
            "amount": round(amount_usd, 2),
            "currency": "USD",
            "redirect_url": redirect_url,
            "payment_options": "card,mobilemoneyuganda,banktransfer",
            "customer": {
                "email": guest_email or "guest@khotels.ug",
                "phonenumber": guest_phone or "",
                "name": guest_name or "Valued Guest",
            },
            "meta": {
                "domain": "hotel",
                "property_id": property_id,
                "stay_ref": stay_ref,
                "payment_link_id": link_id,
                "payment_kind": payment_kind,
            },
            "customizations": {
                "title": eff.get("property_name") or "Hotel Reservation Settlement",
                "description": f"{payment_kind.replace('_', ' ').title()} for {stay_ref}",
            },
        }
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.post(
                    "https://api.flutterwave.com/v3/payments",
                    headers={"Authorization": f"Bearer {secret}", "Content-Type": "application/json"},
                    json=payload,
                )
            data = resp.json() if resp.content else {}
            link_url = ((data.get("data") or {}).get("link") or "").strip()
            if resp.is_success and link_url:
                return HostedLinkResult(
                    configured=True,
                    gateway_vendor="flutterwave",
                    checkout_url=link_url,
                    gateway_session_id=link_id,
                    requires_manual_proof=False,
                    message="Flutterwave Standard payment link generated.",
                )
            err = data.get("message") or f"HTTP {resp.status_code}"
            raise RuntimeError(str(err))
        except Exception as exc:
            logger.warning("Flutterwave checkout creation failed for %s: %s", stay_ref, exc)
            return HostedLinkResult(
                configured=False,
                gateway_vendor="flutterwave",
                checkout_url=None,
                gateway_session_id=None,
                requires_manual_proof=True,
                message=f"Flutterwave link error ({exc}); use Bank Wire or Mobile Money instead.",
            )

    @classmethod
    async def _create_pesapal_link(
        cls,
        *,
        eff: dict[str, Any],
        property_id: str,
        stay_ref: str,
        link_id: str,
        payment_kind: str,
        amount_usd: float,
        guest_name: str,
        guest_email: str | None,
        guest_phone: str | None,
        callback_url: str,
    ) -> HostedLinkResult:
        consumer_key = str(eff.get("pesapal_consumer_key") or "").strip()
        consumer_secret = str(eff.get("pesapal_consumer_secret") or "").strip()
        ipn_id = str(eff.get("pesapal_ipn_id") or "").strip()
        if not (consumer_key and consumer_secret):
            return HostedLinkResult(
                configured=False,
                gateway_vendor="pesapal",
                checkout_url=None,
                gateway_session_id=None,
                requires_manual_proof=True,
                message="Pesapal Consumer Key/Secret are not configured in Property Settings.",
            )
        base = "https://pay.pesapal.com/v3/api"
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                auth_resp = await client.post(
                    f"{base}/Auth/RequestToken",
                    json={"consumer_key": consumer_key, "consumer_secret": consumer_secret},
                )
                auth_data = auth_resp.json() if auth_resp.content else {}
                token = str(auth_data.get("token") or "").strip()
                if not auth_resp.is_success or not token:
                    raise RuntimeError(auth_data.get("error", {}).get("message") or f"Auth HTTP {auth_resp.status_code}")

                order_payload: dict[str, Any] = {
                    "id": link_id,
                    "currency": "USD",
                    "amount": round(amount_usd, 2),
                    "description": f"{eff.get('property_name') or property_id} {payment_kind} ({stay_ref})",
                    "callback_url": callback_url,
                    "billing_address": {
                        "email_address": guest_email or "guest@khotels.ug",
                        "phone_number": guest_phone or "",
                        "first_name": (guest_name or "Guest").split(" ")[0],
                        "last_name": " ".join((guest_name or "Guest").split(" ")[1:]) or "Guest",
                    },
                }
                if ipn_id:
                    order_payload["notification_id"] = ipn_id

                order_resp = await client.post(
                    f"{base}/Transactions/SubmitOrderRequest",
                    headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
                    json=order_payload,
                )
                order_data = order_resp.json() if order_resp.content else {}
                redirect_url = str(order_data.get("redirect_url") or "").strip()
                tracking_id = str(order_data.get("order_tracking_id") or link_id).strip()
                if order_resp.is_success and redirect_url:
                    return HostedLinkResult(
                        configured=True,
                        gateway_vendor="pesapal",
                        checkout_url=redirect_url,
                        gateway_session_id=tracking_id,
                        requires_manual_proof=False,
                        message="Pesapal v3 hosted checkout URL generated.",
                    )
                raise RuntimeError(str(order_data.get("error") or f"Order HTTP {order_resp.status_code}"))
        except Exception as exc:
            logger.warning("Pesapal order creation failed for %s: %s", stay_ref, exc)
            return HostedLinkResult(
                configured=False,
                gateway_vendor="pesapal",
                checkout_url=None,
                gateway_session_id=None,
                requires_manual_proof=True,
                message=f"Pesapal gateway unavailable ({exc}); use Bank Wire or Mobile Money instead.",
            )

    @classmethod
    async def _create_flexipay_link(
        cls,
        *,
        eff: dict[str, Any],
        property_id: str,
        stay_ref: str,
        link_id: str,
        payment_kind: str,
        amount_usd: float,
        amount_ugx: float,
        guest_name: str,
        guest_phone: str | None,
        callback_url: str,
    ) -> HostedLinkResult:
        merchant_code = str(eff.get("flexipay_merchant_code") or "").strip()
        client_id = str(eff.get("flexipay_client_id") or "").strip()
        client_secret = str(eff.get("flexipay_client_secret") or "").strip()
        ext_link = str(eff.get("payment_gateway_link") or "").strip()
        if client_id and client_secret and merchant_code and ext_link and "flexipay" in ext_link.lower():
            sep = "&" if "?" in ext_link else "?"
            url = (
                f"{ext_link}{sep}merchant={urllib.parse.quote(merchant_code)}"
                f"&ref={urllib.parse.quote(stay_ref)}&tx={urllib.parse.quote(link_id)}&amount_ugx={int(round(amount_ugx))}"
            )
            return HostedLinkResult(
                configured=True,
                gateway_vendor="stanbic_flexipay",
                checkout_url=url,
                gateway_session_id=link_id,
                requires_manual_proof=False,
                message="Stanbic FlexiPay payment link generated.",
            )
        if merchant_code:
            return HostedLinkResult(
                configured=True,
                gateway_vendor="stanbic_flexipay",
                checkout_url=ext_link or callback_url,
                gateway_session_id=link_id,
                requires_manual_proof=True,
                message=f"Stanbic FlexiPay Merchant Code {merchant_code} ready. Guest pays UGX {int(round(amount_ugx)):,} and submits FlexiPay ref.",
            )
        return HostedLinkResult(
            configured=False,
            gateway_vendor="stanbic_flexipay",
            checkout_url=None,
            gateway_session_id=None,
            requires_manual_proof=True,
            message="Stanbic FlexiPay credentials not configured.",
        )

    @staticmethod
    def verify_flutterwave_signature(header_hash: str | None, expected_hash: str | None) -> bool:
        if not header_hash or not expected_hash:
            return False
        return hmac.compare_digest(header_hash.strip(), expected_hash.strip())

    @staticmethod
    def parse_stripe_hotel_event(payload: bytes, sig_header: str, secret: str) -> dict[str, Any]:
        """Verify Stripe signature using a property-level or platform webhook secret."""
        try:
            event = stripe.Webhook.construct_event(payload, sig_header, secret)
        except Exception as exc:
            raise ValueError(f"invalid Stripe webhook signature: {exc}") from exc
        event_dict = event.to_dict() if hasattr(event, "to_dict") else json.loads(payload)
        if event_dict.get("type") != "checkout.session.completed":
            raise ValueError(f"unsupported Stripe event type: {event_dict.get('type')}")
        session_obj = (event_dict.get("data") or {}).get("object") or {}
        meta = session_obj.get("metadata") or {}
        return {
            "event_id": str(event_dict.get("id") or ""),
            "checkout_session_id": str(session_obj.get("id") or ""),
            "amount_usd": round(float(session_obj.get("amount_total") or 0) / 100.0, 2),
            "currency": str(session_obj.get("currency") or "usd").upper(),
            "metadata": meta,
        }
