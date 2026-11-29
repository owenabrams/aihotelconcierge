# Deployment — Safari Client Onboarding

This directory holds the scripts and notes for the hybrid deploy described
in the plan (§2.11): agents run on **Vertex AI Agent Runtime**, the FastAPI
service (portals, REST API, webhooks, state store) runs on **Cloud Run**.

## Canonical deploy path

Run these three scripts, in order, from the repo root:

```bash
# 1. One-time GCP project setup: APIs, service accounts, secrets, Cloud SQL,
#    artifacts bucket. Idempotent — safe to re-run.
PROJECT_ID=my-gcp-project REGION=us-central1 ./deployment/setup_gcp.sh

# 2. Deploy the agent graph to Vertex AI Agent Runtime.
PROJECT_ID=my-gcp-project REGION=us-central1 ./deployment/deploy_agent_engine.sh

# 3. Build both frontends and deploy the FastAPI service to Cloud Run.
# Cloud Run requires a real Identity Platform web key, real email sender, and
# storage buckets. API keys remain Secret Manager secrets and are never embedded
# in the script or Cloud Run env-var list.
PROJECT_ID=my-gcp-project REGION=us-central1 \
  AGENT_ENGINE_RESOURCE=$(grep -o 'AGENT_ENGINE_RESOURCE=.*' .env.agent_engine_resource | cut -d= -f2-) \
  CLOUDSQL_CONNECTION_NAME=my-gcp-project:us-central1:safari-onboarding-db \
  DATABASE_URL='postgresql+asyncpg://safari:<password>@/safari_cases?host=/cloudsql/my-gcp-project:us-central1:safari-onboarding-db' \
  VITE_FIREBASE_API_KEY='<Identity Platform web API key>' \
  RESEND_FROM_EMAIL='Safari Onboarding <onboarding@yourdomain.com>' \
  ./deployment/deploy_cloud_run.sh
```

Then grant ops-portal access to staff users:

```bash
uv run python deployment/set_staff_claim.py --email ops@yourcompany.com --project my-gcp-project
```

(or, once a super-admin account exists, self-serve via the admin portal's
"Staff Accounts" screen / `POST /api/admin/staff` instead of this script —
see the "Identity Platform admin operations" note below for the IAM role
the running service needs before that endpoint works.)

### Identity Platform admin operations (create_user / list_users / claims)

`POST /api/admin/staff` and `GET /api/admin/staff` call
`firebase_admin.auth.create_user()`, `list_users()`, and
`set_custom_user_claims()` using the Cloud Run service's own runtime
service account (the one in `WEB_SA_EMAIL` / `--service-account` on
`deploy_cloud_run.sh`), not a separately-configured credential. The
default roles granted by `setup_gcp.sh` (`aiplatform.user`,
`cloudsql.client`, `cloudtrace.agent`, `logging.logWriter`,
`secretmanager.secretAccessor`) are NOT sufficient — calling `list_users`
or `create_user` without the extra role fails with
`firebase_admin._auth_utils.InsufficientPermissionError` (visible in Cloud
Run logs, not surfaced to the caller as anything more specific than a
500). Grant the runtime service account `roles/firebaseauth.admin` once:

```bash
gcloud projects add-iam-policy-binding my-gcp-project \
  --member="serviceAccount:<WEB_SA_EMAIL>" \
  --role="roles/firebaseauth.admin"
```

`deployment/set_staff_claim.py` (the CLI script) doesn't hit this because
it's normally run from a developer's own `gcloud auth
application-default login` session or a service account key with broader
project permissions, not the Cloud Run runtime identity.

### Why the split (agents vs. FastAPI)?

