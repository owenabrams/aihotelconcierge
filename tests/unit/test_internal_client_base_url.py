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
"""Unit tests for `app.tools._internal_client`'s default internal API base URL.

Covers a real live-prod bug found while smoke-testing chat after the
ToolContext/AsyncSession fixes: every `app.tools.*` module calls the FastAPI
app's own `/internal/*` routes over loopback HTTP via `internal_request()`.
`DEFAULT_INTERNAL_API_BASE` used to be hardcoded to
`"http://localhost:8000"` (matching the port `make dev`/README use locally),
but the Dockerfile's `CMD` binds uvicorn to `$PORT` at runtime (Cloud Run
injects its own value, defaulting to 8080 in the Dockerfile's own `ENV
PORT=8080` for local/manual container runs) — so on Cloud Run every
internal-API-backed tool (`capture_lead`, `generate_proposal`,
`lodge_availability`'s sibling tools, etc.) failed with
`httpx.ConnectError: All connection attempts failed`, because the container
was actually listening on a different port than the tools were calling.
This is exactly the kind of gap `INTERNAL_API_BASE` (an explicit override)
was meant to cover, but nothing set it in `deployment/deploy_cloud_run.sh`,
so the wrong hardcoded default silently won.

The fix makes the default track `$PORT` (the same env var uvicorn is
launched with) so it always matches in both environments without requiring
an explicit `INTERNAL_API_BASE`/`--set-env-vars` change.
"""

from __future__ import annotations

import importlib


def test_default_internal_api_base_tracks_port_env_var(monkeypatch):
    """No PORT set (e.g. local `make dev`) -> falls back to the classic 8000."""
    monkeypatch.delenv("PORT", raising=False)
    import app.tools._internal_client as internal_client

    importlib.reload(internal_client)
    try:
        assert internal_client.DEFAULT_INTERNAL_API_BASE == "http://localhost:8000"
    finally:
        importlib.reload(internal_client)


def test_default_internal_api_base_respects_cloud_run_port(monkeypatch):
    """Cloud Run's Dockerfile CMD listens on $PORT -- the default must match it,
    not silently point at the wrong port (the bug that broke every internal
    tool call in production)."""
    monkeypatch.setenv("PORT", "8080")
    import app.tools._internal_client as internal_client

    importlib.reload(internal_client)
    try:
        assert internal_client.DEFAULT_INTERNAL_API_BASE == "http://localhost:8080"
    finally:
        importlib.reload(internal_client)


def test_internal_api_base_prefers_explicit_settings_override(monkeypatch):
    """An explicit INTERNAL_API_BASE setting always wins over the PORT-derived
    default, regardless of $PORT."""
    monkeypatch.setenv("PORT", "8080")
    import app.settings as settings_module
    import app.tools._internal_client as internal_client

    importlib.reload(internal_client)
    monkeypatch.setattr(
        settings_module,
        "get_settings",
        lambda: settings_module.Settings(INTERNAL_API_BASE="http://internal.test:9999/"),
    )
    monkeypatch.setattr(internal_client, "get_settings", settings_module.get_settings)
    try:
        assert internal_client.internal_api_base() == "http://internal.test:9999"
    finally:
        importlib.reload(internal_client)


def test_internal_api_base_falls_back_to_default_when_unset(monkeypatch):
    """When INTERNAL_API_BASE isn't configured at all (bypassing this repo's
    local `.env`, which does set it for local dev), the PORT-tracking default
    from `DEFAULT_INTERNAL_API_BASE` is used."""
    monkeypatch.setenv("PORT", "8080")
    import app.settings as settings_module
    import app.tools._internal_client as internal_client

    importlib.reload(internal_client)
    monkeypatch.setattr(
        settings_module,
        "get_settings",
        lambda: settings_module.Settings(_env_file=None, INTERNAL_API_BASE=None),
    )
    monkeypatch.setattr(internal_client, "get_settings", settings_module.get_settings)
    try:
        assert internal_client.internal_api_base() == "http://localhost:8080"
    finally:
        importlib.reload(internal_client)
