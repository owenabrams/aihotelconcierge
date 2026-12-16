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
"""Application settings.

Centralises every environment variable used across the Safari Client
Onboarding application (agents, FastAPI app, adapters, telemetry). Values are
loaded from process env / a local `.env` file via `pydantic-settings`. In
production (`GOOGLE_CLOUD_PROJECT` set and `USE_SECRET_MANAGER=true`), secret
values are additionally overlaid from Google Secret Manager — see
`_load_secret_manager_overrides()`.

Use `get_settings()` everywhere (cached) instead of instantiating `Settings()`
directly, so the whole process shares one instance.

IMPORTANT — real `os.environ`, not just `Settings`: `pydantic-settings`
parses `.env` into *this* `Settings` object only; it does **not** copy those
values into the actual process environment (`os.environ`). That distinction
matters because the `google-genai` SDK (used by `google.adk.models.Gemini`)
reads `GOOGLE_API_KEY` / `GEMINI_API_KEY` / `GOOGLE_GENAI_USE_VERTEXAI` /
`GOOGLE_CLOUD_PROJECT` / `GOOGLE_CLOUD_LOCATION` directly via `os.environ`,
completely independent of this `Settings` class. Without the `load_dotenv()`
call below, a key placed only in `.env` (not already exported in the shell)
is invisible to the SDK and every agent turn fails with "No API key was
provided" even though the key is correctly present in `.env`. `load_dotenv()`
uses `override=False` (its default), so a value already present in the real
process environment always wins over `.env` — matching `pydantic-settings`'
own precedence (process env > `.env` file).
"""

from __future__ import annotations

import logging
import os
import re
from dataclasses import dataclass
from functools import lru_cache
from typing import Literal

from dotenv import load_dotenv
from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.ext.asyncio import AsyncSession

# Must run before anything (google-genai, google-adk) reads os.environ
# directly. See the module docstring above for why this is required in
# addition to pydantic-settings' own `.env` parsing.
load_dotenv()

logger = logging.getLogger(__name__)

# Secret Manager env vars that get overlaid on top of whatever settings.py
# already resolved from the process environment / `.env` file. The Secret
# Manager secret id is expected to match the (lowercased-with-dashes) env var
# name unless overridden below.
_SECRET_MANAGER_FIELDS: tuple[str, ...] = (
    "GOOGLE_MAPS_API_KEY",
    "GOOGLE_API_KEY",
    "STRIPE_API_KEY",
    "STRIPE_WEBHOOK_SECRET",
    "SENDGRID_API_KEY",
    "RESEND_API_KEY",
    "OTA_IMAP_PASSWORD",
    "OTA_INBOUND_WEBHOOK_SECRET",
    "INTERNAL_API_TOKEN",
    "PROPOSAL_TOKEN_SECRET",
    "MAPBOX_ACCESS_TOKEN",
    "CESIUM_ION_ACCESS_TOKEN",
    "SUBQ_API_KEY",
    "LOCAL_VISION_API_KEY",
)

# Canonical outfitter slug shape: lowercase letters, digits, and hyphens
# only. Enforced on `LANDING_DEFAULT_OUTFITTER_SLUG` below so a misconfigured
# value can never be interpolated into the '/'-redirect querystring and
# divert routing (e.g. injecting an extra `case_id`/`t` param).
_OUTFITTER_SLUG_RE = re.compile(r"^[a-z0-9-]{1,64}$")