Agent Runtime scales to zero between conversation turns and bills per turn —
ideal for a safari operator with bursty, low-volume enquiry traffic. The
FastAPI service still needs to be reachable at all times for webhooks
(Stripe, client-action links) and the portals, so it runs on Cloud Run
(itself also scaled to zero when idle, `--min-instances 0`, since it's just
HTTP request/response — no long-running connections). `AGENT_ENGINE_RESOURCE`
is the switch: when set, `app/fast_api_app.py` proxies chat turns to Agent
Runtime (`stream_query`); when unset, it falls back to the in-process ADK
runner (used for local dev and for a Cloud-Run-only deploy — see below).

### `agents-cli scaffold enhance` (CI/CD scaffolding, `.cloudbuild/`)

The plan calls for generating `.cloudbuild/` via:

```bash
uv tool install google-agents-cli
agents-cli scaffold enhance --deployment-target agent_runtime --cicd-runner google_cloud_build
```

This was **not run** in this repo (Task 12): `agents-cli scaffold enhance`
smart-merges its opinionated template into `pyproject.toml` (bumping
`google-adk` to a `>=2.5,<3.0` pin plus several extra deps), `app/agent.py`,
and other files that would materially diverge from Tasks 1–11's already
green, already-tested code — a scaffold-time decision, not a docs-time one.
It also generates Terraform under `deployment/terraform/` rather than the
plan's hand-written `setup_gcp.sh`/`deploy_*.sh` scripts. Run it in a
throwaway branch first, review the diff (especially `pyproject.toml` and
`app/agent.py`), and reconcile deliberately with the existing `deployment/`
scripts before committing `.cloudbuild/` — do not run it against `main`
directly. `uv tool run google-agents-cli scaffold enhance --help` documents
every flag if you want to constrain what it touches (`-y --dry-run` first).

## Local / dev fallback (no Agent Runtime, no Cloud Run)

```bash
make install
cp .env.example .env
# Leave AGENT_ENGINE_RESOURCE unset — chat turns use the in-process ADK
# runner instead of Agent Runtime.
# Leave PAYMENT_PROVIDER=sandbox, EMAIL_PROVIDER=console (the .env.example
# defaults) — no Stripe/SendGrid/Resend credentials needed for a full local
# demo.
# Set AUTH_DISABLED=true (also the .env.example default) to skip Identity
# Platform sign-in during local dev/demos. Never set this in production.
make dev
# -> http://127.0.0.1:8000/client/   client portal
# -> http://127.0.0.1:8000/ops/      ops portal
# -> http://127.0.0.1:8000/docs      FastAPI docs
# -> http://127.0.0.1:8000/healthz   liveness
```

`make playground` (`agents-cli playground`) is for iterating on the agent
graph alone, without the FastAPI app.

## Health and production readiness

Cloud Run deploys configure HTTP startup and liveness probes against
`/health`. It is intentionally dependency-free. `/ready` verifies the database
and checks that production settings require `AUTH_DISABLED=false`, GCS artifact
and media buckets, and a real email provider/key/sender. It never sends email,
contacts cloud storage, or performs writes. `/healthz` and `/readyz` continue to
serve the same liveness/readiness roles for existing callers.

After a deployment, verify without side effects:

```bash
curl --fail https://<cloud-run-url>/health
curl --fail https://<cloud-run-url>/ready
```

## Stripe webhook setup

**Local dev** — forward Stripe test events to your local server with the
Stripe CLI:

```bash
stripe listen --forward-to localhost:8000/api/webhooks/stripe
```

`stripe listen` prints a webhook signing secret (`whsec_...`) each time it
starts — put that in `.env` as `STRIPE_WEBHOOK_SECRET` for the local
session. With `PAYMENT_PROVIDER=sandbox` (the default) you don't need Stripe
at all: `SandboxPaymentProvider` fabricates the checkout link and matching
webhook event locally (see `app/adapters/payments.py`), so `stripe listen`
is only needed when testing against `PAYMENT_PROVIDER=stripe` locally.

**Production** — after `deploy_cloud_run.sh` prints the service URL, add the
endpoint in the Stripe Dashboard (Developers → Webhooks → Add endpoint):

