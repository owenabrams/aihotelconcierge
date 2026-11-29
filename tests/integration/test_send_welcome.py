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
"""Regression test for `POST /internal/cases/{id}/send-welcome`.

Confirmed live in production (2026-08-22): the `send_welcome` agent tool
calls this route mid-chat, right after `capture_lead`. Every other email
call site in `app/fast_api_app.py` (`create_case`, `proposal_ready`,
escalation fan-out) wraps its `email_provider.send()` call in a
try/except that logs and swallows a provider failure -- "best-effort, must
not fail [the caller]". `internal_send_welcome` was the one call site that
did NOT do this: it let the exception propagate, which `internal_request`
(the agent-tool HTTP client) re-raises as `InternalApiError`, which crashes
the *entire agent turn* the client is waiting on. This surfaced live as a
client-visible "agent turn failed: internal API POST ..." error banner the
moment the configured email provider rejected a send -- exactly what
happens today with Resend's sandbox sender (`onboarding@resend.dev`) before
an outfitter's real domain is verified, since Resend rejects the `to`
address for any recipient other than the account owner.

This test forces the provider to fail and asserts the route still returns
200 with `status: "failed"` (never a 500) -- the welcome email is a
courtesy, not a step the client's chat turn should depend on.
"""

from __future__ import annotations

import pytest

from .conftest import internal_headers

pytestmark = pytest.mark.asyncio


async def _create_case(api_client, email: str = "welcome-fail@example.com") -> str:
    resp = await api_client.post(
        "/api/cases", json={"name": "Welcome Fail Test", "email": email, "source": "website"}
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["case"]["id"]


async def test_send_welcome_ok_path_returns_200_sent(api_client) -> None:
    """Sanity check: with the sandbox `console` provider (default in tests),
    the happy path returns `status: "sent"` and a message_id, but
    `delivered` is `False` -- the console provider never actually sends
    anything, it only writes an HTML file to `local_artifacts/outbox/`.
    Callers (the `send_welcome` agent tool / persona) must use `delivered`,
    not `status`, to decide whether it is honest to tell the client an
    email was sent."""
    case_id = await _create_case(api_client)
    resp = await api_client.post(
        f"/internal/cases/{case_id}/send-welcome", headers=internal_headers()
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "sent"
    assert body["message_id"]
    assert body["provider"] == "console"
    assert body["delivered"] is False


async def test_send_welcome_uses_africa_wide_copy(api_client, monkeypatch) -> None:
    captured: dict[str, str] = {}

    async def capture_send(*args, **kwargs):
        captured["html"] = kwargs["html"]
        return "message-1"

    import app.fast_api_app as fast_api_app_module

    monkeypatch.setattr(fast_api_app_module.app.state.services.email_provider, "send", capture_send)
    case_id = await _create_case(api_client)
    resp = await api_client.post(
        f"/internal/cases/{case_id}/send-welcome", headers=internal_headers()
    )

    assert resp.status_code == 200, resp.text
    assert "Welcome, Welcome Fail Test!" in captured["html"]
    assert "African safari" in captured["html"]
    assert "Thank you for reaching out about your East Africa safari." not in captured["html"]
    assert "Karibu, Welcome Fail Test!" not in captured["html"]


async def test_send_welcome_provider_failure_returns_200_failed_not_500(
    api_client, monkeypatch
) -> None:
    """The critical regression: a provider exception must not surface as a
    500 (which the agent tool's `internal_request` turns into a crashed
    turn) -- it must degrade to `status: "failed"` with a 200, and
    `delivered` must be `False`."""
    import app.fast_api_app as fast_api_app_module

    async def _boom(*args, **kwargs):
        raise RuntimeError(
            "Resend send failed: 422 "
            '{"statusCode":422,"name":"validation_error",'
            '"message":"Invalid to field. Please use our testing email '
            'address instead of domains like example.com."}'
        )

    monkeypatch.setattr(fast_api_app_module.app.state.services.email_provider, "send", _boom)

    case_id = await _create_case(api_client)
    resp = await api_client.post(
        f"/internal/cases/{case_id}/send-welcome", headers=internal_headers()
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "failed"
    assert body["message_id"] is None
    assert body["delivered"] is False


async def test_send_welcome_no_client_email_returns_200_sent_no_message_id(
    api_client,
) -> None:
    """When the case has no client email on file, no send is attempted at
    all -- still a clean 200, never a crash, and `delivered` stays False
    since nothing was ever sent."""
    case_id = await _create_case(api_client, email="")
    resp = await api_client.post(
        f"/internal/cases/{case_id}/send-welcome", headers=internal_headers()
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "sent"
    assert body["message_id"] is None
    assert body["delivered"] is False
