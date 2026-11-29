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
# Idempotent one-time GCP project setup for the Safari Onboarding service
# (plan §2.11 step 1): enables required APIs, creates the two least-
# privilege service accounts, creates placeholder secrets (if missing),
# and provisions Cloud SQL Postgres + the artifacts GCS bucket.
#
# Safe to re-run: every `gcloud ... create` is guarded by an existence
# check first, so re-running this script after a partial failure (or just
# to pick up a newly-added secret) is a no-op for anything already in
# place.
#
# Usage:
#   PROJECT_ID=my-project REGION=us-central1 ./deployment/setup_gcp.sh
# or just:
#   ./deployment/setup_gcp.sh   # uses gcloud's currently configured project

set -euo pipefail

PROJECT_ID="${PROJECT_ID:-${GOOGLE_CLOUD_PROJECT:-$(gcloud config get-value project 2>/dev/null || true)}}"
REGION="${REGION:-${GOOGLE_CLOUD_LOCATION:-us-central1}}"
SQL_TIER="${SQL_TIER:-db-f1-micro}"
SQL_INSTANCE="${SQL_INSTANCE:-safari-onboarding-db}"
SQL_DATABASE="${SQL_DATABASE:-safari_cases}"
SQL_ROOT_PASSWORD="${SQL_ROOT_PASSWORD:-}"
ARTIFACTS_BUCKET="${ARTIFACTS_BUCKET:-${PROJECT_ID}-safari-artifacts}"
MEDIA_BUCKET="${MEDIA_BUCKET:-${PROJECT_ID}-safari-media}"
WEB_SA_NAME="${WEB_SA_NAME:-safari-web}"
AGENT_SA_NAME="${AGENT_SA_NAME:-safari-agent}"

if [[ -z "${PROJECT_ID}" ]]; then
  echo "ERROR: no project set. Pass PROJECT_ID=... or run 'gcloud config set project <id>' first." >&2
  exit 1
fi

WEB_SA_EMAIL="${WEB_SA_NAME}@${PROJECT_ID}.iam.gserviceaccount.com"
AGENT_SA_EMAIL="${AGENT_SA_NAME}@${PROJECT_ID}.iam.gserviceaccount.com"

echo "== Safari Onboarding: GCP setup =="
echo "Project: ${PROJECT_ID}"
echo "Region:  ${REGION}"
echo

gcloud config set project "${PROJECT_ID}" >/dev/null

# ---------------------------------------------------------------------------
# 1. Enable required APIs
# ---------------------------------------------------------------------------
echo "-- Enabling APIs --"
gcloud services enable \
  aiplatform.googleapis.com \
  run.googleapis.com \
  cloudbuild.googleapis.com \
  secretmanager.googleapis.com \
  sqladmin.googleapis.com \
  identitytoolkit.googleapis.com \
  cloudtrace.googleapis.com \
  logging.googleapis.com \
  mapstools.googleapis.com \
  storage.googleapis.com \
  --project "${PROJECT_ID}"
echo "APIs enabled."
echo

# ---------------------------------------------------------------------------
# 2. Service accounts (least privilege split — plan §2.11 step 1)
# ---------------------------------------------------------------------------
create_sa_if_missing() {
  local sa_email="$1" sa_name="$2" display_name="$3"
  if gcloud iam service-accounts describe "${sa_email}" --project "${PROJECT_ID}" >/dev/null 2>&1; then
    echo "Service account ${sa_email} already exists."
  else
    echo "Creating service account ${sa_email}..."
    gcloud iam service-accounts create "${sa_name}" \
      --project "${PROJECT_ID}" \
      --display-name "${display_name}"
  fi
}

grant_role_if_missing() {
  local sa_email="$1" role="$2"
  if gcloud projects get-iam-policy "${PROJECT_ID}" \
      --flatten="bindings[].members" \
      --filter="bindings.role=${role} AND bindings.members=serviceAccount:${sa_email}" \
      --format="value(bindings.role)" 2>/dev/null | grep -q "${role}"; then
    echo "  ${sa_email} already has ${role}."
  else
    echo "  Granting ${role} to ${sa_email}..."
    gcloud projects add-iam-policy-binding "${PROJECT_ID}" \
      --member="serviceAccount:${sa_email}" \
      --role="${role}" \
      --condition=None >/dev/null
  fi
}

echo "-- Service accounts --"
create_sa_if_missing "${WEB_SA_EMAIL}" "${WEB_SA_NAME}" "Safari Onboarding — Cloud Run web service"
create_sa_if_missing "${AGENT_SA_EMAIL}" "${AGENT_SA_NAME}" "Safari Onboarding — Vertex AI Agent Runtime"

