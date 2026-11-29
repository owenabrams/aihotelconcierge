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
# Builds both frontends and deploys the FastAPI service (portals, REST API,
# webhooks, state store) to Cloud Run (plan §2.11 step 3). Run this after
# deployment/setup_gcp.sh and deployment/deploy_agent_engine.sh.
#
# Usage:
#   PROJECT_ID=my-project REGION=us-central1 \
#   AGENT_ENGINE_RESOURCE=projects/.../reasoningEngines/... \
#   CLOUDSQL_CONNECTION_NAME=my-project:us-central1:safari-onboarding-db \
#   DATABASE_URL='postgresql+asyncpg://safari:pass@/safari_cases?host=/cloudsql/my-project:us-central1:safari-onboarding-db' \
#   ./deployment/deploy_cloud_run.sh
#
# GOOGLE_GENAI_USE_VERTEXAI selects which Gemini path the deployed service
# uses (default: TRUE, i.e. Vertex AI — requires REGION to be a valid Vertex
# AI region and the WEB_SA_EMAIL service account to have roles/aiplatform.user,
# both handled by deployment/setup_gcp.sh). Set it to FALSE to use the plain
# Gemini Developer API instead (simpler: no Vertex region/IAM requirements,
# just a GOOGLE_API_KEY in Secret Manager — see deployment/setup_gcp.sh's
# GOOGLE_API_KEY secret, which this script wires in either way so switching
# modes later only requires --set-env-vars, not a new secret).

set -euo pipefail

PROJECT_ID="${PROJECT_ID:-${GOOGLE_CLOUD_PROJECT:-$(gcloud config get-value project 2>/dev/null || true)}}"
REGION="${REGION:-${GOOGLE_CLOUD_LOCATION:-us-central1}}"
SERVICE_NAME="${SERVICE_NAME:-safari-onboarding}"
WEB_SA_EMAIL="${WEB_SA_EMAIL:-safari-web@${PROJECT_ID}.iam.gserviceaccount.com}"
CLOUDSQL_CONNECTION_NAME="${CLOUDSQL_CONNECTION_NAME:-}"
AGENT_ENGINE_RESOURCE="${AGENT_ENGINE_RESOURCE:-}"
DATABASE_URL="${DATABASE_URL:-}"
GOOGLE_GENAI_USE_VERTEXAI="${GOOGLE_GENAI_USE_VERTEXAI:-TRUE}"
AGENT_MODEL_FAST="${AGENT_MODEL_FAST:-}"
AGENT_MODEL_REASONING="${AGENT_MODEL_REASONING:-}"
# Optional: the public base URL of this service (Stripe Checkout success/
# cancel URLs, proposal links, ops notification links). Not knowable until
# after the first deploy (Cloud Run assigns the URL), so on a first deploy
# leave this unset and follow the "Next steps" printed at the end; on
# subsequent deploys of an existing service, set it so --set-env-vars (which
# replaces the whole runtime env var list every time, not just add to it)
# doesn't silently drop it.
PUBLIC_BASE_URL="${PUBLIC_BASE_URL:-}"
# Production must use a real email provider. The corresponding API key stays
# in Secret Manager; this non-secret selector and sender are validated by the
# application before Cloud Run serves traffic.
EMAIL_PROVIDER="${EMAIL_PROVIDER:-resend}"
# Optional: verified Resend sender address, e.g.
# 'Big Ten Safaris <onboarding@yourdomain.com>'. Only used when
# EMAIL_PROVIDER=resend; falls back to SALESPERSON_EMAIL, then Resend's
# shared sandbox sender (which can only deliver to your own Resend account
# email until a domain is verified).
RESEND_FROM_EMAIL="${RESEND_FROM_EMAIL:-}"
SALESPERSON_EMAIL="${SALESPERSON_EMAIL:-}"
ARTIFACTS_BUCKET="${ARTIFACTS_BUCKET:-${PROJECT_ID}-safari-artifacts}"
MEDIA_BUCKET="${MEDIA_BUCKET:-${PROJECT_ID}-safari-media}"
# Optional Cloud Tasks memoir worker delivery (see deployment/setup_cloud_tasks.sh
# and app/tasks/cloud_tasks.py). Unset by default so memoir delivery stays on
# the DB-claim polling fallback until the queue and IAM binding are created.
CLOUD_TASKS_QUEUE_PATH="${CLOUD_TASKS_QUEUE_PATH:-}"
CLOUD_TASKS_SERVICE_ACCOUNT_EMAIL="${CLOUD_TASKS_SERVICE_ACCOUNT_EMAIL:-}"
MEMOIR_WORKER_AUDIENCE="${MEMOIR_WORKER_AUDIENCE:-}"
# Optional: bakes a real Identity Platform Web API key into BOTH the
# admin-portal and ops-portal builds (each portal's api.ts's
# isFirebaseConfigured()), so their Login screens do real one-click
# email/password auth instead of the AUTH_DISABLED dev-token fallback.
# `gcloud run deploy --source` has no documented way to pass a Docker
# `--build-arg` through to the Dockerfile, so when this is set we build+push
# the image with `docker build --build-arg` locally instead of using --source
# (see the branch below).
VITE_FIREBASE_API_KEY="${VITE_FIREBASE_API_KEY:-}"

