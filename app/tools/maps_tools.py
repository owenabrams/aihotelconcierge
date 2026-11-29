# Copyright 2026 Safari Client Onboarding
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
"""Bounded, agent-only Google Maps Grounding Lite MCP integration.

This module deliberately exposes only the three reviewed, informational tools.
Grounded data is chat evidence, never a client-map command, POI, offline-map,
or memoir payload.  Credentials are supplied per MCP session so an admin key
rotation takes effect on the next grounded call without rebuilding agents.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any

from google.adk.tools.mcp_tool.mcp_session_manager import StreamableHTTPConnectionParams
from google.adk.tools.mcp_tool.mcp_toolset import McpToolset

from app.settings import get_settings

logger = logging.getLogger(__name__)

MAPS_MCP_URL = "https://mapstools.googleapis.com/mcp"
ALLOWED_MAPS_TOOLS = ("search_places", "lookup_weather", "compute_routes")
# A single answer never needs more than weather, a place lookup, and a route.
MAPS_CALL_BUDGET_PER_TURN = 3
MAPS_CONNECT_TIMEOUT_SECONDS = 6.0
MAPS_READ_TIMEOUT_SECONDS = 15.0


async def _runtime_maps_headers(readonly_context: Any) -> dict[str, str]:
    """Resolve the current key for this request without ever returning it to a model.

    The database read is intentionally best-effort: deployment configuration is
    a safe fallback during startup or a transient database failure.  A fresh
    MCP session is keyed by headers, so changing the stored key rotates future
    calls without restarting the agent graph.
    """
    key = get_settings().GOOGLE_MAPS_API_KEY
    company_id = getattr(readonly_context, "state", {}).get("company_id")
    # The legacy single-tenant runtime row remains a useful override when
    # older sessions lack a company id; new chat state always carries one.
    company_id = company_id or get_settings().DEFAULT_COMPANY_ID
    if company_id:
        try:
            from app.admin_repo import AdminRepository
            from app.db import ephemeral_session_scope

            async with ephemeral_session_scope() as session:
                row = await AdminRepository(session).get_runtime_settings(company_id)
                key = row.google_maps_api_key or key
        except Exception:  # noqa: BLE001 - unavailable grounding must not break chat
            logger.warning("Could not refresh Maps Grounding credential; using deployment fallback")
    return {"X-Goog-Api-Key": key} if key else {}


def get_maps_toolset() -> McpToolset:
    """Return a tightly allow-listed MCP toolset with bounded network waits.

    Construction has no database or network dependency.  If no credential is
    available at execution time, the MCP call fails safely and the specialist
    must use its catalogue-only fallback.
    """
    # Do not resolve a key during construction.  Agent modules are imported
    # once, whereas the admin credential may be added or rotated later; the
    # per-session header provider above resolves it at call time instead.
    return McpToolset(
        connection_params=StreamableHTTPConnectionParams(
            url=MAPS_MCP_URL,
            headers={
                "Content-Type": "application/json",
                "Accept": "application/json, text/event-stream",
            },
            timeout=MAPS_CONNECT_TIMEOUT_SECONDS,
            sse_read_timeout=MAPS_READ_TIMEOUT_SECONDS,
        ),
        header_provider=_runtime_maps_headers,
        tool_filter=list(ALLOWED_MAPS_TOOLS),
        # Keep discovery stable and avoid repeatedly listing a remote toolset.
        tool_list_cache_ttl_seconds=300.0,
        errlog=None,
    )


def maps_tool_budget_callback(
    tool: Any,
    args: dict[str, Any] | None = None,
    tool_context: Any | None = None,
    **kwargs: Any,
) -> dict[str, str] | None:
    """Allow at most three Maps calls in one agent turn.

    Returning a result from ADK's before-tool callback skips execution.  The
    counter is invocation-local metadata, not durable case state.
    """
    del args  # The budget is tool-count based; arguments may contain private location data.
    if getattr(tool, "name", None) not in ALLOWED_MAPS_TOOLS:
        return None
    context = tool_context or kwargs.get("context")
    if context is None:
        logger.warning("Maps tool callback received no tool context; skipping grounding call")
        return {
            "error": (
                "Maps grounding is temporarily unavailable; "
                "answer from the approved catalogue."
            )
        }
    metadata = context.custom_metadata
    count = int(metadata.get("maps_grounding_call_count", 0))
    if count >= MAPS_CALL_BUDGET_PER_TURN:
        return {"error": "Maps grounding call budget reached; answer from the approved catalogue."}
    metadata["maps_grounding_call_count"] = count + 1
    return None


def extract_maps_attributions(value: Any) -> list[dict[str, str]]:
    """Extract Google MCP attribution title/link pairs without trusting markup.

    MCP responses have used both ``attribution`` and ``attributions`` shapes;
    tolerate either and recursively inspect nested result objects.  Only exact
    non-empty titles and absolute HTTP(S) links become client-visible sources.
    """
    found: list[dict[str, str]] = []

    def visit(item: Any) -> None:
        if isinstance(item, Mapping):
            for key in ("attribution", "attributions"):
                attribution = item.get(key)
                candidates = attribution if isinstance(attribution, list) else [attribution]
                for candidate in candidates:
                    if not isinstance(candidate, Mapping):
                        continue
                    title = candidate.get("title") or candidate.get("name")
                    link = candidate.get("link") or candidate.get("url")
                    if (
                        isinstance(title, str)
                        and isinstance(link, str)
                        and link.startswith(("https://", "http://"))
                    ):
                        source = {"title": title, "link": link}
                        if source not in found:
                            found.append(source)
            for nested in item.values():
                visit(nested)
        elif isinstance(item, list):
            for nested in item:
                visit(nested)

    visit(value)
    return found


__all__ = [
    "ALLOWED_MAPS_TOOLS",
    "MAPS_CALL_BUDGET_PER_TURN",
    "MAPS_MCP_URL",
    "extract_maps_attributions",
    "get_maps_toolset",
    "maps_tool_budget_callback",
]
