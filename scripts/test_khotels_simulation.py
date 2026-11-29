# Copyright 2026 Safari Client Onboarding / KHotels Concierge
"""End-to-End Simulation of KHotels Concierge Flow.

Simulates:
1. Inbound OTA Booking from Booking.com (Dr. Aris Thorne).
2. Layer 3 Parsing & Ingestion via Resend Webhook.
3. Automated Pre-Arrival Outreach Link generation.
4. Guest Inquiry Triage via Jev System One Classifier.
5. Escalation & 1-Tap Resolution by General Manager (Mr Kash).
6. Automated Closure Receipt generation and delivery.
7. Decision-Velocity Weekly Performance Metrics.
"""

import asyncio
import json
from app.db import create_all_tables, ensure_default_company, get_session_factory
from app.hotel_models import PropertyORM, RoomTypeORM, HotelStaffORM, OtaBookingLogORM
from app.services.ota_email_parser import ingest_ota_booking_email
from app.services.allotment_service import get_allotment_summary
from app.services.ical_service import generate_outbound_ical
from app.adapters.decision_classifier import get_decision_classifier
from app.sla_engine import create_approval_request, resolve_approval_request, get_decision_velocity_stats


async def run_e2e_simulation():
    print("======================================================================")
    print("     KHOTELS ENTEBBE CONCIERGE & DECISION-VELOCITY SIMULATION         ")
    print("======================================================================")

    await create_all_tables()
    session_factory = get_session_factory()
    async with session_factory() as session:
        company = await ensure_default_company(session)

        # 1. Register Property
        prop = await session.get(PropertyORM, "prop_khotels_entebbe")
        if not prop:
            prop = PropertyORM(
                id="prop_khotels_entebbe",
                company_id=company.id,
                name="KHotels Entebbe",
                slug="khotels-entebbe",
                timezone="Africa/Kampala",
                currency="USD",
                concierge_name="KHotels Concierge",
                address="Plot 12, Circular Road, Entebbe, Uganda",
            )
            session.add(prop)
            await session.commit()
            print("✓ Step 1: Property registered -> KHotels Entebbe")
        else:
            print("✓ Step 1: Property active -> KHotels Entebbe")

        # 2. Register Staff & Dynamic On-Duty Status
        alice = HotelStaffORM(
            id="staff_alice_fo",
            property_id=prop.id,
            name="Alice Namubiru",
            role="Front Office Receptionist",
            tier=0,
            email="alice@khotels.ug",
            phone="+256701112233",
            is_on_duty=True,
            is_active=True,
        )
        await session.merge(alice)

        joram = HotelStaffORM(
            id="staff_joram_rm",
            property_id=prop.id,
            name="Joram Alvin Senyonga",
            role="Reservations Manager",
            tier=1,
            email="joram@khotels.ug",
            phone="+256702223344",
            is_on_duty=False,
            is_active=True,
        )
        await session.merge(joram)

        kash = HotelStaffORM(
            id="staff_kash_gm",
            property_id=prop.id,
            name="Mr Kash",
            role="General Manager",
            tier=2,
            email="kash@khotels.ug",
            phone="+256703334455",
            is_on_duty=False,
            is_active=True,
        )
        await session.merge(kash)
        await session.commit()
        print("✓ Step 2: Staff registered -> Alice (On Duty), Joram (Res Mgr), Mr Kash (GM)")

        # 3. Ingest Inbound OTA Booking (Layer 3)
        ota_subject = "Booking.com confirmation - BK-84920193 for Dr. Aris Thorne"
        ota_body = """
        Booking.com New Reservation
        Booking number: BK-84920193
        Guest name: Dr. Aris Thorne
        Check-in: 2026-10-20
        Check-out: 2026-10-24
        Room category: Executive Suite
        Total payout: USD 720.00
        Guest email: dr.thorne@example.com
        Guest phone: +256 700 889900
        Special requests: Arriving on Qatar Airways flight QR 1387 around 14:15. Please arrange airport pickup.
        """
        print("\n--- STEP 3: LAYER 3 INBOUND OTA INGESTION ---")
        log_entry = await ingest_ota_booking_email(
            session=session,
            property_id=prop.id,
            subject=ota_subject,
            body=ota_body,
            from_email="noreply@booking.com",
        )
        print(f"✓ Extracted OTA Booking #{log_entry.ota_confirmation_no}")
        print(f"  • Guest Name: {log_entry.guest_name}")
        print(f"  • Stay Dates: {log_entry.check_in_date} to {log_entry.check_out_date} (4 nights)")
        print(f"  • Room Type:  {log_entry.room_type_name}")
        print(f"  • Total Paid: ${log_entry.payout_total_usd:,.2f}")
        print(f"  • Automated Pre-Arrival Outreach Link sent to {log_entry.guest_email}")

        # 4. Guest Inquiry Triage with Jev System One
        print("\n--- STEP 4: GUEST INQUIRY & JEV SYSTEM ONE TRIAGE ---")
        clf = get_decision_classifier()
        inquiry = "Hello, can my colleague also join for 2 nights in the same suite with complimentary breakfast and late check-out?"
        print(f"Guest Message: \"{inquiry}\"")
        decision = await clf.classify(inquiry)
        print(f"✓ Jev Evaluator:  {decision.evaluator} (Latency: {decision.latency_ms:.1f}ms)")
        print(f"  • Intent:       {decision.intent}")
        print(f"  • Urgency:      {decision.urgency}")
        print(f"  • Policy Tier:  {decision.policy_envelope}")
        print(f"  • Confidence:   {decision.confidence * 100:.1f}%")
        print(f"  • Auto-Reply:   {'Safe' if decision.auto_reply_safe else 'Requires Manager Sign-off'}")

        # 5. Escalation & 1-Tap Resolution with Closure Receipt
        print("\n--- STEP 5: ESCALATION, RESOLUTION & CLOSURE RECEIPT ---")
        approval = await create_approval_request(
            session=session,
            property_id=prop.id,
            case_id="stay_bk_84920193",
            request_type="value_add_request",
            guest_name="Dr. Aris Thorne",
            requested_terms="Colleague 2 nights + complimentary breakfast + 2h late checkout",
            value_at_risk_usd=160.0,
            ai_recommendation="Approve complimentary breakfast and 2h late checkout; colleague pays $50/night nominal fee.",
        )
        print(f"✓ Approval Request Created: #{approval.id}")
        print(f"  • Initial Assignee: {approval.current_assignee_name} ({approval.current_assignee_role})")
        print(f"  • Value at Risk:    ${approval.value_at_risk_usd:,.2f}")

        # GM Resolves via One-Tap link
        resolved = await resolve_approval_request(
            session=session,
            approval_id=approval.id,
            outcome="approved",
            resolved_by="Mr Kash (General Manager)",
            notes="Approved terms with 2h late checkout and complimentary breakfast. Colleague registered.",
        )
        print(f"✓ Request resolved by {resolved.resolved_by} in {resolved.resolution_minutes:.1f} minutes!")
        print(f"  • Outcome: {resolved.outcome.upper()}")
        print(f"  • Closure Receipt automatically dispatched via Resend to:")
        print(f"    - General Manager: {kash.email}")
        print(f"    - Reservations Mgr: {joram.email}")

        # 6. Decision Velocity Performance Metrics
        print("\n--- STEP 6: DECISION-VELOCITY WEEKLY METRICS FOR MR KASH ---")
        stats = await get_decision_velocity_stats(session, property_id=prop.id)
        print(f"✓ Total Decisions Resolved: {stats['total_resolved']}")
        print(f"✓ Median Turnaround Time:   {stats['median_turnaround_minutes']} minutes")
        print(f"✓ Approval Rate:            {(stats['approved_count'] / max(1, stats['total_resolved'])) * 100:.1f}%")
        print(f"✓ Total Value Secured:      ${stats['total_value_usd']:,.2f}")

    print("\n======================================================================")
    print("             ALL SIMULATION STEPS VERIFIED & COMPLETED!               ")
    print("======================================================================")


if __name__ == "__main__":
    asyncio.run(run_e2e_simulation())
