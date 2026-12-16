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
"""Shared `Gemini` model builders for the coordinator and every sub-agent.

Each agent module calls one of these at agent-construction (module-import)
time. A fresh `Gemini` instance is returned per call — agents do not share a
model object — but the configuration (model id from settings + standard HTTP
retries) is defined once here.

The admin portal can override ``agent_model_reasoning`` via runtime settings
(``RuntimeSettingsORM.agent_model_reasoning``). Because agents construct their
models eagerly at import time, changing the override requires a process restart
to take effect. Use ``get_effective_reasoning_model_id()`` to read the merged
value at runtime (for display and validation in the admin UI).
"""

from __future__ import annotations

import json
import logging
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.request
from typing import Any

from google.adk.models import Gemini
from google.genai import types

from app.settings import get_settings

logger = logging.getLogger(__name__)

_RETRY_OPTIONS = types.HttpRetryOptions(attempts=3)

# Central model lifecycle policy (Hotel & Safari Concierge)
DEFAULT_FAST_MODEL: str = "gemini-3.8-flash"
DEFAULT_REASONING_MODEL: str = "gemini-3.8-pro"
DEFAULT_DECISION_MODEL: str = "gemini-decision-2"

FAST_FALLBACK_CHAIN: tuple[str, ...] = (
    "gemini-3.8-flash",
    "gemini-3.6-flash",
    "gemini-3.5-flash-lite",
    "gemini-2.5-flash",
)
REASONING_FALLBACK_CHAIN: tuple[str, ...] = (
    "gemini-3.8-pro",
    "gemini-3.8-flash",
    "gemini-3.6-flash",
    "gemini-2.5-pro",
)

RETIRED_MODEL_REPLACEMENTS: dict[str, str] = {
    "gemini-pro": DEFAULT_FAST_MODEL,
    "gemini-pro-vision": DEFAULT_FAST_MODEL,
    "gemini-1.0-pro": DEFAULT_FAST_MODEL,
    "gemini-1.0-pro-001": DEFAULT_FAST_MODEL,
    "gemini-1.0-pro-002": DEFAULT_FAST_MODEL,
    "gemini-1.0-pro-vision-001": DEFAULT_FAST_MODEL,
    "gemini-1.5-pro": DEFAULT_REASONING_MODEL,
    "gemini-1.5-pro-latest": DEFAULT_REASONING_MODEL,
    "gemini-1.5-pro-001": DEFAULT_REASONING_MODEL,
    "gemini-1.5-pro-002": DEFAULT_REASONING_MODEL,
    "gemini-1.5-flash": DEFAULT_FAST_MODEL,
    "gemini-1.5-flash-latest": DEFAULT_FAST_MODEL,
    "gemini-1.5-flash-001": DEFAULT_FAST_MODEL,
    "gemini-1.5-flash-002": DEFAULT_FAST_MODEL,
    "gemini-1.5-flash-8b": DEFAULT_FAST_MODEL,
    "gemini-2.0-flash": DEFAULT_FAST_MODEL,
    "gemini-2.0-flash-001": DEFAULT_FAST_MODEL,
    "gemini-2.0-flash-exp": DEFAULT_FAST_MODEL,
    "gemini-2.0-flash-lite": "gemini-3.5-flash-lite",
    "gemini-2.0-flash-lite-001": "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite": "gemini-3.5-flash-lite",
    "gemini-3.5-flash": DEFAULT_FAST_MODEL,
}

# Models approaching retirement (still honored when explicitly configured until 404).
SUNSET_WARNING_MODELS: dict[str, dict[str, str]] = {
    "gemini-2.5-flash": {
        "sunset_date": "2026-10-16",
        "recommended_replacement": DEFAULT_FAST_MODEL,
    },
    "gemini-2.5-pro": {
        "sunset_date": "2026-10-16",
        "recommended_replacement": DEFAULT_REASONING_MODEL,
    },
}

_REGISTRY_LOCK = threading.Lock()
_runtime_retired: dict[str, dict[str, Any]] = {}
_runtime_promoted: list[str] = []
_runtime_model_overrides: dict[str, str | None] = {}
_discovery_cache: dict[str, Any] = {"models": [], "fetched_at": 0.0}
_DISCOVERY_TTL_SECONDS = 3600.0
_MODELS_LIST_URL = "https://generativelanguage.googleapis.com/v1beta/models"

