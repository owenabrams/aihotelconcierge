"""Merge independent proposal-mode and catalogue-publication migrations.

Revision ID: catalogue_proposal_merge_20260826
Revises: catalogue_publication_20260826, proposal_mode_snapshots_20260826
"""

from __future__ import annotations

revision = "catalogue_proposal_merge_20260826"
down_revision = ("catalogue_publication_20260826", "proposal_mode_snapshots_20260826")
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Join independent forward-only schema branches."""


def downgrade() -> None:
    raise NotImplementedError("Catalogue and proposal migrations are forward-only; restore a backup.")
