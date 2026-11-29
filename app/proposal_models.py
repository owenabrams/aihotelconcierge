# ruff: noqa: E501
"""ORM models for the additive normalized proposal aggregate."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.state_schema import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class ProposalDocumentORM(Base):
    """Tenant-owned proposal aggregate root; a case association is optional."""

    __tablename__ = "proposal_documents"
    __table_args__ = (
        UniqueConstraint("tenant_id", "case_id", name="uq_proposal_documents_tenant_case"),
        Index("ix_proposal_documents_tenant_case", "tenant_id", "case_id"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), ForeignKey("companies.id"), nullable=False)
    case_id: Mapped[str | None] = mapped_column(String(64), ForeignKey("cases.id"), nullable=True)
    creation_mode: Mapped[str] = mapped_column(String(32), nullable=False, default="manual")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="draft")
    active_draft_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    latest_revision_id: Mapped[str | None] = mapped_column(
        String(64),
        ForeignKey("proposal_revisions.id", name="fk_proposal_documents_latest_revision", use_alter=True),
        nullable=True,
    )
    active_sent_revision_id: Mapped[str | None] = mapped_column(
        String(64),
        ForeignKey("proposal_revisions.id", name="fk_proposal_documents_active_sent_revision", use_alter=True),
        nullable=True,
    )
    accepted_revision_id: Mapped[str | None] = mapped_column(
        String(64),
        ForeignKey("proposal_revisions.id", name="fk_proposal_documents_accepted_revision", use_alter=True),
        nullable=True,
    )
    row_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )


class ProposalDraftORM(Base):
    """A mutable proposal payload. At most one draft is active per document."""

    __tablename__ = "proposal_drafts"
    __table_args__ = (
        Index(
            "uq_proposal_drafts_active_document",
            "document_id",
            unique=True,
            sqlite_where=text("is_active = 1"),
            postgresql_where=text("is_active"),
        ),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), ForeignKey("companies.id"), nullable=False)
    case_id: Mapped[str | None] = mapped_column(String(64), ForeignKey("cases.id"), nullable=True)
    document_id: Mapped[str] = mapped_column(String(64), ForeignKey("proposal_documents.id"), nullable=False)
    base_revision_id: Mapped[str | None] = mapped_column(
        String(64),
        ForeignKey("proposal_revisions.id", name="fk_proposal_drafts_base_revision", use_alter=True),
        nullable=True,
    )
    editor_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    content: Mapped[dict] = mapped_column(JSON, nullable=False)
    pricing: Mapped[dict] = mapped_column(JSON, nullable=False)
    presentation: Mapped[dict] = mapped_column(JSON, nullable=False)
    row_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )
    # Kept last to match the additive migration column order exactly.
    creation_mode: Mapped[str] = mapped_column(
        String(32), nullable=False, server_default="automatic_zuri"
    )


class ProposalRevisionORM(Base):
    """Immutable, renderable snapshot minted from a draft."""

    __tablename__ = "proposal_revisions"
    __table_args__ = (
        UniqueConstraint("document_id", "sequence", name="uq_proposal_revisions_document_sequence"),
        Index("ix_proposal_revisions_tenant_case", "tenant_id", "case_id"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), ForeignKey("companies.id"), nullable=False)
    case_id: Mapped[str | None] = mapped_column(String(64), ForeignKey("cases.id"), nullable=True)
    document_id: Mapped[str] = mapped_column(String(64), ForeignKey("proposal_documents.id"), nullable=False)
    parent_revision_id: Mapped[str | None] = mapped_column(String(64), ForeignKey("proposal_revisions.id"), nullable=True)
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="draft")
    classification: Mapped[str | None] = mapped_column(String(64), nullable=True)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    content: Mapped[dict] = mapped_column(JSON, nullable=False)
    pricing: Mapped[dict] = mapped_column(JSON, nullable=False)
    presentation: Mapped[dict] = mapped_column(JSON, nullable=False)
    render_version: Mapped[str | None] = mapped_column(String(128), nullable=True)
    schema_version: Mapped[str | None] = mapped_column(String(128), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)
    created_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # Kept last to match the additive migration column order exactly.
    creation_mode: Mapped[str] = mapped_column(
        String(32), nullable=False, server_default="automatic_zuri"
    )


class ProposalApprovalORM(Base):
    __tablename__ = "proposal_approvals"
    __table_args__ = (UniqueConstraint("revision_id", "actor_id", name="uq_proposal_approvals_revision_actor"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), ForeignKey("companies.id"), nullable=False)
    case_id: Mapped[str | None] = mapped_column(String(64), ForeignKey("cases.id"), nullable=True)
    revision_id: Mapped[str] = mapped_column(String(64), ForeignKey("proposal_revisions.id"), nullable=False)
    actor_id: Mapped[str] = mapped_column(String(255), nullable=False)
    decision: Mapped[str] = mapped_column(String(32), nullable=False)
    note: Mapped[str | None] = mapped_column(String(2_000), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)


class ProposalDeliveryORM(Base):
    __tablename__ = "proposal_deliveries"
    __table_args__ = (
        UniqueConstraint("tenant_id", "idempotency_key", name="uq_proposal_deliveries_tenant_idempotency"),
        Index("ix_proposal_deliveries_revision", "revision_id"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), ForeignKey("companies.id"), nullable=False)
    case_id: Mapped[str | None] = mapped_column(String(64), ForeignKey("cases.id"), nullable=True)
    revision_id: Mapped[str] = mapped_column(String(64), ForeignKey("proposal_revisions.id"), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(255), nullable=False)
    channel: Mapped[str] = mapped_column(String(32), nullable=False)
    provider: Mapped[str | None] = mapped_column(String(64), nullable=True)
    recipient: Mapped[str | None] = mapped_column(String(255), nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")
    error: Mapped[str | None] = mapped_column(String(2_000), nullable=True)
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)


class ProposalAccessLinkORM(Base):
    __tablename__ = "proposal_access_links"
    __table_args__ = (
        UniqueConstraint("token_hash", name="uq_proposal_access_links_token_hash"),
        Index("ix_proposal_access_links_revision", "revision_id"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), ForeignKey("companies.id"), nullable=False)
    case_id: Mapped[str | None] = mapped_column(String(64), ForeignKey("cases.id"), nullable=True)
    revision_id: Mapped[str] = mapped_column(String(64), ForeignKey("proposal_revisions.id"), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(128), nullable=False)
    scopes: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    used_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)


class ProposalAcceptanceORM(Base):
    __tablename__ = "proposal_acceptances"
    __table_args__ = (UniqueConstraint("document_id", name="uq_proposal_acceptances_document"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), ForeignKey("companies.id"), nullable=False)
    case_id: Mapped[str | None] = mapped_column(String(64), ForeignKey("cases.id"), nullable=True)
    document_id: Mapped[str] = mapped_column(String(64), ForeignKey("proposal_documents.id"), nullable=False)
    revision_id: Mapped[str] = mapped_column(String(64), ForeignKey("proposal_revisions.id"), nullable=False)
    accepted_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    contract: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    contract_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    artifacts: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    accepted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)


class ProposalArtifactORM(Base):
    """Relational metadata for immutable external rendered artifacts."""

    __tablename__ = "proposal_artifacts"
    __table_args__ = (UniqueConstraint("revision_id", "kind", name="uq_proposal_artifacts_revision_kind"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), ForeignKey("companies.id"), nullable=False)
    case_id: Mapped[str | None] = mapped_column(String(64), ForeignKey("cases.id"), nullable=True)
    revision_id: Mapped[str] = mapped_column(String(64), ForeignKey("proposal_revisions.id"), nullable=False)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    object_key: Mapped[str] = mapped_column(String(2_048), nullable=False)
    content_type: Mapped[str] = mapped_column(String(255), nullable=False)
    byte_length: Mapped[int] = mapped_column(Integer, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    renderer_version: Mapped[str | None] = mapped_column(String(128), nullable=True)
    schema_version: Mapped[str | None] = mapped_column(String(128), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)


class OutboxEventORM(Base):
    __tablename__ = "outbox_events"
    __table_args__ = (
        UniqueConstraint("tenant_id", "idempotency_key", name="uq_outbox_events_tenant_idempotency"),
        Index("ix_outbox_events_pending", "tenant_id", "published_at", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), ForeignKey("companies.id"), nullable=False)
    case_id: Mapped[str | None] = mapped_column(String(64), ForeignKey("cases.id"), nullable=True)
    aggregate_type: Mapped[str] = mapped_column(String(64), nullable=False)
    aggregate_id: Mapped[str] = mapped_column(String(64), nullable=False)
    event_type: Mapped[str] = mapped_column(String(128), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(255), nullable=False)
    payload: Mapped[dict] = mapped_column(JSON, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_error: Mapped[str | None] = mapped_column(String(2_000), nullable=True)
    available_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


__all__ = [
    "OutboxEventORM",
    "ProposalAcceptanceORM",
    "ProposalAccessLinkORM",
    "ProposalApprovalORM",
    "ProposalArtifactORM",
    "ProposalDeliveryORM",
    "ProposalDocumentORM",
    "ProposalDraftORM",
    "ProposalRevisionORM",
]
