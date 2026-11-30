# Copyright 2026 Safari Client Onboarding
"""Unit tests for GenAI/Vertex post-trip embeddings and `/api/health/ai` readiness probes."""

from __future__ import annotations

import pathlib
import re
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import ASGITransport, AsyncClient

from app import embeddings
from app.db import create_all_tables
from app.fast_api_app import app

RAW_EMOJI_PATTERN = re.compile(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]")


@pytest.mark.asyncio
async def test_embed_batch_uses_genai_embed_content_and_zero_vector_fallback() -> None:
    """Verify `gemini-embedding-001` 768-dim vector extraction and safe offline fallback."""
    assert embeddings.EMBEDDING_MODEL == "gemini-embedding-001"
    assert embeddings.EMBEDDING_DIM == 768

    with patch.object(embeddings, "get_embedding_client", return_value=None):
        fallback = await embeddings.embed_batch(["Silverback sighting"])
    assert len(fallback) == 1
    assert len(fallback[0]) == 768
    assert all(v == 0.0 for v in fallback[0])

    fake_vec = [0.05] * 768
    fake_client = MagicMock()
    fake_client.models.embed_content.return_value = SimpleNamespace(
        embeddings=[SimpleNamespace(values=fake_vec)]
    )

    with patch.object(embeddings, "get_embedding_client", return_value=fake_client):
        result = await embeddings.embed_batch(["Bwindi gorilla family"])

    assert len(result) == 1
    assert len(result[0]) == 768
    assert result[0][0] == 0.05
    fake_client.models.embed_content.assert_called_once()
    call_kwargs = fake_client.models.embed_content.call_args.kwargs
    assert call_kwargs["model"] == "gemini-embedding-001"
    assert call_kwargs["contents"] == ["Bwindi gorilla family"]
    assert call_kwargs["config"].output_dimensionality == 768


@pytest.mark.asyncio
async def test_ai_health_probe_accepts_sage2_levanto_and_embeddings_ok() -> None:
    """Verify `/api/health/ai?probe_live=true` reports network_egress_ok and embeddings_ok cleanly."""
    await create_all_tables()
    fake_dec = SimpleNamespace(evaluator="sage2_levanto", latency_ms=215.4)
    fake_clf = MagicMock()
    fake_clf.classify = AsyncMock(return_value=fake_dec)

    with (
        patch(
            "app.adapters.decision_classifier.get_decision_classifier",
            return_value=fake_clf,
        ),
        patch(
            "app.embeddings.embed_text",
            new=AsyncMock(return_value=[0.1] * 768),
        ),
    ):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            res = await client.get("/api/health/ai?probe_live=true")

    assert res.status_code == 200, res.text
    data = res.json()
    assert data["ai_provider"]["embeddings_model"] == "gemini-embedding-001"
    probe = data["live_probe"]
    assert probe["executed"] is True
    assert probe["classifier_evaluator"] == "sage2_levanto"
    assert probe["network_egress_ok"] is True
    assert probe["embeddings_model"] == "gemini-embedding-001"
    assert probe["embeddings_dim"] == 768
    assert probe["embeddings_ok"] is True


def test_embeddings_and_tests_have_zero_raw_emojis() -> None:
    """Enforce zero raw Unicode emojis in modified embedding and test files."""
    for rel in ("app/embeddings.py", "tests/unit/test_embeddings_and_ai_health.py"):
        txt = pathlib.Path(rel).read_text(encoding="utf-8")
        assert not RAW_EMOJI_PATTERN.search(txt), f"Unexpected raw emoji in {rel}"
