# GEMINI.md — AI-Assisted Development Playbook
# Safari Client Onboarding Agent

This file is read by Gemini CLI, Claude Code, and agents-cli Skills when
working on this repository. It describes the architecture, conventions, and
agent design patterns so that AI coding tools can make accurate edits.

---

## Project Purpose

Replace the email-based safari enquiry/onboarding process with a durable,
multi-agent system. Clients onboard at any time without waiting for a
salesperson; the AI concierge qualifies them, generates a personalised
proposal, collects documents, and supports them during and after the trip.

## Architecture in One Sentence

A **Safari Coordinator Agent** owns a durable `SafariJourneyStep` state
machine and delegates to specialised sub-agents (inspired by both the
`new-hire-onboarding` and `travel-concierge` ADK samples). All long-running
idle periods are handled via webhook callbacks — no polling threads.

---

## Key Symbols and Modules

| Symbol | File | Purpose |
|--------|------|---------|
| `root_agent` | `app/safari_coordinator/agent.py` | Entry point registered with ADK. Owns state machine, delegates everything. |
| `SafariJourneyStep` | `app/state_schema.py` | The 8-state enum. **Never skip a state.** |
| `SafariCase` | `app/state_schema.py` | Pydantic model serialised to SQLite / Cloud SQL. |
| `OnboardingResumeHandler` | `app/resume_handler.py` | Webhook callbacks that advance state (payment, doc upload, signature). Implemented as `SafariResumeHandler`; `OnboardingResumeHandler` is a module-level alias (`OnboardingResumeHandler = SafariResumeHandler`) kept so this table stays accurate — README.md and all call sites use `SafariResumeHandler`. |
| `app` (FastAPI instance) | `app/fast_api_app.py` | REST API + live portal routing. Dual cockpit: `/ops/` and `/client/`. |
| `LiveSafariCase` | `app/live_safari.py` | Demo-friendly in-memory case state + local HTML artifact generation. |
| `AgentEngineApp` | `app/agent_engine_app.py` | Vertex AI Agent Runtime wrapper (used by `agents-cli deploy`). |
| `maps_toolset` | `app/tools/maps_tools.py` | Maps Grounding Lite MCP toolset via `McpToolset`. |
| `tour_catalogue` | `app/profiles/tour_catalogue.json` | All safari packages, lodges, pricing tiers. Edit this to add/remove packages. |
| `proposal_generator` | `app/tools/proposal_generator.py` | Renders Jinja2 → HTML proposal artifact served to client portal. |
| `package_matcher` | `app/tools/package_matcher.py` | Scores client preferences against `tour_catalogue.json`. |
| `telemetry` | `app/utils/telemetry.py` | OpenTelemetry → Cloud Trace + Cloud Logging setup. Call `setup_telemetry()` first. |

---

## State Machine — Never Skip States

```
INQUIRY_RECEIVED
    → QUALIFYING           (after lead captured)
    → PROPOSAL_SENT        [IDLE GATE — waits for client to respond]
    → NEGOTIATING          (client asks questions / requests changes)
    → DEPOSIT_PAID         [PAYMENT GATE — webhook: payment_confirmed]
    → PRE_DEPARTURE        [Phase A: active — auto-advanced from DEPOSIT_PAID
                             by the same payment webhook (best-effort; ops
                             can override via POST /api/cases/{id}/transition
                             on failure); readiness checklist, trip brief,
                             travel-date countdown]
    → IN_TRIP              [Phase B: active — travel-date gate or ops override;
                             client-triggered via "Start my trip"; PWA offline
                             field companion: sighting journal, IndexedDB outbox,
                             EXIF extraction + trail gap reconstruction]
    → POST_TRIP            [Phase C: active — after trip end date or ops override;
                             Campfire Agent (Zaabu): reflection, memory recall,
                             trip stats, memoir regeneration]
```

Gate conditions live in `resume_handler.py`. The coordinator checks them
before calling `state_transition()`. Any attempt to advance state without
the gate condition met raises `InvalidStateTransitionError`.

`MVP_ACTIVE_STEPS` (first five) is frozen for the original MVP's historical
tests; `PHASE_A_ACTIVE_STEPS` (first six, adds `PRE_DEPARTURE`) is what new
code and prompts should reference.

---

## Sub-Agent Delegation Map

| State | Sub-Agent Module | Key Tools |
|-------|-----------------|-----------|
| `INQUIRY_RECEIVED` | `sub_agents/inspiration/agent.py` | `capture_lead`, `send_welcome`, `evaluate_safari_intake` (Sage2) |
| `QUALIFYING` | `sub_agents/inspiration/agent.py` | `maps_toolset`, `google_search`, `match_packages`, `evaluate_safari_intake` (Sage2) |
| `PROPOSAL_SENT` | `sub_agents/planning/agent.py` | `generate_proposal`, `lodge_availability` |
| `NEGOTIATING` | `sub_agents/planning/agent.py` | `update_proposal`, `notify_salesperson` |
| `DEPOSIT_PAID` | `sub_agents/booking/agent.py` | `generate_payment_link`, `lock_reservation` |
| `PRE_DEPARTURE` | `sub_agents/pre_departure/agent.py` | `get_checklist`, `update_checklist_item`, `generate_trip_brief`, `set_travel_date` |
| `IN_TRIP` | `sub_agents/in_trip/agent.py` | `get_trip_journal`, `log_sighting`, Maps Lite — active in Phase B |
| `POST_TRIP` | `sub_agents/post_trip/agent.py` | `get_memories`, `get_trip_stats`, `regenerate_memoir`, `get_campfire_history`, `evaluate_campfire_reflection` (Sage2 Campfire Coprocessor) — active in Phase C |

---

## MCP Tools

