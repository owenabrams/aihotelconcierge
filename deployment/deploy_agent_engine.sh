#!/usr/bin/env bash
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
# Deploys the Safari Coordinator agent graph to Vertex AI Agent Runtime
# (plan §2.11 step 2). This is the "agent half" of the hybrid deploy — the
# FastAPI service (portals, webhooks, DB) is deployed separately by
# deployment/deploy_cloud_run.sh and talks to whatever this script deploys
# via the AGENT_ENGINE_RESOURCE env var.
#
# Canonical path: `agents-cli deploy` (deployment_target=agent_runtime),
# which discovers app/agent_engine_app.py's module-level `agent_runtime`
# object and uploads it. If `agents-cli` (the `google-agents-cli` PyPI
# package) is not installed/configured in this environment, this script
# falls back to a documented `agent_engines.create(...)` call using
# `google-cloud-aiplatform`'s `vertexai.agent_engines` API directly —
# the same API `agents-cli deploy` itself calls under the hood.
#
# Usage:
#   PROJECT_ID=my-project REGION=us-central1 ./deployment/deploy_agent_engine.sh
#
# Writes the resulting Agent Engine resource name to stdout and to
# .env.agent_engine_resource (a one-line file: AGENT_ENGINE_RESOURCE=...)
# so it can be sourced into .env or passed to deploy_cloud_run.sh.

set -euo pipefail

PROJECT_ID="${PROJECT_ID:-${GOOGLE_CLOUD_PROJECT:-$(gcloud config get-value project 2>/dev/null || true)}}"
REGION="${REGION:-${GOOGLE_CLOUD_LOCATION:-us-central1}}"
AGENT_SA_EMAIL="${AGENT_SA_EMAIL:-safari-agent@${PROJECT_ID}.iam.gserviceaccount.com}"
DISPLAY_NAME="${AGENT_ENGINE_DISPLAY_NAME:-safari-onboarding-coordinator}"
OUT_FILE="${OUT_FILE:-.env.agent_engine_resource}"

if [[ -z "${PROJECT_ID}" ]]; then
  echo "ERROR: no project set. Pass PROJECT_ID=... or run 'gcloud config set project <id>' first." >&2
  exit 1
fi

echo "== Safari Onboarding: deploy agents to Vertex AI Agent Runtime =="
echo "Project: ${PROJECT_ID}"
echo "Region:  ${REGION}"
echo "Agent runtime service account: ${AGENT_SA_EMAIL}"
echo

if command -v agents-cli >/dev/null 2>&1 && [[ -f "agents-cli-manifest.yaml" || -f ".agents-cli.yaml" || -f "deployment_metadata.json" ]]; then
  echo "-- agents-cli detected with project config present: using canonical 'agents-cli deploy' --"
  agents-cli deploy \
    --deployment-target agent_runtime \
    --project "${PROJECT_ID}" \
    --region "${REGION}"
  echo
  echo "agents-cli deploy finished. Check its output above for the deployed"
  echo "Agent Engine resource name (also visible via:"
  echo "  gcloud ai reasoning-engines list --project ${PROJECT_ID} --region ${REGION}"
  echo ") and set AGENT_ENGINE_RESOURCE to it before deploying Cloud Run."
  exit 0
fi

cat <<EOF
-- agents-cli not available (or no agents-cli project config found) --

Canonical command, once agents-cli is installed and configured
('uv tool install google-agents-cli' then 'agents-cli scaffold enhance
--deployment-target agent_runtime', see deployment/README.md):

  agents-cli deploy --deployment-target agent_runtime --project ${PROJECT_ID} --region ${REGION}

Falling back to a direct 'vertexai.agent_engines.create(...)' call using
the already-installed google-cloud-aiplatform[agent_engines] dependency
(the same underlying API agents-cli deploy uses).
EOF

echo
echo "-- Verifying agent_engines API is importable --"
uv run python -c "from vertexai import agent_engines; print('ok')"

echo
echo "-- Exporting pinned requirements from uv.lock (agent_engines.create needs a"
echo "   requirements list/file, not pyproject.toml directly) --"
REQUIREMENTS_FILE="$(mktemp -t safari-agent-requirements.XXXXXX.txt)"
trap 'rm -f "${REQUIREMENTS_FILE}"' EXIT
uv export --no-dev --format requirements.txt -o "${REQUIREMENTS_FILE}"

echo
echo "-- Deploying app/agent_engine_app.py:agent_runtime via agent_engines.create --"

RESOURCE_NAME=$(uv run python - "$PROJECT_ID" "$REGION" "$AGENT_SA_EMAIL" "$DISPLAY_NAME" "$REQUIREMENTS_FILE" <<'PYEOF'
"""Fallback deploy: agent_engines.create(...) matching the installed
google-cloud-aiplatform API (verified via `uv run python -c
"from vertexai import agent_engines"` per plan §2.11/Task 12 — see
deployment/README.md for how to re-verify the signature after upgrading
google-cloud-aiplatform, since agent_engines.create's kwargs have changed
across versions). `requirements` takes a path to a requirements.txt (or a
list of requirement strings) — never a pyproject.toml path directly.
"""
import sys

import vertexai
from vertexai import agent_engines

from app.agent_engine_app import agent_runtime

project_id, region, agent_sa_email, display_name, requirements_file = sys.argv[1:6]

vertexai.init(project=project_id, location=region)

remote_app = agent_engines.create(
    agent_runtime,
    requirements=requirements_file,
    extra_packages=["app"],
    display_name=display_name,
    description="Safari Coordinator agent graph — MVP INQUIRY_RECEIVED..DEPOSIT_PAID",
    service_account=agent_sa_email,
)

print(remote_app.resource_name)
PYEOF
)

echo "${RESOURCE_NAME}"
echo "AGENT_ENGINE_RESOURCE=${RESOURCE_NAME}" > "${OUT_FILE}"

cat <<EOF

== Deployed ==

AGENT_ENGINE_RESOURCE=${RESOURCE_NAME}

Written to ${OUT_FILE}. Add it to your .env (local) or pass it to
deploy_cloud_run.sh, e.g.:

  export AGENT_ENGINE_RESOURCE="${RESOURCE_NAME}"
  ./deployment/deploy_cloud_run.sh
EOF