_SUGGESTION_RE = re.compile(
    r"(?:use|try|migrate\s+to|replaced\s+by|switch\s+to)\s+(?:`?models/)?([a-z0-9._-]+)`?",
    re.IGNORECASE,
)


def _normalize_model_id(model_id: str | None) -> str:
    raw = (model_id or "").strip().strip(".,;:'\"`")
    if raw.startswith("models/"):
        raw = raw[len("models/"):]
    return raw.strip(".,;:'\"`")


def _extract_suggested_replacement(error_text: str) -> str | None:
    if not error_text:
        return None
    for m in _SUGGESTION_RE.finditer(error_text):
        candidate = _normalize_model_id(m.group(1))
        if candidate.startswith("gemini-") and candidate not in RETIRED_MODEL_REPLACEMENTS:
            return candidate
    for m in re.finditer(r"models/(gemini-[a-z0-9._-]+)", error_text, re.IGNORECASE):
        candidate = _normalize_model_id(m.group(1))
        if candidate not in RETIRED_MODEL_REPLACEMENTS:
            return candidate
    return None


def clear_runtime_retirements() -> None:
    """Clear in-memory retired/promoted state and discovery cache (for tests)."""
    with _REGISTRY_LOCK:
        _runtime_retired.clear()
        _runtime_promoted.clear()
        _runtime_model_overrides.clear()
        _discovery_cache["models"] = []
        _discovery_cache["fetched_at"] = 0.0
    sync_loaded_adk_agent_models()


def set_runtime_model_overrides(*, fast: str | None = None, reasoning: str | None = None) -> None:
    """Cache runtime settings overrides for running async event loops."""
    with _REGISTRY_LOCK:
        if fast is not None:
            _runtime_model_overrides["agent_model_fast"] = _normalize_model_id(fast) or None
        if reasoning is not None:
            _runtime_model_overrides["agent_model_reasoning"] = _normalize_model_id(reasoning) or None
    sync_loaded_adk_agent_models()


def is_model_retired(model_id: str | None) -> bool:
    norm = _normalize_model_id(model_id)
    if not norm:
        return False
    if norm in RETIRED_MODEL_REPLACEMENTS:
        return True
    with _REGISTRY_LOCK:
        return norm in _runtime_retired


def mark_model_retired(
    model_id: str,
    reason: str = "",
    suggested_replacement: str | None = None,
) -> str:
    """Record a runtime retirement (e.g. after 404) and return an active replacement."""
    norm = _normalize_model_id(model_id)
    extracted = _normalize_model_id(suggested_replacement) or _extract_suggested_replacement(reason)
    replacement = (
        extracted
        if (extracted and extracted != norm and extracted not in RETIRED_MODEL_REPLACEMENTS)
        else RETIRED_MODEL_REPLACEMENTS.get(norm, DEFAULT_FAST_MODEL)
    )
    with _REGISTRY_LOCK:
        if replacement == norm or replacement in _runtime_retired:
            replacement = next(
                (m for m in FAST_FALLBACK_CHAIN if m != norm and m not in _runtime_retired),
                DEFAULT_FAST_MODEL,
            )
        _runtime_retired[norm] = {
            "retired_at": time.time(),
            "reason": (reason or "")[:300],
            "replacement": replacement,
        }
        if replacement and replacement not in _runtime_retired:
            if replacement in _runtime_promoted:
                _runtime_promoted.remove(replacement)
            _runtime_promoted.insert(0, replacement)
    logger.warning("Marked Hotel/Safari model '%s' retired -> replacement '%s'", norm, replacement)
    sync_loaded_adk_agent_models()
    return replacement


def resolve_model_id(requested: str | None, *, tier: str = "fast") -> str:
    """Resolve a model id, automatically upgrading any hard- or runtime-retired id."""
    default_for_tier = DEFAULT_REASONING_MODEL if tier == "reasoning" else DEFAULT_FAST_MODEL
    candidate = _normalize_model_id(requested)
    if not candidate:
        return default_for_tier
    with _REGISTRY_LOCK:
        if candidate in _runtime_retired:
            repl = _runtime_retired[candidate].get("replacement") or default_for_tier
            if repl not in _runtime_retired:
                return repl
        if candidate in RETIRED_MODEL_REPLACEMENTS:
            repl = RETIRED_MODEL_REPLACEMENTS[candidate]
            if repl not in _runtime_retired:
                return repl
            for promoted in _runtime_promoted:
                if promoted not in _runtime_retired:
                    return promoted
            return default_for_tier
    return candidate


