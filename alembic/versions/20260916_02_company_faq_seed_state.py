"""Persist starter FAQ seed state to preserve intentional delete-all actions.

Revision ID: company_faq_seed_state_20260916
Revises: campfire_prompt_definition_identity_20260916
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import context, op

revision = "company_faq_seed_state_20260916"
down_revision = "campfire_prompt_definition_identity_20260916"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if not context.is_offline_mode() and sa.inspect(op.get_bind()).has_table("company_faq_seed_state"):
        return
    op.create_table(
        "company_faq_seed_state",
        sa.Column("company_id", sa.String(length=64), nullable=False),
        sa.Column("seeded_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"]),
        sa.PrimaryKeyConstraint("company_id"),
    )


def downgrade() -> None:
    raise NotImplementedError("FAQ seed-state migration is forward-only; restore a backup.")
