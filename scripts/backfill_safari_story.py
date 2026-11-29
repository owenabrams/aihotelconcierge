#!/usr/bin/env python3
"""Backfill only evidence-backed legacy safari-story rows.

The script is deliberately dry-run by default. It never enqueues memoir work,
renders artifacts, derives routes, or manufactures chat content. Checkpoints are
stored in ``story_backfill_checkpoints`` after each committed batch so a stopped
run can resume safely.

Usage:
    uv run python scripts/backfill_safari_story.py --dry-run
    uv run python scripts/backfill_safari_story.py --apply --batch-size 50
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import os
import sys
from collections import Counter
from datetime import datetime

from sqlalchemy import select

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.db import get_session_factory  # noqa: E402
from app.state_schema import CampfirePromptORM, CaseEvent, CaseEventORM, CaseORM  # noqa: E402
from app.story_models import (  # noqa: E402
    CampfireMessageORM,
    CampfireTurnORM,
    CaseRatingORM,
    MemoirEditionORM,
    StoryBackfillCheckpointORM,
)

CHECKPOINT_NAME = "safari-story-v1"


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _reflection_text(event: CaseEvent) -> str | None:
    """Accept only explicit client text from a genuine campfire_response event."""
    if event.actor != "client" or event.kind != "campfire_response":
        return None
    for key in ("text", "response", "message"):
        value = event.payload.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def _rating(event: CaseEvent) -> tuple[int, str | None, bool] | None:
    if event.actor != "client" or event.kind != "rating_submitted":
        return None
    stars = event.payload.get("stars")
    if not isinstance(stars, int) or isinstance(stars, bool) or not 1 <= stars <= 5:
        return None
    comment = event.payload.get("comment")
    return (
        stars,
        comment.strip() if isinstance(comment, str) and comment.strip() else None,
        bool(event.payload.get("share_trail_consent", False)),
    )


async def _backfill_case(session, row: CaseORM, counts: Counter[str]) -> None:
    case = row.payload
    case_id = row.id
    tenant_id = row.company_id

    # Existing immutable artifact references are represented honestly: legacy
    # completeness cannot be inferred from a filename or a generated timestamp.
    artifact_id = case.get("memoir_artifact_id")
    if isinstance(artifact_id, str) and artifact_id:
        existing = await session.scalar(
            select(MemoirEditionORM.id).where(MemoirEditionORM.case_id == case_id)
        )
        if existing is None:
            version = case.get("memoir_version")
            version = version if isinstance(version, int) and version > 0 else 1
            source = _digest(f"legacy-artifact:{case_id}:{version}:{artifact_id}")
            generated_at = case.get("memoir_generated_at")
            if isinstance(generated_at, str):
                try:
                    generated_at = datetime.fromisoformat(generated_at.replace("Z", "+00:00"))
                except ValueError:
                    generated_at = None
            if not isinstance(generated_at, datetime):
                generated_at = None
            session.add(
                MemoirEditionORM(
                    case_id=case_id,
                    tenant_id=tenant_id,
                    version=version,
                    source_revision=source,
                    source_digest=source,
                    html_artifact_id=artifact_id,
                    generated_at=generated_at,
                    completeness="unknown",
                    completeness_reasons=["legacy artifact has no durable source snapshot"],
                    provenance_summary={"legacy": True},
                    is_current=True,
                )
            )
            counts["editions"] += 1

    prompts = (
        (
            await session.execute(
                select(CampfirePromptORM).where(
                    CampfirePromptORM.case_id == case_id,
                    CampfirePromptORM.delivered_at.is_not(None),
                )
            )
        )
        .scalars()
        .all()
    )
    if prompts:
        turn = await session.scalar(
            select(CampfireTurnORM).where(
                CampfireTurnORM.case_id == case_id,
                CampfireTurnORM.client_turn_id == "legacy-delivered-prompts",
            )
        )
        if turn is None:
            turn = CampfireTurnORM(
                case_id=case_id,
                tenant_id=tenant_id,
                client_turn_id="legacy-delivered-prompts",
                request_digest=_digest(f"legacy-prompts:{case_id}"),
                status="completed",
            )
            session.add(turn)
            await session.flush()
        for ordinal, prompt in enumerate(prompts):
            exists = await session.scalar(
                select(CampfireMessageORM.id).where(
                    CampfireMessageORM.case_id == case_id,
                    CampfireMessageORM.prompt_id == prompt.id,
                )
            )
            if exists is None:
                session.add(
                    CampfireMessageORM(
                        case_id=case_id,
                        turn_id=turn.id,
                        ordinal=ordinal,
                        role="prompt",
                        text=prompt.prompt_text,
                        prompt_id=prompt.id,
                        status="final",
                        created_at=prompt.delivered_at or prompt.created_at,
                    )
                )
                counts["prompts"] += 1

    events = (
        (
            await session.execute(
                select(CaseEventORM)
                .where(CaseEventORM.case_id == case_id)
                .order_by(CaseEventORM.ts.asc())
            )
        )
        .scalars()
        .all()
    )
    for event_row in events:
        event = CaseEvent.model_validate(event_row.payload)
        reflection = _reflection_text(event)
        if reflection is not None:
            exists = await session.scalar(
                select(CampfireMessageORM.id).where(CampfireMessageORM.source_event_id == event.id)
            )
            if exists is None:
                turn = CampfireTurnORM(
                    case_id=case_id,
                    tenant_id=tenant_id,
                    client_turn_id=f"legacy-event-{event.id}",
                    request_digest=_digest(f"legacy-event:{event.id}"),
                    status="completed",
                )
                session.add(turn)
                await session.flush()
                session.add(
                    CampfireMessageORM(
                        case_id=case_id,
                        turn_id=turn.id,
                        ordinal=0,
                        role="traveler",
                        text=reflection,
                        source_event_id=event.id,
                        status="final",
                        created_at=event.ts,
                    )
                )
                counts["reflections"] += 1

    if await session.get(CaseRatingORM, case_id) is None:
        for event_row in events:
            event = CaseEvent.model_validate(event_row.payload)
            rating = _rating(event)
            if rating is not None:
                stars, comment, consent = rating
                session.add(
                    CaseRatingORM(
                        case_id=case_id,
                        stars=stars,
                        comment=comment,
                        route_consent=consent,
                        original_submission_event_id=event.id,
                        submitted_at=event.ts,
                    )
                )
                counts["ratings"] += 1
                break


async def run(*, apply: bool, batch_size: int, reset_checkpoint: bool) -> Counter[str]:
    counts: Counter[str] = Counter()
    factory = get_session_factory()
    async with factory() as session:
        checkpoint = await session.get(StoryBackfillCheckpointORM, CHECKPOINT_NAME)
        if reset_checkpoint and checkpoint is not None:
            await session.delete(checkpoint)
            await session.commit()
            checkpoint = None
        last_case_id = checkpoint.last_case_id if checkpoint else None

    while True:
        async with factory() as session:
            query = select(CaseORM).order_by(CaseORM.id.asc()).limit(batch_size)
            if last_case_id:
                query = query.where(CaseORM.id > last_case_id)
            cases = list((await session.execute(query)).scalars())
            if not cases:
                break
            for case in cases:
                await _backfill_case(session, case, counts)
            last_case_id = cases[-1].id
            if apply:
                checkpoint = await session.get(StoryBackfillCheckpointORM, CHECKPOINT_NAME)
                if checkpoint is None:
                    checkpoint = StoryBackfillCheckpointORM(name=CHECKPOINT_NAME)
                    session.add(checkpoint)
                checkpoint.last_case_id = last_case_id
                checkpoint.counts = dict(counts)
                await session.commit()
            else:
                await session.rollback()
    return counts


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="persist rows and checkpoints")
    parser.add_argument(
        "--dry-run", action="store_true", help="explicitly retain the default dry-run mode"
    )
    parser.add_argument("--batch-size", type=int, default=50, choices=range(1, 501))
    parser.add_argument("--reset-checkpoint", action="store_true")
    args = parser.parse_args()
    if args.apply and args.dry_run:
        parser.error("choose --apply or --dry-run, not both")
    counts = asyncio.run(
        run(apply=args.apply, batch_size=args.batch_size, reset_checkpoint=args.reset_checkpoint)
    )
    mode = "applied" if args.apply else "dry-run"
    print(
        f"Safari story backfill {mode}: "
        + ", ".join(f"{key}={value}" for key, value in sorted(counts.items()))
    )


if __name__ == "__main__":
    main()
