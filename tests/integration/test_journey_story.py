"""Authenticated JourneyStory endpoint and release-gate coverage."""

from __future__ import annotations

import httpx
import pytest

from app.admin_repo import AdminRepository
from app.db import session_scope
from app.settings import get_settings

pytestmark = pytest.mark.asyncio


async def test_story_endpoint_is_fail_closed_and_supports_private_etags(
    api_client: httpx.AsyncClient,
) -> None:
    created = await api_client.post(
        "/api/cases",
        json={"name": "Story Traveler", "email": "story@example.com"},
    )
    assert created.status_code == 200, created.text
    case_id = created.json()["case"]["id"]

    disabled = await api_client.get(f"/api/cases/{case_id}/story")
    assert disabled.status_code == 404

    settings = get_settings()
    settings.STORY_EXPERIENCE_ENABLED = True
    async with session_scope() as session:
        await AdminRepository(session).update_tenant_controls(
            settings.DEFAULT_COMPANY_ID,
            story_experience_enabled=True,
        )

    response = await api_client.get(f"/api/cases/{case_id}/story")
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "private, no-store"
    assert response.json()["schema_version"] == "journey_story.v1"
    assert "client" not in response.json()

    unchanged = await api_client.get(
        f"/api/cases/{case_id}/story",
        headers={"If-None-Match": response.headers["etag"]},
    )
    assert unchanged.status_code == 304
    assert unchanged.content == b""
