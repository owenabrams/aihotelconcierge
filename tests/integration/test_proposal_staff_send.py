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
"""Integration coverage for the staff proposal send / resend delivery routes.

`POST /api/cases/{id}/proposal/send` and `/proposal/resend` close the gap left
by the automatic Zuri path: an operator who edits a draft through the staff API
and approves a revision has no other way to deliver it to the client. These
routes mint an access link, render the immutable revision artifacts, record a
`ProposalDeliveryORM` delivery, and email the client via the configured provider
(`console` here) — exactly the sequence `internal_create_proposal` runs for the
automatic path, reused through the shared `_deliver_proposal_revision` helper.

The artifact renderer (`render_revision_artifacts`) is stubbed here so the tests
exercise the route orchestration this task adds — permission gating, revision
eligibility, access-link minting, delivery-record persistence, status
transitions, the email send, and the resend distinct-link/distinct-delivery
behavior — independently of the shared immutable-artifact render pipeline.
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select

from app.auth import Principal, require_staff
from app.db import get_session_factory
from app.proposal_models import (
    ProposalAccessLinkORM,
    ProposalApprovalORM,
    ProposalDeliveryORM,
    ProposalDocumentORM,
    ProposalRevisionORM,
)
from app.proposal_repository import ProposalService
from app.proposal_schema import ProposalDraftPayload
from app.settings import get_settings


def _payload(title: str = "Serengeti journey") -> ProposalDraftPayload:
    return ProposalDraftPayload.model_validate({
        "content": {
            "title": title,
            "summary": "A considered safari itinerary.",
            "itinerary": [
                {
                    "id": "day-1",
                    "day_number": 1,
                    "headline": "Arrival in the bush",
                    "location": "Serengeti",
                    "description": "Welcome to your safari.",
                    "meals": [],
                }
            ],
        },
        "pricing": {"currency": "USD", "total_minor": 1250000, "items": []},
        "presentation": {"template_key": "timeline"},
    })


@pytest.fixture
async def stub_render(api_client, monkeypatch):
    """No-op the shared artifact renderer (see module docstring) for these tests."""
    import app.fast_api_app as fast_api_app_module

    async def _noop_render(*_args, **_kwargs) -> dict:
        return {}

    monkeypatch.setattr(fast_api_app_module, "render_revision_artifacts", _noop_render)


async def _seed_revision(case_id: str, *, status: str = "approved") -> str:
    """Create a proposal document, draft, and revision for `case_id`.

    The revision is left in `status` (``approved`` by default so the send route
    accepts it). Returns the revision id. The approver differs from the author
    so the staff approve route's authorship guard would also accept it.
    """
    tenant_id = get_settings().DEFAULT_COMPANY_ID
    factory = get_session_factory()
    async with factory() as session:
        service = ProposalService(session)
        draft = await service.create_document(
            tenant_id, case_id, _payload(), actor_id="operator-1",
            creation_mode="operator_review",
        )
        revision = await service.create_revision(
            tenant_id, case_id, draft.document_id, created_by="operator-1",
            classification="material", status="draft",
            render_version="proposal-v1", schema_version="proposal-contract-v1",
        )
        revision.status = status
        session.add(ProposalApprovalORM(
            id=uuid.uuid4().hex, tenant_id=tenant_id, case_id=case_id,
            revision_id=revision.id, actor_id="reviewer-2", decision="approved", note=None,
        ))
        await session.commit()
        return revision.id


async def test_staff_send_proposal_delivers_approved_revision(api_client, stub_render) -> None:
    resp = await api_client.post(
        "/api/cases", json={"name": "Abe", "email": "abe@example.com", "source": "website"}
    )
    assert resp.status_code == 200
    case_id = resp.json()["case"]["id"]

    revision_id = await _seed_revision(case_id)

    resp = await api_client.post(
        f"/api/cases/{case_id}/proposal/send", json={"revision_id": revision_id}
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["revision"]["id"] == revision_id
    assert body["revision"]["status"] == "sent"
    assert body["view_url"].startswith("http://localhost:8000/api/proposal-revisions/")
    assert f"/{revision_id}?" in body["view_url"]
    assert "token=" in body["view_url"]
    assert body["delivery"]["status"] == "sent"
    assert body["delivery"]["channel"] == "email"
    assert body["delivery"]["revision_id"] == revision_id
    assert body["delivery"]["recipient"] == "abe@example.com"

    # The revision is now sent, the document points at it, a scoped access link
    # was persisted, and a durable delivery record exists as the audit trail.
    factory = get_session_factory()
    async with factory() as session:
        revision = await session.get(ProposalRevisionORM, revision_id)
        assert revision is not None and revision.status == "sent"
        document = await session.get(ProposalDocumentORM, revision.document_id)
        assert document is not None
        assert document.active_sent_revision_id == revision_id
        assert document.status == "sent"
        links = (await session.execute(select(ProposalAccessLinkORM).where(
            ProposalAccessLinkORM.revision_id == revision_id
        ))).scalars().all()
        assert len(links) == 1
        assert links[0].scopes == ["accept", "view"]
        deliveries = (await session.execute(select(ProposalDeliveryORM).where(
            ProposalDeliveryORM.revision_id == revision_id
        ))).scalars().all()
        assert len(deliveries) == 1
        assert deliveries[0].status == "sent"
        assert deliveries[0].recipient == "abe@example.com"


async def test_staff_send_rejects_unapproved_revision(api_client, stub_render) -> None:
    resp = await api_client.post(
        "/api/cases", json={"name": "Bea", "email": "bea@example.com", "source": "website"}
    )
    case_id = resp.json()["case"]["id"]
    draft_revision_id = await _seed_revision(case_id, status="draft")
    resp = await api_client.post(
        f"/api/cases/{case_id}/proposal/send", json={"revision_id": draft_revision_id}
    )
    assert resp.status_code == 409
    assert "approved" in resp.json()["detail"]


async def test_staff_send_rejects_already_sent_revision(api_client, stub_render) -> None:
    resp = await api_client.post(
        "/api/cases", json={"name": "Bea2", "email": "bea2@example.com", "source": "website"}
    )
    case_id = resp.json()["case"]["id"]
    revision_id = await _seed_revision(case_id)
    resp = await api_client.post(
        f"/api/cases/{case_id}/proposal/send", json={"revision_id": revision_id}
    )
    assert resp.status_code == 200
    resp = await api_client.post(
        f"/api/cases/{case_id}/proposal/send", json={"revision_id": revision_id}
    )
    assert resp.status_code == 409
    assert "resend" in resp.json()["detail"]


async def test_staff_send_unknown_revision_is_not_found(api_client, stub_render) -> None:
    resp = await api_client.post(
        "/api/cases", json={"name": "Cleo", "email": "cleo@example.com", "source": "website"}
    )
    case_id = resp.json()["case"]["id"]
    resp = await api_client.post(
        f"/api/cases/{case_id}/proposal/send",
        json={"revision_id": "nonexistent-revision"},
    )
    assert resp.status_code == 404


async def test_staff_resend_redelivers_latest_sent_revision(api_client, stub_render) -> None:
    resp = await api_client.post(
        "/api/cases", json={"name": "Dee", "email": "dee@example.com", "source": "website"}
    )
    case_id = resp.json()["case"]["id"]

    revision_id = await _seed_revision(case_id)
    send_resp = await api_client.post(
        f"/api/cases/{case_id}/proposal/send", json={"revision_id": revision_id}
    )
    assert send_resp.status_code == 200
    sent_view_url = send_resp.json()["view_url"]

    resend_resp = await api_client.post(f"/api/cases/{case_id}/proposal/resend")
    assert resend_resp.status_code == 200, resend_resp.text
    body = resend_resp.json()
    assert body["revision"]["id"] == revision_id
    assert body["revision"]["status"] == "sent"
    assert body["delivery"]["status"] == "sent"
    # A fresh access link is minted for the resend, so the client URL changes.
    assert body["view_url"].startswith("http://localhost:8000/api/proposal-revisions/")
    assert body["view_url"] != sent_view_url

    # Two access links and two distinct delivery records exist for the revision.
    factory = get_session_factory()
    async with factory() as session:
        links = (await session.execute(select(ProposalAccessLinkORM).where(
            ProposalAccessLinkORM.revision_id == revision_id
        ))).scalars().all()
        assert len(links) == 2
        deliveries = (await session.execute(select(ProposalDeliveryORM).where(
            ProposalDeliveryORM.revision_id == revision_id
        ).order_by(ProposalDeliveryORM.created_at))).scalars().all()
        assert len(deliveries) == 2
        assert {d.status for d in deliveries} == {"sent"}
        assert deliveries[0].id != deliveries[1].id


async def test_staff_resend_rejects_when_nothing_sent(api_client, stub_render) -> None:
    resp = await api_client.post(
        "/api/cases", json={"name": "Eli", "email": "eli@example.com", "source": "website"}
    )
    case_id = resp.json()["case"]["id"]
    # An approved-but-not-yet-sent revision is not a resendable target.
    await _seed_revision(case_id)
    resp = await api_client.post(f"/api/cases/{case_id}/proposal/resend")
    assert resp.status_code == 409
    assert "no sent" in resp.json()["detail"].lower()


async def test_send_and_resend_require_their_permissions(api_client, stub_render) -> None:
    """A company-scoped staff principal without the proposal permissions is rejected.

    Mirrors the `require_staff` override pattern in
    `test_platform_tenant_controls.py`. The permission gate runs before any
    document/revision lookup, so a 403 (not 404/409) proves the gate consumes
    the `proposal:publish` / `proposal:send` / `proposal:resend` claims.
    """
    import app.fast_api_app as fast_api_app_module

    tenant_id = get_settings().DEFAULT_COMPANY_ID

    async def _no_permissions() -> Principal:
        return Principal(
            uid="scoped", email="scoped@example.com", is_staff=True, company_id=tenant_id
        )

    resp = await api_client.post(
        "/api/cases", json={"name": "Fae", "email": "fae@example.com", "source": "website"}
    )
    case_id = resp.json()["case"]["id"]
    revision_id = await _seed_revision(case_id)

    fast_api_app_module.app.dependency_overrides[require_staff] = _no_permissions
    try:
        send_resp = await api_client.post(
            f"/api/cases/{case_id}/proposal/send", json={"revision_id": revision_id}
        )
        resend_resp = await api_client.post(f"/api/cases/{case_id}/proposal/resend")
    finally:
        fast_api_app_module.app.dependency_overrides.pop(require_staff, None)

    assert send_resp.status_code == 403
    assert "proposal:publish" in send_resp.json()["detail"]
    assert resend_resp.status_code == 403
    assert "proposal:resend" in resend_resp.json()["detail"]
