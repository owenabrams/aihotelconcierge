# Safari Client Onboarding

**A durable safari concierge journey for safari operators.**

Brings clients and safari specialists together in one guided journey for lead
qualification, personalised proposals, pre-departure documents, and support
throughout the trip.

---

## Architecture

Two open-source ADK samples, blended into one system:

| Pattern | Source | What It Provides |
|---------|--------|-----------------|
| Durable state machine | [new-hire-onboarding](https://github.com/GoogleCloudPlatform/generative-ai/tree/main/agents/adk/new-hire-onboarding) | 8-state enum, idle-gate dormancy, webhook callbacks, dual cockpit UI |
| Travel concierge specialists | [travel-concierge](https://github.com/google/adk-samples/tree/main/python/agents/travel-concierge) | Inspiration, planning, booking, and in-trip specialist journeys |
| Geospatial grounding | [Maps Grounding Lite MCP](https://developers.google.com/maps/ai/grounding-lite) | Real lodges, park conditions, routes via Google Maps |

### State Machine

```
INQUIRY_RECEIVED
    → QUALIFYING           Inspiration Concierge (discovery conversation)
    → PROPOSAL_SENT        [⏸ IDLE GATE — waits for client]
    → NEGOTIATING          Planning Specialist (revisions, Q&A)
    → DEPOSIT_PAID         [💳 PAYMENT GATE — webhook: payment_confirmed]
    → PRE_DEPARTURE        [⏸ IDLE GATE — collects docs over weeks]
    → IN_TRIP              In-trip Concierge (live support)
    → POST_TRIP            Zaabu, Campfire Concierge (memory reflection, memoir)
```

Idle gates are fully dormant between turns — no polling threads, no blocked
processes. The concierge journey resumes only when a webhook callback fires.

> **MVP + Phase A + Phase B + Phase C scope:** this build activates all eight
> journey states end to end. `INQUIRY_RECEIVED` through `IN_TRIP` run the
> full onboarding and live-safari experience (see above). When the trip
> ends — either on its scheduled date or via an ops override — the case
> auto-advances to `POST_TRIP`, where Phase C delivers:
> * A **memoir PDF** (Jinja2 + WeasyPrint) with trip stats, chronological
>   sighting journal, photo grid, and semantic memory highlights
> * A **campfire reflection pipeline** — 5 timed prompts (2h → 24h → 3d →
>   7d → 30d) delivered in-app, with chained scheduling
> * **Semantic memory search** via Vertex AI `text-embedding-004`,
>   surfacing specific moments from sighting notes and chat transcripts
> * **Zaabu, the Campfire Concierge** — a warm, nostalgic companion
>   that helps clients reminisce, search memories, and regenerate their
>   memoir with updated reflections
> * Client portal **POST_TRIP views**: MomentPlayer cinematic slideshow,
>   Instagram-style shareable story cards, memoir download, star rating
> * Ops portal **POST_TRIP pipeline column** with memoir-generation KPI
>   and staff-triggered PDF generation/regeneration
> * A **multi-company architecture** with Firebase-claim-scoped auth,
>   company-branded portals, and a full admin SPA for managing tour
>   packages, lodges, discounts, checklists, and company settings

### Key Symbols and Modules

| Symbol | File | Purpose |
|--------|------|---------|
| `root_agent` | `app/safari_coordinator/agent.py` | ADK entry point. Owns state machine. |
| `SafariJourneyStep` | `app/state_schema.py` | The 8-state enum. Never skip a state. |
| `SafariCase` | `app/state_schema.py` | Pydantic model serialised to DB. |
| `SafariResumeHandler` | `app/resume_handler.py` | All state transitions live here. |
| `app` (FastAPI) | `app/fast_api_app.py` | REST API + dual portal routing. |
| `LiveSafariManager` | `app/live_safari.py` | Demo-friendly case state + HTML artifacts. |
| `AgentEngineApp` | `app/agent_engine_app.py` | Vertex AI Agent Runtime wrapper. |
| `get_maps_toolset()` | `app/tools/maps_tools.py` | Maps Grounding Lite MCP via `McpToolset`. |
| `tour_catalogue` | `app/profiles/tour_catalogue.json` | Your packages, lodges, pricing. |

---

## ⚙️ Prerequisites

- **[uv](https://docs.astral.sh/uv/getting-started/installation/)** — Python package manager
  ```bash
  curl -LsSf https://astral.sh/uv/install.sh | sh
  ```
- **[gcloud](https://cloud.google.com/sdk/docs/install)** — Google Cloud CLI
- **[agents-cli](https://google.github.io/agents-cli/)** — ADK lifecycle management (optional, for playground and deploy)
  ```bash
  uv tool install google-agents-cli
  ```
- **make** — pre-installed on macOS/Linux (optional, for dev shortcuts)

---

## 🚀 Run the App Locally

```bash
# 1. Clone and enter the project
git clone https://github.com/owenabrams/clientonboarding.git
cd clientonboarding

# 2. Install dependencies
uv sync

# 3. Authenticate with Google Cloud (for Gemini models)
gcloud auth application-default login
gcloud config set project YOUR_PROJECT_ID

# 4. Configure environment
cp .env.example .env
# Edit .env — set GOOGLE_GENAI_USE_VERTEXAI=TRUE for Vertex AI,
# or set GOOGLE_API_KEY for the Gemini API directly.

# 5. Start the server
uv run uvicorn app.fast_api_app:app --host 127.0.0.1 --port 8000 --reload
```

Then open:

| URL | Portal |
|-----|--------|
| http://127.0.0.1:8000/client/ | Client portal |
| http://127.0.0.1:8000/ops/ | Ops portal |
| http://127.0.0.1:8000/admin/ | Admin portal |
| http://127.0.0.1:8000/docs | FastAPI docs |

If you change a frontend, rebuild the static assets:

```bash
make build-frontend
```

No Google Cloud project? The app works fully offline for development — set
`AUTH_DISABLED=true` in `.env`, keep `GOOGLE_GENAI_USE_VERTEXAI=FALSE`,
and provide a `GOOGLE_API_KEY`. The backend uses SQLite locally.

### Troubleshooting

**`ValueError: the greenlet library is required to use this function` on
startup (common on Apple Silicon Macs):** SQLAlchemy's own dependency
metadata restricts `greenlet` to a fixed list of `platform_machine` values
that does not include `arm64` — the value `platform.machine()` reports on
M1/M2/M3/M4 Macs (it does include `aarch64`, the Linux ARM64 name, which is
why this mostly surfaces on macOS). `uv sync` / `pip install` therefore
silently skip installing `greenlet` there, and the async DB engine fails at
first request. Fixed as of this repo's `pyproject.toml`, which now pins
`greenlet` directly as a top-level dependency so it installs on every
platform. If you're on an older checkout still hitting this, either
`git pull` to pick up the fix, or install it manually:

```bash
uv add greenlet
# or, without touching pyproject.toml:
uv run --with greenlet uvicorn app.fast_api_app:app --host 127.0.0.1 --port 8000 --reload
```

**Server log `chat turn failed for case ...` after setting
`GOOGLE_API_KEY` in `.env`:** `.env` values are parsed by `pydantic-settings`
into this app's `Settings` object, but that does **not** copy them into the
real process environment (`os.environ`). The Gemini SDK
(`google-genai`, used by `google.adk.models.Gemini`) reads `GOOGLE_API_KEY`
directly from `os.environ`, independent of `Settings` — so a key that is
only in `.env` and not already exported in your shell was previously
invisible to it. Fixed as of this repo's `app/settings.py`, which now calls
`load_dotenv()` before anything else so `.env` values land in the real
process environment too. If you're on an older checkout still hitting this,
`git pull` to pick up the fix, or `export $(grep -v '^#' .env | xargs)`
before `uv run uvicorn ...` as a one-off workaround. Either way, **stop and
restart** `make dev` / `uvicorn` after editing `.env` — env vars (including
`GOOGLE_API_KEY`) are only read once at process start, so `--reload` code
changes do not pick up a `.env` edit; you must fully restart the process.

**`RuntimeError: ... got Future ... attached to a different loop` on startup
against a real Postgres `DATABASE_URL`** (does not reproduce with the local
SQLite default): a startup-time database read (e.g. the reasoning-model
override check in `app/agent_models.py`, or the Maps Grounding Lite API-key
override check in `app/tools/maps_tools.py`) used to run a best-effort DB
query on a short-lived, throwaway event loop *before* uvicorn's real event
loop existed. Because the async DB engine is a single process-wide cached
object (`app/db.py::get_engine()`), and `asyncpg` connections are bound to
the event loop that opened them, that first throwaway-loop query could bind
the *shared* engine's connection pool to a loop that was already gone by the
time the real app (including its own startup `create_all_tables()` call)
tried to reuse it — this is invisible on SQLite because `aiosqlite`
connections aren't loop-bound the same way. Fixed as of this repo's
`app/db.py` (`ephemeral_session_scope()`, used by both call sites above
instead of the shared `session_scope()`/`get_engine()`): those best-effort,
startup-time reads now always open and dispose of their own throwaway engine
instead of touching the shared singleton. If you're on an older checkout
still hitting this, `git pull` to pick up the fix.

---

## 🏗️ Project Structure

```
safari-onboarding/
├── app/                                    # Core Agent Application
│   ├── safari_coordinator/
│   │   └── agent.py                        # root_agent — ADK entry point
│   ├── sub_agents/
│   │   ├── inspiration/agent.py            # Discovery + package matching
│   │   ├── planning/agent.py               # Proposal generation + negotiation
│   │   ├── booking/agent.py                # Payment + reservation locking
│   │   ├── pre_departure/agent.py          # Document collection (durable checkpoints)
│   │   ├── in_trip/agent.py                # Live safari concierge
│   │   └── post_trip/agent.py              # Survey, referral, CRM
│   ├── tools/
│   │   ├── maps_tools.py                   # Maps Grounding Lite MCP toolset
│   │   ├── package_matcher.py              # Scores preferences vs tour_catalogue.json
│   │   ├── proposal_generator.py           # Jinja2 → HTML proposal artifact
│   │   ├── state_tools.py                  # capture_lead, get_case_status, etc.
│   │   ├── booking_tools.py                # generate_payment_link, lock_reservation
│   │   ├── pre_departure_tools.py          # request_document, validate_document
│   │   ├── in_trip_tools.py                # identify_wildlife, book_activity
│   │   └── post_trip_tools.py              # send_survey, crm_update
│   ├── profiles/
│   │   └── tour_catalogue.json             # All packages, lodges, pricing, policy
│   ├── state_schema.py                     # SafariJourneyStep enum + SafariCase model
│   ├── resume_handler.py                   # ALL state transitions live here
│   ├── live_safari.py                      # Demo case manager + artifact serving
│   ├── fast_api_app.py                     # FastAPI: /client/ /ops/ /api/ /api/webhooks/
│   ├── agent_engine_app.py                 # Vertex AI Agent Runtime wrapper
│   └── utils/
│       └── telemetry.py                    # OpenTelemetry → Cloud Trace + Logging
├── frontend/
│   ├── client-portal/                      # React + Vite — client-facing portal (chat, proposals, video calls)
│   ├── ops-portal/                         # React + Vite — internal ops cockpit (pipeline, cases, escalations)
│   └── admin-portal/                       # React + Vite — admin SPA (packages, lodges, company settings, infra)
├── tests/
│   ├── unit/                               # State machine + tool logic tests
│   ├── integration/                        # FastAPI endpoint + ADK stream tests
│   └── eval/
│       ├── eval_config.json
│       └── evalsets/
│           ├── safari_journey_eval.json    # Golden set: state transitions
│           └── idle_time_delay_eval.json   # Golden set: dormancy resumption
├── .cloudbuild/                            # CI/CD pipeline — not generated yet; see
│                                            #   deployment/README.md ("agents-cli scaffold enhance")
├── deployment/                              # Infrastructure scripts + Dockerfile deploy target
│   ├── setup_gcp.sh                         # APIs, service accounts, secrets, Cloud SQL, bucket
│   ├── deploy_agent_engine.sh               # agents -> Vertex AI Agent Runtime
│   ├── deploy_cloud_run.sh                  # frontends + FastAPI -> Cloud Run
│   ├── set_staff_claim.py                   # grant/revoke ops-portal role=staff claim
│   └── README.md                            # canonical deploy path, local fallback, Stripe/Cloud SQL notes
├── Dockerfile                               # multi-stage Cloud Run image (frontends + FastAPI)
├── .env.example                            # All required env vars (copy to .env)
├── GEMINI.md                               # AI coding assistant playbook
├── Makefile                                # Common dev commands
└── pyproject.toml                          # uv-managed dependencies
```

---

## Dev Commands

| Command | Purpose |
|---------|---------|
| `make install` | `uv sync` — install all deps |
| `make dev` | Start the FastAPI server with hot-reload |
| `make test` | Run unit + integration tests |
| `make lint` | Run ruff + mypy |
| `make build-frontend` | Build React portals into `app/static/` |

---

## Deployment

Two deployment modes, switchable from the admin portal without code changes.

### Local install vs. live (production) install — what's different

Local (`make dev`, above) and live (Cloud Run, below) run the exact same
code from this repo, but resolve configuration differently:

| | Local (`make dev`) | Live (Cloud Run) |
|---|---|---|
| Config source | `.env` file (`cp .env.example .env`) | env vars + Secret Manager, set via `deployment/setup_gcp.sh` + `deployment/deploy_cloud_run.sh`'s `--set-env-vars` / `--set-secrets` flags — there is no `.env` file in the deployed container |
| Database | SQLite file (`safari_cases.db`) by default | Postgres — either Cloud SQL (Scale mode) or Neon (Economy mode) via `DATABASE_URL` |
| Gemini auth | `.env`'s `GOOGLE_API_KEY` (Developer API) or ADC from `gcloud auth application-default login` (Vertex AI) | `GOOGLE_API_KEY` Secret Manager secret (Developer API) or the Cloud Run service account's IAM role (Vertex AI) — see below |
| Auth | `AUTH_DISABLED=true` (dev only) | Firebase/Identity Platform sign-in (`AUTH_DISABLED=false`; Cloud Run rejects the bypass) |
| Artifact/media storage | local filesystem | Separate GCS buckets (`ARTIFACTS_BUCKET`, `MEDIA_PROVIDER=gcs`, `MEDIA_BUCKET`) |
| Email | `EMAIL_PROVIDER=console` writes a local outbox | `resend` or `sendgrid`, real API key, and verified sender required at startup |
| Restart to pick up a config change | Yes — full stop/start, not `--reload` (env vars are read once at process start) | Yes — `gcloud run services update ... --set-env-vars/--update-secrets` forces a new revision |

**Production safety checks:** the application fails at startup when
`ENVIRONMENT=production` (or Cloud Run's `K_SERVICE` is present) and auth is
bypassed, email uses `console`, the real sender/key is missing, or artifact and
media GCS configuration is incomplete. Local and test defaults stay unchanged.
`/health` is a dependency-free liveness endpoint; `/ready` checks database
reachability and configuration without sending email, touching storage, or
otherwise mutating state. `/healthz` and `/readyz` remain compatibility aliases.

**Every environment variable the live app needs** is listed and set for you
by the two scripts below (`setup_gcp.sh` creates the Secret Manager secrets
and IAM roles; `deploy_cloud_run.sh` wires them into the Cloud Run service).
You do not need to separately copy `.env` values anywhere for the live
deploy — the scripts are the source of truth for what the live container
receives. The one exception is filling in real values for the six/seven
secrets `setup_gcp.sh` creates as `REPLACE_ME` placeholders (Stripe, SendGrid,
Maps, etc.) — see step 2 below.

Specifically, for the Google Cloud / Gemini side (the piece you just
configured `GOOGLE_CLOUD_LOCATION=us-central1` for): `deploy_cloud_run.sh`
sets `GOOGLE_CLOUD_PROJECT`, `GOOGLE_CLOUD_LOCATION`, and
`GOOGLE_GENAI_USE_VERTEXAI` as plain env vars on the Cloud Run service
automatically from its own `PROJECT_ID`/`REGION`/`GOOGLE_GENAI_USE_VERTEXAI`
arguments — you don't hand-edit those into a config file for the live app;
you pass them on the command line (or via `.env` locally, which is a
separate, local-only file). `GOOGLE_API_KEY` and `GOOGLE_MAPS_API_KEY` come
from Secret Manager (`--set-secrets`), not from `.env`, in production.

**Two ways to authenticate Gemini calls in production** — pick one and pass
it as `GOOGLE_GENAI_USE_VERTEXAI` to `deploy_cloud_run.sh` (default `TRUE`):

- **Vertex AI** (`GOOGLE_GENAI_USE_VERTEXAI=TRUE`, the default): no API key
  secret needed — the Cloud Run service account (`safari-web`, created by
  `setup_gcp.sh`) authenticates via its own IAM role (`roles/aiplatform.user`,
  granted automatically). Requires `GOOGLE_CLOUD_LOCATION` to be a real
  [Vertex AI region](https://cloud.google.com/vertex-ai/docs/general/locations)
  (`us-central1` — what you just set — is valid).
- **Gemini Developer API** (`GOOGLE_GENAI_USE_VERTEXAI=FALSE`): simpler, no
  region/IAM requirements — just needs a real `GOOGLE_API_KEY` in the
  `GOOGLE_API_KEY` Secret Manager secret (`setup_gcp.sh` creates the secret
  slot as a placeholder; fill it in with
  `gcloud secrets versions add GOOGLE_API_KEY --data-file=- <<< "AIza..."`
  before or after the first deploy, then redeploy/restart to pick it up).

### Economy mode (~$5–25/month)

Cloud Run only. Agents run in-process. Free Neon Postgres. Ideal for a
single safari operator with low concurrent traffic.

```bash
# 1. One-time GCP setup (enables APIs, creates service accounts and secrets)
PROJECT_ID=my-project REGION=us-central1 ./deployment/setup_gcp.sh

# 2. Delete the Cloud SQL instance it created (not needed — use Neon instead)
gcloud sql instances delete safari-onboarding-db --project my-project

# 3. Create a free Neon Postgres database at https://neon.tech, copy the
#    connection string, then deploy (no Agent Engine, no Cloud SQL):
PROJECT_ID=my-project REGION=us-central1 \
  DATABASE_URL="postgresql+asyncpg://user:pass@ep-xyz.us-east-2.aws.neon.tech/safari_cases" \
  ./deployment/deploy_cloud_run.sh

# 4. Set the public base URL so links (proposals, Stripe) resolve correctly
gcloud run services update safari-onboarding --project my-project --region us-central1 \
  --set-env-vars PUBLIC_BASE_URL="$(gcloud run services describe safari-onboarding \
    --project my-project --region us-central1 --format='value(status.url)')"
```

Your app is live at the URL printed by the deploy. Portals at `/client/`,
`/ops/`, `/admin/`.

### Scale mode (~$55–140/month)

Full hybrid deploy: Agent Runtime + Cloud SQL + Cloud Run. For higher
throughput or when agents need independent scaling.

```bash
./deployment/setup_gcp.sh                     # 1. Full infra including Cloud SQL
./deployment/deploy_agent_engine.sh            # 2. agents -> Agent Runtime (24/7)
./deployment/deploy_cloud_run.sh               # 3. frontends + FastAPI -> Cloud Run
```

### Switching between modes

The admin portal (Company Settings → Infrastructure) has three toggles
that control the cost profile:

| Setting | Economy | Scale | Takes effect |
|---|---|---|---|
| Agent Engine | Off | On | **Immediately** |
| Reasoning model | Empty (flash) | pro model | After restart |
| Database URL | Neon string | Cloud SQL string | After restart |

See `deployment/README.md` for the full canonical path, Stripe webhook
setup, Cloud SQL backup/PITR + restore drill notes, and secret rotation.

### Updating the live app after pushing new code to GitHub

Pushing to GitHub (`git push`) does **not** by itself update the live Cloud
Run / Agent Runtime deployment — there is no CI/CD auto-deploy wired up in
this repo (no `.github/workflows/`, no Cloud Build trigger). Redeploying is
a manual step, run from a machine (or CI runner) with `gcloud` authenticated
against the same GCP project as the original deploy:

```bash
# 1. Pull the new code
git pull origin main

# 2. Rebuild frontends + redeploy the FastAPI service. This is the same
#    command as the initial deploy — gcloud run deploy creates a new
#    revision from the current source and shifts traffic to it once healthy;
#    the old revision is kept (rollback-able) but no longer receives traffic.
PROJECT_ID=my-project REGION=us-central1 \
  DATABASE_URL="<same DATABASE_URL you used originally>" \
  ./deployment/deploy_cloud_run.sh
```

If your code change touched the agent graph itself (`app/agent.py`,
`app/sub_agents/`, `app/safari_coordinator/`) **and** you're running Scale
mode (Agent Runtime), also redeploy the agents — Cloud Run and Agent Runtime
are deployed independently, so a Cloud-Run-only redeploy does not update the
agent graph running on Agent Runtime:

```bash
./deployment/deploy_agent_engine.sh
```

Notes:
- Economy mode (no Agent Runtime — the in-process ADK runner) only ever
  needs the `deploy_cloud_run.sh` step above, since agent code runs inside
  the same Cloud Run container.
- A redeploy is a new immutable revision; it does **not** touch your data
  (Cloud SQL / Neon Postgres and any GCS artifacts are untouched by a code
  redeploy).
- Env vars / secrets are only picked up on container start. If you only
  changed a secret's *value* (not the code), you don't need a full redeploy
  — see `deployment/README.md`'s Secret rotation section
  (`gcloud run services update ... --update-secrets` forces a new revision
  without rebuilding).
- Rollback: `gcloud run services update-traffic safari-onboarding --to-revisions=<previous-revision>=100 --project my-project --region us-central1` (list revisions with `gcloud run revisions list --service safari-onboarding --project my-project --region us-central1`).

---

## Evaluation

```bash
# State machine transition eval
make eval

# Idle-time dormancy resumption eval (the hard test)
make eval-idle

# Direct venv runner (avoids system package conflicts)
make eval-direct
```

---

### PWA + Offline (Phase B — client portal only)

The client portal is an installable Progressive Web App (PWA) via
`vite-plugin-pwa`. A service worker precaches the static shell
(`/client/`); `/api/*` is never cached — offline data comes from an
app-managed IndexedDB snapshot with an explicit "last synced" banner.

Sighting entries are queued in an IndexedDB outbox when offline and
flushed sequentially via multipart POST when connectivity returns.
Entries are deduplicated by client-minted UUID, mirroring the Stripe
webhook pattern.

**Known limitation:** GPS and compass are captured only at entry time
while the app is open/foreground — a browser PWA cannot track location
in the background. Continuous breadcrumb tracking requires the deferred
Capacitor/native wrapper.

**Privacy:** location access is opt-in per entry, attached only to the
journal entries the client creates, visible to the client and Big Ten
staff, and never collected in the background. Declining still allows
photo+note entries.

### Post-Trip Experience (Phase C)

When a safari ends, the case enters `POST_TRIP` and the post-trip
experience begins. The Campfire Agent (Zaabu) helps the client reflect
through scheduled prompts and semantic memory search.

**Campfire pipeline:** Five timed reflection prompts are scheduled after
the trip ends:
1. **2 hours** — "The dust is still on your boots…"
2. **24 hours** — "What do you miss most about being out there?"
3. **3 days** — "Describe your safari in three words"
4. **7 days** — "Has your perspective shifted?"
5. **30 days** — "The moment you'll be telling friends about"

Each prompt is chained — delivery of one schedules the next. A
`POST /internal/campfire/tick` endpoint (Cloud Scheduler cron) processes
due prompts and marks them delivered via in-app chat.

**Semantic memory:** Sightings, chat transcripts, and trip stats are
chunked, embedded via Vertex AI `text-embedding-004` (768 dimensions),
and stored for cosine-similarity search. The `get_memories` tool lets
the Campfire Agent surface specific moments: "that lioness at sunset,"
"the sound of hippos at dawn." Falls back gracefully when Vertex AI or
pgvector is unavailable (SQLite development mode returns empty results).

**Memoir PDF:** A premium A4 PDF generated via Jinja2 + WeasyPrint, with:
- Cover page (client name, trip dates, company branding)
- Trip stats (parks, species, sightings count, duration)
- Chronological sighting journal with photo tags
- Semantic memory highlights ("Moments to remember")
- Back cover. Regeneratable on demand via the Campfire Agent or staff

**Client portal:** The `PostTripView` provides a welcome-home hero,
MomentPlayer cinematic slideshow, memoir download card, read-only journal
timeline, star rating, and Instagram-style shareable story cards.

**Ops portal:** A `POST_TRIP` pipeline column shows memoir generation
status; expanded case detail includes memoir download, staff-triggered
PDF generation, and a sightings summary.

---

## Customisation

### Add a new tour package
Edit `app/profiles/tour_catalogue.json`. Follow the existing schema. The
`package_matcher` tool reads this file at runtime — no code changes needed.

### Add a new state
1. Add enum value to `SafariJourneyStep` in `app/state_schema.py`
2. Add gate condition in `app/resume_handler.py`
3. Add delegation entry in `app/safari_coordinator/agent.py`
4. Update `GEMINI.md` state machine table

### Change the model
Each sub-agent reads its model id from `app/settings.py` (`AGENT_MODEL_FAST`
/ `AGENT_MODEL_REASONING`), not a hardcoded string — set these in `.env` (or
the deployed service's env vars) rather than editing `agent.py`.
Coordinator and transactional agents (booking, pre_departure,
in_trip, and campfire) use `AGENT_MODEL_FAST` (default
`gemini-2.5-flash`); reasoning-heavy agents (inspiration, planning) use
`AGENT_MODEL_REASONING` (no fixed default — pin the current pro-tier model
at deploy time). `gemini-2.5-flash`/`gemini-2.5-pro` retire on Vertex AI on
**2026-10-16**; don't hardcode either. See
`docs/model-version-resilience.md` for how to handle model retirement
without a code change, including the admin-portal runtime override for
`agent_model_fast`/`agent_model_reasoning`.

### Add Maps Grounding Lite to a new sub-agent
```python
from app.tools.maps_tools import get_maps_toolset

my_agent = LlmAgent(
    tools=[get_maps_toolset(), ...],
    ...
)
```
