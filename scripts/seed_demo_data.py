"""Seed realistic demo data for bigtenonboarding via the REAL HTTP API.

Creates 8 SafariCase records -- one per SafariJourneyStep state -- by driving
each case through the app's own HTTP endpoints (case creation, lead capture,
proposal generation, client-action webhook, manual payment, staff transition
overrides, sighting logging, memoir regeneration). This guarantees every
proposal token / stored HTML artifact / payment record is produced by the
app's real code paths, so viewing any seeded case in the client-portal,
ops-portal, or admin-portal renders correctly (no "invalid proposal token"
errors from hand-crafted tokens).

A small number of descriptive TripPreferences fields (budget_usd,
travel_month, interests, duration_days) have no REST endpoint -- they are
normally set by the AI chat agent's own tool calls during a live
conversation. For those only, this script writes directly to the DB via the
app's own repository classes (not via HTTP). This does not affect security
or gating logic (tokens, payments, transitions) -- only cosmetic trip
preferences.

Idempotent: re-running deletes-then-recreates only the 8 cases owned by the
fixed SEED_EMAILS list, identified by client email.

Usage (from repo root, with the backend NOT necessarily running for the
DB-only cleanup pass, but RUNNING for the HTTP-driven creation pass):

    export PATH="$HOME/.local/bin:$PATH"
    uv run python scripts/seed_demo_data.py

Requires:
- Backend running at BASE_URL (default http://127.0.0.1:8000)
- .env INTERNAL_API_TOKEN matching this script's INTERNAL_TOKEN
- .env AUTH_DISABLED=true (so /api/admin/manual-payment and the staff
  transition-override endpoint don't require a real bearer token)
"""

from __future__ import annotations

import asyncio
import os
import sys
from datetime import date, datetime, timedelta, timezone

import httpx

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.db import CaseRepository, session_scope  # noqa: E402
from app.state_schema import SafariJourneyStep  # noqa: E402

BASE_URL = os.environ.get("SEED_BASE_URL", "http://127.0.0.1:8000")
INTERNAL_TOKEN = os.environ.get("INTERNAL_API_TOKEN", "local-dev-internal-token")
INTERNAL_HEADERS = {"Authorization": f"Bearer {INTERNAL_TOKEN}"}
COMPANY_ID = "default-company"

# Real packages auto-seeded by the app at startup (from tour_catalogue.json).
PKG_MASAI_CLASSIC = "ke-masai-mara-classic-6d"
PKG_VOLCANOES = "rw-volcanoes-luxury-4d"
PKG_BWINDI = "ug-bwindi-gorilla-classic-5d"
PKG_MASAI_LUXURY = "ke-masai-mara-luxury-8d"
PKG_NORTHERN = "tz-northern-circuit-luxury-9d"
PKG_SERENGETI_CLASSIC = "tz-serengeti-classic-7d"
PKG_SERENGETI_BUDGET = "tz-serengeti-budget-camping-6d"
PKG_ZANZIBAR = "zz-zanzibar-beach-addon-4d"

