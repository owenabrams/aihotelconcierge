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
"""Shared authenticated-HTTP helper for `app/tools/*` calling the internal API.

Agent tools run remotely on Agent Runtime, so they never touch `CaseRepository`
/ `SafariResumeHandler` directly — they call the FastAPI app's `/internal/*`
routes (Task 6) over HTTP with a shared bearer token
(`settings.INTERNAL_API_TOKEN`). Locally, `INTERNAL_API_BASE` points at the
same process (default `http://localhost:8000`).

`internal_request()` is the single choke point every tool module uses so the
base URL / auth header / error handling stay consistent and easy to mock in
tests via `httpx.MockTransport`.
"""

from __future__ import annotations

import os
from typing import Any

import httpx
from google.adk.tools import ToolContext

from app.settings import get_settings

# Local dev (`make dev` / README) runs uvicorn on a fixed port 8000. Cloud Run
# (see Dockerfile's `CMD`) instead binds uvicorn to whatever `$PORT` it
# injects at runtime (defaulting to 8080 there, but Cloud Run controls the
# actual value) -- a hardcoded "http://localhost:8000" default here would
# silently point at the wrong port in that environment and every internal
# tool call (capture_lead, generate_proposal, lodge_availability's sibling
# tools, etc.) would fail with `httpx.ConnectError: All connection attempts
# failed`, exactly the class of bug this default is written to avoid. Track
# the same $PORT env var uvicorn is started with so the default always
# matches, in both environments, without requiring INTERNAL_API_BASE to be
# set explicitly in deployment/deploy_cloud_run.sh.
DEFAULT_INTERNAL_API_BASE = f"http://localhost:{os.environ.get('PORT', '8000')}"


def case_id_from_context(tool_context: "ToolContext") -> str:
    """Read `case_id` out of `tool_context.state`, raising a clear error if missing."""
    case_id = tool_context.state.get("case_id")
    if not case_id:
        raise ValueError(
            "tool_context.state['case_id'] is not set — the coordinator's "
            "initialize_safari_state callback should seed it on every turn"
        )
    return case_id


class InternalApiError(RuntimeError):
    """Raised when a call to the internal API returns a non-2xx response."""

    def __init__(self, method: str, url: str, status_code: int, body: str) -> None:
        self.method = method
        self.url = url
        self.status_code = status_code
        self.body = body
        super().__init__(f"internal API {method} {url} failed: {status_code} {body}")


def internal_api_base() -> str:
    """Return the configured internal API base URL, defaulting to localhost:8000."""
    settings = get_settings()
    return (settings.INTERNAL_API_BASE or DEFAULT_INTERNAL_API_BASE).rstrip("/")


def _auth_headers() -> dict[str, str]:
    """Bearer-auth header for `INTERNAL_API_TOKEN`, empty if unset (local dev)."""
    settings = get_settings()
    if settings.INTERNAL_API_TOKEN:
        return {"Authorization": f"Bearer {settings.INTERNAL_API_TOKEN}"}
    return {}


async def internal_request(
    method: str,
    path: str,
    *,
    json: dict[str, Any] | None = None,
    params: dict[str, Any] | None = None,
    transport: httpx.BaseTransport | None = None,
    timeout: float = 120.0,
) -> dict[str, Any]:
    """Make an authenticated JSON request to the internal API and return the decoded body.

    `path` should start with `/internal/...` and is joined onto
    `internal_api_base()`. `transport` is exposed purely for tests
    (`httpx.MockTransport`) — production callers never pass it.

    Raises:
        InternalApiError: on any non-2xx response.
    """
    url = f"{internal_api_base()}{path}"
    async with httpx.AsyncClient(transport=transport, timeout=timeout) as client:
        response = await client.request(
            method, url, json=json, params=params, headers=_auth_headers()
        )
    if response.status_code >= 300:
        raise InternalApiError(method, url, response.status_code, response.text)
    if not response.content:
        return {}
    return response.json()


__all__ = [
    "DEFAULT_INTERNAL_API_BASE",
    "InternalApiError",
    "case_id_from_context",
    "internal_api_base",
    "internal_request",
]
