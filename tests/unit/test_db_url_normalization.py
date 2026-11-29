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
"""Unit tests for `app.db._normalize_database_url`.

Covers the real bug this exists to fix: managed Postgres providers (Neon,
Supabase, RDS, etc.) commonly issue a bare `postgresql://...?sslmode=require`
connection string. `asyncpg` (the async driver this app uses) raises
`TypeError: connect() got an unexpected keyword argument 'sslmode'` if that
URL is passed straight through -- the query param has to become a
`connect_args={"ssl": True}` kwarg instead, and the URL needs an explicit
`+asyncpg` driver marker.
"""

from __future__ import annotations

from app.db import _normalize_database_url


def test_sqlite_url_passes_through_unchanged():
    url, connect_args = _normalize_database_url("sqlite+aiosqlite:///./safari_cases.db")
    assert url == "sqlite+aiosqlite:///./safari_cases.db"
    assert connect_args == {}


def test_bare_postgresql_scheme_gets_asyncpg_driver():
    url, _ = _normalize_database_url("postgresql://user:pw@host:5432/db")
    assert url.startswith("postgresql+asyncpg://")


def test_postgres_scheme_alias_gets_asyncpg_driver():
    url, _ = _normalize_database_url("postgres://user:pw@host:5432/db")
    assert url.startswith("postgresql+asyncpg://")


def test_sslmode_require_becomes_ssl_true_connect_arg():
    url, connect_args = _normalize_database_url(
        "postgresql://user:pw@host/db?sslmode=require&channel_binding=require"
    )
    assert "sslmode" not in url
    assert "channel_binding" not in url
    assert connect_args == {"ssl": True}


def test_sslmode_disable_becomes_ssl_false_connect_arg():
    url, connect_args = _normalize_database_url("postgresql://user:pw@host/db?sslmode=disable")
    assert "sslmode" not in url
    assert connect_args == {"ssl": False}


def test_neon_style_url_full_round_trip():
    """Mirrors the exact shape Neon (and similarly Supabase) issue."""
    raw = (
        "postgresql://neondb_owner:secret@ep-example-pooler.c-2.us-east-2"
        ".aws.neon.tech/neondb?sslmode=require&channel_binding=require"
    )
    url, connect_args = _normalize_database_url(raw)
    assert url == (
        "postgresql+asyncpg://neondb_owner:secret@ep-example-pooler.c-2.us-east-2"
        ".aws.neon.tech/neondb"
    )
    assert connect_args == {"ssl": True}


def test_explicit_asyncpg_driver_with_sslmode_still_normalized():
    url, connect_args = _normalize_database_url(
        "postgresql+asyncpg://user:pw@host/db?sslmode=require"
    )
    assert url == "postgresql+asyncpg://user:pw@host/db"
    assert connect_args == {"ssl": True}


def test_other_query_params_are_preserved():
    url, _ = _normalize_database_url(
        "postgresql://user:pw@host/db?sslmode=require&application_name=onbord"
    )
    assert "application_name=onbord" in url
    assert "sslmode" not in url


def test_no_query_params_no_connect_args():
    url, connect_args = _normalize_database_url("postgresql://user:pw@host/db")
    assert url == "postgresql+asyncpg://user:pw@host/db"
    assert connect_args == {}