```
https://<your-cloud-run-url>/api/webhooks/stripe
```

Select event `checkout.session.completed` (add
`checkout.session.async_payment_succeeded` if you accept async payment
methods). Copy the endpoint's signing secret into Secret Manager:

```bash
gcloud secrets versions add STRIPE_WEBHOOK_SECRET --data-file=- <<< "whsec_..."
```

then redeploy (or restart) the Cloud Run service — secrets are read at
container start, not hot-reloaded.

## Cloud SQL backups, PITR, and restore drills

`setup_gcp.sh` creates the Cloud SQL instance with `--backup
--enable-point-in-time-recovery`, i.e. automated daily backups plus
transaction-log-based point-in-time recovery. This is necessary but not
sufficient: **run a restore drill before you need one for real.**

```bash
# Clone the instance to a point in time (does not touch the original):
gcloud sql instances clone safari-onboarding-db safari-onboarding-db-restore-drill \
  --point-in-time '2026-08-18T12:00:00Z'

# Verify the clone's data looks right, then tear it down:
gcloud sql instances delete safari-onboarding-db-restore-drill
```

Do this at least once after go-live and again after any major schema change,
so a real incident isn't the first time anyone has exercised the restore
path. There is no Alembic migration tooling yet (documented as future work
in the plan) — `metadata.create_all()` runs on startup, so schema changes in
this MVP are additive-only; plan an Alembic migration path before making a
destructive schema change against a populated Cloud SQL instance.

