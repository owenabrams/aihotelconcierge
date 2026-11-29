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
"""Google Cloud Tasks adapter for durable memoir worker delivery.

When configured, memoir admission enqueues a Cloud Tasks ``HttpRequest`` that
Cloud Tasks delivers to the in-service worker endpoint
``POST /internal/memoir/jobs/{job_id}/run``. The worker authenticates the
delivery with the ``X-CloudTasks-TaskName`` header (added automatically by
Cloud Tasks) plus an OIDC bearer token minted for
``settings.MEMOIR_WORKER_AUDIENCE``.

When unconfigured (no queue path/project/region — local dev and tests),
``build_memoir_task_queue`` returns the existing
``UnconfiguredMemoirTaskQueue`` so the durable DB-claim polling fallback is
unchanged. A failed or lost Cloud Tasks enqueue is likewise recoverable by that
same fallback (at-least-once): the queue's ``enqueue_memoir`` raises
``RuntimeError`` and the caller records the miss via
``record_enqueue_result(delivered=False)``.

The ``google.cloud.tasks_v2`` import is kept inside ``_get_client`` so the
dependency stays optional (matching ``app/embeddings.py``).
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from app.adapters.task_queue import MemoirTaskQueue, UnconfiguredMemoirTaskQueue
from app.settings import Settings

logger = logging.getLogger(__name__)

_WORKER_ROUTE_TEMPLATE = "/internal/memoir/jobs/{job_id}/run"


def cloud_tasks_configured(settings: Settings) -> bool:
    """Return whether every required Cloud Tasks setting is present."""
    return bool(
        settings.CLOUD_TASKS_QUEUE_PATH
        and settings.CLOUD_TASKS_PROJECT
        and settings.CLOUD_TASKS_REGION
    )


def _queue_name(settings: Settings) -> str:
    """Return the queue name portion of ``CLOUD_TASKS_QUEUE_PATH``."""
    path = (settings.CLOUD_TASKS_QUEUE_PATH or "").strip().rstrip("/")
    if path.startswith("projects/"):
        return path.rsplit("/queues/", 1)[-1]
    return path


def _queue_resource(settings: Settings) -> str:
    """Return the full Cloud Tasks queue resource name used as the task parent."""
    path = (settings.CLOUD_TASKS_QUEUE_PATH or "").strip().rstrip("/")
    if path.startswith("projects/"):
        return path
    project = settings.CLOUD_TASKS_PROJECT
    region = settings.CLOUD_TASKS_REGION
    return f"projects/{project}/locations/{region}/queues/{path}"


def _worker_url(settings: Settings, job_id: str) -> str:
    """Build the raw HTTP target URL for the worker endpoint."""
    base = (settings.PUBLIC_BASE_URL or "").rstrip("/")
    return f"{base}{_WORKER_ROUTE_TEMPLATE.format(job_id=job_id)}"


class CloudTasksMemoirQueue:
    """Enqueue ``POST /internal/memoir/jobs/{job_id}/run`` as a Cloud Tasks task."""

    def __init__(self, settings: Settings, *, client: Any = None) -> None:
        self._settings = settings
        self._client = client

    def _get_client(self) -> Any:
        if self._client is None:
            from google.cloud import tasks_v2  # type: ignore[attr-defined]  # optional dep

            endpoint = f"{self._settings.CLOUD_TASKS_REGION}-cloudtasks.googleapis.com"
            self._client = tasks_v2.CloudTasksClient(
                client_options={"api_endpoint": endpoint}
            )
        return self._client

    def _build_task(self, job_id: str) -> dict[str, Any]:
        settings = self._settings
        audience = settings.MEMOIR_WORKER_AUDIENCE
        if not audience:
            raise RuntimeError(
                "MEMOIR_WORKER_AUDIENCE is required for Cloud Tasks memoir delivery"
            )
        service_account_email = settings.CLOUD_TASKS_SERVICE_ACCOUNT_EMAIL
        if not service_account_email:
            raise RuntimeError(
                "CLOUD_TASKS_SERVICE_ACCOUNT_EMAIL is required to mint the OIDC token"
            )
        task_id = f"memoir-{job_id}"
        return {
            "name": f"{_queue_resource(settings)}/tasks/{task_id}",
            "http_request": {
                "http_method": "POST",
                "url": _worker_url(settings, job_id),
                "oidc_token": {
                    "service_account_email": service_account_email,
                    "audience": audience,
                },
                # X-CloudTasks-TaskName / -QueueName / -TaskRetryCount are
                # added by the Cloud Tasks service itself on delivery; do not
                # set them here (they are reserved and would be overwritten).
            },
        }

    def _enqueue_sync(self, job_id: str) -> None:
        task = self._build_task(job_id)
        self._get_client().create_task(
            request={"parent": _queue_resource(self._settings), "task": task}
        )

    async def enqueue_memoir(self, job_id: str) -> None:
        """Enqueue one job for durable worker delivery.

        Raises ``RuntimeError`` on any delivery failure (including missing
        configuration) so the caller records the miss and the DB polling
        fallback later redelivers the still-queued row.
        """
        try:
            await asyncio.to_thread(self._enqueue_sync, job_id)
        except Exception as exc:  # noqa: BLE001 - translate to the delivery contract
            logger.warning("Cloud Tasks memoir enqueue failed for %s: %s", job_id, exc)
            raise RuntimeError(f"Cloud Tasks memoir enqueue failed for {job_id}: {exc}") from exc


def build_memoir_task_queue(settings: Settings) -> MemoirTaskQueue:
    """Return the configured memoir task queue, or the fail-closed fallback."""
    if cloud_tasks_configured(settings):
        return CloudTasksMemoirQueue(settings)
    return UnconfiguredMemoirTaskQueue()
