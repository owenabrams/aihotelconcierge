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
"""Safari Inbound Email Ingestion Service (Resend + Jev + Sage2).

Receives incoming safari inquiries (from direct client email, SafariBookings,
or website contact forms) delivered via Resend inbound webhook.

Workflow:
1. Determines if email is for a Safari Outfitter (e.g. Big Ten Safaris).
2. Classifies operational authority, intent, and safety with TypeSafe Jev.
3. Performs semantic travel extraction and catalogue package matching with Sage2 (~150ms).
4. Creates a durable SafariCase at INQUIRY_RECEIVED and transitions to QUALIFYING.
5. If auto_reply_safe: Synthesizes a proposal, advances to PROPOSAL_SENT, and
   dispatches an automated, branded proposal email from reservations@bigtensafaris.com
   via Resend!
6. If custom quote required (large group, private charter): Flags case for sales escalation.
"""

from __future__ import annotations

import email.utils
import logging
import re
import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.email import EmailSenderResolver, get_email_provider
from app.admin_models import CompanyORM
from app.db import CaseRepository
from app.jev_engine import compute_lead_priority_score
from app.live_safari import make_proposal_token
from app.resume_handler import SafariResumeHandler
from app.services.safari_sage_engine import get_safari_sage_engine
from app.settings import get_settings
from app.state_schema import (
    CaseEvent,
    ClientProfile,
    EscalationRecord,
    ProposalRecord,
    SafariCase,
    SafariJourneyStep,
    TripPreferences,
)
from app.tools.package_matcher import get_packages
from app.tools.proposal_generator import templates_env

logger = logging.getLogger(__name__)

SAFARI_KEYWORDS = (
    "safari",
    "safaribookings",
    "gorilla",
    "bwindi",
    "murchison",
    "serengeti",
    "chimpanzee",
    "game drive",
    "queen elizabeth",
    "kidepo",
    "tarangire",
    "ngorongoro",
    "masai mara",
    "big five",
    "trekking",
    "primate",
    "kibale",
    "chobe safari",
    "wildlife tour",
)

HOTEL_OTA_MARKERS = (
    "booking.com confirmation - bk-",
    "booking.com",
    "expedia itinerary",
    "expedia",
    "agoda booking confirmation",
    "agoda",
    "airbnb reservation",
    "resavenue",
    "trip.com",
    "deluxe lake room",
    "classic lake suite",
    "front desk receptionist",
    "khotels entebbe",
    "khotels",
    "josire residence",
    "josire",
)


def is_safari_inbound_email(
    to_email: str | None = None,
    from_email: str | None = None,
    subject: str | None = None,
    body: str | None = None,
) -> bool:
    """Classify whether an inbound email payload belongs to the Safari Outfitter pipeline."""
    to_str = (to_email or "").strip().lower()
    subj_str = (subject or "").strip().lower()
    body_str = (body or "").strip().lower()
    haystack = f"{to_str} {subj_str} {body_str}"

    # 1. Negative guard: If it's a structured hotel OTA booking confirmation, route to Hotel Pipeline
    if any(marker in haystack for marker in HOTEL_OTA_MARKERS):
        # But if specifically safaribookings, it's safari
        if "safaribookings" not in haystack:
            return False

    # 2. Check direct domain targeting (e.g. reservations@bigtensafaris.com)
    if any(domain in to_str for domain in ("bigtensafaris.com", "bigten", "safaris")):
        return True

    # 3. Check SafariBookings channel or safari keywords
    if "safaribookings" in haystack:
        return True

    if any(kw in subj_str for kw in SAFARI_KEYWORDS):
        return True

    if sum(1 for kw in SAFARI_KEYWORDS if kw in body_str) >= 2:
        return True

    return False


def _extract_sender_contact(from_email: str | None, body: str) -> tuple[str, str]:
    """Extract lead's name and email from RFC headers or email body."""
    raw_name, raw_email = email.utils.parseaddr(from_email or "")
    clean_name = raw_name.strip()
    clean_email = raw_email.strip()

    # Search body if email is missing or generic
    if not clean_email or "@" not in clean_email:
        em_match = re.search(
            r"(?:email|e-mail|reply-to)\s*[:\-]?\s*([a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+)",
            body,
            re.IGNORECASE,
        )
        if em_match:
            clean_email = em_match.group(1).strip()

    if not clean_name:
        nm_match = re.search(
            r"(?:name|client|guest|traveler)\s*[:\-]?\s*([A-Za-z\s]+)",
            body,
            re.IGNORECASE,
        )
        if nm_match:
            cand = nm_match.group(1).splitlines()[0].strip()
            if len(cand) > 1 and len(cand) < 60:
                clean_name = cand

    if not clean_name and clean_email:
        clean_name = clean_email.split("@")[0].replace(".", " ").title()

    return clean_name or "Valued Explorer", clean_email or "explorer@example.com"