# One realistic lead per target state, in step order.
SEED_LEADS = [
    {
        "step": SafariJourneyStep.INQUIRY_RECEIVED,
        "name": "Amara Okafor",
        "email": "amara.okafor@example.com",
        "phone": "+234-802-555-0143",
        "country": "Nigeria",
        "party_size": 2,
        "budget_usd": 6000,
        "travel_month": "sep",
        "interests": ["big cats", "birding"],
        "duration_days": 7,
        "package_id": PKG_SERENGETI_CLASSIC,
    },
    {
        "step": SafariJourneyStep.QUALIFYING,
        "name": "Marcus Chen",
        "email": "marcus.chen@example.com",
        "phone": "+1-415-555-0187",
        "country": "United States",
        "party_size": 4,
        "budget_usd": 15000,
        "travel_month": "jul",
        "interests": ["family", "gorillas"],
        "duration_days": 5,
        "package_id": PKG_BWINDI,
    },
    {
        "step": SafariJourneyStep.PROPOSAL_SENT,
        "name": "Priya Sharma",
        "email": "priya.sharma@example.com",
        "phone": "+91-98-2055-0176",
        "country": "India",
        "party_size": 2,
        "budget_usd": 9500,
        "travel_month": "oct",
        "interests": ["honeymoon", "luxury lodges"],
        "duration_days": 4,
        "package_id": PKG_VOLCANOES,
    },
    {
        "step": SafariJourneyStep.NEGOTIATING,
        "name": "Liam O'Sullivan",
        "email": "liam.osullivan@example.com",
        "phone": "+353-87-555-0129",
        "country": "Ireland",
        "party_size": 2,
        "budget_usd": 5000,
        "travel_month": "nov",
        "interests": ["photography", "wildebeest migration"],
        "duration_days": 6,
        "package_id": PKG_SERENGETI_BUDGET,
    },
    {
        "step": SafariJourneyStep.DEPOSIT_PAID,
        "name": "Fatima Al-Rashid",
        "email": "fatima.alrashid@example.com",
        "phone": "+971-50-555-0198",
        "country": "United Arab Emirates",
        "party_size": 6,
        "budget_usd": 58000,
        "travel_month": "dec",
        "interests": ["luxury", "multi-generational family"],
        "duration_days": 8,
        "package_id": PKG_MASAI_LUXURY,
    },
    {
        "step": SafariJourneyStep.PRE_DEPARTURE,
        "name": "Noah Bergström",
        "email": "noah.bergstrom@example.com",
        "phone": "+46-70-555-0164",
        "country": "Sweden",
        "party_size": 2,
        "budget_usd": 13000,
        "travel_month": "sep",
        "interests": ["hot air balloon", "luxury lodges"],
        "duration_days": 9,
        "package_id": PKG_NORTHERN,
    },
    {
        "step": SafariJourneyStep.IN_TRIP,
        "name": "Daniel Kim",
        "email": "daniel.kim@example.com",
        "phone": "+82-10-5550-6655",
        "country": "South Korea",
        "party_size": 2,
        "budget_usd": 7000,
        "travel_month": "aug",
        "interests": ["migration", "photography"],
        "duration_days": 6,
        "package_id": PKG_MASAI_CLASSIC,
    },
    {
        "step": SafariJourneyStep.POST_TRIP,
        "name": "Sofia Rossi",
        "email": "sofia.rossi@example.com",
        "phone": "+39-347-555-0112",
        "country": "Italy",
        "party_size": 2,
        "budget_usd": 4000,
        "travel_month": "jun",
        "interests": ["beach relaxation", "snorkeling"],
        "duration_days": 4,
        "package_id": PKG_ZANZIBAR,
    },
]

SEED_EMAILS = [lead["email"] for lead in SEED_LEADS]


def _log(msg: str) -> None:
    print(f"[seed] {msg}", flush=True)


async def _delete_existing(client: httpx.AsyncClient) -> None:
    """Delete any previously-seeded cases (by email) via direct DB access."""
    async with session_scope() as session:
        repo = CaseRepository(session)
        existing = await repo.list(company_id=COMPANY_ID, limit=1000)
        deleted = 0
        for case in existing:
            if case.client and case.client.email in SEED_EMAILS:
                await repo.delete(case.id)
                deleted += 1
        _log(f"deleted {deleted} previously-seeded case(s)")


async def _patch_preferences(case_id: str, lead: dict) -> None:
    """Direct-DB patch for TripPreferences fields with no REST endpoint.

    Runs immediately after case creation, before any preferences exist, so
    this always builds a fresh TripPreferences (never overwrites an
    endpoint-set field such as party_size, which is applied later by
    `_capture_lead`).
    """
    from app.state_schema import TripPreferences

    async with session_scope() as session:
        repo = CaseRepository(session)

        def _mutate(current):
            base = current.preferences.model_dump() if current.preferences else {}
            base.update(
                {
                    "budget_usd": lead["budget_usd"],
                    "travel_month": lead["travel_month"],
                    "interests": lead["interests"],
                    "duration_days": lead["duration_days"],
                }
            )
            return current.model_copy(update={"preferences": TripPreferences(**base)})

        await repo.save_with_retry(case_id, _mutate)


async def _create_case(client: httpx.AsyncClient, lead: dict) -> str:
    resp = await client.post(
        "/api/cases",
        json={
            "name": lead["name"],
            "email": lead["email"],
            "phone": lead["phone"],
            "country": lead["country"],
            "source": "website",
            "company_id": COMPANY_ID,
        },
    )
    resp.raise_for_status()
    case_id = resp.json()["case"]["id"]
    await _patch_preferences(case_id, lead)
    return case_id


async def _capture_lead(client: httpx.AsyncClient, case_id: str, lead: dict) -> None:
    resp = await client.post(
        f"/internal/cases/{case_id}/lead",
        headers=INTERNAL_HEADERS,
        json={
            "name": lead["name"],
            "email": lead["email"],
            "phone": lead["phone"],
            "country": lead["country"],
            "party_size": lead["party_size"],
            "source": "website",
        },
    )
    resp.raise_for_status()


