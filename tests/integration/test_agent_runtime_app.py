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
"""Offline smoke tests for `app/agent_engine_app.py` (Task 11).

Everything here must run with **no GOOGLE_API_KEY / GCP credentials at
all** — that's the whole point of `_ensure_offline_safe_vertexai_init()`
in `app.agent_engine_app`. We deliberately do NOT call
`agent_runtime.async_stream_query(...)` anywhere in this file: that method
makes a real model call and is out of scope for this offline-only test
(golden-path model behavior is covered by `make eval` / `make eval-idle`,
which are not part of `make test` / CI — see `tests/eval/evalsets/README.md`).
"""

from __future__ import annotations

import pytest

from app.agent_engine_app import AgentEngineApp, Feedback, agent_runtime


@pytest.fixture(autouse=True)
def _offline_agent_runtime(monkeypatch: pytest.MonkeyPatch) -> None:
    """Ensure every test in this file runs in strict offline mode without GCP credentials."""
    monkeypatch.delenv("GOOGLE_CLOUD_PROJECT", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    monkeypatch.setenv("INTEGRATION_TEST", "TRUE")


def test_agent_runtime_module_imports_and_constructs_without_credentials() -> None:
    """Importing `app.agent_engine_app` must never require GCP credentials.

    This module-level import already happened by the time this test file
    was collected; asserting on the resulting singleton mainly documents
    the contract and guards against a future regression that reintroduces
    an eager `vertexai.init()`/credential check at import time.
    """
    assert isinstance(agent_runtime, AgentEngineApp)


def test_set_up_does_not_raise_without_gcp_credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    """`set_up()` must be safe to call locally with no `GOOGLE_CLOUD_PROJECT`.

    `app.utils.telemetry.setup_telemetry()` documents this exact offline
    fallback (falls back to `logging.basicConfig` and returns `False`
    rather than raising), and `AgentEngineApp.set_up()` is written to
    tolerate that: it never lets a failed Cloud Logging client attachment
    propagate. This is the same guarantee Agent Runtime relies on when it
    calls `set_up()` once per deployed instance.
    """
    monkeypatch.delenv("GOOGLE_CLOUD_PROJECT", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    monkeypatch.setenv("INTEGRATION_TEST", "TRUE")

    agent_runtime.set_up()

    assert agent_runtime.logger is not None


def test_register_operations_includes_register_feedback() -> None:
    operations = agent_runtime.register_operations()
    assert "register_feedback" in operations[""]


def test_register_feedback_accepts_a_valid_payload() -> None:
    agent_runtime.set_up()
    agent_runtime.register_feedback(
        {"score": 5, "text": "Great trip planning!", "user_id": "user-1", "session_id": "sess-1"}
    )


def test_register_feedback_rejects_a_non_numeric_score() -> None:
    with pytest.raises(ValueError, match="score"):
        agent_runtime.register_feedback({"score": "not-a-number"})


def test_register_feedback_rejects_a_missing_score() -> None:
    with pytest.raises(ValueError, match="score"):
        agent_runtime.register_feedback({"text": "no score field"})


class TestFeedback:
    """`Feedback.model_validate`/`model_dump` — pure Python, no I/O."""

    def test_model_validate_accepts_int_score(self) -> None:
        feedback = Feedback.model_validate({"score": 4})
        assert feedback.model_dump()["score"] == 4

    def test_model_validate_accepts_float_score(self) -> None:
        feedback = Feedback.model_validate({"score": 3.5})
        assert feedback.model_dump()["score"] == 3.5

    def test_model_validate_defaults_optional_fields(self) -> None:
        feedback = Feedback.model_validate({"score": 1})
        dumped = feedback.model_dump()
        assert dumped["text"] == ""
        assert dumped["user_id"] == ""
        assert dumped["session_id"] == ""
        assert dumped["log_type"] == "feedback"
        assert dumped["service_name"] == "safari-onboarding"

    def test_model_validate_rejects_bool_score(self) -> None:
        """`bool` is an `int` subclass in Python — must be explicitly excluded."""
        with pytest.raises(ValueError, match="score"):
            Feedback.model_validate({"score": True})

    def test_model_validate_rejects_missing_score(self) -> None:
        with pytest.raises(ValueError, match="score"):
            Feedback.model_validate({})

    def test_model_validate_rejects_string_score(self) -> None:
        with pytest.raises(ValueError, match="score"):
            Feedback.model_validate({"score": "5"})