if [[ -z "${PROJECT_ID}" ]]; then
  echo "ERROR: no project set. Pass PROJECT_ID=... or run 'gcloud config set project <id>' first." >&2
  exit 1
fi

if [[ -z "${AGENT_ENGINE_RESOURCE}" && -f .env.agent_engine_resource ]]; then
  # shellcheck disable=SC1091
  source .env.agent_engine_resource
fi

if [[ -z "${AGENT_ENGINE_RESOURCE}" ]]; then
  echo "WARNING: AGENT_ENGINE_RESOURCE is not set. Deploying without it means chat"
  echo "         turns will fall back to the in-process ADK runner instead of Agent"
  echo "         Runtime — fine for a Cloud-Run-only deploy, not the hybrid path."
  echo "         Run deployment/deploy_agent_engine.sh first if that's not intended."
fi

if [[ -z "${CLOUDSQL_CONNECTION_NAME}" ]]; then
  echo "NOTE: CLOUDSQL_CONNECTION_NAME is not set — deploying without Cloud SQL"
  echo "      (suitable for Neon Postgres or other external DB)."
fi

if [[ -z "${DATABASE_URL}" ]]; then
  echo "WARNING: DATABASE_URL is not set — the container will default to sqlite"
  echo "         (fine for local dev, not suitable for production)."
fi

# Cloud Run is always a production deployment: application startup rejects
# AUTH_DISABLED=true, so never derive it from frontend build settings here.
# Validate all required production inputs before an expensive, side-effecting
# frontend build begins.
if [[ "${AUTH_DISABLED:-false}" != "false" ]]; then
  echo "ERROR: Cloud Run deployments require AUTH_DISABLED=false." >&2
  exit 1
fi
if [[ -z "${VITE_FIREBASE_API_KEY:-}" ]]; then
  echo "ERROR: VITE_FIREBASE_API_KEY is required for real Identity Platform sign-in." >&2
  exit 1
fi
if [[ "${EMAIL_PROVIDER}" == "resend" && -z "${RESEND_FROM_EMAIL}" ]]; then
  echo "ERROR: RESEND_FROM_EMAIL is required when EMAIL_PROVIDER=resend." >&2
  exit 1
fi
if [[ "${EMAIL_PROVIDER}" == "sendgrid" && -z "${SALESPERSON_EMAIL:-}" ]]; then
  echo "ERROR: SALESPERSON_EMAIL is required when EMAIL_PROVIDER=sendgrid." >&2
  exit 1
fi
if [[ "${EMAIL_PROVIDER}" != "resend" && "${EMAIL_PROVIDER}" != "sendgrid" ]]; then
  echo "ERROR: EMAIL_PROVIDER must be resend or sendgrid for Cloud Run." >&2
  exit 1
fi

echo "== Safari Onboarding: deploy Cloud Run service =="
echo "Project: ${PROJECT_ID}"
echo "Region:  ${REGION}"
echo "Service: ${SERVICE_NAME}"
echo "Gemini path: $([[ "$(echo "${GOOGLE_GENAI_USE_VERTEXAI:-}" | tr '[:lower:]' '[:upper:]')" == "TRUE" ]] && echo "Vertex AI" || echo "Gemini Developer API (GOOGLE_API_KEY)")"
echo

echo "-- Building frontends (make build-frontend) --"
make build-frontend

echo

