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
"""Shared fixture for integration tests: a fresh `app.fast_api_app.app` per test.

`app/fast_api_app.py` builds its `FastAPI()` instance, CORS middleware, and
`AppServices` at *module import time* / lifespan-startup time from
`get_settings()` — both of which are process-wide `lru_cache`d. To get a
fully isolated app per test (its own tmp sqlite DB, sandbox adapters,
`AUTH_DISABLED=true`), the `api_client` fixture below sets env vars via
`monkeypatch`, clears the relevant caches, and `importlib.reload`s the
module so its top-level wiring re-runs against the new settings.
"""

from __future__ import annotations

import importlib
import uuid
from collections.abc import AsyncIterator

import httpx
import pytest
from sqlalchemy import select

from app.admin_models import LodgeORM, PackageItineraryDayORM, PackageLodgeORM, TourPackageORM
from app.db import get_engine, session_scope
from app.settings import get_settings

INTERNAL_TOKEN = "test-internal-token"  # noqa: S105
PROPOSAL_SECRET = "test-proposal-secret"  # noqa: S106


async def publish_test_package(
    package_id: str = "tz-serengeti-budget-camping-6d", *, refresh_matcher: bool = True
) -> None:
    """Publish deterministic authored days for proposal-flow integration tests.

    Startup preserves imported JSON packages as ``needs_review``. Tests that
    exercise proposal and downstream booking behavior explicitly opt one
    package into the production publication contract rather than weakening the
    proposal endpoint's gate.
    """
    async with session_scope() as session:
        package = await session.get(TourPackageORM, package_id)
        if package is None:
            raise AssertionError(f"test package {package_id!r} was not seeded")
        existing_days = (
            await session.execute(
                select(PackageItineraryDayORM.id)
                .where(PackageItineraryDayORM.package_id == package_id)
                .limit(1)
            )
        ).scalar_one_or_none()
        if existing_days is None:
            assignments = (
                await session.execute(
                    select(PackageLodgeORM, LodgeORM)
                    .join(LodgeORM, LodgeORM.id == PackageLodgeORM.lodge_id)
                    .where(PackageLodgeORM.package_id == package_id)
                    .order_by(PackageLodgeORM.sort_order, PackageLodgeORM.lodge_id)
                )
            ).all()
            if not assignments:
                raise AssertionError(f"test package {package_id!r} has no lodge assignments")
            # Preserve the fixture's historical duration while authoring exact
            # days: lodge ``nights`` total one less than duration because the
            # final day is departure. Assign that departure day to the last
            # authored lodge without inventing another destination.
            authored_lodges: list[LodgeORM] = []
            for assignment, lodge in assignments:
                authored_lodges.extend([lodge] * max(int(assignment.nights), 1))
            while len(authored_lodges) < package.duration_days:
                authored_lodges.append(assignments[-1][1])
            for day_number, lodge in enumerate(
                authored_lodges[: package.duration_days], start=1
            ):
                session.add(
                    PackageItineraryDayORM(
                        package_id=package_id,
                        sort_order=day_number - 1,
                        day_number=day_number,
                        headline=f"Day {day_number} at {lodge.name}",
                        location=lodge.park,
                        description=f"Operator-authored stay at {lodge.name}.",
                        lodge_id=lodge.id,
                        meals=[],
                    )
                )
        package.itinerary_status = "published"
        package.itinerary_revision = package.itinerary_revision or 1
        await session.commit()
        if refresh_matcher:
            import app.fast_api_app as fast_api_app_module

            await fast_api_app_module.refresh_db_catalogue(
                get_settings().DEFAULT_COMPANY_ID, session
            )


@pytest.fixture
async def published_package(api_client) -> str:
    """Opt the standard catalogue package into proposal tests explicitly."""
    await publish_test_package()
    return "tz-serengeti-budget-camping-6d"


@pytest.fixture
async def api_client(tmp_path, monkeypatch) -> AsyncIterator[httpx.AsyncClient]:
    """Yield an `httpx.AsyncClient` wired to a fresh `fast_api_app.app` instance."""
    db_path = tmp_path / f"test_{uuid.uuid4().hex}.db"
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("AUTH_DISABLED", "true")
    monkeypatch.setenv("DATABASE_URL", f"sqlite+aiosqlite:///{db_path}")
    monkeypatch.setenv("PROPOSAL_TOKEN_SECRET", PROPOSAL_SECRET)
    monkeypatch.setenv("PUBLIC_BASE_URL", "http://localhost:8000")
    monkeypatch.setenv("INTERNAL_API_TOKEN", INTERNAL_TOKEN)
    monkeypatch.setenv("PAYMENT_PROVIDER", "sandbox")
    monkeypatch.setenv("EMAIL_PROVIDER", "console")
    monkeypatch.setenv("CRM_PROVIDER", "sandbox")
    monkeypatch.setenv("RESERVATION_PROVIDER", "sandbox")
    monkeypatch.delenv("ALLOW_ORIGINS", raising=False)
    monkeypatch.delenv("GOOGLE_CLOUD_PROJECT", raising=False)
    # Keep integration apps independent of developer-local .env recipients.
    # Individual fallback tests opt in explicitly via get_settings().
    monkeypatch.delenv("SALESPERSON_EMAIL", raising=False)
    monkeypatch.delenv("LANDING_DEFAULT_OUTFITTER_SLUG", raising=False)

    get_settings.cache_clear()
    get_engine.cache_clear()

    import app.fast_api_app as fast_api_app_module

    importlib.reload(fast_api_app_module)

    async with fast_api_app_module.app.router.lifespan_context(fast_api_app_module.app):
        transport = httpx.ASGITransport(app=fast_api_app_module.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            yield client

    get_settings.cache_clear()
    get_engine.cache_clear()


def internal_headers() -> dict[str, str]:
    """Bearer-auth header matching the fixture's `INTERNAL_API_TOKEN`."""
    return {"Authorization": f"Bearer {INTERNAL_TOKEN}"}
