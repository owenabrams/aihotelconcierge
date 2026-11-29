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
"""add_to_wishlist — records an experience/animal/place the client wants kept in
mind (Feature 4).

POSTs to the FastAPI app's `/internal/cases/{id}/wishlist` route, which appends
the item to `case.wishlist` (de-duplicated, insertion order preserved) and
records a `wishlist_add` audit event. `case_payload` surfaces the list so the
client portal renders it as a collapsible wish-list panel from the
authoritative case update, and the chat context carries it every turn (see
`ChatContext.wishlist` / `format_chat_context`) so the agent keeps it in mind
during `match_packages` scoring.
"""

from __future__ import annotations

from google.adk.tools import ToolContext
from pydantic import BaseModel, Field

from app.tools._internal_client import case_id_from_context, internal_request


class AddToWishlistInput(BaseModel):
    """Input for `add_to_wishlist`."""

    item: str = Field(
        description=(
            "A short, specific experience, animal, or place the client wants kept on their "
            "safari wish list, e.g. 'hot air balloon over the Serengeti', 'mountain gorilla "
            "trek', or 'sundowner by the river'. Use the client's own phrasing where possible."
        )
    )
    case_id: str | None = Field(
        default=None,
        description="Case id to add the wish for; defaults to the session's case.",
    )


class AddToWishlistOutput(BaseModel):
    """Result of `add_to_wishlist`."""

    wishlist: list[str] = Field(description="The full, up-to-date wish list after the add.")


async def add_to_wishlist(
    input: AddToWishlistInput, tool_context: "ToolContext"
) -> AddToWishlistOutput:
    """Add an item to the client's safari wish list.

    Call this whenever the client expresses a clear interest in a specific
    experience, animal, or place they'd like on their trip — e.g. "I've always
    dreamed of a hot air balloon ride" or "gorillas are a must". The wish list
    persists on the case, shows up as a panel in the client's chat, and is
    carried in the chat context every turn so it shapes your `match_packages`
    scoring and proposal choices. Keep items short and specific; do not add
    vague moods or duplicate what's already on the list.

    Args:
        input: The wish-list item (and optional explicit case id).
        tool_context: ADK tool context; `case_id` defaults to session state.

    Returns:
        `AddToWishlistOutput` with the full wish list after the add, so you can
        confirm to the client what's now on their list.
    """
    case_id = input.case_id or case_id_from_context(tool_context)
    body = await internal_request(
        "POST", f"/internal/cases/{case_id}/wishlist", json={"item": input.item}
    )
    return AddToWishlistOutput(wishlist=body.get("wishlist", []))


__all__ = ["AddToWishlistInput", "AddToWishlistOutput", "add_to_wishlist"]
