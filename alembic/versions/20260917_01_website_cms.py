"""Add the tenant-scoped Website CMS content/media/sync tables.

Revision ID: website_cms_20260917
Revises: company_faq_seed_state_20260916
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import context, op

revision = "website_cms_20260917"
down_revision = "company_faq_seed_state_20260916"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if not context.is_offline_mode() and sa.inspect(op.get_bind()).has_table("website_landing_revisions"):
        return
    op.create_table(
        "website_landing_revisions",
        sa.Column("id", sa.String(64), nullable=False),
        sa.Column("company_id", sa.String(64), sa.ForeignKey("companies.id"), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("content", sa.JSON(), nullable=False),
        sa.Column("row_version", sa.Integer(), nullable=False),
        sa.Column("change_note", sa.String(500), nullable=True),
        sa.Column("publish_requested_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("publish_requested_by", sa.String(255), nullable=True),
        sa.Column("created_by", sa.String(255), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("published_by", sa.String(255), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_website_landing_revisions_company_status",
        "website_landing_revisions",
        ["company_id", "status"],
    )
    op.create_index(
        "ix_website_landing_revisions_company_version",
        "website_landing_revisions",
        ["company_id", "version"],
        unique=True,
    )

    op.create_table(
        "website_media",
        sa.Column("id", sa.String(64), nullable=False),
        sa.Column("company_id", sa.String(64), sa.ForeignKey("companies.id"), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("mime_type", sa.String(100), nullable=False),
        sa.Column("byte_size", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("width", sa.Integer(), nullable=True),
        sa.Column("height", sa.Integer(), nullable=True),
        sa.Column("renditions", sa.JSON(), nullable=False),
        sa.Column("alt_text", sa.String(512), nullable=True),
        sa.Column("created_by", sa.String(255), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_website_media_company_kind", "website_media", ["company_id", "kind"])

    op.create_table(
        "website_google_sync",
        sa.Column("company_id", sa.String(64), sa.ForeignKey("companies.id"), nullable=False),
        sa.Column("place_id", sa.String(255), nullable=True),
        sa.Column("last_synced_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("live_rating", sa.Float(), nullable=True),
        sa.Column("live_review_count", sa.Integer(), nullable=True),
        sa.Column("latest_reviews", sa.JSON(), nullable=True),
        sa.Column("sync_status", sa.String(32), nullable=True),
        sa.Column("last_error", sa.String(2000), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("company_id"),
    )


def downgrade() -> None:
    raise NotImplementedError("Website CMS migration is forward-only; restore a backup.")
