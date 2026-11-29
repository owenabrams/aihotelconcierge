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
"""get_trip_journal, log_sighting — IN_TRIP field-companion tools for the
in_trip sub-agent (plan §7).

These are async ADK tool functions with pydantic I/O models and full
docstrings (the ADK uses the docstring as the tool description for the LLM),
following exactly the pattern of `app/tools/pre_departure_tools.py`: `case_id`
is read from `tool_context.state["case_id"]` via `case_id_from_context`, and
every call goes over HTTP to the FastAPI app's `/internal/*` routes (never
`CaseRepository` / `SafariResumeHandler` directly — agents run remotely on
Agent Runtime), protected by a shared bearer token
(`app/tools/_internal_client.py`).
"""

from __future__ import annotations

from google.adk.tools import ToolContext
from pydantic import BaseModel, Field

from app.tools._internal_client import case_id_from_context, internal_request

# ---------------------------------------------------------------------------
# get_trip_journal
# ---------------------------------------------------------------------------


class JournalSightingPhoto(BaseModel):
    """Agent-safe photo summary for one journal sighting (no raw artifact ids)."""

    has_photo: bool
    exif_taken_at: str | None = Field(
        default=None,
        description="EXIF DateTimeOriginal (ISO, tz-naive trip-local), if a photo has one.",
    )


class JournalSighting(BaseModel):
    """One sighting in the trip journal, in the agent-safe shape the journal route returns."""

    id: str = Field(description="The sighting's id (client- or server-generated UUID).")
    captured_at: str = Field(description="ISO timestamp of when the sighting was captured.")
    note: str | None = None
    lat: float | None = None
    lng: float | None = None
    accuracy_m: float | None = None
    heading_deg: float | None = None
    photo: JournalSightingPhoto
    location_source: str = Field(description='"client_gps", "exif", or "none" — server-derived.')
    location_discrepancy: bool = False
    recorded_by: str = Field(default="client", description='"client" or "agent".')
    synced_at: str | None = Field(
        default=None,
        description="ISO timestamp of when the server received the sighting.",
    )


class JournalGap(BaseModel):
    """One itinerary day with no recorded sighting (a gap-reconstruction candidate)."""

    date: str = Field(description="ISO date (YYYY-MM-DD) of the gap day.")
    park: str | None = None
    lodge_name: str | None = None


class GetTripJournalOutput(BaseModel):
    """Result of `get_trip_journal`."""

    sightings: list[JournalSighting] = Field(default_factory=list)
    count: int = Field(description="Total number of sightings recorded for this case.")
    last_sighting_at: str | None = Field(
        default=None,
        description="ISO timestamp of the most recent sighting, or null if the journal is empty.",
    )
    gaps: list[JournalGap] = Field(
        default_factory=list,
        description="Past itinerary days with no sighting (reconstruction candidates, not facts).",
    )


async def get_trip_journal(tool_context: "ToolContext") -> GetTripJournalOutput:
    """Fetch the client's in-trip sighting journal for this case.

    Use this before answering "what have we seen so far?" or anything about
    past sightings — never rely on earlier turns, since the client may have
    added entries through the app since you last checked. The journal is the
    client's own record; report only what it returns and never invent
    sightings, dates, counts, or locations. `gaps` are itinerary days the
    gap-reconstruction job flagged as having no sighting — they are
    inferences, not confirmed sightings, so present them as such (or not at
    all) and never state the client "saw" something on a gap day.

    Args:
        tool_context: ADK tool context; `case_id` is read from session state.

    Returns:
        `GetTripJournalOutput` with the sightings (agent-safe shape — photo
        reduced to `{has_photo, exif_taken_at}`), a count, the latest sighting
        timestamp, and the itinerary gap days.
    """
    case_id = case_id_from_context(tool_context)
    body = await internal_request("GET", f"/internal/cases/{case_id}/journal")
    return GetTripJournalOutput(
        sightings=[JournalSighting(**sighting) for sighting in body.get("sightings", [])],
        count=body.get("count", 0),
        last_sighting_at=body.get("last_sighting_at"),
        gaps=[JournalGap(**gap) for gap in body.get("gaps", [])],
    )


# ---------------------------------------------------------------------------
# log_sighting
# ---------------------------------------------------------------------------


class LogSightingInput(BaseModel):
    """Input for `log_sighting`."""

    note: str | None = Field(
        default=None,
        description="What the client saw, e.g. 'a leopard near the river'.",
    )
    lat: float | None = Field(
        default=None, description="Latitude the client dictated in chat, if any."
    )
    lng: float | None = Field(
        default=None, description="Longitude the client dictated in chat, if any."
    )


class LogSightingOutput(BaseModel):
    """Result of `log_sighting`."""

    sighting_id: str = Field(description="The server-minted id of the recorded sighting.")
    captured_at: str | None = Field(
        default=None,
        description="ISO timestamp the server stamped (null on a deduplicated no-op).",
    )
    has_photo: bool = Field(
        default=False,
        description="Always false for agent-recorded sightings (photos go through the app).",
    )
    location_source: str = Field(description='"client_gps", "exif", or "none" — server-derived.')
    count: int = Field(description="Total sightings recorded for this case after this one.")
    last_sighting_at: str | None = Field(
        default=None,
        description="ISO timestamp of the most recent sighting, or null if the journal is empty.",
    )
    deduplicated: bool = Field(
        default=False,
        description="True if a duplicate sighting id was ignored (no second entry written).",
    )


async def log_sighting(
    input: LogSightingInput, tool_context: "ToolContext"
) -> LogSightingOutput:
    """Record a text-only sighting the client described in this conversation.

    Only call this when the client has EXPLICITLY described something they
    saw in this conversation (e.g. "we just saw a leopard near the river") —
    never log a sighting because you assume one happened, and never log one
    for a place mention or a question that isn't a sighting they're reporting
    now. This records a text-only entry: photos go through the app, not chat,
    so never ask the client to send a photo here and never claim a photo was
    attached. The server mints the sighting id and stamps the capture time;
    409s if the case is not in IN_TRIP, and 422s if the note is too long — in
    either case, surface the error to the client rather than retrying blindly.

    Args:
        input: The client's note and optional lat/lng dictated in chat.
        tool_context: ADK tool context; `case_id` is read from session state.

    Returns:
        `LogSightingOutput` with the recorded sighting's id, the server-stamped
        capture time, the fresh sighting count, and the latest sighting
        timestamp.
    """
    case_id = case_id_from_context(tool_context)
    body = await internal_request(
        "POST",
        f"/internal/cases/{case_id}/sightings",
        json=input.model_dump(exclude_none=True),
    )
    return LogSightingOutput(
        sighting_id=body["sighting_id"],
        captured_at=body.get("captured_at"),
        has_photo=body.get("has_photo", False),
        location_source=body.get("location_source", "none"),
        count=body.get("count", 0),
        last_sighting_at=body.get("last_sighting_at"),
        deduplicated=body.get("deduplicated", False),
    )


__all__ = [
    "GetTripJournalOutput",
    "JournalGap",
    "JournalSighting",
    "JournalSightingPhoto",
    "LogSightingInput",
    "LogSightingOutput",
    "get_trip_journal",
    "log_sighting",
]
