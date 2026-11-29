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
"""Pure helpers and request/response models for live community presence (Task 15).

Everything here is side-effect free so it can be unit-tested without a database,
mirroring ``app/tracking/schema.py``. Coordinate paths are validated up front so
invalid input never reaches the store or the WebSocket fan-out.
"""

from __future__ import annotations

import hashlib
import math
from datetime import datetime
from uuid import uuid4

from pydantic import BaseModel, Field

_EARTH_RADIUS_M = 6_371_000.0

_PSEUDONYM_ADJECTIVES = (
    "amber",
    "baobab",
    "crimson",
    "dune",
    "ember",
    "golden",
    "ivory",
    "jade",
    "onyx",
    "russet",
    "sage",
    "tangerine",
)
_PSEUDONYM_ANIMALS = (
    "aardvark",
    "caracal",
    "cheetah",
    "duiker",
    "elephant",
    "flamingo",
    "giraffe",
    "hippo",
    "ibis",
    "jackal",
    "kudu",
    "leopard",
)


def default_pseudonym(seed: str | None = None) -> str:
    """A stable, human-friendly, non-identifying pseudonym.

    ``seed`` lets callers (and tests) request a deterministic value; omitted, it
    derives from a fresh UUID. Never derived from email/name so identities are
    not recoverable from the pseudonym.
    """
    raw = seed or uuid4().hex
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    adjective = _PSEUDONYM_ADJECTIVES[int(digest[0:2], 16) % len(_PSEUDONYM_ADJECTIVES)]
    animal = _PSEUDONYM_ANIMALS[int(digest[2:4], 16) % len(_PSEUDONYM_ANIMALS)]
    return f"{adjective}-{animal}-{digest[-4:]}"


def is_valid_coordinate(lat: float, lng: float) -> bool:
    """True when ``lat``/``lng`` are finite and inside the WGS84 envelope."""
    return (
        isinstance(lat, (int, float))
        and isinstance(lng, (int, float))
        and math.isfinite(float(lat))
        and math.isfinite(float(lng))
        and -90.0 <= float(lat) <= 90.0
        and -180.0 <= float(lng) <= 180.0
    )


def haversine_m(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Great-circle distance in metres between two WGS84 coordinates."""
    phi1 = math.radians(float(lat1))
    phi2 = math.radians(float(lat2))
    d_phi = math.radians(float(lat2) - float(lat1))
    d_lambda = math.radians(float(lng2) - float(lng1))
    a = (
        math.sin(d_phi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2.0) ** 2
    )
    return 2.0 * _EARTH_RADIUS_M * math.asin(math.sqrt(min(1.0, a)))


def community_key(tenant_id: str, reserve_id: str) -> str:
    """Opaque store key isolating one operator/reserve community's active rows."""
    return f"{tenant_id}:{reserve_id}"


class PresenceLocation(BaseModel):
    """A single validated heartbeat coordinate."""

    lat: float
    lng: float

    def validate_coordinates(self) -> None:
        if not is_valid_coordinate(self.lat, self.lng):
            raise ValueError("invalid_coordinates")


class PresenceContact(BaseModel):
    """A pseudonymized nearby contact. Coordinates are never serialized."""

    member_id: str
    pseudonym: str
    distance_m: float | None = None


class PresenceStatus(BaseModel):
    """The member's own presence state, safe to render in the client portal."""

    member_id: str
    pseudonym: str
    adult_status: str
    booking_active: bool
    consent_epoch: int
    status: str
    hidden: bool
    window_start: datetime | None = None
    window_end: datetime | None = None
    suspended_until: datetime | None = None
    presence_enabled: bool = False


class PresenceOptInRequest(BaseModel):
    """Optional trip window for the exact-location consent."""

    window_start: datetime | None = None
    window_end: datetime | None = None


class PresenceHeartbeat(BaseModel):
    lat: float
    lng: float


class PresenceEligibilityUpdate(BaseModel):
    """Operator governance over a member's restricted eligibility."""

    adult_status: str = Field(default="unknown")
    booking_active: bool = True
    suspended_until: datetime | None = None


class PresenceBlockRequest(BaseModel):
    """Create/activate a symmetric block between two memberships."""

    other_member_id: str
    reason: str | None = None


class PresenceReportRequest(BaseModel):
    """Intake a pseudonymized abuse report about another member."""

    subject_member_id: str
    reason: str
    detail: str | None = None


class PresenceExclusionZoneCreate(BaseModel):
    """Provision a server-side lodge/private-site/sensitive-wildlife exclusion circle."""

    label: str
    category: str = "lodge"
    lat: float
    lng: float
    radius_m: float = 250.0
    tenant_id: str | None = None
    active: bool = True


class PresenceKillSwitch(BaseModel):
    """Operator kill switch for a tenant's live-community presence."""

    live_community_enabled: bool
