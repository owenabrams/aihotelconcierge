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
"""Pure, deterministic authored-shot director for the journey replay.

The director turns the privacy-filtered ``JourneyStoryPage`` read model into an
ordered Nepal-style shot list. Every shot is renderer-neutral and references
story geometry *by id* (a story item id or a segment id) rather than by raw
coordinate, so no exact coordinate can ever be introduced by this layer into a
URL, log, analytics event, share card, or public scene manifest.

Shot vocabulary
---------------

``overview``  Establishes the whole trip (fade in from a globe view).
``travel``    Terrain-clamped camera travel along a consented route segment.
``settle``    Eases the camera into a stop (day / lodge / sighting).
``hold``      Static hold on a stop; the content card for a memory.

Transitions are ``cut``, ``fade``, ``orbit``, and ``tilt``. ``altitude_basis``
is ``ground_clamp`` for terrain-following travel and ``authored`` for framed
stops where the renderer derives an authored altitude.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from app.story_schema import JourneyStoryPage

SHOT_KINDS: tuple[str, ...] = ("overview", "travel", "settle", "hold")
TRANSITIONS: tuple[str, ...] = ("cut", "fade", "orbit", "tilt")

_OVERVIEW_DURATION_MS = 3200
_TRAVEL_DURATION_MS = 4600
_SETTLE_DURATION_MS = 2400
_HOLD_DURATION_MS = 5200
_HOLD_WITH_MEDIA_DURATION_MS = 7200


@dataclass(frozen=True, slots=True)
class AuthoredShot:
    """One deterministic, renderer-neutral shot record."""

    ordinal: int
    kind: str
    stop_id: str | None
    camera_intent: dict
    source_refs: list[str] = field(default_factory=list)
    duration_ms: int = 0

    def as_orm_kwargs(self) -> dict:
        """Return ``JourneyReplayShotORM`` constructor kwargs.

        Kept out of the model layer so the director stays importable without
        touching SQLAlchemy.
        """
        return {
            "ordinal": self.ordinal,
            "kind": self.kind,
            "stop_id": self.stop_id,
            "camera_intent": dict(self.camera_intent),
            "source_refs": list(self.source_refs),
            "duration_ms": self.duration_ms,
        }


def _intent(mode: str, transition: str, altitude_basis: str) -> dict:
    """Build a bounded camera intent with no coordinate-bearing keys."""
    return {"mode": mode, "transition": transition, "altitude_basis": altitude_basis}


def direct_shots(page: JourneyStoryPage) -> list[AuthoredShot]:
    """Author an ordered shot list from one privacy-filtered story page.

    The output is deterministic: identical pages yield identical shot lists,
    so regenerating a replay never rewrites history randomly and the replay
    snapshot can be compared byte-for-byte under test.

    Repeated authoring is idempotent as long as the page is unchanged, which is
    what allows the service layer to mint a new immutable ``journey_replays``
    row per ``source_revision`` without mutating an already-published one.
    """
    shots: list[AuthoredShot] = []
    ordinal = 0

    shots.append(
        AuthoredShot(
            ordinal=ordinal,
            kind="overview",
            stop_id=None,
            camera_intent=_intent("global", "fade", "authored"),
            duration_ms=_OVERVIEW_DURATION_MS,
        )
    )
    ordinal += 1

    # Terrain-clamped travel along each consent-qualified segment first, so the
    # camera retraces the journey in trip order before it dwells on any stop.
    for segment in page.segments:
        if segment.kind not in {"recorded", "planned"}:
            continue
        if len(segment.coordinates) < 2:
            continue
        shots.append(
            AuthoredShot(
                ordinal=ordinal,
                kind="travel",
                stop_id=segment.id,
                camera_intent=_intent("follow", "cut", "ground_clamp"),
                duration_ms=_TRAVEL_DURATION_MS,
            )
        )
        ordinal += 1

    # Then settle into, and hold on, each located memory. Memories without a
    # location still produce a hold shot (their text card is the content), so
    # reduced-motion and 2D views never drop a memory.
    for item in page.items:
        if item.location is not None:
            shots.append(
                AuthoredShot(
                    ordinal=ordinal,
                    kind="settle",
                    stop_id=item.id,
                    camera_intent=_intent("follow", "orbit", "authored"),
                    duration_ms=_SETTLE_DURATION_MS,
                )
            )
            ordinal += 1
        media_refs = [media.id for media in item.media]
        shots.append(
            AuthoredShot(
                ordinal=ordinal,
                kind="hold",
                stop_id=item.id,
                camera_intent=_intent("tilt", "fade", "authored"),
                source_refs=[item.id, *media_refs],
                duration_ms=(
                    _HOLD_WITH_MEDIA_DURATION_MS if media_refs else _HOLD_DURATION_MS
                ),
            )
        )
        ordinal += 1

    return shots


__all__ = [
    "SHOT_KINDS",
    "TRANSITIONS",
    "AuthoredShot",
    "direct_shots",
]
