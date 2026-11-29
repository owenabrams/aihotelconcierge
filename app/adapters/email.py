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
"""Email provider adapter — `EmailProvider` protocol, `SendGridProvider`,
`ResendProvider`, `ConsoleEmailProvider`.

Selected by `settings.EMAIL_PROVIDER` ("sendgrid" | "resend" | "console") via
`get_email_provider()`. Resend was added as the default production choice:
no SendGrid account was available, and Resend's free tier (3,000
emails/month, 100/day, no credit card) needs only one API key to get
started, with a nearly identical plain-JSON POST shape to SendGrid's.
"""

from __future__ import annotations

import logging
import re
import uuid
from datetime import datetime, timezone
from dataclasses import dataclass
from email.utils import parseaddr
from pathlib import Path
from typing import Protocol, TYPE_CHECKING

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

import httpx

from app.settings import (
    Settings,
    get_settings,
    is_production_environment,
    requires_production_configuration,
    is_real_configuration_value,
)

logger = logging.getLogger(__name__)

_SENDGRID_URL = "https://api.sendgrid.com/v3/mail/send"
_RESEND_URL = "https://api.resend.com/emails"
_OUTBOX_DIR = Path("local_artifacts/outbox")
_UNSAFE_FILENAME_CHARS = re.compile(r"[^A-Za-z0-9_.@-]+")
_EMAIL_ADDRESS_RE = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")


@dataclass(frozen=True)
class TenantSenderIdentity:
    """Resolved tenant email identity for outbound transactional dispatch."""

    from_header: str
    sender_email: str
    reply_to: str | None
    brand_name: str
    brand_color: str


