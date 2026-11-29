"""Add immutable Campfire definition references to scheduled prompts.

Revision ID: campfire_prompt_definition_identity_20260916
Revises: notices_route_conditions_20260826
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import context, op

revision = "campfire_prompt_definition_identity_20260916"
down_revision = "notices_route_conditions_20260826"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Add a nullable reference so historical prompt rows remain readable."""
    has_definition_id = False
    if not context.is_offline_mode():
        columns = {
            column["name"]
            for column in sa.inspect(op.get_bind()).get_columns("campfire_prompts")
        }
        has_definition_id = "definition_id" in columns
    with op.batch_alter_table("campfire_prompts") as batch_op:
        # Scheduled rows now retain the definition's freely editable display
        # label, whose existing definition schema allows up to 20 characters.
        batch_op.alter_column(
            "schedule_kind", existing_type=sa.String(length=10), type_=sa.String(length=20)
        )
        if not has_definition_id:
            batch_op.add_column(sa.Column("definition_id", sa.String(length=64), nullable=True))
            batch_op.create_index("ix_campfire_prompts_definition_id", ["definition_id"])


def downgrade() -> None:
    raise NotImplementedError("Campfire prompt identity migration is forward-only; restore a backup.")
