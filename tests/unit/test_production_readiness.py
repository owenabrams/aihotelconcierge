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
"""Production configuration validation tests."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.settings import Settings, production_configuration_errors


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"AUTH_DISABLED": True}, "AUTH_DISABLED must be false"),
        ({"INTERNAL_API_TOKEN": ""}, "INTERNAL_API_TOKEN must contain a real value"),
        ({"INTERNAL_API_TOKEN": "REPLACE_ME"}, "INTERNAL_API_TOKEN must contain a real value"),
        ({"PROPOSAL_TOKEN_SECRET": ""}, "PROPOSAL_TOKEN_SECRET must contain a real value"),
        ({"PROPOSAL_TOKEN_SECRET": "REPLACE_ME"}, "PROPOSAL_TOKEN_SECRET must contain a real value"),
        ({"ARTIFACTS_BUCKET": None}, "ARTIFACTS_BUCKET must be set"),
        ({"MEDIA_PROVIDER": "local"}, "MEDIA_PROVIDER must be 'gcs'"),
        ({"MEDIA_BUCKET": ""}, "MEDIA_BUCKET must be set"),
        ({"EMAIL_PROVIDER": "console"}, "EMAIL_PROVIDER must be 'resend' or 'sendgrid'"),
        ({"RESEND_FROM_EMAIL": None}, "RESEND_FROM_EMAIL must be set"),
        ({"RESEND_API_KEY": "REPLACE_ME"}, "RESEND_API_KEY must contain a real value"),
    ],
)
def test_production_settings_fail_fast_for_unsafe_or_incomplete_config(
    overrides: dict[str, object], message: str
) -> None:
    settings = {
        "ENVIRONMENT": "production",
        "AUTH_DISABLED": False,
        "INTERNAL_API_TOKEN": "internal-token",
        "PROPOSAL_TOKEN_SECRET": "proposal-token-secret",
        "ARTIFACTS_BUCKET": "safari-artifacts",
        "MEDIA_PROVIDER": "gcs",
        "MEDIA_BUCKET": "safari-media",
        "EMAIL_PROVIDER": "resend",
        "RESEND_FROM_EMAIL": "Safari Onboarding <onboarding@example.com>",
        "RESEND_API_KEY": "re_live_test",
        "_env_file": None,
    }
    settings.update(overrides)

    with pytest.raises(ValidationError, match=message):
        Settings(**settings)


def test_cloud_run_is_treated_as_production(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("K_SERVICE", "safari-onboarding")

    with pytest.raises(ValidationError, match="AUTH_DISABLED must be false"):
        Settings(AUTH_DISABLED=True, _env_file=None)


def test_local_defaults_remain_valid() -> None:
    settings = Settings(_env_file=None)

    assert production_configuration_errors(settings) == []


def test_complete_production_settings_are_valid() -> None:
    settings = Settings(
        ENVIRONMENT="production",
        AUTH_DISABLED=False,
        INTERNAL_API_TOKEN="internal-token",
        PROPOSAL_TOKEN_SECRET="proposal-token-secret",
        ARTIFACTS_BUCKET="safari-artifacts",
        MEDIA_PROVIDER="gcs",
        MEDIA_BUCKET="safari-media",
        EMAIL_PROVIDER="resend",
        RESEND_FROM_EMAIL="Safari Onboarding <onboarding@example.com>",
        RESEND_API_KEY="re_live_test",
        _env_file=None,
    )

    assert production_configuration_errors(settings) == []
