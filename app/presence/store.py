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
"""Ephemeral active-presence stores (Task 15).

The runtime prefers Redis GEO when ``Settings.REDIS_URL`` is set and falls back
to a Postgres-backed store otherwise, so tests and small deployments need no
Redis server or ``redis`` module. The two stores share the ``GeoStore``
protocol; ``GeoHit`` carries coordinates *only in memory* between the store and
the service — they are stripped before anything is serialized to a client.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from app.presence.repository import PresenceRepository
from app.presence.schema import haversine_m


@dataclass(frozen=True)
class GeoHit:
    """One in-memory candidate contact. Coordinates never leave this layer."""

    membership_id: str
    pseudonym: str
    lat: float
    lng: float
    distance_m: float | None = None


class GeoStore(Protocol):
    async def heartbeat(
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
    ) -> None: ...

    async def hide(
        self, *, community_key: str, membership_id: str, hidden: bool = True
    ) -> None: ...

    async def expire_member(self, *, community_key: str, membership_id: str) -> None: ...

    async def get_position(
        self, *, community_key: str, membership_id: str, now: datetime
    ) -> GeoHit | None: ...

    async def query_nearby(
        self,
        *,
        community_key: str,
        lat: float,
        lng: float,
        radius_m: float,
        now: datetime,
        limit: int,
    ) -> list[GeoHit]: ...


class PostgresGeoStore:
    """Postgres fallback: bounded in-memory haversine scan over TTL'd rows."""

    def __init__(self, repository: PresenceRepository) -> None:
        self._repo = repository

    async def heartbeat(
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
    ) -> None:
        await self._repo.heartbeat_active(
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

    async def hide(
        self, *, community_key: str, membership_id: str, hidden: bool = True
    ) -> None:
        await self._repo.hide_active(
            community_key=community_key, membership_id=membership_id, hidden=hidden
        )

    async def expire_member(self, *, community_key: str, membership_id: str) -> None:
        await self._repo.expire_member_active(
            community_key=community_key, membership_id=membership_id
        )

    async def get_position(
        self, *, community_key: str, membership_id: str, now: datetime
    ) -> GeoHit | None:
        row = await self._repo.member_active_row(
            community_key=community_key, membership_id=membership_id, now=now
        )
        if row is None:
            return None
        return GeoHit(
            membership_id=row.membership_id,
            pseudonym=row.pseudonym,
            lat=row.lat,
            lng=row.lng,
        )

    async def query_nearby(
        self,
        *,
        community_key: str,
        lat: float,
        lng: float,
        radius_m: float,
        now: datetime,
        limit: int,
    ) -> list[GeoHit]:
        rows = await self._repo.active_rows(community_key=community_key, now=now)
        await self._repo.purge_active(community_key=community_key, now=now)
        hits: list[GeoHit] = []
        for row in rows:
            distance = haversine_m(lat, lng, row.lat, row.lng)
            if distance <= radius_m:
                hits.append(
                    GeoHit(
                        membership_id=row.membership_id,
                        pseudonym=row.pseudonym,
                        lat=row.lat,
                        lng=row.lng,
                        distance_m=distance,
                    )
                )
        hits.sort(key=lambda h: h.distance_m if h.distance_m is not None else float("inf"))
        return hits[:limit]


class RedisGeoStore:
    """Redis GEO backend.

    Requires the optional ``redis`` package and a reachable ``REDIS_URL``. Not
    exercised by the test suite (which runs the Postgres fallback), so it is
    isolated and lazy-imports ``redis.asyncio`` on first use.
    """

    def __init__(self, url: str) -> None:
        try:
            import redis.asyncio as aioredis  # noqa: PLC0415
        except ImportError as exc:  # pragma: no cover - redis not installed
            raise RuntimeError(
                "REDIS_URL is set but the 'redis' package is not installed; "
                "unset REDIS_URL to use the Postgres fallback store."
            ) from exc
        self._redis = aioredis.from_url(url, decode_responses=True)

    @staticmethod
    def _row_key(community_key: str, membership_id: str) -> str:
        return f"presence:row:{community_key}:{membership_id}"

    @staticmethod
    def _geo_key(community_key: str) -> str:
        return f"presence:geo:{community_key}"

    async def heartbeat(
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
    ) -> None:
        ttl_ms = max(
            1, int((expires_at - datetime.now(expires_at.tzinfo)).total_seconds() * 1000)
        )
        row_key = self._row_key(community_key, membership_id)
        geo_key = self._geo_key(community_key)
        payload = json.dumps({"pseudonym": pseudonym, "lat": lat, "lng": lng})
        pipe = self._redis.pipeline()
        if hidden:
            pipe.zrem(geo_key, membership_id)
        else:
            # Redis GEOADD takes (longitude, latitude, member).
            pipe.geoadd(geo_key, (lng, lat, membership_id))
        pipe.set(row_key, payload, px=ttl_ms)
        await pipe.execute()

    async def hide(
        self, *, community_key: str, membership_id: str, hidden: bool = True
    ) -> None:
        geo_key = self._geo_key(community_key)
        row_key = self._row_key(community_key, membership_id)
        if hidden:
            # Removing from the GEO set hides immediately; the metadata row keeps
            # its own TTL and expires naturally. reveal cannot restore coords, so
            # the member's next heartbeat re-adds them.
            await self._redis.zrem(geo_key, membership_id)
        else:
            # Reveal restores from the still-live row when present.
            raw = await self._redis.get(row_key)
            if raw is not None:
                data = json.loads(raw)
                await self._redis.geoadd(
                    geo_key, (data["lng"], data["lat"], membership_id)
                )

    async def expire_member(self, *, community_key: str, membership_id: str) -> None:
        await self._redis.zrem(self._geo_key(community_key), membership_id)
        await self._redis.delete(self._row_key(community_key, membership_id))

    async def get_position(
        self, *, community_key: str, membership_id: str, now: datetime
    ) -> GeoHit | None:
        raw = await self._redis.get(self._row_key(community_key, membership_id))
        if raw is None:
            return None
        data = json.loads(raw)
        return GeoHit(
            membership_id=membership_id,
            pseudonym=data["pseudonym"],
            lat=data["lat"],
            lng=data["lng"],
        )

    async def query_nearby(
        self,
        *,
        community_key: str,
        lat: float,
        lng: float,
        radius_m: float,
        now: datetime,
        limit: int,
    ) -> list[GeoHit]:
        try:
            results = await self._redis.geosearch(
                self._geo_key(community_key),
                longitude=lng,
                latitude=lat,
                radius=radius_m,
                unit="m",
                sort="ASC",
                count=limit,
                withdist=True,
                withcoord=True,
            )
        except Exception as exc:  # pragma: no cover - older redis-server / no GEOSEARCH
            if exc.__class__.__name__ == "ResponseError":
                return []
            raise

        hits: list[GeoHit] = []
        for membership_id, distance_m, coord in results:
            raw = await self._redis.get(self._row_key(community_key, membership_id))
            if raw is None:
                await self._redis.zrem(self._geo_key(community_key), membership_id)
                continue
            data = json.loads(raw)
            # coord is (lng, lat) per Redis convention.
            hits.append(
                GeoHit(
                    membership_id=membership_id,
                    pseudonym=data["pseudonym"],
                    lat=data["lat"],
                    lng=data["lng"],
                    distance_m=float(distance_m),
                )
            )
        return hits


def build_geo_store(
    redis_url: str | None, repository: PresenceRepository
) -> GeoStore:
    """Return the Redis GEO store when configured, else the Postgres fallback."""
    if redis_url:
        return RedisGeoStore(redis_url)
    return PostgresGeoStore(repository)
