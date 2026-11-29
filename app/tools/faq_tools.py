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
"""get_outfitter_faq — company-scoped FAQ / knowledge-base lookup tool (Item D).

Follows the exact `app/tools/*_tools.py` conventions used throughout this
codebase: pydantic I/O models, a full docstring (the ADK uses it as the tool
description for the LLM), `case_id_from_context` + `internal_request` — the
tool never touches the database directly (agents run remotely on Agent
Runtime), it always goes over HTTP to the FastAPI app's `/internal/*` routes.

The tool's `company_id` is resolved via `/internal/cases/{case_id}/status`
(which now includes `company_id` in its response) rather than reading it out
of `tool_context.state`, since no other tool module seeds `company_id` into
session state today — this keeps the tool self-contained and correct even if
the coordinator's state-seeding callback is never updated to carry it.

For the "what do previous clients say" question specifically, this tool also
samples a handful of recent, real, high-star `rating_submitted` testimonials
for the case's company (via `/internal/companies/{company_id}/testimonials`)
so the agent can honestly quote real traveler feedback instead of inventing
any. Detection of "is this the testimonials question" is a small keyword
heuristic over `question` (see `_looks_like_testimonial_question`) — best
effort, not exhaustive; when in doubt the tool still returns the full FAQ
list, so the agent can find the right seeded entry itself.
"""

from __future__ import annotations

from google.adk.tools import ToolContext
from pydantic import BaseModel, Field

from app.tools._internal_client import case_id_from_context, internal_request

# Keyword heuristic for "what do previous clients say"-shaped questions —
# deliberately broad (any of these substrings, case-insensitive) since the
# client may phrase it many ways ("what do other travelers think", "any
# reviews", "testimonials?", etc.) and a false positive just means the
# (harmless, small) testimonial sample is fetched alongside the FAQ list
# even when not strictly needed.
_TESTIMONIAL_KEYWORDS: tuple[str, ...] = (
    "previous client",
    "past client",
    "other travelers",
    "other traveller",
    "other customers",
    "review",
    "testimonial",
    "what do people say",
    "what do clients say",
    "what do guests say",
)


def _looks_like_testimonial_question(question: str | None) -> bool:
    """Best-effort check: does `question` look like it's asking for testimonials?"""
    if not question:
        return False
    lowered = question.lower()
    return any(keyword in lowered for keyword in _TESTIMONIAL_KEYWORDS)


class GetOutfitterFaqInput(BaseModel):
    """Input for `get_outfitter_faq`."""

    question: str | None = Field(
        default=None,
        description=(
            "The client's question in their own words, e.g. 'is gorilla trekking "
            "difficult?' or 'what do previous clients say'. Optional — omit it (or pass "
            "null) to fetch the full active FAQ list, e.g. when the client asks a broad "
            "'what should I know before booking' question."
        ),
    )


class FaqEntry(BaseModel):
    """One FAQ knowledge-base row."""

    id: str
    question: str
    answer: str


class Testimonial(BaseModel):
    """One anonymized real client testimonial sample."""

    stars: int = Field(description="The client's 1-5 star rating.")
    comment: str = Field(description="The client's free-text comment, verbatim.")


class GetOutfitterFaqOutput(BaseModel):
    """Result of `get_outfitter_faq`."""

    faqs: list[FaqEntry] = Field(
        default_factory=list,
        description="The company's active FAQ rows (all of them, or best-effort filtered "
        "to ones matching `question` — always inspect `question`/`answer` yourself rather "
        "than assuming the list is pre-filtered to a single exact match).",
    )
    testimonials: list[Testimonial] = Field(
        default_factory=list,
        description="Real, recent, high-star client testimonials for this company. Empty "
        "unless `question` looked like it was asking what previous clients say, or no "
        "qualifying testimonials exist yet. Never fabricate additional quotes beyond these.",
    )


def _filter_faqs(faqs: list[dict], question: str | None) -> list[dict]:
    """Best-effort narrow the FAQ list to rows whose question shares words with `question`.

    Falls back to the full list whenever the overlap filter would return
    nothing — a partial/fuzzy match is better than silently hiding all FAQ
    content just because the client's wording didn't line up with a seeded
    question verbatim. The LLM is expected to read the returned list and
    pick/paraphrase the right entry itself; this is purely a bandwidth
    optimization, not the source of truth for "the" answer.
    """
    if not question:
        return faqs
    words = {w for w in question.lower().split() if len(w) > 3}
    if not words:
        return faqs
    matches = [
        f for f in faqs if words & {w for w in f["question"].lower().split() if len(w) > 3}
    ]
    return matches or faqs


async def get_outfitter_faq(
    input: GetOutfitterFaqInput, tool_context: "ToolContext"
) -> GetOutfitterFaqOutput:
    """Answer a client's general question about the outfitter/destinations/logistics.

    Use this whenever a client asks something not specific to their own
    case/itinerary — "is Africa safe", "what should I pack", "why are
    gorilla permits expensive", "what do previous clients say", etc. Returns
    the company's admin-maintained FAQ knowledge base (best-effort narrowed
    to rows related to `question`), so you can answer honestly using this
    outfitter's actual approved answers instead of guessing or inventing
    outfitter-specific facts (pricing, history, policies). If nothing
    relevant comes back, say so plainly rather than making something up.

    For "what do previous clients say" specifically, this also returns a
    handful of real, recent, high-star client testimonials (verbatim
    comments, no names) you can quote alongside the seeded generic answer —
    never invent a testimonial that isn't in `testimonials`.

    Args:
        input: The client's question, or omitted for the full FAQ list.
        tool_context: ADK tool context; `case_id` is read from session state.

    Returns:
        `GetOutfitterFaqOutput` with the relevant FAQ entries and, when
        applicable, a sample of real client testimonials.
    """
    case_id = case_id_from_context(tool_context)
    status = await internal_request("GET", f"/internal/cases/{case_id}/status")
    company_id = status.get("company_id")

    faq_body = await internal_request(
        "GET", f"/internal/companies/{company_id}/faq"
    )
    faqs = _filter_faqs(faq_body.get("faqs", []), input.question)

    testimonials: list[dict] = []
    if _looks_like_testimonial_question(input.question):
        testimonial_body = await internal_request(
            "GET", f"/internal/companies/{company_id}/testimonials"
        )
        testimonials = testimonial_body.get("testimonials", [])

    return GetOutfitterFaqOutput(
        faqs=[FaqEntry(id=f["id"], question=f["question"], answer=f["answer"]) for f in faqs],
        testimonials=[
            Testimonial(stars=t["stars"], comment=t["comment"]) for t in testimonials
        ],
    )


__all__ = [
    "FaqEntry",
    "GetOutfitterFaqInput",
    "GetOutfitterFaqOutput",
    "Testimonial",
    "get_outfitter_faq",
]
