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
# Create/describe the Cloud Tasks queue that delivers durable memoir-worker
# requests, plus the IAM binding that lets the deployed Cloud Run service both
# enqueue tasks and mint the OIDC token the worker verifies. Idempotent: safe
# to re-run. Creates only free resources (a queue + IAM bindings); no billable
# compute is provisioned here.
#
# Run AFTER deployment/deploy_cloud_run.sh (the queue targets the deployed
# service URL, and the settings this script prints get added to that service's
# env var list). The queue itself does NOT depend on the service existing, only
# the printed worker URL does.
#
# Usage:
#   PROJECT_ID=my-gcp-project REGION=us-central1 \
#   QUEUE_NAME=memoir-worker \
#   SERVICE_URL=$(gcloud run services describe safari-onboarding \
#       --project my-gcp-project --region us-central1 --format='value(status.url)') \
#   WORKER_SA_EMAIL=safari-web@my-gcp-project.iam.gserviceaccount.com \
#   ./deployment/setup_cloud_tasks.sh
#
# MEMOIR_WORKER_AUDIENCE defaults to SERVICE_URL (the standard Cloud Tasks OIDC
# audience for a Cloud Run target). Override it only if the worker's
# require_memoir_worker() must accept a different audience.

set -euo pipefail

PROJECT_ID="${PROJECT_ID:-${GOOGLE_CLOUD_PROJECT:-$(gcloud config get-value project 2>/dev/null || true)}}"
REGION="${REGION:-${GOOGLE_CLOUD_LOCATION:-us-central1}}"
QUEUE_NAME="${QUEUE_NAME:-memoir-worker}"
SERVICE_URL="${SERVICE_URL:-}"
WORKER_SA_EMAIL="${WORKER_SA_EMAIL:-}"
MEMOIR_WORKER_AUDIENCE="${MEMOIR_WORKER_AUDIENCE:-${SERVICE_URL}}"

# Retry/backoff must leave delivery recoverable by the DB-claim polling
# fallback (at-least-once). The worker endpoint is idempotent (it claims a
# leased DB row before rendering), so a bounded retry window is safe.
MAX_ATTEMPTS="${MAX_ATTEMPTS:-5}"
MIN_BACKOFF="${MIN_BACKOFF:-5s}"
MAX_BACKOFF="${MAX_BACKOFF:-60s}"
MAX_DOUBLINGS="${MAX_DOUBLINGS:-4}"

if [[ -z "${PROJECT_ID}" ]]; then
  echo "ERROR: PROJECT_ID is required (set it or run 'gcloud config set project <id>')." >&2
  exit 1
fi
if [[ -z "${SERVICE_URL}" ]]; then
  echo "ERROR: SERVICE_URL is required (the deployed Cloud Run service URL)." >&2
  exit 1
fi
if [[ -z "${WORKER_SA_EMAIL}" ]]; then
  echo "ERROR: WORKER_SA_EMAIL is required (the Cloud Run runtime service account)." >&2
  exit 1
fi

echo "== Safari Onboarding: Cloud Tasks memoir worker queue =="
echo "Project:      ${PROJECT_ID}"
echo "Region:       ${REGION}"
echo "Queue:        ${QUEUE_NAME}"
echo "Worker URL:   ${SERVICE_URL}/internal/memoir/jobs/{job_id}/run"
echo "OIDC aud:     ${MEMOIR_WORKER_AUDIENCE}"
echo "OIDC SA:      ${WORKER_SA_EMAIL}"
echo

QUEUE_PATH="projects/${PROJECT_ID}/locations/${REGION}/queues/${QUEUE_NAME}"

if gcloud tasks queues describe "${QUEUE_NAME}" \
    --project "${PROJECT_ID}" --location "${REGION}" >/dev/null 2>&1; then
  echo "-- Queue ${QUEUE_PATH} already exists; updating retry/backoff --"
  gcloud tasks queues update "${QUEUE_NAME}" \
    --project "${PROJECT_ID}" --location "${REGION}" \
    --max-attempts "${MAX_ATTEMPTS}" \
    --min-backoff "${MIN_BACKOFF}" \
    --max-backoff "${MAX_BACKOFF}" \
    --max-doublings "${MAX_DOUBLINGS}"
else
  echo "-- Creating queue ${QUEUE_PATH} --"
  gcloud tasks queues create "${QUEUE_NAME}" \
    --project "${PROJECT_ID}" --location "${REGION}" \
    --max-attempts "${MAX_ATTEMPTS}" \
    --min-backoff "${MIN_BACKOFF}" \
    --max-backoff "${MAX_BACKOFF}" \
    --max-doublings "${MAX_DOUBLINGS}"
fi

# Deployed Cloud Run runtime identity may enqueue tasks on this queue.
echo "-- Granting roles/cloudtasks.enqueuer to ${WORKER_SA_EMAIL} --"
gcloud tasks queues add-iam-policy-binding "${QUEUE_NAME}" \
  --project "${PROJECT_ID}" --location "${REGION}" \
  --member="serviceAccount:${WORKER_SA_EMAIL}" \
  --role="roles/cloudtasks.enqueuer"

# The same identity must be allowed to mint the OIDC token it attaches to each
# task. roles/iam.serviceAccountUser + roles/iam.serviceAccountOpenIdTokenCreator
# on the worker service account (a no-op self-grant when WORKER_SA_EMAIL is both
# the enqueuer and the OIDC identity) covers actAs + getOpenIdToken.
echo "-- Granting OIDC token creation on ${WORKER_SA_EMAIL} to ${WORKER_SA_EMAIL} --"
gcloud projects add-iam-policy-binding "${PROJECT_ID}" \
  --member="serviceAccount:${WORKER_SA_EMAIL}" \
  --role="roles/iam.serviceAccountUser"
gcloud projects add-iam-policy-binding "${PROJECT_ID}" \
  --member="serviceAccount:${WORKER_SA_EMAIL}" \
  --role="roles/iam.serviceAccountOpenIdTokenCreator"

echo
echo "Done. Add these env vars to the Cloud Run service (re-run deploy_cloud_run.sh"
echo "with them exported, or use 'gcloud run services update --update-env-vars'):"
echo
echo "  CLOUD_TASKS_QUEUE_PATH=${QUEUE_PATH}"
echo "  CLOUD_TASKS_PROJECT=${PROJECT_ID}"
echo "  CLOUD_TASKS_REGION=${REGION}"
echo "  CLOUD_TASKS_SERVICE_ACCOUNT_EMAIL=${WORKER_SA_EMAIL}"
echo "  MEMOIR_WORKER_AUDIENCE=${MEMOIR_WORKER_AUDIENCE}"
echo "  PUBLIC_BASE_URL=${SERVICE_URL}"
echo
echo "Verify delivery without rendering (Cloud Run ingress is --allow-unauthenticated;"
echo "the worker authenticates via X-CloudTasks-TaskName + OIDC bearer internally)."
