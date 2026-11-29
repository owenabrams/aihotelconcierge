"""SQL-backed repositories for case-owned safari-story records.

All mutations are database conditional writes so SQLite tests and PostgreSQL
production use the same concurrency contract; no in-process lock is involved.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from sqlalchemy import or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.state_schema import CaseEvent, CaseEventORM
from app.story_models import (
    CampfireMessageORM,
    CampfireTurnORM,
    CaseRatingORM,
    CaseStoryProgressORM,
    MemoirJobORM,
)


class StoryConflictError(ValueError):
    """Raised for a durable idempotency or optimistic-concurrency conflict."""


class StoryRepository:
    _TURN_LEASE = timedelta(minutes=10)

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create_turn(
        self, *, case_id: str, tenant_id: str | None, client_turn_id: str, request_digest: str
    ) -> CampfireTurnORM:
        turn, _ = await self.get_or_create_turn(
            case_id=case_id,
            tenant_id=tenant_id,
            client_turn_id=client_turn_id,
            request_digest=request_digest,
        )
        return turn

    async def get_or_create_turn(
        self, *, case_id: str, tenant_id: str | None, client_turn_id: str, request_digest: str
    ) -> tuple[CampfireTurnORM, bool]:
        existing = await self.get_turn(case_id, client_turn_id)
        if existing is not None:
            if existing.request_digest != request_digest:
                raise StoryConflictError("client turn id was already used with a different request")
            return existing, False
        now = datetime.now(timezone.utc)
        await self._session.execute(
            update(CampfireTurnORM)
            .where(
                CampfireTurnORM.case_id == case_id,
                CampfireTurnORM.status.in_(("accepted", "running")),
                or_(
                    CampfireTurnORM.lease_expires_at.is_(None),
                    CampfireTurnORM.lease_expires_at <= now,
                ),
            )
            .values(status="interrupted", error_code="lease_expired")
        )
        await self._session.commit()
        turn = CampfireTurnORM(
            case_id=case_id,
            tenant_id=tenant_id,
            client_turn_id=client_turn_id,
            request_digest=request_digest,
            lease_expires_at=now + self._TURN_LEASE,
        )
        self._session.add(turn)
        try:
            await self._session.commit()
        except IntegrityError:
            await self._session.rollback()
            existing = (
                await self._session.execute(
                    select(CampfireTurnORM).where(
                        CampfireTurnORM.case_id == case_id,
                        CampfireTurnORM.client_turn_id == client_turn_id,
                    )
                )
            ).scalar_one_or_none()
            if existing is None:
                raise StoryConflictError("another chat turn is active for this case")
            if existing.request_digest != request_digest:
                raise StoryConflictError("client turn id was already used with a different request")
            return existing, False
        return turn, True

    async def get_turn(self, case_id: str, client_turn_id: str) -> CampfireTurnORM | None:
        return (
            await self._session.execute(
                select(CampfireTurnORM).where(
                    CampfireTurnORM.case_id == case_id,
                    CampfireTurnORM.client_turn_id == client_turn_id,
                )
            )
        ).scalar_one_or_none()

    async def update_turn(
        self, turn_id: str, *, status: str, error_code: str | None = None
    ) -> CampfireTurnORM:
        active = status in {"accepted", "running"}
        await self._session.execute(
            update(CampfireTurnORM)
            .where(CampfireTurnORM.id == turn_id)
            .values(
                status=status,
                error_code=error_code,
                lease_expires_at=(
                    datetime.now(timezone.utc) + self._TURN_LEASE if active else None
                ),
                version=CampfireTurnORM.version + 1,
            )
        )
        await self._session.commit()
        return await self._session.get(CampfireTurnORM, turn_id)  # type: ignore[return-value]

    async def add_message(
        self,
        *,
        case_id: str,
        turn_id: str | None,
        ordinal: int,
        role: str,
        text: str,
        prompt_id: str | None = None,
        source_event_id: str | None = None,
        include_in_memoir: bool = False,
        attachment_ids: list[str] | None = None,
        stop_id: str | None = None,
    ) -> CampfireMessageORM:
        message = CampfireMessageORM(
            case_id=case_id,
            turn_id=turn_id,
            ordinal=ordinal,
            role=role,
            text=text,
            prompt_id=prompt_id,
            source_event_id=source_event_id,
            include_in_memoir=include_in_memoir,
            inclusion_revision=1 if include_in_memoir else 0,
            attachment_ids=attachment_ids or [],
            stop_id=stop_id,
        )
        self._session.add(message)
        try:
            await self._session.commit()
        except IntegrityError as exc:
            await self._session.rollback()
            raise StoryConflictError("message identity already exists") from exc
        return message

    async def get_message(self, case_id: str, message_id: str) -> CampfireMessageORM | None:
        return await self._session.get(CampfireMessageORM, message_id) if message_id else None

    async def update_message(
        self,
        *,
        case_id: str,
        message_id: str,
        expected_revision: int,
        reviewed_text: str | None | object = ...,  # sentinel allows explicit null
        include_in_memoir: bool | None = None,
        card_hidden: bool | None = None,
    ) -> CampfireMessageORM:
        row = await self.get_message(case_id, message_id)
        if row is None or row.case_id != case_id:
            raise KeyError(message_id)
        if row.inclusion_revision != expected_revision:
            raise StoryConflictError("campfire message changed concurrently")
        values: dict[str, object] = {"inclusion_revision": expected_revision + 1}
        if reviewed_text is not ...:
            values["reviewed_text"] = reviewed_text
        if include_in_memoir is not None:
            values["include_in_memoir"] = include_in_memoir
        if card_hidden is not None:
            values["card_hidden"] = card_hidden
        result = await self._session.execute(
            update(CampfireMessageORM)
            .where(
                CampfireMessageORM.id == message_id,
                CampfireMessageORM.case_id == case_id,
                CampfireMessageORM.inclusion_revision == expected_revision,
            )
            .values(**values)
        )
        if result.rowcount != 1:
            await self._session.rollback()
            raise StoryConflictError("campfire message changed concurrently")
        await self._session.commit()
        return await self._session.get(CampfireMessageORM, message_id)  # type: ignore[return-value]

    async def list_messages(
        self, case_id: str, *, cursor: datetime | None = None, limit: int = 50
    ) -> list[CampfireMessageORM]:
        limit = min(max(limit, 1), 100)
        query = select(CampfireMessageORM).where(CampfireMessageORM.case_id == case_id)
        if cursor is not None:
            query = query.where(CampfireMessageORM.created_at > cursor)
        result = await self._session.execute(
            query.order_by(CampfireMessageORM.created_at.asc(), CampfireMessageORM.id.asc()).limit(
                limit
            )
        )
        return list(result.scalars())

    async def update_progress(
        self,
        *,
        case_id: str,
        expected_revision: int,
        last_stop_id: str | None = None,
        replay_completed_revision: str | None = None,
        previewed_edition_id: str | None = None,
        reflection_dismissed_at: datetime | None = None,
        reflection_snoozed_until: datetime | None = None,
    ) -> CaseStoryProgressORM:
        row = await self._session.get(CaseStoryProgressORM, case_id)
        if row is None:
            if expected_revision != 1:
                raise StoryConflictError("story progress does not exist at expected revision")
            row = CaseStoryProgressORM(
                case_id=case_id,
                last_stop_id=last_stop_id,
                replay_completed_revision=replay_completed_revision,
                previewed_edition_id=previewed_edition_id,
                reflection_dismissed_at=reflection_dismissed_at,
                reflection_snoozed_until=reflection_snoozed_until,
            )
            self._session.add(row)
            try:
                await self._session.commit()
            except IntegrityError as exc:
                await self._session.rollback()
                raise StoryConflictError("story progress changed concurrently") from exc
            return row
        values = {"revision": expected_revision + 1}
        for key, value in {
            "last_stop_id": last_stop_id,
            "replay_completed_revision": replay_completed_revision,
            "previewed_edition_id": previewed_edition_id,
            "reflection_dismissed_at": reflection_dismissed_at,
            "reflection_snoozed_until": reflection_snoozed_until,
        }.items():
            if value is not None:
                values[key] = value
        result = await self._session.execute(
            update(CaseStoryProgressORM)
            .where(
                CaseStoryProgressORM.case_id == case_id,
                CaseStoryProgressORM.revision == expected_revision,
            )
            .values(**values)
        )
        if result.rowcount != 1:
            await self._session.rollback()
            raise StoryConflictError("story progress changed concurrently")
        await self._session.commit()
        return await self._session.get(CaseStoryProgressORM, case_id)  # type: ignore[return-value]

    async def get_progress(self, case_id: str) -> CaseStoryProgressORM | None:
        return await self._session.get(CaseStoryProgressORM, case_id)

    async def create_memoir_job(
        self, *, case_id: str, source_revision: str, request_key: str
    ) -> MemoirJobORM:
        job = MemoirJobORM(
            case_id=case_id, source_revision=source_revision, request_key=request_key
        )
        self._session.add(job)
        try:
            await self._session.commit()
        except IntegrityError:
            await self._session.rollback()
            return (
                await self._session.execute(
                    select(MemoirJobORM).where(MemoirJobORM.request_key == request_key)
                )
            ).scalar_one()
        return job

    async def backfill_rating(
        self,
        *,
        case_id: str,
        stars: int,
        comment: str | None,
        route_consent: bool,
        event_id: str,
        submitted_at: datetime,
    ) -> bool:
        """Persist the first valid legacy rating; later events never replace it."""
        rating = CaseRatingORM(
            case_id=case_id,
            stars=stars,
            comment=comment,
            route_consent=route_consent,
            original_submission_event_id=event_id,
            submitted_at=submitted_at,
        )
        self._session.add(rating)
        event = CaseEvent(
            id=event_id,
            ts=submitted_at,
            actor="client",
            kind="rating_submitted",
            detail=json.dumps(
                {
                    "stars": stars,
                    "comment": comment,
                    "share_trail_consent": route_consent,
                }
            ),
            payload={
                "stars": stars,
                "comment": comment,
                "share_trail_consent": route_consent,
            },
        )
        self._session.add(
            CaseEventORM(
                id=event.id,
                case_id=case_id,
                ts=event.ts,
                actor=event.actor,
                kind=event.kind,
                payload=event.model_dump(mode="json"),
            )
        )
        try:
            await self._session.commit()
        except IntegrityError:
            await self._session.rollback()
            return False
        return True
