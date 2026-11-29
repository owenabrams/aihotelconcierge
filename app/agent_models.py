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

from google.adk.models import Gemini
from google.genai import types

from app.settings import get_settings

_RETRY_OPTIONS = types.HttpRetryOptions(attempts=3)


def fast_model() -> Gemini:
    """`Gemini` configured with the effective fast model id (env var + runtime
    settings override) and standard HTTP retries."""
    return Gemini(model=get_effective_fast_model_id(), retry_options=_RETRY_OPTIONS)


def get_effective_fast_model_id() -> str:
    """Return the effective fast model id, merging env vars and runtime settings.

    Priority: runtime settings override (``RuntimeSettingsORM.agent_model_fast``)
    > ``AGENT_MODEL_FAST`` env var.

    Mirrors ``get_effective_reasoning_model_id()`` exactly -- same
    `ephemeral_session_scope()` DB-read approach (see that function's
    docstring for the full "throwaway import-time loop" rationale), same
    caveat: because sub-agents construct their `Gemini` client once at
    import time, changing this override still requires a process restart to
    take effect (unlike `effective_public_base_url()`, which is read fresh
    per-request). Called by the admin UI to display the current value and by
    `fast_model()` at construction time.
    """
    settings = get_settings()

    # Start with the env-var default.
    model_id = settings.AGENT_MODEL_FAST

    # Check runtime settings override (best-effort — DB may not be up at import time).
    try:
        from app.db import ephemeral_session_scope
        from app.admin_repo import AdminRepository
        import asyncio

        async def _fetch() -> str | None:
            async with ephemeral_session_scope() as session:
                repo = AdminRepository(session)
                row = await repo.get_runtime_settings(settings.DEFAULT_COMPANY_ID)
                return row.agent_model_fast

        try:
            loop = asyncio.get_event_loop()
            if not loop.is_running():
                runtime_override = loop.run_until_complete(_fetch())
                if runtime_override is not None:
                    model_id = runtime_override
        except RuntimeError:
            # No event loop in this thread (e.g. test runner, sub-interpreter)
            pass
    except Exception:
        pass  # DB not available at import time — env var is the fallback

    return model_id


def get_effective_reasoning_model_id() -> str:
    """Return the effective reasoning model id, merging env vars and runtime settings.

    Priority: runtime settings override > AGENT_MODEL_REASONING env > AGENT_MODEL_FAST default.

    This is the single source of truth for *what model id would be used* on
    the next restart. Called by the admin UI to display the current value and
    by ``reasoning_model()`` at construction time.
    """
    settings = get_settings()

    # Start with the env-var chain
    model_id = settings.AGENT_MODEL_REASONING or settings.AGENT_MODEL_FAST

    # Check runtime settings override (best-effort — DB may not be up at import time).
    #
    # Deliberately uses `ephemeral_session_scope()`, NOT `session_scope()` /
    # `get_engine()`: this runs at module-*import* time, on a throwaway
    # `run_until_complete()` loop, before uvicorn's real event loop / lifespan
    # exists. `get_engine()` is `@lru_cache`d process-wide, so if it were the
    # first thing to construct that engine, its asyncpg connection pool would
    # end up bound to this short-lived loop — and every later real request
    # (including the lifespan's own `create_all_tables()` call) would crash
    # with "attached to a different loop" when it reused the same cached
    # engine on the app's actual loop. See `ephemeral_session_scope`'s
    # docstring in `app/db.py` for the full story.
    try:
        from app.db import ephemeral_session_scope
        from app.admin_repo import AdminRepository
        import asyncio

        async def _fetch() -> str | None:
            async with ephemeral_session_scope() as session:
                repo = AdminRepository(session)
                row = await repo.get_runtime_settings(settings.DEFAULT_COMPANY_ID)
                return row.agent_model_reasoning

        try:
            loop = asyncio.get_event_loop()
            if not loop.is_running():
                runtime_override = loop.run_until_complete(_fetch())
                if runtime_override is not None:
                    model_id = runtime_override
        except RuntimeError:
            # No event loop in this thread (e.g. test runner, sub-interpreter)
            pass
    except Exception:
        pass  # DB not available at import time — env vars are the fallback

    return model_id


def reasoning_model() -> Gemini:
    """`Gemini` configured with the effective reasoning model id (env vars +
    runtime settings override) and standard HTTP retries.

    Note: because sub-agents construct their model at import time, changing
    ``agent_model_reasoning`` in the admin portal requires a restart to take
    effect. The admin UI shows the current value and this caveat.
    """
    model_id = get_effective_reasoning_model_id()
    return Gemini(model=model_id, retry_options=_RETRY_OPTIONS)


__all__ = [
    "fast_model",
    "get_effective_fast_model_id",
    "get_effective_reasoning_model_id",
    "reasoning_model",
]