**Gotcha confirmed in production (2026-08-22):** `metadata.create_all()`
only creates *missing tables* — it does NOT add missing *columns* to a
table that already exists. Adding a nullable column to an existing ORM
model (e.g. `CompanyORM.sender_email`) will import/test cleanly and pass
CI, but the live Cloud Run revision will crash-loop on startup with
`asyncpg.exceptions.UndefinedColumnError: column companies.sender_email
does not exist` the moment any route touches that table, because the
already-existing `companies` row in the populated database never gets the
new column. Before redeploying after adding a column to an existing model,
either:
  1. Manually run `ALTER TABLE <table> ADD COLUMN IF NOT EXISTS <col>
     <type>;` against the live database first (matches the model's
     nullability — new columns should be nullable or have a server
     default so existing rows don't break), or
  2. Stand up real Alembic migration tooling (still the right long-term
     fix — see above) and make column additions part of the migration
     that runs before the new revision serves traffic.
A quick way to check for drift before deploying: connect with `asyncpg`,
diff `information_schema.columns` per table against
`Base.metadata.sorted_tables` column names, for every table in
`app.state_schema.Base.metadata` / `app.admin_models`.

## Secret rotation

All nine secrets (`STRIPE_API_KEY`, `STRIPE_WEBHOOK_SECRET`,
`GOOGLE_MAPS_API_KEY`, `GOOGLE_API_KEY`, `SENDGRID_API_KEY`, `RESEND_API_KEY`,
`INTERNAL_API_TOKEN`, `PROPOSAL_TOKEN_SECRET`, `MAPBOX_ACCESS_TOKEN`) live in
Secret Manager and are read by `app/settings.py` at process start
(`USE_SECRET_MANAGER=true`, the prod default) — not hot-reloaded.
`GOOGLE_API_KEY` is only actually used by the deployed service when it's
running with `GOOGLE_GENAI_USE_VERTEXAI=FALSE` (the Gemini Developer API
path); with the default `TRUE` (Vertex AI), Gemini calls are authenticated
via `WEB_SA_EMAIL`'s IAM role instead and this secret is unused. Only one of
`SENDGRID_API_KEY` / `RESEND_API_KEY` is actually read at runtime, selected
by the `EMAIL_PROVIDER` env var (`sendgrid` | `resend` | `console`, default
`console`) — the other sits unused in Secret Manager. `MAPBOX_ACCESS_TOKEN`
is used by the server-side tile proxy (`GET
/api/map-tile/mapbox/{z}/{x}/{y}`) and the offline-map/offline-guide
endpoints added in Phase 6 of the map/memoir rollout; it is never baked into
a frontend build (no `VITE_MAPBOX_*` env var exists — clients only ever see
same-origin proxy URLs). To rotate one:

```bash
gcloud secrets versions add <SECRET_NAME> --data-file=- <<< "<new value>"
gcloud run services update safari-onboarding --region us-central1 \
  --update-secrets <SECRET_NAME>=<SECRET_NAME>:latest   # forces a new revision to pick it up
```

`PROPOSAL_TOKEN_SECRET` rotation invalidates all previously issued proposal
links (`app/live_safari.py`'s HMAC token is derived from it) — regenerate
and re-send proposal links to any client with an open, unpaid proposal
before rotating it in production. `INTERNAL_API_TOKEN` rotation requires the
Agent Runtime side to pick up the new value too (it calls back into the
FastAPI app's `/internal/*` routes with this bearer token) — rotate it via a
coordinated Cloud Run + Agent Runtime redeploy, not independently.

## Scheduled cron jobs

Two `/internal/*` endpoints are meant to be driven by [Cloud Scheduler](https://cloud.google.com/scheduler)
cron jobs rather than called by users or the agent runtime. Both are
token-gated with the `INTERNAL_API_TOKEN` bearer (`Authorization: Bearer
<INTERNAL_API_TOKEN>`) and return a small JSON summary, so they are safe to
invoke unauthenticated at the Cloud Run ingress layer (the app rejects any
request missing the shared secret).

- `POST /internal/catalogue/publish-due` — flips every catalogue POI/event
  whose `scheduled_for` has passed from `status="scheduled"` to `published`
  (`CatalogueService.publish_due`, run per company, audited as
  `actor_id="cron"`). Returns `{"published": <int>}`. Run it every few
  minutes; without it, scheduled catalogue entries never auto-publish.
- `POST /internal/campfire/tick` — processes due Phase C post-trip campfire
  prompts. Same bearer pattern.
- `POST /internal/tracking/sweep` — bounded own-GPS retention sweep (Task 14):
  deletes expired `location_samples` rows and migrates still-eligible legacy
  case-payload trail points into the dedicated store (consent evidence
  required; payload pruned after validation). Returns counts only. Same
  bearer pattern; safe to re-run.

Create the catalogue job after the Cloud Run service is deployed (the job
needs the service URL). `setup_gcp.sh` has an opt-in, idempotent block for
this — re-run it with the flag and the token sourced from Secret Manager:

```bash
export INTERNAL_API_TOKEN="$(gcloud secrets versions access latest \
    --secret=INTERNAL_API_TOKEN --project my-gcp-project)"
ENABLE_CLOUD_SCHEDULER=1 PROJECT_ID=my-gcp-project REGION=us-central1 \
  ./deployment/setup_gcp.sh
```

Or create the job directly (every 5 minutes, UTC):

```bash
SERVICE_URL="$(gcloud run services describe safari-onboarding \
    --project my-gcp-project --region us-central1 --format='value(status.url)')"
gcloud scheduler jobs create http catalogue-publish-due \
  --project my-gcp-project --location us-central1 \
  --schedule "*/5 * * * *" --time-zone "UTC" \
  --http-method=POST \
  --uri "${SERVICE_URL}/internal/catalogue/publish-due" \
  --headers="Authorization=Bearer ${INTERNAL_API_TOKEN}"
```

The `--headers` value embeds the bearer token in the job; rotate
`INTERNAL_API_TOKEN` by updating the job's header in the same coordinated
Cloud Run + Agent Runtime redeploy described under "Secret rotation". In
local/dev (`make dev`) the token check is skipped when `INTERNAL_API_TOKEN`
is empty, so you can exercise the endpoint directly with `curl -X POST
localhost:8000/internal/catalogue/publish-due`.

## Cloud Tasks — durable memoir worker delivery

When the post-trip memoir is requested, the app records a durable
`memoir_jobs` row and enqueues a worker delivery. With **no extra config** (and
in local dev/tests), that enqueue is a no-op raise and the row is rendered by
the existing DB-claim polling fallback (`jobs_due_for_delivery` /
`/internal/memoir/recover`), so behavior is unchanged. Set the three
`CLOUD_TASKS_*` settings below and the app instead sends each job through a
real [Cloud Tasks](https://cloud.google.com/tasks) HTTP task that Cloud Tasks
delivers to `POST /internal/memoir/jobs/{job_id}/run` with an OIDC bearer token
(`X-CloudTasks-TaskName` is added by Cloud Tasks automatically, and
`require_memoir_worker` verifies it plus the OIDC token against
`MEMOIR_WORKER_AUDIENCE`). A failed or lost enqueue stays recoverable because
the row remains claimable by the DB fallback (at-least-once).

Create/describe the queue, its retry/backoff, the OIDC service-account binding,
and the worker URL with the idempotent helper (no billable resources):

```bash
PROJECT_ID=my-gcp-project REGION=us-central1 \
QUEUE_NAME=memoir-worker \
SERVICE_URL="$(gcloud run services describe safari-onboarding \
    --project my-gcp-project --region us-central1 --format='value(status.url)')" \
WORKER_SA_EMAIL=safari-web@my-gcp-project.iam.gserviceaccount.com \
./deployment/setup_cloud_tasks.sh
```

Then re-deploy with the printed env vars (or `gcloud run services update`),
which map directly onto `app/settings.py`:

- `CLOUD_TASKS_QUEUE_PATH` — `projects/{project}/locations/{region}/queues/memoir-worker`
- `CLOUD_TASKS_PROJECT`, `CLOUD_TASKS_REGION` — queue owner + region (also the API endpoint)
- `CLOUD_TASKS_SERVICE_ACCOUNT_EMAIL` — service account Cloud Tasks impersonates for the OIDC token (the Cloud Run runtime identity)
- `MEMOIR_WORKER_AUDIENCE` — OIDC audience (defaults to the service URL)
- `PUBLIC_BASE_URL` — the deployed service URL, used to build the worker HTTP target

All are fail-closed: leave them unset and delivery stays on the DB-claim
fallback. `deploy_cloud_run.sh` threads these (and `MEMOIR_WORKER_AUDIENCE`)
through only when they are already exported in the environment.

## Cost profile

- **Vertex AI Agent Runtime**: scales to zero between conversation turns;
  billed per agent invocation. No cost while no client is chatting.
- **Cloud Run**: `--min-instances 0` (default in `deploy_cloud_run.sh`) —
  scales to zero between HTTP requests too. A cold start adds latency to the
  first request after idle, which is acceptable for this workload (client
  portal chat, occasional webhooks) but worth revisiting (`--min-instances
  1`) if cold-start latency becomes a support complaint.
- **Cloud SQL** (`db-f1-micro` default): the one always-on cost component —
  Cloud SQL instances do not scale to zero. This is deliberate: the
  database is the source of truth for `SafariCase` state and must be
  available for webhooks at any time.
- **Secret Manager / Cloud Storage / Cloud Trace / Logging**: usage-based,
  negligible at MVP volume.

Net: for a safari operator with bursty, low-daily-volume enquiry traffic,
the only fixed cost is the `db-f1-micro` Cloud SQL instance; everything else
tracks actual usage.

## Container build validation

`Dockerfile` was authored and reviewed structurally (grammar, stage
ordering, non-root user, `$PORT` handling) in an environment with no docker
daemon available, so `docker build` has not been run against it in this
session. Run `docker build -t safari-onboarding .` and a smoke test
(`docker run -p 8080:8080 --env-file .env safari-onboarding` then `curl
localhost:8080/healthz`) before the first production deploy.
