"""Enforce one-draft-per-company with a partial unique index.

Adds a partial unique index so a company can never hold two rows with
``status='draft'`` at once. The application already enforces this invariant,
but a concurrent first-save in the no-draft bootstrap window could insert two
drafts and make ``get_draft()`` raise ``MultipleResultsFound``. The partial
index makes that failure mode impossible instead of latent. Other statuses
(``published``/``archived``) intentionally keep multiple rows per company.

Revision ID: website_cms_draft_unique_20260917
Revises: website_cms_20260917
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import context, op

revision = "website_cms_draft_unique_20260917"
down_revision = "website_cms_20260917"
branch_labels = None
depends_on = None

_INDEX_NAME = "ux_website_landing_revisions_one_draft"


def _index_exists() -> bool:
    """Return True when the partial unique index (or its table) already exists.

    Mirrors the guarded behavior of the parent migration so both the fresh-``upgrade``
    path and the ``create_all`` + ``stamp`` path (where ORM metadata already created
    the index) settle on the same end state.
    """
    inspector = sa.inspect(op.get_bind())
    if not inspector.has_table("website_landing_revisions"):
        return True
    return any(index["name"] == _INDEX_NAME for index in inspector.get_indexes("website_landing_revisions"))


def upgrade() -> None:
    if not context.is_offline_mode() and _index_exists():
        return
    op.create_index(
        _INDEX_NAME,
        "website_landing_revisions",
        ["company_id"],
        unique=True,
        postgresql_where=sa.text("status = 'draft'"),
        sqlite_where=sa.text("status = 'draft'"),
    )


def downgrade() -> None:
    raise NotImplementedError("Website CMS migration is forward-only; restore a backup.")
