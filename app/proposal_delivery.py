"""Immutable revision rendering, artifact persistence, and exact scoped links."""

from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.artifacts import ArtifactStorage, content_addressed_artifact_id
from app.proposal_models import ProposalAccessLinkORM, ProposalArtifactORM, ProposalRevisionORM
from app.tools.proposal_generator import proposal_html_to_pdf, render_proposal_revision_html


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


async def mint_access_link(
    session: AsyncSession,
    revision: ProposalRevisionORM,
    *,
    scopes: list[str],
    expires_in: timedelta = timedelta(days=14),
) -> str:
    """Create a random, hashed, exact-revision credential; never persist raw token."""
    token = secrets.token_urlsafe(32)
    session.add(ProposalAccessLinkORM(
        id=secrets.token_hex(16), tenant_id=revision.tenant_id, case_id=revision.case_id,
        revision_id=revision.id, token_hash=token_hash(token), scopes=sorted(set(scopes)),
        expires_at=utcnow() + expires_in,
    ))
    await session.flush()
    return token


async def require_access_link(
    session: AsyncSession, token: str, revision_id: str, scope: str
) -> ProposalAccessLinkORM | None:
    result = await session.execute(select(ProposalAccessLinkORM).where(
        ProposalAccessLinkORM.token_hash == token_hash(token),
        ProposalAccessLinkORM.revision_id == revision_id,
    ))
    link = result.scalar_one_or_none()
    if link is None or link.revoked_at is not None:
        return None
    if link.expires_at is not None:
        expires_at = link.expires_at
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)
        if expires_at <= utcnow():
            return None
    if scope not in (link.scopes or []):
        return None
    return link


async def render_revision_artifacts(
    session: AsyncSession,
    storage: ArtifactStorage,
    revision: ProposalRevisionORM,
    *,
    client_name: str | None,
    accept_url: str,
) -> dict[str, ProposalArtifactORM]:
    """Render all proposal surfaces from one immutable revision snapshot only."""
    snapshot = {
        "sequence": revision.sequence, "created_at": revision.created_at.isoformat(),
        "content": revision.content, "pricing": revision.pricing,
        "presentation": revision.presentation,
    }
    standard = render_proposal_revision_html(
        client_name=client_name, revision=snapshot, accept_url=accept_url,
    )
    premium = render_proposal_revision_html(
        client_name=client_name, revision=snapshot, accept_url=accept_url, premium=True,
    )
    pdf = proposal_html_to_pdf(premium)
    source = (("standard_html", standard.encode(), "text/html"), ("premium_html", premium.encode(), "text/html"), ("premium_pdf", pdf, "application/pdf"))
    artifacts: dict[str, ProposalArtifactORM] = {}
    for kind, data, content_type in source:
        existing = (await session.execute(select(ProposalArtifactORM).where(
            ProposalArtifactORM.revision_id == revision.id, ProposalArtifactORM.kind == kind,
        ))).scalar_one_or_none()
        if existing is not None:
            artifacts[kind] = existing
            continue
        artifact_id = content_addressed_artifact_id(f"proposal-{revision.id}-{kind}", data)
        metadata = await storage.put(
            revision.case_id or "uncased", artifact_id, data, content_type=content_type,
            title=revision.content["title"], kind=kind, renderer_version=revision.render_version,
            schema_version=revision.schema_version,
        )
        row = ProposalArtifactORM(
            id=secrets.token_hex(16), tenant_id=revision.tenant_id, case_id=revision.case_id,
            revision_id=revision.id, kind=kind, object_key=metadata.object_key,
            content_type=metadata.content_type, byte_length=metadata.byte_length, sha256=metadata.sha256,
            renderer_version=metadata.renderer_version, schema_version=metadata.schema_version,
        )
        session.add(row)
        artifacts[kind] = row
    await session.flush()
    return artifacts


__all__ = ["mint_access_link", "render_revision_artifacts", "require_access_link", "token_hash"]
