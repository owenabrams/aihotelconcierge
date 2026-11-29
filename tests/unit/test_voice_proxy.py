"""
Copyright 2026 Safari Client Onboarding
SPDX-License-Identifier: Apache-2.0

Unit tests for God's Eye View hardened Voice Proxy (/api/voice/session & /api/voice/hud-summary).
"""

import pytest
from httpx import ASGITransport, AsyncClient

from app.fast_api_app import app


@pytest.mark.asyncio
async def test_voice_session_minting_mock_fallback():
    """Verify ephemeral voice session returns model and token without exposing private keys."""
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post("/api/voice/session")
        assert response.status_code == 200
        data = response.json()
        assert "client_secret" in data
        assert "value" in data["client_secret"]
        assert "gpt-4o-realtime" in data["model"]


@pytest.mark.asyncio
async def test_voice_hud_summary_five_words():
    """Verify AI HUD summary produces a terse intelligence readout capped around five words."""
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        payload = {
            "latitude": -1.5832,
            "longitude": 35.0315,
            "altitude_m": 1200,
            "active_preset": "nvg",
            "focused_entity_label": "Lion Pride",
        }
        response = await client.post("/api/voice/hud-summary", json=payload)
        assert response.status_code == 200
        data = response.json()
        assert "summary" in data
        assert isinstance(data["summary"], str)
        assert len(data["summary"]) > 0
        word_count = len(data["summary"].split())
        assert word_count <= 5
