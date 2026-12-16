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
"""Idempotent production data hygiene, chronology alignment, & integrity repair.

Cleans orphaned/test records across both Safari and Hotel Fleet tables, removes
Cloudflare-403 external hotlinks, isolates Josire Residence housekeeping to its
8 boutique units, reconciles Hotel folios/rooms/flights/alerts around today's date,
activates free open-tile map providers + tenant flags so tour maps render live,
upgrades retired runtime model defaults (`gemini-2.5-flash` -> `gemini-3.8-flash`),
and seeds/repairs all 8 chronological Safari pipeline stages.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.artifacts import ArtifactStorage
from app.adapters.media import MediaStorage
from app.admin_models import RuntimeSettingsORM, TenantControlsORM
from app.agent_models import DEFAULT_FAST_MODEL, DEFAULT_REASONING_MODEL, set_runtime_model_overrides
from app.db import CaseRepository
from app.hotel_models import (
    AbandonedBookingInsightORM,
    ApprovalRequestORM,
    FlightArrivalTrackingORM,
    FolioChargeRecordORM,
    GuestServiceRequestORM,
    HotelFacilityPackageORM,
    HotelPropertyConfigORM,
    HotelRegistrationCardORM,
    HotelStaffNotificationORM,
    OtaBookingLogORM,
    RoomHousekeepingStatusORM,
    RoomImageORM,
    RoomTypeORM,
)
from app.hotel_seed import ensure_hotel_seed_data
from app.settings import get_settings
from app.showcase_seed import PIPELINE_FULL_SHOWCASE_IDS, ensure_full_pipeline_showcase_cases
from app.state_schema import CaseORM
from app.story_models import MapProviderConfigORM

logger = logging.getLogger(__name__)

_TEST_SAFARI_IDS: tuple[str, ...] = ("9bb874d46b3e432f98dcdd208225f580",)
_TEST_EMAILS: frozenset[str] = frozenset(
    {
        "audit.probe@example.com",
        "test.checkout@example.com",
        "ghdahgghjdagjh@gmail.com",
        "innocent.oling@gmail.com",
    }
)
_TEST_HOTEL_STAY_IDS: tuple[str, ...] = (
    "ota_5faeae6821a9",
    "ota_0862bf423941",
    "ota_4729286bf143",
)
_TEST_HOTEL_CASE_IDS: tuple[str, ...] = (
    "stay_direct_cls_lk_1114",
    "stay_direct_ste_8697",
    "stay_direct_std_test",
)
_TEST_HOTEL_REFS: tuple[str, ...] = (
    "DIRECT-CLS-LK-1114",
    "DIRECT-STE-8697",
    "DIRECT-STD-TEST",
    "hcase_khotels_guest",
    "hcase_khotels_entebbe_guest",
    "hcase_khotels_entebbe_oling",
)
_TEST_NOTIF_IDS: tuple[str, ...] = (
    "notif_924c6164413a",
    "notif_f062c6c496dd",
    "notif_10a5a236369d",
    "notif_7cbebb5a95d4",
)
_TEST_APPROVAL_IDS: tuple[str, ...] = (
    "appr_8cd94c07385d",
    "appr_khotels_live_equipment_01",
)
_TEST_ABANDONED_IDS: tuple[str, ...] = (
    "aband_74e649b8",
    "aband_138a60b4",
    "aband_a9091034",
    "ab_6df1f3e25a",
)

_JOSIRE_VALID_ROOMS: frozenset[str] = frozenset(
    {"101", "102", "103", "104", "105", "106", "107", "108"}
)

_KHOTELS_IMAGE_REPLACEMENTS: tuple[tuple[str, str], ...] = (
    ("classic-twin-room-2", "https://images.unsplash.com/photo-1590490360182-c33d57733427?auto=format&fit=crop&w=1200&q=80"),
    ("room-image", "https://images.unsplash.com/photo-1566665797739-1674de7a421a?auto=format&fit=crop&w=1200&q=80"),
    ("room4", "https://images.unsplash.com/photo-1584622650111-993a426fbf0a?auto=format&fit=crop&w=1200&q=80"),
    ("classic-suite-2", "https://images.unsplash.com/photo-1618773928121-c32242e63f39?auto=format&fit=crop&w=1200&q=80"),
    ("classic-lake-suite-10", "https://images.unsplash.com/photo-1578683010236-d716f9a3f461?auto=format&fit=crop&w=1200&q=80"),
    ("junior-lake-suite", "https://images.unsplash.com/photo-1591088398332-8a7791972843?auto=format&fit=crop&w=1200&q=80"),
    ("lakeview-image", "https://images.unsplash.com/photo-1520250497591-112f2f40a3f4?auto=format&fit=crop&w=1200&q=80"),
    ("rooftop-k-hotels", "https://images.unsplash.com/photo-1540541338287-41700207dee6?auto=format&fit=crop&w=1200&q=80"),
    ("conference-hall", "https://images.unsplash.com/photo-1511578314322-379afb476865?auto=format&fit=crop&w=1200&q=80"),
    ("equitor-hall", "https://images.unsplash.com/photo-1511578314322-379afb476865?auto=format&fit=crop&w=1200&q=80"),
    ("dinning", "https://images.unsplash.com/photo-1517248135467-4c7edcad34c4?auto=format&fit=crop&w=1200&q=80"),
)
_KHOTELS_DEFAULT_UNSPLASH = (
    "https://images.unsplash.com/photo-1542314831-068cd1dbfeeb?auto=format&fit=crop&w=1200&q=80"
)
_KHOTELS_URL_RE = re.compile(r"https?://(?:www\.)?khotels\.ug/[^\s\"'<>]+", re.IGNORECASE)


def replace_blocked_khotels_urls(text_value: str | None) -> str | None:
    """Replace any Cloudflare-403 `khotels.ug` image URLs with verified HTTPS imagery."""
    if not text_value or "khotels.ug/" not in text_value.lower():
        return text_value

    def _pick(match: re.Match[str]) -> str:
        raw = match.group(0).lower()
        for key, repl in _KHOTELS_IMAGE_REPLACEMENTS:
            if key in raw:
                return repl
        return _KHOTELS_DEFAULT_UNSPLASH

    return _KHOTELS_URL_RE.sub(_pick, text_value)


async def _purge_safari_orphans(session: AsyncSession) -> int:
    repo = CaseRepository(session)
    rows = (await session.execute(select(CaseORM.id, CaseORM.client_email))).all()
    to_delete: list[str] = []
    protected = set(PIPELINE_FULL_SHOWCASE_IDS)
    for cid, email in rows:
        if cid in protected:
            continue
        email_low = (email or "").strip().lower()
        if cid in _TEST_SAFARI_IDS or email_low in _TEST_EMAILS or cid in _TEST_HOTEL_CASE_IDS:
            to_delete.append(cid)

    for cid in to_delete:
        try:
            await repo.delete(cid)
        except Exception:
            await session.execute(delete(CaseORM).where(CaseORM.id == cid))
    return len(to_delete)


async def _purge_hotel_test_records(session: AsyncSession) -> dict[str, int]:
    deleted: dict[str, int] = {}

    r1 = await session.execute(
        delete(HotelStaffNotificationORM).where(HotelStaffNotificationORM.id.in_(_TEST_NOTIF_IDS))
    )
    deleted["notifications"] = r1.rowcount or 0

    r2 = await session.execute(
        delete(GuestServiceRequestORM).where(
            (GuestServiceRequestORM.id == "srv_3dafda7e8b")
            | (GuestServiceRequestORM.stay_ref.in_(_TEST_HOTEL_REFS))
        )
    )
    deleted["service_requests"] = r2.rowcount or 0

    r3 = await session.execute(
        delete(FlightArrivalTrackingORM).where(
            (FlightArrivalTrackingORM.id == "flt_5e1833f44a")
            | (FlightArrivalTrackingORM.stay_ref.in_(_TEST_HOTEL_REFS))
        )
    )
    deleted["flights"] = r3.rowcount or 0

    r4 = await session.execute(
        delete(ApprovalRequestORM).where(
            (ApprovalRequestORM.id.in_(_TEST_APPROVAL_IDS))
            | (ApprovalRequestORM.case_id.in_(_TEST_HOTEL_CASE_IDS))
        )
    )
    deleted["approvals"] = r4.rowcount or 0

    r5 = await session.execute(
        delete(AbandonedBookingInsightORM).where(
            AbandonedBookingInsightORM.id.in_(_TEST_ABANDONED_IDS)
        )
    )
    deleted["abandoned"] = r5.rowcount or 0

    await session.execute(
        delete(FolioChargeRecordORM).where(FolioChargeRecordORM.stay_ref.in_(_TEST_HOTEL_REFS))
    )
    await session.execute(
        delete(HotelRegistrationCardORM).where(
            (HotelRegistrationCardORM.ota_booking_id.in_(_TEST_HOTEL_STAY_IDS))
            | (HotelRegistrationCardORM.stay_ref.in_(_TEST_HOTEL_REFS))
        )
    )
    r6 = await session.execute(
        delete(OtaBookingLogORM).where(OtaBookingLogORM.id.in_(_TEST_HOTEL_STAY_IDS))
    )
    deleted["stays"] = r6.rowcount or 0
    return deleted


async def _isolate_josire_housekeeping(session: AsyncSession) -> int:
    res = await session.execute(
        delete(RoomHousekeepingStatusORM).where(
            RoomHousekeepingStatusORM.property_id == "prop_josire_residence",
            ~RoomHousekeepingStatusORM.room_number.in_(_JOSIRE_VALID_ROOMS),
        )
    )
    return res.rowcount or 0


async def _replace_blocked_images_in_db(session: AsyncSession) -> int:
    updated = 0
    imgs = (await session.execute(select(RoomImageORM))).scalars().all()
    for img in imgs:
        new_url = replace_blocked_khotels_urls(img.url)
        if new_url and new_url != img.url:
            img.url = new_url
            updated += 1

    rts = (await session.execute(select(RoomTypeORM))).scalars().all()
    for rt in rts:
        new_json = replace_blocked_khotels_urls(rt.images_json)
        if new_json and new_json != rt.images_json:
            rt.images_json = new_json
            updated += 1

    facs = (await session.execute(select(HotelFacilityPackageORM))).scalars().all()
    for fac in facs:
        new_json = replace_blocked_khotels_urls(fac.images_json)
        if new_json and new_json != fac.images_json:
            fac.images_json = new_json
            updated += 1

    cfgs = (await session.execute(select(HotelPropertyConfigORM))).scalars().all()
    for cfg in cfgs:
        for attr in (
            "hero_image_url",
            "room_image_url",
            "dining_image_url",
            "chauffeur_image_url",
            "guest_background_url",
        ):
            val = getattr(cfg, attr, None)
            new_val = replace_blocked_khotels_urls(val)
            if new_val and new_val != val:
                setattr(cfg, attr, new_val)
                updated += 1
    return updated


async def _reconcile_hotel_chronology_and_folios(
    session: AsyncSession, now: datetime
) -> dict[str, int]:
    today = now.date()

    def _d(days_offset: int) -> str:
        return (today + timedelta(days=days_offset)).isoformat()

    stay_updates: dict[str, dict[str, Any]] = {
        # Recently checked out / checked in / arriving stays centered chronologically around today
        "ota_bk_9948102": {
            "in": _d(-2),
            "out": _d(4),
            "status": "checked_in",
            "room": "301",
            "snippet": "VIP French Embassy Delegation. Lake view suite requested. [Room: 301]",
        },
        "ota_walkin_7701": {
            "in": _d(-1),
            "out": _d(2),
            "status": "checked_in",
            "room": "112",
            "snippet": "Walk-in guest at Front Desk. Requested quiet top-floor suite with lake view. [Room: 112]",
        },
        "ota_exp_9381023": {
            "in": _d(-1),
            "out": _d(2),
            "status": "checked_in",
            "room": "204",
            "snippet": "Guest requested vegetarian breakfast options and quiet room. [Room: 204]",
        },
        "ota_usaid_conf_2026": {
            "in": _d(0),
            "out": _d(4),
            "status": "confirmed",
            "room": "104",
            "snippet": "High-value delegation: 14 Rooms × 4 Nights, Victoria Conference Hall, full board catering for 18 pax, 6 EBB airport shuttles. [Room: 104]",
        },
        "ota_bk_90218734": {
            "in": _d(0),
            "out": _d(4),
            "status": "confirmed",
            "room": "202",
            "snippet": "Non-smoking room near elevator. Arriving 16:00 via Entebbe Expressway. [Room: 202]",
        },
        "ota_bk_84920193": {
            "in": _d(1),
            "out": _d(5),
            "status": "confirmed",
            "room": "207",
            "snippet": "Arriving on Qatar Airways flight QR 1387 around 14:15. Needs airport shuttle. [Room: 207]",
        },
        "ota_exp_4412098": {
            "in": _d(2),
            "out": _d(5),
            "status": "confirmed",
            "room": "208",
            "snippet": "Late flight arrival at 23:45. Ingested via Expedia Partner Central. [Room: 208]",
        },
        "ota_wild_safari_uk": {
            "in": _d(3),
            "out": _d(6),
            "status": "confirmed",
            "room": "206",
            "snippet": "UK tour operator bringing 12 clients; confidential B2B voucher rate. [Room: 206]",
        },
        "ota_direct-self-pay-901": {
            "in": _d(4),
            "out": _d(6),
            "status": "confirmed",
            "room": "305",
            "snippet": "Direct self-paying leisure suite booking. [Room: 305]",
        },
        "ota_wa_5521": {
            "in": _d(5),
            "out": _d(8),
            "status": "confirmed",
            "room": "205",
            "snippet": "Weekend getaway package. Requested twin bed configuration and airport shuttle. [Room: 205]",
        },
        # Linked 1:1 to Safari DEPOSIT_PAID case `pipe_05_deposit_hannah` (departs today+56d)
        "ota_safari_staging_demo": {
            "in": _d(55),
            "out": _d(56),
            "status": "confirmed",
            "room": "Suite 1",
            "snippet": "Pre-safari staging night before Bwindi Gorilla Trek Classic (case pipe_05_deposit_hannah). [Room: Suite 1]",
            "case_id": "pipe_05_deposit_hannah",
        },
        "ota_jsr_direct_101": {
            "in": _d(0),
            "out": _d(3),
            "status": "confirmed",
            "room": "102",
            "snippet": "Extended business residence stay on Bugonga Hill. [Room: 102]",
        },
        "ota_jsr_paper_102": {
            "in": _d(-1),
            "out": _d(1),
            "status": "checked_in",
            "room": "105",
            "snippet": "Walk-in residence guest; signed printed card at desk. [Room: 105]",
        },
    }

    stays_updated = 0
    stays_by_id: dict[str, OtaBookingLogORM] = {}
    for sid, patch in stay_updates.items():
        st = await session.get(OtaBookingLogORM, sid)
        if not st:
            continue
        stays_by_id[sid] = st
        st.check_in_date = patch["in"]
        st.check_out_date = patch["out"]
        st.processing_status = patch["status"]
        st.raw_email_snippet = patch["snippet"]
        if patch.get("case_id"):
            st.case_id = patch["case_id"]
        stays_updated += 1

    # Re-anchor real flights chronologically around today
    flight_patches = {
        "flight_ebb_qr1383": ("landed", -35, -20, -15),
        "flight_ebb_ek729": ("landed", -240, -230, -225),
        "flight_ebb_kl535": ("airborne", 45, 40, None),
        "flight_ebb_sn465": ("scheduled", 180, 180, None),
    }
    flights_updated = 0
    for fid, (status, sched_off, est_off, act_off) in flight_patches.items():
        fl = await session.get(FlightArrivalTrackingORM, fid)
        if fl:
            fl.status = status
            fl.scheduled_arrival = now + timedelta(minutes=sched_off)
            fl.estimated_arrival = now + timedelta(minutes=est_off)
            fl.actual_arrival = now + timedelta(minutes=act_off) if act_off is not None else None
            flights_updated += 1

    # Re-anchor the 5 remaining real KHotels approvals with fresh SLA timers
    approval_offsets = {
        "appr_khotels_live_kash_01": (9, 6),
        "appr_khotels_live_upgrade_01": (4, 11),
        "appr_khotels_live_meals_01": (5, 10),
        "appr_khotels_live_transport_01": (3, 12),
        "appr_khotels_live_alice_01": (2, 13),
    }
    for aid, (c_min, d_min) in approval_offsets.items():
        appr = await session.get(ApprovalRequestORM, aid)
        if appr and appr.status == "pending":
            appr.created_at = now - timedelta(minutes=c_min)
            appr.due_at = now + timedelta(minutes=d_min)

    # Reconcile room charge folios for all active stays so payout_total_usd matches posted folio
    folio_added = 0

    async def _ensure_folio_charge(
        *,
        charge_id: str,
        property_id: str,
        stay_ref: str,
        alt_ref: str | None,
        guest_name: str,
        room_number: str,
        folio_type: str,
        department: str,
        billing_category: str,
        description: str,
        amount_usd: float,
        payment_status: str,
        rate_suppressed: bool = False,
        payment_reference: str | None = None,
    ) -> None:
        nonlocal folio_added
        if await session.get(FolioChargeRecordORM, charge_id) is not None:
            return
        refs = [r for r in (stay_ref, alt_ref) if r]
        existing = (
            await session.execute(
                select(FolioChargeRecordORM).where(
                    FolioChargeRecordORM.property_id == property_id,
                    FolioChargeRecordORM.stay_ref.in_(refs),
                    FolioChargeRecordORM.department == department,
                    FolioChargeRecordORM.folio_type == folio_type,
                )
            )
        ).scalars().first()
        if existing is not None:
            return
        session.add(
            FolioChargeRecordORM(
                id=charge_id,
                property_id=property_id,
                stay_ref=stay_ref,
                guest_name=guest_name,
                room_number=room_number,
                folio_type=folio_type,
                department=department,
                billing_category=billing_category,
                rate_suppressed=rate_suppressed,
                description=description,
                amount_usd=amount_usd,
                amount_ugx=round(amount_usd * 3750.0, 2),
                exchange_rate=3750.0,
                payment_status=payment_status,
                payment_reference=payment_reference,
                authorized_by="Alice Namubiru (Front Desk)",
                posted_at=now - timedelta(hours=2),
            )
        )
        folio_added += 1

    # Reconcile USAID master folio gap ($5,040 + $1,400 + $5,100 = $11,540 == payout_total_usd)
    await _ensure_folio_charge(
        charge_id="folio_chg_usaid_catering_06",
        property_id="prop_khotels_entebbe",
        stay_ref="stay_usaid_conf_2026",
        alt_ref="USAID-CONF-2026",
        guest_name="Dr. Evelyn Mugabe (USAID Health Delegation)",
        room_number="104",
        folio_type="master",
        department="f_and_b",
        billing_category="conference_ddr",
        description="USAID Delegation Full-Board Catering (18 Pax x 4 Days) & 6 EBB Shuttles",
        amount_usd=5100.0,
        payment_status="billed_to_company",
        payment_reference="USAID-PO-2026-904",
    )

    # Ensure accommodation folio entries for stays that previously showed $0
    acc_specs = [
        ("ota_bk_9948102", "folio_chg_moreau_acc", "301", "personal", "paid_card", False, "STRIPE-KHE-301"),
        ("ota_walkin_7701", "folio_chg_obbo_acc", "112", "personal", "paid_card", False, "POS-WLK-7701"),
        ("ota_exp_9381023", "folio_chg_jenkins_acc", "204", "personal", "paid_card", False, "EXP-9381023"),
        ("ota_bk_90218734", "folio_chg_rostova_acc", "202", "personal", "pending", False, None),
        ("ota_bk_84920193", "folio_chg_thorne_acc", "207", "personal", "pending", False, None),
        ("ota_exp_4412098", "folio_chg_mendoza_acc", "208", "personal", "pending", False, None),
        ("ota_wa_5521", "folio_chg_nalule_acc", "205", "personal", "pending", False, None),
        ("ota_safari_staging_demo", "folio_chg_whitcombe_acc", "Suite 1", "master", "billed_to_company", True, "BWT-SAF-3301"),
        ("ota_jsr_direct_101", "folio_chg_jsr_ssem_acc", "102", "personal", "pending", False, None),
        ("ota_jsr_paper_102", "folio_chg_jsr_namono_acc", "105", "personal", "paid_momo", False, "MTN-JSR-102"),
    ]
    for sid, cid_chg, rm, ftype, pstat, rsup, pref in acc_specs:
        st = stays_by_id.get(sid) or await session.get(OtaBookingLogORM, sid)
        if not st or not st.payout_total_usd:
            continue
        await _ensure_folio_charge(
            charge_id=cid_chg,
            property_id=st.property_id,
            stay_ref=st.ota_confirmation_no or st.case_id or st.id,
            alt_ref=st.case_id,
            guest_name=st.guest_name,
            room_number=rm,
            folio_type=ftype,
            department="accommodation",
            billing_category="accommodation",
            description=f"{st.room_type_name or 'Room Stay'} ({st.ota_confirmation_no or sid})",
            amount_usd=float(st.payout_total_usd),
            payment_status=pstat,
            rate_suppressed=rsup,
            payment_reference=pref,
        )

    # Ensure 2 clean, non-404 live alerts linked to active KHotels stays
    clean_notifs = [
        {
            "id": "notif_khe_live_fb_01",
            "stay_ref": "stay_exp_9381023",
            "category": "ota_inbound",
            "severity": "high",
            "title": "Pre-Arrival F&B Request: Sarah Jenkins (EXP-9381023)",
            "message": "Sarah Jenkins checked into Room 204 and requested vegetarian breakfast options plus Lakeside BBQ confirmation.",
            "target_role": "Reservations Manager",
            "target_staff_email": "joram@khotels.ug",
            "dedup_key": "notif:khotels:stay_exp_9381023:fb",
        },
        {
            "id": "notif_khe_live_vip_02",
            "stay_ref": "stay_usaid_conf_2026",
            "category": "escalation",
            "severity": "critical",
            "title": "Tier 2 Group Block Review: Dr. Evelyn Mugabe (USAID-CONF-2026)",
            "message": "14-room USAID delegation arriving today; GM approval pending on 40% deposit vs conference terms.",
            "target_role": "General Manager",
            "target_staff_email": "kash@khotels.ug",
            "dedup_key": "notif:khotels:stay_usaid_conf_2026:gm",
        },
    ]
    for n in clean_notifs:
        if await session.get(HotelStaffNotificationORM, n["id"]) is None:
            session.add(
                HotelStaffNotificationORM(
                    id=n["id"],
                    property_id="prop_khotels_entebbe",
                    category=n["category"],
                    severity=n["severity"],
                    title=n["title"],
                    message=n["message"],
                    source_channel="concierge_ai",
                    stay_ref=n["stay_ref"],
                    target_role=n["target_role"],
                    target_staff_email=n["target_staff_email"],
                    is_read=False,
                    dedup_key=n["dedup_key"],
                    occurrence_count=1,
                    last_seen_at=now,
                    created_at=now - timedelta(minutes=6),
                )
            )

    return {
        "stays_updated": stays_updated,
        "flights_updated": flights_updated,
        "folio_charges_added": folio_added,
    }


async def _ensure_map_providers_and_models(
    session: AsyncSession, company_id: str, now: datetime
) -> dict[str, Any]:
    # 1. Tenant flags for immersive map, scenes, live contacts & memoir features
    tc = await session.get(TenantControlsORM, company_id)
    if tc is None:
        tc = TenantControlsORM(
            company_id=company_id,
            story_experience_enabled=True,
            map_3d_enabled=True,
            memoir_jobs_enabled=True,
            zaabu_post_trip_enabled=True,
            live_community_enabled=True,
            scene_publishing_enabled=True,
            updated_by="system_hygiene",
            updated_at=now,
        )
        session.add(tc)
    else:
        tc.story_experience_enabled = True
        tc.map_3d_enabled = True
        tc.memoir_jobs_enabled = True
        tc.zaabu_post_trip_enabled = True
        tc.live_community_enabled = True
        tc.scene_publishing_enabled = True

    # 2. Seed global map providers with 3D Cesium sources ordered ahead of 2D Leaflet fallback
    env_settings = get_settings()
    has_gmaps = bool(getattr(env_settings, "GOOGLE_MAPS_API_KEY", None))
    has_cesium_ion = bool(getattr(env_settings, "CESIUM_ION_ACCESS_TOKEN", None))
    has_mapbox = bool(getattr(env_settings, "MAPBOX_ACCESS_TOKEN", None))
    provider_specs = [
        ("map_prov_global_gmaps", "google-photoreal-direct", 1, has_gmaps, ["https://tile.googleapis.com/", "https://maps.googleapis.com/"]),
        ("map_prov_global_ion_gmaps", "google-photoreal-ion", 2, has_cesium_ion, ["https://api.cesium.com/"]),
        ("map_prov_global_ion_bing", "ion-bing-aerial", 3, has_cesium_ion, ["https://api.cesium.com/"]),
        ("map_prov_global_ion_labels", "ion-bing-labels", 4, has_cesium_ion, ["https://api.cesium.com/"]),
        ("map_prov_global_esri", "esri-satellite", 5, True, ["https://services.arcgisonline.com/", "https://server.arcgisonline.com/"]),
        ("map_prov_global_mapbox", "mapbox-globe", 6, has_mapbox, ["https://api.mapbox.com/"]),
        ("map_prov_global_mapbox_sat", "mapbox-satellite", 7, has_mapbox, ["https://api.mapbox.com/"]),
        ("map_prov_global_osm", "osm-standard", 8, True, ["https://tile.openstreetmap.org/"]),
        ("map_prov_global_offline_raster", "offline-raster", 9, True, []),
        ("map_prov_global_offline_story", "offline-story", 10, True, []),
    ]
    providers_upserted = 0
    for pid, provider_id, prec, is_enabled, endpoints in provider_specs:
        existing = (
            await session.execute(
                select(MapProviderConfigORM).where(
                    MapProviderConfigORM.scope == "global",
                    MapProviderConfigORM.tenant_id.is_(None),
                    MapProviderConfigORM.provider_id == provider_id,
                )
            )
        ).scalars().first()
        if existing is None:
            session.add(
                MapProviderConfigORM(
                    id=pid,
                    scope="global",
                    tenant_id=None,
                    provider_id=provider_id,
                    precedence=prec,
                    enabled=is_enabled,
                    approved_endpoints=endpoints,
                    entitlement_status="approved",
                    budget_config={},
                    config_revision=1,
                    updated_by="system_hygiene",
                    updated_at=now,
                )
            )
            providers_upserted += 1
        elif (
            existing.enabled != is_enabled
            or existing.entitlement_status != "approved"
            or existing.precedence != prec
            or existing.approved_endpoints != endpoints
        ):
            existing.enabled = is_enabled
            existing.entitlement_status = "approved"
            existing.precedence = prec
            existing.approved_endpoints = endpoints
            existing.config_revision = (existing.config_revision or 1) + 1
            providers_upserted += 1

    # 3. Ensure active, working Gemini model defaults in RuntimeSettings + in-memory cache.
    # On regional Vertex AI (e.g. projects/.../locations/us-central1), gemini-3.8/3.6/3.5
    # publisher models return 404 NOT_FOUND while gemini-2.5-flash and gemini-2.5-pro are live.
    vertex_regional = bool(
        env_settings.GOOGLE_GENAI_USE_VERTEXAI
        and (env_settings.GOOGLE_CLOUD_LOCATION or "us-central1").lower() != "global"
    )
    if vertex_regional:
        target_fast = env_settings.AGENT_MODEL_FAST or "gemini-2.5-flash"
        if target_fast.startswith(("gemini-2.0", "gemini-3.8", "gemini-3.6", "gemini-3.5")):
            target_fast = "gemini-2.5-flash"
        target_reasoning = env_settings.AGENT_MODEL_REASONING or "gemini-2.5-pro"
        if target_reasoning.startswith(("gemini-2.0", "gemini-3.8", "gemini-3.6", "gemini-3.5")):
            target_reasoning = "gemini-2.5-pro"
        unhealthy_prefixes = ("gemini-2.0", "gemini-3.8", "gemini-3.6", "gemini-3.5")
    else:
        target_fast = DEFAULT_FAST_MODEL
        target_reasoning = DEFAULT_REASONING_MODEL
        unhealthy_prefixes = ("gemini-2.0", "gemini-2.5")

    rt = await session.get(RuntimeSettingsORM, company_id)
    if rt is None:
        rt = RuntimeSettingsORM(
            company_id=company_id,
            agent_model_fast=target_fast,
            agent_model_reasoning=target_reasoning,
            updated_at=now,
        )
        session.add(rt)
    else:
        if not rt.agent_model_fast or rt.agent_model_fast.startswith(unhealthy_prefixes):
            rt.agent_model_fast = target_fast
        if not rt.agent_model_reasoning or rt.agent_model_reasoning.startswith(unhealthy_prefixes):
            rt.agent_model_reasoning = target_reasoning

    set_runtime_model_overrides(
        fast=rt.agent_model_fast,
        reasoning=rt.agent_model_reasoning,
    )
    return {
        "map_providers_upserted": providers_upserted,
        "effective_fast_model": rt.agent_model_fast,
        "effective_reasoning_model": rt.agent_model_reasoning,
    }


async def run_production_data_hygiene(
    session: AsyncSession,
    *,
    company_id: str = "default",
    media_storage: MediaStorage | None = None,
    artifact_storage: ArtifactStorage | None = None,
) -> dict[str, Any]:
    """Run full idempotent data cleanup, chronology alignment, & showcase repair."""
    now = datetime.now(timezone.utc)

    # Ensure both hotel properties are cleanly initialized first
    await ensure_hotel_seed_data(session, company_id, reset=False)

    safari_purged = await _purge_safari_orphans(session)
    hotel_purged = await _purge_hotel_test_records(session)
    josire_hk_pruned = await _isolate_josire_housekeeping(session)
    images_fixed = await _replace_blocked_images_in_db(session)
    hotel_reconciled = await _reconcile_hotel_chronology_and_folios(session, now)
    map_and_models = await _ensure_map_providers_and_models(session, company_id, now)
    await session.commit()

    safari_pipeline = await ensure_full_pipeline_showcase_cases(
        session,
        media_storage=media_storage,
        artifact_storage=artifact_storage,
        company_id=company_id,
        repair_existing=True,
    )
    from app.expedition_seed import ensure_signature_3d_expeditions

    signature_expeditions = await ensure_signature_3d_expeditions(
        session,
        company_id=company_id,
        media_storage=media_storage,
        artifact_storage=artifact_storage,
    )

    summary = {
        "status": "ok",
        "company_id": company_id,
        "safari_orphans_purged": safari_purged,
        "hotel_test_purged": hotel_purged,
        "josire_housekeeping_pruned": josire_hk_pruned,
        "blocked_image_refs_replaced": images_fixed,
        "hotel_reconciled": hotel_reconciled,
        "map_and_models": map_and_models,
        "safari_pipeline": safari_pipeline,
        "signature_expeditions": signature_expeditions,
    }
    logger.info("Production data hygiene completed: %s", summary)
    return summary
