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
"""`AgentEngineApp(AdkApp)` — Vertex AI Agent Runtime wrapper for the Safari
Coordinator agent graph (plan §2.11, Task 11).

Ported from the new-hire-onboarding sample's `app/agent_runtime_app.py`
(`AdkApp` from `vertexai.agent_engines.templates.adk`), adapted to this
project's `app.settings.get_settings()` config surface and
`app.utils.telemetry.setup_telemetry()` (rather than calling the Cloud Trace
/ Cloud Logging wiring inline). `agents-cli deploy` (and `deployment/
deploy_agent_engine.sh`, Task 12) discover the module-level `agent_runtime`
instance below and upload it to Vertex AI Agent Engine.

**Must import offline, with no GCP credentials.** Constructing the base
`AdkApp` (below) unconditionally reads
`aiplatform.initializer.global_config.project`, which itself calls
`google.auth.default()` if no project/api_key is configured — and that
raises `GoogleAuthError` in an environment with no Application Default
Credentials. `_ensure_offline_safe_vertexai_init()` guards against this: it
probes that same property first and only touches `vertexai.init()` when
the probe fails, and then only with a throwaway `AnonymousCredentials()` +
placeholder project — purely so `AdkApp.__init__` doesn't raise. It never
talks to the network and never overrides real credentials/project when
they *are* present. Real Cloud Trace/Logging setup, and the real
`vertexai.init()` a deployed instance needs, stay deferred to `set_up()`,
which Agent Runtime calls once per deployed instance (and which
`tests/integration/test_agent_runtime_app.py` calls directly, guarded, in
CI). `artifact_service_builder` is a **lazy callable** (per the `AdkApp`
constructor contract) so constructing `GcsArtifactService` — which itself
talks to GCS — never runs at import time either.
"""

from __future__ import annotations

import logging
from typing import Any

from google.adk.artifacts import GcsArtifactService, InMemoryArtifactService
from vertexai.agent_engines.templates.adk import AdkApp

from app.safari_coordinator.agent import app as adk_app
from app.settings import get_settings
from app.utils.telemetry import setup_telemetry

logger = logging.getLogger(__name__)


def _ensure_offline_safe_vertexai_init() -> None:
    """Make `AdkApp.__init__` safe to run with no GCP credentials at all.

    `AdkApp.__init__` (the base class constructed below) unconditionally
    reads `google.cloud.aiplatform.initializer.global_config.project`, which
    itself calls `google.auth.default()` whenever no project/api_key has
    been configured yet. In an environment with no Application Default
    Credentials, no `GOOGLE_API_KEY`, and no prior `vertexai.init()` call
    (e.g. this sandbox, or a bare `pip install && python -c "import
    app.agent_engine_app"` sanity check), reading that property raises
    `google.auth.exceptions.GoogleAuthError` — before we ever reach
    `set_up()` — which would violate this module's "must import offline
    without GCP credentials" contract.

    Rather than re-deriving all the ways credentials/an api_key/ADC could
    already be configured, we just probe the exact property `AdkApp`
    reads: if it resolves without error, real credentials (or a real
    project/api_key someone already configured via `vertexai.init()`) are
    present, and we leave everything untouched — the real `vertexai.init()`
    inside `set_up()` still runs normally later. Only if that probe raises
    do we fall back to a throwaway `AnonymousCredentials()` + placeholder
    project, solely to satisfy `AdkApp.__init__`'s precondition — this
    never talks to the network and is overwritten by the real
    `vertexai.init()` call inside `set_up()` once the app is actually
    deployed/run.
    """
    from google.cloud.aiplatform import initializer

    try:
        initializer.global_config.project  # noqa: B018 - probing for side-effecting failure
        return
    except Exception:  # noqa: BLE001 - any failure here means "not configured"
        pass

    import vertexai
    from google.auth.credentials import AnonymousCredentials

    settings = get_settings()
    logger.info(
        "app.agent_engine_app: no usable GCP project/credentials found — "
        "initializing vertexai with a throwaway anonymous credential so "
        "this module can import offline."
    )
    # Deliberately does NOT pass `settings.GOOGLE_CLOUD_LOCATION` through here.
    # This branch exists solely to satisfy `AdkApp.__init__`'s precondition
    # with a throwaway anonymous credential — it never talks to the network,
    # and is overwritten by the real `vertexai.init()` inside `set_up()` once
    # actually deployed. But `vertexai.init()` still eagerly *validates* the
    # `location` argument against the fixed set of real Vertex AI regions
    # regardless of whether the credential is real. If `GOOGLE_CLOUD_LOCATION`
    # has been set to a value that is not a valid Vertex AI region (e.g. a
    # typo, or a region string valid for some other GCP product but not
    # Vertex AI), this "offline-safe" import path would itself raise
    # `ValueError: Unsupported region for Vertex AI ...` — breaking the "must
    # import offline" contract for exactly the wrong reason (the value isn't
    # even used to talk to anything real here). Hard-code a known-valid
    # placeholder region for this throwaway init only.
    vertexai.init(
        project=settings.GOOGLE_CLOUD_PROJECT or "offline-import-placeholder",
        location="us-central1",
        credentials=AnonymousCredentials(),
    )