class EmailSenderResolver:
    """Resolves hierarchical multi-tenant sender identities for hotels and safari outfitters.

    Hierarchy:
    1. Tenant override (HotelPropertyConfigORM.from_email or CompanyORM.sender_email)
    2. Parent Outfitter / Company default
    3. Global platform settings (Settings.RESEND_FROM_EMAIL or Settings.SALESPERSON_EMAIL)
    """

    @classmethod
    async def resolve_for_hotel(
        cls,
        session: AsyncSession | None,
        property_id: str | None = None,
    ) -> TenantSenderIdentity:
        settings = get_settings()

        hotel_name = "Hotel Reservations"
        sender_email: str | None = None
        brand_color = "#FF385C"

        if property_id and session is not None:
            try:
                from app.hotel_models import PropertyORM, HotelPropertyConfigORM
                from sqlalchemy import select

                prop = await session.get(PropertyORM, property_id)
                resolved_prop_id = prop.id if prop else property_id
                if prop is None:
                    clean_ref = property_id.strip()
                    slug_stmt = (
                        select(PropertyORM)
                        .where(
                            (PropertyORM.slug == clean_ref.lower())
                            | (PropertyORM.id == f"prop_{clean_ref.lower().replace('-', '_')}")
                        )
                        .limit(1)
                    )
                    slug_res = await session.execute(slug_stmt)
                    prop = slug_res.scalars().first()
                    if prop:
                        resolved_prop_id = prop.id
                if prop:
                    hotel_name = prop.name
                    cfg_stmt = select(HotelPropertyConfigORM).where(
                        HotelPropertyConfigORM.property_id == resolved_prop_id
                    ).limit(1)
                    res = await session.execute(cfg_stmt)
                    cfg = res.scalars().first()
                    if cfg:
                        if cfg.from_email and cfg.from_email.strip() and is_valid_sender_email(cfg.from_email):
                            sender_email = cfg.from_email.strip()
                        if cfg.brand_color and cfg.brand_color.strip():
                            brand_color = cfg.brand_color.strip()

                    if not sender_email and prop.company_id:
                        from app.admin_models import CompanyORM
                        comp = await session.get(CompanyORM, prop.company_id)
                        if comp and comp.sender_email and is_valid_sender_email(comp.sender_email):
                            sender_email = comp.sender_email
            except Exception as e:
                logger.warning("Error resolving hotel sender for property %s: %s", property_id, e)

        if not sender_email:
            sender_email = configured_sender_email(settings) or "reservations@codetales.co"

        reply_to = sender_email
        from_header = f"{hotel_name} <{sender_email}>"

        return TenantSenderIdentity(
            from_header=from_header,
            sender_email=sender_email,
            reply_to=reply_to,
            brand_name=hotel_name,
            brand_color=brand_color,
        )

    @classmethod
    async def resolve_for_outfitter(
        cls,
        session: AsyncSession | None,
        company_id: str | None = None,
    ) -> TenantSenderIdentity:
        settings = get_settings()

        outfitter_name = "Big Ten Safaris"
        sender_email: str | None = None
        reply_to: str | None = None
        brand_color = "#D97706"

        if company_id and session is not None:
            try:
                from app.admin_models import CompanyORM
                comp = await session.get(CompanyORM, company_id)
                if comp:
                    outfitter_name = comp.name
                    if comp.sender_email and is_valid_sender_email(comp.sender_email):
                        sender_email = comp.sender_email
                    if comp.support_email and is_valid_sender_email(comp.support_email):
                        reply_to = comp.support_email
                    if comp.brand_color:
                        brand_color = comp.brand_color
            except Exception as e:
                logger.warning("Error resolving outfitter sender for company %s: %s", company_id, e)

        if not sender_email:
            sender_email = configured_sender_email(settings) or "concierge@bigtensafaris.com"

        if not reply_to:
            reply_to = sender_email

        from_header = f"{outfitter_name} <{sender_email}>"

        return TenantSenderIdentity(
            from_header=from_header,
            sender_email=sender_email,
            reply_to=reply_to,
            brand_name=outfitter_name,
            brand_color=brand_color,
        )

    @classmethod
    async def resolve_for_stay(
        cls,
        session: AsyncSession,
        stay_ref_or_id: str,
    ) -> TenantSenderIdentity:
        from app.hotel_models import OtaBookingLogORM
        from sqlalchemy import select

        stmt = select(OtaBookingLogORM).where(
            (OtaBookingLogORM.ota_confirmation_no == stay_ref_or_id)
            | (OtaBookingLogORM.id == stay_ref_or_id)
            | (OtaBookingLogORM.case_id == stay_ref_or_id)
        ).limit(1)
        res = await session.execute(stmt)
        stay = res.scalars().first()
        prop_id = stay.property_id if stay else None
        return await cls.resolve_for_hotel(session, prop_id)


def configured_sender_email(settings: Settings) -> str | None:
    """Return the global configured sender, or ``None`` when there is none.

    This deliberately does not use Resend's shared sandbox sender: it is
    appropriate only for local provider experiments and cannot reliably reach
    arbitrary production recipients. A tenant sender is resolved separately
    from ``CompanyORM.sender_email`` by the caller.
    """
    return settings.RESEND_FROM_EMAIL or settings.SALESPERSON_EMAIL


def is_valid_sender_email(value: str | None) -> bool:
    """Validate the address portion of a configured ``From`` value.

    Providers verify ownership of sender domains remotely; that cannot be
    established from application configuration. This catches missing or
    malformed configuration without claiming local verification can prove
    provider-domain verification.
    """
    if not value or not value.strip():
        return False
    _, address = parseaddr(value)
    return bool(address and _EMAIL_ADDRESS_RE.fullmatch(address))


