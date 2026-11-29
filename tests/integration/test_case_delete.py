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
"""`DELETE /api/cases/{case_id}` -- the ops-portal "Delete pipeline" action.

Verifies: happy-path hard-delete (case disappears from `GET /api/cases` and
a second delete/get 404s), that related `case_events` rows are gone too (not
just orphaned), and the 404 response for an unknown case id.
"""

from __future__ import annotations

import pytest

from app.db import CaseRepository, session_scope
from app.proposal_models import ProposalAcceptanceORM, ProposalDocumentORM, ProposalRevisionORM

from .conftest import internal_headers


async def _create_case(api_client, email: str) -> str:
    resp = await api_client.post(
        "/api/cases", json={"name": "Delete Me", "email": email, "source": "website"}
    )
    assert resp.status_code == 200
    return resp.json()["case"]["id"]


async def test_delete_case_removes_it_and_its_events(api_client) -> None:
    case_id = await _create_case(api_client, "delete-target@example.com")

    # Generate at least one case_event row (lead capture) so we can confirm
    # it's cleaned up too, not just orphaned.
    resp = await api_client.post(
        f"/internal/cases/{case_id}/lead",
        json={"name": "Delete Me", "email": "delete-target@example.com"},
        headers=internal_headers(),
    )
    assert resp.status_code == 200

    async with session_scope() as session:
        events_before = await CaseRepository(session).list_events(case_id)
    assert len(events_before) >= 1

    resp = await api_client.delete(f"/api/cases/{case_id}")
    assert resp.status_code == 204

    # Gone from the pipeline list.
    resp = await api_client.get("/api/cases")
    assert resp.status_code == 200
    assert all(c["id"] != case_id for c in resp.json()["cases"])

    # Gone from direct lookup too.
    resp = await api_client.get(f"/api/cases/{case_id}")
    assert resp.status_code == 404

    # Related case_events rows were explicitly deleted, not left orphaned.
    async with session_scope() as session:
        events_after = await CaseRepository(session).list_events(case_id)
    assert events_after == []


async def test_delete_accepted_case_with_proposal_history_returns_409(api_client) -> None:
    case_id = await _create_case(api_client, "proposal-history@example.com")
    async with session_scope() as session:
        case = await CaseRepository(session).get(case_id)
        assert case is not None
        tenant_id = case.company_id or "wanderlust"
        document = ProposalDocumentORM(
            id="proposal-history-doc",
            tenant_id=tenant_id,
            case_id=case_id,
            creation_mode="manual",
        )
        revision = ProposalRevisionORM(
            id="proposal-history-revision",
            tenant_id=tenant_id,
            case_id=case_id,
            document_id=document.id,
            sequence=1,
            content_hash="0" * 64,
            content={},
            pricing={},
            presentation={},
        )
        session.add_all((document, revision))
        await session.flush()
        document.accepted_revision_id = revision.id
        session.add(
            ProposalAcceptanceORM(
                id="proposal-history-acceptance",
                tenant_id=tenant_id,
                case_id=case_id,
                document_id=document.id,
                revision_id=revision.id,
                contract={},
                artifacts={},
            )
        )
        await session.commit()

    async with session_scope() as session:
        with pytest.raises(ValueError, match="proposal history"):
            await CaseRepository(session).delete(case_id)
        await session.rollback()

    response = await api_client.delete(f"/api/cases/{case_id}")
    assert response.status_code == 409
    assert "proposal history" in response.json()["detail"]
    assert (await api_client.get(f"/api/cases/{case_id}")).status_code == 200

    async with session_scope() as session:
        assert await session.get(ProposalDocumentORM, "proposal-history-doc") is not None
        assert await session.get(ProposalAcceptanceORM, "proposal-history-acceptance") is not None


async def test_delete_case_twice_returns_404_second_time(api_client) -> None:
    case_id = await _create_case(api_client, "delete-twice@example.com")

    resp = await api_client.delete(f"/api/cases/{case_id}")
    assert resp.status_code == 204

    resp = await api_client.delete(f"/api/cases/{case_id}")
    assert resp.status_code == 404


async def test_delete_unknown_case_id_returns_404(api_client) -> None:
    resp = await api_client.delete("/api/cases/no-such-case-id")
    assert resp.status_code == 404
