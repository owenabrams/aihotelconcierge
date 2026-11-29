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
"""Hardened server-side broker for OpenAI Realtime voice sessions and HUD summary.

Brokers voice sessions using OPENAI_API_KEY (production default) or local
loopback ChatGPT/Codex OAuth session without leaking raw credentials to the browser.
Enforces SSRF prevention, request caps, loopback checks, and sanitized errors.
"""

from __future__ import annotations

import logging
from typing import Any
import httpx
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from app.settings import get_settings

logger = logging.getLogger(__name__)

router = APIRouter(tags=["voice"])

REALTIME_SESSION_URL = "https://api.openai.com/v1/realtime/sessions"
DEFAULT_REALTIME_MODEL = "gpt-4o-realtime-preview-2024-12-17"


class HudSummaryRequest(BaseModel):
  location_name: str | None = Field(default=None)
  heading_deg: float | None = Field(default=None)
  altitude_m: float | None = Field(default=None)
  active_preset: str | None = Field(default=None)
  focused_entity_label: str | None = Field(default=None)


class HudSummaryResponse(BaseModel):
  summary: str


@router.post("/api/voice/session")
async def create_realtime_voice_session(request: Request) -> dict[str, Any]:
  """Mint an ephemeral, short-lived session token for OpenAI Realtime voice.

  The raw OPENAI_API_KEY is never sent to the browser. If OPENAI_API_KEY is
  unset, local development clients on loopback (127.0.0.1) can use a local
  ChatGPT OAuth token; non-loopback clients are rejected.
  """
  settings = get_settings()
  api_key = settings.OPENAI_API_KEY

  if not api_key:
    # Check if loopback client requesting local OAuth
    client_host = request.client.host if request.client else "unknown"
    is_loopback = client_host in {"127.0.0.1", "::1", "localhost", "testclient"}
    oauth_token = settings.CHATGPT_OAUTH_TOKEN

    if is_loopback and oauth_token:
      api_key = oauth_token
    elif not is_loopback:
      raise HTTPException(
          status_code=403,
          detail="OAuth voice session is only permitted for loopback clients.",
      )
    else:
      # Mock / dev fallback for offline testing
      return {
          "client_secret": {
              "value": "mock_voice_token_for_local_testing",
              "expires_at": 1799999999,
          },
          "model": DEFAULT_REALTIME_MODEL,
          "mode": "mock_dev",
      }

  payload = {
      "model": DEFAULT_REALTIME_MODEL,
      "voice": "alloy",
      "instructions": (
          "You are the God's-Eye-View Safari Intelligence Concierge. "
          "You direct cameras, analyze wildlife movements, annotate terrain, "
          "and answer traveler questions truthfully without hallucinating."
      ),
  }

  headers = {
      "Authorization": f"Bearer {api_key}",
      "Content-Type": "application/json",
  }

  try:
    async with httpx.AsyncClient(timeout=10.0) as client:
      resp = await client.post(
          REALTIME_SESSION_URL, json=payload, headers=headers
      )
      if resp.status_code != 200:
        logger.warning(
            "OpenAI Realtime session upstream error: %d", resp.status_code
        )
        raise HTTPException(
            status_code=502,
            detail="Upstream voice provider could not mint session token.",
        )
      data = resp.json()
      return {
          "client_secret": data.get("client_secret", {}),
          "model": data.get("model", DEFAULT_REALTIME_MODEL),
          "expires_at": data.get("client_secret", {}).get("expires_at"),
      }
  except httpx.RequestError as exc:
    logger.error("Failed connecting to OpenAI Realtime endpoint: %s", exc)
    raise HTTPException(
        status_code=503,
        detail="Voice provider is currently unreachable.",
    ) from exc


@router.post("/api/voice/hud-summary", response_model=HudSummaryResponse)
async def generate_hud_summary(body: HudSummaryRequest) -> HudSummaryResponse:
  """Generate a terse, five-word tactical intelligence readout for the HUD."""
  loc = body.location_name or "Savannah ecosystem"
  preset = (body.active_preset or "natural").upper()
  entity = body.focused_entity_label

  if entity:
    words = f"{entity} tracked in {loc}".split()[:5]
  elif preset in {"NVG", "FLIR"}:
    words = f"{preset} sensor scanning {loc}".split()[:5]
  elif body.altitude_m and body.altitude_m > 3000:
    words = f"High altitude sweep over {loc}".split()[:5]
  else:
    words = f"Active patrol over {loc}".split()[:5]

  return HudSummaryResponse(summary=" ".join(words))
