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
"""Cloud Tasks memoir queue adapter tests.

The real ``google.cloud.tasks_v2.CloudTasksClient`` is never constructed here:
a fake client is injected so the tests run without GCP credentials and verify
the exact ``create_task`` request the adapter builds.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest

from app.adapters.task_queue import UnconfiguredMemoirTaskQueue
from app.db import CaseRepository, create_all_tables, get_session_factory
from app.memoir_jobs import record_enqueue_result
from app.settings import Settings
from app.state_schema import ClientProfile, SafariCase
from app.story_models import MemoirJobORM
from app.tasks.cloud_tasks import CloudTasksMemoirQueue, build_memoir_task_queue


class FakeCloudTasksClient:
    """Records ``create_task`` requests instead of calling the Cloud Tasks API."""

    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.parent: str | None = None
        self.task: dict | None = None

    def create_task(self, *, request: dict) -> dict:  # noqa: ARG002 - fake
        if self.fail:
            raise RuntimeError("cloud tasks unreachable")
        self.parent = request["parent"]
        self.task = request["task"]
        return {"name": request["task"]["name"]}


def _configured_settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "CLOUD_TASKS_QUEUE_PATH": "projects/acme/locations/us-central1/queues/memoir-worker",
        "CLOUD_TASKS_PROJECT": "acme",
        "CLOUD_TASKS_REGION": "us-central1",
        "CLOUD_TASKS_SERVICE_ACCOUNT_EMAIL": "safari-web@acme.iam.gserviceaccount.com",
        "MEMOIR_WORKER_AUDIENCE": "https://safari-onboarding-abc-uc.a.run.app",
        "PUBLIC_BASE_URL": "https://safari-onboarding-abc-uc.a.run.app",
    }
    values.update(overrides)
    return Settings(**values)


async def test_factory_unconfigured_returns_fallback() -> None:
    queue = build_memoir_task_queue(Settings(CLOUD_TASKS_QUEUE_PATH=None))
    assert isinstance(queue, UnconfiguredMemoirTaskQueue)
    with pytest.raises(RuntimeError, match="not configured"):
        await queue.enqueue_memoir("job-1")


def test_factory_configured_returns_cloud_tasks() -> None:
    queue = build_memoir_task_queue(_configured_settings())
    assert isinstance(queue, CloudTasksMemoirQueue)


async def test_enqueue_builds_task_with_correct_audience_url_and_name() -> None:
    client = FakeCloudTasksClient()
    queue = CloudTasksMemoirQueue(_configured_settings(), client=client)

    await queue.enqueue_memoir("job-123")

    assert client.parent == "projects/acme/locations/us-central1/queues/memoir-worker"
    assert client.task is not None
    assert client.task["name"] == (
        "projects/acme/locations/us-central1/queues/memoir-worker/tasks/memoir-job-123"
    )
    http_request = client.task["http_request"]
    assert http_request["http_method"] == "POST"
    assert http_request["url"] == (
        "https://safari-onboarding-abc-uc.a.run.app/internal/memoir/jobs/job-123/run"
    )
    assert http_request["oidc_token"] == {
        "service_account_email": "safari-web@acme.iam.gserviceaccount.com",
        "audience": "https://safari-onboarding-abc-uc.a.run.app",
    }


async def test_bare_queue_name_resolves_against_project_and_region() -> None:
    client = FakeCloudTasksClient()
    queue = CloudTasksMemoirQueue(
        _configured_settings(CLOUD_TASKS_QUEUE_PATH="memoir-worker"), client=client
    )

    await queue.enqueue_memoir("job-9")

    assert client.parent == "projects/acme/locations/us-central1/queues/memoir-worker"
    assert (client.task or {})["name"].endswith("/tasks/memoir-job-9")


async def test_enqueue_failure_raises_runtime_error_for_db_fallback() -> None:
    client = FakeCloudTasksClient(fail=True)
    queue = CloudTasksMemoirQueue(_configured_settings(), client=client)

    with pytest.raises(RuntimeError, match="Cloud Tasks memoir enqueue failed"):
        await queue.enqueue_memoir("job-1")


async def test_missing_oidc_service_account_is_fail_closed() -> None:
    client = FakeCloudTasksClient()
    queue = CloudTasksMemoirQueue(
        _configured_settings(CLOUD_TASKS_SERVICE_ACCOUNT_EMAIL=None), client=client
    )

    with pytest.raises(RuntimeError, match="CLOUD_TASKS_SERVICE_ACCOUNT_EMAIL"):
        await queue.enqueue_memoir("job-1")
    assert client.task is None


async def test_missing_memoir_worker_audience_is_fail_closed() -> None:
    client = FakeCloudTasksClient()
    queue = CloudTasksMemoirQueue(_configured_settings(MEMOIR_WORKER_AUDIENCE=None), client=client)

    with pytest.raises(RuntimeError, match="MEMOIR_WORKER_AUDIENCE"):
        await queue.enqueue_memoir("job-1")
    assert client.task is None


@pytest.fixture
async def db_url(tmp_path) -> str:
    path = tmp_path / f"cloud_tasks_{uuid.uuid4().hex}.db"
    url = f"sqlite+aiosqlite:///{path}"
    await create_all_tables(url)
    return url


async def _job_id(db_url: str) -> str:
    factory = get_session_factory(db_url)
    async with factory() as session:
        case = SafariCase(user_id="cloud-tasks-user", client=ClientProfile(email="t@example.com"))
        await CaseRepository(session).create(case)
        job = MemoirJobORM(
            case_id=case.id,
            source_revision="r" * 64,
            source_snapshot={"schema_version": 1},
            request_key="case:req",
        )
        session.add(job)
        await session.flush()
        await session.commit()
        return job.id


async def test_record_enqueue_result_delivered_clears_next_attempt(db_url: str) -> None:
    job_id = await _job_id(db_url)
    factory = get_session_factory(db_url)

    async with factory() as session:
        await record_enqueue_result(session, job_id, delivered=True)
        await session.commit()
        job = await session.get(MemoirJobORM, job_id)
        assert job.enqueue_attempt_count == 1
        assert job.next_attempt_at is None


async def test_record_enqueue_result_miss_schedules_retry(db_url: str) -> None:
    job_id = await _job_id(db_url)
    factory = get_session_factory(db_url)

    before = datetime.now(timezone.utc).replace(tzinfo=None)
    async with factory() as session:
        await record_enqueue_result(session, job_id, delivered=False)
        await session.commit()
        job = await session.get(MemoirJobORM, job_id)
        assert job.enqueue_attempt_count == 1
        assert job.next_attempt_at is not None
        assert job.next_attempt_at >= before
        assert job.next_attempt_at <= (datetime.now(timezone.utc) + timedelta(seconds=300)).replace(
            tzinfo=None
        )


async def test_record_enqueue_result_ignores_terminal_jobs(db_url: str) -> None:
    job_id = await _job_id(db_url)
    factory = get_session_factory(db_url)

    async with factory() as session:
        job = await session.get(MemoirJobORM, job_id)
        job.status = "succeeded"
        await session.commit()
        await record_enqueue_result(session, job_id, delivered=False)
        await session.commit()
        reloaded = await session.get(MemoirJobORM, job_id)
        assert reloaded.enqueue_attempt_count == 0