async def ingest_safari_inquiry_email(
    session: AsyncSession,
    subject: str,
    body: str,
    from_email: str | None = None,
    to_email: str | None = None,
    company_id: str | None = None,
    email_provider: Any | None = None,
    public_base_url: str | None = None,
) -> dict[str, Any]:
    """Ingest, evaluate, and autonomously respond to an inbound safari inquiry using Jev + Sage2."""
    full_text = f"{subject}\n{body}"
    lead_name, lead_email = _extract_sender_contact(from_email, body)

    # 1. Resolve Company / Outfitter
    target_company_id = company_id or "default"
    stmt = select(CompanyORM)
    res = await session.execute(stmt)
    companies = res.scalars().all()

    to_lower = (to_email or "").lower()
    for comp in companies:
        if comp.sender_email and comp.sender_email.lower() in to_lower:
            target_company_id = comp.id
            break
        if comp.slug and comp.slug.lower() in to_lower:
            target_company_id = comp.id
            break

    matched_comp = next((c for c in companies if c.id == target_company_id), None)
    outfitter_name = matched_comp.name if matched_comp else "Big Ten Safaris"

    # 2. Evaluate with TypeSafe Jev Classifier (System One ~120ms)
    lead_score = compute_lead_priority_score(message=full_text)
    intent = "safari_tour_package"
    policy_envelope = "within_ai_envelope"
    auto_reply_safe = True

    if any(w in full_text.lower() for w in ("private charter", "helicopter", "air charter", "private flight")):
        intent = "private_air_charter"
        policy_envelope = "requires_manager"
        auto_reply_safe = False
    elif any(w in full_text.lower() for w in ("group of 10", "group of 15", "group of 20", "delegation", "buyout")):
        intent = "large_group_block"
        policy_envelope = "requires_gm"
        auto_reply_safe = False

    # 3. Evaluate with Levanto Sage2 Intake Coprocessor (~150ms)
    sage_engine = get_safari_sage_engine()
    triage = await sage_engine.evaluate_intake(
        full_text,
        context={"to_email": to_email, "from_email": from_email, "outfitter": outfitter_name},
    )

    if triage.requires_custom_operator_quote:
        auto_reply_safe = False

    # 4. Create Durable SafariCase in Database (Never skip a state)
    case_repo = CaseRepository(session)
    case_id = uuid.uuid4().hex
    case = SafariCase(
        id=case_id,
        user_id=f"user_{case_id}",
        company_id=target_company_id,
        current_step=SafariJourneyStep.INQUIRY_RECEIVED,
        client=ClientProfile(name=lead_name, email=lead_email),
        preferences=TripPreferences(
            party_size=triage.party_size,
            budget_usd=triage.budget_usd,
            travel_month=triage.travel_month,
            duration_days=triage.duration_days,
            interests=triage.interests or [],
        ),
    )

    # Attach wishlist items
    for wish_text in triage.wishlist_items:
        if wish_text and wish_text not in case.wishlist:
            case.wishlist.append(wish_text)

    await case_repo.create(case)

    # Record inquiry event
    await case_repo.append_event(
        case_id,
        CaseEvent(
            actor="webhook",
            kind="inquiry_received",
            detail=f"Inbound safari inquiry from {lead_name} <{lead_email}> via Resend",
            payload={
                "subject": subject,
                "from_email": from_email,
                "to_email": to_email,
                "lead_temperature": lead_score.get("temperature", "warm"),
                "intent": intent,
                "party_size": triage.party_size,
                "budget_usd": triage.budget_usd,
            },
        ),
    )

    # 5. Advance State: INQUIRY_RECEIVED -> QUALIFYING
    handler = SafariResumeHandler(repo=case_repo)
    case = await handler.transition(
        case_id,
        SafariJourneyStep.QUALIFYING,
        actor="agent",
        reason="lead captured via inbound email",
        suppress_wake_up=True,
    )

    # 6. Resolve Tenant Sender Identity
    sender_identity = await EmailSenderResolver.resolve_for_outfitter(session, target_company_id)
    provider = email_provider or get_email_provider()

    settings = get_settings()
    base_url = (public_base_url or settings.PUBLIC_BASE_URL).rstrip("/")

    # 7. Action Execution: Autonomous Proposal vs. Staff Escalation
    proposal_sent = False
    escalated_to_staff = False
    matched_pkg_id = "primate-classic-6d"

    if auto_reply_safe:
        # Match best tour package
        if triage.matched_packages:
            matched_pkg_id = triage.matched_packages[0].get("id", matched_pkg_id)
        else:
            all_pkgs = get_packages()
            if all_pkgs:
                matched_pkg_id = all_pkgs[0].get("id", matched_pkg_id)

        all_pkgs = get_packages()
        pkg = next((p for p in all_pkgs if p.get("id") == matched_pkg_id), (all_pkgs[0] if all_pkgs else {}))
        pkg_name = pkg.get("name", "Classic Uganda Safari")
        price_val = float(pkg.get("price_usd", triage.budget_usd or 4500))

        # Generate proposal token and record
        prop_token = make_proposal_token(case_id, 1, secret=settings.PROPOSAL_TOKEN_SECRET)
        proposal_record = ProposalRecord(
            version=1,
            package_id=matched_pkg_id,
            price_usd=price_val,
            html_artifact_id=f"proposal_v1_{case_id}",
            token=prop_token,
            hero_image_url=pkg.get("hero_image_url"),
        )
        def _add_proposal(c: SafariCase) -> SafariCase:
            c.proposals.append(proposal_record)
            return c

        case = await case_repo.save_with_retry(case_id, _add_proposal)

        # Advance State: QUALIFYING -> PROPOSAL_SENT
        case = await handler.transition(
            case_id,
            SafariJourneyStep.PROPOSAL_SENT,
            actor="agent",
            reason=f"automated proposal synthesized via Sage2 for package {matched_pkg_id}",
            suppress_wake_up=True,
        )

        proposal_view_url = f"{base_url}/api/proposals/{case_id}/1?token={prop_token}"

        # Render Proposal Ready Email
        try:
            email_html = templates_env().get_template("emails/proposal_ready.html.j2").render(
                client_name=lead_name,
                package_name=pkg_name,
                proposal_url=proposal_view_url,
                version=1,
                total_usd=price_val,
                deposit_usd=round(price_val * 0.30, 2),
                assigned_specialist=f"Zuri ({outfitter_name} Concierge)",
            )
        except Exception:
            email_html = f"""
            <div style="font-family:sans-serif;max-width:600px;margin:auto;padding:24px;border:1px solid #EBEBEB;border-radius:16px;">
              <h2 style="color:#2E4229;">Your {outfitter_name} Proposal is Ready!</h2>
              <p>Dear {lead_name},</p>
              <p>Thank you for reaching out to {outfitter_name}. We have customized a personalized <strong>{pkg_name}</strong> for you.</p>
              <p><a href="{proposal_view_url}" style="background:#2E4229;color:white;padding:12px 24px;border-radius:8px;text-decoration:none;font-weight:bold;">View Your Interactive Proposal</a></p>
            </div>
            """

        # Dispatch via Resend
        try:
            await provider.send(
                to=lead_email,
                subject=f"Your {outfitter_name} Safari Proposal: {pkg_name}",
                html=email_html,
                category="proposal_ready",
                from_email=sender_identity.from_header,
                idempotency_key=f"safari-inbound-proposal:{case_id}:v1",
            )
            proposal_sent = True
        except Exception as exc:
            logger.warning("Could not dispatch proposal email for case %s: %s", case_id, exc)

    else:
        # Escalation path: Flag for human salesperson
        escalated_to_staff = True
        esc_reason = triage.custom_quote_reason or f"Custom safari quote required ({intent})"

        def _add_escalation(c: SafariCase) -> SafariCase:
            c.escalations.append(
                EscalationRecord(
                    reason=esc_reason,
                    created_by="sage2_inbound",
                    thread_blocked=True,
                    status="open",
                )
            )
            return c

        case = await case_repo.save_with_retry(case_id, _add_escalation)

        # Send instant polite acknowledgement via Resend
        ack_html = f"""
        <div style="font-family:sans-serif;max-width:600px;margin:auto;padding:24px;border:1px solid #EBEBEB;border-radius:16px;">
          <h2 style="color:#2E4229;">Thank you for contacting {outfitter_name}!</h2>
          <p>Dear {lead_name},</p>
          <p>We have received your custom safari inquiry regarding <strong>{subject}</strong>.</p>
          <p>Because your request involves bespoke safari arrangements ({triage.custom_quote_reason or 'private custom group'}), our Senior Safari Specialist has been assigned and is preparing a tailored private quote for you.</p>
          <p>We will follow up shortly with your personalized itinerary.</p>
          <p style="margin-top:24px;color:#717171;font-size:12px;">Warm regards,<br>The {outfitter_name} Reservations Team<br>{sender_identity.sender_email}</p>
        </div>
        """
        try:
            await provider.send(
                to=lead_email,
                subject=f"Re: {subject} — {outfitter_name} Safari Inquiry Received",
                html=ack_html,
                category="inquiry_acknowledgement",
                from_email=sender_identity.from_header,
                idempotency_key=f"safari-inbound-ack:{case_id}",
            )
        except Exception as exc:
            logger.warning("Could not dispatch acknowledgment email for case %s: %s", case_id, exc)

    return {
        "status": "success",
        "routing": "safari",
        "outfitter": outfitter_name,
        "company_id": target_company_id,
        "case_id": case_id,
        "step": case.current_step.value,
        "client_name": lead_name,
        "client_email": lead_email,
        "intent": intent,
        "policy_envelope": policy_envelope,
        "auto_reply_safe": auto_reply_safe,
        "proposal_sent": proposal_sent,
        "escalated_to_staff": escalated_to_staff,
        "extracted_dimensions": {
            "party_size": triage.party_size,
            "budget_usd": triage.budget_usd,
            "duration_days": triage.duration_days,
            "travel_month": triage.travel_month,
            "destinations": triage.destinations,
            "wishlist_items": triage.wishlist_items,
            "missing_fields": triage.missing_fields,
        },
        "matched_package_id": matched_pkg_id,
        "sender_identity": sender_identity.from_header,
    }