echo "Roles for ${WEB_SA_EMAIL} (Cloud Run):"
for role in \
  roles/cloudsql.client \
  roles/secretmanager.secretAccessor \
  roles/aiplatform.user \
  roles/cloudtrace.agent \
  roles/logging.logWriter; do
  grant_role_if_missing "${WEB_SA_EMAIL}" "${role}"
done

echo "Roles for ${AGENT_SA_EMAIL} (Agent Runtime):"
for role in \
  roles/aiplatform.user \
  roles/secretmanager.secretAccessor \
  roles/cloudtrace.agent; do
  grant_role_if_missing "${AGENT_SA_EMAIL}" "${role}"
done
echo "(roles/storage.objectAdmin on the artifacts bucket for ${AGENT_SA_EMAIL} is granted below, once the bucket exists.)"
echo

# ---------------------------------------------------------------------------
# 3. Secrets (placeholder values if missing — never overwrite an existing
#    secret's value; operators fill in the real value afterwards).
# ---------------------------------------------------------------------------
create_secret_if_missing() {
  local secret_name="$1"
  if gcloud secrets describe "${secret_name}" --project "${PROJECT_ID}" >/dev/null 2>&1; then
    echo "  Secret ${secret_name} already exists (leaving value untouched)."
  else
    echo "  Creating secret ${secret_name} with a placeholder value..."
    printf 'REPLACE_ME' | gcloud secrets create "${secret_name}" \
      --project "${PROJECT_ID}" \
      --replication-policy="automatic" \
      --data-file=-
  fi
}

echo "-- Secrets (Secret Manager) --"
for secret_name in \
  STRIPE_API_KEY \
  STRIPE_WEBHOOK_SECRET \
  GOOGLE_MAPS_API_KEY \
  GOOGLE_API_KEY \
  SENDGRID_API_KEY \
  RESEND_API_KEY \
  INTERNAL_API_TOKEN \
  PROPOSAL_TOKEN_SECRET \
  MAPBOX_ACCESS_TOKEN; do
  create_secret_if_missing "${secret_name}"
done
echo

# ---------------------------------------------------------------------------
# 4. Cloud SQL Postgres instance + database
# ---------------------------------------------------------------------------
echo "-- Cloud SQL (Postgres) --"
if gcloud sql instances describe "${SQL_INSTANCE}" --project "${PROJECT_ID}" >/dev/null 2>&1; then
  echo "Cloud SQL instance ${SQL_INSTANCE} already exists."
else
  if [[ -z "${SQL_ROOT_PASSWORD}" ]]; then
    SQL_ROOT_PASSWORD="$(head -c 24 /dev/urandom | base64 | tr -dc 'A-Za-z0-9' | head -c 24)"
    echo "  Generated a random Cloud SQL root password (not printed; rotate via 'gcloud sql users set-password')."
  fi
  echo "Creating Cloud SQL instance ${SQL_INSTANCE} (tier ${SQL_TIER}, region ${REGION})..."
  gcloud sql instances create "${SQL_INSTANCE}" \
    --project "${PROJECT_ID}" \
    --database-version=POSTGRES_15 \
    --tier="${SQL_TIER}" \
    --region="${REGION}" \
    --backup \
    --enable-point-in-time-recovery \
    --root-password="${SQL_ROOT_PASSWORD}"
fi

if gcloud sql databases describe "${SQL_DATABASE}" --instance="${SQL_INSTANCE}" --project "${PROJECT_ID}" >/dev/null 2>&1; then
  echo "Database ${SQL_DATABASE} already exists on ${SQL_INSTANCE}."
else
  echo "Creating database ${SQL_DATABASE} on ${SQL_INSTANCE}..."
  gcloud sql databases create "${SQL_DATABASE}" \
    --instance="${SQL_INSTANCE}" \
    --project "${PROJECT_ID}"
fi
echo

# ---------------------------------------------------------------------------
# 5. Artifacts GCS bucket (proposal/email HTML artifacts in prod)
# ---------------------------------------------------------------------------
echo "-- Artifacts bucket --"
if gsutil ls -b "gs://${ARTIFACTS_BUCKET}" >/dev/null 2>&1; then
  echo "Bucket gs://${ARTIFACTS_BUCKET} already exists."
else
  echo "Creating bucket gs://${ARTIFACTS_BUCKET} in ${REGION}..."
  gcloud storage buckets create "gs://${ARTIFACTS_BUCKET}" \
    --project "${PROJECT_ID}" \
    --location="${REGION}" \
    --uniform-bucket-level-access
fi

