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
"""get_checklist, update_checklist_item, generate_trip_brief, set_travel_date —
PRE_DEPARTURE readiness tools for the pre_departure sub-agent (plan §6).

These are async ADK tool functions with pydantic I/O models and full
docstrings (the ADK uses the docstring as the tool description for the LLM),
following exactly the pattern of `app/tools/state_tools.py`: `case_id` is
read from `tool_context.state["case_id"]` via `case_id_from_context`, and
every state-changing call goes over HTTP to the FastAPI app's `/internal/*`
routes (never `CaseRepository` / `SafariResumeHandler` directly — agents run
remotely on Agent Runtime), protected by a shared bearer token
(`app/tools/_internal_client.py`).
"""

from __future__ import annotations

from datetime import datetime

from google.adk.tools import ToolContext
from pydantic import BaseModel, Field

from app.tools._internal_client import case_id_from_context, internal_request

# ---------------------------------------------------------------------------
# get_checklist
# ---------------------------------------------------------------------------


class ChecklistItemOut(BaseModel):
    """One readiness-checklist entry, mirroring `app.state_schema.ChecklistItem`."""

    key: str
    label: str
    status: str = Field(description='"pending" or "done".')
    required: bool = True
    note: str | None = None
    updated_at: str | None = None
    updated_by: str | None = Field(
        default=None, description='Who last updated this item: "client", "agent", or "ops:<email>".'
    )


class ChecklistProgress(BaseModel):
    """Readiness checklist completion counts."""

    done: int
    total: int


class TripBriefSummary(BaseModel):
    """The existing trip brief's version + summary, if one has been generated."""

    version: int
    summary: str


class GetChecklistOutput(BaseModel):
    """Result of `get_checklist`."""

    checklist: list[ChecklistItemOut] = Field(default_factory=list)
    progress: ChecklistProgress
    travel_date: str | None = Field(
        default=None, description="ISO date (YYYY-MM-DD) of departure, or null if not yet set."
    )
    days_to_departure: int | None = Field(
        default=None, description="Server-computed days remaining until travel_date, or null."
    )
    trip_brief: TripBriefSummary | None = Field(
        default=None,
        description="The latest trip brief's version + summary, or null if none exists.",
    )


async def get_checklist(tool_context: "ToolContext") -> GetChecklistOutput:
    """Fetch the authoritative PRE_DEPARTURE readiness checklist for this case.

    Use this before saying anything about checklist status, the travel date,
    days remaining, or whether a trip brief already exists — never rely on
    earlier turns, since the client (or another agent turn) may have updated
    any of this since you last checked. This is also the first call in the
    trip-brief flow: check whether a brief already exists and whether
    `travel_date` is set before deciding whether to generate a new one.

    Args:
        tool_context: ADK tool context; `case_id` is read from session state.

    Returns:
        `GetChecklistOutput` with the checklist items, done/total progress,
        the travel date and days-to-departure (server-computed), and the
        latest trip brief summary if one exists.
    """
    case_id = case_id_from_context(tool_context)
    body = await internal_request("GET", f"/internal/cases/{case_id}/checklist")
    progress = body.get("progress", {})
    trip_brief = body.get("trip_brief")
    return GetChecklistOutput(
        checklist=[ChecklistItemOut(**item) for item in body.get("checklist", [])],
        progress=ChecklistProgress(done=progress.get("done", 0), total=progress.get("total", 0)),
        travel_date=body.get("travel_date"),
        days_to_departure=body.get("days_to_departure"),
        trip_brief=TripBriefSummary(**trip_brief) if trip_brief else None,
    )


# ---------------------------------------------------------------------------
# update_checklist_item
# ---------------------------------------------------------------------------


class UpdateChecklistItemInput(BaseModel):
    """Input for `update_checklist_item`."""

    item_key: str = Field(description="The checklist item's key, e.g. 'visa', 'travel_insurance'.")
    status: str = Field(description='"done" or "pending".')
    note: str | None = Field(
        default=None, description="Optional free text, e.g. a policy number or flight number."
    )


class UpdateChecklistItemOutput(BaseModel):
    """Result of `update_checklist_item`."""

    item: ChecklistItemOut
    progress: ChecklistProgress


async def update_checklist_item(
    input: UpdateChecklistItemInput, tool_context: "ToolContext"
) -> UpdateChecklistItemOutput:
    """Mark one readiness-checklist item done or pending.

    Only call this with `status="done"` when the client has EXPLICITLY
    confirmed that item in this conversation (e.g. "yes, I've bought travel
    insurance" or "my visa is sorted") — never mark an item done because you
    assume it's handled, and never invent whether a requirement applies to
    the client's destination. 404s if `item_key` doesn't match a seeded
    item; 409s if the checklist hasn't been seeded yet (case not yet in
    PRE_DEPARTURE) — in either case, call `get_checklist` to see the real
    item keys before retrying.

    Args:
        input: The item key, new status, and optional note.
        tool_context: ADK tool context; `case_id` is read from session state.

    Returns:
        `UpdateChecklistItemOutput` with the updated item and the fresh
        done/total progress count.
    """
    case_id = case_id_from_context(tool_context)
    body = await internal_request(
        "PATCH",
        f"/internal/cases/{case_id}/checklist/{input.item_key}",
        json={"status": input.status, "note": input.note},
    )
    progress = body.get("progress", {})
    return UpdateChecklistItemOutput(
        item=ChecklistItemOut(**body["item"]),
        progress=ChecklistProgress(done=progress.get("done", 0), total=progress.get("total", 0)),
    )


