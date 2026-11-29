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
"""Sandbox adapter behaviour: payments, email, CRM, reservations.

All sandbox adapters write under a tmp `local_artifacts/`-shaped directory
(never the real one) so tests never pollute the repo.
"""

from __future__ import annotations

import json

import httpx
import pytest

from app.adapters.crm import SandboxCrm
from app.adapters.email import (
    ConsoleEmailProvider,
    ResendProvider,
    SendGridProvider,
    get_email_provider,
    validate_email_configuration,
)
from app.adapters.payments import SandboxPaymentProvider, make_sandbox_event
from app.adapters.reservations import SandboxReservationSystem
from app.settings import Settings
from app.state_schema import ClientProfile

# ---------------------------------------------------------------------------
# Payments
# ---------------------------------------------------------------------------


@pytest.fixture
def sandbox_settings() -> Settings:
    return Settings(
        PUBLIC_BASE_URL="http://localhost:8000",
        INTERNAL_API_TOKEN="internal-test-token",
        _env_file=None,
    )


async def test_sandbox_checkout_url_shape(sandbox_settings: Settings) -> None:
    provider = SandboxPaymentProvider(sandbox_settings)

    session = await provider.create_checkout(
        case_id="case-42",
        amount_usd=1000,
        currency="usd",
        idempotency_key="case-42:1:deposit",
    )

    assert session.url == (
        "http://localhost:8000/client/pay-sandbox/case-42?k=case-42:1:deposit"
    )
    assert session.id.startswith("sandbox_cs_")


def test_sandbox_fabricated_event_round_trips_through_verify(
    sandbox_settings: Settings,
) -> None:
    provider = SandboxPaymentProvider(sandbox_settings)
    payload, sig_header = make_sandbox_event(
        case_id="case-42",
        amount=145000,
        secret=sandbox_settings.INTERNAL_API_TOKEN,
    )

    event = provider.verify_webhook(payload, sig_header)

    assert event.case_id == "case-42"
    assert event.amount == 145000
    assert event.type == "checkout.session.completed"


def test_sandbox_verify_rejects_tampered_signature(sandbox_settings: Settings) -> None:
    provider = SandboxPaymentProvider(sandbox_settings)
    payload, sig_header = make_sandbox_event(
        case_id="case-42", amount=1000, secret=sandbox_settings.INTERNAL_API_TOKEN
    )
    tampered_sig_header = sig_header.replace(sig_header.split("v1=")[1], "0" * 64)

    with pytest.raises(ValueError):
        provider.verify_webhook(payload, tampered_sig_header)


# ---------------------------------------------------------------------------
# Email
# ---------------------------------------------------------------------------


async def test_console_email_writes_outbox_file(tmp_path) -> None:
    outbox_dir = tmp_path / "outbox"
    provider = ConsoleEmailProvider(outbox_dir=outbox_dir)

    message_id = await provider.send(
        to="client@example.com",
        subject="Your safari proposal",
        html="<h1>Hello</h1>",
        category="proposal_ready",
    )

    assert message_id.startswith("console_")
    files = list(outbox_dir.glob("*-proposal_ready-client@example.com.html"))
    assert len(files) == 1
    assert files[0].read_text(encoding="utf-8") == "<h1>Hello</h1>"


def test_get_email_provider_selects_by_setting() -> None:
    assert isinstance(
        get_email_provider(Settings(EMAIL_PROVIDER="console", _env_file=None)),
        ConsoleEmailProvider,
    )
    assert isinstance(
        get_email_provider(Settings(EMAIL_PROVIDER="sendgrid", _env_file=None)),
        SendGridProvider,
    )
    assert isinstance(
        get_email_provider(Settings(EMAIL_PROVIDER="resend", _env_file=None)),
        ResendProvider,
    )
    with pytest.raises(ValueError, match="unknown EMAIL_PROVIDER"):
        get_email_provider(Settings(EMAIL_PROVIDER="carrier_pigeon", _env_file=None))


async def test_resend_provider_requires_api_key(monkeypatch) -> None:
    monkeypatch.delenv("RESEND_API_KEY", raising=False)
    provider = ResendProvider(Settings(EMAIL_PROVIDER="resend", RESEND_API_KEY="", _env_file=None))
    with pytest.raises(ValueError, match="RESEND_API_KEY is not configured"):
        await provider.send(
            to="client@example.com", subject="Hi", html="<p>hi</p>", category="welcome"
        )