echo "Granting roles/storage.objectAdmin on gs://${ARTIFACTS_BUCKET} to ${WEB_SA_EMAIL} and ${AGENT_SA_EMAIL}..."
for service_account in "${WEB_SA_EMAIL}" "${AGENT_SA_EMAIL}"; do
  gcloud storage buckets add-iam-policy-binding "gs://${ARTIFACTS_BUCKET}" \
    --member="serviceAccount:${service_account}" \
    --role="roles/storage.objectAdmin" >/dev/null
done

# Sighting photos use a separate bucket so artifacts and user-uploaded media
# can have independent retention/lifecycle policies.
echo "-- Media bucket --"
if gsutil ls -b "gs://${MEDIA_BUCKET}" >/dev/null 2>&1; then
  echo "Bucket gs://${MEDIA_BUCKET} already exists."
else
  echo "Creating bucket gs://${MEDIA_BUCKET} in ${REGION}..."
  gcloud storage buckets create "gs://${MEDIA_BUCKET}" \
    --project "${PROJECT_ID}" \
    --location="${REGION}" \
    --uniform-bucket-level-access
fi

echo "Granting roles/storage.objectAdmin on gs://${MEDIA_BUCKET} to ${WEB_SA_EMAIL}..."
gcloud storage buckets add-iam-policy-binding "gs://${MEDIA_BUCKET}" \
  --member="serviceAccount:${WEB_SA_EMAIL}" \
  --role="roles/storage.objectAdmin" >/dev/null
echo

# ---------------------------------------------------------------------------
# 6. Cloud Scheduler cron jobs (optional)
# ---------------------------------------------------------------------------
# The catalogue workflow supports scheduling an entry for future publish
# (`POST /api/catalogue/.../transition` with `scheduled_for`). Those rows sit
# in `status="scheduled"` until `POST /internal/catalogue/publish-due` flips
# the ones whose `scheduled_for` has passed to `published`. That endpoint is
# token-gated with `INTERNAL_API_TOKEN` (same shared secret as the other
# `/internal/*` routes) and is meant to be invoked by a Cloud Scheduler job
# every few minutes. The Phase C `POST /internal/campfire/tick` cron uses the
# identical pattern — add a second job for it the same way if you deploy it.
#
# This block is OFF by default because `setup_gcp.sh` runs *before*
# `deploy_cloud_run.sh`, so the Cloud Run service URL does not exist yet
# during a first-time setup. Enable it after the service is deployed by
# re-running with ENABLE_CLOUD_SCHEDULER=1 (and INTERNAL_API_TOKEN sourced
# from Secret Manager). It is idempotent: an existing job is left untouched.
#
#   export INTERNAL_API_TOKEN="$(gcloud secrets versions access latest \
#       --secret=INTERNAL_API_TOKEN --project "${PROJECT_ID}")"
#   ENABLE_CLOUD_SCHEDULER=1 PROJECT_ID=my-gcp-project ./deployment/setup_gcp.sh
#
# Equivalent one-off command (run by hand after deploy, if you prefer):
#   gcloud scheduler jobs create http catalogue-publish-due \
#     --project "${PROJECT_ID}" --location "${REGION}" \
#     --schedule "*/5 * * * *" --time-zone "UTC" \
#     --http-method=POST \
#     --uri "${SERVICE_URL}/internal/catalogue/publish-due" \
#     --headers="Authorization=Bearer ${INTERNAL_API_TOKEN}"
# ---------------------------------------------------------------------------
ENABLE_CLOUD_SCHEDULER="${ENABLE_CLOUD_SCHEDULER:-}"
CRON_SERVICE_NAME="${CRON_SERVICE_NAME:-safari-onboarding}"
CRON_JOB_NAME="${CRON_JOB_NAME:-catalogue-publish-due}"
if [[ -n "${ENABLE_CLOUD_SCHEDULER}" ]]; then
  echo "-- Cloud Scheduler (optional, ENABLE_CLOUD_SCHEDULER=1) --"
  if gcloud scheduler jobs describe "${CRON_JOB_NAME}" \
      --project "${PROJECT_ID}" --location "${REGION}" >/dev/null 2>&1; then
    echo "Cloud Scheduler job ${CRON_JOB_NAME} already exists (leaving it untouched)."
  else
    SERVICE_URL="$(gcloud run services describe "${CRON_SERVICE_NAME}" \
        --project "${PROJECT_ID}" --region "${REGION}" \
        --format='value(status.url)' 2>/dev/null || true)"
    if [[ -z "${SERVICE_URL}" ]]; then
      echo "  Cloud Run service ${CRON_SERVICE_NAME} not found — deploy it first"
      echo "  (./deployment/deploy_cloud_run.sh), then re-run with ENABLE_CLOUD_SCHEDULER=1."
    elif [[ -z "${INTERNAL_API_TOKEN}" ]]; then
      echo "  INTERNAL_API_TOKEN not set — source it from Secret Manager first:"
      echo "    export INTERNAL_API_TOKEN=\"\$(gcloud secrets versions access latest --secret=INTERNAL_API_TOKEN --project ${PROJECT_ID})\""
    else
      echo "Creating Cloud Scheduler job ${CRON_JOB_NAME} (every 5 min -> ${SERVICE_URL}/internal/catalogue/publish-due)..."
      gcloud scheduler jobs create http "${CRON_JOB_NAME}" \
        --project "${PROJECT_ID}" \
        --location "${REGION}" \
        --schedule "*/5 * * * *" \
        --time-zone "UTC" \
        --http-method=POST \
        --uri "${SERVICE_URL}/internal/catalogue/publish-due" \
        --headers="Authorization=Bearer ${INTERNAL_API_TOKEN}" >/dev/null
      echo "Cloud Scheduler job ${CRON_JOB_NAME} created."
    fi
  fi
  echo