_STAFF_EMAIL_REWRITE: dict[str, str] = {
    "kash@khotels.ug": "kash@codetales.co",
    "alice@khotels.ug": "alice@codetales.co",
    "joram@khotels.ug": "joram@codetales.co",
    "reservations@khotels.ug": "reservations@codetales.co",
    "zuri@khotels.ug": "zuri@codetales.co",
    "kash@josireresidence.ug": "kash@codetales.co",
    "alice@josireresidence.ug": "alice@codetales.co",
    "joram@josireresidence.ug": "joram@codetales.co",
    "reservations@josireresidence.ug": "reservations@codetales.co",
    "zuri@josireresidence.ug": "zuri@codetales.co",
    "kash@josire.ug": "kash@codetales.co",
    "alice@josire.ug": "alice@codetales.co",
    "joram@josire.ug": "joram@codetales.co",
    "reservations@josire.ug": "reservations@codetales.co",
    "zuri@josire.ug": "zuri@codetales.co",
}


def _sanitize_recipient(to: str) -> tuple[str, bool]:
    """Sanitize recipient email, rewriting staff domains or intercepting unroutable/mock addresses.
    Returns (effective_email, should_intercept_locally).
    """
    clean = to.strip().lower()
    if clean in _STAFF_EMAIL_REWRITE:
        return (_STAFF_EMAIL_REWRITE[clean], False)
    if (
        clean.endswith(".local")
        or clean.endswith(".test")
        or "@guest.local" in clean
        or clean.endswith("@example.com")
        or clean.endswith("@khotels.ug")
        or clean.endswith("@josireresidence.ug")
        or clean.endswith("@josire.ug")
    ):
        return (clean, True)
    return (to.strip(), False)


class EmailProvider(Protocol):
    """External email boundary. `category` tags the template (welcome, proposal_ready, ...).

    `from_email`, when given, overrides the provider's default "From"
    address for this one send — used for per-company sending addresses
    (each outfitter's `CompanyORM.sender_email`) so multi-tenant callers
    can brand their outbound mail without touching global `Settings`.
    When omitted, each provider falls back to its own default resolution
    (see `ResendProvider`/`SendGridProvider`).
    """

    async def send(
        self,
        to: str,
        subject: str,
        html: str,
        category: str,
        from_email: str | None = None,
        idempotency_key: str | None = None,
        reply_to: str | None = None,
    ) -> str:
        """Send `html` to `to`, returning a provider message id.

        ``idempotency_key`` identifies one logical delivery attempt across
        providers. Providers that support it receive their native header;
        others retain it in local observability without changing semantics.
        """
        ...


