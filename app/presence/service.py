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
"""Orchestration layer for live community presence (Task 15).

``PresenceService`` glues ``app.community_moderation`` (the policy boundary) to
the durable ``PresenceRepository`` and the ephemeral ``GeoStore``. It is the only
place coordinates are assembled or filtered in memory; every public-facing
return is pseudonymized and coordinate-free.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import overload

from sqlalchemy.ext.asyncio import AsyncSession

from app.community_moderation import (
    MembershipRecord,
    PresenceDecision,
    PresenceRequest,
    evaluate_presence_request,
)
from app.presence.models import (
    PresenceExclusionZoneORM,
    PresenceMembershipORM,
)
from app.presence.repository import PresenceRepository
from app.presence.schema import (
    PresenceContact,
    community_key,
    haversine_m,
    is_valid_coordinate,
)
from app.presence.store import GeoStore, build_geo_store

#: Default consent window when a member opts in without an explicit trip window.
DEFAULT_CONSENT_WINDOW_DAYS = 7


@dataclass(frozen=True)
class HeartbeatOutcome:
    """Result of one presence location update."""

    allowed: bool
    reasons: tuple[str, ...] = ()
    contacts: tuple[PresenceContact, ...] = ()


def _participant_ref(principal) -> str:
    """Opaque, deterministic, non-reversible reference to an individual account."""
    key = f"{principal.uid or ''}|{(principal.email or '').lower()}"
    return "acct-" + hashlib.sha256(key.encode("utf-8")).hexdigest()[:24]


@overload
def _as_utc(value: datetime) -> datetime: ...


@overload
def _as_utc(value: None) -> None: ...


@overload
def _as_utc(value: datetime | None) -> datetime | None: ...


def _as_utc(value: datetime | None) -> datetime | None:
    """Normalize a possibly-naive datetime (SQLite round-trip) to aware UTC.

    SQLite drops ``tzinfo`` on ``DateTime(timezone=True)`` columns, so a value
    freshly loaded in a new session compares as naive against the aware ``now``
    used in policy evaluation. Postgres returns aware values already; this is a
    no-op there.
    """
    if value is not None and value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def presence_enabled(settings, *, tenant_live_community_enabled) -> bool:
    """Fail-closed gate: every absent value serializes to ``False``.

    Requires the Task 15 runtime kill (``PRESENCE_ENABLED``), the pre-existing
    capability kill (``LIVE_COMMUNITY_ENABLED``) AND the tenant's
    ``live_community_enabled`` flag. A ``None`` tenant flag is falsy.
    """
    return bool(
        settings.PRESENCE_ENABLED
        and settings.LIVE_COMMUNITY_ENABLED
        and tenant_live_community_enabled
    )


class PresenceService:
    def __init__(
        self,
        session: AsyncSession,
        *,
        repo: PresenceRepository | None = None,
        geo_store: GeoStore | None = None,
        settings=None,
    ) -> None:
        self._session = session
        self._repo = repo or PresenceRepository(session)
        self._settings = settings
        self._geo: GeoStore = (
            geo_store if geo_store is not None else build_geo_store(settings.REDIS_URL, self._repo)
        )

    @property
    def settings(self):
        return self._settings

    async def commit(self) -> None:
        await self._session.commit()

    # -- Scope --------------------------------------------------------------

    def community_scope(self, case) -> tuple[str, str, str, str]:
        """Resolve (tenant_id, operator_id, reserve_id, community_key) for a case.

        The reserve defaults to the accepted booking's package when present,
        else a per-tenant ``default`` community so every member still shares a
        concrete, isolated community key.
        """
        tenant_id = case.company_id or self._settings.DEFAULT_COMPANY_ID
        operator_id = tenant_id
        reserve_id = "default"
        if getattr(case, "booking", None) is not None and case.booking.package_id:
            reserve_id = case.booking.package_id
        return tenant_id, operator_id, reserve_id, community_key(tenant_id, reserve_id)

    async def tenant_live_enabled(self, tenant_id: str) -> bool:
        from app.admin_repo import AdminRepository

        controls = await AdminRepository(self._session).get_tenant_controls(tenant_id)
        return bool(controls.live_community_enabled)

    async def is_enabled(self, tenant_id: str) -> bool:
        if not (self._settings.PRESENCE_ENABLED and self._settings.LIVE_COMMUNITY_ENABLED):
            return False
        return await self.tenant_live_enabled(tenant_id)

    # -- Policy plumbing ----------------------------------------------------

    def _membership_record(
        self, membership: PresenceMembershipORM, case_id: str
    ) -> MembershipRecord:
        return MembershipRecord(
            member_id=membership.id,
            case_id=case_id,
            tenant_id=membership.tenant_id,
            operator_id=membership.operator_id,
            reserve_id=membership.reserve_id,
            account_id=membership.account_id,
            booking_active=membership.booking_active,
            adult_status=membership.adult_status,
            consent_epoch=membership.consent_epoch,
            window_start=_as_utc(membership.window_start),
            window_end=_as_utc(membership.window_end),
            suspended_until=_as_utc(membership.suspended_until),
        )

    async def _policy_store_available(self, tenant_id: str) -> bool:
        # Safety policy is "available" once at least one active exclusion zone is
        # provisioned (platform-wide or for this tenant). Empty means the policy
        # has not been configured, so presence visibility stays suppressed.
        return await self._repo.has_any_exclusion_policy(tenant_id)

    async def _evaluate(
        self,
        membership: MembershipRecord | None,
        request: PresenceRequest,
        tenant_id: str,
    ) -> PresenceDecision:
        return evaluate_presence_request(
            membership,
            request,
            policy_store_available=await self._policy_store_available(tenant_id),
            audit_sink_available=True,
            reserve_live_enabled=True,
        )

    def _request(
        self,
        member_id: str,
        *,
        tenant_id: str,
        operator_id: str,
        reserve_id: str,
        authenticated_account: bool,
        via_shared_case_token: bool,
        is_staff: bool,
        now: datetime,
        consent_epoch: int,
        window: tuple[datetime | None, datetime | None],
    ) -> PresenceRequest:
        return PresenceRequest(
            member_id=member_id,
            tenant_id=tenant_id,
            operator_id=operator_id,
            reserve_id=reserve_id,
            authenticated_account=authenticated_account,
            via_shared_case_token=via_shared_case_token,
            is_staff=is_staff,
            now=_as_utc(now),
            token_consent_epoch=consent_epoch,
            session_consent_epoch=consent_epoch,
            token_window=(_as_utc(window[0]), _as_utc(window[1])),
        )

    # -- Membership lifecycle ----------------------------------------------

    async def resolve_membership(
        self,
        *,
        case,
        principal,
    ) -> tuple[PresenceMembershipORM | None, str, str, str, str]:
        tenant_id, operator_id, reserve_id, key = self.community_scope(case)
        ref = _participant_ref(principal)
        membership = await self._repo.get_membership_by_ref(tenant_id, reserve_id, ref)
        return membership, tenant_id, operator_id, reserve_id, key

    async def opt_in(
        self,
        *,
        case,
        principal,
        window_start: datetime | None = None,
        window_end: datetime | None = None,
        now: datetime | None = None,
    ) -> PresenceMembershipORM:
        now = now or datetime.now(timezone.utc)
        tenant_id, operator_id, reserve_id, key = self.community_scope(case)
        ref = _participant_ref(principal)
        membership = await self._repo.upsert_membership(
            tenant_id=tenant_id,
            reserve_id=reserve_id,
            operator_id=operator_id,
            participant_ref=ref,
            account_id=principal.email or principal.uid,
        )
        start = window_start or now
        end = window_end or (start + timedelta(days=DEFAULT_CONSENT_WINDOW_DAYS))
        if end <= start:
            raise ValueError("presence_window_must_end_after_start")
        membership = await self._repo.advance_consent(
            membership.id, window_start=start, window_end=end
        )
        await self._repo.record_audit(
            action="presence_opt_in",
            object_type="presence_membership",
            object_id=membership.id,
            actor=principal.email or principal.uid,
            tenant_id=tenant_id,
            detail={"consent_epoch": membership.consent_epoch},
        )
        await self.commit()
        return membership

    async def revoke(self, *, case, principal) -> PresenceMembershipORM:
        membership, tenant_id, operator_id, reserve_id, key = await self.resolve_membership(
            case=case, principal=principal
        )
        if membership is None:
            raise KeyError("membership_unknown")
        membership = await self._repo.revoke_consent(membership.id)
        await self._geo.expire_member(community_key=key, membership_id=membership.id)
        await self._repo.record_audit(
            action="presence_revoke",
            object_type="presence_membership",
            object_id=membership.id,
            actor=principal.email or principal.uid,
            tenant_id=tenant_id,
            detail={"consent_epoch": membership.consent_epoch},
        )
        await self.commit()
        return membership

    async def set_hidden(self, *, case, principal, hidden: bool) -> PresenceMembershipORM:
        membership, tenant_id, operator_id, reserve_id, key = await self.resolve_membership(
            case=case, principal=principal
        )
        if membership is None:
            raise KeyError("membership_unknown")
        membership = await self._repo.set_emergency_hidden(membership.id, hidden)
        await self._geo.hide(community_key=key, membership_id=membership.id, hidden=hidden)
        action = "presence_emergency_hide" if hidden else "presence_reveal"
        await self._repo.record_audit(
            action=action,
            object_type="presence_membership",
            object_id=membership.id,
            actor=principal.email or principal.uid,
            tenant_id=tenant_id,
        )
        await self.commit()
        return membership

    # -- Presence read / heartbeat -----------------------------------------

    async def status(
        self, *, case, principal, tenant_live_enabled: bool
    ) -> dict:
        membership, tenant_id, operator_id, reserve_id, key = await self.resolve_membership(
            case=case, principal=principal
        )
        enabled = tenant_live_enabled and bool(
            self._settings.PRESENCE_ENABLED and self._settings.LIVE_COMMUNITY_ENABLED
        )
        if membership is None:
            return {
                "member_id": None,
                "pseudonym": None,
                "presence_enabled": enabled,
                "opted_in": False,
            }
        return {
            "member_id": membership.id,
            "pseudonym": membership.pseudonym,
            "adult_status": membership.adult_status,
            "booking_active": membership.booking_active,
            "consent_epoch": membership.consent_epoch,
            "status": membership.status,
            "hidden": membership.emergency_hidden,
            "window_start": membership.window_start,
            "window_end": membership.window_end,
            "suspended_until": membership.suspended_until,
            "presence_enabled": enabled,
            "opted_in": membership.status == "active" and membership.window_start is not None,
        }

    async def nearby(
        self, *, case, principal, now: datetime | None = None
    ) -> list[PresenceContact]:
        """Return pseudonymized nearby contacts after the full policy pipeline.

        Returns ``[]`` (and no coordinates flow anywhere) when the member is not
        allowed, hidden, or the safety policy is unavailable.
        """
        now = now or datetime.now(timezone.utc)
        membership, tenant_id, operator_id, reserve_id, key = await self.resolve_membership(
            case=case, principal=principal
        )
        if membership is None or membership.emergency_hidden:
            return []

        record = self._membership_record(membership, case.id)
        request = self._request(
            membership.id,
            tenant_id=tenant_id,
            operator_id=operator_id,
            reserve_id=reserve_id,
            authenticated_account=bool(principal.email and not principal.is_staff),
            via_shared_case_token=not principal.email and not principal.is_staff,
            is_staff=principal.is_staff,
            now=now,
            consent_epoch=membership.consent_epoch,
            window=(membership.window_start, membership.window_end),
        )
        decision = await self._evaluate(record, request, tenant_id)
        if not decision.allowed:
            await self._repo.record_audit(
                action="presence_nearby_denied",
                object_type="presence_membership",
                object_id=membership.id,
                actor=principal.email or principal.uid,
                tenant_id=tenant_id,
                detail={"reasons": list(decision.reasons)},
            )
            await self.commit()
            return []

        # No active position yet; nothing to anchor a query on.
        own = await self._geo.get_position(
            community_key=key, membership_id=membership.id, now=now
        )
        if own is None:
            return []
        contacts = await self._contacts(
            tenant_id=tenant_id,
            membership_id=membership.id,
            key=key,
            now=now,
            lat=own.lat,
            lng=own.lng,
        )
        # Persist the lazy purge performed by `_contacts` so repeated GETs keep
        # sweeping stale rows across requests.
        await self.commit()
        return contacts

    async def _contacts(
        self,
        *,
        tenant_id: str,
        membership_id: str,
        key: str,
        now: datetime,
        lat: float,
        lng: float,
    ) -> list[PresenceContact]:
        """Query, then filter candidates by blocks and exclusion zones.

        Candidates' coordinates are used only for exclusion-zone evaluation and
        are stripped before any ``PresenceContact`` is returned.
        """
        blocked = await self._repo.list_blocked_member_ids(membership_id)
        zones = await self._repo.list_active_exclusion_zones(tenant_id)
        hits = await self._geo.query_nearby(
            community_key=key,
            lat=lat,
            lng=lng,
            radius_m=self._settings.PRESENCE_RADIUS_METERS,
            now=now,
            limit=self._settings.PRESENCE_MAX_CONTACTS,
        )
        contacts: list[PresenceContact] = []
        for hit in hits:
            if hit.membership_id == membership_id:
                continue
            if hit.membership_id in blocked:
                continue
            if _in_exclusion_zone(hit.lat, hit.lng, zones):
                continue
            contacts.append(
                PresenceContact(
                    member_id=hit.membership_id,
                    pseudonym=hit.pseudonym,
                    distance_m=None,
                )
            )
        # Sort deterministically by pseudonym for stable output (no distance leak).
        contacts.sort(key=lambda c: c.pseudonym)
        return contacts[: self._settings.PRESENCE_MAX_CONTACTS]

    async def heartbeat(
        self,
        *,
        case,
        principal,
        lat: float,
        lng: float,
        now: datetime | None = None,
        ticket_epoch: int | None = None,
        ticket_window: tuple[datetime | None, datetime | None] | None = None,
    ) -> HeartbeatOutcome:
        """Record one location update and return the resulting visible contacts.

        Denied requests leave no active row and stream nothing; hidden members
        write a hidden row so they are never broadcast. ``ticket_epoch`` /
        ``ticket_window`` carry the connect-time values for a WebSocket stream so
        a mid-stream consent change invalidates the ticket exactly like a REST
        round-trip would.
        """
        now = now or datetime.now(timezone.utc)
        if not is_valid_coordinate(lat, lng):
            raise ValueError("invalid_coordinates")

        membership, tenant_id, operator_id, reserve_id, key = await self.resolve_membership(
            case=case, principal=principal
        )
        if membership is None:
            return HeartbeatOutcome(allowed=False, reasons=("membership_unknown",))

        record = self._membership_record(membership, case.id)
        epoch = ticket_epoch if ticket_epoch is not None else membership.consent_epoch
        window = ticket_window if ticket_window is not None else (
            membership.window_start,
            membership.window_end,
        )
        request = self._request(
            membership.id,
            tenant_id=tenant_id,
            operator_id=operator_id,
            reserve_id=reserve_id,
            authenticated_account=bool(principal.email and not principal.is_staff),
            via_shared_case_token=not principal.email and not principal.is_staff,
            is_staff=principal.is_staff,
            now=now,
            consent_epoch=epoch,
            window=window,
        )
        decision = await self._evaluate(record, request, tenant_id)
        if not decision.allowed:
            await self._repo.record_audit(
                action="presence_heartbeat_denied",
                object_type="presence_membership",
                object_id=membership.id,
                actor=principal.email or principal.uid,
                tenant_id=tenant_id,
                detail={"reasons": list(decision.reasons)},
            )
            await self.commit()
            return HeartbeatOutcome(allowed=False, reasons=decision.reasons)

        zones = await self._repo.list_active_exclusion_zones(tenant_id)
        hidden = membership.emergency_hidden or _in_exclusion_zone(lat, lng, zones)

        expires_at = now + timedelta(seconds=self._settings.PRESENCE_TTL_SECONDS)
        await self._geo.heartbeat(
            community_key=key,
            tenant_id=tenant_id,
            reserve_id=reserve_id,
            membership_id=membership.id,
            pseudonym=membership.pseudonym,
            lat=lat,
            lng=lng,
            expires_at=expires_at,
            hidden=hidden,
        )
        if hidden:
            # Never broadcast from an emergency-hidden member or inside a zone.
            await self.commit()
            return HeartbeatOutcome(allowed=True, contacts=())

        contacts = await self._contacts(
            tenant_id=tenant_id,
            membership_id=membership.id,
            key=key,
            now=now,
            lat=lat,
            lng=lng,
        )
        # Persist the active row written above so a later request (new session)
        # can see this member as a nearby candidate.
        await self.commit()
        return HeartbeatOutcome(allowed=True, contacts=tuple(contacts))


def _in_exclusion_zone(
    lat: float, lng: float, zones: list[PresenceExclusionZoneORM]
) -> bool:
    return any(
        haversine_m(lat, lng, zone.lat, zone.lng) <= zone.radius_m for zone in zones
    )