fi

# ---------------------------------------------------------------------------
# Next steps
# ---------------------------------------------------------------------------
CONNECTION_NAME="$(gcloud sql instances describe "${SQL_INSTANCE}" --project "${PROJECT_ID}" --format='value(connectionName)' 2>/dev/null || echo "<project>:<region>:${SQL_INSTANCE}")"

cat <<EOF
== Setup complete ==

Next steps:
  1. Fill in real secret values (placeholders were created for any that
     were missing):
       gcloud secrets versions add STRIPE_API_KEY --data-file=- <<< "sk_live_..."
       gcloud secrets versions add STRIPE_WEBHOOK_SECRET --data-file=- <<< "whsec_..."
       gcloud secrets versions add GOOGLE_MAPS_API_KEY --data-file=- <<< "AIza..."
       gcloud secrets versions add GOOGLE_API_KEY --data-file=- <<< "AIza..."
         (only needed if you deploy with GOOGLE_GENAI_USE_VERTEXAI=FALSE — the
         Gemini Developer API path. Leave as the REPLACE_ME placeholder if
         using Vertex AI instead, the default.)
       gcloud secrets versions add SENDGRID_API_KEY --data-file=- <<< "SG...."
       gcloud secrets versions add RESEND_API_KEY --data-file=- <<< "re_..."
         (only needed if you set EMAIL_PROVIDER=resend instead of sendgrid --
         see app/adapters/email.py; Resend's free tier needs just this one key.)
       gcloud secrets versions add INTERNAL_API_TOKEN --data-file=- <<< "\$(openssl rand -hex 32)"
       gcloud secrets versions add PROPOSAL_TOKEN_SECRET --data-file=- <<< "\$(openssl rand -hex 32)"
       gcloud secrets versions add MAPBOX_ACCESS_TOKEN --data-file=- <<< "pk.eyJ1Ijoi..."
         (server-side only -- used by GET /api/map-tile/mapbox/{z}/{x}/{y} and the
         offline-map/offline-guide endpoints added in Phase 6 of the map/memoir
         rollout; never baked into a frontend build via a VITE_ env var.)

  2. Cloud SQL connection name (for --add-cloudsql-instances / DATABASE_URL):
       ${CONNECTION_NAME}
     Suggested DATABASE_URL for Cloud Run (Unix socket via Cloud SQL connector):
       postgresql+asyncpg://safari:<password>@/${SQL_DATABASE}?host=/cloudsql/${CONNECTION_NAME}

  3. Production storage env vars:
       ARTIFACTS_BUCKET=${ARTIFACTS_BUCKET}
       MEDIA_PROVIDER=gcs
       MEDIA_BUCKET=${MEDIA_BUCKET}

  4. Deploy the agents to Vertex AI Agent Runtime:
       ./deployment/deploy_agent_engine.sh

  5. Deploy the FastAPI service to Cloud Run:
       ./deployment/deploy_cloud_run.sh

  6. Grant a staff user the 'role=staff' custom claim (ops portal access):
       uv run python deployment/set_staff_claim.py --email ops@yourcompany.com --project ${PROJECT_ID}

  7. (Optional) Schedule the catalogue publish-due cron so entries with a
     future `scheduled_for` flip to `published` automatically. Re-run this
     script after the Cloud Run service is deployed:
       export INTERNAL_API_TOKEN="\$(gcloud secrets versions access latest --secret=INTERNAL_API_TOKEN --project ${PROJECT_ID})"
       ENABLE_CLOUD_SCHEDULER=1 PROJECT_ID=${PROJECT_ID} REGION=${REGION} ./deployment/setup_gcp.sh
     See deployment/README.md ("Scheduled cron jobs") for details.

See deployment/README.md for the full canonical deploy path, local/dev
fallback, Stripe webhook setup, and Cloud SQL backup/PITR + restore drill
notes.
EOF
