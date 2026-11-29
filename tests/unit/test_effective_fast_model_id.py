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
"""Tests for `app/agent_models.py::get_effective_fast_model_id`.

Mirrors the (previously untested) behaviour of `get_effective_reasoning_model_id`:
priority is runtime settings override > env var. This closes a real gap --
`RuntimeSettingsORM.agent_model_fast` existed end-to-end (ORM/schema/admin UI)
but `fast_model()` never read it, so the admin-portal "fast model" field
looked editable and appeared to save but silently had zero effect.

These tests run the DB read on the *current* running event loop (pytest-asyncio),
i.e. the `loop.is_running()` branch inside `get_effective_fast_model_id()` /
`get_effective_reasoning_model_id()` is deliberately skipped (that branch only
fires for the true import-time / no-running-loop case, covered separately by
`tests/unit/test_ephemeral_session_scope.py`). Here we call the coroutine-free
sync wrapper directly, same as `test_ephemeral_session_scope.py`'s framing:
the wrapper falls back to the env var whenever no loop.run_until_complete
happens (e.g. because a loop is already running), so we exercise the "runtime
override wins" and "env var fallback" behaviour indirectly through the
`AdminRepository` write + a *fresh* process-style call is impractical inside
pytest-asyncio; instead we directly unit-test the merge logic by monkeypatching
`asyncio.get_event_loop` to return a *not-running* loop is fragile, so these
tests call `get_effective_fast_model_id()` from a background thread with its
own throwaway loop -- exactly mirroring
`test_ephemeral_session_scope.py::test_shared_engine_still_works_after_an_ephemeral_call_on_a_different_loop`.
"""

from __future__ import annotations

import asyncio
import threading

import pytest

from app.admin_repo import AdminRepository
from app.agent_models import get_effective_fast_model_id, get_effective_reasoning_model_id
from app.db import create_all_tables, ensure_default_company, get_engine, get_session_factory
from app.settings import get_settings


@pytest.fixture(autouse=True)
def _reset_engine_cache():
    get_settings.cache_clear()
    get_engine.cache_clear()
    yield
    get_engine.cache_clear()


def _call_on_throwaway_thread(fn) -> dict:
    """Run `fn()` on a brand-new thread with its own fresh event loop, mirroring
    the real import-time call shape `get_effective_fast_model_id()` is written
    for (see its docstring), and return the result via a mutable container.

    A background thread never has an event loop associated with it until one
    is explicitly created and set: unlike the main thread (where the
    deprecated `asyncio.get_event_loop()` auto-creates one when none exists),
    calling `asyncio.get_event_loop()` on a fresh non-main thread raises
    `RuntimeError` immediately. `get_effective_fast_model_id()` treats that
    `RuntimeError` as "no loop available, fall back to the env var" -- so
    without setting a loop here first, the DB-read branch would silently
    never run and every test would trivially "pass" by exercising only the
    fallback path. Create and set a loop explicitly to actually exercise the
    `loop.run_until_complete(...)` branch, matching production's real
    import-time shape (called from the main thread before uvicorn's loop
    exists, where `get_event_loop()` does return a usable loop).
    """
    result: dict = {}

    def _target() -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            result["value"] = fn()
        finally:
            asyncio.set_event_loop(None)
            loop.close()

    thread = threading.Thread(target=_target)
    thread.start()
    thread.join()
    return result


@pytest.fixture
async def db_url(tmp_path, monkeypatch) -> str:
    """A fresh sqlite DB, tables created, wired as DATABASE_URL so
    `ephemeral_session_scope()` (which reads `get_settings().DATABASE_URL`)
    points at it."""
    import uuid

    path = tmp_path / f"test_{uuid.uuid4().hex}.db"
    url = f"sqlite+aiosqlite:///{path}"
    await create_all_tables(url)
    monkeypatch.setenv("DATABASE_URL", url)
    get_settings.cache_clear()
    return url


async def test_fast_model_id_falls_back_to_env_var_with_no_override(db_url: str) -> None:
    result = _call_on_throwaway_thread(get_effective_fast_model_id)
    assert result["value"] == get_settings().AGENT_MODEL_FAST


async def test_fast_model_id_runtime_override_wins(db_url: str) -> None:
    settings = get_settings()
    factory = get_session_factory(db_url)
    async with factory() as session:
        await ensure_default_company(session)
        repo = AdminRepository(session)
        await repo.get_runtime_settings(settings.DEFAULT_COMPANY_ID)
        await repo.update_runtime_settings(
            settings.DEFAULT_COMPANY_ID, agent_model_fast="gemini-9.9-preview"
        )

    result = _call_on_throwaway_thread(get_effective_fast_model_id)
    assert result["value"] == "gemini-9.9-preview"


async def test_reasoning_model_id_still_falls_back_to_fast_default(db_url: str) -> None:
    """Regression guard for the existing (already-tested-elsewhere-in-spirit)
    reasoning model id resolution: still works after the fast-model fix above,
    priority is runtime override > AGENT_MODEL_REASONING env > AGENT_MODEL_FAST."""
    result = _call_on_throwaway_thread(get_effective_reasoning_model_id)
    settings = get_settings()
    assert result["value"] == (settings.AGENT_MODEL_REASONING or settings.AGENT_MODEL_FAST)