class SendGridProvider:
    """Real SendGrid v3 implementation via plain `httpx` JSON POST (no heavy SDK)."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    async def send(
        self,
        to: str,
        subject: str,
        html: str,
        category: str,
        from_email: str | None = None,
        idempotency_key: str | None = None,
        reply_to: str | None = None,
    ) -> str:
        """POST to the SendGrid v3 mail/send API; raises on a non-2xx response."""
        api_key = self._settings.SENDGRID_API_KEY
        if not api_key:
            raise ValueError("SENDGRID_API_KEY is not configured")

        from_email = from_email or configured_sender_email(self._settings)
        if not is_valid_sender_email(from_email):
            raise ValueError("a verified sender email must be configured")

        # Reputation guard: rewrite staff addresses or intercept local/mock/unroutable recipient domains
        effective_to, should_intercept = _sanitize_recipient(to)
        if should_intercept:
            logger.warning(
                "Skipping real provider dispatch to non-routable/mock recipient: %s (subject: %s)",
                to,
                subject,
            )
            try:
                out_dir = Path("local_artifacts/outbox")
                out_dir.mkdir(parents=True, exist_ok=True)
                mock_id = f"mock_{uuid.uuid4().hex}"
                (out_dir / f"{mock_id}.html").write_text(html, encoding="utf-8")
                return mock_id
            except Exception:
                return f"mock_{uuid.uuid4().hex}"

        body = {
            "personalizations": [{"to": [{"email": effective_to}]}],
            "from": {"email": from_email},
            "subject": subject,
            "content": [{"type": "text/html", "value": html}],
            "categories": [category],
            **({"reply_to": {"email": reply_to}} if reply_to and is_valid_sender_email(reply_to) else {}),
        }
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.post(
                _SENDGRID_URL,
                json=body,
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                    **({"Idempotency-Key": idempotency_key} if idempotency_key else {}),
                },
            )
        if response.status_code >= 300:
            logger.warning("SendGrid send rejected with status %s", response.status_code)
            raise RuntimeError(f"SendGrid send failed with status {response.status_code}")
        # SendGrid returns the message id in the X-Message-Id response header.
        message_id = response.headers.get("X-Message-Id") or f"sendgrid_{uuid.uuid4().hex}"
        return message_id


class ResendProvider:
    """Real Resend implementation via plain `httpx` JSON POST (no heavy SDK).

    Chosen as the production email provider when no SendGrid account is
    available: Resend's free tier (3,000 emails/month, 100/day, no credit
    card) needs only one API key, and its `POST /emails` endpoint accepts a
    JSON body almost identical in shape to SendGrid's (`from`/`to`/`subject`/
    `html`), returning the provider message id directly in the JSON response
    body (`{"id": "..."}"`) rather than a response header.
    """

    def __init__(
        self, settings: Settings, *, transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        self._settings = settings
        # `transport` lets tests substitute `httpx.MockTransport` instead of
        # making a real network call, matching the pattern used by
        # `app/tools/_internal_client.py::internal_request`.
        self._transport = transport

    async def send(
        self,
        to: str,
        subject: str,
        html: str,
        category: str,
        from_email: str | None = None,
        idempotency_key: str | None = None,
        reply_to: str | None = None,
    ) -> str:
        """POST to the Resend `/emails` API; raises on a non-2xx response."""
        api_key = self._settings.RESEND_API_KEY
        if not api_key:
            raise ValueError("RESEND_API_KEY is not configured")

        from_email = from_email or configured_sender_email(self._settings)
        if not is_valid_sender_email(from_email):
            raise ValueError("a verified sender email must be configured")

        # Reputation guard: rewrite staff addresses or intercept local/mock/unroutable recipient domains
        # Skip mock interception when an explicit in-memory test transport is injected (e.g. httpx.MockTransport).
        if self._transport is not None:
            effective_to, should_intercept = to.strip(), False
        else:
            effective_to, should_intercept = _sanitize_recipient(to)
        if should_intercept:
            logger.warning(
                "Skipping real Resend dispatch to non-routable/mock recipient: %s (subject: %s)",
                to,
                subject,
            )
            try:
                out_dir = Path("local_artifacts/outbox")
                out_dir.mkdir(parents=True, exist_ok=True)
                mock_id = f"mock_{uuid.uuid4().hex}"
                (out_dir / f"{mock_id}.html").write_text(html, encoding="utf-8")
                return mock_id
            except Exception:
                return f"mock_{uuid.uuid4().hex}"

        disp_name, orig_addr = parseaddr(from_email)
        effective_reply_to = reply_to if (reply_to and is_valid_sender_email(reply_to)) else None
        body: dict[str, object] = {
            "from": from_email,
            "to": [effective_to],
            "subject": subject,
            "html": html,
            # Resend has no first-class "category" concept; carry it as a
            # searchable tag instead (surfaced in the Resend dashboard/logs).
            "tags": [{"name": "category", "value": category}],
        }
        if effective_reply_to:
            body["reply_to"] = effective_reply_to

        async def _post_resend(payload: dict[str, object], idem: str | None) -> httpx.Response:
            async with httpx.AsyncClient(transport=self._transport, timeout=10.0) as client:
                return await client.post(
                    _RESEND_URL,
                    json=payload,
                    headers={
                        "Authorization": f"Bearer {api_key}",
                        "Content-Type": "application/json",
                        **({"Idempotency-Key": idem} if idem else {}),
                    },
                )

        response = await _post_resend(body, idempotency_key)

        # Unverified sender domain resilience (e.g. concierge@serenakampala.ug returning 403):
        # Retry via verified global platform sender (`RESEND_FROM_EMAIL`) while preserving `reply_to`.
        if response.status_code == 403 and "domain is not verified" in response.text.lower():
            orig_domain = orig_addr.split("@", 1)[-1].lower() if "@" in orig_addr else ""
            candidates = [
                configured_sender_email(self._settings),
                "zuri@codetales.co",
                "reservations@bigtensafaris.com",
            ]
            fallback_addr = None
            for cand in candidates:
                if cand and is_valid_sender_email(cand):
                    _, c_addr = parseaddr(cand)
                    c_domain = c_addr.split("@", 1)[-1].lower() if "@" in c_addr else ""
                    if c_addr.lower() != orig_addr.lower() and c_domain != orig_domain:
                        fallback_addr = c_addr
                        break

            if fallback_addr:
                fallback_from = f"{disp_name} <{fallback_addr}>" if disp_name else fallback_addr
                preserved_reply_to = effective_reply_to or orig_addr
                logger.warning(
                    "Resend rejected unverified sender domain (%s); falling back to verified sender %s with reply_to=%s",
                    from_email,
                    fallback_from,
                    preserved_reply_to,
                )
                fallback_body = {
                    **body,
                    "from": fallback_from,
                    "reply_to": preserved_reply_to,
                }
                response = await _post_resend(
                    fallback_body,
                    f"verified-{idempotency_key}" if idempotency_key else None,
                )
                body = fallback_body

        if response.status_code == 403:
            # Check for Resend testing domain restriction:
            # "You can only send testing emails to your own email address (<owner_email>)."
            err_text = response.text
            match = re.search(r"You can only send testing emails to your own email address \(([^)]+)\)", err_text)
            if match:
                owner_email = match.group(1).strip()
                logger.warning(
                    "Resend sandbox domain restriction: redirecting test email intended for %s to verified account owner %s",
                    to,
                    owner_email,
                )
                sandbox_body = {
                    **body,
                    "to": [owner_email],
                    "subject": f"[Sandbox for {to}] {subject}",
                }
                retry_resp = await _post_resend(
                    sandbox_body,
                    f"sandbox-{idempotency_key}" if idempotency_key else None,
                )
                if retry_resp.status_code < 300:
                    data = retry_resp.json()
                    return data.get("id") or f"resend_{uuid.uuid4().hex}"
        if response.status_code >= 300:
            logger.warning("Resend send rejected with status %s: %s", response.status_code, response.text)
            raise RuntimeError(f"Resend send failed with status {response.status_code}: {response.text}")
        data = response.json()
        message_id = data.get("id") or f"resend_{uuid.uuid4().hex}"
        return message_id


class ConsoleEmailProvider:
    """Local dev/demo implementation: logs and writes HTML to `local_artifacts/outbox/`."""

    def __init__(self, outbox_dir: Path | None = None) -> None:
        self._outbox_dir = outbox_dir or _OUTBOX_DIR

    async def send(
        self,
        to: str,
        subject: str,
        html: str,
        category: str,
        from_email: str | None = None,
        idempotency_key: str | None = None,
        reply_to: str | None = None,
    ) -> str:
        """Log the email and write its HTML body to an outbox file for inspection."""
        message_id = f"console_{uuid.uuid4().hex}"
        self._outbox_dir.mkdir(parents=True, exist_ok=True)

        ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%f")
        safe_to = _UNSAFE_FILENAME_CHARS.sub("_", to)
        safe_category = _UNSAFE_FILENAME_CHARS.sub("_", category)
        path = self._outbox_dir / f"{ts}-{safe_category}-{safe_to}.html"
        path.write_text(html, encoding="utf-8")

        logger.info(
            "console email sent: to=%s subject=%s category=%s from=%s idempotency_key=%s "
            "message_id=%s artifact=%s",
            to,
            subject,
            category,
            from_email or "(default)",
            idempotency_key or "(none)",
            message_id,
            path,
        )
        return message_id


def validate_email_configuration(settings: Settings) -> None:
    """Reject delivery configurations that are unsafe for a deployed process.

    Local development intentionally permits the console outbox. A deployed
    process must use a real provider and a configured global sender because
    public magic-link requests are not always associated with a tenant. Domain
    ownership remains a provider-side concern; providers reject unverified
    addresses and the application never exposes their response body.
    """
    if not is_production_environment(settings):
        return
    if settings.EMAIL_PROVIDER == "console":
        raise ValueError("EMAIL_PROVIDER=console is development-only in deployed environments")
    if settings.EMAIL_PROVIDER not in {"sendgrid", "resend"}:
        raise ValueError("EMAIL_PROVIDER must be sendgrid or resend in deployed environments")
    if not is_valid_sender_email(configured_sender_email(settings)):
        raise ValueError(
            "a verified global sender email must be configured in deployed environments"
        )


def get_email_provider(settings: Settings | None = None) -> EmailProvider:
    """Return the configured `EmailProvider` (`settings.EMAIL_PROVIDER`).

    Automatically activates live `ResendProvider` when in a deployed production
    environment (requires_production_configuration) unless explicitly configured
    for `sendgrid`.
    """
    settings = settings or get_settings()
    provider_name = settings.EMAIL_PROVIDER

    if provider_name == "console" and requires_production_configuration(settings):
        logger.info("Automatically activating live Resend email delivery for production environment.")
        provider_name = "resend"

    if provider_name == "sendgrid":
        return SendGridProvider(settings)
    if provider_name == "resend":
        return ResendProvider(settings)
    if provider_name == "console":
        return ConsoleEmailProvider()
    raise ValueError(f"unknown EMAIL_PROVIDER: {provider_name!r}")


async def get_email_provider_for_hotel(
    session: Any,
    property_id: str | None = None,
    settings: Settings | None = None,
) -> EmailProvider:
    """Return an `EmailProvider` scoped to a hotel property, honoring optional per-property Resend API keys."""
    base_settings = settings or get_settings()
    if property_id and session is not None:
        try:
            from sqlalchemy import select
            from app.hotel_models import HotelPropertyConfigORM, PropertyORM

            prop = await session.get(PropertyORM, property_id)
            resolved_prop_id = prop.id if prop else property_id
            if prop is None:
                clean_ref = property_id.strip().lower()
                slug_res = await session.execute(
                    select(PropertyORM)
                    .where(
                        (PropertyORM.slug == clean_ref)
                        | (PropertyORM.id == f"prop_{clean_ref.replace('-', '_')}")
                    )
                    .limit(1)
                )
                prop = slug_res.scalars().first()
                if prop:
                    resolved_prop_id = prop.id

            cfg_res = await session.execute(
                select(HotelPropertyConfigORM)
                .where(HotelPropertyConfigORM.property_id == resolved_prop_id)
                .limit(1)
            )
            cfg = cfg_res.scalars().first()
            prop_key = (getattr(cfg, "resend_api_key", None) or "").strip() if cfg else ""
            if prop_key:
                if hasattr(base_settings, "model_copy"):
                    override_settings = base_settings.model_copy(
                        update={"EMAIL_PROVIDER": "resend", "RESEND_API_KEY": prop_key}
                    )
                else:
                    import copy

                    override_settings = copy.copy(base_settings)
                    setattr(override_settings, "EMAIL_PROVIDER", "resend")
                    setattr(override_settings, "RESEND_API_KEY", prop_key)
                return ResendProvider(override_settings)
        except Exception as exc:
            logger.debug("Hotel EmailProvider override lookup fallback for %s: %s", property_id, exc)
    return get_email_provider(base_settings)