def discover_live_gemini_models(*, force: bool = False, timeout_s: float = 3.0) -> list[str]:
    """Query Google AI Studio `/v1beta/models` (1h TTL cache) using configured key."""
    is_test = os.getenv("ENVIRONMENT") == "test" or bool(os.getenv("PYTEST_CURRENT_TEST"))
    if is_test and not force:
        return []

    now = time.time()
    with _REGISTRY_LOCK:
        cached = list(_discovery_cache.get("models") or [])
        fetched_at = float(_discovery_cache.get("fetched_at") or 0.0)
        if cached and not force and (now - fetched_at) < _DISCOVERY_TTL_SECONDS:
            return cached

    from app.adapters.gemini_decision_client import resolve_gemini_decision_api_key

    api_key = resolve_gemini_decision_api_key(allow_in_test=force)
    if not api_key:
        return []

    req = urllib.request.Request(
        _MODELS_LIST_URL,
        method="GET",
        headers={"x-goog-api-key": api_key},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, ValueError, OSError):
        return cached

    discovered: list[str] = []
    for item in payload.get("models") or []:
        name = _normalize_model_id(item.get("name"))
        methods = item.get("supportedGenerationMethods") or []
        if not name.startswith("gemini-"):
            continue
        if methods and "generateContent" not in methods:
            continue
        if any(skip in name for skip in ("embedding", "imagen", "veo", "tts", "aqa")):
            continue
        if is_model_retired(name):
            continue
        discovered.append(name)

    with _REGISTRY_LOCK:
        _discovery_cache["models"] = discovered
        _discovery_cache["fetched_at"] = now
    return discovered


def get_fallback_chain(*, tier: str = "fast", requested: str | None = None) -> list[str]:
    """Return ordered, deduplicated fallback models excluding retired entries."""
    base_chain = REASONING_FALLBACK_CHAIN if tier == "reasoning" else FAST_FALLBACK_CHAIN
    primary = resolve_model_id(requested, tier=tier) if requested else (
        DEFAULT_REASONING_MODEL if tier == "reasoning" else DEFAULT_FAST_MODEL
    )
    with _REGISTRY_LOCK:
        promoted = list(_runtime_promoted)
        retired_runtime = set(_runtime_retired.keys())
        discovered = list(_discovery_cache.get("models") or [])

    ordered: list[str] = []
    for m in [primary, *promoted, *base_chain]:
        norm = _normalize_model_id(m)
        if not norm or norm in RETIRED_MODEL_REPLACEMENTS or norm in retired_runtime:
            continue
        if norm not in ordered:
            ordered.append(norm)
    for m in discovered:
        if "flash" in m and "thinking" not in m and m not in ordered and not is_model_retired(m):
            ordered.append(m)
            if len(ordered) >= 8:
                break
    return ordered


def _read_runtime_model_override(field_name: str) -> str | None:
    """Safely read runtime override without breaking import-time event loops."""
    settings = get_settings()
    try:
        from app.db import ephemeral_session_scope
        from app.admin_repo import AdminRepository
        import asyncio

        async def _fetch() -> str | None:
            async with ephemeral_session_scope() as session:
                repo = AdminRepository(session)
                row = await repo.get_runtime_settings(settings.DEFAULT_COMPANY_ID)
                return getattr(row, field_name, None)

        try:
            loop = asyncio.get_event_loop()
            if not loop.is_running():
                return loop.run_until_complete(_fetch())
        except RuntimeError:
            pass
    except Exception:
        pass
    return None


def fast_model() -> Gemini:
    """`Gemini` configured with the effective fast model id (env var + runtime
    settings override) and standard HTTP retries."""
    return Gemini(model=get_effective_fast_model_id(), retry_options=_RETRY_OPTIONS)


def get_effective_fast_model_id() -> str:
    """Return the effective fast model id, merging env vars, runtime settings, and retirement rules."""
    settings = get_settings()
    model_id = settings.AGENT_MODEL_FAST
    runtime_override = _read_runtime_model_override("agent_model_fast")
    if runtime_override is None:
        with _REGISTRY_LOCK:
            runtime_override = _runtime_model_overrides.get("agent_model_fast")
    if runtime_override is not None:
        model_id = runtime_override
    return resolve_model_id(model_id, tier="fast")


