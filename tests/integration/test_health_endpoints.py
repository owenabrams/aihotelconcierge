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
"""Health and readiness endpoint contracts."""

from __future__ import annotations

import httpx
import pytest


@pytest.mark.asyncio
async def test_health_and_ready_aliases_are_public_and_side_effect_free(
    api_client: httpx.AsyncClient,
) -> None:
    for path in ("/health", "/healthz"):
        response = await api_client.get(path)
        assert response.status_code == 200
        assert response.json() == {"status": "ok"}

    for path in ("/ready", "/readyz"):
        response = await api_client.get(path)
        assert response.status_code == 200
        assert response.json()["status"] == "ok"
        assert response.json()["dependencies"] == {
            "database": "ok",
            "auth": "bypassed",
            "sender": "configured",
            "artifacts": "configured",
            "media": "configured",
            "configuration": "ok",
        }


@pytest.mark.asyncio
async def test_ready_returns_503_for_failed_capability(
    api_client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    import app.fast_api_app as fast_api_app_module

    def invalid_sender_configuration(*_args) -> None:
        raise ValueError("test sender is unavailable")

    monkeypatch.setattr(
        fast_api_app_module, "validate_email_configuration", invalid_sender_configuration
    )
    for path in ("/ready", "/readyz"):
        response = await api_client.get(path)
        assert response.status_code == 503
        assert response.json()["status"] == "error"
        assert response.json()["dependencies"]["sender"] == "error"