async def _create_proposal(client: httpx.AsyncClient, case_id: str, lead: dict) -> None:
    resp = await client.post(
        f"/internal/cases/{case_id}/proposals",
        headers=INTERNAL_HEADERS,
        json={"package_id": lead["package_id"], "party_size": lead["party_size"], "month": lead["travel_month"]},
    )
    resp.raise_for_status()


async def _accept_proposal(client: httpx.AsyncClient, case_id: str) -> None:
    resp = await client.post(
        "/api/webhooks/client-action",
        json={"case_id": case_id, "action": "proposal_accepted", "detail": {}},
    )
    resp.raise_for_status()


async def _manual_payment(client: httpx.AsyncClient, case_id: str, lead: dict) -> None:
    amount = round(lead["budget_usd"] * 0.3, 2)  # realistic 30% deposit
    resp = await client.post(
        "/api/admin/manual-payment",
        json={
            "case_id": case_id,
            "amount_paid_usd": amount,
            "payment_method": "bank_transfer",
            "reference": f"TXN-{case_id[:8].upper()}",
            "notes": "30% deposit received via bank transfer",
        },
    )
    resp.raise_for_status()


async def _force_step(case_id: str, step: SafariJourneyStep) -> None:
    """Direct-DB step override (used only to snapshot DEPOSIT_PAID, which the
    real payment flow auto-advances straight through to PRE_DEPARTURE)."""
    async with session_scope() as session:
        repo = CaseRepository(session)

        def _mutate(current):
            return current.model_copy(update={"current_step": step})

        await repo.save_with_retry(case_id, _mutate)


async def _ops_transition(client: httpx.AsyncClient, case_id: str, to_step: str, reason: str) -> None:
    resp = await client.post(
        f"/api/cases/{case_id}/transition",
        json={"to_step": to_step, "reason": reason},
    )
    resp.raise_for_status()


async def _set_travel_date(client: httpx.AsyncClient, case_id: str, travel_date: date) -> None:
    resp = await client.put(
        f"/internal/cases/{case_id}/travel-date",
        headers=INTERNAL_HEADERS,
        json={"travel_date": travel_date.isoformat()},
    )
    resp.raise_for_status()


async def _mark_checklist_item(client: httpx.AsyncClient, case_id: str, item_key: str) -> None:
    resp = await client.patch(
        f"/internal/cases/{case_id}/checklist/{item_key}",
        headers=INTERNAL_HEADERS,
        json={"status": "done", "note": "confirmed by ops"},
    )
    if resp.status_code == 404:
        return  # item key not present for this package's checklist -- skip
    resp.raise_for_status()


async def _generate_trip_brief(client: httpx.AsyncClient, case_id: str) -> None:
    resp = await client.post(
        f"/internal/cases/{case_id}/trip-brief",
        headers=INTERNAL_HEADERS,
        json={
            "summary": "Your safari is fully confirmed -- here is everything for departure day.",
            "sections": [
                {"heading": "Flights", "body": "Depart JFK 21:40, arrive JRO via AMS the next afternoon."},
                {"heading": "Packing", "body": "Neutral colors, wide-brim hat, binoculars, malaria prophylaxis."},
            ],
        },
    )
    resp.raise_for_status()


async def _log_sighting(client: httpx.AsyncClient, case_id: str, note: str, lat: float, lng: float) -> None:
    resp = await client.post(
        f"/internal/cases/{case_id}/sightings",
        headers=INTERNAL_HEADERS,
        json={"note": note, "lat": lat, "lng": lng, "accuracy_m": 15.0},
    )
    resp.raise_for_status()


async def _regenerate_memoir(client: httpx.AsyncClient, case_id: str) -> None:
    resp = await client.post(
        f"/internal/cases/{case_id}/memoir/regenerate",
        headers=INTERNAL_HEADERS,
    )
    resp.raise_for_status()


async def _create_escalation(client: httpx.AsyncClient, case_id: str, reason: str, context: str) -> None:
    """Raise an out-of-policy escalation held by the AI, visible in the ops-portal
    Escalations queue -- otherwise that view only ever shows an empty state."""
    resp = await client.post(
        f"/internal/cases/{case_id}/escalations",
        headers=INTERNAL_HEADERS,
        json={"reason": reason, "context": context},
    )
    resp.raise_for_status()


