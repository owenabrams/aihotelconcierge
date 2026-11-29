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
"""get_memories, get_trip_stats, regenerate_memoir, get_campfire_history —
POST_TRIP reflection tools for the post_trip sub-agent (the Campfire Agent,
Zaabu) (plan §2.6 / Phase C).

These are async ADK tool functions with pydantic I/O models and full
docstrings (the ADK uses the docstring as the tool description for the LLM),
following exactly the pattern of `app/tools/in_trip_tools.py` /
`app/tools/pre_departure_tools.py`: `case_id` is read from
`tool_context.state["case_id"]` via `case_id_from_context`, and every call
goes over HTTP to the FastAPI app's `/internal/*` routes (never
`CaseRepository` / `SafariResumeHandler` directly — agents run remotely on
Agent Runtime), protected by a shared bearer token
(`app/tools/_internal_client.py`).

NOTE: this module previously took a keyword-only `_session: Any = None`
parameter on every tool function, expecting the ADK runtime to inject a live
`AsyncSession` — it never did (ADK's `FunctionTool` only injects
`ToolContext`-typed parameters, and a bare `_session: Any` isn't even
included in the function declaration sent to the model), so `_session` was
always `None` in production. `regenerate_memoir` returned
`{"error": "No database session available"}` on every call (surfaced to the
client as the Campfire Agent's "technical hiccup" apology), and
`get_memories` / `get_campfire_history` silently returned empty results.
Rewritten to the internal-API pattern used by every other sub-agent's tools.
"""

from __future__ import annotations

from google.adk.tools import ToolContext
from pydantic import BaseModel, Field

from app.tools._internal_client import case_id_from_context, internal_request

# ---------------------------------------------------------------------------
# get_memories
# ---------------------------------------------------------------------------


class GetMemoriesInput(BaseModel):
    """Input for `get_memories`."""

    query: str = Field(description="Natural-language description of the moment to find.")
    top_k: int = Field(default=5, description="Max number of results to return.")


class MemoryResult(BaseModel):
    """One semantic-memory search result."""

    content: str = Field(description="The stored memory chunk's text.")
    source_kind: str = Field(description='Where this memory came from, e.g. "sighting", "chat".')
    score: float = Field(description="Cosine similarity to the query (0-1, higher is closer).")


class GetMemoriesOutput(BaseModel):
    """Result of `get_memories`."""

    results: list[MemoryResult] = Field(default_factory=list)


async def get_memories(
    input: GetMemoriesInput, tool_context: "ToolContext"
) -> GetMemoriesOutput:
    """Search the case's semantic memory for moments matching a query.

    Searches through embedded sighting notes, chat transcripts, and trip
    stats to find the most relevant memories. Returns up to `top_k` results
    with content, source_kind, and similarity score. Use this to help the
    client reminisce about specific moments — "the sunrise over the
    Serengeti," "the sound of lions at night," etc. Report only what this
    returns; never invent a memory that isn't in the results. Best-effort:
    an empty list means no vector search is available or nothing matched —
    not that the trip had no memorable moments.

    Args:
        input: The search query and max result count.
        tool_context: ADK tool context; `case_id` is read from session state.

    Returns:
        `GetMemoriesOutput` with up to `top_k` scored memory chunks.
    """
    case_id = case_id_from_context(tool_context)
    body = await internal_request(
        "GET",
        f"/internal/cases/{case_id}/memories",
        params={"query": input.query, "top_k": input.top_k},
    )
    return GetMemoriesOutput(results=[MemoryResult(**r) for r in body.get("results", [])])


# ---------------------------------------------------------------------------
# get_trip_stats
# ---------------------------------------------------------------------------


class GetTripStatsOutput(BaseModel):
    """Result of `get_trip_stats`."""

    duration_days: int = Field(description="Trip length in days (booked duration, or 7 default).")
    parks_visited: int = Field(description="Count of distinct parks with a recorded sighting.")
    parks_list: list[str] = Field(default_factory=list)
    species_count: int = Field(description="Count of distinct species with a recorded sighting.")
    species_list: list[str] = Field(default_factory=list)
    sightings_count: int = Field(description="Total sightings recorded during the trip.")
    photo_count: int = Field(description="Count of sightings with a photo attached.")
    trip_dates: str = Field(description="Human-readable trip date range, or empty if unknown.")
    memoir_generated: bool = Field(description="Whether a memoir has already been generated.")
    memoir_version: int | None = Field(
        default=None, description="The current memoir version, or null if none generated yet."
    )


