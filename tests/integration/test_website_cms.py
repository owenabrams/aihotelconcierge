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
"""Integration tests for the Website CMS landing content API (Phase 1)."""

from __future__ import annotations

import copy

import httpx
import pytest

from app.auth import Principal, optional_staff_principal, require_staff
from app.settings import get_settings

pytestmark = pytest.mark.asyncio

DEFAULT_SLUG = "bigtensafaris"


async def _fetch_draft(client: httpx.AsyncClient) -> tuple[dict, str]:
    response = await client.get("/api/admin/website/draft")
    assert response.status_code == 200, response.text
    body = response.json()
    return body["content"], body["etag"]


async def _override_staff(app, *, permissions: frozenset[str] | None = None, company_id: str | None = None) -> None:
    async def _fake() -> Principal:
        return Principal(
            uid="test-staff",
            email="test-staff@example.com",
            is_staff=True,
            company_id=company_id or get_settings().DEFAULT_COMPANY_ID,
            permissions=permissions or frozenset(),
        )

    app.dependency_overrides[require_staff] = _fake


async def test_public_landing_returns_published_content_and_etag(api_client: httpx.AsyncClient) -> None:
    response = await api_client.get(f"/api/companies/{DEFAULT_SLUG}/landing")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["schema_version"] == "website-landing-v1"
    assert body["status"] == "published"
    assert body["content"]["chapters"]
    assert response.headers["ETag"].startswith('"v1:')
    assert "must-revalidate" in response.headers["Cache-Control"]


async def test_public_landing_honors_if_none_match(api_client: httpx.AsyncClient) -> None:
    first = await api_client.get(f"/api/companies/{DEFAULT_SLUG}/landing")
    etag = first.headers["ETag"]
    second = await api_client.get(
        f"/api/companies/{DEFAULT_SLUG}/landing", headers={"If-None-Match": etag}
    )
    assert second.status_code == 304
    assert second.content == b""


async def test_public_landing_unknown_slug_404(api_client: httpx.AsyncClient) -> None:
    response = await api_client.get("/api/companies/does-not-exist/landing")
    assert response.status_code == 404


async def test_public_preview_requires_staff_auth(api_client: httpx.AsyncClient) -> None:
    import app.fast_api_app as fast_api_app_module

    app = fast_api_app_module.app
    app.dependency_overrides[optional_staff_principal] = lambda: None
    try:
        response = await api_client.get(f"/api/companies/{DEFAULT_SLUG}/landing?revision=draft")
    finally:
        app.dependency_overrides.pop(optional_staff_principal, None)
    assert response.status_code == 401


async def test_draft_get_returns_content_and_etag(api_client: httpx.AsyncClient) -> None:
    content, etag = await _fetch_draft(api_client)
    assert content["chapters"]
    assert etag == '"0"'


async def test_draft_put_requires_if_match(api_client: httpx.AsyncClient) -> None:
    content, _ = await _fetch_draft(api_client)
    response = await api_client.put("/api/admin/website/draft", json=content)
    assert response.status_code == 428


async def test_draft_put_stale_etag_conflicts(api_client: httpx.AsyncClient) -> None:
    content, _ = await _fetch_draft(api_client)
    response = await api_client.put(
        "/api/admin/website/draft", json=content, headers={"If-Match": '"999"'}
    )
    assert response.status_code == 412
    assert response.json()["draft"]["etag"] == '"0"'