async def test_resend_provider_sends_and_returns_message_id() -> None:
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["auth"] = request.headers.get("authorization")
        captured["body"] = json.loads(request.content)
        return httpx.Response(200, json={"id": "resend-msg-123"})

    transport = httpx.MockTransport(handler)
    provider = ResendProvider(
        Settings(
            EMAIL_PROVIDER="resend",
            RESEND_API_KEY="re_test_key",
            RESEND_FROM_EMAIL="Big Ten Safaris <onboarding@bigtensafaris.example>",
            _env_file=None,
        ),
        transport=transport,
    )

    message_id = await provider.send(
        to="client@example.com",
        subject="Your safari proposal",
        html="<h1>Hello</h1>",
        category="proposal_ready",
    )

    assert message_id == "resend-msg-123"
    assert captured["url"] == "https://api.resend.com/emails"
    assert captured["auth"] == "Bearer re_test_key"
    assert captured["body"]["from"] == "Big Ten Safaris <onboarding@bigtensafaris.example>"
    assert captured["body"]["to"] == ["client@example.com"]
    assert captured["body"]["tags"] == [{"name": "category", "value": "proposal_ready"}]


async def test_resend_provider_forwards_idempotency_key() -> None:
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["idempotency_key"] = request.headers.get("idempotency-key")
        return httpx.Response(200, json={"id": "resend-msg-idempotent"})

    provider = ResendProvider(
        Settings(
            EMAIL_PROVIDER="resend",
            RESEND_API_KEY="re_test_key",
            RESEND_FROM_EMAIL="onboarding@bigtensafaris.example",
            _env_file=None,
        ),
        transport=httpx.MockTransport(handler),
    )

    message_id = await provider.send(
        to="client@example.com",
        subject="Your safari proposal",
        html="<h1>Hello</h1>",
        category="proposal_ready",
        idempotency_key="proposal-ready:case-42:v1",
    )

    assert message_id == "resend-msg-idempotent"
    assert captured["idempotency_key"] == "proposal-ready:case-42:v1"


def _production_email_settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "ENVIRONMENT": "production",
        "AUTH_DISABLED": False,
        "INTERNAL_API_TOKEN": "internal-token",
        "PROPOSAL_TOKEN_SECRET": "proposal-token-secret",
        "ARTIFACTS_BUCKET": "safari-artifacts",
        "MEDIA_PROVIDER": "gcs",
        "MEDIA_BUCKET": "safari-media",
        "EMAIL_PROVIDER": "resend",
        "RESEND_API_KEY": "re_test_key",
        "RESEND_FROM_EMAIL": "Big Ten Safaris <onboarding@bigtensafaris.example>",
        "_env_file": None,
    }
    values.update(overrides)
    return Settings(**values)


def test_deployed_email_configuration_rejects_malformed_sender() -> None:
    with pytest.raises(ValueError, match="global sender"):
        validate_email_configuration(_production_email_settings(RESEND_FROM_EMAIL="not-an-address"))


def test_deployed_email_configuration_accepts_real_provider_with_sender() -> None:
    validate_email_configuration(_production_email_settings())


async def test_resend_provider_from_email_override_beats_settings_default() -> None:
    """A per-call `from_email` (e.g. an outfitter's `sender_email`) wins over

    the global `RESEND_FROM_EMAIL` setting — this is how each company/tenant
    can send from its own verified domain without a separate `EmailProvider`
    instance per company.
    """
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = json.loads(request.content)
        return httpx.Response(200, json={"id": "resend-msg-456"})

    transport = httpx.MockTransport(handler)
    provider = ResendProvider(
        Settings(
            EMAIL_PROVIDER="resend",
            RESEND_API_KEY="re_test_key",
            RESEND_FROM_EMAIL="onboarding@bigtensafaris.example",
            _env_file=None,
        ),
        transport=transport,
    )

    message_id = await provider.send(
        to="client@example.com",
        subject="Your safari proposal",
        html="<h1>Hello</h1>",
        category="proposal_ready",
        from_email="onboarding@codetales.co",
    )

    assert message_id == "resend-msg-456"
    assert captured["body"]["from"] == "onboarding@codetales.co"


# ---------------------------------------------------------------------------
# CRM
# ---------------------------------------------------------------------------