class Settings(BaseSettings):
    """Typed, validated application configuration.

    Every field documented here should also appear (with a comment) in
    `.env.example`. Field docstrings double as the canonical description of
    each variable.
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
    )

    # -- Deployment environment ---------------------------------------------
    ENVIRONMENT: str = Field(
        default="local",
        description=(
            "Deployment environment. Set to 'production' outside local/test use; "
            "Cloud Run is detected automatically from K_SERVICE."
        ),
    )

    # -- Google Cloud / Vertex AI -----------------------------------------
    GOOGLE_CLOUD_PROJECT: str | None = Field(
        default=None,
        description="GCP project ID used for Vertex AI, Secret Manager, Cloud Trace/Logging.",
    )
    GOOGLE_CLOUD_LOCATION: str | None = Field(
        default=None, description="GCP region for Vertex AI, e.g. us-central1."
    )
    DISABLE_CLOUD_LOGGING: bool = Field(
        default=False,
        description="Set true to disable Google Cloud Logging integration and avoid gRPC write timeouts in local/dev environments.",
    )
    GOOGLE_GENAI_USE_VERTEXAI: bool = Field(
        default=False,
        description=(
            "Set true to route Gemini calls through Vertex AI instead of the Gemini Developer API."
        ),
    )
    GOOGLE_MAPS_API_KEY: str | None = Field(
        default=None,
        description="API key restricted to Maps Grounding Lite, used by app/tools/maps_tools.py.",
    )
    MAPBOX_ACCESS_TOKEN: str | None = Field(
        default=None,
        description=(
            "Mapbox public (pk) access token for the Raster Tiles API, used by the "
            "Phase 6 offline-map-tiles feature (app/fast_api_app.py's "
            "/api/cases/{case_id}/offline-map/prepare route and the Mapbox base-map "
            "style in frontend/client-portal/src/components/TravelMap.tsx). "
            "Decoupled from the platform secret's own env var name "
            "(MAPBOX_ACCESS_TOKEN__WANDERLUSTMAPBOX), same pattern as GOOGLE_MAPS_API_KEY "
            "above. Kept server-side only (never baked into the frontend build via a "
            "VITE_ env var) -- see the Phase 6 design doc / known-issues.md for the "
            "token-exposure decision -- the client requests tile URLs through the "
            "backend-proxied manifest endpoint instead of embedding the raw token in "
            "bundled JS."
        ),
    )
    CESIUM_ION_ACCESS_TOKEN: str | None = Field(
        default=None,
        description="Cesium ion access token used for 3D terrain, Google Photorealistic 3D via Ion, and Bing Aerial.",
    )
    GOOGLE_API_KEY: str | None = Field(
        default=None,
        description=(
            "Gemini Developer API key, used when GOOGLE_GENAI_USE_VERTEXAI=false. Declared here "
            "so it can be sourced from Secret Manager in production (USE_SECRET_MANAGER=true) — "
            "see model_post_init below, which also re-exports it to os.environ since the "
            "google-genai SDK reads GOOGLE_API_KEY directly from the process environment, not "
            "from this Settings object (same gap load_dotenv() closes for local .env files)."
        ),
    )

    # -- Persistence --------------------------------------------------------
    DATABASE_URL: str = Field(
        default="sqlite+aiosqlite:///./safari_cases.db",
        description=(
            "Async SQLAlchemy URL for case/event/webhook storage. Postgres in prod "
            "(postgresql+asyncpg://...)."
        ),
    )

    # -- Multi-company / platform admin ------------------------------------
    DEFAULT_COMPANY_ID: str = Field(
        default="default",
        description=(
            "id of the seeded default company that owns the pre-migration catalogue "
            "and admin routes. SafariCase.company_id and company-scoped queries "
            "resolve against this value. Override via env only for multi-tenant setups."
        ),
    )

    # -- Safari story release controls -------------------------------------
    # These process-wide controls are fail-closed release kills. Tenant flags
    # can only narrow access further; they can never override a disabled
    # global capability. Keep every new capability off by default so an old
    # deployment, partially applied migration, or missing environment value
    # always retains the legacy 2D experience.
    STORY_EXPERIENCE_ENABLED: bool = Field(
        default=False,
        description="Global kill switch for the safari story experience.",
    )
    MEMOIR_JOBS_ENABLED: bool = Field(
        default=False,
        description="Global admission switch for new asynchronous memoir jobs.",
    )
    MEMOIR_WORKER_AUDIENCE: str | None = Field(
        default=None,
        description="Cloud Tasks OIDC audience for durable memoir worker delivery.",
    )
    # Cloud Tasks enqueue (durable memoir worker delivery). All default to
    # None so an unconfigured deployment keeps using the DB-claim polling
    # fallback with zero behavior change. Set all three of QUEUE_PATH, PROJECT,
    # and REGION to switch memoir admission to enqueue a real Cloud Tasks HTTP
    # task that Cloud Tasks delivers to `POST /internal/memoir/jobs/{id}/run`.
    CLOUD_TASKS_QUEUE_PATH: str | None = Field(
        default=None,
        description=(
            "Cloud Tasks queue resource path or queue name used for memoir worker "
            "delivery, e.g. 'projects/{project}/locations/{region}/queues/memoir-worker'. "
            "A bare queue name is resolved against CLOUD_TASKS_PROJECT/CLOUD_TASKS_REGION."
        ),
    )
    CLOUD_TASKS_PROJECT: str | None = Field(
        default=None,
        description="GCP project that owns the Cloud Tasks queue for memoir worker delivery.",
    )
    CLOUD_TASKS_REGION: str | None = Field(
        default=None,
        description="GCP region for the Cloud Tasks queue (and its API endpoint).",
    )
    CLOUD_TASKS_SERVICE_ACCOUNT_EMAIL: str | None = Field(
        default=None,
        description=(
            "Optional service account email Cloud Tasks impersonates to mint the OIDC "
            "token on the memoir worker request. Required for OIDC delivery whenever "
            "MEMOIR_WORKER_AUDIENCE is set; see deployment/setup_cloud_tasks.sh."
        ),
    )
    IMMERSIVE_MAP_ENABLED: bool = Field(
        default=False,
        description="Global kill switch for optional immersive map renderers.",
    )
    IMMERSIVE_MAP_PROVIDERS_ENABLED: bool = Field(
        default=False,
        description="Global admission switch for billable external immersive-map providers.",
    )
    IMMERSIVE_MAP_TERRAIN_ENABLED: bool = Field(
        default=False,
        description="Separate global capability for terrain and 3D surface placement.",
    )
    # Immersive-map Task 12: separate fail-closed global kills. Tenant flags can
    # only narrow these; absence/off is always the safe default.
    LIVE_COMMUNITY_ENABLED: bool = Field(
        default=False,
        description="Global kill switch for exact live-community presence.",
    )
    SCENE_PUBLISHING_ENABLED: bool = Field(
        default=False,
        description="Global kill switch for publishing authored journey scenes.",
    )
    SCENES_ENABLED: bool = Field(
        default=False,
        description=(
            "Global kill switch for the authored replay-scene director "
            "(Nepal-style shot direction for the journey replay)."
        ),
    )
    VIDEO_PROCESSING_ENABLED: bool = Field(
        default=False,
        description="Global admission switch for the real video processing pipeline.",
    )
    OPENAI_API_KEY: str | None = Field(
        default=None,
        description="Optional API key for OpenAI Realtime voice sessions and HUD summary.",
    )
    MAPILLARY_CLIENT_TOKEN: str | None = Field(
        default=None,
        description="Client token for Mapillary 360 street/trail-level photogrammetry.",
    )
    CHATGPT_OAUTH_TOKEN: str | None = Field(
        default=None,
        description="Optional local loopback OAuth token for development voice sessions.",
    )
    # Live community presence (Task 15): exact-location visibility. Fail-closed
    # by default. PRESENCE_ENABLED is the new runtime gate; LIVE_COMMUNITY_ENABLED
    # above is the pre-existing capability kill that must ALSO be on, and each
    # tenant's `live_community_enabled` flag can only narrow access further.
    # REDIS_URL selects the ephemeral GEO store; when unset the runtime falls
    # back to a Postgres-backed store so tests and small deployments keep working
    # (no Redis module required, coordinates never persist past their TTL).
    PRESENCE_ENABLED: bool = Field(
        default=False,
        description="Global kill switch for the exact live-community presence runtime.",
    )
    REDIS_URL: str | None = Field(
        default=None,
        description=(
            "Optional Redis connection URL for the ephemeral presence GEO store. "
            "Unset means the runtime uses the Postgres fallback store."
        ),
    )
    PRESENCE_TTL_SECONDS: int = Field(
        default=45,
        ge=30,
        le=60,
        description="Active presence row TTL (30-60s).",
    )
    PRESENCE_RADIUS_METERS: float = Field(
        default=250.0,
        ge=1.0,
        description="Default nearby-contact search radius for the presence geo store.",
    )
    PRESENCE_MAX_CONTACTS: int = Field(
        default=50,
        ge=1,
        le=500,
        description="Hard cap on nearby-contact results returned per query.",
    )
    PRESENCE_RATE_LIMIT_PER_MINUTE: int = Field(
        default=30,
        ge=1,
        le=120,
        description="Per-member presence heartbeat/stream rate limit (count/min).",
    )
    # Own-GPS telemetry (Task 14): dedicated storage controls. Fail-closed
    # rollback: TRACKING_STORE_MODE=legacy restores the pre-Task-14 write
    # path (case payload trail + per-sample CaseEvents) unchanged, while
    # reads stay dual-read either way so switching is lossless.
    TRACKING_STORE_MODE: Literal["dedicated", "legacy"] = Field(
        default="dedicated",
        description="Own-GPS write path: 'dedicated' (location_samples) or 'legacy' (rollback).",
    )
    TRACKING_LEGACY_DUAL_READ: bool = Field(
        default=True,
        description=(
            "Merge the legacy SafariCase.location_trail payload into trail reads during "
            "the bounded compatibility window; disable once backfill has completed."
        ),
    )

    MAP_SECRET_ALLOWED_PROJECTS: str = Field(
        default="",
        description=(
            "Comma-separated allowlist of Google Cloud projects that map provider "
            "Secret Manager references may point at. Empty rejects every reference."
        ),
    )
    MAP_GLOBAL_MONTHLY_REQUEST_CAP: int = Field(
        default=0,
        description=(
            "Platform-wide monthly request cap shared by all billable map "
            "providers. 0 means no platform cap is configured; tenant caps may "
            "only be lower."
        ),
    )

    # -- Escalation ----------------------------------------------------------
    SALESPERSON_EMAIL: str | None = Field(
        default=None, description="Escalation notifications (notify_salesperson) are sent here."
    )

    # -- Payments (Stripe) ----------------------------------------------------
    STRIPE_API_KEY: str | None = Field(default=None, description="Stripe secret API key.")
    STRIPE_WEBHOOK_SECRET: str | None = Field(
        default=None,
        description="Stripe webhook signing secret, used by stripe.Webhook.construct_event.",
    )

    # -- Email (SendGrid / Resend) ----------------------------------------------
    SENDGRID_API_KEY: str | None = Field(default=None, description="SendGrid v3 API key.")
    RESEND_API_KEY: str | None = Field(default=None, description="Resend API key (re_...).")
    RESEND_FROM_EMAIL: str | None = Field(
        default=None,
        description=(
            "Verified Resend sender address (e.g. 'Big Ten Safaris <onboarding@yourdomain.com>'). "
            "Falls back to SALESPERSON_EMAIL, then Resend's shared onboarding@resend.dev sandbox "
            "sender (unverified-domain testing only — cannot deliver to arbitrary recipients)."
        ),
    )

    # -- TypeSafe AI Jev (System One Decision Classifier) -----------------------
    JEV_API_KEY: str | None = Field(
        default=None,
        description="TypeSafe AI Jev API key for ultra-fast System One decision triage.",
    )

    # -- Levanto AI Sage2 (Streaming Decision & Extraction Model) -------------
    SAGE2_API_KEY: str | None = Field(
        default=None,
        description="Levanto AI Sage2 API key for real-time streaming decision classification and extraction.",
    )
    LEVANTO_API_KEY: str | None = Field(
        default=None,
        description="Alias for SAGE2_API_KEY.",
    )

    # -- SubQ Savant (4M-Token Sparse Attention Long-Context Reasoning) -------
    SUBQ_ENABLED: bool = Field(
        default=False,
        description="Enable SubQ Savant long-context reasoning for memoirs, audits, and OTA reconciliation.",
    )
    SUBQ_API_KEY: str | None = Field(
        default=None,
        description="SubQ.AI bearer API key (admin runtime override supported via Admin Settings).",
    )
    SUBQ_BASE_URL: str = Field(
        default="https://api.subq.ai/v1",
        description="OpenAI-compatible SubQ API base URL.",
    )
    SUBQ_MODEL: str = Field(
        default="subq-savant-1.4",
        description="SubQ Savant model identifier.",
    )
    SUBQ_TIMEOUT_SECONDS: float = Field(
        default=45.0,
        ge=2.0,
        le=180.0,
        description="HTTP timeout for SubQ Savant long-context reasoning requests.",
    )

    # -- QVAC VisionPsy2 (On-Device PWA & Optional Edge VLM Sidecar) -----------
    LOCAL_VISION_PWA_ENABLED: bool = Field(
        default=False,
        description="Allow opt-in on-device QVAC VisionPsy2-490M browser vision features in the PWA.",
    )
    LOCAL_VISION_MODEL_ID: str = Field(
        default="qvac/VisionPsy2-490M",
        description="Hugging Face / ONNX model identifier for QVAC VisionPsy2.",
    )
    LOCAL_VISION_ENDPOINT: str | None = Field(
        default=None,
        description="Optional self-hosted QVAC VisionPsy2-850M-GGUF OpenAI-compatible sidecar base URL.",
    )
    LOCAL_VISION_API_KEY: str | None = Field(
        default=None,
        description="Optional bearer token for self-hosted LOCAL_VISION_ENDPOINT.",
    )

    # -- OTA Inbound Email Host & cPanel / IMAP Ingestion Bridge ---------------
    OTA_IMAP_HOST: str | None = Field(
        default=None,
        description=(
            "Inbound IMAP server hostname (e.g., 'mail.khotels.ug', 'imap.gmail.com', "
            "'outlook.office365.com') used to poll OTA reservation emails."
        ),
    )
    OTA_IMAP_PORT: int = Field(
        default=993,
        description="Inbound IMAP server port (993 for SSL/TLS, 143 for STARTTLS).",
    )
    OTA_IMAP_USER: str | None = Field(
        default=None,
        description="Reservations mailbox username/address (e.g., 'reservations@khotels.ug').",
    )
    OTA_IMAP_PASSWORD: str | None = Field(
        default=None,
        description="Reservations mailbox password or App Password for IMAP ingestion.",
    )
    OTA_IMAP_USE_SSL: bool = Field(
        default=True,
        description="Whether to connect to OTA_IMAP_HOST over SSL/TLS (IMAP4_SSL).",
    )
    OTA_IMAP_FOLDER: str = Field(
        default="INBOX",
        description="Mailbox folder to scan for OTA emails (e.g., 'INBOX' or 'OTA').",
    )
    OTA_IMAP_SEARCH_CRITERIA: str = Field(
        default="UNSEEN",
        description="IMAP search filter (e.g., 'UNSEEN' for unread messages or 'ALL').",
    )
    OTA_INBOUND_WEBHOOK_SECRET: str | None = Field(
        default=None,
        description=(
            "Optional shared webhook secret for authenticating forwarded OTA emails "
            "pushed to POST /api/webhooks/resend/inbound via cPanel pipe, Resend, "
            "SendGrid Inbound Parse, or Cloudflare Email Workers."
        ),
    )

    # -- Internal tool-facing API ----------------------------------------------
    INTERNAL_API_TOKEN: str | None = Field(
        default=None,
        description=(
            "Shared bearer token protecting /internal/* endpoints called by remote agent tools."
        ),
    )
    INTERNAL_API_BASE: str | None = Field(
        default=None,
        description=(
            "Base URL of the FastAPI app's internal API, used by tools running on "
            "Agent Runtime. Same-process URL locally."
        ),
    )
    PUBLIC_BASE_URL: str = Field(
        default="http://localhost:8000",
        description=(
            "Public base URL of the deployed FastAPI app, used to build Stripe "
            "Checkout success/cancel URLs and sandbox payment links."
        ),
    )
    APP_BASE_PATH: str = Field(
        default="",
        description=(
            "Optional URL subpath mount prefix (e.g. '/aihotelconcierge') when reverse-proxied "
            "under another domain path (such as microsavings.vercel.app/aihotelconcierge). "
            "Empty in local development."
        ),
    )

    @field_validator("APP_BASE_PATH")
    @classmethod
    def _validate_app_base_path(cls, value: str) -> str:
        clean = (value or "").strip()
        if not clean or clean == "/":
            return ""
        if any(c.isspace() for c in clean) or "://" in clean:
            raise ValueError(f"APP_BASE_PATH must be a relative URL path like '/aihotelconcierge', got {value!r}")
        return "/" + clean.strip("/")

    # -- Proposal artifact tokens --------------------------------------------
    PROPOSAL_TOKEN_SECRET: str | None = Field(
        default=None, description="HMAC secret for unguessable, tokenized proposal artifact URLs."
    )

    # -- Agent Runtime hybrid deploy switch -----------------------------------
    AGENT_ENGINE_RESOURCE: str | None = Field(
        default=None,
        description=(
            "Vertex AI Agent Engine resource name. When set, chat turns proxy to "
            "Agent Runtime instead of the in-process runner."
        ),
    )

    # -- Auth -----------------------------------------------------------------
    AUTH_DISABLED: bool = Field(
        default=False,
        description="Local dev bypass for Identity Platform auth (make dev / demos only).",
    )
    FIREBASE_AUTH_ENABLED: bool = Field(
        default=True,
        description=(
            "Set to 'false' to accept dev tokens for staff login when no Firebase "
            "/ Identity Platform project is configured. Unlike AUTH_DISABLED, this "
            "keeps all other auth checks (case-access tokens, proposal tokens, HMAC "
            "bearers) active. Only the legacy email/password login endpoint switches "
            "to dev-token mode."
        ),
    )

    # -- CORS -----------------------------------------------------------------
    ALLOW_ORIGINS: str | None = Field(
        default=None,
        description="Comma-separated list of allowed CORS origins for the FastAPI app.",
    )

    # -- Landing page -----------------------------------------------------------
    LANDING_DEFAULT_OUTFITTER_SLUG: str = Field(
        default="",
        description=(
            "When set, a bare visit to '/' redirects to "
            "'/client/?outfitter=<slug>' instead of the plain '/client/' portal "
            "root, so the outfitter's cinematic landing page is what a bare "
            "service-URL visit shows. Empty (the default) leaves the existing "
            "'/' -> '/client/' redirect unchanged."
        ),
    )

    @field_validator("LANDING_DEFAULT_OUTFITTER_SLUG")
    @classmethod
    def _validate_landing_default_outfitter_slug(cls, value: str) -> str:
        """Reject anything but a canonical slug (or empty) before it can be
        interpolated into a redirect URL -- see `_OUTFITTER_SLUG_RE`."""
        if value and not _OUTFITTER_SLUG_RE.match(value):
            raise ValueError(
                "LANDING_DEFAULT_OUTFITTER_SLUG must be empty or match "
                f"{_OUTFITTER_SLUG_RE.pattern!r} (lowercase letters, digits, hyphens); got {value!r}"
            )
        return value

    # -- Artifacts ------------------------------------------------------------
    ARTIFACTS_BUCKET: str | None = Field(
        default=None,
        description=(
            "GCS bucket for proposal/email artifacts in prod. Local dev writes to local_artifacts/."
        ),
    )

    # -- Media (sighting photos) ----------------------------------------------
    MEDIA_PROVIDER: str = Field(
        default="local",
        description="Media storage adapter: 'local' (filesystem) or 'gcs'.",
    )
    MEDIA_BUCKET: str = Field(
        default="",
        description="GCS bucket for sighting photos. Required when MEDIA_PROVIDER='gcs'.",
    )
    MEDIA_MAX_BYTES: int = Field(
        default=50_000_000,
        description=(
            "Hard size cap (bytes) on an uploaded sighting photo or video clip; over the cap the "
            "sync endpoint rejects with 413."
        ),
    )

    # -- Story media pipeline (Task 17) -------------------------------------
    # All capabilities fail closed. MEDIA_PIPELINE_ENABLED gates the whole
    # upload/process/moderate/deliver pipeline; the existing story tenant flag
    # (tenant_controls.story_experience_enabled) narrows admission further, and
    # VIDEO_PROCESSING_ENABLED + the video tenant flag gate the video leg.
    MEDIA_PIPELINE_ENABLED: bool = Field(
        default=False,
        description="Global kill switch for the safari-story media pipeline.",
    )
    STORY_MEDIA_MAX_BYTES: int = Field(
        default=100_000_000,
        description="Hard upload size cap (bytes) for story photo/video sources.",
    )
    MEDIA_UPLOAD_URL_TTL_SECONDS: int = Field(
        default=900,
        description="Expiry (seconds) for GCS signed upload URLs.",
    )
    MEDIA_READ_URL_TTL_SECONDS: int = Field(
        default=3600,
        description="Expiry (seconds) for non-public signed read URLs.",
    )
    MEDIA_CDN_PUBLIC: bool = Field(
        default=False,
        description=(
            "When true, approved derivatives are delivered as public GCS/CDN URLs; "
            "otherwise delivery stays behind signed (or authorized-route) URLs."
        ),
    )
    # Processing budget guard: every dimension fails closed. A source or
    # derivative over budget is rejected/marked failed, never processed.
    MEDIA_PROCESSING_MAX_SOURCE_BYTES: int = Field(
        default=100_000_000,
        description="Largest source (bytes) the processing jobs will touch.",
    )
    MEDIA_PROCESSING_MAX_VIDEO_SECONDS: int = Field(
        default=300,
        description="Longest video (seconds) transcoding will accept.",
    )
    MEDIA_PROCESSING_MAX_VARIANTS: int = Field(
        default=6,
        description="Upper bound on derivative variants generated per media asset.",
    )
    MEDIA_PROCESSING_MAX_OUTPUT_BYTES: int = Field(
        default=200_000_000,
        description="Upper bound on a single processed derivative (bytes).",
    )

    # -- Business policy ------------------------------------------------------
    DEPOSIT_PCT: int = Field(
        default=30,
        description="Deposit percentage of total trip price charged to secure a booking.",
    )
    MAX_DISCOUNT_PCT: int = Field(
        default=10,
        description=(
            "Maximum discount the planning agent may grant automatically before escalating."
        ),
    )

    # -- Adapter provider selection --------------------------------------------
    PAYMENT_PROVIDER: str = Field(
        default="sandbox", description="Payment adapter: 'stripe' or 'sandbox'."
    )
    EMAIL_PROVIDER: str = Field(
        default="console", description="Email adapter: 'sendgrid', 'resend', or 'console'."
    )
    CRM_PROVIDER: str = Field(
        default="sandbox", description="CRM adapter: currently only 'sandbox'."
    )
    RESERVATION_PROVIDER: str = Field(
        default="sandbox", description="Reservation adapter: currently only 'sandbox'."
    )

    # -- Models ---------------------------------------------------------------
    # NOTE: Gemini model ids get periodically retired/renamed by Google as
    # newer Vertex AI model-garden versions ship (see
    # `docs/model-version-resilience.md` for the full operational answer).
    # Re-verify this default against the current Vertex AI model garden
    # whenever bumping dependencies or noticing 404s from the Gemini API —
    # the previous default here ("gemini-3.5-flash") did not exist on Vertex
    # AI and 404'd on every call; this repo's `.env` already overrides it to
    # a known-good id, but a fresh deploy without that env var set would hit
    # the same dead-on-arrival failure this comment is warning about.
    AGENT_MODEL_FAST: str = Field(
        default="gemini-2.5-flash",
        description="Model id for the coordinator, booking, and placeholder sub-agents.",
    )
    AGENT_MODEL_REASONING: str | None = Field(
        default=None,
        description=(
            "Model id for reasoning-heavy sub-agents (inspiration, planning). "
            "Verify current pro-tier model at build time."
        ),
    )

    # -- Secret Manager --------------------------------------------------------
    USE_SECRET_MANAGER: bool = Field(
        default=False,
        description=(
            "When true (and GOOGLE_CLOUD_PROJECT set), overlay secrets from Google Secret Manager."
        ),
    )

    # -- Web Push (VAPID) ------------------------------------------------------
    # VAPID keys are self-generated locally (not issued by a third party), so
    # there is no external secret to request here. If unset, a keypair is
    # generated on process start and logged once so an operator can pin it via
    # these env vars for stable subscriptions across restarts/deploys (browser
    # push subscriptions are bound to the public key that created them; if the
    # key rotates, existing subscriptions become invalid and clients must
    # re-subscribe). Generate a pinned pair with:
    #   uv run python -c "from app.notifications import generate_vapid_keypair; \
    #     print(generate_vapid_keypair())"
    VAPID_PRIVATE_KEY_PEM: str | None = Field(
        default=None,
        description=(
            "PEM-encoded EC private key used to sign Web Push requests (VAPID). "
            "Self-generated; if unset, one is generated in-process at startup "
            "(not persisted, so subscriptions won't survive a restart unless pinned)."
        ),
    )
    VAPID_PUBLIC_KEY: str | None = Field(
        default=None,
        description=(
            "Base64url (uncompressed point, no padding) VAPID public key matching "
            "VAPID_PRIVATE_KEY_PEM, handed to the browser's PushManager.subscribe(). "
            "Must be set together with VAPID_PRIVATE_KEY_PEM; auto-derived if both are unset."
        ),
    )
    VAPID_CLAIMS_SUB: str = Field(
        default="mailto:safari-onboarding@example.com",
        description="Contact URI (mailto: or https:) sent in the VAPID JWT 'sub' claim.",
    )

    # -- Apify Server Actors (Optional Online Enhancement) -------------------
    APIFY_TOKEN: str | None = Field(
        default=None,
        description="Optional Apify API token for Standby Server Actors & MCP tools.",
    )
    APIFY_MONTHLY_CALL_CAP: int = Field(
        default=500,
        description="Maximum monthly Apify Server Actor calls permitted before local fallback.",
    )

    @model_validator(mode="before")
    @classmethod
    def _auto_activate_resend_in_production(cls, data: Any) -> Any:
        """Automatically activate live Resend delivery when running in production environment."""
        if isinstance(data, dict):
            # Only auto-activate if caller did not explicitly provide EMAIL_PROVIDER
            if "EMAIL_PROVIDER" not in data or not data.get("EMAIL_PROVIDER"):
                env = data.get("ENVIRONMENT") or os.environ.get("ENVIRONMENT", "local")
                is_prod = str(env).lower() == "production" or bool(os.environ.get("K_SERVICE"))
                if is_prod:
                    data["EMAIL_PROVIDER"] = "resend"
        return data

    @model_validator(mode="after")
    def _validate_production_configuration(self) -> Settings:
        """Reject unsafe or incomplete configuration before a production process starts."""
        if requires_production_configuration(self):
            errors = production_configuration_errors(self)
            if errors:
                raise ValueError("; ".join(errors))
        return self

    def model_post_init(self, __context: object) -> None:  # noqa: D401
        """Overlay Secret Manager values after normal env/.env resolution, if enabled."""
        if self.USE_SECRET_MANAGER and self.GOOGLE_CLOUD_PROJECT:
            _load_secret_manager_overrides(self)

        # Re-export to the real process environment, same reason as the
        # module-level `load_dotenv()` call above: `google-genai` (used by
        # `google.adk.models.Gemini`) reads `GOOGLE_API_KEY` directly from
        # `os.environ`, never from this `Settings` object. `load_dotenv()`
        # only covers the case where the value originated in a local `.env`
        # file; a value that instead came from a real deployed process env
        # var (Cloud Run `--set-secrets`) is already in `os.environ` and
        # this is a no-op for it, but a value freshly overlaid from Secret
        # Manager just above (by `_load_secret_manager_overrides`, which only
        # touches this `Settings` object) would otherwise never reach the
        # SDK. `override=True` here is intentional and safe: post_init sees
        # the final resolved value (process env already took precedence
        # during the normal pydantic-settings / Secret Manager resolution
        # above), so writing it back to `os.environ` cannot make anything
        # regress — it only fills in the gap for the Secret-Manager-only case.
        if self.GOOGLE_API_KEY:
            os.environ["GOOGLE_API_KEY"] = self.GOOGLE_API_KEY


def requires_production_configuration(settings: Settings) -> bool:
    """Return whether settings must fail fast for production configuration."""
    return settings.ENVIRONMENT.lower() == "production" or bool(os.environ.get("K_SERVICE"))


def is_production_environment(settings: Settings) -> bool:
    """Return whether settings target a deployed production environment.

    Deployments outside Cloud Run should set ``ENVIRONMENT=production``
    explicitly so every integration observes the same contract.
    """
    return requires_production_configuration(settings) or bool(settings.GOOGLE_CLOUD_PROJECT)


def is_real_configuration_value(value: str | None) -> bool:
    """Return whether a required setting has a value beyond setup placeholders."""
    return bool(
        value and value.strip() and value.strip().upper() not in {"REPLACE_ME", "CHANGE_ME"}
    )


def production_configuration_errors(settings: Settings) -> list[str]:
    """List configuration errors that make a production deployment unsafe.

    This validation intentionally performs no network calls: it only confirms
    the deployed process received the required non-secret settings. Cloud Run
    IAM and provider connectivity remain readiness concerns for the platform.
    """
    if not requires_production_configuration(settings):
        return []

    errors: list[str] = []
    if settings.AUTH_DISABLED:
        errors.append("AUTH_DISABLED must be false in production")
    if not is_real_configuration_value(settings.INTERNAL_API_TOKEN):
        errors.append("INTERNAL_API_TOKEN must contain a real value in production")
    if not is_real_configuration_value(settings.PROPOSAL_TOKEN_SECRET):
        errors.append("PROPOSAL_TOKEN_SECRET must contain a real value in production")
    if not is_real_configuration_value(settings.ARTIFACTS_BUCKET):
        errors.append("ARTIFACTS_BUCKET must be set to a real GCS bucket in production")
    if settings.MEDIA_PROVIDER != "gcs":
        errors.append("MEDIA_PROVIDER must be 'gcs' in production")
    if not is_real_configuration_value(settings.MEDIA_BUCKET):
        errors.append("MEDIA_BUCKET must be set to a real GCS bucket in production")
    if settings.EMAIL_PROVIDER not in {"resend", "sendgrid"}:
        errors.append("EMAIL_PROVIDER must be 'resend' or 'sendgrid' in production")
    elif settings.EMAIL_PROVIDER == "resend":
        if not is_real_configuration_value(settings.RESEND_API_KEY):
            errors.append("RESEND_API_KEY must contain a real value in production")
        if not is_real_configuration_value(settings.RESEND_FROM_EMAIL):
            errors.append("RESEND_FROM_EMAIL must be set to a verified sender in production")
    else:
        if not is_real_configuration_value(settings.SENDGRID_API_KEY):
            errors.append("SENDGRID_API_KEY must contain a real value in production")
        if not is_real_configuration_value(settings.SALESPERSON_EMAIL):
            errors.append("SALESPERSON_EMAIL must be set to a verified sender in production")
    return errors


def _load_secret_manager_overrides(settings: Settings) -> None:
    """Overlay `_SECRET_MANAGER_FIELDS` from Google Secret Manager onto `settings`, in place.

    Best-effort: logs and skips any secret that is missing or inaccessible so
    that a single missing secret does not take down the whole process.
    Secret ids are expected to match the env var name lowercased with
    underscores replaced by dashes (e.g. `STRIPE_API_KEY` -> `stripe-api-key`).
    """
    try:
        from google.cloud import secretmanager
    except ImportError:  # pragma: no cover - optional dependency path
        logger.warning(
            "USE_SECRET_MANAGER=true but google-cloud-secret-manager is not installed; skipping."
        )
        return

    client = secretmanager.SecretManagerServiceClient()
    project = settings.GOOGLE_CLOUD_PROJECT

    for field_name in _SECRET_MANAGER_FIELDS:
        secret_id = field_name.lower().replace("_", "-")
        name = f"projects/{project}/secrets/{secret_id}/versions/latest"
        try:
            response = client.access_secret_version(request={"name": name})
            value = response.payload.data.decode("UTF-8")
            setattr(settings, field_name, value)
        except Exception as exc:  # noqa: BLE001 - best-effort overlay
            logger.warning("Secret Manager: could not load %s (%s): %s", field_name, secret_id, exc)


_LOCALHOST_MARKERS: tuple[str, ...] = ("localhost", "127.0.0.1")
_DEFAULT_PUBLIC_BASE_URL = "http://localhost:8000"


@dataclass(frozen=True)
class SubQEffectiveConfig:
    """Resolved SubQ Savant runtime configuration (Admin override > env > defaults)."""

    enabled: bool
    api_key: str | None
    api_key_source: Literal["admin_override", "env", "unset"]
    base_url: str
    model: str
    timeout_seconds: float


@dataclass(frozen=True)
class LocalVisionEffectiveConfig:
    """Resolved QVAC VisionPsy2 runtime configuration (Admin override > env > defaults)."""

    pwa_enabled: bool
    model_id: str
    endpoint: str | None
    api_key: str | None
    api_key_source: Literal["admin_override", "env", "unset"]


async def effective_subq_config(
    settings: Settings,
    session: AsyncSession | None = None,
    company_id: str | None = None,
) -> SubQEffectiveConfig:
    """Return effective SubQ Savant settings, checking platform runtime overrides first."""
    resolved_company_id = company_id or settings.DEFAULT_COMPANY_ID
    row = None
    if session is not None:
        try:
            from app.admin_repo import AdminRepository

            row = await AdminRepository(session).get_runtime_settings(resolved_company_id)
        except Exception:
            row = None

    admin_key = (getattr(row, "subq_api_key", None) or "").strip() if row else ""
    env_key = (settings.SUBQ_API_KEY or "").strip()
    if admin_key:
        eff_key: str | None = admin_key
        key_source: Literal["admin_override", "env", "unset"] = "admin_override"
    elif env_key:
        eff_key = env_key
        key_source = "env"
    else:
        eff_key = None
        key_source = "unset"

    admin_enabled = getattr(row, "subq_enabled", None) if row else None
    if admin_enabled is False:
        eff_enabled = False
    elif admin_enabled is True:
        eff_enabled = True
    else:
        eff_enabled = bool(settings.SUBQ_ENABLED or eff_key)

    eff_base_url = (
        (getattr(row, "subq_base_url", None) or "").strip()
        or (settings.SUBQ_BASE_URL or "https://api.subq.ai/v1").strip()
    ).rstrip("/")
    eff_model = (
        (getattr(row, "subq_model", None) or "").strip()
        or (settings.SUBQ_MODEL or "subq-savant-1.4").strip()
    )
    return SubQEffectiveConfig(
        enabled=eff_enabled,
        api_key=eff_key,
        api_key_source=key_source,
        base_url=eff_base_url,
        model=eff_model,
        timeout_seconds=float(settings.SUBQ_TIMEOUT_SECONDS),
    )


async def effective_local_vision_config(
    settings: Settings,
    session: AsyncSession | None = None,
    company_id: str | None = None,
) -> LocalVisionEffectiveConfig:
    """Return effective QVAC VisionPsy2 settings, checking platform runtime overrides first."""
    resolved_company_id = company_id or settings.DEFAULT_COMPANY_ID
    row = None
    if session is not None:
        try:
            from app.admin_repo import AdminRepository

            row = await AdminRepository(session).get_runtime_settings(resolved_company_id)
        except Exception:
            row = None

    admin_pwa = getattr(row, "local_vision_pwa_enabled", None) if row else None
    eff_pwa = bool(admin_pwa) if admin_pwa is not None else bool(settings.LOCAL_VISION_PWA_ENABLED)
    eff_model = (
        (getattr(row, "local_vision_model_id", None) or "").strip()
        or (settings.LOCAL_VISION_MODEL_ID or "qvac/VisionPsy2-490M").strip()
    )
    eff_endpoint = (
        (getattr(row, "local_vision_endpoint", None) or "").strip()
        or (settings.LOCAL_VISION_ENDPOINT or "").strip()
    ).rstrip("/") or None

    admin_key = (getattr(row, "local_vision_api_key", None) or "").strip() if row else ""
    env_key = (settings.LOCAL_VISION_API_KEY or "").strip()
    if admin_key:
        eff_key: str | None = admin_key
        key_source: Literal["admin_override", "env", "unset"] = "admin_override"
    elif env_key:
        eff_key = env_key
        key_source = "env"
    else:
        eff_key = None
        key_source = "unset"

    return LocalVisionEffectiveConfig(
        pwa_enabled=eff_pwa,
        model_id=eff_model,
        endpoint=eff_endpoint,
        api_key=eff_key,
        api_key_source=key_source,
    )


async def effective_public_base_url(
    settings: Settings,
    session: AsyncSession,
    company_id: str | None = None,
) -> str:
    """Return the effective public base URL, per-company override first.

    Priority: the per-company ``RuntimeSettingsORM.public_base_url`` override
    (settable live from Admin > Company Settings > "Public base URL") >
    ``Settings.PUBLIC_BASE_URL`` (env var / ``.env``).

    Unlike ``get_effective_reasoning_model_id()`` / ``get_effective_fast_model_id()``
    in ``app/agent_models.py`` (which run at agent-construction/import time on a
    throwaway loop and therefore need ``ephemeral_session_scope()``), this helper
    is always called from inside an already-running request handler that already
    has a live ``AsyncSession`` (``repo._session`` / ``admin_repo._session``), so
    it just takes that session directly and reads the DB per-request — no
    restart is required for an admin's Company Settings edit to take effect on
    the very next proposal/accept/ops link that gets built.

    Returns the URL with any trailing slash stripped, ready for
    ``f"{effective_public_base_url(...)}/some/path"`` string-building.
    """
    from app.admin_repo import AdminRepository

    resolved_company_id = company_id or settings.DEFAULT_COMPANY_ID
    try:
        admin_repo = AdminRepository(session)
        runtime = await admin_repo.get_runtime_settings(resolved_company_id)
        if runtime.public_base_url:
            return runtime.public_base_url.rstrip("/")
    except Exception:  # noqa: BLE001 - best-effort; fall back to env var below
        logger.warning(
            "effective_public_base_url: could not read runtime settings for "
            "company_id=%r, falling back to PUBLIC_BASE_URL env var",
            resolved_company_id,
            exc_info=True,
        )
    return (settings.PUBLIC_BASE_URL or "").rstrip("/")


def resolve_public_asset_url(
    url: str | None,
    settings: Settings | None = None,
) -> str | None:
    """Prefix relative portal assets (e.g. ``/client/landing/*.webp``) with ``APP_BASE_PATH``.

    When deployed behind a subpath proxy (like ``microsavings.vercel.app/aihotelconcierge``),
    a bare ``/client/landing/...`` URL resolves to the host root instead of the proxied
    Safari/Hotel app and hits the wrong SPA fallback. External URLs (``https://...``) and
    already-prefixed URLs are returned unchanged.
    """
    if not url:
        return url
    raw = str(url).strip()
    if not raw or raw.startswith(("http://", "https://", "data:", "blob:")):
        return raw
    if not raw.startswith("/"):
        return raw

    resolved = settings or get_settings()
    base_path = (resolved.APP_BASE_PATH or "").strip()
    if not base_path and resolved.PUBLIC_BASE_URL:
        from urllib.parse import urlparse

        parsed_path = (urlparse(resolved.PUBLIC_BASE_URL).path or "").rstrip("/")
        if parsed_path and parsed_path != "/":
            base_path = parsed_path

    if not base_path or base_path == "/":
        return raw
    norm_base = "/" + base_path.strip("/")
    if raw == norm_base or raw.startswith(f"{norm_base}/"):
        return raw
    if raw.startswith(("/client/landing/", "/static/")):
        return f"{norm_base}{raw}"
    return raw


def public_base_url_misconfigured(settings: Settings) -> str | None:
    """Return a warning message if `PUBLIC_BASE_URL` looks unset in a deployed env.

    "Deployed" is inferred from `GOOGLE_CLOUD_PROJECT` being set (Cloud Run /
    Agent Engine always set it; pure local dev normally does not). In that
    case a `PUBLIC_BASE_URL` that is still the literal default
    (`http://localhost:8000`) or otherwise contains `localhost`/`127.0.0.1`
    means proposal/accept/ops links (`app/live_safari.py::proposal_url`,
    the `accept_url`/`ops_link` f-strings in `app/fast_api_app.py`) will be
    built as unreachable localhost URLs and handed to real clients/staff —
    e.g. a client-facing "here's your proposal" link that 404s for anyone
    but the machine itself.

    There are now two independent ways to fix this, and the warning tells the
    admin about both: (1) the fast, no-redeploy, self-service fix — open the
    admin portal, go to Company Settings, and paste the real public URL into
    "Public base URL" (this sets `RuntimeSettingsORM.public_base_url`, which
    `effective_public_base_url()` reads on every request — no restart needed);
    or (2) re-deploy with `PUBLIC_BASE_URL=<service url>` set as an env var
    (see `deployment/deploy_cloud_run.sh`'s post-deploy instructions), which
    fixes the env-var-level default that the runtime override falls back to.
    Returns `None` when everything looks fine (including plain local dev,
    where `GOOGLE_CLOUD_PROJECT` is unset and `localhost` is the correct,
    intended value — this check must never fire for `make dev`).
    """
    if not settings.GOOGLE_CLOUD_PROJECT:
        return None
    base_url = settings.PUBLIC_BASE_URL or ""
    if base_url == _DEFAULT_PUBLIC_BASE_URL or any(
        marker in base_url for marker in _LOCALHOST_MARKERS
    ):
        return (
            "PUBLIC_BASE_URL is set to %r while GOOGLE_CLOUD_PROJECT=%r is set "
            "(this looks like a deployed environment, not local dev). Proposal, "
            "accept, and ops links will be built from this URL and handed to real "
            "clients/staff. FIX IT NOW WITHOUT A REDEPLOY: log into the admin "
            "portal, go to Company Settings, and paste your real service URL "
            "into the \"Public base URL\" field, then save — this takes effect "
            "immediately on the next link that gets built, no restart required. "
            "(Alternatively, re-deploy with PUBLIC_BASE_URL=<your Cloud Run "
            "service URL> set as an env var — see deployment/deploy_cloud_run.sh's "
            "post-deploy instructions — which fixes the underlying default too.)"
        ) % (base_url, settings.GOOGLE_CLOUD_PROJECT)
    return None


@lru_cache
def get_settings() -> Settings:
    """Return the process-wide cached `Settings` instance."""
    return Settings()


async def get_company_settings(
    settings: Settings, session: AsyncSession, company_id: str
) -> dict:
    """Return merged settings for a company, falling back to global defaults.

    Returns company branding fields alongside business-policy defaults
    (``DEPOSIT_PCT``, ``MAX_DISCOUNT_PCT``) merged with per-company runtime
    overrides from the ``runtime_settings`` table. When a runtime override is
    set, it wins over the env-var global default.

    If the company does not exist, only the global defaults are returned
    (branding fields fall back to ``None``).
    """
    from app.admin_repo import AdminRepository

    admin_repo = AdminRepository(session)
    company = await admin_repo.get_company(company_id)
    runtime = await admin_repo.get_runtime_settings(company_id)

    return {
        "deposit_pct": (
            runtime.deposit_pct if runtime.deposit_pct is not None else settings.DEPOSIT_PCT
        ),
        "max_discount_pct": (
            runtime.max_discount_pct if runtime.max_discount_pct is not None else settings.MAX_DISCOUNT_PCT
        ),
        "company_id": company.id if company else None,
        "company_name": company.name if company else None,
        "slug": company.slug if company else None,
        "brand_color": company.brand_color if company else None,
    }
