# Copyright 2026 Safari Client Onboarding / KHotels Concierge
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
"""Apify Server Actors (Standby Mode) & MCP client for Hotel & Safari Concierge.

Strictly an optional online enhancement:
- Warm Standby HTTP calls (`*.apify.actor`) with 6s bounded timeout
- Thread-safe TTL cache (6h web-fetch/search, 24h public venue reviews)
- Monthly call budget (`APIFY_MONTHLY_CALL_CAP`)
- Graceful `None` / empty fallback whenever `APIFY_TOKEN` is unset, offline,
  timed out, or over monthly cap so core offline/local UX is never disrupted.
"""

from __future__ import annotations

import hashlib
import logging
import os
import threading
import time
from typing import Any

import httpx

from app.settings import get_settings

logger = logging.getLogger(__name__)

ACTOR_STANDBY_URLS: dict[str, str] = {
    "web_fetch": "https://apify--web-fetch.apify.actor",
    "rag_web_browser": "https://apify--rag-web-browser.apify.actor",
    "web_search": "https://apify--web-search.apify.actor",
    "google_maps_reviews": "https://compass--google-maps-reviews-scraper.apify.actor",
    "tripadvisor_reviews": "https://maxcopell--tripadvisor-reviews.apify.actor",
    "google_lens": "https://johnvc--google-lens-api.apify.actor",
}
APIFY_MCP_URL = "https://mcp.apify.com/?tools=apify/rag-web-browser,apify/web-fetch"
STANDBY_TIMEOUT_SECONDS = 6.0
TTL_WEB_SECONDS = 6 * 3600.0
TTL_REVIEWS_SECONDS = 24 * 3600.0

_LOCK = threading.Lock()
_cache: dict[str, tuple[float, Any]] = {}
_budget_state: dict[str, Any] = {"month": "", "calls": 0}


def _current_month_key() -> str:
    return time.strftime("%Y-%m", time.gmtime())


def clear_apify_state() -> None:
    """Reset TTL cache and monthly call counter (for unit tests)."""
    with _LOCK:
        _cache.clear()
        _budget_state["month"] = _current_month_key()
        _budget_state["calls"] = 0


def resolve_apify_token(*, allow_in_test: bool = False) -> str | None:
    is_test = os.getenv("ENVIRONMENT") == "test" or bool(os.getenv("PYTEST_CURRENT_TEST"))
    if is_test and not allow_in_test:
        return None
    settings_tok = (get_settings().APIFY_TOKEN or "").strip()
    if settings_tok:
        return settings_tok
    env_tok = (os.getenv("APIFY_TOKEN") or "").strip()
    return env_tok or None


def _get_monthly_cap() -> int:
    try:
        cap = int(get_settings().APIFY_MONTHLY_CALL_CAP or 500)
        return max(1, cap)
    except Exception:
        return 500


def _cache_get(cache_key: str) -> Any | None:
    now = time.time()
    with _LOCK:
        entry = _cache.get(cache_key)
        if not entry:
            return None
        expires_at, payload = entry
        if expires_at <= now:
            _cache.pop(cache_key, None)
            return None
        return payload


def _cache_set(cache_key: str, payload: Any, ttl_seconds: float) -> None:
    with _LOCK:
        _cache[cache_key] = (time.time() + ttl_seconds, payload)


def _reserve_call_budget() -> bool:
    cap = _get_monthly_cap()
    month = _current_month_key()
    with _LOCK:
        if _budget_state["month"] != month:
            _budget_state["month"] = month
            _budget_state["calls"] = 0
        if int(_budget_state["calls"]) >= cap:
            return False
        _budget_state["calls"] = int(_budget_state["calls"]) + 1
        return True


def _make_cache_key(actor_key: str, body: dict[str, Any]) -> str:
    raw = f"{actor_key}:{sorted(body.items())}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


async def _call_standby_actor(
    actor_key: str,
    *,
    method: str = "POST",
    payload: dict[str, Any] | None = None,
    ttl_seconds: float = TTL_WEB_SECONDS,
    token_override: str | None = None,
    allow_in_test: bool = False,
) -> dict[str, Any] | list[Any] | None:
    req_body = dict(payload or {})
    cache_key = _make_cache_key(actor_key, req_body)
    cached = _cache_get(cache_key)
    if cached is not None:
        return cached

    token = (token_override or "").strip() or resolve_apify_token(allow_in_test=allow_in_test)
    if not token:
        return None
    if not _reserve_call_budget():
        logger.warning("Apify monthly call cap (%d) reached; skipping actor %s", _get_monthly_cap(), actor_key)
        return None

    url = ACTOR_STANDBY_URLS.get(actor_key)
    if not url:
        return None

    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
    }
    try:
        async with httpx.AsyncClient(timeout=STANDBY_TIMEOUT_SECONDS) as client:
            if method.upper() == "GET":
                resp = await client.get(url, params=req_body, headers=headers)
            else:
                resp = await client.post(url, json=req_body, headers=headers)
        if resp.status_code < 200 or resp.status_code >= 300:
            logger.warning("Apify actor %s returned HTTP %s", actor_key, resp.status_code)
            return None
        data = resp.json()
        _cache_set(cache_key, data, ttl_seconds)
        return data
    except (httpx.HTTPError, ValueError, TimeoutError, OSError) as exc:
        logger.warning("Apify actor %s failed safely (%s)", actor_key, exc)
        return None


