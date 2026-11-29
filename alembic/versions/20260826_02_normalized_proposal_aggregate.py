"""Add normalized, additive proposal aggregate foundations.

Revision ID: proposal_aggregate_20260826
Revises: 20260826_01
Create Date: 2026-08-26

The legacy SafariCase.proposals JSON write path remains untouched. These tables
are the forward relational aggregate and deliberately support proposal documents
that do not yet belong to a persisted case.
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import context, op

revision = "proposal_aggregate_20260826"
down_revision = "20260826_01"
branch_labels = None
depends_on = None


def _tenant_case_columns() -> list[sa.Column]:
    return [
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("case_id", sa.String(length=64), nullable=True),
    ]


def _tenant_case_fks() -> list[sa.ForeignKeyConstraint]:
    return [
        sa.ForeignKeyConstraint(["tenant_id"], ["companies.id"]),
        sa.ForeignKeyConstraint(["case_id"], ["cases.id"]),
    ]


def upgrade() -> None:
    # ``create_all`` metadata contains the current additive tables. Deployments
    # that first stamp the frozen baseline can therefore safely upgrade to head.
    if not context.is_offline_mode() and sa.inspect(op.get_bind()).has_table("proposal_documents"):
        return
    op.create_table(
        "proposal_documents",
        sa.Column("id", sa.String(length=64), nullable=False),
        *_tenant_case_columns(),
        sa.Column("creation_mode", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("active_draft_id", sa.String(length=64), nullable=True),
        sa.Column("latest_revision_id", sa.String(length=64), nullable=True),
        sa.Column("active_sent_revision_id", sa.String(length=64), nullable=True),
        sa.Column("accepted_revision_id", sa.String(length=64), nullable=True),
        sa.Column("row_version", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        *_tenant_case_fks(),
        sa.ForeignKeyConstraint(
            ["latest_revision_id"], ["proposal_revisions.id"],
            name="fk_proposal_documents_latest_revision", use_alter=True,
        ),
        sa.ForeignKeyConstraint(
            ["active_sent_revision_id"], ["proposal_revisions.id"],
            name="fk_proposal_documents_active_sent_revision", use_alter=True,
        ),
        sa.ForeignKeyConstraint(
            ["accepted_revision_id"], ["proposal_revisions.id"],
            name="fk_proposal_documents_accepted_revision", use_alter=True,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "case_id", name="uq_proposal_documents_tenant_case"),
    )
    op.create_index("ix_proposal_documents_tenant_case", "proposal_documents", ["tenant_id", "case_id"])
    op.create_table(
        "proposal_drafts",
        sa.Column("id", sa.String(length=64), nullable=False),
        *_tenant_case_columns(),
        sa.Column("document_id", sa.String(length=64), nullable=False),
        sa.Column("base_revision_id", sa.String(length=64), nullable=True),
        sa.Column("editor_id", sa.String(length=255), nullable=True),
        sa.Column("content", sa.JSON(), nullable=False),
        sa.Column("pricing", sa.JSON(), nullable=False),
        sa.Column("presentation", sa.JSON(), nullable=False),
        sa.Column("row_version", sa.Integer(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        *_tenant_case_fks(),
        sa.ForeignKeyConstraint(["document_id"], ["proposal_documents.id"]),
        sa.ForeignKeyConstraint(
            ["base_revision_id"], ["proposal_revisions.id"],
            name="fk_proposal_drafts_base_revision", use_alter=True,
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "uq_proposal_drafts_active_document",
        "proposal_drafts",
        ["document_id"],
        unique=True,
        sqlite_where=sa.text("is_active = 1"),
        postgresql_where=sa.text("is_active"),
    )
    op.create_table(
        "proposal_revisions",
        sa.Column("id", sa.String(length=64), nullable=False),
        *_tenant_case_columns(),
        sa.Column("document_id", sa.String(length=64), nullable=False),
        sa.Column("parent_revision_id", sa.String(length=64), nullable=True),
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("classification", sa.String(length=64), nullable=True),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("content", sa.JSON(), nullable=False),
        sa.Column("pricing", sa.JSON(), nullable=False),
        sa.Column("presentation", sa.JSON(), nullable=False),
        sa.Column("render_version", sa.String(length=128), nullable=True),
        sa.Column("schema_version", sa.String(length=128), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by", sa.String(length=255), nullable=True),
        *_tenant_case_fks(),
        sa.ForeignKeyConstraint(["document_id"], ["proposal_documents.id"]),
        sa.ForeignKeyConstraint(["parent_revision_id"], ["proposal_revisions.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("document_id", "sequence", name="uq_proposal_revisions_document_sequence"),
    )
    op.create_index("ix_proposal_revisions_tenant_case", "proposal_revisions", ["tenant_id", "case_id"])
    if op.get_bind().dialect.name == "postgresql":
        op.create_foreign_key(
            "fk_proposal_documents_latest_revision",
            "proposal_documents",
            "proposal_revisions",
            ["latest_revision_id"],
            ["id"],
        )
        op.create_foreign_key(
            "fk_proposal_documents_active_sent_revision",
            "proposal_documents",
            "proposal_revisions",
            ["active_sent_revision_id"],
            ["id"],
        )
        op.create_foreign_key(
            "fk_proposal_documents_accepted_revision",
            "proposal_documents",
            "proposal_revisions",
            ["accepted_revision_id"],
            ["id"],
        )
        op.create_foreign_key(
            "fk_proposal_drafts_base_revision",
            "proposal_drafts",
            "proposal_revisions",
            ["base_revision_id"],
            ["id"],
        )
    op.create_table(
        "proposal_approvals",
        sa.Column("id", sa.String(length=64), nullable=False), *_tenant_case_columns(),
        sa.Column("revision_id", sa.String(length=64), nullable=False),
        sa.Column("actor_id", sa.String(length=255), nullable=False),
        sa.Column("decision", sa.String(length=32), nullable=False),
        sa.Column("note", sa.String(length=2000), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False), *_tenant_case_fks(),
        sa.ForeignKeyConstraint(["revision_id"], ["proposal_revisions.id"]), sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("revision_id", "actor_id", name="uq_proposal_approvals_revision_actor"),
    )
    op.create_table(
        "proposal_deliveries",
        sa.Column("id", sa.String(length=64), nullable=False), *_tenant_case_columns(),
        sa.Column("revision_id", sa.String(length=64), nullable=False),
        sa.Column("idempotency_key", sa.String(length=255), nullable=False),
        sa.Column("channel", sa.String(length=32), nullable=False),
        sa.Column("provider", sa.String(length=64), nullable=True),
        sa.Column("recipient", sa.String(length=255), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("error", sa.String(length=2000), nullable=True),
        sa.Column("attempt_count", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False), *_tenant_case_fks(),
        sa.ForeignKeyConstraint(["revision_id"], ["proposal_revisions.id"]), sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "idempotency_key", name="uq_proposal_deliveries_tenant_idempotency"),
    )
    op.create_index("ix_proposal_deliveries_revision", "proposal_deliveries", ["revision_id"])
    op.create_table(
        "proposal_access_links",
        sa.Column("id", sa.String(length=64), nullable=False), *_tenant_case_columns(),
        sa.Column("revision_id", sa.String(length=64), nullable=False),
        sa.Column("token_hash", sa.String(length=128), nullable=False),
        sa.Column("scopes", sa.JSON(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("used_by", sa.String(length=255), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False), *_tenant_case_fks(),
        sa.ForeignKeyConstraint(["revision_id"], ["proposal_revisions.id"]), sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("token_hash", name="uq_proposal_access_links_token_hash"),
    )
    op.create_index("ix_proposal_access_links_revision", "proposal_access_links", ["revision_id"])
    op.create_table(
        "proposal_acceptances",
        sa.Column("id", sa.String(length=64), nullable=False), *_tenant_case_columns(),
        sa.Column("document_id", sa.String(length=64), nullable=False),
        sa.Column("revision_id", sa.String(length=64), nullable=False),
        sa.Column("accepted_by", sa.String(length=255), nullable=True),
        sa.Column("contract", sa.JSON(), nullable=False),
        sa.Column("contract_hash", sa.String(length=64), nullable=True),
        sa.Column("artifacts", sa.JSON(), nullable=False),
        sa.Column("accepted_at", sa.DateTime(timezone=True), nullable=False),
        *_tenant_case_fks(), sa.ForeignKeyConstraint(["document_id"], ["proposal_documents.id"]),
        sa.ForeignKeyConstraint(["revision_id"], ["proposal_revisions.id"]), sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("document_id", name="uq_proposal_acceptances_document"),
    )
    op.create_table(
        "proposal_artifacts",
        sa.Column("id", sa.String(length=64), nullable=False), *_tenant_case_columns(),
        sa.Column("revision_id", sa.String(length=64), nullable=False), sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("object_key", sa.String(length=2048), nullable=False), sa.Column("content_type", sa.String(length=255), nullable=False),
        sa.Column("byte_length", sa.Integer(), nullable=False), sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("renderer_version", sa.String(length=128), nullable=True), sa.Column("schema_version", sa.String(length=128), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False), *_tenant_case_fks(),
        sa.ForeignKeyConstraint(["revision_id"], ["proposal_revisions.id"]), sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("revision_id", "kind", name="uq_proposal_artifacts_revision_kind"),
    )
    op.create_table(
        "outbox_events",
        sa.Column("id", sa.String(length=64), nullable=False), *_tenant_case_columns(),
        sa.Column("aggregate_type", sa.String(length=64), nullable=False), sa.Column("aggregate_id", sa.String(length=64), nullable=False),
        sa.Column("event_type", sa.String(length=128), nullable=False), sa.Column("idempotency_key", sa.String(length=255), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False), sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("attempt_count", sa.Integer(), nullable=False), sa.Column("last_error", sa.String(length=2000), nullable=True),
        sa.Column("available_at", sa.DateTime(timezone=True), nullable=True), sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True), *_tenant_case_fks(), sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "idempotency_key", name="uq_outbox_events_tenant_idempotency"),
    )
    op.create_index("ix_outbox_events_pending", "outbox_events", ["tenant_id", "published_at", "created_at"])


def downgrade() -> None:
    raise NotImplementedError("The normalized proposal aggregate migration is forward-only.")