### Maps Grounding Lite (primary geospatial tool)
- **MCP server**: `https://mapstools.googleapis.com/mcp`
- **Enabled in**: inspiration, planning, pre_departure, in_trip sub-agents
  (same guarded/optional toolset pattern in each; `post_trip` is the sole
  remaining placeholder and does not carry it)
- **Provides**: `search_places`, `lookup_weather`, `compute_routes`
- **Auth**: `GOOGLE_MAPS_API_KEY` env var (restrict to Maps Grounding Lite API in GCP Console)
- See `app/tools/maps_tools.py` for the `McpToolset` config

### Google Search Grounding
- Enabled via ADK built-in `google_search` tool in inspiration sub-agent
- Used for: destination research, visa requirements, park season reports

---

## Coding Conventions

- All agent files must define `root_agent` at module level (ADK requirement)
- All tools are `FunctionTool`-wrapped async functions
- State transitions only happen in `resume_handler.py` — never inside sub-agents
- Sub-agents must not write to `SafariCase` directly — they return structured results
- Every tool must have a docstring (ADK uses it as the tool description for the LLM)
- Use `pydantic` models for all tool inputs and outputs
- Secrets via `SecretManager`, never in `.env` in production

## Environment Variables

| Variable | Required | Description |
|----------|----------|-------------|
| `GOOGLE_CLOUD_PROJECT` | Yes | Your GCP project ID |
| `GOOGLE_CLOUD_LOCATION` | Yes | e.g. `us-central1` |
| `GOOGLE_GENAI_USE_VERTEXAI` | Yes (prod) | Set to `TRUE` for Vertex AI backend |
| `GOOGLE_MAPS_API_KEY` | Yes | Restricted to Maps Grounding Lite API |
| `DATABASE_URL` | No | Defaults to `sqlite:///./safari_cases.db` locally |
| `SALESPERSON_EMAIL` | Yes | Escalation notifications go here |
| `STRIPE_WEBHOOK_SECRET` | Yes (SecretManager) | Stripe webhook signing secret — see `.env.example` for the full variable list (Stripe, SendGrid, auth, models, adapters, etc.) |

---

## Model IDs — env-configurable, never hardcode `gemini-2.5-*`

Sub-agents read model ids from `app.settings.get_settings()`, not literal
strings:

- `AGENT_MODEL_FAST` — coordinator, booking, pre_departure (real tools),
  in_trip (Phase B: real journal/log tools), and the still-placeholder
  `post_trip` sub-agent.
- `AGENT_MODEL_REASONING` (default unset — pin the current pro-tier model
  at deploy time, e.g. `gemini-3.5-pro` if offered) — inspiration and
  planning sub-agents.

Do **not** hardcode `gemini-2.5-flash` / `gemini-2.5-pro`: both retire on
Vertex AI on **2026-10-16**. Change the model by setting `AGENT_MODEL_FAST`
/ `AGENT_MODEL_REASONING` in `.env` (or the deployed service's env vars) —
never by editing a sub-agent's `agent.py` with a literal model string.

---

## Common Tasks for AI Coding Tools

### Add a new tour package
Edit `app/profiles/tour_catalogue.json`. Follow the existing schema:
`{ "id", "name", "tier", "duration_days", "parks", "lodges", "price_usd", "includes", "best_months" }`

### Add a new state
1. Add enum value to `SafariJourneyStep` in `state_schema.py`
2. Add gate condition to `resume_handler.py`
3. Add delegation entry to `root_agent` in `safari_coordinator/agent.py`
4. Update this GEMINI.md table

### Run evals
```bash
agents-cli eval ./app tests/eval/evalsets/safari_journey_eval.json \
  --config_file_path tests/eval/eval_config.json
```

### Deploy to Agent Runtime
```bash
agents-cli deploy
```

---

## Hotel Fleet & Credential Governance Rules

See [.gemini/rules/HOTEL_EXPERIENCE_AND_CREDENTIAL_GOVERNANCE.md](file:///.gemini/rules/HOTEL_EXPERIENCE_AND_CREDENTIAL_GOVERNANCE.md) for full specifications:
1. **Professional Credentials**: Zero hardcoding. Secret Manager in production. Always provide deterministic local mocks for offline/test environments.
2. **Airbnb DLS UI Standards**: Airbnb Coral `#FF385C`, rounded-2xl cards, fluid slide-overs, and mobile-first micro-interactions.
3. **Concession Stacking & Re-Escalation**: When returning guests ask for additional/stacked perks beyond an approved rate, re-escalate to Tier 2 (GM Mr Kash) under a fresh 15-minute SLA timer rather than looping canned responses.
4. **Anti-AI Clichés & Zero Unicode Emojis**: Strictly zero raw Unicode emojis in code, database, API responses, or assistant replies. Use FontAwesome 6 vector glyphs and quiet luxury styling only.
5. **Responsive Viewport Density & WCAG AA Contrast**: Never trap desktop or tablet users in mobile single-column `max-w-xl` traps. Use 2-column layouts (`md:grid md:grid-cols-12 md:gap-6 lg:gap-8` on `>=768px`), 44px touch targets, and high-contrast typography over frosted glass.
6. **Property Fleet Tenant Media Isolation & Progressive Disclosure**: Media assets (wallpaper, hero banner, WhatsApp hotlines) must be strictly isolated to the property ID across database and client cache. Pre-arrival check-in forms and in-house resident tools must use progressive disclosure and never render simultaneously.
7. **Dynamic Multi-Department SLA Dispatch**: Service requests and chat personas must dynamically route to the on-duty specialist (Chef Emmanuel for F&B, Grace Nakato for Housekeeping, Godfrey Mukasa for Transport, Alice Namubiru for Front Desk) with verified department SLA timers, never hardcoding a single department.