async def test_sandbox_crm_upsert_and_log_persist_json(tmp_path) -> None:
    crm_dir = tmp_path / "crm"
    crm = SandboxCrm(crm_dir=crm_dir)
    profile = ClientProfile(name="Jane Client", email="jane@example.com", country="US")

    contact_id = await crm.upsert_contact(profile)
    await crm.log_activity("case-1", "lead_captured", "captured via inspiration chat")

    contacts = json.loads((crm_dir / "contacts.json").read_text(encoding="utf-8"))
    activities = json.loads((crm_dir / "activities.json").read_text(encoding="utf-8"))

    assert contacts[0]["contact_id"] == contact_id
    assert contacts[0]["email"] == "jane@example.com"
    assert activities[0]["case_id"] == "case-1"
    assert activities[0]["kind"] == "lead_captured"


async def test_sandbox_crm_upsert_is_idempotent_by_email(tmp_path) -> None:
    crm_dir = tmp_path / "crm"
    crm = SandboxCrm(crm_dir=crm_dir)
    profile = ClientProfile(name="Jane Client", email="jane@example.com")

    first_id = await crm.upsert_contact(profile)
    second_id = await crm.upsert_contact(
        ClientProfile(name="Jane C.", email="jane@example.com", country="US")
    )

    contacts = json.loads((crm_dir / "contacts.json").read_text(encoding="utf-8"))
    assert first_id == second_id
    assert len(contacts) == 1
    assert contacts[0]["country"] == "US"


# ---------------------------------------------------------------------------
# Reservations
# ---------------------------------------------------------------------------


async def test_sandbox_reservation_is_deterministic() -> None:
    system = SandboxReservationSystem()

    first = await system.hold(
        package_id="tz-serengeti-classic-7d",
        lodge_ids=["lodge-a", "lodge-b"],
        dates=["2026-07-01", "2026-07-08"],
        party_size=2,
    )
    second = await system.hold(
        package_id="tz-serengeti-classic-7d",
        lodge_ids=["lodge-b", "lodge-a"],  # order-insensitive
        dates=["2026-07-08", "2026-07-01"],
        party_size=2,
    )

    assert first.confirmation_no == second.confirmation_no
    assert first.confirmation_no.startswith("SBX-")


async def test_sandbox_reservation_differs_for_different_inputs() -> None:
    system = SandboxReservationSystem()

    first = await system.hold(
        package_id="tz-serengeti-classic-7d",
        lodge_ids=["lodge-a"],
        dates=["2026-07-01"],
        party_size=2,
    )
    second = await system.hold(
        package_id="tz-serengeti-classic-7d",
        lodge_ids=["lodge-a"],
        dates=["2026-07-01"],
        party_size=4,
    )

    assert first.confirmation_no != second.confirmation_no


async def test_resend_provider_redirects_sandbox_restriction() -> None:
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        data = json.loads(request.content)
        calls.append(data)
        if len(calls) == 1:
            return httpx.Response(
                403,
                text='{"message":"You can only send testing emails to your own email address (owner@example.com). To send emails to other recipients, please verify a domain at resend.com/domains, and change the `from` address to an email using this domain.","name":"validation_error","statusCode":403}',
            )
        return httpx.Response(200, json={"id": "resend-redirected-123"})

    provider = ResendProvider(
        Settings(
            EMAIL_PROVIDER="resend",
            RESEND_API_KEY="re_test_key",
            RESEND_FROM_EMAIL="onboarding@resend.dev",
            _env_file=None,
        ),
        transport=httpx.MockTransport(handler),
    )

    msg_id = await provider.send(
        to="client@example.com",
        subject="Your safari proposal",
        html="<p>Proposal details</p>",
        category="proposal_ready",
    )

    assert msg_id == "resend-redirected-123"
    assert len(calls) == 2
    assert calls[0]["to"] == ["client@example.com"]
    assert calls[1]["to"] == ["owner@example.com"]
    assert calls[1]["subject"] == "[Sandbox for client@example.com] Your safari proposal"


