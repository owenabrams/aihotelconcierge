# Model / version expiration resilience

**Question this answers:** "What happens if new models or versions of Gemini
or Vertex AI itself are released and the current ones expire? How do we deal
with this without rewriting code?"

## Short answer

Model ids are never hardcoded in Python source. Every sub-agent resolves its
model id through one of two settings:

- `AGENT_MODEL_FAST` (env var, `app/settings.py`) — used by the coordinator
  and transactional agents (booking, pre_departure, in_trip, campfire).
- `AGENT_MODEL_REASONING` (env var, optional) — used by reasoning-heavy
  agents (inspiration, planning). Falls back to `AGENT_MODEL_FAST` when unset.

On top of the env vars, the admin portal (Company Settings) exposes a
**per-company runtime override** for both:

- `agent_model_fast` → read by `app.agent_models.get_effective_fast_model_id()`
- `agent_model_reasoning` → read by `app.agent_models.get_effective_reasoning_model_id()`

Both helpers merge the same way: **runtime settings override > env var**.
So when Google deprecates or retires a Gemini model version (this happens on
a published schedule — Vertex AI's model garden lists deprecation dates per
model; as of this writing `gemini-2.5-flash`/`gemini-2.5-pro` are slated to
retire on Vertex AI on **2026-10-16** — see `README.md`), the fix is:

1. Pick the replacement model id from the current Vertex AI model garden.
2. Update `AGENT_MODEL_FAST` / `AGENT_MODEL_REASONING` (env var, next
   deploy) **or** the admin-portal Company Settings `agent_model_fast` /
   `agent_model_reasoning` field (runtime override).
3. Restart the process (see caveat below).

No source code change is required, **as long as the replacement model is
still exposed under the `google.adk.models.Gemini` wrapper with a compatible
API surface** (function-calling / structured-output support). A genuinely
different next-gen model family (not just a version bump) — e.g. one with a
different tool-calling contract — could still need code changes to
`app/sub_agents/*/agent.py`. This mechanism is resilient to **routine version
churn**, not to every conceivable future API shape.

## The catch: restart required, today

Sub-agents build their `Gemini(model=...)` client object **once, at process
**import** time** (`app/agent_models.py::fast_model()` / `reasoning_model()`
are called when each `app/sub_agents/*/agent.py` module is imported). That
means:

- An env var edit takes effect on the **next deploy/restart** — this is
  normal and expected for infra config.
- A **runtime settings** edit via the admin portal (Company Settings ->
  "Fast model" / "Reasoning model") is stored in the database immediately,
  and `get_effective_fast_model_id()` / `get_effective_reasoning_model_id()`
  would report the new value right away if called again — but the actual
  `Gemini` client objects already constructed at import time keep using the
  old model id until the process restarts. **This is a real, disclosed
  limitation, not fixed this round.**

A possible future improvement (not built this round): lazily re-resolve the
model id on each conversational turn instead of freezing it at import time
(e.g. wrap `Gemini(...)` construction behind a thin proxy that calls
`get_effective_fast_model_id()` / `get_effective_reasoning_model_id()` right
before each `generate_content` call). This would make the runtime override
genuinely hot-swappable with zero restart, matching how `public_base_url`
already behaves (see `effective_public_base_url()` in `app/settings.py`,
which *is* read fresh on every request because URL-building happens inside
already-running request handlers, not at agent-construction/import time).

This is exactly parallel to `RuntimeSettingsORM`'s own docstring, which
distinguishes fields read live on every request (`public_base_url`,
`agent_engine_enabled`) from fields that require a restart
(`agent_model_fast`, `agent_model_reasoning`, `database_url`).

## How would we even know a model has expired?

Today: only when a real conversation hits a 404/deprecated-model error from
the Gemini API. **Recommended next step (not built this round):** a periodic
health check / smoke test that hits each *configured* model id
(`AGENT_MODEL_FAST`, `AGENT_MODEL_REASONING` if set, plus any per-company
runtime overrides) with a trivial prompt (e.g. "reply with OK"), wired into
either:

- `/readyz` (fails fast on every readiness probe once a model 404s — good
  for catching it immediately in a monitored deploy), or
- a separate scheduled job (e.g. hourly Cloud Scheduler hitting a new
  `/internal/health/models` endpoint) so a transient Vertex AI blip doesn't
  flip `/readyz` to unhealthy and take down traffic unnecessarily.

This would close the loop on "how do we know before a real client
conversation hits it" — proactive detection instead of reactive
error-log-diving.

## Summary table

| Layer | Where | Restart needed? |
|---|---|---|
| `AGENT_MODEL_FAST` / `AGENT_MODEL_REASONING` env vars | `.env` / Cloud Run env vars | Yes (next deploy) |
| `agent_model_fast` / `agent_model_reasoning` runtime override | Admin portal > Company Settings | Yes today (see caveat above) — a future lazy-resolution change could make this live |
| `public_base_url` runtime override | Admin portal > Company Settings | **No** — read fresh per-request (`effective_public_base_url()`) |
| In-code default (`Settings.AGENT_MODEL_FAST`) | `app/settings.py` | Only matters if no env var/override is set; kept as a *currently-valid* fallback, not a permanent pin — re-verify against the Vertex AI model garden periodically (see the code comment next to the field) |
