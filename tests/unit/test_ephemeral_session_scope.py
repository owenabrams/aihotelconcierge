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
"""Regression tests for `app.db.ephemeral_session_scope`.

Guards against reintroducing the "attached to a different loop" `RuntimeError`
that broke `uvicorn app.fast_api_app:app` startup against a real Postgres
`DATABASE_URL`.

Root cause (see `ephemeral_session_scope`'s docstring in `app/db.py`):
`app/agent_models.py::get_effective_reasoning_model_id()` and
`app/tools/maps_tools.py::get_maps_toolset()` opportunistically read
`RuntimeSettingsORM` at agent-construction / module-*import* time, on a
throwaway `asyncio.get_event_loop().run_until_complete(...)` loop -- before
uvicorn's real event loop / lifespan exists. If that code path used the
process-wide `@lru_cache`d `get_engine()` (via `session_scope()`), the first
call to ever construct that engine would bind its `asyncpg` connection pool
to the short-lived throwaway loop. Every later real request on the app's
actual loop -- including the lifespan's own `create_all_tables()` call --
would then crash reusing that same cached, now-wrong-loop-bound engine. This
never reproduced against the local SQLite default because `aiosqlite`
connections are not loop-bound the same way `asyncpg` connections are, which
is exactly why it slipped through the existing (SQLite-only) test suite.

These tests don't require a real Postgres connection to guard against a
regression: the defining property of the fix is that the best-effort,
import-time-safe path must never touch (and must never populate) the
process-wide `get_engine()` cache, regardless of DB backend.
"""

from __future__ import annotations

import asyncio
import threading

import pytest

from app.db import ephemeral_session_scope, get_engine, session_scope
from app.settings import get_settings


@pytest.fixture(autouse=True)
def _reset_engine_cache():
    """Isolate `get_engine()`'s cache across tests (it's process-wide)."""
    get_settings.cache_clear()
    get_engine.cache_clear()
    yield
    get_engine.cache_clear()


@pytest.mark.asyncio
async def test_ephemeral_session_scope_never_populates_the_shared_engine_cache():
    """The whole point of `ephemeral_session_scope`: it must not touch `get_engine()`."""
    assert get_engine.cache_info().currsize == 0

    async with ephemeral_session_scope() as session:
        assert session is not None

    # Still empty -- `ephemeral_session_scope` built and disposed its own
    # engine instead of populating (and therefore loop-binding) the shared
    # singleton that `create_all_tables()` / `session_scope()` rely on.
    assert get_engine.cache_info().currsize == 0


@pytest.mark.asyncio
async def test_shared_engine_still_works_after_an_ephemeral_call_on_a_different_loop():
    """The exact regression scenario: an import-time-style throwaway-loop read,
    followed by the real app using `get_engine()` on its own (real) loop, must
    not raise "attached to a different loop".
    """

    def _throwaway_loop_read() -> None:
        """Mirrors `get_effective_reasoning_model_id()` / `get_maps_toolset()`:
        a *separate*, short-lived event loop calling `ephemeral_session_scope`
        via `run_until_complete`, simulating a call made before the app's
        real event loop exists. Run on its own thread since the current
        thread already has this test's own (pytest-asyncio) loop running --
        exactly the "two different loops" shape the real bug depends on.
        """

        async def _fetch() -> None:
            async with ephemeral_session_scope() as session:
                assert session is not None

        loop = asyncio.new_event_loop()
        try:
            loop.run_until_complete(_fetch())
        finally:
            loop.close()

    thread = threading.Thread(target=_throwaway_loop_read)
    thread.start()
    thread.join()

    # Now use the shared, cached engine on *this* test's real running loop --
    # this is what `create_all_tables()` / the FastAPI lifespan do. Before the
    # fix, if the throwaway-loop read above had gone through `get_engine()`,
    # this would raise `RuntimeError: ... attached to a different loop` for
    # an asyncpg-backed engine (not reproducible on the sqlite default used
    # here, which is exactly why this asserts the *mechanism* -- an untouched
    # cache -- rather than depending on a real Postgres connection).
    assert get_engine.cache_info().currsize == 0
    async with session_scope() as session:
        assert session is not None
    assert get_engine.cache_info().currsize == 1
