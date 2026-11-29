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
"""Integration tests for proposal media hygiene, 4-rail payments, phone capture, and escalation emails."""

from __future__ import annotations

import uuid

import pytest

from app.admin_models import MediaAssetORM
from app.db import session_scope
from app.settings import get_settings
from app.visual_surfaces import VisualSurface

from .conftest import internal_headers, publish_test_package

PACKAGE_ID = "tz-serengeti-budget-camping-6d"


@pytest.mark.asyncio
async def test_proposal_never_uses_company_logo_as_hero_and_populates_lodge_photos(
    api_client,
) -> None:
    await publish_test_package(PACKAGE_ID)
    company_id = get_settings().DEFAULT_COMPANY_ID
    company_logo_url = f"/api/admin/media/{uuid.uuid4().hex}/file"

    async with session_scope() as session:
        session.add(
            MediaAssetORM(
                id=uuid.uuid4().hex,
                company_id=company_id,
                entity_type="company",
                entity_id=company_id,
                asset_kind="hero",
                usage="company_hero",
                storage_url=company_logo_url,
                alt_text="Company logo",
                sort_order=0,
                is_active=True,
            )
        )
        await session.commit()

        import app.fast_api_app as fast_api_app_module

        resolved_url = await fast_api_app_module._resolve_package_surface_url(
            {"id": PACKAGE_ID, "company_id": company_id, "name": "Serengeti Safari", "lodges": []},
            session,
            VisualSurface.PROPOSAL_HERO,
        )
        assert resolved_url != company_logo_url
        assert resolved_url is not None and resolved_url.startswith("/client/landing/")

    created = await api_client.post(
        "/api/cases",
        json={
            "name": "Tariq N.",
            "email": "tariq@example.com",
            "phone": "+256 772 111 222",
        },
    )
    assert created.status_code == 200
    case_payload = created.json()["case"]
    case_id = case_payload["id"]
    assert case_payload["client"]["phone"] == "+256 772 111 222"

    lead = await api_client.post(
        f"/internal/cases/{case_id}/lead",
        json={"name": "Tariq N.", "email": "tariq@example.com", "party_size": 2},
        headers=internal_headers(),
    )
    assert lead.status_code == 200

    prop = await api_client.post(
        f"/internal/cases/{case_id}/proposals",
        json={"package_id": PACKAGE_ID, "party_size": 2, "month": "jul"},
        headers=internal_headers(),
    )
    assert prop.status_code == 200, prop.text

    fetched = await api_client.get(f"/api/cases/{case_id}")
    assert fetched.status_code == 200
    fetched_case = fetched.json()["case"]
    latest_prop = fetched_case["latest_proposal"]
    assert latest_prop["hero_image_url"] != company_logo_url
    assert latest_prop["hero_image_url"].startswith("/client/landing/")

    html_resp = await api_client.get(
        f"/api/proposals/{case_id}/{latest_prop['version']}",
        params={"t": latest_prop["token"]},
    )
    assert html_resp.status_code == 200
    html = html_resp.text
    assert "Where you'll stay" in html
    assert '<img src="/client/landing/' in html
    assert f"url('{company_logo_url}')" not in html


@pytest.mark.asyncio
async def test_payment_rails_relative_sandbox_and_honest_ui_submission(api_client) -> None:
    await publish_test_package(PACKAGE_ID)
    created = await api_client.post(
        "/api/cases",
        json={"name": "Sonia M.", "email": "sonia.rails@example.com"},
    )
    case_id = created.json()["case"]["id"]
    token = created.json()["case"]["access_token"]

    await api_client.post(
        f"/internal/cases/{case_id}/lead",
        json={"name": "Sonia M.", "email": "sonia.rails@example.com", "party_size": 2},
        headers=internal_headers(),
    )
    await api_client.post(
        f"/internal/cases/{case_id}/proposals",
        json={"package_id": PACKAGE_ID, "party_size": 2, "month": "jul"},
        headers=internal_headers(),
    )
    accept = await api_client.post(
        "/api/webhooks/client-action",
        json={"case_id": case_id, "action": "proposal_accepted", "event_id": "evt-rails-1"},
    )
    assert accept.status_code == 200
    assert accept.json()["case"]["current_step"] == "NEGOTIATING"

    # Card checkout link normalizes loopback URL to relative path so localhost / 127.0.0.1 match
    link_resp = await api_client.get(f"/api/cases/{case_id}/payment-link", params={"t": token})
    assert link_resp.status_code == 200
    link_body = link_resp.json()
    assert link_body["checkout_url"].startswith(f"/client/pay-sandbox/{case_id}")
    assert link_body["amount_usd"] > 0

    # Non-card Mobile Money submission persists event + backfills phone while preserving NEGOTIATING
    momo_resp = await api_client.post(
        f"/api/cases/{case_id}/payment-submission",
        params={"t": token},
        json={
            "method": "mobile_money",
            "provider_label": "MTN Mobile Money",
            "phone_number": "+256 772 998 877",
            "reference": "MOMO-4412",
        },
    )
    assert momo_resp.status_code == 200, momo_resp.text
    momo_body = momo_resp.json()
    assert momo_body["status"] == "pending_verification"
    assert momo_body["case"]["current_step"] == "NEGOTIATING"
    assert momo_body["case"]["client"]["phone"] == "+256 772 998 877"

    events_resp = await api_client.get(
        f"/api/cases/{case_id}/events", headers=internal_headers()
    )
    assert events_resp.status_code == 200
    submitted = [e for e in events_resp.json()["events"] if e["kind"] == "payment_submitted"]
    assert len(submitted) == 1
    assert submitted[0]["payload"]["method"] == "mobile_money"
    assert submitted[0]["payload"]["reference"] == "MOMO-4412"


@pytest.mark.asyncio
async def test_resolve_escalation_sends_client_update_email(api_client, monkeypatch) -> None:
    import app.fast_api_app as fast_api_app_module

    sent_emails: list[dict] = []
    original_send = fast_api_app_module.app.state.services.email_provider.send

    async def spy_send(*args, **kwargs):
        sent_emails.append({"args": args, "kwargs": kwargs})
        return await original_send(*args, **kwargs)

    monkeypatch.setattr(
        fast_api_app_module.app.state.services.email_provider,
        "send",
        spy_send,
    )

    created = await api_client.post(
        "/api/cases",
        json={"name": "Lydia R.", "email": "lydia.esc@example.com"},
    )
    case_id = created.json()["case"]["id"]
    esc = await api_client.post(
        f"/internal/cases/{case_id}/escalations",
        json={"reason": "discount_over_policy", "context": "Requested 15% honeymoon discount"},
        headers=internal_headers(),
    )
    esc_id = esc.json()["escalation_id"]
    sent_emails.clear()

    resolved = await api_client.post(
        f"/api/cases/{case_id}/escalations/{esc_id}/resolve",
        json={"resolution": "Approved 15% honeymoon offer.", "approved_discount_pct": 15},
    )
    assert resolved.status_code == 200
    assert any(
        call["kwargs"].get("to") == "lydia.esc@example.com"
        and call["kwargs"].get("category") == "escalation_resolved"
        for call in sent_emails
    )