def test_automatic_resend_activation_in_production(monkeypatch: pytest.MonkeyPatch) -> None:
    """Ensure that the app activates live Resend delivery in production environment automatically."""
    monkeypatch.delenv("EMAIL_PROVIDER", raising=False)
    monkeypatch.delenv("K_SERVICE", raising=False)

    # 1. When ENVIRONMENT='production' and EMAIL_PROVIDER is not specified, auto-activates Resend
    prod_settings = Settings(
        ENVIRONMENT="production",
        AUTH_DISABLED=False,
        INTERNAL_API_TOKEN="internal-token",
        PROPOSAL_TOKEN_SECRET="proposal-token-secret",
        ARTIFACTS_BUCKET="safari-artifacts",
        MEDIA_PROVIDER="gcs",
        MEDIA_BUCKET="safari-media",
        RESEND_FROM_EMAIL="Safari Onboarding <onboarding@example.com>",
        RESEND_API_KEY="re_live_test",
        _env_file=None,
    )
    assert prod_settings.EMAIL_PROVIDER == "resend"
    provider = get_email_provider(prod_settings)
    assert isinstance(provider, ResendProvider)

    # 2. When running on Cloud Run (K_SERVICE is set), auto-activates Resend
    monkeypatch.setenv("K_SERVICE", "safari-onboarding")
    cloud_run_settings = Settings(
        ENVIRONMENT="local",  # Even if ENVIRONMENT wasn't explicitly flipped, Cloud Run auto-detects
        AUTH_DISABLED=False,
        INTERNAL_API_TOKEN="internal-token",
        PROPOSAL_TOKEN_SECRET="proposal-token-secret",
        ARTIFACTS_BUCKET="safari-artifacts",
        MEDIA_PROVIDER="gcs",
        MEDIA_BUCKET="safari-media",
        RESEND_FROM_EMAIL="Safari Onboarding <onboarding@example.com>",
        RESEND_API_KEY="re_live_test",
        _env_file=None,
    )
    assert cloud_run_settings.EMAIL_PROVIDER == "resend"
    assert isinstance(get_email_provider(cloud_run_settings), ResendProvider)

    # 3. Explicit SendGrid configuration is preserved and not overwritten
    sendgrid_settings = Settings(
        ENVIRONMENT="production",
        AUTH_DISABLED=False,
        INTERNAL_API_TOKEN="internal-token",
        PROPOSAL_TOKEN_SECRET="proposal-token-secret",
        ARTIFACTS_BUCKET="safari-artifacts",
        MEDIA_PROVIDER="gcs",
        MEDIA_BUCKET="safari-media",
        EMAIL_PROVIDER="sendgrid",
        SENDGRID_API_KEY="SG.test",
        SALESPERSON_EMAIL="sales@example.com",
        _env_file=None,
    )
    assert sendgrid_settings.EMAIL_PROVIDER == "sendgrid"
    assert isinstance(get_email_provider(sendgrid_settings), SendGridProvider)


async def test_resend_provider_unverified_domain_falls_back_to_verified_sender_with_reply_to() -> None:
    """When a property's custom domain fails Resend 403 validation, ResendProvider
    automatically retries using RESEND_FROM_EMAIL while setting reply_to to the property's email.
    """
    calls: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content.decode("utf-8"))
        calls.append(payload)
        if "serenakampala.ug" in payload.get("from", ""):
            return httpx.Response(
                403,
                json={
                    "statusCode": 403,
                    "message": "The serenakampala.ug domain is not verified. Please, add and verify your domain on https://resend.com/domains",
                    "name": "validation_error",
                },
            )
        return httpx.Response(200, json={"id": "resend_verified_fallback_123"})

    settings = Settings(
        ENVIRONMENT="local",
        RESEND_API_KEY="re_test_key",
        RESEND_FROM_EMAIL="zuri@codetales.co",
        _env_file=None,
    )
    provider = ResendProvider(settings=settings, transport=httpx.MockTransport(handler))

    msg_id = await provider.send(
        to="guest@codetales.co",
        subject="Official Booking Voucher — Serena Kampala",
        html="<p>Voucher Ready</p>",
        category="booking_voucher",
        from_email="Serena Kampala <concierge@serenakampala.ug>",
        idempotency_key="voucher-fallback-1",
    )

    assert msg_id == "resend_verified_fallback_123"
    assert len(calls) == 2
    assert calls[0]["from"] == "Serena Kampala <concierge@serenakampala.ug>"
    assert calls[1]["from"] == "Serena Kampala <zuri@codetales.co>"
    assert calls[1]["reply_to"] == "concierge@serenakampala.ug"


