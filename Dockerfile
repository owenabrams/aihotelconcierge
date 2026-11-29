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
#
# Multi-stage Cloud Run image for the Safari Onboarding FastAPI service
# (plan §2.11, Task 12). This image serves `app/fast_api_app:app` only —
# agents themselves are deployed separately to Vertex AI Agent Runtime via
# `deployment/deploy_agent_engine.sh` (the hybrid split described in
# deployment/README.md).
#
# Build:  docker build -t safari-onboarding .
# Run:    docker run -p 8080:8080 --env-file .env safari-onboarding
#
# NOTE: this Dockerfile was authored and structurally reviewed in an
# environment with no docker daemon available (see deployment/README.md,
# "Container build validation"); it has not been executed with
# `docker build` in this session. `bash -n`-equivalent review (careful
# read-through against the Dockerfile grammar + `hadolint`-style checks by
# hand) was performed instead. Validate with a real `docker build` before
# first production deploy.

# ---------------------------------------------------------------------------
# Stage 1: build all three React portals (client-portal, ops-portal,
# admin-portal)
# ---------------------------------------------------------------------------
FROM node:22-slim AS frontend-builder

WORKDIR /build

# Each portal's vite.config.ts writes its build output to a path relative to
# its own directory: outDir: "../../app/static/<portal>" (two levels up from
# frontend/<portal>/, matching the real repo layout: <repo-root>/frontend/
# <portal>/ -> <repo-root>/app/static/<portal>). Mirror that same two-level
# nesting here (/build/frontend/<portal>/) so the relative path resolves to
# /build/app/static/<portal> instead of escaping above /build entirely.
COPY frontend/client-portal/package.json frontend/client-portal/package-lock.json ./frontend/client-portal/
RUN cd frontend/client-portal && npm ci

COPY frontend/ops-portal/package.json frontend/ops-portal/package-lock.json ./frontend/ops-portal/
RUN cd frontend/ops-portal && npm ci

COPY frontend/admin-portal/package.json frontend/admin-portal/package-lock.json ./frontend/admin-portal/
RUN cd frontend/admin-portal && npm ci

# Shared design tokens CSS imported by all three portals via each portal's
# vite.config.ts alias ("@wanderlust-tokens" -> ../shared/wanderlust-tokens.css,
# i.e. one level up from frontend/<portal>/ -> frontend/shared/). Omitting
# this breaks every portal's production build with an ENOENT on
# wanderlust-tokens.css.
COPY frontend/shared/ ./frontend/shared/

COPY frontend/client-portal/ ./frontend/client-portal/
COPY frontend/ops-portal/ ./frontend/ops-portal/
COPY frontend/admin-portal/ ./frontend/admin-portal/

# Optional build-time Identity Platform Web API key for the admin AND ops
# portals. When set, both frontend/admin-portal/src/api.ts's and
# frontend/ops-portal/src/api.ts's isFirebaseConfigured() become true and
# each Login screen exchanges email/password for a real Identity Platform ID
# token (one-click, industry-standard sign-in) instead of falling back to
# the AUTH_DISABLED dev-token path. Vite only inlines env vars present at
# `npm run build` time (it does not read this from the runtime container),
# so it must be supplied here as a Docker build ARG, not a Cloud Run
# --set-env-vars runtime env var. Setting it once before both `npm run
# build` invocations below bakes it into both portals.
ARG VITE_FIREBASE_API_KEY=""
ENV VITE_FIREBASE_API_KEY=${VITE_FIREBASE_API_KEY}

# Optional subpath mount prefix for Vite base (e.g. "/aihotelconcierge" when
# proxied behind Vercel at https://microsavings.vercel.app/aihotelconcierge).
ARG VITE_BASE_PATH=""
ENV VITE_BASE_PATH=${VITE_BASE_PATH}

# Each portal's vite.config.ts writes its build output straight to
# ../../app/static/{client-portal,ops-portal,admin-portal} when built from
# frontend/<portal>/ — here that resolves to /build/app/static/*, which
# stage 2 copies out of by absolute path below.
RUN cd frontend/client-portal && npm run build
RUN cd frontend/ops-portal && npm run build
RUN cd frontend/admin-portal && npm run build

# ---------------------------------------------------------------------------
# Stage 2: Python runtime image
# ---------------------------------------------------------------------------
FROM python:3.11-slim AS runtime

# Pin uv via the official distroless uv image (no pip-installed uv, no
# extra build tooling needed in the final image).
COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /usr/local/bin/

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PATH="/code/.venv/bin:$PATH"

WORKDIR /code

# Install dependencies first (better layer caching): only pyproject.toml +
# uv.lock invalidate this layer, not every app/ source change.
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

# App source.
COPY app/ ./app/

# pyproject.toml declares readme = "README.md" for hatchling's package
# metadata; the second `uv sync` below (which installs the `app` package
# itself, not just its deps) fails with "Readme file does not exist" if this
# isn't present.
COPY README.md ./

# Built frontend assets (client-portal + ops-portal + admin-portal), served
# by fast_api_app under /client/, /ops/, and /admin/.
COPY --from=frontend-builder /build/app/static/ ./app/static/

# Finish syncing the project itself now that app/ is present (installs the
# `app` package per pyproject.toml's hatchling wheel target).
RUN uv sync --frozen --no-dev

# Non-root runtime user.
RUN groupadd --system safari && useradd --system --gid safari --create-home safari
RUN chown -R safari:safari /code
USER safari

# Cloud Run injects $PORT at runtime (defaults to 8080 for local/manual runs).
ENV PORT=8080
EXPOSE 8080

CMD ["/bin/sh", "-c", "exec uvicorn app.fast_api_app:app --host 0.0.0.0 --port ${PORT:-8080} --proxy-headers --forwarded-allow-ips='*'"]