# Build the deploy args array, making Cloud SQL optional for Neon users.
# Optional per-deploy model overrides -- useful when the default model IDs in
# app/settings.py aren't available as Vertex AI publisher models in this
# project/region yet (Vertex AI's set of GA model ids can lag the Gemini
# Developer API's). Only appended when explicitly set, so the container falls
# back to app/settings.py's defaults otherwise. Built into ENV_VARS (not a
# separate --update-env-vars) because gcloud run deploy rejects combining
# --set-env-vars with --update-env-vars in the same invocation.
# Derive FIREBASE_AUTH_ENABLED from whether a Firebase API key is configured.
# When VITE_FIREBASE_API_KEY is empty, the admin/ops portals use dev-token
# login. The backend must match: FIREBASE_AUTH_ENABLED=false tells it to
# accept dev tokens for staff login without a real Identity Platform project.
FIREBASE_AUTH_ENABLED_DERIVED="${FIREBASE_AUTH_ENABLED:-}"
if [[ -z "${FIREBASE_AUTH_ENABLED_DERIVED}" ]]; then
  if [[ -n "${VITE_FIREBASE_API_KEY}" ]]; then
    FIREBASE_AUTH_ENABLED_DERIVED="true"
  else
    FIREBASE_AUTH_ENABLED_DERIVED="false"
    echo "Firebase: FIREBASE_AUTH_ENABLED=false (dev-token staff login — no VITE_FIREBASE_API_KEY)"
  fi
fi

# PUBLIC_BASE_URL defaults to the known service URL when not explicitly set.
# This avoids the localhost:8000 default on Cloud Run and preserves the
# value across redeploys (--set-env-vars replaces the whole list, so if this
# isn't in the base string a redeploy silently drops a patch applied via
# --update-env-vars).
PUBLIC_BASE_URL_DERIVED="${PUBLIC_BASE_URL:-https://safari-onboarding-4tzqaom6qq-uc.a.run.app}"

ENV_VARS="ENVIRONMENT=production,GOOGLE_GENAI_USE_VERTEXAI=${GOOGLE_GENAI_USE_VERTEXAI},GOOGLE_CLOUD_PROJECT=${PROJECT_ID},GOOGLE_CLOUD_LOCATION=${REGION},AGENT_ENGINE_RESOURCE=${AGENT_ENGINE_RESOURCE},DATABASE_URL=${DATABASE_URL},PUBLIC_BASE_URL=${PUBLIC_BASE_URL_DERIVED},ARTIFACTS_BUCKET=${ARTIFACTS_BUCKET},MEDIA_PROVIDER=gcs,MEDIA_BUCKET=${MEDIA_BUCKET},AUTH_DISABLED=false,FIREBASE_AUTH_ENABLED=${FIREBASE_AUTH_ENABLED_DERIVED},EMAIL_PROVIDER=${EMAIL_PROVIDER}"
echo "Production storage: ARTIFACTS_BUCKET=${ARTIFACTS_BUCKET}, MEDIA_PROVIDER=gcs, MEDIA_BUCKET=${MEDIA_BUCKET}"
echo "AUTH_DISABLED=false (required in production)"
echo "EMAIL_PROVIDER=${EMAIL_PROVIDER} (real provider required in production)"
if [[ -n "${AGENT_MODEL_FAST}" ]]; then
  ENV_VARS="${ENV_VARS},AGENT_MODEL_FAST=${AGENT_MODEL_FAST}"
  echo "Model override: AGENT_MODEL_FAST=${AGENT_MODEL_FAST}"
fi
if [[ -n "${AGENT_MODEL_REASONING}" ]]; then
  ENV_VARS="${ENV_VARS},AGENT_MODEL_REASONING=${AGENT_MODEL_REASONING}"
  echo "Model override: AGENT_MODEL_REASONING=${AGENT_MODEL_REASONING}"
fi
if [[ -n "${PUBLIC_BASE_URL}" ]]; then
  ENV_VARS="${ENV_VARS},PUBLIC_BASE_URL=${PUBLIC_BASE_URL}"
  echo "PUBLIC_BASE_URL=${PUBLIC_BASE_URL}"
fi
if [[ -n "${RESEND_FROM_EMAIL}" ]]; then
  ENV_VARS="${ENV_VARS},RESEND_FROM_EMAIL=${RESEND_FROM_EMAIL}"
  echo "RESEND_FROM_EMAIL=${RESEND_FROM_EMAIL}"