async def test_draft_put_success_updates_etag(api_client: httpx.AsyncClient) -> None:
    content, etag = await _fetch_draft(api_client)
    updated = copy.deepcopy(content)
    updated["zuriExplainer"] = "Updated explainer text from the test."
    response = await api_client.put(
        "/api/admin/website/draft", json=updated, headers={"If-Match": etag}
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["etag"] == '"1"'
    assert body["content"]["zuriExplainer"] == "Updated explainer text from the test."


async def test_publish_bumps_version_and_updates_public(api_client: httpx.AsyncClient) -> None:
    content, etag = await _fetch_draft(api_client)
    updated = copy.deepcopy(content)
    updated["zuriExplainer"] = "Published explainer text."
    put = await api_client.put(
        "/api/admin/website/draft", json=updated, headers={"If-Match": etag}
    )
    assert put.status_code == 200, put.text

    publish = await api_client.post(
        "/api/admin/website/publish", json={"change_note": "Test publish"}
    )
    assert publish.status_code == 200, publish.text
    published = publish.json()
    assert published["status"] == "published"
    assert published["version"] == 2
    assert published["published_by"] is not None

    landing = await api_client.get(f"/api/companies/{DEFAULT_SLUG}/landing")
    assert landing.status_code == 200
    assert landing.json()["content"]["zuriExplainer"] == "Published explainer text."
    assert landing.headers["ETag"].startswith('"v2:')


async def test_rollback_restores_older_revision(api_client: httpx.AsyncClient) -> None:
    # Publish a first change.
    content, etag = await _fetch_draft(api_client)
    first = copy.deepcopy(content)
    first["zuriExplainer"] = "First published."
    await api_client.put("/api/admin/website/draft", json=first, headers={"If-Match": etag})
    first_pub = await api_client.post("/api/admin/website/publish", json={"change_note": "v2"})
    assert first_pub.json()["version"] == 2

    # Publish a second change.
    content2, etag2 = await _fetch_draft(api_client)
    second = copy.deepcopy(content2)
    second["zuriExplainer"] = "Second published."
    await api_client.put("/api/admin/website/draft", json=second, headers={"If-Match": etag2})
    second_pub = await api_client.post("/api/admin/website/publish", json={"change_note": "v3"})
    assert second_pub.json()["version"] == 3

    rollback = await api_client.post("/api/admin/website/rollback", json={"version": 2})
    assert rollback.status_code == 200, rollback.text
    assert rollback.json()["version"] == 5

    landing = await api_client.get(f"/api/companies/{DEFAULT_SLUG}/landing")
    assert landing.json()["content"]["zuriExplainer"] == "First published."


async def test_revisions_list_and_get(api_client: httpx.AsyncClient) -> None:
    listing = await api_client.get("/api/admin/website/revisions")
    assert listing.status_code == 200, listing.text
    revisions = listing.json()["revisions"]
    assert revisions, "the seed creates at least a published + draft revision"
    assert all("content" not in item for item in revisions)

    version = revisions[0]["version"]
    detail = await api_client.get(f"/api/admin/website/revisions/{version}")
    assert detail.status_code == 200
    assert detail.json()["revision"]["content"]["chapters"]


async def test_request_publish_sets_flags(api_client: httpx.AsyncClient) -> None:
    response = await api_client.post("/api/admin/website/request-publish")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["publish_requested_by"] == "dev-staff"
    assert body["publish_requested_at"]


async def test_viewer_cannot_edit_or_publish(api_client: httpx.AsyncClient) -> None:
    import app.fast_api_app as fast_api_app_module

    await _override_staff(fast_api_app_module.app, permissions=frozenset({"website:view"}))
    try:
        content, etag = await _fetch_draft(api_client)
        put = await api_client.put(
            "/api/admin/website/draft", json=content, headers={"If-Match": etag}
        )
        assert put.status_code == 403
        publish = await api_client.post("/api/admin/website/publish", json={})
        assert publish.status_code == 403
    finally:
        fast_api_app_module.app.dependency_overrides.pop(require_staff, None)


async def test_contributor_can_only_edit_people(api_client: httpx.AsyncClient) -> None:
    import app.fast_api_app as fast_api_app_module

    await _override_staff(
        fast_api_app_module.app, permissions=frozenset({"website:view", "website:edit_people"})
    )
    try:
        content, etag = await _fetch_draft(api_client)

        people_edit = copy.deepcopy(content)
        people_edit["guideStories"][0]["quote"] = "A people-only edit."
        ok = await api_client.put(
            "/api/admin/website/draft", json=people_edit, headers={"If-Match": etag}
        )
        assert ok.status_code == 200, ok.text

        content2, etag2 = await _fetch_draft(api_client)
        bad = copy.deepcopy(content2)
        bad["zuriExplainer"] = "A non-people edit a contributor may not make."
        forbidden = await api_client.put(
            "/api/admin/website/draft", json=bad, headers={"If-Match": etag2}
        )
        assert forbidden.status_code == 403
    finally:
        fast_api_app_module.app.dependency_overrides.pop(require_staff, None)


async def test_second_draft_rejected_but_second_nondraft_allowed(api_client: httpx.AsyncClient) -> None:
    """The DB-level partial unique index (one draft per company) is the safety
    net for the concurrent first-save window; other statuses may repeat."""
    from sqlalchemy.exc import IntegrityError

    from app.db import session_scope
    from app.settings import get_settings
    from app.website_models import WebsiteLandingRevisionORM

    company_id = get_settings().DEFAULT_COMPANY_ID

    async with session_scope() as session:
        second_draft = WebsiteLandingRevisionORM(
            id="second-draft-row",
            company_id=company_id,
            version=999,
            status="draft",
            content={},
            row_version=0,
            change_note="second draft must violate the invariant",
            created_by="test",
        )
        session.add(second_draft)
        with pytest.raises(IntegrityError):
            await session.commit()
        await session.rollback()

        # A second non-draft revision is allowed, proving the index is partial.
        archived = WebsiteLandingRevisionORM(
            id="archived-history-row",
            company_id=company_id,
            version=998,
            status="archived",
            content={},
            row_version=0,
            change_note="archived history row",
            created_by="test",
        )
        session.add(archived)
        await session.commit()