async def get_trip_stats(tool_context: "ToolContext") -> GetTripStatsOutput:
    """Return a summary of the trip's statistics for reflection.

    Includes: duration, parks visited, species spotted, sighting/photo
    counts, the trip date range, and whether a memoir has been generated.
    Use this to ground reflections in concrete facts — "you visited 3 parks
    over 7 days and spotted 12 different species" — rather than guessing.
    These are the exact same stats the memoir itself is built from.

    Args:
        tool_context: ADK tool context; `case_id` is read from session state.

    Returns:
        `GetTripStatsOutput` with the trip's stats.
    """
    case_id = case_id_from_context(tool_context)
    body = await internal_request("GET", f"/internal/cases/{case_id}/trip-stats")
    return GetTripStatsOutput(**body)


# ---------------------------------------------------------------------------
# regenerate_memoir
# ---------------------------------------------------------------------------


class RegenerateMemoirOutput(BaseModel):
    """Result of `regenerate_memoir`."""

    artifact_id: str = Field(description="The new memoir artifact id, e.g. 'memoir-v2'.")
    version: int = Field(description="The new memoir version number.")


async def regenerate_memoir(tool_context: "ToolContext") -> RegenerateMemoirOutput:
    """Regenerate the safari memoir with the latest trip data.

    Triggers a fresh memoir generation including all current sightings, trip
    stats, and semantic memories. Returns the new artifact_id and version
    number. Use this when the client wants an updated memoir after adding
    late entries or corrections, or when no memoir exists yet and they ask
    for one. The server renders and stores the new version; do not claim it
    is ready until this call succeeds.

    Args:
        tool_context: ADK tool context; `case_id` is read from session state.

    Returns:
        `RegenerateMemoirOutput` with the new artifact id and version.
    """
    case_id = case_id_from_context(tool_context)
    # Memoir generation renders a full HTML template plus a semantic memory
    # search over the case's embeddings and can comfortably exceed the 10s
    # default internal_request timeout, especially on a cold start — a
    # ReadTimeout here previously surfaced to the client as "agent turn
    # failed" even though the server-side generation had already succeeded
    # (memoir_version was persisted; only the HTTP response to the tool
    # timed out). Give this call more headroom.
    body = await internal_request(
        "POST", f"/internal/cases/{case_id}/memoir/regenerate", timeout=45.0
    )
    return RegenerateMemoirOutput(**body)


# ---------------------------------------------------------------------------
# get_campfire_history
# ---------------------------------------------------------------------------


class CampfirePrompt(BaseModel):
    """One campfire reflection prompt row."""

    id: str
    case_id: str
    prompt_text: str
    schedule_kind: str = Field(description='e.g. "2h", "1d" — when this prompt was scheduled for.')
    created_at: str | None = None
    delivered_at: str | None = Field(
        default=None, description="ISO timestamp this prompt was delivered, or null if pending."
    )


class GetCampfireHistoryOutput(BaseModel):
    """Result of `get_campfire_history`."""

    prompts: list[CampfirePrompt] = Field(default_factory=list)


async def get_campfire_history(tool_context: "ToolContext") -> GetCampfireHistoryOutput:
    """Return the client's campfire reflection prompt history.

    Lists all campfire prompts for this case — both delivered and
    undelivered — with their prompt text, schedule kind, and delivery
    status. Use this to avoid repeating prompts that have already been
    answered, and to reference back to earlier reflections in conversation.

    Args:
        tool_context: ADK tool context; `case_id` is read from session state.

    Returns:
        `GetCampfireHistoryOutput` with every campfire prompt for this case.
    """
    case_id = case_id_from_context(tool_context)
    body = await internal_request("GET", f"/internal/cases/{case_id}/campfire-history")
    return GetCampfireHistoryOutput(
        prompts=[CampfirePrompt(**p) for p in body.get("prompts", [])]
    )


__all__ = [
    "CampfirePrompt",
    "GetCampfireHistoryOutput",
    "GetMemoriesOutput",
    "GetTripStatsOutput",
    "MemoryResult",
    "RegenerateMemoirOutput",
    "get_campfire_history",
    "get_memories",
    "get_trip_stats",
    "regenerate_memoir",
]