fi
if [[ -n "${SALESPERSON_EMAIL}" ]]; then
  ENV_VARS="${ENV_VARS},SALESPERSON_EMAIL=${SALESPERSON_EMAIL}"
  echo "SALESPERSON_EMAIL=${SALESPERSON_EMAIL}"
fi
# Make a bare visit to '/' land on the Big Ten Safaris cinematic landing page
# (see app/settings.py LANDING_DEFAULT_OUTFITTER_SLUG). Default to the active
# outfitter so a full redeploy never silently drops the root redirect; pass an
# explicit empty value to return to the plain client portal root.
LANDING_DEFAULT_OUTFITTER_SLUG="${LANDING_DEFAULT_OUTFITTER_SLUG:-bigtensafaris}"
if [[ -n "${LANDING_DEFAULT_OUTFITTER_SLUG}" ]]; then
  ENV_VARS="${ENV_VARS},LANDING_DEFAULT_OUTFITTER_SLUG=${LANDING_DEFAULT_OUTFITTER_SLUG}"
  echo "LANDING_DEFAULT_OUTFITTER_SLUG=${LANDING_DEFAULT_OUTFITTER_SLUG}"
fi
# Cloud Tasks memoir worker delivery (deployment/setup_cloud_tasks.sh). Only
# thread through when the queue is configured; PROJECT_ID/REGION double as the
# queue's owner project and region. Unset CLOUD_TASKS_* keeps the DB-claim
# polling fallback.
if [[ -n "${CLOUD_TASKS_QUEUE_PATH}" ]]; then
  ENV_VARS="${ENV_VARS},CLOUD_TASKS_QUEUE_PATH=${CLOUD_TASKS_QUEUE_PATH},CLOUD_TASKS_PROJECT=${PROJECT_ID},CLOUD_TASKS_REGION=${REGION}"
  echo "Cloud Tasks memoir queue: ${CLOUD_TASKS_QUEUE_PATH}"
  if [[ -n "${CLOUD_TASKS_SERVICE_ACCOUNT_EMAIL}" ]]; then
    ENV_VARS="${ENV_VARS},CLOUD_TASKS_SERVICE_ACCOUNT_EMAIL=${CLOUD_TASKS_SERVICE_ACCOUNT_EMAIL}"
    echo "Cloud Tasks OIDC service account: ${CLOUD_TASKS_SERVICE_ACCOUNT_EMAIL}"
  fi
  if [[ -n "${MEMOIR_WORKER_AUDIENCE}" ]]; then
    ENV_VARS="${ENV_VARS},MEMOIR_WORKER_AUDIENCE=${MEMOIR_WORKER_AUDIENCE}"
    echo "MEMOIR_WORKER_AUDIENCE=${MEMOIR_WORKER_AUDIENCE}"
  fi
fi
DEPLOY_ARGS=(
  --project "${PROJECT_ID}"
  --region "${REGION}"
  --service-account "${WEB_SA_EMAIL}"
  --set-secrets "STRIPE_API_KEY=STRIPE_API_KEY:latest,STRIPE_WEBHOOK_SECRET=STRIPE_WEBHOOK_SECRET:latest,GOOGLE_MAPS_API_KEY=GOOGLE_MAPS_API_KEY:latest,GOOGLE_API_KEY=GOOGLE_API_KEY:latest,SENDGRID_API_KEY=SENDGRID_API_KEY:latest,RESEND_API_KEY=RESEND_API_KEY:latest,INTERNAL_API_TOKEN=INTERNAL_API_TOKEN:latest,PROPOSAL_TOKEN_SECRET=PROPOSAL_TOKEN_SECRET:latest,MAPBOX_ACCESS_TOKEN=MAPBOX_ACCESS_TOKEN:latest"
  --set-env-vars "${ENV_VARS}"
  --allow-unauthenticated
  --min-instances 0
  --startup-probe "httpGet.path=/ready,httpGet.port=8080,initialDelaySeconds=0,timeoutSeconds=3,periodSeconds=5,failureThreshold=12"
  --liveness-probe "httpGet.path=/health,httpGet.port=8080,timeoutSeconds=3,periodSeconds=10,failureThreshold=3"
)

if [[ -n "${CLOUDSQL_CONNECTION_NAME}" ]]; then
  DEPLOY_ARGS+=(--add-cloudsql-instances "${CLOUDSQL_CONNECTION_NAME}")
  echo "Cloud SQL: ${CLOUDSQL_CONNECTION_NAME}"