def get_effective_reasoning_model_id() -> str:
    """Return the effective reasoning model id, merging env vars, runtime settings, and retirement rules."""
    settings = get_settings()
    model_id = settings.AGENT_MODEL_REASONING or settings.AGENT_MODEL_FAST
    runtime_override = _read_runtime_model_override("agent_model_reasoning")
    if runtime_override is None:
        with _REGISTRY_LOCK:
            runtime_override = _runtime_model_overrides.get("agent_model_reasoning")
    if runtime_override is not None:
        model_id = runtime_override
    return resolve_model_id(model_id, tier="reasoning")


_REASONING_AGENT_NAMES = frozenset({"inspiration_agent", "planning_agent"})


def sync_loaded_adk_agent_models() -> dict[str, str]:
    """Update already-imported ADK coordinator and sub-agent models in place."""
    mod = sys.modules.get("app.safari_coordinator.agent")
    root = getattr(mod, "root_agent", None) if mod is not None else None
    if root is None:
        return {}

    fast_id = get_effective_fast_model_id()
    reasoning_id = get_effective_reasoning_model_id()
    synced: dict[str, str] = {}
    visited: set[int] = set()

    def _walk(agent: Any) -> None:
        obj_id = id(agent)
        if obj_id in visited:
            return
        visited.add(obj_id)

        name = getattr(agent, "name", "") or ""
        target_id = reasoning_id if name in _REASONING_AGENT_NAMES else fast_id
        current_model = getattr(agent, "model", None)
        current_id = getattr(current_model, "model", current_model)
        if current_id != target_id:
            agent.model = Gemini(model=target_id, retry_options=_RETRY_OPTIONS)
        synced[name] = target_id

        for sub in getattr(agent, "sub_agents", None) or ():
            _walk(sub)

    _walk(root)
    return synced


def reasoning_model() -> Gemini:
    """`Gemini` configured with the effective reasoning model id (env vars +
    runtime settings override) and standard HTTP retries."""
    return Gemini(model=get_effective_reasoning_model_id(), retry_options=_RETRY_OPTIONS)


def get_model_registry_status(*, include_live: bool = False) -> dict[str, Any]:
    """Return structured central lifecycle status for ops/admin inspection."""
    live_models = discover_live_gemini_models(force=include_live) if include_live else []
    fast_id = get_effective_fast_model_id()
    reasoning_id = get_effective_reasoning_model_id()
    with _REGISTRY_LOCK:
        runtime_retired_copy = {k: dict(v) for k, v in _runtime_retired.items()}
        promoted_copy = list(_runtime_promoted)
        cached_live = list(_discovery_cache.get("models") or [])

    warnings: list[dict[str, str]] = []
    for label, mid in (("fast", fast_id), ("reasoning", reasoning_id)):
        if mid in SUNSET_WARNING_MODELS:
            w = dict(SUNSET_WARNING_MODELS[mid])
            warnings.append({"tier": label, "model": mid, **w})

    return {
        "service": "aihotelconcierge-api",
        "effective_fast_model": fast_id,
        "effective_reasoning_model": reasoning_id,
        "decision_model": DEFAULT_DECISION_MODEL,
        "fast_fallback_chain": get_fallback_chain(tier="fast", requested=fast_id),
        "reasoning_fallback_chain": get_fallback_chain(tier="reasoning", requested=reasoning_id),
        "sunset_warnings": warnings,
        "runtime_promoted": promoted_copy,
        "runtime_retired": runtime_retired_copy,
        "static_retired_count": len(RETIRED_MODEL_REPLACEMENTS),
        "static_retired_models": sorted(RETIRED_MODEL_REPLACEMENTS.keys()),
        "live_discovered_models": live_models or cached_live,
    }


__all__ = [
    "DEFAULT_DECISION_MODEL",
    "DEFAULT_FAST_MODEL",
    "DEFAULT_REASONING_MODEL",
    "FAST_FALLBACK_CHAIN",
    "REASONING_FALLBACK_CHAIN",
    "RETIRED_MODEL_REPLACEMENTS",
    "SUNSET_WARNING_MODELS",
    "clear_runtime_retirements",
    "discover_live_gemini_models",
    "fast_model",
    "get_effective_fast_model_id",
    "get_effective_reasoning_model_id",
    "get_fallback_chain",
    "get_model_registry_status",
    "is_model_retired",
    "mark_model_retired",
    "reasoning_model",
    "resolve_model_id",
    "set_runtime_model_overrides",
    "sync_loaded_adk_agent_models",
]
