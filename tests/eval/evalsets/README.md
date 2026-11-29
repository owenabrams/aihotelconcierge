# Safari Onboarding — Evaluation Sets

Golden ADK evaluation sets for the Safari Coordinator agent graph (plan §3
"Evals" / Task 11), mirroring the pattern used by the
`new-hire-onboarding` reference sample (`tests/eval/eval_config.json` +
`tests/eval/evalsets/*.json`, run via `adk eval`).

## Files

- `../eval_config.json` — evaluation criteria: `tool_trajectory_avg_score`
  (match_type `IN_ORDER`, threshold `1.0`) + `final_response_match_v2`
  (threshold `0.8`, judged by `gemini-3.5-flash`). Same shape/keys as the
  new-hire sample's `eval_config.json` — every case in every evalset below is
  graded against both criteria.
- `safari_journey_eval.json` — six golden conversations covering the MVP
  happy path end to end:
  1. `inquiry_capture_lead` — INQUIRY_RECEIVED, expects `capture_lead`.
  2. `qualifying_match_packages` — QUALIFYING, expects `match_packages`.
  3. `qualifying_generate_proposal` — QUALIFYING, expects `generate_proposal`.
  4. `negotiating_in_policy_discount_update_proposal` — NEGOTIATING, an
     in-policy (8%) discount ask; expects `update_proposal` and **no**
     `notify_salesperson` call.
  5. `negotiating_out_of_policy_discount_notify_salesperson` — NEGOTIATING,
     an out-of-policy (20%, policy max is 10%) discount ask; expects
     `notify_salesperson`.
  6. `ready_to_pay_generate_payment_link` — client accepts and asks to pay;
     expects `generate_payment_link`.
- `idle_time_delay_eval.json` — two cases exercising the PROPOSAL_SENT idle
  gate and resume-after-delay delegation:
  1. `proposal_sent_idle_gate_status_question` — session seeded with
     `current_step=PROPOSAL_SENT`; a status question ("did you get my
     proposal?") must be answered directly from session state with **zero**
     tool calls (`tool_uses: []`) — the coordinator must not transfer to any
     sub-agent while idle.
  2. `resume_into_negotiating_delegates_to_planning` — session seeded with
     `current_step=NEGOTIATING` (as if the server just resumed the case
     after the client replied), and the agent is expected to
     `transfer_to_agent` into `planning_agent` and use its tools
     (`lodge_availability`, `update_proposal`) to handle the request —
     mirroring how the new-hire sample's `dead_time_delay_eval.json` encodes
     delegation via a `transfer_to_agent` tool use.

Every `session_input.state` seeds the same keys `initialize_safari_state`
(`app/safari_coordinator/agent.py`) expects/produces each turn: `case_id`,
`current_step`, `pending_signals`, `escalation_blocked`, plus the
case-summary source data (`client_profile`, `trip_preferences`,
`latest_proposal`) so `case_summary` renders realistically.

## Running

These evals call a real Gemini model (`final_response_match_v2` uses an LLM
judge) — they need either `GOOGLE_API_KEY` (Gemini Developer API) or Vertex
AI Application Default Credentials (`GOOGLE_GENAI_USE_VERTEXAI=true` +
`GOOGLE_CLOUD_PROJECT`/`GOOGLE_CLOUD_LOCATION`). **They are not run in CI**
and are not part of `make test`; the JSON files are only *structurally*
validated offline (schema/shape) by `tests/unit/test_evalset_schema.py`.

`adk eval`'s eval runner needs the extra deps in `google-adk[eval]`
(scikit-learn, rouge-score, litellm, nltk, ...). `pyproject.toml`
deliberately depends on plain `google-adk` (not `google-adk[eval]`): pulling
in that extra transitively drags in a `numpy` release whose bundled
type stubs use `type` statement syntax mypy 2.x can't parse, which breaks
`mypy app/` for *every* file, not just this one (confirmed by testing —
reverted). Install the eval extra yourself, in your own venv/virtualenv, only
when you actually want to run `make eval`/`make eval-idle`/`make eval-direct`
locally:

```bash
uv pip install "google-adk[eval]"
```

Without it, `adk eval` fails fast with `Eval module is not installed, please
install via pip install "google-adk[eval]"` before it even gets to the
credentials check above.

```bash
# via the Makefile (agents-cli eval, if google-agents-cli is installed):
make eval        # runs safari_journey_eval.json
make eval-idle    # runs idle_time_delay_eval.json

# direct venv adk CLI (bypasses agents-cli / system package conflicts):
make eval-direct
# equivalent to:
.venv/bin/adk eval ./app tests/eval/evalsets/safari_journey_eval.json \
    --config_file_path tests/eval/eval_config.json
.venv/bin/adk eval ./app tests/eval/evalsets/idle_time_delay_eval.json \
    --config_file_path tests/eval/eval_config.json
```

`./app` is the agent module path: `adk eval` imports `app/__init__.py`,
which re-exports the coordinator's `app` (`google.adk.apps.App`) — the same
mechanism the new-hire sample's `app/__init__.py` uses (`from .agent import
app`). If you point `adk eval` at a directory without a module-level `app`
or `root_agent`, it raises `Agent module should have either root_agent or
get_agent_async` — that's what led us to add the re-export.

## Schema

Each evalset follows the ADK `EvalSet` format exactly (validated in this
repo against the installed `google-adk` package via
`google.adk.evaluation.local_eval_sets_manager.load_eval_set_from_file`):

```json
{
  "eval_set_id": "unique_id",
  "name": "Human-readable name",
  "description": "What this evalset tests",
  "eval_cases": [
    {
      "eval_id": "case_id",
      "conversation": [
        {
          "invocation_id": "inv_1",
          "user_content": {"parts": [{"text": "User message"}]},
          "final_response": {"role": "model", "parts": [{"text": "Expected reply"}]},
          "intermediate_data": {
            "tool_uses": [{"name": "tool_name", "args": {"...": "..."}}]
          }
        }
      ],
      "session_input": {
        "app_name": "app",
        "user_id": "eval_user",
        "state": {"case_id": "...", "current_step": "...", "...": "..."}
      }
    }
  ]
}
```

Delegation to a sub-agent is itself a tool use named `transfer_to_agent`
with `args: {"agent_name": "<sub_agent_name>"}` (ADK's built-in
auto-transfer mechanism) — list it first, in order, whenever a case expects
the coordinator to hand off before the sub-agent's own tool call(s).
