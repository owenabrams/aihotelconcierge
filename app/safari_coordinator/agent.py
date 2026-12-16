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
"""Safari Coordinator root agent (plan §2.5).

Routes only; never does work itself, never calls a state-transition tool.
`initialize_safari_state` (a `before_agent_callback`) seeds the session-state
keys the coordinator's instruction template reads every turn
(`current_step`, `case_id`, `case_summary`, `pending_signals`,
`escalation_blocked`) with sensible defaults for a fresh session — the
FastAPI chat route (Task 6) is expected to have already populated
`current_step` / `case_id` / `pending_signals` / `escalation_blocked` from
the authoritative `SafariCase` before invoking the runner, but this callback
guarantees the keys exist (and `case_summary` is (re)computed) even on the
very first turn or in ad-hoc/local ADK CLI sessions.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from google.adk.agents import Agent
from google.adk.apps import App

from app.agent_models import fast_model
from app.safari_coordinator import prompt
from app.safari_coordinator.personas import persona_for_step
from app.state_schema import SafariJourneyStep
from app.sub_agents.booking.agent import booking_agent
from app.sub_agents.in_trip.agent import in_trip_agent
from app.sub_agents.inspiration.agent import inspiration_agent
from app.sub_agents.planning.agent import planning_agent
from app.sub_agents.post_trip.agent import post_trip_agent
from app.sub_agents.pre_departure.agent import pre_departure_agent

if TYPE_CHECKING:  # pragma: no cover - typing only
    from google.adk.agents.callback_context import CallbackContext


def _build_case_summary(state: dict) -> str:
    """Derive a concise, factual case + catalogue briefing from session state.

    Reads the state keys seeded every turn by `_state_delta_for_case`:
    client profile, trip preferences, wishlist, matched/catalogue packages,
    latest proposal, escalations, policy caps, payment/booking, readiness
    checklist, sightings/memoir status, and live Sage2/Jev coprocessor triage.
    Returns the default message when state is empty (unit-test invariant).
    """
    parts: list[str] = []

    client_profile = state.get("client_profile") or {}
    if isinstance(client_profile, dict) and any(client_profile.values()):
        c_bits = []
        if client_profile.get("name"):
            c_bits.append(f"name={client_profile['name']}")
        if client_profile.get("email"):
            c_bits.append(f"email={client_profile['email']}")
        if client_profile.get("country"):
            c_bits.append(f"country={client_profile['country']}")
        if client_profile.get("phone"):
            c_bits.append(f"phone={client_profile['phone']}")
        if c_bits:
            parts.append("Client: " + ", ".join(c_bits))

    preferences = state.get("trip_preferences") or {}
    if isinstance(preferences, dict) and any(preferences.values()):
        pref_bits = [f"{key}={value}" for key, value in preferences.items() if value]
        if pref_bits:
            parts.append("Preferences: " + ", ".join(pref_bits))

    wishlist = state.get("wishlist") or []
    if wishlist:
        parts.append("Wishlist: " + ", ".join(str(w) for w in wishlist[:6]))

    latest_proposal = state.get("latest_proposal")
    if isinstance(latest_proposal, dict) and latest_proposal:
        prop_bits = [
            f"v{latest_proposal.get('version')}",
            f"package={latest_proposal.get('package_name') or latest_proposal.get('package_id')} ({latest_proposal.get('package_id')})",
            f"total_usd=${latest_proposal.get('price_usd')}",
        ]
        if latest_proposal.get("assigned_specialist"):
            prop_bits.append(f"specialist={latest_proposal['assigned_specialist']}")
        parts.append("Latest proposal: " + ", ".join(prop_bits))
    elif latest_proposal:
        parts.append(f"Latest proposal: {latest_proposal}")

    latest_matches = state.get("latest_matches") or []
    if isinstance(latest_matches, list) and latest_matches:
        match_strs = [
            f"{m.get('name')} [{m.get('package_id')}] (${m.get('price_usd', '?')}, {m.get('duration_days', '?')}d)"
            for m in latest_matches[:3]
            if isinstance(m, dict)
        ]
        if match_strs:
            parts.append("Top matched packages: " + " | ".join(match_strs))

    catalogue_summary = state.get("catalogue_summary") or []
    if isinstance(catalogue_summary, list) and catalogue_summary:
        cat_strs = [
            f"{p.get('package_id') or p.get('id')}: {p.get('name')} ({p.get('country') or ''}, {p.get('tier')}, {p.get('duration_days')}d, ${p.get('price_usd')}/pax, best={','.join(p.get('best_months') or [])}, status={p.get('itinerary_status', 'published')})"
            for p in catalogue_summary[:10]
            if isinstance(p, dict)
        ]
        if cat_strs:
            parts.append("Authoritative catalogue: " + " | ".join(cat_strs))

    policy_summary = state.get("policy_summary")
    if isinstance(policy_summary, dict) and policy_summary:
        parts.append(
            f"Policy: max_auto_discount_pct={policy_summary.get('max_discount_pct', 10)}%, "
            f"deposit_pct={policy_summary.get('deposit_pct', 30)}%"
        )

    escalations = state.get("escalations_summary") or []
    if isinstance(escalations, list) and escalations:
        esc_strs = []
        for e in escalations[-3:]:
            if isinstance(e, dict):
                bit = f"{e.get('status')}: {e.get('reason')}"
                if e.get("approved_discount_pct") is not None:
                    bit += f" (approved_discount_pct={e['approved_discount_pct']}%)"
                if e.get("resolution"):
                    bit += f" -> {e['resolution']}"
                esc_strs.append(bit)
        if esc_strs:
            parts.append("Escalations: " + "; ".join(esc_strs))

    booking = state.get("booking_summary")
    if isinstance(booking, dict) and booking:
        parts.append(
            f"Booked package: {booking.get('package_name') or booking.get('package_id')}, "
            f"total_usd=${booking.get('price_usd')}, days={booking.get('duration_days')}"
        )

    if state.get("travel_date"):
        parts.append(f"Travel date: {state['travel_date']}")

    folio = state.get("folio_summary")
    if isinstance(folio, dict) and (folio.get("package_total_usd") or folio.get("paid_total_usd") or folio.get("balance_due_usd")):
        f_bit = (
            f"Folio: status={folio.get('status')}, "
            f"paid=${folio.get('paid_total_usd', 0):.2f}/${folio.get('package_total_usd', 0):.2f} USD, "
            f"balance_due=${folio.get('balance_due_usd', 0):.2f}"
        )
        if folio.get("balance_due_date"):
            f_bit += f" (due {folio['balance_due_date']})"
        open_extras = folio.get("open_extras") or []
        if open_extras:
            extras_str = ", ".join(f"{e.get('title')} (${e.get('amount_usd', 0):.2f})" for e in open_extras[:3])
            f_bit += f", open_extras=[{extras_str}]"
        parts.append(f_bit)
    else:
        payment = state.get("payment_summary")
        if isinstance(payment, dict) and payment:
            parts.append(f"Payment: ${payment.get('amount')} {payment.get('currency', 'USD')}")

    docs = state.get("documents_summary") or []
    if isinstance(docs, list) and docs:
        doc_strs = [f"{d.get('doc_type')}:{d.get('status', 'uploaded')}" for d in docs[:6] if isinstance(d, dict)]
        if doc_strs:
            parts.append("Travel documents: " + ", ".join(doc_strs))

    checklist = state.get("checklist_summary") or []
    if isinstance(checklist, list) and checklist:
        pending_items = [c.get("label") or c.get("key") for c in checklist if isinstance(c, dict) and c.get("status") != "done"]
        done_count = len(checklist) - len(pending_items)
        parts.append(
            f"Checklist: {done_count}/{len(checklist)} done"
            + (f" (pending: {', '.join(str(x) for x in pending_items[:4])})" if pending_items else "")
        )

    sightings = state.get("sightings_summary")
    if isinstance(sightings, dict) and sightings:
        s_bit = (
            f"Trip journal: {sightings.get('count', 0)} sightings, "
            f"sharing={sightings.get('location_sharing_enabled', False)} "
            f"({sightings.get('location_sharing_scope', 'guide')})"
        )
        if sightings.get("memoir_version"):
            s_bit += f", memoir_v={sightings['memoir_version']} (ready={sightings.get('memoir_ready', False)})"
        if sightings.get("recent_notes"):
            s_bit += f", recent={'; '.join(sightings['recent_notes'][:3])}"
        parts.append(s_bit)

    coprocessor = state.get("coprocessor_summary")
    if coprocessor:
        parts.append(f"Sage2+Jev Triage: {coprocessor}")

    if not parts:
        return "No case details captured yet."
    return " | ".join(parts)


async def initialize_safari_state(callback_context: "CallbackContext") -> None:
    """Seed `current_step`, `case_id`, `case_summary`, `pending_signals`, and
    `escalation_blocked` in session state, defaulting for fresh sessions.

    Runs before every coordinator turn (`before_agent_callback`). Never
    overwrites values the caller (FastAPI chat route, Task 6) has already
    placed in session state for this turn — it only fills in defaults for
    keys that are missing, and always (re)computes `case_summary` from
    whatever case data is present so the instruction template stays fresh.
    """
    state = callback_context.state
    if "current_step" not in state:
        state["current_step"] = SafariJourneyStep.INQUIRY_RECEIVED
    if "case_id" not in state:
        state["case_id"] = None
    if "pending_signals" not in state:
        state["pending_signals"] = []
    if "escalation_blocked" not in state:
        state["escalation_blocked"] = False
    state["case_summary"] = _build_case_summary(state)
    # Persona is always recomputed from the authoritative step (like
    # case_summary) so a mid-session transition — e.g. the payment webhook
    # advancing the case to PRE_DEPARTURE — flips the voice on the next turn.
    state["persona_style"] = persona_for_step(state["current_step"])


root_agent = Agent(
    name="safari_coordinator",
    model=fast_model(),
    description=(
        "Routes the client's safari onboarding conversation to the right specialist "
        "sub-agent based on the case's current SafariJourneyStep; never does the work itself."
    ),
    instruction=prompt.COORDINATOR_INSTR,
    sub_agents=[
        inspiration_agent,
        planning_agent,
        booking_agent,
        pre_departure_agent,
        in_trip_agent,
        post_trip_agent,
    ],
    before_agent_callback=initialize_safari_state,
)

# ADK entry point: `agents-cli deploy` / the ADK CLI discover the `App` (or,
# on older ADK versions, fall back to the bare `root_agent`) — export both so
# either discovery mechanism works.
app = App(root_agent=root_agent, name="app")


__all__ = ["app", "initialize_safari_state", "root_agent"]