# ---------------------------------------------------------------------------
# generate_trip_brief
# ---------------------------------------------------------------------------


class TripBriefSectionInput(BaseModel):
    """One section of a trip brief."""

    heading: str = Field(description="A short section heading, e.g. 'Weather in October'.")
    body: str = Field(description="The section's body text.")


class GroundingSourceInput(BaseModel):
    """Exact title/link attribution returned by Maps Grounding Lite."""

    title: str = Field(min_length=1, max_length=500)
    link: str = Field(pattern=r"^https?://", max_length=2048)


class GenerateTripBriefInput(BaseModel):
    """Input for `generate_trip_brief`."""

    summary: str = Field(description="A 1-2 sentence overview of the trip brief.")
    sections: list[TripBriefSectionInput] = Field(
        description="The brief's sections, e.g. weather, packing notes, lodge/route facts."
    )
    as_of: datetime | None = Field(
        default=None,
        description="When any Maps-grounded material was checked; defaults to server time.",
    )
    sources: list[GroundingSourceInput] = Field(
        default_factory=list,
        description="Exact Maps attribution titles and links for grounded statements.",
    )


class GenerateTripBriefOutput(BaseModel):
    """Result of `generate_trip_brief`."""

    version: int = Field(description="The new trip-brief version number.")
    url: str = Field(description="The path the client can open to view the rendered brief.")


async def generate_trip_brief(
    input: GenerateTripBriefInput, tool_context: "ToolContext"
) -> GenerateTripBriefOutput:
    """Compose and persist a new trip brief for this case.

    Call this ONCE per brief, with all sections composed together — the
    server renders your text through an autoescaped template and stores it
    as the case's trip brief (incrementing the version). Before calling
    this: confirm via `get_checklist` that a brief doesn't already exist for
    the current `travel_date` (if one does and the travel date is unchanged,
    do not regenerate — point the client at the existing brief instead), and
    make sure `travel_date` is set (call `set_travel_date` first if it's
    missing). Use the Maps Grounding Lite tools (`lookup_weather`,
    `search_places`, `compute_routes`), when available, to ground weather
    and lodge/route facts for the booked package around the travel dates;
    attribute any Maps-sourced fact to Google Maps in the section text. If
    Maps tools are unavailable, compose a catalogue-only brief and do not
    mention the outage.

    Args:
        input: The brief's summary and composed sections.
        tool_context: ADK tool context; `case_id` is read from session state.

    Returns:
        `GenerateTripBriefOutput` with the new version number and the URL
        the client can use to view the rendered brief.
    """
    case_id = case_id_from_context(tool_context)
    payload = {
        "summary": input.summary,
        "sections": [section.model_dump() for section in input.sections],
    }
    if input.as_of is not None:
        payload["as_of"] = input.as_of.isoformat()
    if input.sources:
        payload["sources"] = [source.model_dump() for source in input.sources]
    body = await internal_request("POST", f"/internal/cases/{case_id}/trip-brief", json=payload)
    return GenerateTripBriefOutput(version=body["version"], url=body["url"])


# ---------------------------------------------------------------------------
# set_travel_date
# ---------------------------------------------------------------------------


class SetTravelDateInput(BaseModel):
    """Input for `set_travel_date`."""

    travel_date: str = Field(description="Departure date as an ISO date string, YYYY-MM-DD.")


class SetTravelDateOutput(BaseModel):
    """Result of `set_travel_date`."""

    travel_date: str
    days_to_departure: int = Field(description="Server-computed days remaining until travel_date.")


async def set_travel_date(
    input: SetTravelDateInput, tool_context: "ToolContext"
) -> SetTravelDateOutput:
    """Set (or update) the case's departure date.

    Ask the client for their departure date if `get_checklist` shows
    `travel_date` is missing — the countdown and trip brief both depend on
    it. The server rejects dates in the past (raises); if that happens, ask
    the client to double-check the date.

    Args:
        input: The new travel date, as an ISO date string.
        tool_context: ADK tool context; `case_id` is read from session state.

    Returns:
        `SetTravelDateOutput` with the confirmed travel date and the
        server-computed days remaining until departure.
    """
    case_id = case_id_from_context(tool_context)
    body = await internal_request(
        "PUT",
        f"/internal/cases/{case_id}/travel-date",
        json={"travel_date": input.travel_date},
    )
    return SetTravelDateOutput(
        travel_date=body["travel_date"], days_to_departure=body["days_to_departure"]
    )


__all__ = [
    "ChecklistItemOut",
    "ChecklistProgress",
    "GenerateTripBriefInput",
    "GenerateTripBriefOutput",
    "GetChecklistOutput",
    "SetTravelDateInput",
    "SetTravelDateOutput",
    "TripBriefSectionInput",
    "TripBriefSummary",
    "UpdateChecklistItemInput",
    "UpdateChecklistItemOutput",
    "generate_trip_brief",
    "get_checklist",
    "set_travel_date",
    "update_checklist_item",
]
