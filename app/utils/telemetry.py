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
"""OpenTelemetry setup: Cloud Trace exporter + FastAPI instrumentation + Cloud Logging.

Ported from the new-hire-onboarding sample's `app/app_utils/telemetry.py`,
adapted for the `safari-onboarding` service namespace and extended with the
actual OTel wiring (TracerProvider -> Cloud Trace exporter, FastAPI
auto-instrumentation, google-cloud-logging) called for by plan §1/§2.15.

Local dev must work fully offline: when `GOOGLE_CLOUD_PROJECT` is not set (or
the Cloud Trace/Logging libraries are unavailable), `setup_telemetry()` falls
back to a no-op / plain console-logging configuration instead of raising.
"""

from __future__ import annotations

import logging
import os

logger = logging.getLogger(__name__)

SERVICE_NAMESPACE = "safari-onboarding"


def setup_telemetry(app: object | None = None) -> bool:
    """Configure OpenTelemetry tracing + Cloud Logging for the current process.

    Args:
        app: optional FastAPI application instance to instrument with
            `FastAPIInstrumentor`. If omitted, only the TracerProvider /
            exporter / logging client are configured (agent-runtime side has
            no FastAPI app to instrument).

    Returns:
        True if Cloud Trace/Logging were wired up, False if the function
        fell back to the local, offline no-op configuration.
    """
    project_id = os.environ.get("GOOGLE_CLOUD_PROJECT")
    if not project_id:
        logging.basicConfig(level=logging.INFO)
        logger.info(
            "setup_telemetry: GOOGLE_CLOUD_PROJECT not set — using local console "
            "logging, no Cloud Trace export (offline dev mode)."
        )
        return False

    try:
        _configure_cloud_trace(project_id)
        disable_cloud_logging = os.environ.get("DISABLE_CLOUD_LOGGING", "").strip().lower() in (
            "true",
            "1",
            "yes",
        )
        if not disable_cloud_logging:
            _configure_cloud_logging()
        if app is not None:
            _instrument_fastapi(app)
    except Exception as exc:  # noqa: BLE001 - telemetry must never crash the app
        logging.basicConfig(level=logging.INFO)
        logger.warning(
            "setup_telemetry: failed to configure Cloud Trace/Logging (%s) — "
            "falling back to local console logging.",
            exc,
        )
        return False

    return True


def _configure_cloud_trace(project_id: str) -> None:
    """Wire a TracerProvider with a BatchSpanProcessor exporting to Cloud Trace."""
    from opentelemetry import trace
    from opentelemetry.exporter.cloud_trace import CloudTraceSpanExporter
    from opentelemetry.sdk.resources import SERVICE_NAME, Resource
    from opentelemetry.sdk.resources import SERVICE_NAMESPACE as OTEL_SERVICE_NAMESPACE
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    resource = Resource.create(
        {
            SERVICE_NAME: "safari-onboarding",
            OTEL_SERVICE_NAMESPACE: SERVICE_NAMESPACE,
        }
    )
    provider = TracerProvider(resource=resource)
    exporter = CloudTraceSpanExporter(project_id=project_id)
    provider.add_span_processor(BatchSpanProcessor(exporter))
    trace.set_tracer_provider(provider)


def _configure_cloud_logging() -> None:
    """Attach a Cloud Logging handler so structured logs flow to Cloud Logging."""
    from google.cloud import logging as google_cloud_logging

    client = google_cloud_logging.Client()
    client.setup_logging(log_level=logging.INFO)


def _instrument_fastapi(app: object) -> None:
    """Auto-instrument a FastAPI app so every request gets a trace span."""
    from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

    FastAPIInstrumentor.instrument_app(app)