async def fetch_web_markdown(
    url: str,
    *,
    token_override: str | None = None,
    allow_in_test: bool = False,
) -> dict[str, Any] | None:
    """Fetch any JS-rendered public web page as clean Markdown via `apify/web-fetch`."""
    res = await _call_standby_actor(
        "web_fetch",
        payload={"url": url, "format": "markdown"},
        ttl_seconds=TTL_WEB_SECONDS,
        token_override=token_override,
        allow_in_test=allow_in_test,
    )
    if isinstance(res, dict):
        return {
            "url": url,
            "title": res.get("title") or url,
            "markdown": res.get("markdown") or res.get("text") or "",
            "source": "apify/web-fetch",
        }
    return None


async def rag_web_search(
    query: str,
    *,
    max_results: int = 3,
    token_override: str | None = None,
    allow_in_test: bool = False,
) -> list[dict[str, Any]]:
    """Run real-time search + clean Markdown extraction via `apify/rag-web-browser`."""
    res = await _call_standby_actor(
        "rag_web_browser",
        payload={"query": query, "maxResults": max(1, min(5, int(max_results)))},
        ttl_seconds=TTL_WEB_SECONDS,
        token_override=token_override,
        allow_in_test=allow_in_test,
    )
    if isinstance(res, list):
        return res
    if isinstance(res, dict) and isinstance(res.get("results"), list):
        return res["results"]
    return []


async def fetch_venue_reviews(
    place_url: str,
    *,
    source: str = "google_maps",
    max_reviews: int = 10,
    token_override: str | None = None,
    allow_in_test: bool = False,
) -> list[dict[str, Any]]:
    """Fetch public venue reviews via `compass/Google-Maps-Reviews-Scraper` or `maxcopell/tripadvisor-reviews`."""
    actor_key = "tripadvisor_reviews" if source == "tripadvisor" else "google_maps_reviews"
    payload = (
        {"startUrls": [{"url": place_url}], "maxItems": max_reviews}
        if source == "tripadvisor"
        else {"startUrls": [{"url": place_url}], "maxReviews": max_reviews}
    )
    res = await _call_standby_actor(
        actor_key,
        payload=payload,
        ttl_seconds=TTL_REVIEWS_SECONDS,
        token_override=token_override,
        allow_in_test=allow_in_test,
    )
    if isinstance(res, list):
        return res[:max_reviews]
    if isinstance(res, dict):
        items = res.get("items") or res.get("reviews") or []
        if isinstance(items, list):
            return items[:max_reviews]
    return []


async def identify_visual_url(
    image_url: str,
    *,
    token_override: str | None = None,
    allow_in_test: bool = False,
) -> dict[str, Any] | None:
    """Identify a wildlife/landmark photo URL via `johnvc/google-lens-api`."""
    res = await _call_standby_actor(
        "google_lens",
        payload={"imageUrl": image_url},
        ttl_seconds=TTL_WEB_SECONDS,
        token_override=token_override,
        allow_in_test=allow_in_test,
    )
    if isinstance(res, dict):
        return res
    return None


def get_apify_mcp_toolset():
    """Return bounded Apify Streamable HTTP `McpToolset` when `APIFY_TOKEN` is set, else `None`."""
    token = resolve_apify_token()
    if not token:
        return None
    try:
        from google.adk.tools.mcp_tool.mcp_session_manager import StreamableHTTPConnectionParams
        from google.adk.tools.mcp_tool.mcp_toolset import McpToolset

        return McpToolset(
            connection_params=StreamableHTTPConnectionParams(
                url=APIFY_MCP_URL,
                headers={
                    "Authorization": f"Bearer {token}",
                    "Content-Type": "application/json",
                    "Accept": "application/json, text/event-stream",
                },
                timeout=STANDBY_TIMEOUT_SECONDS,
                sse_read_timeout=15.0,
            ),
            tool_list_cache_ttl_seconds=300.0,
            errlog=None,
        )
    except Exception as exc:  # noqa: BLE001 - optional enhancement must never block startup
        logger.warning("Apify MCP toolset unavailable (%s); continuing without it", exc)
        return None


def get_apify_status() -> dict[str, Any]:
    """Return runtime configuration, monthly quota usage, and cache statistics."""
    token = resolve_apify_token()
    month = _current_month_key()
    with _LOCK:
        if _budget_state["month"] != month:
            calls_used = 0
        else:
            calls_used = int(_budget_state["calls"])
        cache_count = len(_cache)

    return {
        "configured": bool(token),
        "monthly_calls_used": calls_used,
        "monthly_call_cap": _get_monthly_cap(),
        "cache_entries": cache_count,
        "enabled_actors": [
            "apify/rag-web-browser",
            "apify/web-fetch",
            "apify/web-search",
            "compass/Google-Maps-Reviews-Scraper",
            "maxcopell/tripadvisor-reviews",
            "johnvc/google-lens-api",
        ],
    }
