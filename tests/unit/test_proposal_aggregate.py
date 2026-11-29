"""Normalized proposal aggregate foundation coverage."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

import pytest
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import IntegrityError
from sqlalchemy.schema import CreateTable

from app.admin_models import CompanyORM
from app.db import create_all_tables, get_engine, get_session_factory
from app.proposal_models import (
    OutboxEventORM,
    ProposalAcceptanceORM,
    ProposalDocumentORM,
    ProposalRevisionORM,
)
from app.proposal_repository import (
    ProposalDomainConflict,
    ProposalService,
    ProposalTenantNotFound,
)
from app.proposal_schema import ProposalDraftPayload
from app.state_schema import CaseORM


@pytest.fixture
async def proposal_db(tmp_path) -> str:
    path = tmp_path / f"proposal_{uuid.uuid4().hex}.db"
    url = f"sqlite+aiosqlite:///{path}"
    await create_all_tables(url)
    factory = get_session_factory(url)
    async with factory() as session:
        session.add(CompanyORM(id="tenant-a", name="Tenant A", slug="tenant-a"))
        session.add(CompanyORM(id="tenant-b", name="Tenant B", slug="tenant-b"))
        for case_id, company_id in (("case-a", "tenant-a"), ("case-b", "tenant-b")):
            session.add(CaseORM(
                id=case_id, current_step="inquiry_received", client_email=None,
                company_id=company_id, updated_at=datetime.now(timezone.utc),
                payload={"id": case_id, "user_id": "user", "client": {}},
            ))
        await session.commit()
    return url


def _payload(title: str = "Serengeti journey") -> ProposalDraftPayload:
    return ProposalDraftPayload.model_validate({
        "content": {"title": title, "summary": "A considered safari itinerary."},
        "pricing": {"currency": "USD", "total_minor": 1250000, "items": []},
        "presentation": {"template_key": "classic"},
    })


async def test_draft_conflict_revision_immutability_and_outbox(proposal_db: str) -> None:
    factory = get_session_factory(proposal_db)
    async with factory() as session:
        service = ProposalService(session)
        draft = await service.create_document("tenant-a", "case-a", _payload())
        assert service.etag(draft) == '"1"'

        saved = await service.save_draft(
            "tenant-a", "case-a", draft.document_id, '"1"', _payload("Updated journey")
        )
        assert service.etag(saved) == '"2"'
        with pytest.raises(ProposalDomainConflict, match="ETag"):
            await service.save_draft(
                "tenant-a", "case-a", draft.document_id, '"1"', _payload("Stale write")
            )

        revision = await service.create_revision("tenant-a", "case-a", draft.document_id)
        assert revision.sequence == 1
        assert revision.content["title"] == "Updated journey"
        assert await service._repository.get_draft("tenant-a", "case-a", draft.document_id) is None
        persisted_revision = await session.get(ProposalRevisionORM, revision.id)
        assert persisted_revision is not None
        assert persisted_revision.content["title"] == "Updated journey"

        events = (await session.execute(select(OutboxEventORM))).scalars().all()
        assert {event.event_type for event in events} == {
            "proposal.document.created", "proposal.draft.saved", "proposal.revision.created"
        }


async def test_open_draft_preserves_revision_lineage_across_sessions(proposal_db: str) -> None:
    factory = get_session_factory(proposal_db)
    async with factory() as session:
        service = ProposalService(session)
        draft = await service.create_document("tenant-a", "case-a", _payload("First"))
        revision = await service.create_revision(
            "tenant-a", "case-a", draft.document_id, status="sent"
        )
        document_id = draft.document_id
        await session.commit()

    async with factory() as session:
        service = ProposalService(session)
        reopened = await service.open_draft("tenant-a", "case-a", document_id, editor_id="editor")
        assert reopened.base_revision_id == revision.id
        assert reopened.content["title"] == "First"
        await service.save_draft("tenant-a", "case-a", document_id, '"1"', _payload("Second"))
        successor = await service.create_revision("tenant-a", "case-a", document_id)
        reopened_again = await service.open_draft("tenant-a", "case-a", document_id)
        await service.save_draft("tenant-a", "case-a", document_id, '"1"', _payload("Third"))
        saved_events = (await session.execute(select(OutboxEventORM))).scalars().all()
        save_keys = [
            event.idempotency_key
            for event in saved_events
            if event.event_type == "proposal.draft.saved"
        ]
        assert any(reopened.id in key for key in save_keys)
        assert any(reopened_again.id in key for key in save_keys)
        document = await session.get(ProposalDocumentORM, document_id)
        assert successor.parent_revision_id == revision.id
        assert document is not None
        assert document.active_sent_revision_id == revision.id
        await session.commit()

    async with factory() as session:
        document = await session.get(ProposalDocumentORM, document_id)
        assert document is not None
        assert document.latest_revision_id == successor.id
        assert document.active_draft_id == reopened_again.id


async def test_tenant_isolation_acceptance_constraint_and_transaction_rollback(
    proposal_db: str,
) -> None:
    factory = get_session_factory(proposal_db)
    async with factory() as session:
        service = ProposalService(session)
        draft = await service.create_document("tenant-a", "case-a", _payload())
        document_id = draft.document_id
        revision = await service.create_revision("tenant-a", "case-a", document_id)
        revision_id = revision.id

        with pytest.raises(ProposalTenantNotFound):
            await service.save_draft(
                "tenant-b", "case-b", document_id, '"1"', _payload("Cross tenant")
            )

        acceptance = await service.accept_revision(
            "tenant-a", "case-a", document_id, revision_id, accepted_by="client"
        )
        assert acceptance.revision_id == revision_id
        document = await session.get(ProposalDocumentORM, document_id)
        assert document is not None
        assert document.accepted_revision_id == revision_id
        with pytest.raises(ProposalDomainConflict, match="accepted proposal"):
            await service.open_draft("tenant-a", "case-a", document_id)
        with pytest.raises(ProposalDomainConflict, match="already has an acceptance"):
            await service.accept_revision("tenant-a", "case-a", document_id, revision_id)

        acceptances = (await session.execute(select(ProposalAcceptanceORM))).scalars().all()
        assert len(acceptances) == 1
        assert len((await session.execute(select(OutboxEventORM))).scalars().all()) == 3


async def test_contract_rejects_raw_html_and_outbox_idempotency_constraint(
    proposal_db: str,
) -> None:
    with pytest.raises(ValidationError, match="raw HTML"):
        _payload("<script>alert(1)</script>")

    factory = get_session_factory(proposal_db)
    async with factory() as session:
        service = ProposalService(session)
        draft = await service.create_document("tenant-a", "case-a", _payload())
        session.add(OutboxEventORM(
            id="duplicate",
            tenant_id="tenant-a",
            case_id="case-a",
            aggregate_type="proposal_document",
            aggregate_id=draft.document_id,
            event_type="duplicate",
            idempotency_key=f"document:{draft.document_id}",
            payload={},
        ))
        with pytest.raises(IntegrityError):
            await session.commit()
        await session.rollback()

    await get_engine(proposal_db).dispose()
    get_engine.cache_clear()


def test_proposal_schema_compiles_for_postgresql() -> None:
    ddl = str(CreateTable(ProposalDocumentORM.__table__).compile(dialect=postgresql.dialect()))
    assert "active_sent_revision_id" in ddl
    assert "accepted_revision_id" in ddl
