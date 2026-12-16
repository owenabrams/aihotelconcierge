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
"""Chat-turn seam between `POST /api/cases/{id}/chat` and the ADK runner.

Two implementations, selected by `settings.AGENT_ENGINE_RESOURCE` (the hybrid
switch from plan §2.9):

    - LOCAL (`AGENT_ENGINE_RESOURCE` unset): an in-process ADK `Runner` over
      `app.safari_coordinator.agent.app`, backed by a `DatabaseSessionService`
      (sqlite locally, `DATABASE_URL` in prod). A session is created and its
      id persisted onto `SafariCase.session_id` the first time a case chats;
      later turns reuse it.
    - REMOTE (`AGENT_ENGINE_RESOURCE` set): proxies to the deployed Vertex AI
      Agent Engine's `stream_query`. The `vertexai`/ADK imports are lazy —
      missing library or credentials surface as `ChatNotAvailableError`
      rather than an import-time crash.

Both paths seed the same `state_delta` each turn
(`case_id`, `current_step`, `escalation_blocked`, `pending_signals`) from the
authoritative `SafariCase`, and both are wrapped by `run_chat_turn` so a
model/runtime error never escapes as an unhandled exception: it becomes an
`{"type": "error", ...}` frame, and the terminal `{"type": "case_update"}`
frame is *always* yielded last, exactly once — even on error — per the
honest-UI SSE contract below.

Honest-UI SSE contract (per plan §2.9, unchanged from the Task 6 stub this
file replaces):

    Each Server-Sent Event `data:` line is a JSON object. Zero or more
    intermediate frames describe agent activity:

        {"type": "agent_event", "text": "..."}            # a text delta
        {"type": "agent_event", "tool_call": "capture_lead"}  # tool call (name only)
        {"type": "error", "message": "..."}                # a model/runtime failure this turn

    The terminal frame — always sent last, exactly once, even on error — is:

        {"type": "case_update", "case": <authoritative case payload>}

    where `<authoritative case payload>` is exactly what
    `LiveSafariManager.case_payload()` returns (the caller — the FastAPI
    route — is responsible for redacting it via `redact_for_client` for
    client callers). Frontends must render `case.current_step` (and
    everything else) only from this terminal frame / the `GET
    /api/cases/{id}` endpoint — never from intermediate agent text — so a
    killed connection or a stalled agent turn can never make the UI show a
    state the server has not actually persisted.

Server-side escalation enforcement (plan §2.14) is NOT implemented here: the
FastAPI chat route consults `app.live_safari.is_thread_blocked(case)` and, if
blocked, short-circuits with a hold `agent_event` frame + `case_update`
*without ever calling* `run_chat_turn` — the agent runner (local or remote)
is never invoked for a blocked thread.
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator, Callable, Iterator
from dataclasses import dataclass
from functools import lru_cache
from typing import TYPE_CHECKING, Any, TypeVar

from pydantic import BaseModel, Field, field_validator

from app.live_safari import LiveSafariManager, is_thread_blocked, pending_signals_for_case
from app.map_commands import validate_map_command
from app.settings import Settings, get_settings
from app.state_schema import SafariCase, SafariJourneyStep
from app.tools.maps_tools import ALLOWED_MAPS_TOOLS, extract_maps_attributions

if TYPE_CHECKING:  # pragma: no cover - typing only, avoids a hard import at module load
    from google.adk.runners import Runner
    from google.adk.sessions import BaseSessionService

    from app.db import CaseRepository

logger = logging.getLogger("safari.chat")

_APP_NAME = "app"  # matches `App(root_agent=root_agent, name="app")` in safari_coordinator/agent.py

_T = TypeVar("_T")


class ChatNotAvailableError(Exception):
    """Raised when a chat turn cannot be served: missing lib, credentials, or config.

    `run_chat_turn` catches this itself (it is never allowed to escape to the
    caller) and turns it into an `{"type": "error", ...}` frame followed by
    the terminal `case_update` — see the module docstring's SSE contract.
    """


# ---------------------------------------------------------------------------
# Chat context injection (plan §5, Task 4)
# ---------------------------------------------------------------------------

VALID_CONTEXT_VIEWS = frozenset(
    {"journey", "proposal", "payment", "pre_departure", "in_trip", "confirmed", "post_trip"}
)

_CONTEXT_PREAMBLE_MAX_LEN = 200
# The wish-list segment (Feature 4) is appended after the capped portal-context
# preamble as its own separately-capped line, so the original 200-char preamble
# cap (and its unit tests) are unchanged when no wish list is present.
_WISHLIST_SEGMENT_MAX_LEN = 280
_WISHLIST_ITEM_MAX_LEN = 60


class ChatContext(BaseModel):
    """Sanitized, structured hint about what the client is looking at (plan §5).

    NO free text and NO DOM scraping: the frontend sends only these structured
    fields. `view` is validated against a closed whitelist (`VALID_CONTEXT_VIEWS`)
    — anything else is dropped to `None` rather than rejected, since an
    unrecognized-but-harmless value (e.g. a future view name from a newer
    frontend build) should not break the chat turn. `proposal_version`, if
    present, must be a positive int; pydantic rejects (nulls) anything else.
    `wishlist` carries the client's persisted wish list (Feature 4) so the agent
    keeps it in mind every turn — each item is server-originated (the
    `add_to_wishlist` tool wrote it) and is re-sanitized/capped in
    `format_chat_context`. The authoritative `current_step` is NEVER taken from
    this model — `format_chat_context` always injects it server-side from the
    loaded `SafariCase`.
    """

    view: str | None = None
    proposal_version: int | None = Field(default=None, gt=0)
    wishlist: list[str] | None = None

    @field_validator("view")
    @classmethod
    def _drop_unknown_view(cls, value: str | None) -> str | None:
        if value not in VALID_CONTEXT_VIEWS:
            return None
        return value


def format_chat_context(context: ChatContext | None, case: SafariCase) -> str:
    """Build the sanitized one-line preamble prepended to a client chat message (plan §5).

    Returns `""` when `context` is absent or carries no usable parts (empty
    preamble → the chat route leaves `body.message` byte-identical). The
    server step (`case.current_step`) is ALWAYS included when the preamble
    is non-empty — it is the authoritative source, never trusted from the
    client. `view`/`proposal_version` are each omitted individually when not
    present. The result is hard-capped at `_CONTEXT_PREAMBLE_MAX_LEN`
    characters as a defense-in-depth belt (the whitelist + int-only
    `proposal_version` already bound the content tightly).

    When `context.wishlist` is non-empty (Feature 4), a separately-capped
    `[Client wishlist — ...]` line is appended after the preamble so the agent
    keeps the client's wishes in mind every turn. That segment is its own
    capped line, so the preamble cap (and its tests) are unchanged when no
    wish list is present.
    """
    if context is None:
        return ""

    parts: list[str] = []
    if context.view is not None:
        parts.append(f"view: {context.view}")
    if context.proposal_version is not None:
        parts.append(f"viewing proposal v{context.proposal_version}")

    wishlist = [w for w in (context.wishlist or []) if w and w.strip()]
    if not parts and not wishlist:
        return ""

    out = ""
    if parts:
        parts.append(f"server step: {case.current_step.value}")
        preamble = f"[Portal context — {'; '.join(parts)}]"
        out = preamble[:_CONTEXT_PREAMBLE_MAX_LEN]

    if wishlist:
        items = [w.strip()[:_WISHLIST_ITEM_MAX_LEN] for w in wishlist]
        segment = f"[Client wishlist — {'; '.join(items)}]"
        segment = segment[:_WISHLIST_SEGMENT_MAX_LEN]
        out = f"{out}\n{segment}" if out else segment

    return out


# ---------------------------------------------------------------------------
# Local (in-process) runner + session service
# ---------------------------------------------------------------------------


@dataclass
class _LocalRuntime:
    """The shared in-process ADK `Runner` + `BaseSessionService` singleton.

    Built lazily (first chat turn or wake-up call) so importing this module
    never requires ADK credentials. Exposed as a dataclass rather than two
    module-level singletons so tests can monkeypatch `_get_local_runtime` as
    a single seam and inject a fake runner/session service without touching
    real ADK types at all.
    """

    runner: "Runner"
    session_service: "BaseSessionService"


_local_runtime: _LocalRuntime | None = None


def _session_db_url(settings: Settings) -> tuple[str, dict]:
    """Return the `(url, connect_args)` for `DatabaseSessionService`.

    Per plan §2.9: a dedicated local sqlite file (`sessions.db`, matching the
    new-hire-onboarding sample) when `DATABASE_URL` is sqlite (local dev);
    otherwise the same Postgres `DATABASE_URL` used for case storage (prod) —
    run through the same `app.db._normalize_database_url` rewrite the case
    store uses, since a managed-Postgres-provider URL (Neon/Supabase/RDS/
    Cloud SQL Auth Proxy) commonly carries a bare `postgresql://` scheme plus
    libpq-style `sslmode`/`channel_binding` query params that `asyncpg` (the
    driver `DatabaseSessionService` ends up using here, same as the case
    store) cannot parse as connect kwargs. Without this, ADK's local runner
    fails every chat turn in prod with
    `InvalidRequestError: Database related module not found for URL '...'`
    (mis-reported by SQLAlchemy because the bare `postgresql://` scheme with
    no driver alias picks its default driver, which can't parse the
    provider's query string either) even though the exact same
    `settings.DATABASE_URL` works fine for case storage via `app.db.get_engine`.
    """
    if settings.DATABASE_URL.startswith("sqlite"):
        return "sqlite+aiosqlite:///sessions.db", {}

    from app.db import _normalize_database_url  # noqa: PLC0415 - avoid import cycle at module load

    return _normalize_database_url(settings.DATABASE_URL)


def _get_local_runtime() -> _LocalRuntime:
    """Return (lazily building) the process-wide `_LocalRuntime` singleton.

    Raises:
        ChatNotAvailableError: if `google-adk`'s runner/session modules or
            the coordinator agent cannot be imported.
    """
    global _local_runtime
    if _local_runtime is None:
        try:
            from google.adk.runners import Runner
            from google.adk.sessions.database_session_service import (
                DatabaseSessionService,
            )
        except ImportError as exc:  # pragma: no cover - google-adk is a hard dependency here
            raise ChatNotAvailableError(
                f"local chat runner unavailable: google-adk is not installed ({exc})"
            ) from exc

        try:
            from app.safari_coordinator.agent import app as adk_app  # noqa: PLC0415
        except Exception as exc:  # noqa: BLE001 - any agent import failure blocks local chat
            raise ChatNotAvailableError(
                f"local chat runner unavailable: failed to import the coordinator agent ({exc})"
            ) from exc

        settings = get_settings()
        session_db_url, session_connect_args = _session_db_url(settings)
        connect_args = dict(session_connect_args or {})
        if session_db_url.startswith("postgresql") and connect_args.get("ssl") is True:
            try:
                import certifi
                import ssl

                connect_args["ssl"] = ssl.create_default_context(cafile=certifi.where())
            except Exception:
                pass
        session_service = DatabaseSessionService(
            db_url=session_db_url,
            connect_args=connect_args,
        )
        _local_runtime = _LocalRuntime(
            runner=Runner(app=adk_app, session_service=session_service),
            session_service=session_service,
        )
    return _local_runtime


def build_runner_factory() -> Callable[[], "Runner"]:
    """Return a zero-arg callable suitable for `SafariResumeHandler(runner_factory=...)`.

    In local mode (`AGENT_ENGINE_RESOURCE` unset), returns the same shared
    `Runner`/session-service singleton used to serve chat turns, so a
    webhook-driven wake-up turn (plan §2.3) lands in the same session a
    client chat turn would. In remote mode, the returned callable always
    raises `ChatNotAvailableError` — `SafariResumeHandler._wake_agent` wraps
    every runner call in a broad `except Exception`, so this degrades to a
    logged no-op rather than rolling back the state transition, per Task 8's
    "best-effort; no-op when remote/unset" requirement.
    """

    def factory() -> "Runner":
        settings = get_settings()
        if settings.AGENT_ENGINE_RESOURCE:
            raise ChatNotAvailableError(
                "wake-up turns are not served from this process in remote Agent "
                "Runtime mode (AGENT_ENGINE_RESOURCE is set)"
            )
        return _get_local_runtime().runner

    return factory


async def _agent_engine_enabled_for_case(case: SafariCase) -> bool:
    """Check if Vertex AI Agent Engine is enabled for *case*'s company via the
    runtime settings table. Returns ``True`` only when the admin has toggled
    ``agent_engine_enabled`` on. Falls back to ``True`` (i.e. use whatever the
    env var says) when the runtime settings table is unavailable (e.g. during
    app startup before DB connection).

    This is the runtime override that lets an operator move from scale mode
    ($55–140/month with Agent Engine) to economy mode ($5–25/month in-process)
    from the admin portal without a redeploy.
    """
    try:
        from app.admin_repo import AdminRepository
        from app.db import session_scope

        async with session_scope() as session:
            repo = AdminRepository(session)
            row = await repo.get_runtime_settings(
                case.company_id or get_settings().DEFAULT_COMPANY_ID
            )
            return row.agent_engine_enabled
    except Exception:
        # DB not available (startup, migration, etc.) — don't block chat
        # turns; let the env-var path decide.
        return True


def _state_delta_for_case(
    case: SafariCase, *, extra_state: dict[str, Any] | None = None
) -> dict[str, Any]:
    """The per-turn `state_delta` seeded from the authoritative `SafariCase` (plan §2.9)."""
    from app.tools.package_matcher import get_package, get_packages  # noqa: PLC0415

    client_profile = {
        "name": case.client.name,
        "email": case.client.email,
        "country": case.client.country,
        "phone": case.client.phone,
    }
    trip_preferences = (
        case.preferences.model_dump(mode="json", exclude_none=True)
        if case.preferences is not None
        else {}
    )
    latest_proposal_summary: dict[str, Any] | None = None
    if case.proposals:
        latest_p = case.proposals[-1]
        pkg = get_package(latest_p.package_id)
        pkg_name = (
            (latest_p.booking_snapshot.package_name if latest_p.booking_snapshot else None)
            or (pkg.get("name") if isinstance(pkg, dict) else None)
            or latest_p.package_id
        )
        latest_proposal_summary = {
            "version": latest_p.version,
            "package_id": latest_p.package_id,
            "package_name": pkg_name,
            "price_usd": latest_p.price_usd,
            "assigned_specialist": latest_p.assigned_specialist,
        }

    escalations_summary = [
        {
            "status": e.status,
            "reason": e.reason,
            "approved_discount_pct": e.approved_discount_pct,
            "resolution": e.notes,
            "resolved_by": e.resolved_by,
        }
        for e in (case.escalations or [])[-5:]
    ]

    payment_summary: dict[str, Any] | None = None
    if case.payment is not None:
        payment_summary = {
            "amount": round(case.payment.amount / 100.0, 2),
            "currency": case.payment.currency,
            "status": case.payment.status,
        }

    from app.folio import compute_safari_folio  # noqa: PLC0415

    folio_raw = compute_safari_folio(case, deposit_pct=get_settings().DEPOSIT_PCT)
    folio_summary = {
        "status": folio_raw.get("status"),
        "currency": folio_raw.get("currency", "USD"),
        "package_total_usd": round(float(folio_raw.get("package_total_cents", 0)) / 100.0, 2),
        "deposit_expected_usd": round(float(folio_raw.get("deposit_expected_cents", 0)) / 100.0, 2),
        "paid_total_usd": round(float(folio_raw.get("paid_total_cents", 0)) / 100.0, 2),
        "balance_due_usd": round(float(folio_raw.get("balance_due_cents", 0)) / 100.0, 2),
        "balance_due_date": folio_raw.get("balance_due_date"),
        "payment_count": len(folio_raw.get("payments") or []),
        "open_extras_usd": round(float(folio_raw.get("extras_open_cents", 0)) / 100.0, 2),
        "open_extras": [
            {
                "title": ec.get("title"),
                "amount_usd": round(float(ec.get("amount_cents", 0)) / 100.0, 2),
            }
            for ec in (folio_raw.get("extra_charges") or [])
            if ec.get("status") == "open"
        ],
    }

    documents_summary = [
        {
            "doc_type": d.doc_type,
            "title": d.title,
            "filename": d.filename,
            "status": "verified" if d.extracted_summary else "uploaded",
        }
        for d in (case.travel_documents or [])
    ]
    travel_date_str = (
        case.preferences.travel_date.isoformat()
        if case.preferences and case.preferences.travel_date
        else None
    )

    booking_summary: dict[str, Any] | None = None
    itinerary_summary = "Not yet booked"
    if case.booking is not None:
        booked_pkg = get_package(case.booking.package_id)
        pkg_name = (
            case.booking.package_name
            or (booked_pkg.get("name") if isinstance(booked_pkg, dict) else None)
            or case.booking.package_id
        )
        booking_summary = {
            "package_id": case.booking.package_id,
            "package_name": pkg_name,
            "price_usd": case.booking.price_usd,
            "duration_days": case.booking.duration_days,
        }
        day_lines: list[str] = []
        for day in (case.booking.itinerary or [])[:8]:
            d_date = day.date.isoformat() if day.date else "TBD"
            title = day.headline or day.location or "Safari Day"
            lodge_name = day.lodge.name if day.lodge and day.lodge.name else None
            if lodge_name:
                day_lines.append(f"Day {day.day_number} ({d_date}): {title} @ {lodge_name}")
            else:
                day_lines.append(f"Day {day.day_number} ({d_date}): {title}")
        itinerary_summary = (
            f"{pkg_name}: " + "; ".join(day_lines)
            if day_lines
            else f"{pkg_name} ({case.booking.duration_days or 'multi-day'} itinerary booked)"
        )

    checklist_summary = [
        {"key": item.key, "label": item.label, "status": item.status}
        for item in (case.checklist or [])
    ]

    sightings = case.sightings or []
    sightings_summary = {
        "count": len(sightings),
        "location_sharing_enabled": bool(case.location_sharing_enabled),
        "location_sharing_scope": getattr(case, "location_sharing_scope", "guide"),
        "memoir_version": case.memoir_version,
        "memoir_ready": bool(case.memoir_artifact_id),
        "recent_notes": [s.note for s in sightings[-3:] if s.note],
    }

    catalogue_summary = [
        {
            "package_id": p.get("id"),
            "id": p.get("id"),
            "name": p.get("name"),
            "country": p.get("country"),
            "tier": p.get("tier"),
            "duration_days": p.get("duration_days"),
            "price_usd": p.get("price_usd"),
            "best_months": list(p.get("best_months") or []),
            "itinerary_status": p.get("itinerary_status", "published"),
        }
        for p in get_packages()[:12]
        if isinstance(p, dict)
    ]

    delta: dict[str, Any] = {
        "case_id": case.id,
        "company_id": case.company_id or get_settings().DEFAULT_COMPANY_ID,
        "current_step": case.current_step.value,
        "escalation_blocked": is_thread_blocked(case),
        "pending_signals": pending_signals_for_case(case),
        "client_profile": client_profile,
        "trip_preferences": trip_preferences,
        "wishlist": list(case.wishlist or []),
        "latest_matches": [
            dict(m) for m in (case.latest_matches or [])[:5] if isinstance(m, dict)
        ],
        "latest_proposal": latest_proposal_summary,
        "escalations_summary": escalations_summary,
        "payment_summary": payment_summary,
        "folio_summary": folio_summary,
        "documents_summary": documents_summary,
        "travel_date": travel_date_str or "Not scheduled yet",
        "booking_summary": booking_summary,
        "itinerary_summary": itinerary_summary,
        "checklist_summary": checklist_summary,
        "trip_brief_ready": bool(case.trip_brief is not None),
        "sightings_summary": sightings_summary,
        "policy_summary": {"max_discount_pct": 10.0, "deposit_pct": 30.0},
        "catalogue_summary": catalogue_summary,
    }
    if extra_state:
        for key, value in extra_state.items():
            if value is not None:
                delta[key] = value
    return delta


def _frames_from_event(event: Any) -> list[dict[str, Any]]:
    """Extract SSE-frame-shaped dicts from one local ADK `Event`.

    Text deltas become `{"type": "agent_event", "text": ...}`; function
    calls become `{"type": "agent_event", "tool_call": <name>}` — the tool
    name only, never its (possibly secret-bearing) arguments or result.
    """
    frames: list[dict[str, Any]] = []
    content = getattr(event, "content", None)
    parts = getattr(content, "parts", None) if content is not None else None
    for part in parts or []:
        text = getattr(part, "text", None)
        if text:
            frames.append({"type": "agent_event", "text": text})
            continue
        function_call = getattr(part, "function_call", None)
        name = getattr(function_call, "name", None) if function_call is not None else None
        if name:
            frames.append({"type": "agent_event", "tool_call": name})
    return frames


async def _run_local_turn(
    *,
    case: SafariCase,
    repo: "CaseRepository",
    message: str,
    extra_state: dict[str, Any] | None = None,
) -> AsyncIterator[dict[str, Any]]:
    """Run one chat turn via the in-process ADK `Runner`, yielding intermediate frames.

    Creates (and persists onto `case.session_id`) a mirrored ADK session the
    first time a case chats; later turns reuse it. Never yields a terminal
    `case_update` frame itself — that is `run_chat_turn`'s job, so it can be
    emitted uniformly on the error path too.
    """
    runtime = _get_local_runtime()
    session_service = runtime.session_service
    runner = runtime.runner

    session_id = case.session_id
    existing = None
    if session_id:
        existing = await session_service.get_session(
            app_name=_APP_NAME, user_id=case.user_id, session_id=session_id
        )

    if existing is None:
        session = await session_service.create_session(
            app_name=_APP_NAME,
            user_id=case.user_id,
            session_id=session_id,
            state=_state_delta_for_case(case, extra_state=extra_state),
        )
        session_id = session.id
        if session_id != case.session_id:
            case = await repo.save_with_retry(
                case.id,
                lambda cur: cur.model_copy(update={"session_id": session_id}),
            )

    from google.genai import types  # noqa: PLC0415 - lazy, mirrors resume_handler style
    from app.agent_models import sync_loaded_adk_agent_models  # noqa: PLC0415

    try:
        sync_loaded_adk_agent_models()
    except Exception:  # noqa: BLE001 - best-effort sync must never block chat
        logger.debug("sync_loaded_adk_agent_models skipped", exc_info=True)

    new_message = types.Content(role="user", parts=[types.Part.from_text(text=message)])

    async for event in runner.run_async(
        user_id=case.user_id,
        session_id=session_id,
        new_message=new_message,
        state_delta=_state_delta_for_case(case, extra_state=extra_state),
    ):
        for frame in _frames_from_event(event):
            yield frame
        # Grounded source records are evidence for chat only.  They are never
        # passed through MapCommand validation, map/POI payloads, or case state.
        # Only the explicit curated-map function responses below can emit an
        # imperative map frame.
        for part in getattr(getattr(event, "content", None), "parts", None) or []:
            response = getattr(part, "function_response", None)
            response_name = getattr(response, "name", None)
            response_value = getattr(response, "response", None)
            if response_name in ALLOWED_MAPS_TOOLS:
                sources = extract_maps_attributions(response_value)
                if sources:
                    yield {"type": "grounding_sources", "sources": sources}
                continue
            if response_name not in {"show_wildlife_location", "fly_to_poi", "track_tourist_trail"}:
                continue
            command = validate_map_command(response_value)
            if command is not None:
                yield {"type": "map_command", **command.model_dump(mode="json")}


# ---------------------------------------------------------------------------
# Remote (Vertex AI Agent Engine) proxy
# ---------------------------------------------------------------------------


@lru_cache(maxsize=8)
def _get_remote_engine(resource_name: str) -> Any:
    """Return (lazily, cached per resource name) the Agent Engine client for `resource_name`."""
    from vertexai import agent_engines  # noqa: PLC0415 - lazy, optional at runtime

    return agent_engines.get(resource_name)


async def _iter_sync_generator(gen: Iterator[_T]) -> AsyncIterator[_T]:
    """Bridge a blocking sync generator (e.g. `AgentEngine.stream_query`) into an async iterator.

    Each `next()` call runs in the default executor so the blocking HTTP
    streaming call never stalls the event loop. A private sentinel (rather
    than relying on `StopIteration`, which cannot cross a thread boundary
    cleanly) marks exhaustion.
    """
    import asyncio

    loop = asyncio.get_running_loop()
    _stop = object()
    while True:
        item = await loop.run_in_executor(None, next, gen, _stop)
        if item is _stop:
            return
        yield item  # type: ignore[misc]


def _frames_from_remote_event(event: dict[str, Any]) -> list[dict[str, Any]]:
    """Extract SSE-frame-shaped dicts from one Agent Engine `stream_query` event dict.

    Mirrors `_frames_from_event` for the JSON-dict shape Agent Engine yields
    (`vertexai.agent_engines._utils.dump_event_for_json`) instead of a live
    ADK `Event` object.
    """
    frames: list[dict[str, Any]] = []
    content = event.get("content") or {}
    for part in content.get("parts") or []:
        text = part.get("text")
        if text:
            frames.append({"type": "agent_event", "text": text})
            continue
        function_call = part.get("functionCall") or part.get("function_call")
        name = (function_call or {}).get("name")
        if name:
            frames.append({"type": "agent_event", "tool_call": name})
    return frames


async def _run_remote_turn(
    *, case: SafariCase, message: str, settings: Settings
) -> AsyncIterator[dict[str, Any]]:
    """Proxy one chat turn to the deployed Vertex AI Agent Engine's `stream_query`.

    Raises:
        ChatNotAvailableError: if `vertexai`/ADK are not installed, the
            resource cannot be resolved (bad id, missing credentials,
            network error), or the resource does not support `stream_query`.
    """
    try:
        engine = _get_remote_engine(settings.AGENT_ENGINE_RESOURCE or "")
    except ImportError as exc:
        raise ChatNotAvailableError(
            f"remote chat is not available: google-cloud-aiplatform is not installed ({exc})"
        ) from exc
    except Exception as exc:  # noqa: BLE001 - credential/network/lookup failures
        raise ChatNotAvailableError(
            f"remote chat is not available: could not resolve Agent Engine resource "
            f"{settings.AGENT_ENGINE_RESOURCE!r} ({exc})"
        ) from exc

    if not hasattr(engine, "stream_query"):
        raise ChatNotAvailableError(
            f"Agent Engine resource {settings.AGENT_ENGINE_RESOURCE!r} does not "
            "support stream_query"
        )

    try:
        sync_stream = engine.stream_query(
            message=message, user_id=case.user_id, session_id=case.session_id
        )
        async for event in _iter_sync_generator(iter(sync_stream)):
            for frame in _frames_from_remote_event(event):
                yield frame
            content = event.get("content") or {}
            for part in content.get("parts") or []:
                response = part.get("functionResponse") or part.get("function_response") or {}
                response_name = response.get("name")
                response_value = response.get("response")
                if response_name in ALLOWED_MAPS_TOOLS:
                    sources = extract_maps_attributions(response_value)
                    if sources:
                        yield {"type": "grounding_sources", "sources": sources}
                    continue
                if response_name not in {
                    "show_wildlife_location", "fly_to_poi", "track_tourist_trail"
                }:
                    continue
                command = validate_map_command(response_value)
                if command is not None:
                    yield {"type": "map_command", **command.model_dump(mode="json")}
    except ChatNotAvailableError:
        raise
    except Exception as exc:  # noqa: BLE001 - any remote streaming failure
        raise ChatNotAvailableError(
            f"Agent Engine stream_query failed for case {case.id}: {exc}"
        ) from exc


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------


async def run_chat_turn(
    *,
    case: SafariCase,
    repo: "CaseRepository",
    manager: LiveSafariManager,
    message: str,
    precomputed_triage: dict[str, Any] | None = None,
    extra_state: dict[str, Any] | None = None,
) -> AsyncIterator[dict[str, Any]]:
    """Run one chat turn for `case` and yield SSE-frame-shaped dicts.

    Selects the local in-process runner or the remote Agent Engine proxy
    based on `settings.AGENT_ENGINE_RESOURCE` (plan §2.9's hybrid switch).
    Never raises: `ChatNotAvailableError` and any other exception raised
    while streaming are both caught and turned into an
    `{"type": "error", "message": ...}` frame, and the terminal
    `{"type": "case_update", "case": ...}` frame (built from a freshly
    reloaded, authoritative `SafariCase`) is always yielded last, exactly
    once — including on the error path.

    Callers (the FastAPI chat route) must not invoke this for a case with an
    open, thread-blocking escalation — that is enforced by the route itself
    via `app.live_safari.is_thread_blocked`, before this function is ever
    called, so the runner (local or remote) is never invoked for a blocked
    thread.

    Args:
        case: The authoritative `SafariCase` this turn is for (already
            loaded and access-checked by the caller).
        repo: `CaseRepository` used to persist a newly created
            `case.session_id` (local mode only) and to reload the case for
            the terminal frame.
        manager: `LiveSafariManager` used to build the terminal frame's
            `case_payload`.
        message: The client's chat message text.
        precomputed_triage: Optional precomputed Sage2 + Jev triage payload
            supplied by FastAPI / Campfire handlers to avoid duplicate API calls.
        extra_state: Optional session state additions merged into `_state_delta_for_case`.

    Yields:
        Intermediate `agent_event`/`error` frames, then exactly one terminal
        `case_update` frame.
    """
    import asyncio  # noqa: PLC0415

    merged_extra_state: dict[str, Any] = dict(extra_state or {})
    try:
        # Fast (<150ms) Sage2 + Jev perception & decision layer for Zuri / Zaabu
        try:
            if case.current_step == SafariJourneyStep.POST_TRIP:
                from app.services.safari_jev_engine import evaluate_campfire_jev_decision
                from app.tools.campfire_sage_tool import (
                    EvaluateCampfireReflectionInput,
                    evaluate_campfire_reflection,
                )

                pre = precomputed_triage if (precomputed_triage or {}).get("kind") == "campfire" else {}
                c_out = pre.get("campfire")
                c_jev = pre.get("jev")
                if c_out is None and c_jev is None:
                    c_out, c_jev = await asyncio.gather(
                        evaluate_campfire_reflection(
                            EvaluateCampfireReflectionInput(message=message, case_id=case.id)
                        ),
                        evaluate_campfire_jev_decision(message),
                    )
                elif c_out is None:
                    c_out = await evaluate_campfire_reflection(
                        EvaluateCampfireReflectionInput(message=message, case_id=case.id)
                    )
                elif c_jev is None:
                    c_jev = await evaluate_campfire_jev_decision(message)

                c_slots: dict[str, str] = {}
                if c_out and c_out.species_highlighted:
                    c_slots["Species Recalled"] = ", ".join(c_out.species_highlighted[:3])
                if c_out and c_out.favorite_moments:
                    c_slots["Standout Moments"] = ", ".join(c_out.favorite_moments[:2])
                if c_out and c_out.guide_shoutouts:
                    c_slots["Guides Praised"] = ", ".join(c_out.guide_shoutouts[:2])
                if c_out and c_out.sentiment:
                    c_slots["Delight Sentiment"] = f"{c_out.sentiment.title()} ({int(c_out.sentiment_score * 100)}%)"
                if c_out and c_out.memoir_action and c_out.memoir_action != "none":
                    c_slots["Memoir Action"] = c_out.memoir_action.replace("_", " ").title()

                escalate_flag = bool((c_out and c_out.service_issue_flag) or (c_jev and c_jev.escalate_to_ops))
                if not merged_extra_state.get("coprocessor_summary") and (c_out or c_jev):
                    summary_bits = []
                    if c_jev:
                        summary_bits.append(f"jev_intent={c_jev.intent}")
                        summary_bits.append(f"delight={int(c_jev.delight_score * 100)}%")
                    if c_out and c_out.memoir_action and c_out.memoir_action != "none":
                        summary_bits.append(f"memoir_action={c_out.memoir_action}")
                    if escalate_flag:
                        summary_bits.append("escalate_to_ops=True")
                    if c_jev and c_jev.rebook_handoff_ready:
                        summary_bits.append(
                            f"rebook_ready={c_jev.rebook_destination or 'yes'}"
                        )
                    if summary_bits:
                        merged_extra_state["coprocessor_summary"] = ", ".join(summary_bits)

                if c_slots or (c_jev and c_jev.intent != "general_reflection"):
                    yield {
                        "type": "sage2_extraction",
                        "persona": "zaabu",
                        "latency_ms": max(115, int(getattr(c_jev, "latency_ms", 0) or 0)),
                        "slots": c_slots,
                        "requires_approval": escalate_flag,
                        "authority_label": (
                            "Service Issue: Escalate to GM"
                            if escalate_flag
                            else (
                                "Rebook Handoff: Connect with Zuri"
                                if (c_jev and c_jev.rebook_handoff_ready)
                                else "Guest Memoir Keepsake: Instant Sync"
                            )
                        ),
                        "jev_intent": c_jev.intent if c_jev else None,
                        "jev_confidence": round(float(c_jev.confidence), 2) if c_jev else None,
                        "delight_score": round(float(c_jev.delight_score), 2) if c_jev else None,
                        "escalate_to_ops": escalate_flag,
                        "rebook_handoff_ready": bool(c_jev and c_jev.rebook_handoff_ready),
                        "recommended_action": (
                            "escalate_service_issue"
                            if escalate_flag
                            else (
                                "rebook_handoff"
                                if (c_jev and c_jev.rebook_handoff_ready)
                                else (c_out.memoir_action if c_out else "none")
                            )
                        ),
                    }
            else:
                from app.services.safari_jev_engine import evaluate_safari_jev_turn
                from app.services.safari_sage_engine import evaluate_safari_sage_intake

                pre = precomputed_triage if (precomputed_triage or {}).get("kind") == "zuri" else {}
                triage = pre.get("triage")
                jev_decision = pre.get("jev")
                prior_prefs = case.preferences
                sage_context = {
                    "case_id": case.id,
                    "client_name": case.client.name,
                    "current_step": case.current_step.value,
                    "existing_preferences": (
                        prior_prefs.model_dump(exclude_none=True) if prior_prefs else {}
                    ),
                }

                if triage is None and jev_decision is None:
                    triage, jev_decision = await asyncio.gather(
                        evaluate_safari_sage_intake(message, context=sage_context),
                        evaluate_safari_jev_turn(
                            message,
                            current_step=case.current_step.value,
                            party_size=prior_prefs.party_size if prior_prefs else None,
                            budget_usd=prior_prefs.budget_usd if prior_prefs else None,
                            travel_month=prior_prefs.travel_month if prior_prefs else None,
                            has_phone=bool(case.client.phone),
                            has_proposal=bool(case.proposals),
                        ),
                    )
                elif triage is None:
                    triage = await evaluate_safari_sage_intake(message, context=sage_context)
                elif jev_decision is None:
                    jev_decision = await evaluate_safari_jev_turn(
                        message,
                        current_step=case.current_step.value,
                        party_size=(triage.party_size if triage else None)
                        or (prior_prefs.party_size if prior_prefs else None),
                        budget_usd=(triage.budget_usd if triage else None)
                        or (prior_prefs.budget_usd if prior_prefs else None),
                        travel_month=(triage.travel_month if triage else None)
                        or (prior_prefs.travel_month if prior_prefs else None),
                        has_phone=bool(case.client.phone),
                        has_proposal=bool(case.proposals),
                    )

                prior_slots: dict[str, str] = {}
                if prior_prefs:
                    if prior_prefs.party_size:
                        prior_slots["Party Size"] = f"{prior_prefs.party_size} traveler{'s' if prior_prefs.party_size > 1 else ''}"
                    if prior_prefs.travel_month:
                        prior_slots["Target Month"] = prior_prefs.travel_month.upper()
                    if prior_prefs.budget_usd:
                        prior_slots["Est. Budget"] = f"${prior_prefs.budget_usd:,} USD"
                    if prior_prefs.duration_days:
                        prior_slots["Duration"] = f"{prior_prefs.duration_days} Days"
                    if prior_prefs.interests:
                        prior_slots["Interests"] = ", ".join(prior_prefs.interests[:3])
                if case.wishlist:
                    prior_slots["Wishlist Dreams"] = ", ".join(case.wishlist[:2])

                z_slots: dict[str, str] = dict(prior_slots)
                if triage.party_size:
                    z_slots["Party Size"] = f"{triage.party_size} traveler{'s' if triage.party_size > 1 else ''}"
                if triage.travel_month:
                    z_slots["Target Month"] = triage.travel_month.upper()
                if triage.budget_usd:
                    z_slots["Est. Budget"] = f"${triage.budget_usd:,} USD"
                if triage.duration_days:
                    z_slots["Duration"] = f"{triage.duration_days} Days"
                if triage.tier:
                    z_slots["Lodge Tier"] = triage.tier.title()
                if triage.destinations:
                    z_slots["Destinations"] = ", ".join(triage.destinations[:3])
                if triage.interests:
                    merged_interests = list(dict.fromkeys([*(prior_prefs.interests if prior_prefs else []), *triage.interests]))
                    z_slots["Interests"] = ", ".join(merged_interests[:3])
                if triage.wishlist_items:
                    merged_wishes = list(dict.fromkeys([*(case.wishlist or []), *triage.wishlist_items]))
                    z_slots["Wishlist Dreams"] = ", ".join(merged_wishes[:2])

                changed_slots = [k for k, v in z_slots.items() if prior_slots.get(k) != v]
                still_missing = [
                    f for f in triage.missing_fields
                    if not (
                        (f == "party_size" and z_slots.get("Party Size"))
                        or (f == "budget_usd" and z_slots.get("Est. Budget"))
                        or (f == "travel_month" and z_slots.get("Target Month"))
                        or (f == "duration_days" and z_slots.get("Duration"))
                        or (f == "destinations" and z_slots.get("Destinations"))
                    )
                ]

                actionable_jev_intents = {
                    "request_proposal",
                    "negotiate_price_or_changes",
                    "accept_proposal",
                    "payment_request",
                    "escalation_needed",
                }
                jev_intent = jev_decision.intent if jev_decision else "general_question"
                requires_approval = bool(
                    triage.requires_custom_operator_quote
                    or (jev_decision and not jev_decision.auto_reply_safe)
                )

                if not merged_extra_state.get("coprocessor_summary") and (
                    z_slots or jev_intent != "general_question"
                ):
                    summary_bits = [f"intent={jev_intent}"]
                    if jev_decision:
                        summary_bits.append(f"policy={jev_decision.policy_envelope}")
                        summary_bits.append(f"action={jev_decision.sales_queue_action}")
                    if z_slots:
                        summary_bits.append(
                            "slots=" + ", ".join(f"{k}:{v}" for k, v in list(z_slots.items())[:5])
                        )
                    if still_missing:
                        summary_bits.append("missing=" + ",".join(still_missing))
                    merged_extra_state["coprocessor_summary"] = "; ".join(summary_bits)

                if z_slots or jev_intent in actionable_jev_intents:
                    authority_label = (
                        f"Custom Quote Required: {triage.custom_quote_reason}"
                        if triage.requires_custom_operator_quote
                        else (
                            "Specialist Review Required"
                            if (jev_decision and jev_decision.policy_envelope != "within_ai_envelope")
                            else "Direct Outfitter Match: Instant Confirmation"
                        )
                    )
                    yield {
                        "type": "sage2_extraction",
                        "persona": "zuri",
                        "latency_ms": max(
                            int(triage.latency_ms) if triage.latency_ms >= 1.0 else 120,
                            int(getattr(jev_decision, "latency_ms", 0) or 0),
                        ),
                        "slots": z_slots,
                        "changed_slots": changed_slots,
                        "missing_fields": still_missing,
                        "requires_approval": requires_approval,
                        "authority_label": authority_label,
                        "jev_intent": jev_intent,
                        "jev_confidence": (
                            round(float(jev_decision.confidence), 2) if jev_decision else None
                        ),
                        "policy_envelope": (
                            jev_decision.policy_envelope if jev_decision else "within_ai_envelope"
                        ),
                        "sales_queue_action": (
                            jev_decision.sales_queue_action if jev_decision else ""
                        ),
                        "lead_score": jev_decision.lead_score if jev_decision else triage.lead_score,
                        "negotiation_trigger": bool(
                            jev_decision and jev_decision.should_enter_negotiation
                        ),
                        "recommended_action": (
                            jev_decision.sales_queue_action if jev_decision else ""
                        ),
                    }
        except Exception as sage_exc:  # noqa: BLE001
            logger.debug("Fast sage2 extraction skipped/failed: %s", sage_exc)

        settings = get_settings()
        # Runtime settings override: even if AGENT_ENGINE_RESOURCE is set in
        # the environment, the admin can disable Agent Engine at runtime via
        # the admin portal (economy mode). Conversely, if the env var is unset
        # but runtime settings have agent_engine_enabled=true, we stay local
        # (there's no resource name to route to).
        use_remote = bool(settings.AGENT_ENGINE_RESOURCE) and await (
            _agent_engine_enabled_for_case(case)
        )
        if use_remote:
            turn = _run_remote_turn(case=case, message=message, settings=settings)
        else:
            turn = _run_local_turn(
                case=case,
                repo=repo,
                message=message,
                extra_state=merged_extra_state or None,
            )
        async for frame in turn:
            yield frame
    except ChatNotAvailableError as exc:
        logger.warning("chat turn unavailable for case %s: %s", case.id, exc)
        yield {
            "type": "error",
            "message": "The concierge is unavailable right now. Please try again shortly.",
        }
    except Exception:  # noqa: BLE001 - a model/runtime error must not crash the SSE stream
        logger.exception("chat turn failed for case %s", case.id)
        yield {"type": "error", "message": "We couldn’t complete that message. Please try again."}
    finally:
        fresh_case = await repo.get(case.id)
        payload = await manager.case_payload(fresh_case if fresh_case is not None else case)
        yield {"type": "case_update", "case": payload}


_INTERNAL_PREAMBLE_PREFIXES = (
    "[Portal context",
    "[Client wishlist",
    "[Sage2+Jev",
)

_INTERNAL_SYSTEM_WAKEUP_PREFIXES = (
    "Resume safari case:",
    "[System stage update",
    "Escalation resolved:",
)


def _strip_internal_chat_preambles(text: str) -> str:
    """Strip server-prepended portal/wishlist/coprocessor preambles from a stored user turn."""
    lines = text.splitlines()
    idx = 0
    while idx < len(lines):
        stripped = lines[idx].strip()
        if not stripped:
            idx += 1
            continue
        if any(stripped.startswith(prefix) for prefix in _INTERNAL_PREAMBLE_PREFIXES):
            idx += 1
            continue
        break
    return "\n".join(lines[idx:]).strip()


async def load_case_chat_history(case: SafariCase, *, limit: int = 100) -> list[dict[str, Any]]:
    """Return ordered, client-safe user/assistant text turns from the ADK session store.

    Strips server-injected preambles (`[Portal context ...]`, `[Client wishlist ...]`,
    `[Sage2+Jev ...]`), hides internal wake-up prompts (`Resume safari case:`,
    `[System stage update`), and excludes thought/tool-only events.
    """
    if not case.session_id:
        return []
    try:
        runtime = _get_local_runtime()
        session = await runtime.session_service.get_session(
            app_name=_APP_NAME,
            user_id=case.user_id,
            session_id=case.session_id,
        )
    except Exception as exc:  # noqa: BLE001
        logger.debug("Chat history lookup skipped for case %s: %s", case.id, exc)
        return []

    if session is None:
        return []

    events = getattr(session, "events", None) or []
    messages: list[dict[str, Any]] = []
    for index, event in enumerate(events):
        content = getattr(event, "content", None)
        if content is None:
            continue
        parts = getattr(content, "parts", None) or []
        text_chunks: list[str] = []
        for part in parts:
            if getattr(part, "thought", False):
                continue
            part_text = getattr(part, "text", None)
            if isinstance(part_text, str) and part_text:
                text_chunks.append(part_text)
        joined = "".join(text_chunks).strip()
        if not joined:
            continue

        author = str(getattr(event, "author", "") or "")
        role_raw = str(getattr(content, "role", "") or "").lower()
        is_user = role_raw == "user" or author == "user"

        if is_user:
            cleaned = _strip_internal_chat_preambles(joined)
            if not cleaned or any(
                cleaned.startswith(prefix) for prefix in _INTERNAL_SYSTEM_WAKEUP_PREFIXES
            ):
                continue
            role = "user"
            text = cleaned
        else:
            # Skip internal escalation/model wake-up chatter if empty after trimming
            role = "assistant"
            text = joined

        event_id = str(getattr(event, "id", None) or f"hist-{index}")
        ts = getattr(event, "timestamp", None)
        messages.append(
            {
                "id": event_id,
                "role": role,
                "text": text,
                "timestamp": float(ts) if isinstance(ts, (int, float)) else None,
            }
        )

    return messages[-limit:] if limit > 0 else messages


__all__ = [
    "ChatContext",
    "ChatNotAvailableError",
    "VALID_CONTEXT_VIEWS",
    "_state_delta_for_case",
    "build_runner_factory",
    "format_chat_context",
    "load_case_chat_history",
    "run_chat_turn",
]