else
  echo "Cloud SQL: (none -- using external database)"
fi

if [[ -n "${VITE_FIREBASE_API_KEY}" ]]; then
  # `gcloud run deploy --source` builds via Cloud Build with no documented
  # way to pass a Docker --build-arg through to the Dockerfile, so bake
  # VITE_FIREBASE_API_KEY in with a local `docker build` + push instead, then
  # deploy that image by reference.
  echo "-- Building image locally with VITE_FIREBASE_API_KEY baked into the admin-portal and ops-portal builds --"
  IMAGE="us-central1-docker.pkg.dev/${PROJECT_ID}/cloud-run-source-deploy/${SERVICE_NAME}:$(date +%Y%m%d-%H%M%S)"
  docker build --platform linux/amd64 --build-arg "VITE_FIREBASE_API_KEY=${VITE_FIREBASE_API_KEY}" -t "${IMAGE}" .
  docker push "${IMAGE}"
  DEPLOY_ARGS+=(--image "${IMAGE}")
  echo "Firebase: VITE_FIREBASE_API_KEY baked into admin-portal + ops-portal builds (real Identity Platform sign-in)"
else
  echo "-- No VITE_FIREBASE_API_KEY set: deploying via Cloud Build (--source)"
  echo "   Admin/Ops portals will use dev-token auth fallback until a real"
  echo "   Firebase/Identity Platform project is configured."
  DEPLOY_ARGS+=(--source .)
fi

echo
echo "-- Deploying to Cloud Run --"

gcloud run deploy "${SERVICE_NAME}" "${DEPLOY_ARGS[@]}"

SERVICE_URL="$(gcloud run services describe "${SERVICE_NAME}" \
  --project "${PROJECT_ID}" --region "${REGION}" --format='value(status.url)')"

cat <<EOF

== Deployed ==

Service URL: ${SERVICE_URL}

Next steps:
  1. Configure the Stripe webhook endpoint in the Stripe dashboard
     (Developers -> Webhooks -> Add endpoint):
       ${SERVICE_URL}/api/webhooks/stripe
     Select event: checkout.session.completed (and checkout.session.async_payment_succeeded
     if using async payment methods). Copy the resulting signing secret into
     STRIPE_WEBHOOK_SECRET:
       gcloud secrets versions add STRIPE_WEBHOOK_SECRET --data-file=- <<< "whsec_..."
     then redeploy (secrets are read at container start).

  2. If PUBLIC_BASE_URL is not already set to ${SERVICE_URL} (used for
     Stripe Checkout success/cancel URLs, proposal links, ops notification
     links), re-run this script with PUBLIC_BASE_URL=${SERVICE_URL} set (do
     NOT use a bare 'gcloud run services update --set-env-vars PUBLIC_BASE_URL=...'
     -- --set-env-vars replaces the *entire* runtime env var list every time,
     so a bare update like that silently drops DATABASE_URL and every other
     env var this script set). If you must patch env vars directly instead of
     re-running this script, use '--update-env-vars' (merges) not
     '--set-env-vars' (replaces).

  3. Grant staff users the ops-portal custom claim:
       uv run python deployment/set_staff_claim.py --email ops@yourcompany.com --project ${PROJECT_ID}

  4. Verify the new revision without sending email or mutating data:
       curl --fail ${SERVICE_URL}/health
       curl --fail ${SERVICE_URL}/ready
     /health is Cloud Run's startup/liveness probe. /ready checks database
     reachability and the production configuration only; it does not call
     email, storage, payment, or agent providers.

  5. Production email requires the selected provider's real Secret Manager
     key and a verified sender (validated at startup). For Resend, configure:
       gcloud secrets versions add RESEND_API_KEY --data-file=- <<< "re_..."
       EMAIL_PROVIDER=resend RESEND_FROM_EMAIL="Big Ten Safaris <onboarding@yourdomain.com>" \\
       VITE_FIREBASE_API_KEY="..." ./deployment/deploy_cloud_run.sh
     (or EMAIL_PROVIDER=sendgrid with SENDGRID_API_KEY, if you have a
     SendGrid account instead). RESEND_FROM_EMAIL must be on a domain
     verified in your Resend account, or Resend will reject the send.
EOF
