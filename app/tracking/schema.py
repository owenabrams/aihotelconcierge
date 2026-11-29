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
"""Request/response contracts for the dedicated own-GPS telemetry store.

These schemas cover the *new* batched recorder transport
(``POST /api/cases/{id}/location/batch``) and the adapted legacy single
breadcrumb shape. Validation is deliberately strict: non-finite or out-of
-range coordinates, negative/impossible accuracy, spoofed speeds and
clock-drifted timestamps are rejected per-sample (with a machine-readable
reason) rather than poisoning the whole batch.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.story_privacy import valid_wgs84_coordinates

# Bounds for honest, plausible device samples. These are rejection bounds,
# not evidence: a sample inside them is stored, never interpreted.
_MAX_ACCURACY_M = 100_000.0
_MAX_SPEED_MPS = 150.0
_CLOCK_SKEW_TOLERANCE_SECONDS = 300.0

LocationSampleSource = Literal["own_gps"]


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class LocationSampleIn(BaseModel):
    """One client GPS sample destined for the dedicated telemetry store.

    ``sample_id`` is the client-supplied UUID used for idempotent batch
    uploads (outbox retries re-send the same ids; duplicates are acked
    without storing twice). ``heading_deg``/``speed_mps`` are accepted from
    older clients for request compatibility, but only ``speed_mps`` is used
    server-side (as a plausibility check) — the dedicated store keeps
    position/accuracy/capture time only.
    """

    model_config = ConfigDict(extra="forbid")

    sample_id: str = Field(min_length=8, max_length=64)
    lat: float
    lng: float
    accuracy_m: float | None = None
    heading_deg: float | None = None
    speed_mps: float | None = None
    ts: datetime = Field(default_factory=_utcnow)


class LocationBatchRequest(BaseModel):
    """A bounded batch of queued samples from the client outbox."""

    model_config = ConfigDict(extra="forbid")

    samples: list[LocationSampleIn] = Field(min_length=1, max_length=100)


class LocationSampleRejection(BaseModel):
    """A per-sample rejection with a stable, coordinate-free reason."""

    model_config = ConfigDict(extra="forbid")

    sample_id: str
    reason: Literal[
        "invalid_coordinates",
        "invalid_accuracy",
        "implausible_speed",
        "future_timestamp",
        "expired",
        "duplicate",
        "unknown",
    ]


class LocationBatchAck(BaseModel):
    """Idempotent batch acknowledgement consumed by the client outbox.

    ``acked`` sample ids are durably stored (or were already stored) and the
    client may drop them from its outbox. ``rejected`` ids must be dropped
    too — retrying them can never succeed.
    """

    model_config = ConfigDict(extra="forbid")

    acked: list[str] = Field(default_factory=list)
    rejected: list[LocationSampleRejection] = Field(default_factory=list)
    server_time: datetime = Field(default_factory=_utcnow)


def validate_sample(
    sample: LocationSampleIn, *, now: datetime, retention_seconds: float
) -> str | None:
    """Return a rejection reason for ``sample``, or ``None`` when plausible.

    Pure policy function so integration tests (and the recorder's own dev
    tools) can share the exact server rules.
    """
    if not valid_wgs84_coordinates(sample.lat, sample.lng):
        return "invalid_coordinates"
    if sample.accuracy_m is not None and not 0 <= sample.accuracy_m <= _MAX_ACCURACY_M:
        return "invalid_accuracy"
    if sample.speed_mps is not None and not 0 <= sample.speed_mps <= _MAX_SPEED_MPS:
        return "implausible_speed"
    captured = sample.ts
    if captured.tzinfo is None:
        captured = captured.replace(tzinfo=timezone.utc)
    if (captured - now).total_seconds() > _CLOCK_SKEW_TOLERANCE_SECONDS:
        return "future_timestamp"
    if (now - captured).total_seconds() > retention_seconds:
        return "expired"
    return None


__all__ = [
    "LocationBatchAck",
    "LocationBatchRequest",
    "LocationSampleIn",
    "LocationSampleRejection",
    "validate_sample",
]
