"""Unit tests for central Hotel & Safari Gemini model lifecycle registry in `app/agent_models.py`."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app import agent_models
from app.fast_api_app import app


def setup_function() -> None:
    agent_models.clear_runtime_retirements()


def test_retired_models_remap_while_sunset_models_warn():
    assert agent_models.resolve_model_id("gemini-2.0-flash", tier="fast") == "gemini-3.8-flash"
    assert agent_models.resolve_model_id("gemini-1.5-pro", tier="reasoning") == "gemini-3.8-pro"
    assert agent_models.resolve_model_id("gemini-2.5-flash", tier="fast") == "gemini-2.5-flash"

    status = agent_models.get_model_registry_status(include_live=False)
    assert status["service"] == "aihotelconcierge-api"
    assert status["decision_model"] == "gemini-decision-2"
    if status["effective_fast_model"] == "gemini-2.5-flash":
        assert any(w["model"] == "gemini-2.5-flash" for w in status["sunset_warnings"])


def test_runtime_mark_model_retired_learns_replacement():
    repl = agent_models.mark_model_retired(
        "gemini-2.5-flash",
        reason="404 NOT_FOUND: Please update your code to use models/gemini-3.8-flash.",
    )
    assert repl == "gemini-3.8-flash"
    assert agent_models.is_model_retired("gemini-2.5-flash") is True
    assert agent_models.resolve_model_id("gemini-2.5-flash", tier="fast") == "gemini-3.8-flash"


def test_models_registry_http_endpoints():
    client = TestClient(app)
    res = client.get("/api/models/registry")
    assert res.status_code == 200
    body = res.json()
    assert body["service"] == "aihotelconcierge-api"
    assert "gemini-3.8-flash" in body["fast_fallback_chain"]
    assert "gemini-2.0-flash" in body["static_retired_models"]
