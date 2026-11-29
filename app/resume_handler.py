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
"""`SafariResumeHandler` — the ONLY place `SafariCase.current_step` may change.

Mirrors the wake-up runner pattern and structured-JSON logging style of the
new-hire-onboarding sample's `app/resume_handler.py`, adapted for a
DB-backed `SafariCase` (source of truth) with an ADK session mirrored via
`state_delta` wake-up turns, per plan §2.3.

Every state change goes through :meth:`SafariResumeHandler.transition`,
which enforces two things before persisting:

1. Membership in `ALLOWED_TRANSITIONS` (the strictly-linear, never-skip
   table from `app/state_schema.py`).
2. A gate predicate (:meth:`SafariResumeHandler.gate_ok`) specific to the
   destination step (lead captured, proposal rendered, client action
   recorded, verified payment present — DEPOSIT_PAID and PRE_DEPARTURE share
   the same evidence; IN_TRIP opens when the travel date is reached or via an
   ops override before it; POST_TRIP opens once the trip end
   (travel_date + duration) is in the past, or via an ops override before it).

Webhook entry points (`payment_confirmed_callback`, `client_action_callback`,
`escalation_resolved_callback`) are the external-facing callers of
`transition`; each is idempotent — it calls
`repo.mark_webhook_processed(provider, event_id)` first and returns
silently (logging only, appending nothing) on a duplicate delivery.

The ADK `Runner` import is kept lazy/optional: this module must import
cleanly even when `google-adk` is not installed/configured (e.g. plain unit
tests). When `runner_factory` is `None` (or the ADK types are unavailable),
wake-up turns are skipped and only logged.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Callable
from datetime import date, timedelta
from typing import TYPE_CHECKING, Any, Literal

from app.admin_repo import AdminRepository
from app.booking_snapshot import booking_snapshot_from_proposal
from app.checklist import (
    build_checklist_for_package,
    clear_checklist_definitions,
    set_checklist_definitions,
)
from app.db import CaseRepository
from app.settings import get_settings
from app.state_schema import (
    ALLOWED_TRANSITIONS,
    BookingSnapshot,
    CaseEvent,
    PaymentRecord,
    ProposalRecord,
    SafariCase,
    SafariJourneyStep,
    TripPreferences,
    _new_id,
    _utcnow,
)
from app.tools.package_matcher import get_package

if TYPE_CHECKING:  # pragma: no cover - typing only, avoids a hard ADK dependency
    from google.adk.runners import Runner

logger = logging.getLogger("safari.resume")

# Case-event actor "roles" are a small, closed literal set on `CaseEvent`
# (see app/state_schema.py). Callers of `transition()`/the webhook callbacks
# pass richer, free-text actors (e.g. "webhook:stripe", "ops:jane@acme.com")
# for audit clarity; `_case_event_role` maps those down to the closed set for
# the `CaseEvent.actor` column, while the full original string is preserved
# in the event's `payload["actor"]` for the audit trail.
_CASE_EVENT_ROLES = frozenset({"agent", "client", "ops", "webhook", "system"})

ClientActionKind = Literal["proposal_viewed", "proposal_accepted", "revision_requested"]

# Client actions the client-action webhook accepts, per plan §2.9. Shared with
# `app/fast_api_app.py`'s request validation so the two layers can never drift.
CLIENT_ACTION_KINDS: frozenset[str] = frozenset(
    {"proposal_viewed", "proposal_accepted", "revision_requested"}
)

# Only these client actions move PROPOSAL_SENT -> NEGOTIATING. A bare
# "proposal_viewed" records an audit event only — viewing a proposal is not,
# by itself, evidence of a client response the planning agent should act on.
NEGOTIATING_TRIGGER_ACTIONS: frozenset[str] = frozenset(
    {"proposal_accepted", "revision_requested"}
)


class InvalidStateTransitionError(Exception):
    """Raised when a requested `SafariCase.current_step` transition is illegal.

    Covers both "not in `ALLOWED_TRANSITIONS`" (skip/backward/unknown-step)
    and "gate predicate failed" (e.g. no proposal rendered yet) cases, with a
    message that names the case, the attempted from/to steps, and the reason.
    """


def _case_event_role(actor: str) -> Literal["agent", "client", "ops", "webhook", "system"]:
    """Map a free-text actor (e.g. "ops:jane@acme.com") to the closed `CaseEvent.actor` set."""
    role = actor.split(":", 1)[0]
    if role in _CASE_EVENT_ROLES:
        return role  # type: ignore[return-value]
    return "system"


def _build_wake_up_message(case: SafariCase, reason: str, *, actor: str = "") -> str:
    """Build a client-safe internal wake-up prompt aligned with conversation context.

    When ops manually advances a case or a webhook updates state, Zuri (or Zaabu in
    POST_TRIP) receives the new server stage and package details so she can continue
    the conversation directly with the client in character without ever leaking raw
    `"Admin manual override"` text or addressing internal staff.
    """
    client_name = case.client.name or "the client"
    step_value = case.current_step.value
    persona = "Zaabu" if case.current_step == SafariJourneyStep.POST_TRIP else "Zuri"

    latest_proposal = case.proposals[-1] if case.proposals else None
    pkg_name: str | None = None
    if case.booking and case.booking.package_name:
        pkg_name = case.booking.package_name
    elif latest_proposal is not None:
        if latest_proposal.booking_snapshot and latest_proposal.booking_snapshot.package_name:
            pkg_name = latest_proposal.booking_snapshot.package_name
        else:
            pkg = get_package(latest_proposal.package_id)
            pkg_name = (
                pkg.get("name")
                if isinstance(pkg, dict) and pkg.get("name")
                else latest_proposal.package_id
            )

    pkg_clause = f", package='{pkg_name}'" if pkg_name else ""
    price_clause = (
        f", proposal_total_usd={latest_proposal.price_usd:,.0f}"
        if latest_proposal is not None and latest_proposal.price_usd
        else ""
    )
    origin = "manual staff update" if actor.startswith("ops:") else reason
    return (
        f"[System stage update: stage={step_value}, client={client_name}"
        f"{pkg_clause}{price_clause}, trigger={origin}. "
        f"Speak directly and warmly to {client_name} in-character as {persona}, "
        "continuing seamlessly from their earlier conversation and preferences and inviting them "
        "to take the next step in this stage. Never address staff or mention internal overrides.]"
    )


def _infer_duration_from_case(case: SafariCase) -> int:
    """Infer the trip duration in days for a case.

    A package's ``duration_days`` is a catalogue reference that needs a DB
    session to resolve, which a pure gate predicate cannot open — so this
    prefers the preferences' ``duration_days`` (captured during qualifying)
    and falls back to 7 days (a reasonable safari default).
    """
    if case.preferences and case.preferences.duration_days:
        return case.preferences.duration_days
    return 7  # reasonable safari default


class SafariResumeHandler:
    """Validates + persists `SafariCase` state transitions and wakes the agent session.

    Args:
        repo: the `CaseRepository` used to load/save cases and append/list
            audit events. The only object allowed to touch the `cases` /
            `case_events` / `webhook_events` tables.
        runner_factory: zero-arg callable returning an ADK `Runner`, used to
            send a wake-up turn after a successful transition. Optional so
            unit tests can pass `None` — wake-up turns are then skipped
            (logged only), never blocking the state change itself.
    """

    def __init__(
        self,
        repo: CaseRepository,
        runner_factory: Callable[[], "Runner"] | None = None,
    ) -> None:
        self._repo = repo
        self._runner_factory = runner_factory

    # -- structured logging -------------------------------------------------

    def _log_structured(self, severity: str, message: str, **kwargs: Any) -> None:
        """Emit a JSON-ish structured log line that Cloud Logging can parse natively."""
        payload = {"severity": severity, "message": message, **kwargs}
        if severity == "ERROR":
            logger.error(json.dumps(payload, default=str))
        else:
            logger.info(json.dumps(payload, default=str))

    # -- gate predicates (pure, unit-testable) ------------------------------

    def gate_ok(
        self,
        case: SafariCase,
        to_step: SafariJourneyStep,
        case_events: list[CaseEvent] | None = None,
        actor: str | None = None,
    ) -> tuple[bool, str]:
        """Return `(True, reason)` if `case` may enter `to_step`, else `(False, reason)`.

        Pure predicate: does not touch the DB itself. `transition()` fetches
        `case_events` via `repo.list_events` and passes them in (with `actor`)
        for the NEGOTIATING gate (recorded client action) and the IN_TRIP gate
        (actor-aware ops override); other gates only need the `case` object
        itself. Passing `case_events=None` is equivalent to an empty list, and
        `actor=None` (the default) keeps every existing call site/test
        signature-compatible.
        """
        if to_step == SafariJourneyStep.QUALIFYING:
            if case.client.name and case.client.email:
                return True, "lead captured (client.name and client.email present)"
            if actor and actor.startswith("ops:"):
                return True, "ops manual override (lead capture in progress)"
            return False, "lead not captured: client.name and client.email are required"

        if to_step == SafariJourneyStep.PROPOSAL_SENT:
            if case.proposals:
                return True, "at least one proposal has been rendered"
            if actor and actor.startswith("ops:"):
                return True, "ops manual override (draft proposal synthesis)"
            return False, "no proposal has been rendered yet"

        if to_step == SafariJourneyStep.NEGOTIATING:
            for event in case_events or []:
                if event.kind == "client_action" and event.payload.get(
                    "action"
                ) in NEGOTIATING_TRIGGER_ACTIONS:
                    return True, f"client action recorded: {event.payload.get('action')}"
            if actor and actor.startswith("ops:"):
                return True, "ops manual override (bypassing client action wait)"
            return (
                False,
                "no client action recorded yet (need proposal_accepted or revision_requested)",
            )

        if to_step in (SafariJourneyStep.DEPOSIT_PAID, SafariJourneyStep.PRE_DEPARTURE):
            # Same evidence for both legs: PRE_DEPARTURE means "deposit is
            # recorded", whether reached by auto-advance or ops override.
            if case.payment is not None and case.payment.event_id:
                return True, "verified payment record present"
            return False, "no verified payment record present"

        if to_step == SafariJourneyStep.IN_TRIP:
            # Phase B: the trip starts once the travel date is reached, or
            # early via an ops manual override. Allows either UTC or local date
            # to be reached so guests in ahead-of-UTC timezones (e.g. EAT / UTC+3)
            # are not blocked on their travel day.
            travel_date = case.preferences.travel_date if case.preferences else None
            current_date = max(_utcnow().date(), date.today())
            if travel_date is not None and current_date >= travel_date:
                return True, "travel date reached"
            if actor and actor.startswith("ops:"):
                return True, "ops manual override before travel date"
            return False, "travel date not reached (or not set) — ops can override"

        if to_step == SafariJourneyStep.POST_TRIP:
            # Phase C: post-trip opens when the travel_date + duration_days is
            # in the past, or via an ops manual override before that.
            if case.preferences is None:
                return False, "no trip preferences set — cannot determine trip end"
            travel_date = case.preferences.travel_date
            if travel_date is None:
                if actor and actor.startswith("ops:"):
                    return True, "ops manual override (no travel date set)"
                return False, "no travel date set — cannot determine trip end"
            # Infer trip duration from the accepted proposal's package
            duration_days = _infer_duration_from_case(case)
            trip_end = travel_date + timedelta(days=duration_days)
            current_date = max(_utcnow().date(), date.today())
            if current_date >= trip_end:
                return True, "trip has ended (travel_date + duration in the past)"
            if actor and actor.startswith("ops:"):
                return True, "ops manual override before trip end"
            return (
                False,
                f"trip still in progress (ends {trip_end.isoformat()}) — ops can override",
            )

        return False, f"no gate defined for {to_step}"

    # -- the only place current_step changes --------------------------------

    async def transition(
        self,
        case_id: str,
        to_step: SafariJourneyStep,
        *,
        actor: str,
        reason: str,
        payload: dict[str, Any] | None = None,
        suppress_wake_up: bool = False,
    ) -> SafariCase:
        """Validate and persist a `current_step` transition, then wake the agent session.

        1. Load the case.
        2. Check `to_step` is in `ALLOWED_TRANSITIONS[case.current_step]` AND
           `gate_ok(case, to_step, case_events, actor=actor)` passes.
        3. Persist the new `current_step` + `step_entered_at` via `repo.save`.
        4. Append a `state_transition` `CaseEvent` (from/to/reason/actor).
        5. On-enter PRE_DEPARTURE: if the checklist is still empty, seed it
           (see `_seed_checklist_if_entering_pre_departure`). On-enter
           IN_TRIP: append a `trip_started` audit event (see
           `_record_trip_started`). On-enter POST_TRIP: record `trip_ended`
           and fire the Phase C background hooks (see `_record_trip_ended`).
        6. Best-effort wake-up turn via the ADK runner (skipped/logged only
           if `runner_factory` is `None`, or unconditionally when
           `suppress_wake_up=True` — used by the auto-advance chain so a
           single payment webhook sends one wake-up turn, not two).

        Raises:
            InvalidStateTransitionError: if the case does not exist, the
                transition is not in `ALLOWED_TRANSITIONS`, or the gate for
                `to_step` fails.
        """
        case = await self._repo.get(case_id)
        if case is None:
            raise InvalidStateTransitionError(f"case {case_id!r} not found")

        from_step = case.current_step
        allowed_next = ALLOWED_TRANSITIONS.get(from_step, set())
        if to_step not in allowed_next:
            raise InvalidStateTransitionError(
                f"case {case_id}: {from_step} -> {to_step} is not an allowed transition "
                f"(allowed: {sorted(step.value for step in allowed_next)})"
            )

        case_events = await self._repo.list_events(case_id)
        gate_passed, gate_reason = self.gate_ok(case, to_step, case_events, actor=actor)
        if not gate_passed:
            raise InvalidStateTransitionError(
                f"case {case_id}: {from_step} -> {to_step} blocked: {gate_reason}"
            )

        step_entered_at = _utcnow()

        def _apply_step(current: SafariCase) -> SafariCase:
            updates: dict[str, Any] = {"current_step": to_step, "step_entered_at": step_entered_at}
            if actor and actor.startswith("ops:"):
                # Lead capture fail-safe:
                if not current.client.name or not current.client.email:
                    c_updates: dict[str, Any] = {}
                    if not current.client.name:
                        c_updates["name"] = "Valued Guest"
                    if not current.client.email:
                        c_updates["email"] = "guest@example.com"
                    updates["client"] = current.client.model_copy(update=c_updates)

                # Proposal fail-safe:
                if to_step in (
                    SafariJourneyStep.PROPOSAL_SENT,
                    SafariJourneyStep.NEGOTIATING,
                    SafariJourneyStep.DEPOSIT_PAID,
                    SafariJourneyStep.PRE_DEPARTURE,
                    SafariJourneyStep.IN_TRIP,
                    SafariJourneyStep.POST_TRIP,
                ):
                    if not current.proposals:
                        from app.live_safari import make_proposal_token
                        from app.proposal_resolver import resolve_best_package_for_case_sync
                        from app.tools.catalogue_tools import calculate_package_price
                        from app.tools.proposal_generator import _build_itinerary

                        pkg = resolve_best_package_for_case_sync(current, prefer_published=False) or {
                            "id": "safari-custom-package",
                            "name": "Tailored Safari Expedition",
                            "duration_days": 5,
                            "price_usd": 3500.0,
                            "best_months": ["jul"],
                            "lodges": [],
                        }
                        party_size = (
                            (current.preferences.party_size if current.preferences else None) or 2
                        )
                        month = (
                            (current.preferences.travel_month if current.preferences else None)
                            or (pkg.get("best_months") or ["jan"])[0]
                        )
                        try:
                            priced = calculate_package_price(pkg, party_size, month)
                            prop_price_usd = float(priced.total_usd)
                        except Exception:
                            prop_price_usd = float(pkg.get("price_usd") or 0.0) * float(party_size)

                        prop_token = make_proposal_token(
                            case_id, 1, secret=get_settings().PROPOSAL_TOKEN_SECRET
                        )
                        synthetic_prop = ProposalRecord(
                            version=1,
                            package_id=str(pkg["id"]),
                            price_usd=prop_price_usd,
                            html_artifact_id=f"proposal_v1_{case_id}.html",
                            token=prop_token,
                            created_at=_utcnow(),
                            hero_image_url=pkg.get("hero_image_url"),
                            itinerary_snapshot=_build_itinerary(pkg),
                        )
                        synthetic_prop = synthetic_prop.model_copy(
                            update={
                                "booking_snapshot": booking_snapshot_from_proposal(
                                    synthetic_prop,
                                    legacy_package=pkg,
                                    legacy_normalized=False,
                                )
                            }
                        )
                        updates["proposals"] = [synthetic_prop]

                # Payment and booking fail-safe:
                if to_step in (
                    SafariJourneyStep.DEPOSIT_PAID,
                    SafariJourneyStep.PRE_DEPARTURE,
                    SafariJourneyStep.IN_TRIP,
                    SafariJourneyStep.POST_TRIP,
                ):
                    proposals_list = updates.get("proposals") or current.proposals
                    active_proposal = proposals_list[-1] if proposals_list else None
                    resolved_pkg = (
                        get_package(active_proposal.package_id)
                        if active_proposal is not None
                        else None
                    )
                    if resolved_pkg is None:
                        from app.proposal_resolver import resolve_best_package_for_case_sync

                        resolved_pkg = resolve_best_package_for_case_sync(
                            current, prefer_published=False
                        )

                    if current.booking is None:
                        if active_proposal is not None:
                            updates["booking"] = booking_snapshot_from_proposal(
                                active_proposal,
                                legacy_package=resolved_pkg,
                                legacy_normalized=False,
                            )
                        elif resolved_pkg is not None:
                            updates["booking"] = BookingSnapshot(
                                proposal_version=1,
                                package_id=str(resolved_pkg["id"]),
                                package_name=resolved_pkg.get("name"),
                                price_usd=float(resolved_pkg.get("price_usd") or 0.0),
                                duration_days=resolved_pkg.get("duration_days"),
                            )

                    if current.payment is None or not current.payment.event_id:
                        target_booking = updates.get("booking") or current.booking
                        price_basis_usd = float(
                            (active_proposal.price_usd if active_proposal is not None else None)
                            or (target_booking.price_usd if target_booking is not None else None)
                            or ((resolved_pkg or {}).get("price_usd") or 0.0)
                        )
                        deposit_cents = max(100, int(round(price_basis_usd * 0.30 * 100)))
                        updates["payment"] = PaymentRecord(
                            checkout_session_id=f"cs_manual_{_new_id()[:8]}",
                            amount=deposit_cents,
                            currency="usd",
                            status="confirmed",
                            event_id=f"ops_manual_{_new_id()[:8]}",
                            receipt_url=None,
                            created_at=_utcnow(),
                        )

                # Travel date fail-safe:
                if to_step == SafariJourneyStep.PRE_DEPARTURE:
                    if not current.preferences or not current.preferences.travel_date:
                        prefs = current.preferences or TripPreferences()
                        updates["preferences"] = prefs.model_copy(
                            update={"travel_date": date.today() + timedelta(days=14)}
                        )
                elif to_step == SafariJourneyStep.IN_TRIP:
                    if (
                        not current.preferences
                        or not current.preferences.travel_date
                        or current.preferences.travel_date > date.today()
                    ):
                        prefs = current.preferences or TripPreferences()
                        updates["preferences"] = prefs.model_copy(
                            update={"travel_date": date.today()}
                        )
                elif to_step == SafariJourneyStep.POST_TRIP:
                    if (
                        not current.preferences
                        or not current.preferences.travel_date
                        or current.preferences.travel_date >= date.today()
                    ):
                        prefs = current.preferences or TripPreferences()
                        updates["preferences"] = prefs.model_copy(
                            update={"travel_date": date.today() - timedelta(days=7)}
                        )

            if (
                to_step in (SafariJourneyStep.DEPOSIT_PAID, SafariJourneyStep.PRE_DEPARTURE)
                and current.booking is None
                and "booking" not in updates
            ):
                proposals_list = updates.get("proposals") or current.proposals
                active_proposal = proposals_list[-1] if proposals_list else None
                if active_proposal is not None:
                    resolved_pkg = get_package(active_proposal.package_id)
                    if resolved_pkg is None:
                        from app.proposal_resolver import resolve_best_package_for_case_sync

                        resolved_pkg = resolve_best_package_for_case_sync(
                            current, prefer_published=False
                        )
                    updates["booking"] = booking_snapshot_from_proposal(
                        active_proposal,
                        legacy_package=resolved_pkg,
                        legacy_normalized=False,
                    )

            return current.model_copy(update=updates)

        # ADK dispatches every tool call in a turn concurrently, so a
        # transition (e.g. triggered from `capture_lead`) commonly races
        # another tool (e.g. `add_to_wishlist`) writing the same case row in
        # the same turn -- retry on the resulting lost-update conflict via
        # `CaseRepository.save_with_retry` instead of letting the bare
        # `repo.save()` this used to call surface as an unhandled 500 (see
        # that method's docstring for the full story; confirmed live and by
        # `test_concurrent_internal_tool_calls_do_not_lose_updates`).
        updated_case = await self._repo.save_with_retry(case_id, _apply_step)

        event_payload: dict[str, Any] = {
            "from": from_step.value,
            "to": to_step.value,
            "reason": reason,
            "actor": actor,
        }
        if payload:
            event_payload.update(payload)
        await self._repo.append_event(
            case_id,
            CaseEvent(
                actor=_case_event_role(actor),
                kind="state_transition",
                detail=reason,
                payload=event_payload,
            ),
        )

        self._log_structured(
            "INFO",
            f"case {case_id} transitioned {from_step} -> {to_step}",
            event="state_transition",
            case_id=case_id,
            from_step=from_step.value,
            to_step=to_step.value,
            actor=actor,
            reason=reason,
        )

        if to_step == SafariJourneyStep.PRE_DEPARTURE:
            updated_case = await self._seed_checklist_if_entering_pre_departure(updated_case)

        if to_step == SafariJourneyStep.IN_TRIP:
            await self._record_trip_started(updated_case, actor)

        # Auto-disable location sharing when leaving IN_TRIP (privacy control —
        # the assigned safari specialist should not track a client after the trip
        # ends). Also clears the legacy trail immediately so stale GPS data is never left
        # in the case payload, and purges the dedicated telemetry store (Task 14:
        # purpose withdrawal leaves no retained samples) with a bounded,
        # coordinate-free summary for legacy consumers.
        if from_step == SafariJourneyStep.IN_TRIP and case.location_sharing_enabled:
            from app.db import session_scope  # noqa: PLC0415 - local import like other lazy paths
            from app.tracking.service import TrackingService  # noqa: PLC0415

            try:
                async with session_scope() as session:
                    await TrackingService(session).purge_case_samples(case_id)
            except Exception:  # noqa: BLE001 - purge must never block the transition
                self._log_structured(
                    "WARNING",
                    f"failed to purge dedicated GPS samples for case {case_id}",
                    event="telemetry_purge_failed",
                    case_id=case_id,
                )
            updated_case = await self._repo.save_with_retry(
                case_id,
                lambda current: current.model_copy(
                    update={
                        "location_sharing_enabled": False,
                        "location_trail": [],
                        "location_telemetry_summary": {
                            "consent": False,
                            "storage": "dedicated",
                            "retention_hours": 2,
                            "recorded_samples": 0,
                        },
                    }
                ),
            )

        if to_step == SafariJourneyStep.POST_TRIP:
            updated_case = await self._record_trip_ended(updated_case, actor)

        if not suppress_wake_up:
            await self._wake_agent(
                updated_case, _build_wake_up_message(updated_case, reason, actor=actor)
            )
        return updated_case

    async def _seed_checklist_if_entering_pre_departure(self, case: SafariCase) -> SafariCase:
        """Seed the readiness checklist the first time a case enters PRE_DEPARTURE.

        Runs for both the auto-advance chain and an ops manual override —
        both funnel through `transition()`. No-op if the checklist is
        already populated (seed-once). Resolves the booked package from the
        case's latest `ProposalRecord`; falls back to the baseline six items
        (`build_checklist_for_package(None)`) when there is no proposal or
        the referenced package can no longer be resolved from the catalogue.
        """
        if case.checklist:
            return case

        package = None
        if case.booking is not None:
            # Checklist extras and package identity are fixed at acceptance.
            # Old snapshots without this field are deliberately resolved once
            # through the legacy catalogue path, preserving their prior
            # behavior while new bookings never observe later package edits.
            extras = case.booking.pre_departure_checklist_extras
            if extras is None:
                legacy_package = get_package(case.booking.package_id) or {}
                extras = list(legacy_package.get("pre_departure_checklist_extras") or [])
            package = {
                "id": case.booking.package_id,
                "pre_departure_checklist_extras": extras,
                "lodges": [lodge.model_dump() for lodge in case.booking.lodges],
            }
        elif case.proposals:
            package = get_package(case.proposals[-1].package_id)

        # Pre-load company-scoped checklist definitions from the DB so the sync
        # `build_checklist_for_package` can merge them on top of the baseline
        # six. `build_checklist_for_package` is sync and cannot run its own
        # async query, so the caller pre-loads here and clears afterwards — the
        # same cache pattern used for the catalogue in
        # `app.tools.package_matcher`. When no definitions exist (e.g. the DB
        # is not yet seeded) `list_definitions` returns an empty list, which is
        # falsy, so the merge is skipped and behaviour is unchanged (baseline
        # six + package extras only).
        company_id = getattr(case, "company_id", None) or get_settings().DEFAULT_COMPANY_ID
        admin_repo = AdminRepository(self._repo._session)
        definitions = await admin_repo.list_definitions(
            company_id=company_id, active_only=True
        )
        set_checklist_definitions(definitions)
        try:
            checklist = build_checklist_for_package(
                package, db=self._repo._session, company_id=company_id
            )
        finally:
            clear_checklist_definitions()

        updated_case = await self._repo.save_with_retry(
            case.id, lambda current: current.model_copy(update={"checklist": checklist})
        )
        await self._repo.append_event(
            case.id,
            CaseEvent(
                actor="system",
                kind="checklist_updated",
                detail="checklist seeded",
                payload={"item_count": len(checklist)},
            ),
        )
        self._log_structured(
            "INFO",
            f"case {case.id}: checklist seeded ({len(checklist)} items)",
            event="checklist_seeded",
            case_id=case.id,
            item_count=len(checklist),
        )
        return updated_case

    async def _record_trip_started(self, case: SafariCase, actor: str) -> None:
        """Append a `trip_started` audit event when a case enters IN_TRIP.

        Mirrors `_seed_checklist_if_entering_pre_departure` but simpler: the
        transition already persisted the new `current_step`, and nothing on
        the case object needs to change, so there is no extra save/reload.
        The payload records the case's `travel_date` (ISO, or `None` when an
        ops override started the trip before a date was set) and the full
        original `actor` string for the audit trail; `CaseEvent.actor` holds
        the closed-set role via `_case_event_role`.
        """
        travel_date = case.preferences.travel_date if case.preferences else None
        await self._repo.append_event(
            case.id,
            CaseEvent(
                actor=_case_event_role(actor),
                kind="trip_started",
                detail="trip started",
                payload={
                    "travel_date": travel_date.isoformat() if travel_date else None,
                    "actor": actor,
                },
            ),
        )
        self._log_structured(
            "INFO",
            f"case {case.id}: trip started",
            event="trip_started",
            case_id=case.id,
            travel_date=travel_date.isoformat() if travel_date else None,
            actor=actor,
        )

    async def _record_trip_ended(self, case: SafariCase, actor: str) -> SafariCase:
        """Record that a case's trip ended and fire the Phase C on-enter hooks.

        Mirrors ``_seed_checklist_if_entering_pre_departure``: the transition
        already persisted the new ``current_step``, and this method layers on
        the Phase C post-trip bookkeeping. Specifically:

        1. Sets ``trip_ended_at`` and bumps ``memoir_version`` to 1 on the case.
        2. Appends a ``trip_ended`` CaseEvent (audit trail).
        3. Fires background tasks (best-effort, logged on failure — never
           propagated, so a hook failure cannot roll back the transition):
           a. Schedules the first campfire prompt (``schedule_kind="2h"``).
           b. Ingests case content as embeddings for semantic memory search.

        Memoir PDF generation is async and owned by the memoir module
        (Task 30); this hook only seeds ``memoir_version`` so that module
        knows a memoir is due.

        Returns the reloaded case so ``transition()`` can thread it through
        to the wake-up turn.
        """
        now = _utcnow()
        updated = await self._repo.save_with_retry(
            case.id,
            lambda current: current.model_copy(
                update={"trip_ended_at": now, "memoir_version": 1}
            ),
        )

        await self._repo.append_event(
            case.id,
            CaseEvent(
                actor=_case_event_role(actor),
                kind="trip_ended",
                detail="trip ended — entered POST_TRIP",
                payload={
                    "trip_ended_at": now.isoformat(),
                    "actor": actor,
                },
            ),
        )
        self._log_structured(
            "INFO",
            f"case {case.id}: trip ended, entering POST_TRIP",
            event="trip_ended",
            case_id=case.id,
            trip_ended_at=now.isoformat(),
        )

        # Fire background hooks (best-effort — failures logged, not propagated).
        try:
            await self._schedule_first_campfire(updated)
        except Exception as exc:  # noqa: BLE001 - best-effort, must not roll back the transition
            self._log_structured(
                "ERROR",
                f"case {case.id}: failed to schedule first campfire prompt: {exc}",
                event="campfire_schedule_failed",
                case_id=case.id,
                error=str(exc),
            )
        try:
            await self._ingest_case_memories(updated)
        except Exception as exc:  # noqa: BLE001 - best-effort, must not roll back the transition
            self._log_structured(
                "ERROR",
                f"case {case.id}: failed to ingest case embeddings: {exc}",
                event="embedding_ingest_failed",
                case_id=case.id,
                error=str(exc),
            )

        return updated

    async def _schedule_first_campfire(self, case: SafariCase) -> None:
        """Schedule the lowest-order active company definition for a completed trip.

        Legacy hardcoded values are used only for companies with no definition
        rows at all.  An intentionally empty/inactive definition set therefore
        disables scheduling instead of quietly reviving old content.
        """
        company_id = case.company_id or get_settings().DEFAULT_COMPANY_ID
        definitions = await AdminRepository(self._repo._session).list_campfire_prompt_definitions(
            company_id=company_id, active_only=True
        )
        if definitions:
            definition = definitions[0]
            await self._repo.add_campfire_prompt(
                case_id=case.id,
                prompt_text=definition.prompt_text,
                schedule_kind=definition.schedule_kind,
                definition_id=definition.id,
            )
            schedule_kind = definition.schedule_kind
        else:
            all_definitions = await AdminRepository(self._repo._session).list_campfire_prompt_definitions(
                company_id=company_id, active_only=False
            )
            if all_definitions:
                self._log_structured(
                    "WARNING",
                    f"case {case.id}: no active campfire definitions; not scheduling prompt",
                    event="campfire_schedule_skipped",
                    case_id=case.id,
                )
                return
            logger.warning(
                "case %s company %s has no campfire definitions; using legacy fallback",
                case.id,
                company_id,
            )
            await self._repo.add_campfire_prompt(
                case_id=case.id,
                prompt_text=(
                    "How are you settling back in after your incredible journey? "
                    "Take a moment — the dust is still on your boots and the memories "
                    "are fresh. What's the first thing that comes to mind?"
                ),
                schedule_kind="2h",
            )
            schedule_kind = "2h"
        self._log_structured(
            "INFO",
            f"case {case.id}: first campfire prompt scheduled",
            event="campfire_scheduled",
            case_id=case.id,
            schedule_kind=schedule_kind,
        )

    async def _ingest_case_memories(self, case: SafariCase) -> None:
        """Ingest case content as embeddings for semantic memory search.

        The embeddings module is optional (Phase C): when it is not present
        the ingestion is skipped with a warning rather than failing the
        on-enter hook.
        """
        try:
            from app.embeddings import ingest_case_embeddings
        except ImportError:
            self._log_structured(
                "WARNING",
                f"case {case.id}: embeddings module not available, skipping ingestion",
                event="embeddings_skipped",
                case_id=case.id,
            )
            return
        count = await ingest_case_embeddings(case, self._repo._session)
        self._log_structured(
            "INFO",
            f"case {case.id}: ingested {count} embedding chunks",
            event="embeddings_ingested",
            case_id=case.id,
            chunk_count=count,
        )

    # -- wake-up runner (optional) -------------------------------------------

    async def _wake_agent(self, case: SafariCase, message_text: str) -> None:
        """Best-effort ADK wake-up turn.

        Never raises — a failure here must not undo the transition.
        """
        if self._runner_factory is None:
            self._log_structured(
                "INFO",
                f"skipping wake-up turn for case {case.id} (no runner_factory configured)",
                event="wake_up_skipped",
                case_id=case.id,
                current_step=case.current_step.value,
            )
            return

        if not case.session_id:
            self._log_structured(
                "WARNING",
                f"skipping wake-up turn for case {case.id} (no session_id on case)",
                event="wake_up_skipped",
                case_id=case.id,
                current_step=case.current_step.value,
            )
            return

        try:
            from google.genai import types
        except ImportError:  # pragma: no cover - optional dependency path
            self._log_structured(
                "WARNING",
                f"skipping wake-up turn for case {case.id} (google-genai not installed)",
                event="wake_up_skipped",
                case_id=case.id,
                current_step=case.current_step.value,
            )
            return

        self._log_structured(
            "INFO",
            f"sending wake-up turn for case {case.id}",
            event="wake_up_start",
            case_id=case.id,
            session_id=case.session_id,
            current_step=case.current_step.value,
        )

        try:
            from app.chat_service import _state_delta_for_case

            state_delta = _state_delta_for_case(case)
        except Exception:
            state_delta = {
                "current_step": case.current_step.value,
                "pending_signals": [],
            }

        try:
            runner = self._runner_factory()
            async with asyncio.timeout(30.0):
                async for _event in runner.run_async(
                    user_id=case.user_id,
                    session_id=case.session_id,
                    new_message=types.Content(
                        role="user", parts=[types.Part.from_text(text=message_text)]
                    ),
                    state_delta=state_delta,
                ):
                    self._log_structured(
                        "INFO",
                        f"wake-up execution event for case {case.id}",
                        event="runner_event",
                        case_id=case.id,
                    )
            self._log_structured(
                "INFO",
                f"wake-up turn completed for case {case.id}",
                event="runner_turn_success",
                case_id=case.id,
            )
        except Exception as exc:  # noqa: BLE001 - best-effort, must not roll back the transition
            self._log_structured(
                "ERROR",
                f"wake-up turn failed for case {case.id}: {exc}",
                event="runner_turn_failure",
                case_id=case.id,
                error=str(exc),
            )

    # -- webhook entry points (idempotent) -----------------------------------

    async def payment_confirmed_callback(
        self,
        case_id: str,
        checkout_session_id: str,
        amount: int,
        currency: str,
        event_id: str,
        *,
        provider: str = "stripe",
        payment_method: str | None = None,
        reference: str | None = None,
        notes: str | None = None,
        status: str = "confirmed",
        payment_kind: str = "deposit",
    ) -> None:
        """Stripe (or sandbox) payment webhook, or a staff manual-payment marking.

        Records the payment installment in `payments` (keeping `payment` synced
        for backward compatibility), reconciles any open extra charges against
        surplus above the package price, then transitions NEGOTIATING ->
        DEPOSIT_PAID (and auto-advances to PRE_DEPARTURE) when at NEGOTIATING.
        """
        first_delivery = await self._repo.mark_webhook_processed(provider, event_id)
        if not first_delivery:
            self._log_structured(
                "INFO",
                f"duplicate {provider} webhook event {event_id} ignored",
                event="webhook_duplicate",
                provider=provider,
                event_id=event_id,
                case_id=case_id,
            )
            return

        try:
            await self._apply_payment_confirmed(
                case_id,
                checkout_session_id,
                amount,
                currency,
                event_id,
                provider=provider,
                payment_method=payment_method,
                reference=reference,
                notes=notes,
                status=status,
                payment_kind=payment_kind,
            )
        except Exception:
            await self._repo.unmark_webhook_processed(provider, event_id)
            raise

    async def _apply_payment_confirmed(
        self,
        case_id: str,
        checkout_session_id: str,
        amount: int,
        currency: str,
        event_id: str,
        *,
        provider: str = "stripe",
        payment_method: str | None = None,
        reference: str | None = None,
        notes: str | None = None,
        status: str = "confirmed",
        payment_kind: str = "deposit",
    ) -> None:
        """The act half of `payment_confirmed_callback` (post-dedupe)."""
        from app.folio import (  # noqa: PLC0415
            compute_safari_folio,
            effective_payments,
            reconcile_extra_charges,
        )

        case = await self._repo.get(case_id)
        if case is None:
            self._log_structured(
                "ERROR",
                f"payment_confirmed_callback: case {case_id} not found",
                event="webhook_error",
                provider=provider,
                event_id=event_id,
                case_id=case_id,
            )
            raise ValueError(f"case {case_id!r} not found")

        resolved_kind = (
            payment_kind
            if payment_kind in {"deposit", "balance", "extra_settlement", "refund"}
            else "deposit"
        )
        payment = PaymentRecord(
            checkout_session_id=checkout_session_id,
            amount=amount,
            currency=currency,
            paid_at=_utcnow(),
            event_id=event_id,
            provider=provider,
            status=status,
            kind=resolved_kind,
            payment_method=payment_method,
            reference=reference,
            notes=notes,
        )
        existing_payments = [p for p in effective_payments(case) if p.event_id != event_id]
        updated_payments = [*existing_payments, payment]
        provisional_case = case.model_copy(
            update={"payment": payment, "payments": updated_payments}
        )
        reconciled_charges = reconcile_extra_charges(
            provisional_case, latest_payment_id=payment.id
        )
        updated_case = provisional_case.model_copy(
            update={"extra_charges": reconciled_charges}
        )
        await self._repo.save(updated_case)

        folio_after = compute_safari_folio(updated_case)
        await self._repo.append_event(
            case_id,
            CaseEvent(
                actor="webhook",
                kind="payment_confirmed",
                detail=(
                    f"{provider} {resolved_kind} payment {amount} {currency} confirmed"
                    + (f" via {payment_method}" if payment_method else "")
                ),
                payload={
                    "payment_id": payment.id,
                    "payment_kind": resolved_kind,
                    "checkout_session_id": checkout_session_id,
                    "amount": amount,
                    "currency": currency,
                    "event_id": event_id,
                    "provider": provider,
                    "payment_method": payment_method,
                    "reference": reference,
                    "paid_total_cents": folio_after["paid_total_cents"],
                    "balance_due_cents": folio_after["balance_due_cents"],
                },
            ),
        )

        self._log_structured(
            "INFO",
            f"case {case_id}: payment confirmed via {provider}",
            event="payment_confirmed",
            case_id=case_id,
            checkout_session_id=checkout_session_id,
            amount=amount,
            currency=currency,
            event_id=event_id,
            provider=provider,
            payment_method=payment_method,
            reference=reference,
        )

        # Only advance when the case is still at NEGOTIATING. The Stripe
        # webhook always fires from NEGOTIATING (a client must accept a
        # proposal before paying), so this guard is a no-op for Stripe. A
        # manual marking may target a case already advanced past the payment
        # gate — in that case the payment record + audit event above are the
        # whole action, and re-transitioning would fail the
        # `ALLOWED_TRANSITIONS` check (NEGOTIATING -> DEPOSIT_PAID is the only
        # payment transition).
        if case.current_step != SafariJourneyStep.NEGOTIATING:
            return

        await self.transition(
            case_id,
            SafariJourneyStep.DEPOSIT_PAID,
            actor=f"webhook:{provider}",
            reason=f"{provider} payment confirmed",
            payload={"event_id": event_id, "checkout_session_id": checkout_session_id},
            suppress_wake_up=True,
        )

        # Auto-advance DEPOSIT_PAID -> PRE_DEPARTURE (plan §2 / Task 2). Best-effort:
        # a failure here must NOT propagate to `payment_confirmed_callback`'s
        # mark-then-act handling (which would incorrectly unmark the stripe dedupe
        # row for the *first* leg, which already succeeded). The case simply stays
        # at DEPOSIT_PAID for ops to override manually.
        try:
            await self.transition(
                case_id,
                SafariJourneyStep.PRE_DEPARTURE,
                actor="system:auto_advance",
                reason="deposit cleared — advancing to pre-departure",
                payload={"event_id": event_id},
            )
        except Exception as exc:  # noqa: BLE001 - best-effort, must not roll back DEPOSIT_PAID
            self._log_structured(
                "ERROR",
                f"case {case_id}: auto-advance to PRE_DEPARTURE failed: {exc}",
                event="auto_advance_failed",
                case_id=case_id,
                event_id=event_id,
                error=str(exc),
            )
            try:
                await self._repo.append_event(
                    case_id,
                    CaseEvent(
                        actor="system",
                        kind="auto_advance_failed",
                        detail=str(exc),
                        payload={"event_id": event_id, "to": SafariJourneyStep.PRE_DEPARTURE.value},
                    ),
                )
            except Exception as append_exc:  # noqa: BLE001 - best-effort audit, never raise
                self._log_structured(
                    "ERROR",
                    f"case {case_id}: failed to append auto_advance_failed event: {append_exc}",
                    event="auto_advance_failed_event_append_failed",
                    case_id=case_id,
                    event_id=event_id,
                    error=str(append_exc),
                )

    async def client_action_callback(
        self,
        case_id: str,
        action: ClientActionKind,
        event_id: str,
        detail: dict[str, Any],
        *,
        suppress_wake_up: bool = False,
    ) -> None:
        """Client-action webhook (proposal viewed/accepted/revision requested).

        Always records a `client_action` audit event. Only `proposal_accepted`
        and `revision_requested` drive PROPOSAL_SENT -> NEGOTIATING;
        `proposal_viewed` alone records an event with no transition (viewing
        is not evidence of a response the planning agent should act on).

        Idempotent on `(provider="client_action", event_id)`; the dedupe row
        is unmarked if the action fails after the mark (mark-then-act), so a
        retry of a genuinely-failed delivery is not dropped as a duplicate.
        """
        first_delivery = await self._repo.mark_webhook_processed("client_action", event_id)
        if not first_delivery:
            self._log_structured(
                "INFO",
                f"duplicate client-action webhook event {event_id} ignored",
                event="webhook_duplicate",
                provider="client_action",
                event_id=event_id,
                case_id=case_id,
            )
            return

        try:
            await self._apply_client_action(
                case_id, action, event_id, detail, suppress_wake_up=suppress_wake_up
            )
        except Exception:
            await self._repo.unmark_webhook_processed("client_action", event_id)
            raise

    async def _apply_client_action(
        self,
        case_id: str,
        action: ClientActionKind,
        event_id: str,
        detail: dict[str, Any],
        *,
        suppress_wake_up: bool = False,
    ) -> None:
        """The act half of `client_action_callback` (post-dedupe)."""
        case = await self._repo.get(case_id)
        if case is None:
            self._log_structured(
                "ERROR",
                f"client_action_callback: case {case_id} not found",
                event="webhook_error",
                provider="client_action",
                event_id=event_id,
                case_id=case_id,
            )
            raise ValueError(f"case {case_id!r} not found")

        # Acceptance is the sole moment a mutable proposal becomes a booking.
        # Copy the proposal contract before any later transition/agent activity
        # can observe the case; consumers then switch on ``case.booking`` rather
        # than the negotiable current proposal or current catalogue state.
        if action == "proposal_accepted" and case.current_step == SafariJourneyStep.PROPOSAL_SENT:
            supplied_version = (detail or {}).get("proposal_version")
            if not case.proposals:
                raise InvalidStateTransitionError(
                    f"case {case_id} has no proposal to accept"
                )
            latest = case.proposals[-1]
            if supplied_version is not None and supplied_version != latest.version:
                raise InvalidStateTransitionError(
                    f"proposal version {supplied_version} is not latest version {latest.version}"
                )
            if case.booking is not None:
                if case.booking.proposal_version != latest.version:
                    raise InvalidStateTransitionError(
                        f"case {case_id} already has accepted proposal "
                        f"v{case.booking.proposal_version}"
                    )
                # A delivery retried with a new transport event id is still an
                # idempotent acceptance replay. Do not add a second audit event
                # or repeat the state transition.
                return

            package = get_package(latest.package_id)
            booking = booking_snapshot_from_proposal(latest, legacy_package=package)
            case = await self._repo.save_with_retry(
                case_id,
                lambda current: current
                if current.booking is not None
                else current.model_copy(update={"booking": booking}),
            )

        await self._repo.append_event(
            case_id,
            CaseEvent(
                actor="client",
                kind="client_action",
                detail=action,
                payload={"action": action, "event_id": event_id, **(detail or {})},
            ),
        )

        self._log_structured(
            "INFO",
            f"case {case_id}: client action {action} recorded",
            event="client_action",
            case_id=case_id,
            action=action,
            event_id=event_id,
        )

        is_trigger_action = action in NEGOTIATING_TRIGGER_ACTIONS
        if is_trigger_action and case.current_step == SafariJourneyStep.PROPOSAL_SENT:
            await self.transition(
                case_id,
                SafariJourneyStep.NEGOTIATING,
                actor="client",
                reason=f"client action: {action}",
                payload={"action": action, "event_id": event_id},
                suppress_wake_up=suppress_wake_up,
            )

    async def escalation_resolved_callback(
        self,
        case_id: str,
        escalation_id: str,
        resolved_by: str,
        resolution: str,
        override_step: SafariJourneyStep | None = None,
        approved_discount_pct: float | None = None,
    ) -> None:
        """Ops resolves an escalation: unblock the thread, optionally override the step.

        Marks the matching `EscalationRecord` resolved (`thread_blocked=False`),
        appends an `escalation_resolved` audit event, then either executes
        `override_step` via `transition()` (still validated against
        `ALLOWED_TRANSITIONS` + gates) or sends a plain wake-up turn so the
        agent thread can proceed.

        Idempotent on `(provider="escalation_resolved", event_id=escalation_id)`
        — resolving the same escalation twice is a no-op the second time. The
        dedupe row is unmarked if the resolution fails after the mark
        (mark-then-act), so ops can retry a genuinely-failed resolve.
        """
        first_delivery = await self._repo.mark_webhook_processed(
            "escalation_resolved", escalation_id
        )
        if not first_delivery:
            self._log_structured(
                "INFO",
                f"duplicate escalation-resolved event {escalation_id} ignored",
                event="webhook_duplicate",
                provider="escalation_resolved",
                event_id=escalation_id,
                case_id=case_id,
            )
            return

        try:
            await self._apply_escalation_resolved(
                case_id, escalation_id, resolved_by, resolution, override_step,
                approved_discount_pct,
            )
        except Exception:
            await self._repo.unmark_webhook_processed("escalation_resolved", escalation_id)
            raise

    async def _apply_escalation_resolved(
        self,
        case_id: str,
        escalation_id: str,
        resolved_by: str,
        resolution: str,
        override_step: SafariJourneyStep | None = None,
        approved_discount_pct: float | None = None,
    ) -> None:
        """The act half of `escalation_resolved_callback` (post-dedupe)."""
        case = await self._repo.get(case_id)
        if case is None:
            self._log_structured(
                "ERROR",
                f"escalation_resolved_callback: case {case_id} not found",
                event="webhook_error",
                provider="escalation_resolved",
                event_id=escalation_id,
                case_id=case_id,
            )
            raise ValueError(f"case {case_id!r} not found")

        found = False
        updated_escalations = []
        for escalation in case.escalations:
            if escalation.id == escalation_id:
                found = True
                escalation = escalation.model_copy(
                    update={
                        "status": "resolved",
                        "thread_blocked": False,
                        "resolved_by": resolved_by,
                        "notes": resolution,
                        "approved_discount_pct": approved_discount_pct,
                        "resolved_at": _utcnow(),
                    }
                )
            updated_escalations.append(escalation)

        if not found:
            raise ValueError(f"escalation {escalation_id!r} not found on case {case_id!r}")

        updated_case = case.model_copy(update={"escalations": updated_escalations})
        await self._repo.save(updated_case)

        await self._repo.append_event(
            case_id,
            CaseEvent(
                actor="ops",
                kind="escalation_resolved",
                detail=resolution,
                payload={
                    "escalation_id": escalation_id,
                    "resolved_by": resolved_by,
                    "resolution": resolution,
                    "approved_discount_pct": approved_discount_pct,
                    "actor": f"ops:{resolved_by}",
                },
            ),
        )

        self._log_structured(
            "INFO",
            f"case {case_id}: escalation {escalation_id} resolved by {resolved_by}",
            event="escalation_resolved",
            case_id=case_id,
            escalation_id=escalation_id,
            resolved_by=resolved_by,
        )

        if override_step is not None:
            await self.transition(
                case_id,
                override_step,
                actor=f"ops:{resolved_by}",
                reason=f"escalation resolved: {resolution}",
                payload={"escalation_id": escalation_id},
            )
        else:
            await self._wake_agent(updated_case, f"Escalation resolved: {resolution}")


# GEMINI.md names this handler `OnboardingResumeHandler`; README.md names it
# `SafariResumeHandler`. Plan decision: README wins, GEMINI.md stays true via
# this alias (see plan header, "Repo spec deviations").
OnboardingResumeHandler = SafariResumeHandler
