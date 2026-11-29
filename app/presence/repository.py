# Copyright 2026 Safari Client Onboarding
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     https://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
"""Durable repository for live community presence (Task 15).

``PresenceRepository`` owns every durable surface: membership/consent rows,
blocks, exclusion zones, audit, and the Postgres fallback for ephemeral active
presence rows. The policy decisions themselves live in
``app.community_moderation``; this class only persists and reads.
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import and_, delete, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.community_moderation import next_consent_epoch
from app.map_models import MapSecurityAuditORM
from app.presence.models import (
    PresenceActiveORM,
    PresenceBlockORM,
    PresenceExclusionZoneORM,
    PresenceMembershipORM,
)
from app.presence.schema import default_pseudonym


class PresenceRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def commit(self) -> None:
        await self._session.commit()

    # -- Memberships / consent ---------------------------------------------

    async def get_membership(self, member_id: str) -> PresenceMembershipORM | None:
        result = await self._session.execute(
            select(PresenceMembershipORM).where(PresenceMembershipORM.id == member_id)
        )
        return result.scalar_one_or_none()

    async def get_membership_by_ref(
        self, tenant_id: str, reserve_id: str, participant_ref: str
    ) -> PresenceMembershipORM | None:
        result = await self._session.execute(
            select(PresenceMembershipORM)
            .where(
                PresenceMembershipORM.tenant_id == tenant_id,
                PresenceMembershipORM.reserve_id == reserve_id,
                PresenceMembershipORM.participant_ref == participant_ref,
            )
            .limit(1)
        )
        return result.scalar_one_or_none()

    async def upsert_membership(
        self,
        *,
        tenant_id: str,
        reserve_id: str,
        operator_id: str,
        participant_ref: str,
        account_id: str | None,
        booking_active: bool = True,
        adult_status: str = "unknown",
    ) -> PresenceMembershipORM:
        """Get or create a membership. New memberships default to a pseudonym
        and fail-closed ``adult_status="unknown"`` (unverified eligibility)."""
        existing = await self.get_membership_by_ref(tenant_id, reserve_id, participant_ref)
        if existing is not None:
            return existing
        membership = PresenceMembershipORM(
            tenant_id=tenant_id,
            reserve_id=reserve_id,
            operator_id=operator_id,
            account_id=account_id,
            participant_ref=participant_ref,
            pseudonym=default_pseudonym(seed=participant_ref),
            adult_status=adult_status,
            booking_active=booking_active,
            consent_epoch=0,
            status="active",
        )
        self._session.add(membership)
        await self._session.flush()
        return membership

    async def advance_consent(
        self,
        member_id: str,
        *,
        window_start: datetime,
        window_end: datetime,
    ) -> PresenceMembershipORM:
        """Grant exact-location consent: advance the epoch and set the window."""
        membership = await self.get_membership(member_id)
        if membership is None:
            raise KeyError(member_id)
        membership.consent_epoch = next_consent_epoch(membership.consent_epoch)
        membership.window_start = window_start
        membership.window_end = window_end
        membership.status = "active"
        await self._session.flush()
        return membership

    async def revoke_consent(self, member_id: str) -> PresenceMembershipORM:
        """Revoke exact-location consent: advance the epoch to invalidate any
        already-minted stream tickets, and clear the presence window."""
        membership = await self.get_membership(member_id)
        if membership is None:
            raise KeyError(member_id)
        membership.consent_epoch = next_consent_epoch(membership.consent_epoch)
        membership.status = "revoked"
        membership.window_start = None
        membership.window_end = None
        await self._session.flush()
        return membership

    async def set_emergency_hidden(self, member_id: str, hidden: bool) -> PresenceMembershipORM:
        membership = await self.get_membership(member_id)
        if membership is None:
            raise KeyError(member_id)
        membership.emergency_hidden = hidden
        membership.emergency_hidden_at = datetime.now(timezone.utc) if hidden else None
        await self._session.flush()
        return membership

    async def set_eligibility(
        self,
        member_id: str,
        *,
        adult_status: str,
        booking_active: bool,
        suspended_until: datetime | None,
    ) -> PresenceMembershipORM:
        membership = await self.get_membership(member_id)
        if membership is None:
            raise KeyError(member_id)
        membership.adult_status = adult_status
        membership.booking_active = booking_active
        membership.suspended_until = suspended_until
        await self._session.flush()
        return membership

    async def list_memberships(
        self, tenant_id: str, limit: int = 100
    ) -> list[PresenceMembershipORM]:
        result = await self._session.execute(
            select(PresenceMembershipORM)
            .where(PresenceMembershipORM.tenant_id == tenant_id)
            .order_by(PresenceMembershipORM.created_at.asc())
            .limit(min(max(limit, 1), 500))
        )
        return list(result.scalars())

    # -- Audit (coordinate-free) -------------------------------------------

    async def record_audit(
        self,
        *,
        action: str,
        object_type: str,
        object_id: str,
        actor: str | None,
        tenant_id: str | None = None,
        detail: dict | None = None,
    ) -> None:
        self._session.add(
            MapSecurityAuditORM(
                tenant_id=tenant_id,
                actor=actor,
                action=action,
                object_type=object_type,
                object_id=object_id,
                detail=detail or {},
            )
        )

    async def list_audit(self, tenant_id: str | None, limit: int = 50) -> list[MapSecurityAuditORM]:
        query = select(MapSecurityAuditORM).order_by(MapSecurityAuditORM.created_at.desc())
        if tenant_id is not None:
            query = query.where(MapSecurityAuditORM.tenant_id == tenant_id)
        result = await self._session.execute(query.limit(min(max(limit, 1), 200)))
        return list(result.scalars())

    # -- Blocks -------------------------------------------------------------

    async def create_block(
        self,
        *,
        tenant_id: str,
        blocker_member_id: str,
        blocked_member_id: str,
        reason: str | None = None,
    ) -> list[PresenceBlockORM]:
        """Activate a block in BOTH directions (symmetric per policy)."""
        rows: list[PresenceBlockORM] = []
        for blocker, blocked in (
            (blocker_member_id, blocked_member_id),
            (blocked_member_id, blocker_member_id),
        ):
            block = PresenceBlockORM(
                tenant_id=tenant_id,
                blocker_membership_id=blocker,
                blocked_membership_id=blocked,
                reason=reason,
                active=True,
            )
            self._session.add(block)
            rows.append(block)
        await self._session.flush()
        return rows

    async def list_blocks_between(
        self, member_id_a: str, member_id_b: str
    ) -> list[PresenceBlockORM]:
        result = await self._session.execute(
            select(PresenceBlockORM).where(
                PresenceBlockORM.active.is_(True),
                or_(
                    and_(
                        PresenceBlockORM.blocker_membership_id == member_id_a,
                        PresenceBlockORM.blocked_membership_id == member_id_b,
                    ),
                    and_(
                        PresenceBlockORM.blocker_membership_id == member_id_b,
                        PresenceBlockORM.blocked_membership_id == member_id_a,
                    ),
                ),
            )
        )
        return list(result.scalars())

    async def list_blocked_member_ids(self, member_id: str) -> set[str]:
        """Every membership blocked by OR blocking ``member_id`` (active, symmetric)."""
        result = await self._session.execute(
            select(PresenceBlockORM).where(
                PresenceBlockORM.active.is_(True),
                or_(
                    PresenceBlockORM.blocker_membership_id == member_id,
                    PresenceBlockORM.blocked_membership_id == member_id,
                ),
            )
        )
        blocked: set[str] = set()
        for row in result.scalars():
            other = (
                row.blocked_membership_id
                if row.blocker_membership_id == member_id
                else row.blocker_membership_id
            )
            blocked.add(other)
        return blocked

    # -- Exclusion zones ----------------------------------------------------

    async def create_exclusion_zone(
        self,
        *,
        tenant_id: str | None,
        label: str,
        category: str,
        lat: float,
        lng: float,
        radius_m: float,
        active: bool = True,
    ) -> PresenceExclusionZoneORM:
        zone = PresenceExclusionZoneORM(
            tenant_id=tenant_id,
            label=label,
            category=category,
            lat=lat,
            lng=lng,
            radius_m=radius_m,
            active=active,
        )
        self._session.add(zone)
        await self._session.flush()
        return zone

    async def list_active_exclusion_zones(
        self, tenant_id: str, *, include_global: bool = True
    ) -> list[PresenceExclusionZoneORM]:
        query = select(PresenceExclusionZoneORM).where(PresenceExclusionZoneORM.active.is_(True))
        if include_global:
            query = query.where(
                PresenceExclusionZoneORM.tenant_id.is_(None)
                | (PresenceExclusionZoneORM.tenant_id == tenant_id)
            )
        else:
            query = query.where(PresenceExclusionZoneORM.tenant_id == tenant_id)
        result = await self._session.execute(
            query.order_by(PresenceExclusionZoneORM.created_at.asc())
        )
        return list(result.scalars())

    async def has_any_exclusion_policy(self, tenant_id: str) -> bool:
        zones = await self.list_active_exclusion_zones(tenant_id)
        return bool(zones)

    # -- Ephemeral active presence (Postgres fallback) ---------------------

    async def heartbeat_active(
        self,
        *,
        community_key: str,
        tenant_id: str,
        reserve_id: str,
        membership_id: str,
        pseudonym: str,
        lat: float,
        lng: float,
        expires_at: datetime,
        hidden: bool,
    ) -> PresenceActiveORM:
        result = await self._session.execute(
            select(PresenceActiveORM).where(
                PresenceActiveORM.community_key == community_key,
                PresenceActiveORM.membership_id == membership_id,
            )
        )
        row = result.scalar_one_or_none()
        if row is None:
            row = PresenceActiveORM(
                community_key=community_key,
                tenant_id=tenant_id,
                reserve_id=reserve_id,
                membership_id=membership_id,
                pseudonym=pseudonym,
                lat=lat,
                lng=lng,
                expires_at=expires_at,
                hidden=hidden,
            )
            self._session.add(row)
        else:
            row.pseudonym = pseudonym
            row.lat = lat
            row.lng = lng
            row.expires_at = expires_at
            row.hidden = hidden
        await self._session.flush()
        return row

    async def hide_active(
        self, *, community_key: str, membership_id: str, hidden: bool = True
    ) -> None:
        await self._session.execute(
            update(PresenceActiveORM)
            .where(
                PresenceActiveORM.community_key == community_key,
                PresenceActiveORM.membership_id == membership_id,
            )
            .values(hidden=hidden)
        )

    async def expire_member_active(self, *, community_key: str, membership_id: str) -> None:
        await self._session.execute(
            delete(PresenceActiveORM).where(
                PresenceActiveORM.community_key == community_key,
                PresenceActiveORM.membership_id == membership_id,
            )
        )

    async def active_rows(
        self, *, community_key: str, now: datetime
    ) -> list[PresenceActiveORM]:
        result = await self._session.execute(
            select(PresenceActiveORM).where(
                PresenceActiveORM.community_key == community_key,
                PresenceActiveORM.hidden.is_(False),
                PresenceActiveORM.expires_at > now,
            )
        )
        return list(result.scalars())

    async def member_active_row(
        self, *, community_key: str, membership_id: str, now: datetime
    ) -> PresenceActiveORM | None:
        result = await self._session.execute(
            select(PresenceActiveORM).where(
                PresenceActiveORM.community_key == community_key,
                PresenceActiveORM.membership_id == membership_id,
                PresenceActiveORM.hidden.is_(False),
                PresenceActiveORM.expires_at > now,
            )
        )
        return result.scalar_one_or_none()

    async def purge_active(self, *, community_key: str, now: datetime) -> int:
        stmt = (
            delete(PresenceActiveORM)
            .where(
                PresenceActiveORM.community_key == community_key,
                PresenceActiveORM.expires_at <= now,
            )
        )
        result = await self._session.execute(
            stmt, execution_options={"synchronize_session": False}
        )
        # SQLAlchemy stubs type ``execute()`` as ``Result[Any]``; a DELETE returns
        # a ``CursorResult`` at runtime, so ``rowcount`` is safe here.
        return result.rowcount or 0  # type: ignore[attr-defined]
