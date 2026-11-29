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
"""Reservation system adapter — `ReservationSystem` protocol, `SandboxReservationSystem`.

Selected by `settings.RESERVATION_PROVIDER` (currently only "sandbox") via
`get_reservation_system()`.
"""

from __future__ import annotations

import hashlib
from datetime import datetime, timedelta, timezone
from typing import Protocol

from pydantic import BaseModel

from app.settings import Settings, get_settings

_HOLD_TTL = timedelta(hours=48)


class Hold(BaseModel):
    """A held (not yet locked-in) lodge reservation."""

    confirmation_no: str
    expires_at: datetime


class ReservationSystem(Protocol):
    """External reservation-inventory boundary."""

    async def hold(
        self,
        package_id: str,
        lodge_ids: list[str],
        dates: list[str],
        party_size: int,
    ) -> Hold:
        """Place a hold for `party_size` across `lodge_ids` on `dates`."""
        ...


class SandboxReservationSystem:
    """Deterministic sandbox implementation: no real inventory system.

    `confirmation_no` is derived from a stable hash of the request inputs, so
    calling `hold()` twice with identical arguments returns the same
    confirmation number (useful for idempotent retries and tests).
    """

    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings

    async def hold(
        self,
        package_id: str,
        lodge_ids: list[str],
        dates: list[str],
        party_size: int,
    ) -> Hold:
        """Return a deterministic `Hold` for the given inputs."""
        key = "|".join(
            [package_id, ",".join(sorted(lodge_ids)), ",".join(sorted(dates)), str(party_size)]
        )
        digest = hashlib.sha256(key.encode("utf-8")).hexdigest()
        confirmation_no = f"SBX-{digest[:10].upper()}"
        expires_at = datetime.now(timezone.utc) + _HOLD_TTL
        return Hold(confirmation_no=confirmation_no, expires_at=expires_at)


def get_reservation_system(settings: Settings | None = None) -> ReservationSystem:
    """Return the configured `ReservationSystem` (`settings.RESERVATION_PROVIDER`)."""
    settings = settings or get_settings()
    if settings.RESERVATION_PROVIDER == "sandbox":
        return SandboxReservationSystem(settings)
    raise ValueError(f"unknown RESERVATION_PROVIDER: {settings.RESERVATION_PROVIDER!r}")
