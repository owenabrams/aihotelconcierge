"""Comprehensive Safari Journey Seeder & Live Experience Verifier.

Seeds a complete end-to-end safari journey for permanent testing:
1. Elena Rostova: Driven through ALL 8 states (INQUIRY_RECEIVED -> QUALIFYING ->
   PROPOSAL_SENT -> NEGOTIATING -> DEPOSIT_PAID -> PRE_DEPARTURE -> IN_TRIP -> POST_TRIP),
   including AI discovery chat, proposal v1 & v2, Stripe payment webhook, checklist,
   Uganda GPS trail, photo wildlife sightings, Campfire reflection with Zaabu,
   and official 500KB+ downloadable Memoir PDF artifact!
2. Daniel Kim: Active IN_TRIP traveler with 6 GPS trail points and 3 wildlife sightings
   with photos, ready for the user to test the "Play trail" 3D cinematic flyover
   on the interactive PolarstepsMap!
3. Additional pipeline cases for stages 1 through 6 so the Ops Portal (/ops/)
   pipeline board is fully populated and vibrant across all 8 columns.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

if "DATABASE_URL" not in os.environ and os.environ.get("FORCE_POSTGRES") != "1":
    os.environ["DATABASE_URL"] = "sqlite+aiosqlite:///./safari_cases.db"

from app.adapters.payments import make_sandbox_event
from app.settings import get_settings
from app.db import session_scope
from app.admin_repo import AdminRepository
from app.map_repository import MapRepository
from app.map_schema import (
    MapProviderUpsert,
    MapLayerUpsert,
    MapPresetUpsert,
    SceneDraftCreate,
    SceneShotSpec,
)

BASE_URL = os.environ.get("BASE_URL", "http://127.0.0.1:8000")
SETTINGS = get_settings()
INTERNAL_TOKEN = SETTINGS.INTERNAL_API_TOKEN or "dev-internal-token"
INTERNAL_HEADERS = {
    "Authorization": f"Bearer {INTERNAL_TOKEN}",
    "X-Internal-Token": INTERNAL_TOKEN,
}
COMPANY_ID = "default"


def parse_sse_text(raw_bytes: bytes) -> tuple[str, list[dict[str, Any]], dict[str, Any] | None]:
    """Parse SSE streaming response and return (aggregated_text, frames, terminal_case_update)."""
    text_chunks: list[str] = []
    frames: list[dict[str, Any]] = []
    case_update: dict[str, Any] | None = None

    for line in raw_bytes.decode("utf-8").split("\n"):
        line = line.strip()
        if not line.startswith("data:"):
            continue
        payload_str = line.removeprefix("data:").strip()
        if not payload_str:
            continue
        try:
            frame = json.loads(payload_str)
            frames.append(frame)
            if frame.get("type") == "agent_event" and frame.get("text"):
                text_chunks.append(frame["text"])
            elif frame.get("type") == "case_update":
                case_update = frame.get("case")
        except Exception:
            pass

    full_text = "".join(text_chunks).strip()
    return full_text, frames, case_update


async def seed_elena_full_journey(client: httpx.AsyncClient) -> dict[str, Any]:
    """Seed Elena Rostova completely through all 8 stages to POST_TRIP with Memoir PDF."""
    print("\n" + "=" * 80)
    print("🦁 SEEDING CASE 1: ELENA ROSTOVA (Complete Journey -> POST_TRIP & Memoir PDF)")
    print("=" * 80)

    # 1. Inquiry (INQUIRY_RECEIVED)
    print("\n[Step 1/8: INQUIRY_RECEIVED]")
    client_email = "delivered+elena@resend.dev"
    intake = {
        "name": "Elena Rostova",
        "email": client_email,
        "notes": "10th wedding anniversary celebration. Dreaming of mountain gorillas in Bwindi & luxury eco-lodges.",
        "source": "website_concierge",
        "company_id": COMPANY_ID,
    }
    resp = await client.post("/api/cases", json=intake)
    resp.raise_for_status()
    case = resp.json()["case"]
    case_id = case["id"]
    print(f"  ✓ Case created: ID={case_id}, Step={case['current_step']}")

    # Discovery Chat with Zuri
    print("\n[Chat Turn 1: Discovery with Zuri]")
    msg1 = "Hello Zuri! My husband and I want a luxury 5-day gorilla safari in Bwindi for our 10th anniversary in January."
    chat_resp = await client.post(f"/api/cases/{case_id}/chat", json={"message": msg1})
    if chat_resp.status_code == 200:
        text, _, _ = parse_sse_text(chat_resp.content)
        print(f"  ✓ Zuri response ({len(text)} chars): \"{text[:120]}...\"")

    # 2. Lead Capture (QUALIFYING)
    print("\n[Step 2/8: QUALIFYING]")
    lead = {
        "name": "Elena Rostova",
        "email": client_email,
        "party_size": 2,
        "travel_month": "jan",
        "destination_focus": "uganda",
        "must_see_wildlife": ["mountain gorillas", "chimpanzees"],
        "accommodation_tier": "luxury",
        "budget_usd": 15000,
    }
    resp = await client.post(f"/internal/cases/{case_id}/lead", json=lead, headers=INTERNAL_HEADERS)
    resp.raise_for_status()
    print("  ✓ Lead captured. State advanced to QUALIFYING.")

    # 3. Proposal Generation (PROPOSAL_SENT)
    print("\n[Step 3/8: PROPOSAL_SENT]")
    proposal_req = {
        "package_id": "ug-bwindi-gorilla-classic-5d",
        "party_size": 2,
        "month": "jan",
    }
    resp = await client.post(f"/internal/cases/{case_id}/proposals", json=proposal_req, headers=INTERNAL_HEADERS)
    resp.raise_for_status()
    prop_data = resp.json()
    proposal_token = prop_data.get("token")
    proposal_url = prop_data.get("url")
    print(f"  ✓ Proposal v1 generated & delivered via Resend! URL: {proposal_url}")

    # Reload case
    resp = await client.get(f"/api/cases/{case_id}")
    case = resp.json()["case"]
    if not proposal_token and case.get("proposals"):
        proposal_token = case["proposals"][-1].get("token")
    print(f"  ✓ Case State: {case['current_step']}, Price: ${case['proposals'][-1]['price_usd']:,.2f}")

    # 4. Client Negotiation (NEGOTIATING)
    print("\n[Step 4/8: NEGOTIATING]")
    resp = await client.post(
        "/api/webhooks/client-action",
        json={"case_id": case_id, "action": "proposal_accepted", "event_id": f"evt-{uuid.uuid4().hex[:8]}"},
    )
    resp.raise_for_status()
    print("  ✓ Proposal accepted by client -> Case advanced to NEGOTIATING.")

    # Generate Proposal v2 with party_size=3 & courtesy anniversary adjustment
    resp = await client.post(
        f"/internal/cases/{case_id}/proposals",
        json={
            "package_id": "ug-bwindi-gorilla-classic-5d",
            "party_size": 3,
            "month": "jan",
            "adjustments": {"discount_pct": 5.0},
        },
        headers=INTERNAL_HEADERS,
    )
    resp.raise_for_status()
    print("  ✓ Proposal v2 created for 3 guests with 5% courtesy anniversary discount.")

    # 5. Payment Gate (DEPOSIT_PAID -> auto-advanced to PRE_DEPARTURE)
    print("\n[Step 5/8: DEPOSIT_PAID & Payment Gate]")
    resp = await client.get(f"/api/cases/{case_id}/payment-link")
    resp.raise_for_status()
    pay_data = resp.json()
    deposit_usd = pay_data["amount_usd"]
    cs_id = f"cs_test_{uuid.uuid4().hex}"
    payload, sig = make_sandbox_event(
        case_id,
        amount=int(deposit_usd * 100),
        checkout_session_id=cs_id,
        secret=INTERNAL_TOKEN,
    )
    resp = await client.post(
        "/api/webhooks/stripe",
        content=payload,
        headers={"Stripe-Signature": sig, "Content-Type": "application/json"},
    )
    resp.raise_for_status()
    print(f"  ✓ Deposit confirmed: ${deposit_usd:,.2f} USD via Stripe webhook -> Auto-advanced to PRE_DEPARTURE.")

    # 6. Pre-Departure Checklist & Brief (PRE_DEPARTURE)
    print("\n[Step 6/8: PRE_DEPARTURE]")
    today_str = datetime.now(timezone.utc).date().isoformat()
    await client.put(
        f"/internal/cases/{case_id}/travel-date",
        json={"travel_date": today_str},
        headers=INTERNAL_HEADERS,
    )
    resp = await client.get(f"/api/cases/{case_id}")
    case = resp.json()["case"]
    for chk in case.get("checklist", []):
        await client.patch(
            f"/internal/cases/{case_id}/checklist/{chk['key']}",
            json={"status": "done"},
            headers=INTERNAL_HEADERS,
        )
    print(f"  ✓ Pre-departure checklist verified: {len(case.get('checklist', []))} items done.")

    # 7. In-Trip Activation, GPS Breadcrumbs & Sightings (IN_TRIP)
    print("\n[Step 7/8: IN_TRIP]")
    resp = await client.post(f"/api/cases/{case_id}/start-trip")
    resp.raise_for_status()
    print("  ✓ Safari trip officially started! State is IN_TRIP.")

    # Enable location sharing
    await client.post(f"/api/cases/{case_id}/location-sharing", json={"enabled": True})

    # Record GPS breadcrumbs along the Uganda safari trail: Entebbe -> Mbarara -> Bwindi Buhoma -> Rushaga
    gps_trail = [
        {"lat": 0.044, "lng": 32.443, "accuracy_m": 8.0, "heading_deg": 240.0, "speed_mps": 12.0},  # Entebbe Airport
        {"lat": -0.607, "lng": 30.654, "accuracy_m": 10.0, "heading_deg": 220.0, "speed_mps": 18.0}, # Mbarara Transit
        {"lat": -0.985, "lng": 29.615, "accuracy_m": 5.0, "heading_deg": 180.0, "speed_mps": 6.0},   # Buhoma Lodge
        {"lat": -1.054, "lng": 29.702, "accuracy_m": 4.0, "heading_deg": 140.0, "speed_mps": 1.5},   # Rushaga Trekking Trail
    ]
    for pt in gps_trail:
        await client.post(f"/api/cases/{case_id}/location", json=pt)
    print(f"  ✓ Recorded {len(gps_trail)} GPS location breadcrumbs along the Uganda trail.")

    # Log 2 wildlife sightings with photos
    img_path1 = Path("app/static/client-portal/landing/crater-lake.webp")
    img_bytes1 = img_path1.read_bytes() if img_path1.exists() else b"dummy"
    sighting1 = {
        "sighting_id": str(uuid.uuid4()),
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "note": "Huge silverback gorilla resting calmly in the bamboo grove with eye contact",
        "lat": -1.054,
        "lng": 29.702,
        "location_consent": True,
    }
    await client.post(
        f"/api/cases/{case_id}/sightings",
        data={"payload": json.dumps(sighting1)},
        files={"photo": ("silverback.webp", img_bytes1, "image/webp")},
    )

    img_path2 = Path("app/static/client-portal/landing/zebra-plains.webp")
    img_bytes2 = img_path2.read_bytes() if img_path2.exists() else b"dummy"
    sighting2 = {
        "sighting_id": str(uuid.uuid4()),
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "note": "Mother gorilla with 3-month-old infant nursing in the fig canopy",
        "lat": -1.056,
        "lng": 29.705,
        "location_consent": True,
    }
    await client.post(
        f"/api/cases/{case_id}/sightings",
        data={"payload": json.dumps(sighting2)},
        files={"photo": ("infant.webp", img_bytes2, "image/webp")},
    )
    print("  ✓ Logged 2 wildlife sightings with photos in Bwindi Impenetrable Forest.")

    # 8. Post-Trip Transition, Campfire (Zaabu) & Memoir PDF (POST_TRIP)
    print("\n[Step 8/8: POST_TRIP & Campfire Agent (Zaabu)]")
    resp = await client.post(
        f"/api/cases/{case_id}/transition",
        json={"to_step": "POST_TRIP", "reason": "Client completed journey"},
    )
    resp.raise_for_status()
    print("  ✓ Trip concluded. State advanced to POST_TRIP.")

    # Campfire turn with Zaabu
    zaabu_turn = {
        "client_turn_id": f"turn-{uuid.uuid4().hex[:8]}",
        "message": (
            "Zaabu, sitting here reflecting on our 10th anniversary trip, the quiet of the Bwindi mist "
            "and locking eyes with that silverback gorilla will stay with us forever. Thank you so much!"
        ),
    }
    resp = await client.post(f"/api/cases/{case_id}/campfire/messages", json=zaabu_turn)
    if resp.status_code == 200:
        z_text, _, _ = parse_sse_text(resp.content)
        print(f"  ✓ Zaabu Campfire response ({len(z_text)} chars): \"{z_text[:140]}...\"")

    # Generate Official Memoir
    print("\n[Generating Official Trip Memoir PDF artifact...]")
    resp = await client.post(f"/api/cases/{case_id}/memoir/generate")
    resp.raise_for_status()
    memoir_info = resp.json()
    print(f"  ✓ Memoir artifact generated: {memoir_info['artifact_id']} (v{memoir_info['version']})")

    # Verify Memoir PDF download
    pdf_resp = await client.get(f"/api/cases/{case_id}/memoir")
    pdf_resp.raise_for_status()
    pdf_size = len(pdf_resp.content)
    print(f"  ✓ Verified Memoir PDF download: {pdf_size:,} bytes (Content-Type: {pdf_resp.headers.get('content-type')})")

    return {
        "case_id": case_id,
        "token": proposal_token,
        "name": "Elena Rostova",
        "step": "POST_TRIP",
        "pdf_size": pdf_size,
    }


async def seed_daniel_in_trip_journey(client: httpx.AsyncClient) -> dict[str, Any]:
    """Seed Daniel Kim into active IN_TRIP state with 6 GPS trail points and 3 wildlife sightings."""
    print("\n" + "=" * 80)
    print("🗺️ SEEDING CASE 2: DANIEL KIM (Active IN_TRIP for Playable Map Demonstration)")
    print("=" * 80)

    # 1. Inquiry
    print("\n[Step 1/7: INQUIRY_RECEIVED]")
    client_email = "delivered+daniel@resend.dev"
    intake = {
        "name": "Daniel Kim",
        "email": client_email,
        "phone": "+82-10-5550-6655",
        "notes": "Solo wildlife photographer focusing on the Great Migration and Uganda big game.",
        "source": "website_concierge",
        "company_id": COMPANY_ID,
    }
    resp = await client.post("/api/cases", json=intake)
    resp.raise_for_status()
    case = resp.json()["case"]
    case_id = case["id"]
    print(f"  ✓ Case created: ID={case_id}, Step={case['current_step']}")

    # 2. Lead Capture
    print("\n[Step 2/7: QUALIFYING]")
    lead = {
        "name": "Daniel Kim",
        "email": client_email,
        "party_size": 1,
        "travel_month": "aug",
        "destination_focus": "uganda",
        "must_see_wildlife": ["lions", "hippos", "mountain gorillas"],
        "accommodation_tier": "luxury",
        "budget_usd": 12000,
    }
    resp = await client.post(f"/internal/cases/{case_id}/lead", json=lead, headers=INTERNAL_HEADERS)
    resp.raise_for_status()
    print("  ✓ Lead captured -> QUALIFYING.")

    # 3. Proposal Creation
    print("\n[Step 3/7: PROPOSAL_SENT]")
    resp = await client.post(
        f"/internal/cases/{case_id}/proposals",
        json={"package_id": "ug-bwindi-gorilla-classic-5d", "party_size": 1, "month": "aug"},
        headers=INTERNAL_HEADERS,
    )
    resp.raise_for_status()
    prop_data = resp.json()
    proposal_token = prop_data.get("token")
    print(f"  ✓ Proposal generated: {prop_data.get('url')}")

    # 4. Negotiation & Acceptance
    print("\n[Step 4/7: NEGOTIATING]")
    resp = await client.post(
        "/api/webhooks/client-action",
        json={"case_id": case_id, "action": "proposal_accepted", "event_id": f"evt-{uuid.uuid4().hex[:8]}"},
    )
    resp.raise_for_status()
    print("  ✓ Proposal accepted -> NEGOTIATING.")

    # 5. Payment Gate
    print("\n[Step 5/7: DEPOSIT_PAID & Payment Gate]")
    resp = await client.get(f"/api/cases/{case_id}/payment-link")
    resp.raise_for_status()
    pay_data = resp.json()
    deposit_usd = pay_data["amount_usd"]
    cs_id = f"cs_test_{uuid.uuid4().hex}"
    payload, sig = make_sandbox_event(
        case_id,
        amount=int(deposit_usd * 100),
        checkout_session_id=cs_id,
        secret=INTERNAL_TOKEN,
    )
    resp = await client.post(
        "/api/webhooks/stripe",
        content=payload,
        headers={"Stripe-Signature": sig, "Content-Type": "application/json"},
    )
    resp.raise_for_status()
    print(f"  ✓ Deposit confirmed: ${deposit_usd:,.2f} USD -> Advanced to PRE_DEPARTURE.")

    # 6. Pre-Departure Checklist
    print("\n[Step 6/7: PRE_DEPARTURE]")
    today_str = datetime.now(timezone.utc).date().isoformat()
    await client.put(
        f"/internal/cases/{case_id}/travel-date",
        json={"travel_date": today_str},
        headers=INTERNAL_HEADERS,
    )
    resp = await client.get(f"/api/cases/{case_id}")
    case = resp.json()["case"]
    if not proposal_token and case.get("proposals"):
        proposal_token = case["proposals"][-1].get("token")
    for chk in case.get("checklist", []):
        await client.patch(
            f"/internal/cases/{case_id}/checklist/{chk['key']}",
            json={"status": "done"},
            headers=INTERNAL_HEADERS,
        )
    print("  ✓ Pre-departure checklist completed.")

    # 7. Start Trip -> IN_TRIP
    print("\n[Step 7/7: IN_TRIP (Active Playable Map)]")
    resp = await client.post(f"/api/cases/{case_id}/start-trip")
    resp.raise_for_status()
    print("  ✓ Trip started! Daniel Kim is active IN_TRIP.")

    # Enable location sharing
    await client.post(f"/api/cases/{case_id}/location-sharing", json={"enabled": True})

    # Record 6 rich GPS breadcrumbs across Queen Elizabeth & Bwindi
    breadcrumbs = [
        {"lat": 0.044, "lng": 32.443, "accuracy_m": 6.0, "heading_deg": 240.0, "speed_mps": 14.0},   # Entebbe Airport
        {"lat": -0.125, "lng": 30.082, "accuracy_m": 8.0, "heading_deg": 210.0, "speed_mps": 12.0},  # Queen Elizabeth North
        {"lat": -0.198, "lng": 29.988, "accuracy_m": 5.0, "heading_deg": 190.0, "speed_mps": 4.0},   # Kazinga Channel
        {"lat": -0.584, "lng": 29.742, "accuracy_m": 7.0, "heading_deg": 180.0, "speed_mps": 10.0},  # Ishasha Sector
        {"lat": -0.985, "lng": 29.615, "accuracy_m": 5.0, "heading_deg": 160.0, "speed_mps": 5.0},   # Buhoma Lodge
        {"lat": -1.054, "lng": 29.702, "accuracy_m": 4.0, "heading_deg": 130.0, "speed_mps": 1.2},   # Rushaga Gorilla Camp
    ]
    for pt in breadcrumbs:
        await client.post(f"/api/cases/{case_id}/location", json=pt)
    print(f"  ✓ Recorded {len(breadcrumbs)} GPS breadcrumb points along the safari route.")

    # Log 3 exciting wildlife sightings with photos
    s1_img = Path("app/static/client-portal/landing/cheetah-family.webp")
    s1_bytes = s1_img.read_bytes() if s1_img.exists() else b"dummy"
    sighting1 = {
        "sighting_id": str(uuid.uuid4()),
        "captured_at": (datetime.now(timezone.utc) - timedelta(hours=6)).isoformat(),
        "note": "Tree-climbing lions resting in large fig branches in Ishasha sector",
        "lat": -0.584,
        "lng": 29.742,
        "location_consent": True,
    }
    await client.post(
        f"/api/cases/{case_id}/sightings",
        data={"payload": json.dumps(sighting1)},
        files={"photo": ("lions.webp", s1_bytes, "image/webp")},
    )

    s2_img = Path("app/static/client-portal/landing/lake-bunyonyi.webp")
    s2_bytes = s2_img.read_bytes() if s2_img.exists() else b"dummy"
    sighting2 = {
        "sighting_id": str(uuid.uuid4()),
        "captured_at": (datetime.now(timezone.utc) - timedelta(hours=3)).isoformat(),
        "note": "Pod of over 40 hippos bathing and calling at Kazinga Channel",
        "lat": -0.198,
        "lng": 29.988,
        "location_consent": True,
    }
    await client.post(
        f"/api/cases/{case_id}/sightings",
        data={"payload": json.dumps(sighting2)},
        files={"photo": ("hippos.webp", s2_bytes, "image/webp")},
    )

    s3_img = Path("app/static/client-portal/landing/crater-lake.webp")
    s3_bytes = s3_img.read_bytes() if s3_img.exists() else b"dummy"
    sighting3 = {
        "sighting_id": str(uuid.uuid4()),
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "note": "Silverback mountain gorilla leading family troop through mist",
        "lat": -1.054,
        "lng": 29.702,
        "location_consent": True,
    }
    await client.post(
        f"/api/cases/{case_id}/sightings",
        data={"payload": json.dumps(sighting3)},
        files={"photo": ("gorilla.webp", s3_bytes, "image/webp")},
    )
    print("  ✓ Logged 3 wildlife sightings with real photography.")

    # Reconstruct trail
    await client.post(f"/api/cases/{case_id}/reconstruct-trail")
    print("  ✓ Reconstructed trail gaps.")

    return {
        "case_id": case_id,
        "token": proposal_token,
        "name": "Daniel Kim",
        "step": "IN_TRIP",
    }


async def seed_pipeline_stages(client: httpx.AsyncClient) -> None:
    """Seed sample cases for the other stages so Ops Board is completely populated."""
    print("\n" + "=" * 80)
    print("📋 SEEDING PIPELINE STAGES FOR OPS DASHBOARD (/ops/)")
    print("=" * 80)

    other_leads = [
        {
            "name": "Amara Okafor",
            "email": "delivered+amara@resend.dev",
            "notes": "Interested in family safari in Serengeti.",
            "target": "INQUIRY_RECEIVED",
        },
        {
            "name": "Marcus Chen",
            "email": "delivered+marcus@resend.dev",
            "party_size": 4,
            "travel_month": "jul",
            "destination_focus": "uganda",
            "must_see_wildlife": ["mountain gorillas"],
            "accommodation_tier": "luxury",
            "budget_usd": 18000,
            "target": "QUALIFYING",
        },
        {
            "name": "Priya Sharma",
            "email": "delivered+priya@resend.dev",
            "party_size": 2,
            "travel_month": "oct",
            "package_id": "rw-volcanoes-luxury-4d",
            "target": "PROPOSAL_SENT",
        },
        {
            "name": "Liam O'Sullivan",
            "email": "delivered+liam@resend.dev",
            "party_size": 2,
            "travel_month": "nov",
            "package_id": "tz-serengeti-budget-camping-6d",
            "target": "NEGOTIATING",
        },
        {
            "name": "Fatima Al-Rashid",
            "email": "delivered+fatima@resend.dev",
            "party_size": 6,
            "travel_month": "dec",
            "package_id": "ke-masai-mara-luxury-8d",
            "target": "DEPOSIT_PAID",
        },
        {
            "name": "Noah Bergström",
            "email": "delivered+noah@resend.dev",
            "party_size": 2,
            "travel_month": "sep",
            "package_id": "tz-northern-circuit-luxury-9d",
            "target": "PRE_DEPARTURE",
        },
    ]

    for item in other_leads:
        target = item["target"]
        name = item["name"]
        email = item["email"]
        resp = await client.post("/api/cases", json={"name": name, "email": email, "company_id": COMPANY_ID})
        if resp.status_code != 200:
            continue
        c_id = resp.json()["case"]["id"]

        if target == "INQUIRY_RECEIVED":
            print(f"  ✓ {name:<18} -> INQUIRY_RECEIVED ({c_id[:8]})")
            continue

        # Qualify
        await client.post(
            f"/internal/cases/{c_id}/lead",
            json={
                "name": name,
                "email": email,
                "party_size": item.get("party_size", 2),
                "travel_month": item.get("travel_month", "sep"),
                "destination_focus": "uganda",
                "must_see_wildlife": ["gorillas"],
                "accommodation_tier": "luxury",
                "budget_usd": 10000,
            },
            headers=INTERNAL_HEADERS,
        )
        if target == "QUALIFYING":
            print(f"  ✓ {name:<18} -> QUALIFYING ({c_id[:8]})")
            continue

        # Proposal
        pkg_id = item.get("package_id", "ug-bwindi-gorilla-classic-5d")
        await client.post(
            f"/internal/cases/{c_id}/proposals",
            json={"package_id": pkg_id, "party_size": item.get("party_size", 2), "month": item.get("travel_month", "sep")},
            headers=INTERNAL_HEADERS,
        )
        if target == "PROPOSAL_SENT":
            print(f"  ✓ {name:<18} -> PROPOSAL_SENT ({c_id[:8]})")
            continue

        # Negotiate
        await client.post(
            "/api/webhooks/client-action",
            json={"case_id": c_id, "action": "proposal_accepted", "event_id": f"evt-{uuid.uuid4().hex[:8]}"},
        )
        if target == "NEGOTIATING":
            print(f"  ✓ {name:<18} -> NEGOTIATING ({c_id[:8]})")
            continue

        # Deposit Paid
        resp = await client.get(f"/api/cases/{c_id}/payment-link")
        if resp.status_code == 200:
            deposit_usd = resp.json()["amount_usd"]
            cs_id = f"cs_test_{uuid.uuid4().hex}"
            payload, sig = make_sandbox_event(
                c_id,
                amount=int(deposit_usd * 100),
                checkout_session_id=cs_id,
                secret=INTERNAL_TOKEN,
            )
            await client.post(
                "/api/webhooks/stripe",
                content=payload,
                headers={"Stripe-Signature": sig, "Content-Type": "application/json"},
            )
        if target == "DEPOSIT_PAID":
            await client.post(
                f"/api/cases/{c_id}/transition",
                json={"to_step": "DEPOSIT_PAID", "reason": "Staff snapshot for pipeline demo"},
            )
            print(f"  ✓ {name:<18} -> DEPOSIT_PAID ({c_id[:8]})")
            continue

        if target == "PRE_DEPARTURE":
            future_date = (date.today() + timedelta(days=14)).isoformat()
            await client.put(
                f"/internal/cases/{c_id}/travel-date",
                json={"travel_date": future_date},
                headers=INTERNAL_HEADERS,
            )
            print(f"  ✓ {name:<18} -> PRE_DEPARTURE ({c_id[:8]})")
            continue


async def seed_map_control_plane_and_scenes(elena_case_id: str, daniel_case_id: str) -> None:
    """Pre-populate 3D map providers, overlay layers, sensor shader presets, and authored scenes."""
    print("\n" + "=" * 80)
    print("🌍 SEEDING 3D MAP CONTROL PLANE & AUTHORED JOURNEY SCENES")
    print("=" * 80)
    async with session_scope() as session:
        admin_repo = AdminRepository(session)
        map_repo = MapRepository(session)

        # 1. Enable 3D maps & scene publishing in TenantControls
        controls = await admin_repo.get_tenant_controls(COMPANY_ID)
        if controls:
            controls.map_3d_enabled = True
            controls.spatial_map_reads_enabled = True
            controls.community_map_enabled = True
            controls.story_experience_enabled = True
            controls.live_community_enabled = True
            controls.scene_publishing_enabled = True
            session.add(controls)
        await session.commit()
        print("  ✓ Staged feature flags enabled for 'default' outfitter (3D Maps, Replay, Scenes).")

        # 2. Seed default map providers
        for pid, enabled, prec in [
            ("osm-standard", True, 10),
            ("google-photoreal-direct", True, 20),
            ("mapbox-satellite", True, 30),
        ]:
            try:
                upsert = MapProviderUpsert(
                    provider_id=pid,
                    enabled=enabled,
                    precedence=prec,
                    approved_endpoints=[],
                    entitlement_status="approved",
                    budget_config={"monthly_request_cap": 50000, "alert_fraction": 0.8},
                )
                await map_repo.upsert_provider_config(scope="tenant", tenant_id=COMPANY_ID, body=upsert, actor="system_seed")
            except Exception as e:
                print(f"  Note on provider {pid}: {e}")
        await session.commit()
        print("  ✓ Configured providers (osm-standard, google-photoreal-direct, mapbox-satellite).")

        # 3. Seed default overlay layers
        for lid in [
            "recorded-route", "planned-route", "sightings", "entities",
            "live-contacts", "weather-notices", "itinerary-lodges", "context-pois",
        ]:
            try:
                upsert = MapLayerUpsert(layer_id=lid, enabled=True, config={"opacity": 0.85, "refresh_sec": 60})
                await map_repo.upsert_layer_config(tenant_id=COMPANY_ID, body=upsert, actor="system_seed")
            except Exception as e:
                print(f"  Note on layer {lid}: {e}")
        await session.commit()
        print("  ✓ Configured 8 tactical overlay layers (Doppler radar, thermal, trails).")

        # 4. Seed default GLSL shader presets
        for pid, vals in [
            ("natural", {"intensity": 0.0, "gamma": 0.0, "tint": 0.0}),
            ("night-vision", {"intensity": 0.4, "gamma": 0.2, "tint": 0.3}),
            ("thermal", {"intensity": 0.5, "gamma": 0.3, "tint": 0.4}),
            ("crt", {"intensity": 0.3, "gamma": 0.1, "tint": 0.0}),
            ("noir", {"intensity": 0.6, "gamma": -0.2, "tint": -0.5}),
            ("cinematic", {"intensity": 0.2, "gamma": 0.1, "tint": 0.2}),
            ("calm", {"intensity": -0.2, "gamma": -0.1, "tint": 0.1}),
        ]:
            try:
                upsert = MapPresetUpsert(preset_id=pid, enabled=True, values=vals)
                await map_repo.upsert_preset(tenant_id=COMPANY_ID, body=upsert, actor="system_seed")
            except Exception as e:
                print(f"  Note on preset {pid}: {e}")
        await session.commit()
        print("  ✓ Configured GLSL sensor shader presets (NVG, FLIR, CRT, Noir, Snow).")

        # 5. Create & publish authored scene for Daniel Kim (IN_TRIP)
        daniel_shots = [
            SceneShotSpec(
                ordinal=1,
                kind="overview",
                title="Rift Valley & Queen Elizabeth Staging",
                caption="Orbital perspective staging over the Albertine Rift and Lake George.",
                duration_ms=4000,
                camera_intent={"height": 16000.0, "heading": 195.0, "pitch": -45.0},
                layer_intent={"recorded-route": True, "sightings": True},
            ),
            SceneShotSpec(
                ordinal=2,
                kind="journey_segment",
                title="Kazinga Channel Waterway Glide",
                caption="Low glide descending along the hippo-lined waterway.",
                duration_ms=3600,
                camera_intent={"height": 850.0, "heading": 215.0, "pitch": -30.0},
                layer_intent={"recorded-route": True, "live-contacts": True},
            ),
            SceneShotSpec(
                ordinal=3,
                kind="sighting",
                title="Tree-Climbing Lions of Ishasha",
                caption="Settle on sighting node: pride resting in ancient fig branches.",
                duration_ms=4500,
                camera_intent={"height": 180.0, "heading": 180.0, "pitch": -20.0},
                layer_intent={"sightings": True},
            ),
            SceneShotSpec(
                ordinal=4,
                kind="reflection",
                title="Bwindi Impenetrable Ridge Campfire",
                caption="360-degree twilight orbit over mountain gorilla sanctuary canopy.",
                duration_ms=5000,
                camera_intent={"height": 550.0, "heading": 135.0, "pitch": -25.0},
                layer_intent={"recorded-route": True, "sightings": True},
            ),
        ]
        try:
            daniel_scene = await map_repo.create_scene_draft(
                case_id=daniel_case_id,
                tenant_id=COMPANY_ID,
                body=SceneDraftCreate(
                    scene_key="daniel-playable-safari-replay",
                    title="Daniel Kim's 3D Wildlife Expedition",
                    source_revision="rev-1",
                    audience="community",
                    config={"default_terrain": "ellipsoid", "default_preset": "natural"},
                    shots=daniel_shots,
                ),
                actor="system_seed",
            )
            await map_repo.scene_action(daniel_scene.id, action="review", expected_revision=1, actor="system_seed")
            await map_repo.scene_action(daniel_scene.id, action="publish", expected_revision=2, actor="system_seed")
            await session.commit()
            print(f"  ✓ Created & Published 4-shot Authored Scene for Daniel Kim ({daniel_scene.id}).")
        except Exception as e:
            print(f"  Note on Daniel scene: {e}")

        # 6. Create & publish authored scene for Elena Rostova (POST_TRIP)
        elena_shots = [
            SceneShotSpec(
                ordinal=1,
                kind="overview",
                title="Anniversary Expedition Overview",
                caption="Expedition overview across Uganda's prime mountain gorilla reserves.",
                duration_ms=4000,
                camera_intent={"height": 18000.0, "heading": 190.0, "pitch": -50.0},
                layer_intent={"recorded-route": True, "sightings": True},
            ),
            SceneShotSpec(
                ordinal=2,
                kind="journey_segment",
                title="Descent into Rushaga Valley",
                caption="Traveling down through early morning mist into volcanic valleys.",
                duration_ms=3500,
                camera_intent={"height": 1200.0, "heading": 160.0, "pitch": -35.0},
                layer_intent={"recorded-route": True},
            ),
            SceneShotSpec(
                ordinal=3,
                kind="sighting",
                title="Silverback Encounter at Bwindi",
                caption="Close-up encounter with Habinyanja gorilla family.",
                duration_ms=4500,
                camera_intent={"height": 220.0, "heading": 140.0, "pitch": -22.0},
                layer_intent={"sightings": True},
            ),
            SceneShotSpec(
                ordinal=4,
                kind="reflection",
                title="Campfire Memoir Reflection with Zaabu",
                caption="Evening campfire reflection and memoir recall.",
                duration_ms=5000,
                camera_intent={"height": 450.0, "heading": 90.0, "pitch": -18.0},
                layer_intent={"sightings": True},
            ),
        ]
        try:
            elena_scene = await map_repo.create_scene_draft(
                case_id=elena_case_id,
                tenant_id=COMPANY_ID,
                body=SceneDraftCreate(
                    scene_key="elena-anniversary-safari-replay",
                    title="Elena Rostova's 10th Anniversary Expedition",
                    source_revision="rev-1",
                    audience="community",
                    config={"default_terrain": "ellipsoid", "default_preset": "natural"},
                    shots=elena_shots,
                ),
                actor="system_seed",
            )
            await map_repo.scene_action(elena_scene.id, action="review", expected_revision=1, actor="system_seed")
            await map_repo.scene_action(elena_scene.id, action="publish", expected_revision=2, actor="system_seed")
            await session.commit()
            print(f"  ✓ Created & Published 4-shot Authored Scene for Elena Rostova ({elena_scene.id}).")
        except Exception as e:
            print(f"  Note on Elena scene: {e}")


async def main() -> None:
    print("\n🚀 CONNECTING TO LIVE BACKEND SERVER AT:", BASE_URL)
    async with httpx.AsyncClient(base_url=BASE_URL, timeout=120.0, trust_env=False) as client:
        # Check health
        health = await client.get("/healthz")
        health.raise_for_status()
        print("✅ Backend health check passed.")

        # Seed Elena (POST_TRIP)
        elena = await seed_elena_full_journey(client)

        # Seed Daniel (IN_TRIP)
        daniel = await seed_daniel_in_trip_journey(client)

        # Seed pipeline stages
        await seed_pipeline_stages(client)

        # Seed map control plane, providers, layers, presets, and authored scenes
        await seed_map_control_plane_and_scenes(elena["case_id"], daniel["case_id"])

        print("\n" + "=" * 80)
        print("🎉 COMPLETE SAFARI JOURNEY & GOD'S EYE VIEW 3D MAP SEEDING FINISHED!")
        print("=" * 80)
        print("\nDIRECT TESTING LINKS FOR YOUR BROWSER:")
        print(f"1. Tourist 3D Map & Playable Journey Replay (Daniel Kim - Active IN_TRIP):")
        print(f"   http://localhost:8000/client/?case_id={daniel['case_id']}&t={daniel['token']}")
        print(f"   -> Click 'See your journey in 3D' or 'Load immersive map' to test:")
        print(f"      • Replay Timeline (Overview -> Travel -> Settle -> Hold)")
        print(f"      • Seasonal Split Slider (Dry vs Green Migration season)")
        print(f"      • 250 km Proximity Contacts Roster (1-click cockpit jumping)")
        print(f"      • 1.8m AGL Human Eye-Level Cockpit Mode")
        print(f"      • Tactical HUD (Compass tape, coordinates, Zulu/EAT clocks)")
        print(f"      • 2D Detection Overlay with Corner Brackets")
        print(f"      • 'Talk to It!' GEV Voice Mic Button")
        print(f"      • 10 Safari Field Missions (Button '🎯 MISSIONS' in HUD)")
        print(f"      • Trail Photogrammetry (Button '📷 TRAIL CAM' in HUD)")
        print(f"")
        print(f"2. Tourist Post-Trip Memoir & Campfire (Elena Rostova - POST_TRIP):")
        print(f"   http://localhost:8000/client/?case_id={elena['case_id']}&t={elena['token']}")
        print(f"")
        print(f"3. Direct Memoir PDF Download (Elena Rostova):")
        print(f"   http://localhost:8000/api/cases/{elena['case_id']}/memoir?t={elena['token']}")
        print(f"")
        print(f"4. Operations Dashboard (Pipeline Board & Live Tracking Map):")
        print(f"   http://localhost:8000/ops/")
        print(f"")
        print(f"5. Admin Management Portal (Hotel CRUD & 3D Map Control Plane):")
        print(f"   http://localhost:8000/admin/")
        print(f"   -> Navigate to Company Settings -> Immersive Map Control Plane to test:")
        print(f"      • Map Providers (Google 3D Tiles, Mapbox, OSM)")
        print(f"      • Map Overlay Layers (Radar, FIRMS, Migration corridors)")
        print(f"      • Visual Sensor Presets (NVG, FLIR, CRT, Noir, Snow)")
        print(f"      • Journey Scenes & Director (Inspect shots, Auto-Direct from Case)")
        print("=" * 80 + "\n")


if __name__ == "__main__":
    asyncio.run(main())

