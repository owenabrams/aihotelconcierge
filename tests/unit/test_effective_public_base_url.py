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
"""Tests for `app/settings.py::effective_public_base_url`.

Covers the real bug fixed this round: the per-company
`RuntimeSettingsORM.public_base_url` admin-portal override existed end-to-end
(ORM/schema/API/UI) but nothing in the proposal/accept/ops link-building code
paths ever read it -- they all read the bare `PUBLIC_BASE_URL` env var
directly. `effective_public_base_url()` is now the single place that merges
the two, and every call site (`live_safari.py::proposal_url`,
`fast_api_app.py`'s `get_proposal_premium_html`/`get_proposal_pdf`/
`internal_create_proposal`/`_notify_escalation_recipients`) goes through it.

Runs against a fresh tmp-file sqlite DB per test, mirroring
`tests/unit/test_campfire.py` / `tests/unit/test_repository.py`.
"""

from __future__ import annotations

import uuid

import pytest

from app.admin_models import CompanyORM
from app.admin_repo import AdminRepository
from app.db import create_all_tables, get_session_factory
from app.settings import Settings, effective_public_base_url


@pytest.fixture
async def db_url(tmp_path) -> str:
    """A fresh sqlite+aiosqlite URL backed by a tmp file, tables created."""
    path = tmp_path / f"test_{uuid.uuid4().hex}.db"
    url = f"sqlite+aiosqlite:///{path}"
    await create_all_tables(url)
    async with get_session_factory(url)() as session:
        session.add(CompanyORM(id="default", name="Default", slug="default"))
        await session.commit()
    return url


async def test_falls_back_to_env_var_when_no_runtime_override(db_url: str) -> None:
    """No runtime override row (or a null field) -> the env var wins."""
    settings = Settings(
        PUBLIC_BASE_URL="http://localhost:8000", DEFAULT_COMPANY_ID="default", _env_file=None
    )
    factory = get_session_factory(db_url)
    async with factory() as session:
        result = await effective_public_base_url(settings, session, "default")
    assert result == "http://localhost:8000"


async def test_runtime_override_wins_over_env_var(db_url: str) -> None:
    """A per-company `public_base_url` override takes priority over the env var."""
    settings = Settings(
        PUBLIC_BASE_URL="http://localhost:8000", DEFAULT_COMPANY_ID="default", _env_file=None
    )
    factory = get_session_factory(db_url)
    async with factory() as session:
        repo = AdminRepository(session)
        await repo.get_runtime_settings("default")  # creates the default row
        await repo.update_runtime_settings(
            "default", public_base_url="https://example-test.run.app"
        )

    async with factory() as session:
        result = await effective_public_base_url(settings, session, "default")
    assert result == "https://example-test.run.app"


async def test_trailing_slash_is_stripped_from_override(db_url: str) -> None:
    settings = Settings(
        PUBLIC_BASE_URL="http://localhost:8000", DEFAULT_COMPANY_ID="default", _env_file=None
    )
    factory = get_session_factory(db_url)
    async with factory() as session:
        repo = AdminRepository(session)
        await repo.get_runtime_settings("default")
        await repo.update_runtime_settings(
            "default", public_base_url="https://example-test.run.app/"
        )

    async with factory() as session:
        result = await effective_public_base_url(settings, session, "default")
    assert result == "https://example-test.run.app"


async def test_no_company_id_falls_back_to_default_company_id(db_url: str) -> None:
    """When `company_id` is omitted (pre-migration cases), use
    `settings.DEFAULT_COMPANY_ID` -- matching `_notify_escalation_recipients`'s
    existing `case.company_id or settings.DEFAULT_COMPANY_ID` pattern."""
    settings = Settings(
        PUBLIC_BASE_URL="http://localhost:8000", DEFAULT_COMPANY_ID="default", _env_file=None
    )
    factory = get_session_factory(db_url)
    async with factory() as session:
        repo = AdminRepository(session)
        await repo.get_runtime_settings("default")
        await repo.update_runtime_settings(
            "default", public_base_url="https://example-test.run.app"
        )

    async with factory() as session:
        result = await effective_public_base_url(settings, session, None)
    assert result == "https://example-test.run.app"
