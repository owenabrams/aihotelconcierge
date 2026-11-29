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
"""Unit tests for `app/settings.py::public_base_url_misconfigured`.

Covers the runtime safety-net for a real production-readiness gap: a
deployed process (`GOOGLE_CLOUD_PROJECT` set) that is still emitting
proposal/accept/ops links built from the localhost `PUBLIC_BASE_URL`
default. `deployment/deploy_cloud_run.sh` already documents re-deploying
with `PUBLIC_BASE_URL=<service-url>`, but nothing previously caught the case
where that step is skipped.
"""

from __future__ import annotations

from app.settings import Settings, public_base_url_misconfigured


def test_local_dev_default_is_never_flagged_without_gcp_project() -> None:
    """Plain `make dev` (no GOOGLE_CLOUD_PROJECT) must never warn -- localhost
    is the correct, intended value there."""
    settings = Settings(GOOGLE_CLOUD_PROJECT=None, PUBLIC_BASE_URL="http://localhost:8000", _env_file=None)
    assert public_base_url_misconfigured(settings) is None


def test_deployed_with_default_localhost_url_is_flagged() -> None:
    settings = Settings(
        GOOGLE_CLOUD_PROJECT="my-safari-project",
        PUBLIC_BASE_URL="http://localhost:8000",
        _env_file=None,
    )
    warning = public_base_url_misconfigured(settings)
    assert warning is not None
    assert "my-safari-project" in warning
    assert "PUBLIC_BASE_URL" in warning


def test_warning_message_points_admin_at_self_service_fix() -> None:
    """The warning must be actionable: it should explicitly tell the admin
    they can fix this themselves, right now, without a redeploy, via
    Company Settings > "Public base URL" -- this is the one reliable
    self-service fix since Cloud Run doesn't expose its own URL to the
    running container."""
    settings = Settings(
        GOOGLE_CLOUD_PROJECT="my-safari-project",
        PUBLIC_BASE_URL="http://localhost:8000",
        _env_file=None,
    )
    warning = public_base_url_misconfigured(settings)
    assert warning is not None
    assert "Company Settings" in warning
    assert "Public base URL" in warning
    assert "without a redeploy" in warning.lower() or "no restart" in warning.lower()


def test_deployed_with_127_0_0_1_is_flagged() -> None:
    settings = Settings(
        GOOGLE_CLOUD_PROJECT="my-safari-project",
        PUBLIC_BASE_URL="http://127.0.0.1:8000",
        _env_file=None,
    )
    assert public_base_url_misconfigured(settings) is not None


def test_deployed_with_real_service_url_is_not_flagged() -> None:
    settings = Settings(
        GOOGLE_CLOUD_PROJECT="my-safari-project",
        PUBLIC_BASE_URL="https://safari-onboarding-abc123-uc.a.run.app",
        _env_file=None,
    )
    assert public_base_url_misconfigured(settings) is None