async def _seed_one(client: httpx.AsyncClient, lead: dict) -> None:
    target = lead["step"]
    _log(f"creating case for {lead['name']} -> target state {target.value}")
    case_id = await _create_case(client, lead)

    if target == SafariJourneyStep.INQUIRY_RECEIVED:
        _log(f"  {case_id[:8]} left at INQUIRY_RECEIVED")
        return

    await _capture_lead(client, case_id, lead)  # -> QUALIFYING
    if target == SafariJourneyStep.QUALIFYING:
        # Raise one open escalation on this case so the ops-portal Escalations
        # queue has a real, actionable item instead of a permanent empty state.
        await _create_escalation(
            client,
            case_id,
            reason=(
                "Client requested a custom multi-country itinerary combining Uganda "
                "gorilla trekking with a Kenya extension that falls outside standard "
                "package pricing; needs a human specialist to quote."
            ),
            context=(
                "Client asked: can you combine the Bwindi gorilla trek with 3 extra "
                "days in the Masai Mara? Agent could not price this combination "
                "automatically."
            ),
        )
        _log(f"  {case_id[:8]} at QUALIFYING (1 open escalation raised)")
        return

    await _create_proposal(client, case_id, lead)  # -> PROPOSAL_SENT (real token+artifact)
    if target == SafariJourneyStep.PROPOSAL_SENT:
        _log(f"  {case_id[:8]} at PROPOSAL_SENT (real proposal token)")
        return

    await _accept_proposal(client, case_id)  # -> NEGOTIATING
    if target == SafariJourneyStep.NEGOTIATING:
        _log(f"  {case_id[:8]} at NEGOTIATING")
        return

    await _manual_payment(client, case_id, lead)  # -> DEPOSIT_PAID -> auto-advance -> PRE_DEPARTURE
    if target == SafariJourneyStep.DEPOSIT_PAID:
        await _force_step(case_id, SafariJourneyStep.DEPOSIT_PAID)
        _log(f"  {case_id[:8]} snapshotted at DEPOSIT_PAID (payment real, step pinned back)")
        return

    # PRE_DEPARTURE (already there via auto-advance) and beyond. The
    # internal (agent-actor) travel-date endpoint rejects past dates -- only
    # a staff/"ops" actor may backfill history -- so this always books a
    # near-future date here; IN_TRIP/POST_TRIP are reached via the staff
    # transition override below, which bypasses the date gate entirely via
    # the "ops:" actor prefix, so a past date is not required for those.
    travel_date = date.today() + timedelta(days=21)
    await _set_travel_date(client, case_id, travel_date)
    await _generate_trip_brief(client, case_id)
    # Mark a couple of realistic checklist items done (best-effort; skip missing keys).
    for key in ("visa", "vaccinations", "travel_insurance", "flight_details"):
        await _mark_checklist_item(client, case_id, key)
    if target == SafariJourneyStep.PRE_DEPARTURE:
        _log(f"  {case_id[:8]} at PRE_DEPARTURE (checklist seeded, trip brief generated)")
        return

    await _ops_transition(client, case_id, "IN_TRIP", "ops override for demo seeding")
    # Log sightings while still IN_TRIP -- required by `_require_in_trip` --
    # for both the IN_TRIP snapshot case AND the POST_TRIP case (which
    # passes through IN_TRIP on its way there), so the POST_TRIP memoir view
    # has real sighting/moment data instead of an empty "0 sightings" state.
    await _log_sighting(
        client, case_id,
        "African Lion: pride of 6 lions resting near Talek River, 2 cubs",
        -1.4061, 35.0117,
    )
    await _log_sighting(
        client, case_id,
        "Wildebeest migration: massive herd crossing the Mara River",
        -1.5, 35.15,
    )
    if target == SafariJourneyStep.IN_TRIP:
        _log(f"  {case_id[:8]} at IN_TRIP (2 sightings logged)")
        return

    await _ops_transition(client, case_id, "POST_TRIP", "ops override for demo seeding")
    await _regenerate_memoir(client, case_id)
    _log(f"  {case_id[:8]} at POST_TRIP (2 sightings + memoir generated)")


async def main() -> None:
    async with httpx.AsyncClient(base_url=BASE_URL, timeout=30.0) as client:
        health = await client.get("/healthz")
        health.raise_for_status()
        await _delete_existing(client)
        for lead in SEED_LEADS:
            await _seed_one(client, lead)

    async with httpx.AsyncClient(base_url=BASE_URL, timeout=30.0) as client:
        resp = await client.get("/api/cases")
        resp.raise_for_status()
        cases = resp.json()["cases"]
        _log(f"done -- {len(cases)} total case(s) for company {COMPANY_ID}")
        for c in cases:
            if c["client"]["email"] in SEED_EMAILS:
                _log(f"  {c['id'][:8]}  {c['current_step']:<18} {c['client']['name']}")


if __name__ == "__main__":
    asyncio.run(main())
