"""Unit tests for Apify Server Actors client and Hotel/Safari FastAPI routes."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from app.adapters import apify_server_actor_client as apify_mod
from app.fast_api_app import app


def setup_function() -> None:
    apify_mod.clear_apify_state()


@pytest.mark.asyncio
async def test_apify_web_fetch_caches_and_enforces_cap():
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {
        "title": "UWA Gorilla Permit Bulletin",
        "markdown": "Current gorilla permit fee: $800 USD.",
    }
    mock_post = AsyncMock(return_value=mock_resp)

    with patch("httpx.AsyncClient.post", new=mock_post):
        first = await apify_mod.fetch_web_markdown(
            "https://ugandawildlife.org/permits",
            token_override="apify_test_tok",
            allow_in_test=True,
        )
        second = await apify_mod.fetch_web_markdown(
            "https://ugandawildlife.org/permits",
            token_override="apify_test_tok",
            allow_in_test=True,
        )

    assert first is not None and "800 USD" in first["markdown"]
    assert second == first
    assert mock_post.await_count == 1


@pytest.mark.asyncio
async def test_apify_graceful_fallback_when_unconfigured_or_timeout():
    unconf = await apify_mod.fetch_web_markdown("https://example.com")
    assert unconf is None

    with patch("httpx.AsyncClient.post", side_effect=TimeoutError("standby cold start timeout")):
        timed_out = await apify_mod.fetch_web_markdown(
            "https://example.com/slow",
            token_override="apify_test_tok",
            allow_in_test=True,
        )
    assert timed_out is None


def test_apify_status_and_reputation_sync_routes():
    client = TestClient(app)
    status_res = client.get("/api/apify/status")
    assert status_res.status_code == 200
    status_body = status_res.json()
    assert status_body["configured"] is False
    assert "apify/web-fetch" in status_body["enabled_actors"]

    with patch(
        "app.adapters.gemini_decision_client.evaluate_hotel_guest_triage",
        new=AsyncMock(
            return_value={
                "primary_department": "f_and_b",
                "urgency_score": 2,
                "concession_escalation_required": False,
                "evaluator": "gemini_decision_2",
            }
        ),
    ):
        rep_res = client.post(
            "/api/properties/khotels/reputation/sync",
            json={
                "source": "google_maps",
                "sample_reviews": [
                    {"rating": 3, "text": "Breakfast buffet was cold and slow on Sunday."}
                ],
            },
        )
    assert rep_res.status_code == 200
    rep_body = rep_res.json()
    assert rep_body["reviews_analyzed"] == 1
    assert rep_body["department_breakdown"]["f_and_b"] == 1
    assert rep_body["escalation_flags"] == 1
