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
"""Phase C Task 30: memoir generation + PDF download endpoint suite.

Covers ``GET /api/cases/{id}/memoir`` (PDF download, 404 before generation)
and ``POST /api/cases/{id}/memoir/generate`` (staff-triggered generation /
regeneration): the artifact is stored, a valid PDF is produced on demand, the
case's ``memoir_artifact_id`` / ``memoir_version`` are persisted, and a
``memoir_generated`` audit event is appended.

The version-numbering assertion is the load-bearing one: the POST_TRIP
on-enter hook (Task 29) seeds ``memoir_version = 1`` as the "due" version
before any memoir exists, so the *first* generated memoir must be ``v1`` (not
``v2``) and the client portal's ``v{version} > 1`` label must stay hidden for
it. The case is driven to that hook-seeded state directly here (mirroring
``_record_trip_ended`` minus its best-effort background tasks) so the real
production flow is exercised without the full create -> ... -> POST_TRIP chain.
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pytest

from app.db import CaseRepository, session_scope
from app.state_schema import ProposalRecord, SafariJourneyStep

pytestmark = pytest.mark.asyncio


async def _seed_post_trip(api_client, case_id: str, *, package_id: str | None = None) -> None:
    """Mark `case_id` as POST_TRIP with a seeded `memoir_version` (hook stand-in).

    When `package_id` is given, a matching `ProposalRecord` is attached so
    `_build_route_waypoints`' lodge/park fallback (design plan Phase 1) has a
    package to resolve — mirrors how a real case reaches POST_TRIP with an
    accepted proposal already on file.
    """
    async with session_scope() as session:
        repo = CaseRepository(session)
        case = await repo.get(case_id)
        assert case is not None
        update: dict = {
            "current_step": SafariJourneyStep.POST_TRIP,
            "trip_ended_at": datetime(2026, 7, 12, 18, 0, tzinfo=timezone.utc),
            "memoir_version": 1,
        }
        if package_id is not None:
            update["proposals"] = [
                ProposalRecord(
                    version=1,
                    package_id=package_id,
                    price_usd=4200.0,
                    html_artifact_id="proposal-v1",
                    token="tok-1",
                )
            ]
        seeded = case.model_copy(update=update)
        await repo.save(seeded)


async def test_memoir_not_generated_returns_404(api_client):
    resp = await api_client.post("/api/cases", json={"name": "Amara", "email": "amara@example.com"})
    assert resp.status_code == 200
    case_id = resp.json()["case"]["id"]
    await _seed_post_trip(api_client, case_id)

    # memoir_version is seeded (1) but no artifact exists yet -> 404, not a PDF.
    resp = await api_client.get(f"/api/cases/{case_id}/memoir")
    assert resp.status_code == 404
    assert resp.json()["detail"] == "Memoir not yet generated"


async def test_memoir_generate_download_and_regenerate(api_client):
    resp = await api_client.post(
        "/api/cases", json={"name": "Amara Okafor", "email": "amara@example.com"}
    )
    case_id = resp.json()["case"]["id"]
    await _seed_post_trip(api_client, case_id)

    # First generation: the hook seeded memoir_version=1, so the first memoir
    # is v1 (NOT v2) — this is the assertion that guards the portal's
    # `v{version} > 1` label and the on-enter hook contract.
    resp = await api_client.post(f"/api/cases/{case_id}/memoir/generate")
    assert resp.status_code == 200, resp.text
    first_artifact_id = resp.json()["artifact_id"]
    assert first_artifact_id.startswith("memoir-v1-")
    assert resp.json()["version"] == 1

    # The case row reflects the generated artifact + version + timestamp.
    async with session_scope() as session:
        persisted = await CaseRepository(session).get(case_id)
    assert persisted is not None
    assert persisted.memoir_artifact_id == first_artifact_id
    assert persisted.memoir_version == 1
    assert persisted.memoir_generated_at is not None

    # Download yields a real PDF.
    resp = await api_client.get(f"/api/cases/{case_id}/memoir")
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "application/pdf"
    assert "attachment" in resp.headers["content-disposition"].lower()
    assert resp.content[:5] == b"%PDF-"
    assert b"/Root" in resp.content

    # An audit event was recorded.
    resp = await api_client.get(f"/api/cases/{case_id}/events")
    kinds = [e["kind"] for e in resp.json()["events"]]
    assert kinds.count("memoir_generated") == 1

    # Regeneration bumps to v2 and the download serves the new PDF.
    resp = await api_client.post(f"/api/cases/{case_id}/memoir/generate")
    assert resp.status_code == 200, resp.text
    assert resp.json()["artifact_id"].startswith("memoir-v2-")
    assert resp.json()["version"] == 2
    resp = await api_client.get(f"/api/cases/{case_id}/memoir")
    assert resp.status_code == 200
    assert resp.content[:5] == b"%PDF-"

    resp = await api_client.get(f"/api/cases/{case_id}/events")
    kinds = [e["kind"] for e in resp.json()["events"]]
    assert kinds.count("memoir_generated") == 2


async def test_memoir_html_includes_route_map_and_carousel(api_client, tmp_path):
    """Design plan Phase 1: the stored HTML has a rendered route map + carousel.

    A booked package (seeded from `tour_catalogue.json` at app startup) gives
    `_build_route_waypoints` a lodge/park itinerary to resolve via the
    `park_center()` fallback, so the map section renders a real
    ``data:image/png;base64,...`` <img> rather than being omitted.
    """
    resp = await api_client.get("/api/admin/packages")
    assert resp.status_code == 200, resp.text
    packages = resp.json()["packages"]
    assert packages, "expected the startup catalogue seed to have run"
    package_id = packages[0]["id"]

    resp = await api_client.post(
        "/api/cases", json={"name": "Amara Okafor", "email": "amara@example.com"}
    )
    case_id = resp.json()["case"]["id"]
    await _seed_post_trip(api_client, case_id, package_id=package_id)

    resp = await api_client.post(f"/api/cases/{case_id}/memoir/generate")
    assert resp.status_code == 200, resp.text

    html_paths = list((Path("local_artifacts") / "safari" / case_id).glob("memoir-v1-*.html"))
    assert len(html_paths) == 1
    html_path = html_paths[0]
    html = html_path.read_text(encoding="utf-8")

    assert 'class="route-map-figure"' in html
    assert "data:image/png;base64," in html
    assert 'class="route-map-caption"' in html
    assert "A keepsake of your African safari" in html
    assert "A keepsake of your East Africa safari" not in html
    # The day-by-day carousel restyle of the sightings journal section.
    assert 'class="carousel-row"' in html or "No sightings were recorded" in html


async def test_legacy_memoir_missing_pdf_is_backfilled_from_immutable_html(api_client) -> None:
    """Legacy downloads migrate stored HTML only, never re-render mutable case data."""
    from app.fast_api_app import LiveSafariManager, get_settings

    created = await api_client.post(
        "/api/cases", json={"name": "Legacy Memoir", "email": "legacy@example.com"}
    )
    case_id = created.json()["case"]["id"]
    artifact_id = "memoir-v1-legacy-snapshot"
    immutable_html = "<html><body><h1>Immutable legacy memoir</h1></body></html>"
    async with session_scope() as session:
        repo = CaseRepository(session)
        case = await repo.get(case_id)
        assert case is not None
        manager = LiveSafariManager(repo, session_service=None, settings=get_settings())
        await manager.store_artifact(
            case_id, artifact_id, immutable_html, title="Safari Memoir", kind="memoir"
        )
        await repo.save(
            case.model_copy(update={"memoir_artifact_id": artifact_id, "memoir_version": 1})
        )

    response = await api_client.get(f"/api/cases/{case_id}/memoir")
    assert response.status_code == 200, response.text
    assert response.content.startswith(b"%PDF-")
    response = await api_client.get(f"/api/cases/{case_id}/memoir")
    assert response.status_code == 200
    async with session_scope() as session:
        events = await CaseRepository(session).list_events(case_id)
    assert [event.kind for event in events].count("memoir_pdf_backfilled") == 1


async def test_legacy_memoir_backfill_allows_html_larger_than_old_bound(
    api_client, monkeypatch
) -> None:
    """The migration permits realistic legacy artifacts up to the 50 MiB bound."""
    import app.fast_api_app as fast_api_app_module

    created = await api_client.post(
        "/api/cases", json={"name": "Large Legacy", "email": "large-legacy@example.com"}
    )
    case_id = created.json()["case"]["id"]
    artifact_id = "memoir-v1-large-legacy"
    immutable_html = "<html><body>" + ("legacy " * 400_000) + "</body></html>"
    assert len(immutable_html.encode()) > 2 * 1024 * 1024
    monkeypatch.setattr(fast_api_app_module, "memoir_html_to_pdf", lambda html: b"%PDF-large")
    async with session_scope() as session:
        repo = CaseRepository(session)
        case = await repo.get(case_id)
        assert case is not None
        manager = fast_api_app_module.LiveSafariManager(
            repo, session_service=None, settings=fast_api_app_module.get_settings()
        )
        await manager.store_artifact(
            case_id, artifact_id, immutable_html, title="Safari Memoir", kind="memoir"
        )
        await repo.save(
            case.model_copy(update={"memoir_artifact_id": artifact_id, "memoir_version": 1})
        )

    response = await api_client.get(f"/api/cases/{case_id}/memoir")
    assert response.status_code == 200, response.text
    assert response.content == b"%PDF-large"


async def test_legacy_memoir_backfill_render_failure_is_sanitized(api_client, monkeypatch) -> None:
    """Renderer exceptions do not expose implementation detail to the client."""
    import app.fast_api_app as fast_api_app_module

    created = await api_client.post(
        "/api/cases", json={"name": "Broken Legacy", "email": "broken-legacy@example.com"}
    )
    case_id = created.json()["case"]["id"]
    artifact_id = "memoir-v1-broken-legacy"
    monkeypatch.setattr(
        fast_api_app_module,
        "memoir_html_to_pdf",
        lambda html: (_ for _ in ()).throw(RuntimeError("renderer internals")),
    )
    async with session_scope() as session:
        repo = CaseRepository(session)
        case = await repo.get(case_id)
        assert case is not None
        manager = fast_api_app_module.LiveSafariManager(
            repo, session_service=None, settings=fast_api_app_module.get_settings()
        )
        await manager.store_artifact(
            case_id,
            artifact_id,
            "<html><body>Legacy</body></html>",
            title="Safari Memoir",
            kind="memoir",
        )
        await repo.save(
            case.model_copy(update={"memoir_artifact_id": artifact_id, "memoir_version": 1})
        )

    response = await api_client.get(f"/api/cases/{case_id}/memoir")
    assert response.status_code == 503
    assert response.json()["detail"] == "legacy memoir PDF backfill unavailable"
    assert "renderer internals" not in response.text


async def test_concurrent_legacy_memoir_backfill_serves_one_durable_pdf(
    api_client, monkeypatch
) -> None:
    """Concurrent readers share one migration rather than racing immutable writes."""
    import asyncio

    import app.fast_api_app as fast_api_app_module

    created = await api_client.post(
        "/api/cases", json={"name": "Concurrent Legacy", "email": "concurrent-legacy@example.com"}
    )
    case_id = created.json()["case"]["id"]
    artifact_id = "memoir-v1-concurrent-legacy"
    render_calls = 0

    def render_pdf(html: str) -> bytes:
        nonlocal render_calls
        render_calls += 1
        return b"%PDF-concurrent"

    monkeypatch.setattr(fast_api_app_module, "memoir_html_to_pdf", render_pdf)
    async with session_scope() as session:
        repo = CaseRepository(session)
        case = await repo.get(case_id)
        assert case is not None
        manager = fast_api_app_module.LiveSafariManager(
            repo, session_service=None, settings=fast_api_app_module.get_settings()
        )
        await manager.store_artifact(
            case_id,
            artifact_id,
            "<html><body>Legacy</body></html>",
            title="Safari Memoir",
            kind="memoir",
        )
        await repo.save(
            case.model_copy(update={"memoir_artifact_id": artifact_id, "memoir_version": 1})
        )

    first, second = await asyncio.gather(
        api_client.get(f"/api/cases/{case_id}/memoir"),
        api_client.get(f"/api/cases/{case_id}/memoir"),
    )
    assert [first.status_code, second.status_code] == [200, 200]
    assert first.content == second.content == b"%PDF-concurrent"
    assert render_calls == 1
