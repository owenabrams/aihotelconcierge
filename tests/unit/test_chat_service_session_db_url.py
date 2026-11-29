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
"""Unit tests for `app.chat_service._session_db_url`.

Covers a real prod bug: `DatabaseSessionService` (the ADK local-runner's
session store) was handed `settings.DATABASE_URL` completely unprocessed,
so a managed-Postgres-provider URL (Neon/Supabase/RDS/Cloud SQL Auth Proxy —
bare `postgresql://` scheme plus libpq-style `sslmode`/`channel_binding`
query params) made every chat turn fail with
`InvalidRequestError: Database related module not found for URL '...'`
even though the exact same URL works fine for case storage via
`app.db.get_engine`, which already runs it through
`app.db._normalize_database_url`. `_session_db_url` must apply the same
normalization for Postgres URLs (and return the same `(url, connect_args)`
shape `DatabaseSessionService(connect_args=...)` needs), while leaving the
local sqlite-file default alone.
"""

from __future__ import annotations

from app.chat_service import _session_db_url
from app.settings import Settings


def test_sqlite_database_url_uses_dedicated_sessions_file():
    settings = Settings(DATABASE_URL="sqlite+aiosqlite:///./safari_cases.db")
    url, connect_args = _session_db_url(settings)
    assert url == "sqlite+aiosqlite:///sessions.db"
    assert connect_args == {}


def test_neon_style_postgres_url_is_normalized_for_asyncpg():
    """Mirrors the exact shape Neon (and similarly Supabase) issue — this is
    the URL shape that broke chat turns in prod before this fix."""
    settings = Settings(
        DATABASE_URL=(
            "postgresql://neondb_owner:secret@ep-example-pooler.c-2.us-east-2"
            ".aws.neon.tech/neondb?sslmode=require&channel_binding=require"
        )
    )
    url, connect_args = _session_db_url(settings)
    assert url == (
        "postgresql+asyncpg://neondb_owner:secret@ep-example-pooler.c-2.us-east-2"
        ".aws.neon.tech/neondb"
    )
    assert "sslmode" not in url
    assert "channel_binding" not in url
    assert connect_args == {"ssl": True}


def test_bare_postgres_url_with_no_query_params_gets_asyncpg_driver():
    settings = Settings(DATABASE_URL="postgresql://user:pw@host:5432/db")
    url, connect_args = _session_db_url(settings)
    assert url == "postgresql+asyncpg://user:pw@host:5432/db"
    assert connect_args == {}