class Feedback:
    """Represents feedback for a conversation.

    Deliberately a tiny, dependency-free stand-in for the new-hire sample's
    `app_utils.typing.Feedback` pydantic model (this project has no
    `app_utils` package): a `score` (numeric) is required, everything else
    has a sensible default. `model_validate`/`model_dump` are implemented
    directly (rather than pulling in pydantic here) so `register_feedback`
    below can validate/normalize a raw feedback dict the same way the
    sample's pydantic model does, including raising `ValueError` on a
    non-numeric `score`.
    """

    def __init__(
        self,
        score: int | float,
        text: str = "",
        user_id: str = "",
        session_id: str = "",
    ) -> None:
        self.score = score
        self.text = text
        self.log_type = "feedback"
        self.service_name = "safari-onboarding"
        self.user_id = user_id
        self.session_id = session_id

    @classmethod
    def model_validate(cls, feedback: dict[str, Any]) -> "Feedback":
        """Validate a raw feedback payload, raising `ValueError` on bad input."""
        score = feedback.get("score")
        if not isinstance(score, (int, float)) or isinstance(score, bool):
            raise ValueError(f"feedback['score'] must be numeric, got: {score!r}")
        return cls(
            score=score,
            text=feedback.get("text") or "",
            user_id=feedback.get("user_id", ""),
            session_id=feedback.get("session_id", ""),
        )

    def model_dump(self) -> dict[str, Any]:
        return {
            "score": self.score,
            "text": self.text,
            "log_type": self.log_type,
            "service_name": self.service_name,
            "user_id": self.user_id,
            "session_id": self.session_id,
        }


class AgentEngineApp(AdkApp):
    """`AdkApp` subclass wiring Vertex AI init, telemetry, and feedback logging.

    Public surface mirrors the new-hire-onboarding sample's
    `AgentEngineApp` as closely as this project's settings/telemetry modules
    allow: `set_up()`, `register_feedback()`, `register_operations()`.
    """

    def project_id(self) -> str | None:
        """Return project ID without making blocking remote calls if unavailable."""
        project = self._tmpl_attrs.get("project")
        if not project or project == "offline-import-placeholder":
            return project
        try:
            return super().project_id()
        except Exception:
            return project

    def set_up(self) -> None:
        """Initialize telemetry/logging, then defer to `AdkApp.set_up()`.

        Called once per deployed Agent Runtime instance (and directly, with
        `INTEGRATION_TEST=TRUE`, by the offline smoke test). Cloud
        Trace/Logging setup is best-effort and never raises — see
        `app.utils.telemetry.setup_telemetry()`'s offline fallback — so this
        method is safe to call locally with no `GOOGLE_CLOUD_PROJECT` set.
        """
        telemetry_enabled = setup_telemetry()
        try:
            super().set_up()
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "AgentEngineApp.set_up: AdkApp.set_up encountered error (%s) — continuing with offline fallback.",
                exc,
            )

        logging.basicConfig(level=logging.INFO)
        self.logger: logging.Logger | Any = logging.getLogger(__name__)
        if telemetry_enabled:
            try:
                from google.cloud import logging as google_cloud_logging

                logging_client = google_cloud_logging.Client()
                self.logger = logging_client.logger(__name__)
            except Exception as exc:  # noqa: BLE001 - feedback logging must never crash set_up
                logger.warning(
                    "AgentEngineApp.set_up: could not attach a Cloud Logging "
                    "logger (%s) — register_feedback will log locally instead.",
                    exc,
                )

    def register_feedback(self, feedback: dict[str, Any]) -> None:
        """Validate and log a feedback payload (`score`, `text`, `user_id`, `session_id`).

        Raises:
            ValueError: if `feedback['score']` is missing or non-numeric.
        """
        feedback_obj = Feedback.model_validate(feedback)
        log_struct = getattr(self.logger, "log_struct", None)
        if callable(log_struct):
            try:
                log_struct(feedback_obj.model_dump(), severity="INFO")
                return
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "AgentEngineApp.register_feedback: remote log_struct failed (%s) — falling back to local logger",
                    exc,
                )
        self.logger.info("feedback: %s", feedback_obj.model_dump())

    def register_operations(self) -> dict[str, list[str]]:
        """Register `register_feedback` alongside the base `AdkApp` operations."""
        operations = super().register_operations()
        operations[""] = [*operations.get("", []), "register_feedback"]
        return operations


def _artifact_service_builder() -> GcsArtifactService | InMemoryArtifactService:
    """Build the artifact service lazily: GCS if `ARTIFACTS_BUCKET` is set, else in-memory.

    Deferred to a callable (rather than constructed eagerly at module import
    time) per the `AdkApp(artifact_service_builder=...)` contract, so
    importing this module never needs GCS credentials even when
    `ARTIFACTS_BUCKET` happens to be set in the environment.
    """
    bucket_name = get_settings().ARTIFACTS_BUCKET
    if bucket_name:
        return GcsArtifactService(bucket_name=bucket_name)
    return InMemoryArtifactService()


_ensure_offline_safe_vertexai_init()

agent_runtime = AgentEngineApp(
    app=adk_app,
    artifact_service_builder=_artifact_service_builder,
)
"""Module-level Agent Runtime app, discovered by `agents-cli deploy` /
`deployment/deploy_agent_engine.sh` (Task 12)."""


__all__ = ["AgentEngineApp", "Feedback", "agent_runtime"]
