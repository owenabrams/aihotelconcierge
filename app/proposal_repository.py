# ruff: noqa: E501, N818
"""Tenant-scoped persistence commands for normalized proposal aggregates."""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime, timezone

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, AsyncSessionTransaction

from app.proposal_models import (
    OutboxEventORM,
    ProposalAcceptanceORM,
    ProposalDocumentORM,
    ProposalDraftORM,
    ProposalRevisionORM,
)
from app.proposal_schema import ProposalDraftPayload
from app.state_schema import CaseORM


def _id() -> str:
    return uuid.uuid4().hex


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _snapshot_hash(payload: ProposalDraftPayload) -> str:
    return hashlib.sha256(
        json.dumps(payload.as_json(), sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


class ProposalDomainConflict(Exception):
    """A safe domain error for stale ETags or duplicate commands."""


class ProposalTenantNotFound(Exception):
    """Raised when a tenant-scoped aggregate cannot be found."""


class ProposalRepository:
    """Low-level tenant-scoped CRUD; callers own transaction boundaries."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def require_case(self, tenant_id: str, case_id: str | None) -> None:
        if case_id is None:
            return
        result = await self._session.execute(
            select(CaseORM.id).where(CaseORM.id == case_id, CaseORM.company_id == tenant_id)
        )
        if result.scalar_one_or_none() is None:
            raise ProposalTenantNotFound("case does not exist in this tenant")

    async def get_document_for_case(
        self, tenant_id: str, case_id: str | None
    ) -> ProposalDocumentORM | None:
        result = await self._session.execute(
            select(ProposalDocumentORM).where(
                ProposalDocumentORM.tenant_id == tenant_id,
                ProposalDocumentORM.case_id == case_id,
            )
        )
        return result.scalar_one_or_none()

    async def get_document(
        self, tenant_id: str, case_id: str | None, document_id: str
    ) -> ProposalDocumentORM | None:
        result = await self._session.execute(
            select(ProposalDocumentORM).where(
                ProposalDocumentORM.id == document_id,
                ProposalDocumentORM.tenant_id == tenant_id,
                ProposalDocumentORM.case_id == case_id,
            )
        )
        return result.scalar_one_or_none()

    async def get_draft(
        self, tenant_id: str, case_id: str | None, document_id: str
    ) -> ProposalDraftORM | None:
        result = await self._session.execute(
            select(ProposalDraftORM).where(
                ProposalDraftORM.tenant_id == tenant_id,
                ProposalDraftORM.case_id == case_id,
                ProposalDraftORM.document_id == document_id,
                ProposalDraftORM.is_active.is_(True),
            )
        )
        return result.scalar_one_or_none()

    async def save_draft(
        self,
        tenant_id: str,
        case_id: str | None,
        document_id: str,
        expected_row_version: int,
        payload: ProposalDraftPayload,
        *,
        editor_id: str | None,
        creation_mode: str | None = None,
    ) -> ProposalDraftORM:
        result = await self._session.execute(
            update(ProposalDraftORM)
            .where(
                ProposalDraftORM.tenant_id == tenant_id,
                ProposalDraftORM.case_id == case_id,
                ProposalDraftORM.document_id == document_id,
                ProposalDraftORM.is_active.is_(True),
                ProposalDraftORM.row_version == expected_row_version,
            )
            .values(
                content=payload.content.model_dump(mode="json"),
                pricing=payload.pricing.model_dump(mode="json"),
                presentation=payload.presentation.model_dump(mode="json"),
                editor_id=editor_id,
                **({"creation_mode": creation_mode} if creation_mode is not None else {}),
                row_version=expected_row_version + 1,
                updated_at=_utcnow(),
            )
        )
        if result.rowcount != 1:
            # A concurrent request may have finalized this draft between the
            # optimistic update and lookup. It is a stale-write conflict, not
            # an authorization/not-found error; callers map it to HTTP 409.
            existing = await self._session.scalar(
                select(ProposalDraftORM.id).where(
                    ProposalDraftORM.tenant_id == tenant_id,
                    ProposalDraftORM.case_id == case_id,
                    ProposalDraftORM.document_id == document_id,
                )
            )
            if existing is None:
                raise ProposalTenantNotFound("proposal draft does not exist in this tenant/case")
            raise ProposalDomainConflict("draft ETag does not match the current row version")
        saved = await self.get_draft(tenant_id, case_id, document_id)
        assert saved is not None
        return saved

    async def next_revision_sequence(self, tenant_id: str, case_id: str | None, document_id: str) -> int:
        result = await self._session.execute(
            select(ProposalRevisionORM.sequence)
            .where(
                ProposalRevisionORM.tenant_id == tenant_id,
                ProposalRevisionORM.case_id == case_id,
                ProposalRevisionORM.document_id == document_id,
            )
            .order_by(ProposalRevisionORM.sequence.desc())
            .limit(1)
        )
        return (result.scalar_one_or_none() or 0) + 1


class ProposalService:
    """Caller-owned commands; each integrity-prone flush uses a savepoint."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._repository = ProposalRepository(session)

    @staticmethod
    def etag(draft: ProposalDraftORM) -> str:
        return f'"{draft.row_version}"'

    async def _savepoint(self) -> AsyncSessionTransaction:
        """Open a nested transaction before changes can poison the caller scope."""
        return await self._session.begin_nested()

    async def _flush_or_conflict(
        self,
        savepoint: AsyncSessionTransaction,
        message: str,
        *,
        commit: bool = True,
    ) -> None:
        try:
            await self._session.flush()
            if commit:
                await savepoint.commit()
        except IntegrityError as error:
            await savepoint.rollback()
            raise ProposalDomainConflict(message) from error
        except Exception:
            await savepoint.rollback()
            raise

    async def create_document(
        self,
        tenant_id: str,
        case_id: str | None,
        payload: ProposalDraftPayload,
        *,
        actor_id: str | None = None,
        creation_mode: str = "manual",
    ) -> ProposalDraftORM:
        """Create a document and active draft, preserving the caller transaction."""
        await self._repository.require_case(tenant_id, case_id)
        savepoint = await self._savepoint()
        document_id, draft_id = _id(), _id()
        document = ProposalDocumentORM(
            id=document_id,
            tenant_id=tenant_id,
            case_id=case_id,
            creation_mode=creation_mode,
        )
        draft = ProposalDraftORM(
            id=draft_id,
            tenant_id=tenant_id,
            case_id=case_id,
            document_id=document_id,
            editor_id=actor_id,
            creation_mode=creation_mode,
            content=payload.content.model_dump(mode="json"),
            pricing=payload.pricing.model_dump(mode="json"),
            presentation=payload.presentation.model_dump(mode="json"),
        )
        document.active_draft_id = draft_id
        self._session.add_all((document, draft))
        self._add_outbox(
            tenant_id,
            case_id,
            document_id,
            "proposal.document.created",
            f"document:{document_id}",
            {"document_id": document_id, "actor_id": actor_id, "creation_mode": creation_mode},
        )
        await self._flush_or_conflict(savepoint, "proposal document already exists for this tenant/case")
        return draft

    async def open_draft(
        self,
        tenant_id: str,
        case_id: str | None,
        document_id: str,
        *,
        editor_id: str | None = None,
    ) -> ProposalDraftORM:
        """Seed a new edit draft from the latest revision, preserving lineage."""
        document = await self._repository.get_document(tenant_id, case_id, document_id)
        if document is None:
            raise ProposalTenantNotFound("proposal document does not exist in this tenant/case")
        if document.accepted_revision_id is not None:
            raise ProposalDomainConflict("accepted proposal documents cannot be reopened")
        active = await self._repository.get_draft(tenant_id, case_id, document_id)
        if active is not None:
            return active
        if document.latest_revision_id is None:
            raise ProposalDomainConflict("proposal document has no revision to reopen")
        revision = await self._session.get(ProposalRevisionORM, document.latest_revision_id)
        if revision is None or revision.tenant_id != tenant_id or revision.case_id != case_id:
            raise ProposalTenantNotFound("proposal revision does not exist in this tenant/case")
        savepoint = await self._savepoint()
        draft = ProposalDraftORM(
            id=_id(),
            tenant_id=tenant_id,
            case_id=case_id,
            document_id=document_id,
            base_revision_id=revision.id,
            editor_id=editor_id,
            creation_mode=revision.creation_mode,
            content=revision.content,
            pricing=revision.pricing,
            presentation=revision.presentation,
        )
        document.active_draft_id = draft.id
        document.status = "draft"
        self._session.add(draft)
        self._add_outbox(
            tenant_id,
            case_id,
            document_id,
            "proposal.draft.opened",
            f"draft-open:{document_id}:{revision.id}",
            {"document_id": document_id, "base_revision_id": revision.id, "actor_id": editor_id},
        )
        await self._flush_or_conflict(savepoint, "proposal draft could not be opened")
        return draft

    async def save_draft(
        self,
        tenant_id: str,
        case_id: str | None,
        document_id: str,
        expected_etag: str,
        payload: ProposalDraftPayload,
        *,
        actor_id: str | None = None,
        creation_mode: str | None = None,
    ) -> ProposalDraftORM:
        expected_version = self._parse_etag(expected_etag)
        savepoint = await self._savepoint()
        try:
            draft = await self._repository.save_draft(
                tenant_id,
                case_id,
                document_id,
                expected_version,
                payload,
                editor_id=actor_id,
                creation_mode=creation_mode,
            )
            self._add_outbox(
                tenant_id,
                case_id,
                document_id,
                "proposal.draft.saved",
                f"draft-save:{document_id}:{draft.id}:{draft.row_version}",
                {"document_id": document_id, "row_version": draft.row_version, "actor_id": actor_id},
            )
            await self._flush_or_conflict(savepoint, "proposal draft save could not be recorded")
            return draft
        except Exception:
            if savepoint.is_active:
                await savepoint.rollback()
            raise

    async def ensure_draft(
        self,
        tenant_id: str,
        case_id: str | None,
        payload: ProposalDraftPayload,
        *,
        actor_id: str | None = None,
        creation_mode: str,
    ) -> ProposalDraftORM:
        """Create the case aggregate once; later intents update its active draft.

        The mode is copied when the document is first created and is never read
        from a mutable tenant setting again.
        """
        document = await self._repository.get_document_for_case(tenant_id, case_id)
        if document is None:
            return await self.create_document(
                tenant_id, case_id, payload, actor_id=actor_id, creation_mode=creation_mode
            )
        if document.accepted_revision_id is not None:
            raise ProposalDomainConflict("accepted proposal documents cannot be changed")
        draft = await self._repository.get_draft(tenant_id, case_id, document.id)
        if draft is None:
            draft = await self.open_draft(tenant_id, case_id, document.id, editor_id=actor_id)
        # A tenant setting is resolved per intent. Existing immutable revisions
        # retain their own mode; the newly-updated draft records this intent's.
        return await self.save_draft(
            tenant_id,
            case_id,
            document.id,
            self.etag(draft),
            payload,
            actor_id=actor_id,
            creation_mode=creation_mode,
        )

    async def create_revision(
        self,
        tenant_id: str,
        case_id: str | None,
        document_id: str,
        *,
        created_by: str | None = None,
        classification: str | None = None,
        status: str = "draft",
        render_version: str | None = None,
        schema_version: str | None = None,
    ) -> ProposalRevisionORM:
        document = await self._repository.get_document(tenant_id, case_id, document_id)
        draft = await self._repository.get_draft(tenant_id, case_id, document_id)
        if document is None or draft is None:
            raise ProposalTenantNotFound("proposal draft does not exist in this tenant/case")
        sequence = await self._repository.next_revision_sequence(tenant_id, case_id, document_id)
        payload = ProposalDraftPayload.model_validate(
            {"content": draft.content, "pricing": draft.pricing, "presentation": draft.presentation}
        )
        savepoint = await self._savepoint()
        revision = ProposalRevisionORM(
            id=_id(), tenant_id=tenant_id, case_id=case_id, document_id=document_id,
            parent_revision_id=draft.base_revision_id, creation_mode=draft.creation_mode,
            sequence=sequence, status=status, classification=classification,
            content_hash=_snapshot_hash(payload), content=draft.content,
            pricing=draft.pricing, presentation=draft.presentation, render_version=render_version,
            schema_version=schema_version, created_by=created_by,
        )
        self._session.add(revision)
        # Flush the revision before document pointers reference it under SQLite FK checks.
        await self._flush_or_conflict(savepoint, "proposal revision sequence already exists", commit=False)
        draft.is_active = False
        document.active_draft_id = None
        document.latest_revision_id = revision.id
        if status == "sent":
            document.active_sent_revision_id = revision.id
        document.row_version += 1
        self._add_outbox(
            tenant_id, case_id, document_id, "proposal.revision.created", f"revision:{document_id}:{sequence}",
            {"document_id": document_id, "revision_id": revision.id, "sequence": sequence},
        )
        await self._flush_or_conflict(savepoint, "proposal revision sequence already exists")
        return revision

    async def accept_revision(
        self,
        tenant_id: str,
        case_id: str | None,
        document_id: str,
        revision_id: str,
        *,
        accepted_by: str | None = None,
    ) -> ProposalAcceptanceORM:
        revision = (
            await self._session.execute(
                select(ProposalRevisionORM).where(
                    ProposalRevisionORM.id == revision_id,
                    ProposalRevisionORM.tenant_id == tenant_id,
                    ProposalRevisionORM.case_id == case_id,
                    ProposalRevisionORM.document_id == document_id,
                )
            )
        ).scalar_one_or_none()
        document = await self._repository.get_document(tenant_id, case_id, document_id)
        if revision is None or document is None:
            raise ProposalTenantNotFound("proposal revision does not exist in this tenant/case")
        if document.accepted_revision_id is not None:
            raise ProposalDomainConflict("proposal document already has an acceptance")
        contract = {"content": revision.content, "pricing": revision.pricing, "presentation": revision.presentation}
        contract_hash = hashlib.sha256(
            json.dumps(contract, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        savepoint = await self._savepoint()
        acceptance = ProposalAcceptanceORM(
            id=_id(), tenant_id=tenant_id, case_id=case_id, document_id=document_id,
            revision_id=revision_id, accepted_by=accepted_by, contract=contract, contract_hash=contract_hash,
        )
        document.status = "accepted"
        document.accepted_revision_id = revision_id
        self._session.add(acceptance)
        self._add_outbox(
            tenant_id, case_id, document_id, "proposal.accepted", f"acceptance:{document_id}",
            {"document_id": document_id, "revision_id": revision_id},
        )
        await self._flush_or_conflict(savepoint, "proposal document already has an acceptance")
        return acceptance

    def _add_outbox(
        self, tenant_id: str, case_id: str | None, aggregate_id: str, event_type: str,
        idempotency_key: str, payload: dict,
    ) -> None:
        self._session.add(OutboxEventORM(
            id=_id(), tenant_id=tenant_id, case_id=case_id, aggregate_type="proposal_document",
            aggregate_id=aggregate_id, event_type=event_type, idempotency_key=idempotency_key,
            payload=payload,
        ))

    @staticmethod
    def _parse_etag(etag: str) -> int:
        if not etag.startswith('"') or not etag.endswith('"'):
            raise ProposalDomainConflict("expected a strong proposal draft ETag")
        try:
            version = int(etag[1:-1])
        except ValueError as error:
            raise ProposalDomainConflict("expected a strong proposal draft ETag") from error
        if version < 1:
            raise ProposalDomainConflict("expected a positive proposal draft ETag")
        return version


__all__ = [
    "ProposalDomainConflict",
    "ProposalRepository",
    "ProposalService",
    "ProposalTenantNotFound",
]
