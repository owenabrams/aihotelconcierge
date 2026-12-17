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
"""Pure-app idempotent seeding for signature 3D expeditions & Nepal-style replay scenes.

Populates the 5 signature 3D expedition journeys (`DEMO_EXPEDITION_SHOWCASE_IDS`:
Rwenzori Margherita Summit, Clara's Botanical Rwenzori Loop, Jinja White Nile Rafting,
Tanzania Great Migration, and Mount Elgon Caldera & Sipi Falls) plus published
Nepal-style camera shots (`JourneySceneORM` + `SceneDirectorService`) and active
`location_samples` / `location_sharing_scope="trackers"` so 3D Globe Replay Beats,
Trail Flyby Cruise, and Contacts work out of the box in Docker/Render production.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Sequence
from datetime import date, datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.artifacts import ArtifactStorage, get_artifact_storage
from app.adapters.media import MediaStorage, get_media_storage
from app.checklist import build_checklist_for_package
from app.db import CaseRepository
from app.live_safari import LiveSafariManager
from app.map_repository import MapRepository
from app.map_schema import SceneDraftCreate, SceneShotSpec
from app.map_models import JourneySceneORM, LocationSampleORM
from app.memoir import generate_memoir
from app.road_network import JINJA_NILE_CORRIDORS, snap_to_road_network
from app.scenes.service import SceneDirectorService
from app.settings import get_settings, resolve_public_asset_url
from app.showcase_seed import (
    SHOWCASE_IN_TRIP_ID,
    SHOWCASE_POST_TRIP_ID,
    _find_landing_asset,
)
from app.state_schema import (
    BookingLodgeSnapshot,
    BookingSnapshot,
    CaseEvent,
    CaseEventORM,
    ChecklistItem,
    ClientProfile,
    ExtraChargeRecord,
    ItineraryDaySnapshot,
    PaymentRecord,
    ProposalRecord,
    SafariCase,
    SafariJourneyStep,
    SightingPhoto,
    SightingRecord,
    TripBriefRecord,
    TripPreferences,
)

logger = logging.getLogger(__name__)

# Minimal valid 1x1 lossless WebP fallback for stripped unit-test environments
_FALLBACK_WEBP_BYTES = (
    b"RIFF$\x00\x00\x00WEBPVP8L\x17\x00\x00\x00/\x00\x00\x00\x10\x07\x90\x00"
    b"\x01\x01\x01\x01\xfe\xff\xff\x01\x00\x00"
)

# ---------------------------------------------------------------------------
# Authentic Expedition Coordinate Spines
# ---------------------------------------------------------------------------

RWENZORI_BREADCRUMBS: list[dict[str, Any]] = [
    {"lat": 0.3486, "lng": 30.0250, "label": "01 · Nyakalengija RMS Basecamp (1,615m)"},
    {"lat": 0.3502, "lng": 30.0120, "label": "Mubuku River Valley Trailhead"},
    {"lat": 0.3520, "lng": 29.9980, "label": "Montane Forest Lower Reach"},
    {"lat": 0.3540, "lng": 29.9880, "label": "02 · Kurt Shafer Bridge (2,050m)"},
    {"lat": 0.3562, "lng": 29.9760, "label": "Mahoma Ridge Bamboo Switchbacks"},
    {"lat": 0.3595, "lng": 29.9650, "label": "03 · Nyabitaba Alpine Hut (2,651m)"},
    {"lat": 0.3620, "lng": 29.9550, "label": "Mubuku River Suspension Bridge #2"},
    {"lat": 0.3645, "lng": 29.9470, "label": "Heather & Moss Forest Zone"},
    {"lat": 0.3660, "lng": 29.9400, "label": "Guy Yeoman Junction Trail"},
    {"lat": 0.3690, "lng": 29.9320, "label": "Nyamuleju Rock Shelter (3,300m)"},
    {"lat": 0.3720, "lng": 29.9240, "label": "Giant Heather Forest"},
    {"lat": 0.3750, "lng": 29.9150, "label": "04 · Lower Bigo Bog & John Matte Hut (3,505m)"},
    {"lat": 0.3770, "lng": 29.9070, "label": "Lower Bigo Bog Boardwalks"},
    {"lat": 0.3785, "lng": 29.9010, "label": "Upper Bigo Bog Stream Crossing"},
    {"lat": 0.3792, "lng": 29.8970, "label": "Bujuku Valley Glacial Moraine"},
    {"lat": 0.3800, "lng": 29.8920, "label": "05 · Lake Bujuku Alpine Cirque (3,920m)"},
    {"lat": 0.3812, "lng": 29.8880, "label": "Lake Bujuku North Shore"},
    {"lat": 0.3820, "lng": 29.8850, "label": "Bujuku Alpine Hut (3,962m)"},
    {"lat": 0.3828, "lng": 29.8820, "label": "Scott Elliot Pass Junction"},
    {"lat": 0.3835, "lng": 29.8800, "label": "Elena Glacier Moraine Ramp"},
    {"lat": 0.3840, "lng": 29.8780, "label": "06 · Elena Glacier High Camp (4,541m)"},
    {"lat": 0.3846, "lng": 29.8760, "label": "Stanley Plateau Ice Field Entry (4,750m)"},
    {"lat": 0.3850, "lng": 29.8745, "label": "07 · Margherita Glacier Fixed Ropes (4,850m)"},
    {"lat": 0.3855, "lng": 29.8719, "label": "08 · Margherita Peak Summit (5,109m)"},
]

CLARA_RWENZORI_BREADCRUMBS: list[dict[str, float]] = [
    {"lat": 0.3486, "lng": 30.0250},
    {"lat": 0.3518, "lng": 30.0085},
    {"lat": 0.3540, "lng": 29.9880},
    {"lat": 0.3595, "lng": 29.9650},
    {"lat": 0.3665, "lng": 29.9420},
    {"lat": 0.3712, "lng": 29.9275},
    {"lat": 0.3750, "lng": 29.9150},
    {"lat": 0.3788, "lng": 29.8985},
    {"lat": 0.3822, "lng": 29.9035},
    {"lat": 0.3834, "lng": 29.8960},
    {"lat": 0.3802, "lng": 29.8920},
    {"lat": 0.3818, "lng": 29.8885},
]

SERENGETI_BREADCRUMBS: list[dict[str, float]] = [
    {"lat": -3.3670, "lng": 36.6830},
    {"lat": -3.6100, "lng": 36.3400},
    {"lat": -3.8500, "lng": 36.0000},
    {"lat": -3.5950, "lng": 35.8300},
    {"lat": -3.3400, "lng": 35.6600},
    {"lat": -3.2000, "lng": 35.4800},
    {"lat": -3.2160, "lng": 35.5340},
    {"lat": -2.9900, "lng": 35.3500},
    {"lat": -2.8350, "lng": 34.9950},
    {"lat": -2.5500, "lng": 34.7800},
    {"lat": -2.4500, "lng": 34.9000},
    {"lat": -2.4400, "lng": 34.8250},
    {"lat": -2.2500, "lng": 34.8500},
    {"lat": -1.8500, "lng": 35.0500},
    {"lat": -1.6800, "lng": 35.0800},
    {"lat": -1.5500, "lng": 35.0500},
]

MOUNT_ELGON_TRAIL: list[tuple[float, float]] = [
    (1.0784, 34.1755),
    (1.1368, 34.2175),
    (1.1952, 34.2595),
    (1.2682, 34.3119),
    (1.3412, 34.3644),
    (1.3231, 34.3882),
    (1.3050, 34.4120),
    (1.2640, 34.4453),
    (1.2230, 34.4787),
    (1.1820, 34.5120),
    (1.1515, 34.5270),
    (1.1210, 34.5420),
]


def _url(path: str) -> str:
    return resolve_public_asset_url(path) or path


def _load_asset_bytes(filename: str) -> bytes:
    data = _find_landing_asset(filename)
    return data if data is not None else _FALLBACK_WEBP_BYTES


def _distribute_trail_timestamps(
    raw_points: Sequence[Any],
    travel_date: date,
    duration_days: int,
    now: datetime,
    *,
    accuracy_m: float = 4.0,
    coord_format: str = "lonlat",
) -> list[dict[str, Any]]:
    start_dt = datetime(travel_date.year, travel_date.month, travel_date.day, 7, 30, tzinfo=timezone.utc)
    end_date = travel_date + timedelta(days=max(duration_days - 1, 0))
    raw_end = datetime(end_date.year, end_date.month, end_date.day, 17, 30, tzinfo=timezone.utc)
    end_dt = min(raw_end, now - timedelta(minutes=5))
    if end_dt <= start_dt:
        end_dt = start_dt + timedelta(hours=max(2, duration_days * 4))
    total_secs = max(60.0, (end_dt - start_dt).total_seconds())
    n = max(len(raw_points), 1)
    result: list[dict[str, Any]] = []
    for idx, pt in enumerate(raw_points):
        if coord_format == "dict":
            lat, lng = float(pt["lat"]), float(pt["lng"])
        elif coord_format == "latlng":
            lat, lng = float(pt[0]), float(pt[1])
        else:
            lng, lat = float(pt[0]), float(pt[1])
        frac = (idx / (n - 1)) if n > 1 else 0.0
        ts = start_dt + timedelta(seconds=total_secs * frac)
        result.append({"lat": lat, "lng": lng, "accuracy_m": accuracy_m, "ts": ts.isoformat()})
    return result


def _parse_utc(ts_val: Any) -> datetime:
    """Parse an ISO timestamp into a timezone-aware UTC `datetime` for Postgres/asyncpg."""
    dt = datetime.fromisoformat(str(ts_val).replace("Z", "+00:00"))
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


async def _ensure_location_samples_and_events(
    session: AsyncSession,
    repo: CaseRepository,
    case: SafariCase,
    prefix: str,
) -> list[CaseEvent]:
    """Ensure `location_samples` and matching `CaseEvent`s exist for `case`."""
    count_res = await session.execute(
        text("SELECT COUNT(*) FROM location_samples WHERE case_id = :cid"),
        {"cid": case.id},
    )
    sample_count = int(count_res.scalar() or 0)
    existing_events = await repo.list_events(case.id)

    if sample_count == 0 and case.location_trail:
        now = datetime.now(timezone.utc)
        expires_at = now + timedelta(days=30)
        first_ts = _parse_utc(case.location_trail[0]["ts"])
        if not any(ev.kind == "location_sharing_toggled" for ev in existing_events):
            ev_toggle = CaseEvent(
                case_id=case.id,
                kind="location_sharing_toggled",
                actor="client",
                payload={"enabled": True},
                ts=first_ts - timedelta(seconds=15),
            )
            await repo.append_event(case.id, ev_toggle)
            existing_events.append(ev_toggle)

        has_loc_events = any(ev.kind == "location_update" for ev in existing_events)
        event_step = max(1, len(case.location_trail) // 28)
        for idx, pt in enumerate(case.location_trail):
            t_ev = _parse_utc(pt["ts"])
            session.add(
                LocationSampleORM(
                    id=str(uuid.uuid4()),
                    case_id=case.id,
                    sample_id=f"{prefix}-{idx:04d}-{uuid.uuid4().hex[:6]}",
                    participant_ref="client-device",
                    source="own_gps",
                    lat=float(pt["lat"]),
                    lng=float(pt["lng"]),
                    accuracy_m=float(pt.get("accuracy_m") or 4.0),
                    captured_at=t_ev,
                    received_at=t_ev,
                    expires_at=expires_at,
                    created_at=t_ev,
                )
            )
            if not has_loc_events and (idx % event_step == 0 or idx == len(case.location_trail) - 1):
                ev_pt = CaseEvent(
                    case_id=case.id,
                    kind="location_update",
                    actor="client",
                    payload={
                        "lat": float(pt["lat"]),
                        "lng": float(pt["lng"]),
                        "accuracy_m": float(pt.get("accuracy_m") or 4.0),
                        "ts": t_ev.isoformat(),
                    },
                    ts=t_ev,
                )
                await repo.append_event(case.id, ev_pt)
                existing_events.append(ev_pt)
        await session.flush()
    return existing_events


async def _ensure_published_scene_and_replay(
    session: AsyncSession,
    map_repo: MapRepository,
    case: SafariCase,
    events: list[CaseEvent],
    *,
    company_id: str,
    scene_key: str,
    scene_title: str,
    shots_specs: list[SceneShotSpec],
) -> bool:
    """Idempotently ensure both a published `JourneyScene` and `JourneyReplay` exist."""
    changed = False
    existing_scene = (
        await session.execute(
            select(JourneySceneORM).where(
                JourneySceneORM.case_id == case.id,
                JourneySceneORM.scene_key == scene_key,
            )
        )
    ).scalars().first()
    if existing_scene is None:
        draft = await map_repo.create_scene_draft(
            case_id=case.id,
            tenant_id=company_id,
            body=SceneDraftCreate(
                scene_key=scene_key,
                title=scene_title,
                source_revision="rev-1",
                audience="community",
                config={"default_terrain": "ellipsoid", "default_preset": "natural"},
                shots=shots_specs,
            ),
            actor="system_seed",
        )
        await map_repo.scene_action(draft.id, action="review", expected_revision=1, actor="system_seed")
        await map_repo.scene_action(draft.id, action="publish", expected_revision=2, actor="system_seed")
        changed = True
    elif existing_scene.status != "published":
        if existing_scene.status == "draft":
            await map_repo.scene_action(
                existing_scene.id, action="review", expected_revision=existing_scene.revision, actor="system_seed"
            )
            await map_repo.scene_action(
                existing_scene.id, action="publish", expected_revision=existing_scene.revision, actor="system_seed"
            )
        elif existing_scene.status == "in_review":
            await map_repo.scene_action(
                existing_scene.id, action="publish", expected_revision=existing_scene.revision, actor="system_seed"
            )
        changed = True

    scene_settings = get_settings().model_copy(update={"SCENES_ENABLED": True, "SCENE_PUBLISHING_ENABLED": True})
    director = SceneDirectorService(session, settings=scene_settings)
    replay, _ = await director.authorize(case, events)
    if replay.status != "published":
        await director.publish(replay.id)
        changed = True
    return changed


def _build_itinerary_days(
    day_specs: list[tuple[int, str, str, BookingLodgeSnapshot, list[str]]],
    start_date: date,
) -> list[ItineraryDaySnapshot]:
    return [
        ItineraryDaySnapshot(
            day_number=day_no,
            date=(start_date + timedelta(days=day_no - 1)).isoformat(),
            headline=headline,
            location=location,
            description=desc,
            meals=meals,
            lodge=lodge,
        )
        for day_no, headline, location, lodge, meals, desc in day_specs
    ]


def _checklist_from_package(package_dict: dict[str, Any]) -> list[ChecklistItem]:
    items = build_checklist_for_package(package_dict)
    now = datetime.now(timezone.utc) - timedelta(days=5)
    for item in items:
        item.status = "done"
        item.updated_at = now
        item.updated_by = "system_seed"
    return items


_SIGHTING_FILE_MAP: dict[str, str] = {
    "sighting-rw_s_01": "mbale-wanale-ridge.webp",
    "sighting-rw_s_02": "rwenzori-trail-sun.webp",
    "sighting-rw_s_03": "rwenzori-boardwalk.webp",
    "sighting-rw_s_04": "rwenzori-giant-lobelia.webp",
    "sighting-rw_s_05": "rwenzori-lake.webp",
    "sighting-rw_s_06": "rwenzori-glacier.webp",
    "sighting-rw_s_07": "summit-clouds.webp",
    "sighting-rw_s_08": "summit-group.webp",
    "sighting-rw_s_09_clara": "rwenzori-lake.webp",
    "sighting-clara_s_01": "sipi-falls-cascade.webp",
    "sighting-clara_s_02": "rwenzori-boardwalk.webp",
    "sighting-clara_s_03": "rwenzori-giant-lobelia.webp",
    "sighting-clara_s_04": "rwenzori-lake.webp",
    "sighting-clara_s_05_alistair": "rwenzori-glacier.webp",
    "sighting-jn_s_01": "nile-rafting.webp",
    "sighting-jn_s_02": "nile-rafting.webp",
    "sighting-jn_s_03": "lake-bunyonyi.webp",
    "sighting-jn_s_04": "dancer.webp",
    "sighting-jn_s_05": "lake-bunyonyi.webp",
    "sighting-tz_s_01": "crater-lake.webp",
    "sighting-tz_s_02": "desert-elephants.webp",
    "sighting-tz_s_03": "zebra-plains.webp",
    "sighting-tz_s_04": "balloon-canopy.webp",
    "sighting-tz_s_05": "migration-crossing.webp",
    "sighting-el_s_01": "mbale-wanale-ridge.webp",
    "sighting-el_s_02": "sipi-falls-cascade.webp",
    "sighting-el_s_03": "rwenzori-boardwalk.webp",
    "sighting-el_s_04": "rwenzori-giant-lobelia.webp",
    "sighting-el_s_05": "summit-group.webp",
}


async def _seed_case_media(
    case: SafariCase,
    media_storage: MediaStorage,
) -> None:
    for sighting in case.sightings:
        if sighting.photo is None:
            continue
        aid = sighting.photo.artifact_id
        fname = _SIGHTING_FILE_MAP.get(aid)
        if not fname:
            continue
        found = False
        try:
            existing_bytes, _ = await media_storage.get(case.id, aid)
            found = bool(existing_bytes)
        except FileNotFoundError:
            found = False
        except Exception:
            found = False
        if not found:
            await media_storage.put(case.id, aid, _load_asset_bytes(fname), "image/webp")


async def _reconcile_showcase_sightings(
    existing: SafariCase,
    candidate: SafariCase,
    media_storage: MediaStorage,
) -> bool:
    """Repair missing sighting photos, generic duplicate slugs & missing elevations on live showcase cases."""
    changed = False
    cand_by_id = {s.id: s for s in candidate.sightings}
    for s in existing.sightings:
        cand = cand_by_id.get(s.id)
        if cand is None:
            continue
        if cand.species_slugs and (
            not s.species_slugs
            or s.species_slugs in (["grade_5_rapid"], ["elgon_caldera"], ["summit_push"])
        ):
            if s.species_slugs != cand.species_slugs:
                s.species_slugs = list(cand.species_slugs)
                changed = True
        if existing.id == "case_jinja_nile_rafting_extreme":
            slug_key = (s.species_slugs or [None])[0]
            cand_by_slug = {
                (cs.species_slugs or [None])[0]: cs for cs in candidate.sightings
            }
            if slug_key and slug_key in cand_by_slug and s.captured_at != cand_by_slug[slug_key].captured_at:
                s.captured_at = cand_by_slug[slug_key].captured_at
                changed = True
        if s.elevation_m is None and cand.elevation_m is not None:
            s.elevation_m = cand.elevation_m
            changed = True
        if cand.photo is not None:
            cand_aid = cand.photo.artifact_id
            fname = _SIGHTING_FILE_MAP.get(cand_aid)
            if s.photo is None or s.photo.artifact_id != cand_aid:
                s.photo = cand.photo
                changed = True
            if fname:
                try:
                    existing_bytes, _ = await media_storage.get(existing.id, cand_aid)
                    has_file = bool(existing_bytes)
                except Exception:
                    has_file = False
                if not has_file:
                    await media_storage.put(existing.id, cand_aid, _load_asset_bytes(fname), "image/webp")
    if existing.id in ("case_tz_migration_2026", "case_jinja_nile_rafting_extreme") and candidate.location_trail:
        if len(existing.location_trail or []) != len(candidate.location_trail):
            existing.location_trail = list(candidate.location_trail)
            changed = True
    await _seed_case_media(existing, media_storage)
    return changed


async def _build_rwenzori_margherita_case(
    company_id: str, now: datetime, media_storage: MediaStorage
) -> tuple[SafariCase, list[SceneShotSpec], str, str]:
    case_id = "case_rwenzori_margherita_summit"
    travel_date = (now - timedelta(days=7)).date()
    trail = _distribute_trail_timestamps(
        RWENZORI_BREADCRUMBS, travel_date, 8, now, accuracy_m=3.0, coord_format="dict"
    )
    lodges = [
        BookingLodgeSnapshot(id="rwenzori-nyakalengija", name="Nyakalengija Basecamp Lodge", park="Rwenzori Mountains NP", country="Uganda", nights=1, lat=0.3486, lng=30.0250, hero_image_url=_url("/client/landing/rwenzori-trail-sun-800.webp")),
        BookingLodgeSnapshot(id="rwenzori-nyabitaba-hut", name="Nyabitaba Alpine Hut (2,651m)", park="Rwenzori Mountains NP", country="Uganda", nights=1, lat=0.3595, lng=29.9650, hero_image_url=_url("/client/landing/rwenzori-boardwalk-800.webp")),
        BookingLodgeSnapshot(id="rwenzori-john-matte-hut", name="John Matte Hut (3,505m)", park="Rwenzori Mountains NP", country="Uganda", nights=2, lat=0.3750, lng=29.9150, hero_image_url=_url("/client/landing/rwenzori-giant-lobelia-800.webp")),
        BookingLodgeSnapshot(id="rwenzori-bujuku-hut", name="Bujuku Alpine Hut (3,962m)", park="Rwenzori Mountains NP", country="Uganda", nights=1, lat=0.3820, lng=29.8850, hero_image_url=_url("/client/landing/rwenzori-lake-800.webp")),
        BookingLodgeSnapshot(id="rwenzori-elena-hut", name="Elena Glacier High Camp (4,541m)", park="Rwenzori Mountains NP", country="Uganda", nights=2, lat=0.3840, lng=29.8780, hero_image_url=_url("/client/landing/rwenzori-glacier-800.webp")),
    ]
    specs = [
        ("01 - Nyakalengija RMS Basecamp (1,615m)", 0.3486, 30.0250, "Day 1: Equipment weighing below the sunlit Portal Peaks at Mubuku gateway.", "mbale-wanale-ridge.webp", 7, "milestone", "guide", 1615.0, ["hut_arrival"]),
        ("02 - Kurt Shafer Bridge & Montane Forest", 0.3540, 29.9880, "Day 2: Crossing the Mahoma confluence past blue monkeys and giant tree ferns.", "rwenzori-trail-sun.webp", 6, "fauna", "guide", 2150.0, ["blue_monkey"]),
        ("03 - Nyabitaba Ridge & Bamboo Clouds (2,651m)", 0.3595, 29.9650, "Day 3: Climbing above Nyabitaba into mossy heather draped with glowing Usnea lichen.", "rwenzori-boardwalk.webp", 5, "flora", "guide", 2651.0, ["usnea_lichen", "heather_moss"]),
        ("04 - Lower Bigo Bog & Giant Lobelias (3,505m)", 0.3750, 29.9150, "Day 4: Tracing timber boardwalks through prehistoric giant groundsels in Bigo Bog.", "rwenzori-giant-lobelia.webp", 4, "flora", "guide", 3505.0, ["giant_lobelia", "giant_groundsel"]),
        ("05 - Lake Bujuku Glacial Cirque (3,920m)", 0.3800, 29.8920, "Day 5: Glacial reflections of Mount Baker and Mount Speke over still alpine waters.", "rwenzori-lake.webp", 3, "milestone", "guide", 3920.0, ["glacial_tarn"]),
        ("06 - Elena Glacier High Camp (4,541m)", 0.3840, 29.8780, "Day 6: Afternoon crampon and ice-axe briefing beside the Elena glacier.", "rwenzori-glacier.webp", 2, "milestone", "trail_pulse", 4541.0, ["elena_glacier_camp"]),
        ("07 - Stanley Plateau Ice Field (4,850m)", 0.3850, 29.8745, "Day 7: Pre-dawn roped traverse across crisp snowfields beneath breaking pink sky.", "summit-clouds.webp", 1, "milestone", "trail_pulse", 4850.0, ["stanley_plateau"]),
        ("08 - Margherita Peak Summit (5,109m)", 0.3855, 29.8719, "Day 8: Standing atop Uganda's highest glacial peak overlooking Congo and the Rift Valley.", "summit-group.webp", 0, "milestone", "trail_pulse", 5109.0, ["margherita_summit"]),
    ]
    sightings: list[SightingRecord] = []
    for idx, (_title, lat, lng, note, fname, days_ago, m_kind, v_scope, elev_m, slugs) in enumerate(specs, start=1):
        sid = f"rw_s_{idx:02d}"
        aid = f"sighting-{sid}"
        data = _load_asset_bytes(fname)
        await media_storage.put(case_id, aid, data, "image/webp")
        sightings.append(
            SightingRecord(
                id=sid,
                captured_at=(now - timedelta(days=days_ago, hours=1)).isoformat(),
                note=note,
                lat=lat,
                lng=lng,
                accuracy_m=3.0,
                photo=SightingPhoto(artifact_id=aid, content_type="image/webp", size_bytes=len(data)),
                moment_kind=m_kind,
                visibility_scope=v_scope,
                elevation_m=elev_m,
                species_slugs=slugs,
                tags=["tracker_shared"] if v_scope == "trail_pulse" else [],
                provenance="Rwenzori Central Circuit",
                location_source="client_gps",
                location_precision="exact",
                location_consent=True,
                media_consent=True,
                moderation_status="approved",
            )
        )
    clara_meet_data = _load_asset_bytes("rwenzori-lake.webp")
    await media_storage.put(case_id, "sighting-rw_s_09_clara", clara_meet_data, "image/webp")
    sightings.append(
        SightingRecord(
            id="rw_s_09_clara",
            captured_at=(now - timedelta(days=3) + timedelta(hours=3)).isoformat(),
            note="Shared ginger tea and glacier weather notes at Bujuku Hut with botanist Clara Lindqvist and Guide Samuel.",
            lat=0.3802,
            lng=29.8920,
            accuracy_m=5.0,
            photo=SightingPhoto(artifact_id="sighting-rw_s_09_clara", content_type="image/webp", size_bytes=len(clara_meet_data)),
            moment_kind="person_met",
            visibility_scope="private",
            person_name="Clara Lindqvist & Guide Samuel",
            person_role="fellow_traveler",
            encounter_case_id="case_rwenzori_clara_botanical",
            elevation_m=3920.0,
            species_slugs=[],
            tags=["person_met", "role:fellow_traveler"],
            provenance="Bujuku Hut (3,920m)",
            location_source="client_gps",
            location_precision="exact",
            location_consent=True,
            media_consent=True,
            moderation_status="approved",
        )
    )
    itinerary = [
        ItineraryDaySnapshot(day_number=1, date=travel_date.isoformat(), headline="Nyakalengija Basecamp (1,615m)", location="Rwenzori NP", description="Equipment weighing and briefing below Portal Peaks.", meals=["Lunch", "Dinner"], lodge=lodges[0]),
        ItineraryDaySnapshot(day_number=2, date=(travel_date + timedelta(days=1)).isoformat(), headline="Nyabitaba Ridge (2,651m)", location="Rwenzori NP", description="Montane forest climb past Kurt Shafer Bridge.", meals=["Breakfast", "Lunch", "Dinner"], lodge=lodges[1]),
        ItineraryDaySnapshot(day_number=3, date=(travel_date + timedelta(days=2)).isoformat(), headline="John Matte Camp (3,505m)", location="Rwenzori NP", description="Cross roaring Mubuku glacial streams and heather ridges.", meals=["Breakfast", "Lunch", "Dinner"], lodge=lodges[2]),
        ItineraryDaySnapshot(day_number=4, date=(travel_date + timedelta(days=3)).isoformat(), headline="Lower Bigo Bog Acclimatization", location="Rwenzori NP", description="Giant lobelias and prehistoric groundsels boardwalk trek.", meals=["Breakfast", "Lunch", "Dinner"], lodge=lodges[2]),
        ItineraryDaySnapshot(day_number=5, date=(travel_date + timedelta(days=4)).isoformat(), headline="Lake Bujuku Cirque (3,962m)", location="Rwenzori NP", description="Alpine amphitheatre framed by Mount Baker & Mount Speke.", meals=["Breakfast", "Lunch", "Dinner"], lodge=lodges[3]),
        ItineraryDaySnapshot(day_number=6, date=(travel_date + timedelta(days=5)).isoformat(), headline="Elena Glacier High Camp (4,541m)", location="Rwenzori NP", description="Granite scramble and crampon briefing at the snowline.", meals=["Breakfast", "Lunch", "Dinner"], lodge=lodges[4]),
        ItineraryDaySnapshot(day_number=7, date=(travel_date + timedelta(days=6)).isoformat(), headline="Margherita Peak Summit (5,109m)", location="Rwenzori NP", description="Pre-dawn roped traverse across Stanley Plateau glaciers.", meals=["Breakfast", "Summit Rations", "Dinner"], lodge=lodges[4]),
        ItineraryDaySnapshot(day_number=8, date=(travel_date + timedelta(days=7)).isoformat(), headline="Descent to Nyakalengija", location="Rwenzori NP", description="Celebrate completion back in the Mubuku valley foothills.", meals=["Breakfast", "Lunch"], lodge=lodges[0]),
    ]
    token = "rwenzori_summit_token_2026"
    hero = _url("/client/landing/rwenzori-glacier-800.webp")
    booking = BookingSnapshot(
        proposal_version=1,
        package_id="ug-rwenzori-margherita-summit-8d",
        package_name="Rwenzori Mountains of the Moon: Margherita Peak Summit",
        price_usd=8450.0,
        duration_days=8,
        itinerary=itinerary,
        lodges=lodges,
        hero_image_url=hero,
    )
    prop = ProposalRecord(
        version=1,
        package_id="ug-rwenzori-margherita-summit-8d",
        price_usd=8450.0,
        html_artifact_id=f"proposal-{case_id}-v1",
        token=token,
        created_at=now - timedelta(days=50),
        assigned_specialist="Sarah Namukasa",
        hero_image_url=hero,
        booking_snapshot=booking,
        delivery_status="sent",
    )
    dep = PaymentRecord(
        id=f"pay_{case_id}_dep",
        checkout_session_id=f"cs_{case_id}_dep",
        amount=int(round(8450.0 * 0.30 * 100)),
        currency="USD",
        paid_at=now - timedelta(days=45),
        event_id=f"evt_{case_id}_dep",
        provider="stripe",
        status="confirmed",
        kind="deposit",
    )
    bal = PaymentRecord(
        id=f"pay_{case_id}_bal",
        checkout_session_id=f"manual:{case_id}_bal",
        amount=int(round(8450.0 * 0.70 * 100)),
        currency="USD",
        paid_at=now - timedelta(days=20),
        event_id=f"evt_{case_id}_bal",
        provider="manual",
        status="confirmed",
        kind="balance",
        payment_method="bank_transfer",
        reference="WIRE-RWZ-2026-884",
    )
    case = SafariCase(
        id=case_id,
        user_id=f"user_{case_id}",
        company_id=company_id,
        current_step=SafariJourneyStep.IN_TRIP,
        trip_started_at=now - timedelta(days=7),
        client=ClientProfile(
            name="Dr. Alistair & Elena Mountaineering Expedition",
            email="rwenzori@alpinists.example.com",
            phone="+256 772 554 321",
            country="United Kingdom",
        ),
        preferences=TripPreferences(
            party_size=2,
            budget_usd=18500,
            travel_month="jul",
            interests=["mountaineering", "margherita peak", "glacier"],
            duration_days=8,
            travel_date=travel_date,
        ),
        proposals=[prop],
        booking=booking,
        payment=bal,
        payments=[dep, bal],
        extra_charges=[
            ExtraChargeRecord(
                id="chg_rw_emergency_porter",
                category="gear_porter",
                title="Emergency High-Altitude Porter & Crampon Rental",
                description="Extra summit support porter and technical crampons at Elena Camp",
                amount_cents=28000,
                currency="USD",
                incurred_at=now - timedelta(hours=18),
                stage="IN_TRIP",
                added_by="ops@bigtensafaris.com",
                status="open",
            )
        ],
        checklist=_checklist_from_package({"parks": ["Rwenzori Mountains National Park"], "duration_days": 8}),
        trip_brief=TripBriefRecord(
            version=1,
            html_artifact_id="trip-brief-v1",
            summary="8-day Central Circuit alpine expedition ascending to 5,109m Margherita Peak.",
            as_of=now,
            generated_at=now - timedelta(days=8),
        ),
        sightings=sightings,
        location_trail=trail,
        location_sharing_enabled=True,
        location_sharing_scope="trackers",
        step_entered_at=now - timedelta(days=7),
        created_at=now - timedelta(days=50),
        updated_at=now,
    )
    shots = [
        SceneShotSpec(ordinal=1, kind="overview", title="Mountains of the Moon Orbital Overview", caption="Ascending view from Nyakalengija up the Mubuku and Bujuku valleys.", duration_ms=4500, camera_intent={"height": 7500.0, "heading": 275.0, "pitch": -35.0, "altitude_basis": "authored"}, layer_intent={"recorded-route": True, "sightings": True}),
        SceneShotSpec(ordinal=2, kind="journey_segment", title="Bigo Bog & Heather Valley Glide", caption="Cruising above alpine boardwalks toward Lake Bujuku.", duration_ms=4400, camera_intent={"height": 4200.0, "heading": 295.0, "pitch": -28.0, "altitude_basis": "authored"}, layer_intent={"recorded-route": True, "sightings": True}),
        SceneShotSpec(ordinal=3, kind="sighting", title="Lake Bujuku & Stanley Glacier Face", caption="Direct approach over Elena Camp toward the glacial snowline.", duration_ms=5200, camera_intent={"height": 4500.0, "heading": 285.0, "pitch": -25.0, "altitude_basis": "authored"}, layer_intent={"sightings": True}),
        SceneShotSpec(ordinal=4, kind="reflection", title="Margherita Peak 5,109m Summit Orbit", caption="360-degree summit orbit over the Equatorial glaciers of Rwenzori.", duration_ms=5200, camera_intent={"height": 5400.0, "heading": 260.0, "pitch": -24.0, "altitude_basis": "authored"}, layer_intent={"recorded-route": True, "sightings": True}),
    ]
    return case, shots, "rwenzori-margherita-ascent-flyover", "Rwenzori Margherita Summit 3D Ascent"


async def _build_rwenzori_clara_case(
    company_id: str, now: datetime, media_storage: MediaStorage
) -> tuple[SafariCase, list[SceneShotSpec], str, str]:
    case_id = "case_rwenzori_clara_botanical"
    travel_date = (now - timedelta(days=5)).date()
    trail = _distribute_trail_timestamps(
        CLARA_RWENZORI_BREADCRUMBS, travel_date, 6, now, accuracy_m=3.2, coord_format="dict"
    )
    lodge = BookingLodgeSnapshot(
        id="rwenzori-bujuku-hut",
        name="Bujuku Botanical Basecamp",
        park="Rwenzori Mountains NP",
        country="Uganda",
        nights=6,
        lat=0.3802,
        lng=29.8920,
        hero_image_url=_url("/client/landing/rwenzori-giant-lobelia-800.webp"),
    )
    specs = [
        (0.3552, 29.9830, "Day 2: Endemic Ruwenzori Turaco flashing crimson wings in the bamboo zone.", "sipi-falls-cascade.webp", 4, "fauna", "trail_pulse", 2420.0, ["ruwenzori_turaco"], "Mahoma Bamboo Zone"),
        (0.3601, 29.9635, "Day 3: Cloud-soaked tree heather draped in Usnea lichen along Nyabitaba Ridge.", "rwenzori-boardwalk.webp", 3, "flora", "guide", 2980.0, ["usnea_lichen"], "Nyabitaba Ridge (2,980m)"),
        (0.3822, 29.9035, "Day 5: Sculptural giant lobelias mirrored in upper Irene Lakes tarn.", "rwenzori-giant-lobelia.webp", 1, "flora", "trail_pulse", 3890.0, ["giant_lobelia"], "Irene Lakes Botanical Loop"),
        (0.3818, 29.8885, "Day 6: Evening Bakonzo mountain trail song echoing off Mount Baker cliffs.", "rwenzori-lake.webp", 0, "culture_audio", "guide", 3960.0, ["bakonzo_song"], "Upper Bujuku Spur"),
    ]
    sightings: list[SightingRecord] = []
    for idx, (lat, lng, note, fname, days_ago, m_kind, v_scope, elev_m, slugs, prov) in enumerate(specs, start=1):
        sid = f"clara_s_{idx:02d}"
        aid = f"sighting-{sid}"
        data = _load_asset_bytes(fname)
        await media_storage.put(case_id, aid, data, "image/webp")
        sightings.append(
            SightingRecord(
                id=sid,
                captured_at=(now - timedelta(days=days_ago, hours=2)).isoformat(),
                note=note,
                lat=lat,
                lng=lng,
                accuracy_m=3.2,
                photo=SightingPhoto(artifact_id=aid, content_type="image/webp", size_bytes=len(data)),
                moment_kind=m_kind,
                visibility_scope=v_scope,
                elevation_m=elev_m,
                species_slugs=slugs,
                tags=["tracker_shared"] if v_scope == "trail_pulse" else [],
                provenance=prov,
                location_source="client_gps",
                location_precision="exact",
                location_consent=True,
                media_consent=True,
                moderation_status="approved",
            )
        )
    clara_aid = "sighting-clara_s_05_alistair"
    clara_photo_bytes = _load_asset_bytes("rwenzori-glacier.webp")
    await media_storage.put(case_id, clara_aid, clara_photo_bytes, "image/webp")
    sightings.append(
        SightingRecord(
            id="clara_s_05_alistair",
            captured_at=(now - timedelta(days=1) + timedelta(hours=1)).isoformat(),
            note="Crossed paths at Bujuku Hut hearth with Dr. Alistair & Elena over ginger tea.",
            lat=0.3802,
            lng=29.8920,
            accuracy_m=5.0,
            photo=SightingPhoto(artifact_id=clara_aid, content_type="image/webp", size_bytes=len(clara_photo_bytes)),
            moment_kind="person_met",
            visibility_scope="private",
            person_name="Dr. Alistair & Elena",
            person_role="fellow_traveler",
            encounter_case_id="case_rwenzori_margherita_summit",
            elevation_m=3920.0,
            species_slugs=[],
            tags=["person_met", "role:fellow_traveler"],
            provenance="Bujuku Hut (3,920m)",
            location_source="client_gps",
            location_precision="exact",
            location_consent=True,
            media_consent=True,
            moderation_status="approved",
        )
    )
    hero = _url("/client/landing/rwenzori-giant-lobelia-800.webp")
    booking = BookingSnapshot(
        proposal_version=1,
        package_id="ug-rwenzori-margherita-summit-8d",
        package_name="Rwenzori Botanical Trek & Irene Lakes Detour",
        price_usd=6400.0,
        duration_days=8,
        itinerary=[
            ItineraryDaySnapshot(day_number=1, date=travel_date.isoformat(), headline="Mubuku Forest Botanical Entry", location="Rwenzori NP", description="Botanical specimen survey across lower Mubuku.", meals=["Lunch", "Dinner"], lodge=lodge),
        ],
        lodges=[lodge],
        hero_image_url=hero,
    )
    prop = ProposalRecord(
        version=1,
        package_id="ug-rwenzori-margherita-summit-8d",
        price_usd=6400.0,
        html_artifact_id=f"proposal-{case_id}-v1",
        token="rwenzori_clara_token_2026",
        created_at=now - timedelta(days=45),
        assigned_specialist="Sarah Namukasa",
        hero_image_url=hero,
        booking_snapshot=booking,
        delivery_status="sent",
    )
    dep = PaymentRecord(
        id=f"pay_{case_id}_dep",
        checkout_session_id=f"cs_{case_id}_dep",
        amount=192000,
        currency="USD",
        paid_at=now - timedelta(days=40),
        event_id=f"evt_{case_id}_dep",
        provider="stripe",
        status="confirmed",
        kind="deposit",
    )
    case = SafariCase(
        id=case_id,
        user_id=f"user_{case_id}",
        company_id=company_id,
        current_step=SafariJourneyStep.IN_TRIP,
        trip_started_at=now - timedelta(days=5),
        client=ClientProfile(name="Clara Lindqvist", email="clara.lindqvist@botanical.example.com", phone="+46 70 442 8810", country="Sweden"),
        preferences=TripPreferences(party_size=1, budget_usd=9800, travel_month="jul", interests=["alpine flora", "giant lobelia", "rwenzori"], duration_days=8, travel_date=travel_date),
        proposals=[prop],
        booking=booking,
        payment=dep,
        payments=[dep],
        checklist=_checklist_from_package({"parks": ["Rwenzori Mountains National Park"], "duration_days": 8}),
        sightings=sightings,
        location_trail=trail,
        location_sharing_enabled=True,
        location_sharing_scope="trackers",
        step_entered_at=now - timedelta(days=5),
        created_at=now - timedelta(days=45),
        updated_at=now,
    )
    shots = [
        SceneShotSpec(ordinal=1, kind="overview", title="Mubuku Forest to Irene Lakes Corridor", caption="Clara's botanical route diverging east from the Central Circuit spine.", duration_ms=4400, camera_intent={"height": 6800.0, "heading": 290.0, "pitch": -34.0, "altitude_basis": "authored"}, layer_intent={"recorded-route": True, "sightings": True}),
        SceneShotSpec(ordinal=2, kind="journey_segment", title="Irene Lakes Giant Lobelia Detour", caption="Off-spine botanical valley loop at 3,890m elevation.", duration_ms=5000, camera_intent={"height": 3600.0, "heading": 245.0, "pitch": -25.0, "altitude_basis": "authored"}, layer_intent={"recorded-route": True, "sightings": True}),
        SceneShotSpec(ordinal=3, kind="reflection", title="Bujuku Hut Encounter Above Lake Bujuku", caption="Evening hearth meetup with Guide Samuel and Dr. Alistair & Elena.", duration_ms=4800, camera_intent={"height": 3900.0, "heading": 265.0, "pitch": -22.0, "altitude_basis": "authored"}, layer_intent={"recorded-route": True, "sightings": True}),
    ]
    return case, shots, "rwenzori-clara-botanical-3d", "Rwenzori Botanical Loop & Irene Lakes 3D Journey"


async def _build_jinja_rafting_case(
    company_id: str, now: datetime, media_storage: MediaStorage
) -> tuple[SafariCase, list[SceneShotSpec], str, str]:
    case_id = "case_jinja_nile_rafting_extreme"
    travel_date = (now - timedelta(days=1)).date()
    snapped = snap_to_road_network([(p[0], p[1]) for p in JINJA_NILE_CORRIDORS[0]], region="jinja_nile")
    trail = _distribute_trail_timestamps(snapped, travel_date, 2, now, accuracy_m=3.0, coord_format="lonlat")
    lodge1 = BookingLodgeSnapshot(id="lodge-explorers-river-camp", name="Explorers River Camp", park="Upper Victoria Nile Reserve", country="Uganda", nights=1, lat=0.4841, lng=33.1636, hero_image_url=_url("/client/landing/nile-rafting-800.webp"))
    lodge2 = BookingLodgeSnapshot(id="lodge-wildwaters-island", name="Lemala Wildwaters Reserve", park="Upper Victoria Nile Reserve", country="Uganda", nights=1, lat=0.5950, lng=33.0530, hero_image_url=_url("/client/landing/lake-bunyonyi-800.webp"))
    day1 = datetime(travel_date.year, travel_date.month, travel_date.day, 7, 30, tzinfo=timezone.utc)
    day2 = min(datetime(now.year, now.month, now.day, 9, 0, tzinfo=timezone.utc), now - timedelta(hours=3))
    specs = [
        (0.4220, 33.1950, "Day 1 Dawn: Source of the Nile launch weaving past papyrus bird islands at Lake Victoria's outlet.", "lake-bunyonyi.webp", day1, "flora", "guide", ["source_of_the_nile"]),
        (0.4841, 33.1636, "Day 1 Morning: Breakfast overlooking Bujagali rapids before helmet fitting with Africa's top river crew.", "nile-rafting.webp", day1 + timedelta(hours=1), "milestone", "guide", ["bujagali_launch_camp"]),
        (0.5450, 33.0880, "Day 1 Midday: Launching over Overtime's famous 4-meter Grade 5 stepped waterfall drop in white spray.", "nile-rafting.webp", day1 + timedelta(hours=3), "milestone", "trail_pulse", ["overtime_grade_5_drop"]),
        (0.5750, 33.0645, "Day 2 Morning: Navigating the roaring 5-meter hydraulic pillow of Itanda Falls (The Bad Place).", "lake-bunyonyi.webp", day2 - timedelta(hours=2), "milestone", "trail_pulse", ["itanda_falls_bad_place"]),
        (0.6170, 33.0505, "Day 2 Afternoon: Traditional riverbank celebration and sunset media review above Bujagali gorge.", "dancer.webp", day2, "culture_audio", "guide", ["nile_riverbank_camp"]),
    ]
    sightings: list[SightingRecord] = []
    for idx, (lat, lng, note, fname, cap_dt, m_kind, v_scope, slugs) in enumerate(specs, start=1):
        sid = f"jn_s_{idx:02d}"
        aid = f"sighting-{sid}"
        data = _load_asset_bytes(fname)
        await media_storage.put(case_id, aid, data, "image/webp")
        sightings.append(
            SightingRecord(
                id=sid,
                captured_at=cap_dt.isoformat(),
                note=note,
                lat=lat,
                lng=lng,
                accuracy_m=3.0,
                elevation_m=1135.0,
                photo=SightingPhoto(artifact_id=aid, content_type="image/webp", size_bytes=len(data)),
                moment_kind=m_kind,
                visibility_scope=v_scope,
                species_slugs=slugs,
                tags=["tracker_shared"] if v_scope == "trail_pulse" else [],
                provenance="Upper Victoria Nile Corridor",
                location_source="client_gps",
                location_precision="exact",
                location_consent=True,
                media_consent=True,
                moderation_status="approved",
            )
        )
    hero = _url("/client/landing/nile-rafting-800.webp")
    booking = BookingSnapshot(
        proposal_version=1,
        package_id="ug-jinja-nile-rafting-2d",
        package_name="Nile River Explorers: Grade 5 White Water Rafting",
        price_usd=580.0,
        duration_days=2,
        itinerary=[
            ItineraryDaySnapshot(day_number=1, date=travel_date.isoformat(), headline="Overtime Drop & Itanda Falls (Grade 5)", location="Jinja Nile", description="Full-day whitewater descent through Grade 5 rapids.", meals=["Breakfast", "River Feast", "Dinner"], lodge=lodge1),
            ItineraryDaySnapshot(day_number=2, date=(travel_date + timedelta(days=1)).isoformat(), headline="Source of the Nile & Island Eddies", location="Jinja Nile", description="Boat cruise around papyrus bird sanctuaries.", meals=["Breakfast", "Lunch"], lodge=lodge2),
        ],
        lodges=[lodge1, lodge2],
        hero_image_url=hero,
    )
    prop = ProposalRecord(
        version=1,
        package_id="ug-jinja-nile-rafting-2d",
        price_usd=580.0,
        html_artifact_id=f"proposal-{case_id}-v1",
        token="jinja_rafting_token_2026",
        created_at=now - timedelta(days=20),
        assigned_specialist="Sarah Namukasa",
        hero_image_url=hero,
        booking_snapshot=booking,
        delivery_status="sent",
    )
    pay = PaymentRecord(
        id=f"pay_{case_id}_dep",
        checkout_session_id=f"cs_{case_id}_dep",
        amount=int(round(580.0 * 0.30 * 100)),
        currency="USD",
        paid_at=now - timedelta(days=14),
        event_id=f"evt_{case_id}_dep",
        provider="manual",
        payment_method="mobile_money",
        reference="MOMO-NILE-2026",
        status="confirmed",
    )
    case = SafariCase(
        id=case_id,
        user_id=f"user_{case_id}",
        company_id=company_id,
        current_step=SafariJourneyStep.IN_TRIP,
        trip_started_at=day1 - timedelta(hours=1),
        client=ClientProfile(name="Dr. Julian & Sarah Vance", email="vance.expeditions@adventures.example.com", phone="+256 772 100 200", country="Uganda"),
        preferences=TripPreferences(party_size=4, budget_usd=2600, travel_month="jul", interests=["white water rafting", "itanda falls", "jinja"], duration_days=2, travel_date=travel_date),
        proposals=[prop],
        booking=booking,
        payment=pay,
        payments=[pay],
        checklist=_checklist_from_package({"parks": ["Upper Victoria Nile Reserve"], "duration_days": 2}),
        sightings=sightings,
        location_trail=trail,
        location_sharing_enabled=True,
        location_sharing_scope="trackers",
        step_entered_at=day1 - timedelta(hours=1),
        created_at=now - timedelta(days=20),
        updated_at=now,
    )
    shots = [
        SceneShotSpec(ordinal=1, kind="overview", title="Explorers River Camp at Bujagali", caption="Morning safety briefing above the Upper Victoria Nile rapids.", duration_ms=4800, camera_intent={"height": 1480.0, "heading": 345.0, "pitch": -26.0, "altitude_basis": "authored"}, layer_intent={"recorded-route": True, "sightings": True}),
        SceneShotSpec(ordinal=2, kind="journey_segment", title="Overtime (Grade 5 Stepped Drop)", caption="Descending into Overtime's 4-meter stepped waterfall drop.", duration_ms=5200, camera_intent={"height": 1320.0, "heading": 335.0, "pitch": -28.0, "altitude_basis": "authored"}, layer_intent={"recorded-route": True, "sightings": True}),
        SceneShotSpec(ordinal=3, kind="sighting", title="Itanda Falls & The Bad Place", caption="Dramatic Grade 5 hydraulic hole below sacred cataracts.", duration_ms=5600, camera_intent={"height": 1280.0, "heading": 340.0, "pitch": -30.0, "altitude_basis": "authored"}, layer_intent={"sightings": True}),
        SceneShotSpec(ordinal=4, kind="reflection", title="Bujagali Camp Sunset Over the Nile", caption="Evening deck panorama looking north down the river corridor.", duration_ms=4800, camera_intent={"height": 1240.0, "heading": 355.0, "pitch": -24.0, "altitude_basis": "authored"}, layer_intent={"recorded-route": True, "sightings": True}),
    ]
    return case, shots, "jinja-nile-explorers-rafting-flyover", "Nile River Explorers: Grade 5 Rafting 3D Flyover"


async def _build_tanzania_migration_case(
    company_id: str, now: datetime, media_storage: MediaStorage
) -> tuple[SafariCase, list[SceneShotSpec], str, str]:
    case_id = "case_tz_migration_2026"
    travel_date = (now - timedelta(days=8)).date()
    snapped = snap_to_road_network([(p["lat"], p["lng"]) for p in SERENGETI_BREADCRUMBS], region="tanzania")
    trail = _distribute_trail_timestamps(snapped, travel_date, 9, now, accuracy_m=4.0, coord_format="lonlat")
    lodge1 = BookingLodgeSnapshot(id="ngorongoro-serena", name="Ngorongoro Serena Safari Lodge", park="Ngorongoro Crater", country="Tanzania", nights=2, lat=-3.2040, lng=35.4890, hero_image_url=_url("/client/landing/crater-lake-800.webp"))
    lodge2 = BookingLodgeSnapshot(id="serengeti-serena", name="Serengeti Serena Safari Lodge", park="Serengeti", country="Tanzania", nights=3, lat=-2.4120, lng=34.7650, hero_image_url=_url("/client/landing/lion-pride-800.webp"))
    specs = [
        ("Arusha Coffee Estate & Blue Monkeys", -3.3670, 36.6830, "Day 1: Bourbon arabica estate walk under Mount Meru.", "crater-lake.webp", 8, "flora", "guide"),
        ("Tarangire Elephant Herds", -3.8500, 36.0000, "Day 2: Seventy elephants descending red silt riverbanks under baobabs.", "desert-elephants.webp", 7, "fauna", "guide"),
        ("Ngorongoro Black Rhino Sanctuary", -3.2160, 35.5340, "Day 4: Critically endangered black rhino near pink flamingos on Lake Magadi.", "zebra-plains.webp", 5, "fauna", "trail_pulse"),
        ("Seronera Hot Air Balloon Dawn Flight", -2.4500, 34.9000, "Day 7: Silent sunrise drift over waking Serengeti plains.", "balloon-canopy.webp", 2, "milestone", "trail_pulse"),
        ("Mara River Wildebeest Crossing", -1.5500, 35.0500, "Day 8: Thousands of wildebeest surging across Mara River at Kogatende.", "migration-crossing.webp", 0, "milestone", "trail_pulse"),
    ]
    sightings: list[SightingRecord] = []
    for idx, (slug, lat, lng, note, fname, days_ago, m_kind, v_scope) in enumerate(specs, start=1):
        sid = f"tz_s_{idx:02d}"
        aid = f"sighting-{sid}"
        data = _load_asset_bytes(fname)
        await media_storage.put(case_id, aid, data, "image/webp")
        is_rhino = idx == 3
        sightings.append(
            SightingRecord(
                id=sid,
                captured_at=(now - timedelta(days=days_ago, hours=2)).isoformat(),
                note=note,
                lat=lat,
                lng=lng,
                accuracy_m=3.8,
                photo=SightingPhoto(artifact_id=aid, content_type="image/webp", size_bytes=len(data)),
                moment_kind=m_kind,
                visibility_scope=v_scope,
                species_slugs=["rhino"] if is_rhino else [slug],
                tags=["tracker_shared", "sensitive_species_sector_only"] if is_rhino else ["tracker_shared"],
                provenance="Northern Tanzania Circuit",
                location_source="client_gps",
                location_precision="sector_only" if is_rhino else "exact",
                location_consent=True,
                media_consent=True,
                moderation_status="approved",
            )
        )
    hero = _url("/client/landing/migration-crossing-800.webp")
    booking = BookingSnapshot(
        proposal_version=1,
        package_id="tz-northern-circuit-luxury-9d",
        package_name="Tanzania Great Migration & Serengeti Balloon Explorer",
        price_usd=11900.0,
        duration_days=9,
        itinerary=[
            ItineraryDaySnapshot(day_number=1, date=travel_date.isoformat(), headline="Arusha to Ngorongoro & Serengeti", location="Serengeti NP", description="Nine-day Northern Circuit tracking the Great Migration.", meals=["Lunch", "Dinner"], lodge=lodge1),
        ],
        lodges=[lodge1, lodge2],
        hero_image_url=hero,
    )
    prop = ProposalRecord(
        version=1,
        package_id="tz-northern-circuit-luxury-9d",
        price_usd=11900.0,
        html_artifact_id=f"proposal-{case_id}-v1",
        token="7d8f303869a52bdb10c2147e1ad0902c",
        created_at=now - timedelta(days=30),
        assigned_specialist="Sarah Namukasa",
        hero_image_url=hero,
        booking_snapshot=booking,
        delivery_status="sent",
    )
    pay = PaymentRecord(
        id=f"pay_{case_id}_dep",
        checkout_session_id=f"cs_{case_id}_dep",
        amount=int(round(11900.0 * 0.30 * 100)),
        currency="USD",
        paid_at=now - timedelta(days=25),
        event_id=f"evt_{case_id}_dep",
        provider="stripe",
        status="confirmed",
    )
    case = SafariCase(
        id=case_id,
        user_id=f"user_{case_id}",
        company_id=company_id,
        current_step=SafariJourneyStep.IN_TRIP,
        trip_started_at=now - timedelta(days=8),
        client=ClientProfile(name="Tariq & Yasmin Mansoor", email="delivered+tariq@resend.dev", phone="+255 784 123 456", country="United Arab Emirates"),
        preferences=TripPreferences(party_size=2, budget_usd=21000, travel_month="jul", interests=["great migration", "hot air balloon", "luxury camps"], duration_days=9, travel_date=travel_date),
        proposals=[prop],
        booking=booking,
        payment=pay,
        payments=[pay],
        checklist=_checklist_from_package({"parks": ["Serengeti", "Ngorongoro Crater"], "duration_days": 9}),
        sightings=sightings,
        location_trail=trail,
        location_sharing_enabled=True,
        location_sharing_scope="trackers",
        step_entered_at=now - timedelta(days=8),
        created_at=now - timedelta(days=30),
        updated_at=now,
    )
    shots = [
        SceneShotSpec(ordinal=1, kind="overview", title="Arusha to Mara River Grand Corridor", caption="Orbital arc from Tarangire across Ngorongoro rim into Serengeti.", duration_ms=4800, camera_intent={"height": 95000.0, "heading": 325.0, "pitch": -36.0, "altitude_basis": "authored"}, layer_intent={"recorded-route": True, "sightings": True}),
        SceneShotSpec(ordinal=2, kind="journey_segment", title="Ngorongoro Rim & Caldera Floor", caption="Sweeping descent along the ancient volcanic amphitheatre wall.", duration_ms=4500, camera_intent={"height": 3400.0, "heading": 310.0, "pitch": -28.0, "altitude_basis": "authored"}, layer_intent={"recorded-route": True, "sightings": True}),
        SceneShotSpec(ordinal=3, kind="sighting", title="Seronera Hot Air Balloon Glide", caption="Morning flight trajectory above Moru Kopjes and cheetah plains.", duration_ms=5200, camera_intent={"height": 2200.0, "heading": 350.0, "pitch": -22.0, "altitude_basis": "authored"}, layer_intent={"sightings": True}),
        SceneShotSpec(ordinal=4, kind="reflection", title="Kogatende Mara River Ford", caption="Final river crossing overlook across Northern Serengeti.", duration_ms=5000, camera_intent={"height": 1800.0, "heading": 10.0, "pitch": -24.0, "altitude_basis": "authored"}, layer_intent={"recorded-route": True, "sightings": True}),
    ]
    return case, shots, "tanzania-migration-3d-flyover", "Tanzania Great Migration & Balloon 3D Flyover"


async def _build_elgon_caldera_case(
    company_id: str, now: datetime, media_storage: MediaStorage
) -> tuple[SafariCase, list[SceneShotSpec], str, str]:
    case_id = "case_studio_ea6f090d"
    travel_date = (now - timedelta(days=5)).date()
    trail = _distribute_trail_timestamps(MOUNT_ELGON_TRAIL, travel_date, 5, now, accuracy_m=3.5, coord_format="latlng")
    lodge = BookingLodgeSnapshot(id="elgon-sipi-falls-lodge", name="Sipi Falls Rim Sanctuary", park="Mount Elgon National Park", country="Uganda", nights=5, lat=1.3412, lng=34.3644, hero_image_url=_url("/client/landing/sipi-falls-cascade-800.webp"))
    specs = [
        (1.0784, 34.1755, "Day 1: Expedition briefing in Mbale foothills beneath Wanale Ridge.", "mbale-wanale-ridge.webp", 5, 1140.0, ["mbale_wanale_base"]),
        (1.3412, 34.3644, "Day 2: Misty 100-meter Sipi waterfall gorge framed by Arabica coffee slopes.", "sipi-falls-cascade.webp", 4, 1775.0, ["sipi_falls_cascade"]),
        (1.3050, 34.4120, "Day 3: Ascending through giant bamboo and Podocarpus rainforest canopy.", "rwenzori-boardwalk.webp", 3, 2050.0, ["kapkwai_bamboo_ridge"]),
        (1.1820, 34.5120, "Day 4: Starlit moorland camp surrounded by Afro-alpine lobelias at Mude Cave.", "rwenzori-giant-lobelia.webp", 2, 3500.0, ["mude_cave_camp"]),
        (1.1210, 34.5420, "Day 5: Dawn summit overlooking the 40-sq-km Mount Elgon volcanic caldera from Wagagai (4,321m).", "summit-group.webp", 1, 4321.0, ["wagagai_caldera_summit"]),
    ]
    sightings: list[SightingRecord] = []
    for idx, (lat, lng, note, fname, days_ago, elev_m, slugs) in enumerate(specs, start=1):
        sid = f"el_s_{idx:02d}"
        aid = f"sighting-{sid}"
        data = _load_asset_bytes(fname)
        await media_storage.put(case_id, aid, data, "image/webp")
        sightings.append(
            SightingRecord(
                id=sid,
                captured_at=(now - timedelta(days=days_ago, hours=2)).isoformat(),
                note=note,
                lat=lat,
                lng=lng,
                accuracy_m=3.5,
                elevation_m=elev_m,
                photo=SightingPhoto(artifact_id=aid, content_type="image/webp", size_bytes=len(data)),
                moment_kind="milestone",
                visibility_scope="trail_pulse",
                species_slugs=slugs,
                tags=["tracker_shared"],
                provenance="Mount Elgon National Park",
                location_source="client_gps",
                location_precision="exact",
                location_consent=True,
                media_consent=True,
                moderation_status="approved",
            )
        )
    hero = _url("/client/landing/sipi-falls-cascade-800.webp")
    booking = BookingSnapshot(
        proposal_version=1,
        package_id="ug-mount-elgon-sipi-trek-5d",
        package_name="Mount Elgon Caldera & Sipi Falls Trek",
        price_usd=3250.0,
        duration_days=5,
        itinerary=[
            ItineraryDaySnapshot(day_number=1, date=travel_date.isoformat(), headline="Sipi Falls to Wagagai Peak (4,321m)", location="Mount Elgon NP", description="5-day Sipi cascade & caldera summit circuit.", meals=["Breakfast", "Lunch", "Dinner"], lodge=lodge),
        ],
        lodges=[lodge],
        hero_image_url=hero,
    )
    prop = ProposalRecord(
        version=1,
        package_id="ug-mount-elgon-sipi-trek-5d",
        price_usd=3250.0,
        html_artifact_id=f"proposal-{case_id}-v1",
        token="mount_elgon_sipi_token_2026",
        created_at=now - timedelta(days=25),
        assigned_specialist="Sarah Namukasa",
        hero_image_url=hero,
        booking_snapshot=booking,
        delivery_status="sent",
    )
    pay = PaymentRecord(
        id=f"pay_{case_id}_dep",
        checkout_session_id=f"cs_{case_id}_dep",
        amount=325000,
        currency="USD",
        paid_at=now - timedelta(days=15),
        event_id=f"evt_{case_id}_dep",
        provider="stripe",
        status="confirmed",
    )
    case = SafariCase(
        id=case_id,
        user_id=f"user_{case_id}",
        company_id=company_id,
        current_step=SafariJourneyStep.POST_TRIP,
        trip_started_at=now - timedelta(days=5),
        trip_ended_at=now - timedelta(hours=6),
        client=ClientProfile(name="Sarah & Liam Explorer", email="sarah.liam.elgon@example.com", phone="+256 782 410 889", country="Uganda"),
        preferences=TripPreferences(party_size=2, budget_usd=6800, travel_month="jul", interests=["sipi falls", "mount elgon", "caldera trekking"], duration_days=5, travel_date=travel_date),
        proposals=[prop],
        booking=booking,
        payment=pay,
        payments=[pay],
        checklist=_checklist_from_package({"parks": ["Mount Elgon National Park"], "duration_days": 5}),
        sightings=sightings,
        location_trail=trail,
        location_sharing_enabled=True,
        location_sharing_scope="trackers",
        step_entered_at=now - timedelta(hours=6),
        created_at=now - timedelta(days=25),
        updated_at=now,
    )
    shots = [
        SceneShotSpec(ordinal=1, kind="overview", title="Mbale to Wagagai Caldera Overview", caption="Aerial vista from Sipi Falls waterfalls up to Mount Elgon's crater rim.", duration_ms=4500, camera_intent={"height": 38000.0, "heading": 85.0, "pitch": -35.0, "altitude_basis": "authored"}, layer_intent={"recorded-route": True, "sightings": True}),
        SceneShotSpec(ordinal=2, kind="journey_segment", title="Sipi Falls & Kapkwai Forest Ascent", caption="Climbing across triple waterfall ridges into bamboo cloud forest.", duration_ms=4500, camera_intent={"height": 3400.0, "heading": 115.0, "pitch": -25.0, "altitude_basis": "authored"}, layer_intent={"recorded-route": True, "sightings": True}),
        SceneShotSpec(ordinal=3, kind="sighting", title="Mude Cave Alpine Moorland", caption="Approaching the lobelia-dotted slopes below the summit crest.", duration_ms=4800, camera_intent={"height": 4200.0, "heading": 135.0, "pitch": -24.0, "altitude_basis": "authored"}, layer_intent={"sightings": True}),
        SceneShotSpec(ordinal=4, kind="reflection", title="Wagagai Peak 4,321m Caldera Panorama", caption="Summit hold overlooking East Africa's largest volcanic caldera.", duration_ms=5200, camera_intent={"height": 4900.0, "heading": 200.0, "pitch": -22.0, "altitude_basis": "authored"}, layer_intent={"recorded-route": True, "sightings": True}),
    ]
    return case, shots, "mount-elgon-sipi-3d-flyover", "Mount Elgon Caldera & Sipi Falls Trek 3D Flyover"


async def ensure_signature_3d_expeditions(
    session: AsyncSession,
    *,
    company_id: str = "default",
    media_storage: MediaStorage | None = None,
    artifact_storage: ArtifactStorage | None = None,
) -> dict[str, Any]:
    """Idempotently ensure all 5 signature 3D expeditions & flagship Nepal scenes/contacts exist."""
    now = datetime.now(timezone.utc)
    repo = CaseRepository(session)
    manager = LiveSafariManager(repo=repo)
    map_repo = MapRepository(session)
    resolved_media = media_storage or get_media_storage(get_settings())
    _ = artifact_storage or get_artifact_storage(get_settings())

    builders = (
        ("gps-rw", _build_rwenzori_margherita_case),
        ("gps-clara", _build_rwenzori_clara_case),
        ("gps-jinja", _build_jinja_rafting_case),
        ("gps-tz", _build_tanzania_migration_case),
        ("gps-elgon", _build_elgon_caldera_case),
    )

    seeded: list[str] = []
    scenes_published: list[str] = []

    for prefix, builder in builders:
        candidate, shots, scene_key, scene_title = await builder(company_id, now, resolved_media)
        existing = await repo.get(candidate.id)
        if existing is None:
            await repo.create(candidate)
            if candidate.current_step == SafariJourneyStep.POST_TRIP:
                try:
                    await session.flush()
                    memoir_id = await generate_memoir(candidate, manager, session)
                    if memoir_id:
                        candidate.memoir_artifact_id = memoir_id
                        candidate.memoir_version = 1
                        candidate.memoir_generated_at = now
                        await repo.save(candidate)
                except Exception as exc:
                    logger.warning("Memoir generation skipped for %s: %s", candidate.id, exc)
            seeded.append(candidate.id)
            active_case = candidate
        else:
            active_case = existing
            changed = await _reconcile_showcase_sightings(active_case, candidate, resolved_media)
            if not active_case.location_sharing_enabled or active_case.location_sharing_scope != "trackers":
                active_case.location_sharing_enabled = True
                active_case.location_sharing_scope = "trackers"
                changed = True
            if changed:
                await repo.save(active_case)

        events = await _ensure_location_samples_and_events(session, repo, active_case, prefix)
        if await _ensure_published_scene_and_replay(
            session,
            map_repo,
            active_case,
            events,
            company_id=company_id,
            scene_key=scene_key,
            scene_title=scene_title,
            shots_specs=shots,
        ):
            scenes_published.append(active_case.id)

    # Also ensure flagship IN_TRIP & POST_TRIP cases have active Contacts sharing + Nepal scenes
    flagship_configs = [
        (
            SHOWCASE_IN_TRIP_ID,
            "gps-ug",
            "uganda-gorilla-circuit-flyover",
            "Uganda Gorilla & Savannah 3D Flyover",
            [
                SceneShotSpec(ordinal=1, kind="overview", title="Entebbe to Bwindi Albertine Rift", caption="Orbital view from Lake Victoria across Queen Elizabeth craters to Bwindi mist.", duration_ms=4800, camera_intent={"height": 68000.0, "heading": 245.0, "pitch": -34.0, "altitude_basis": "authored"}, layer_intent={"recorded-route": True, "sightings": True}),
                SceneShotSpec(ordinal=2, kind="journey_segment", title="Kazinga Channel & Ishasha Corridor", caption="Low-altitude glide over hippo pods and fig-tree lion savannah.", duration_ms=4600, camera_intent={"height": 3400.0, "heading": 210.0, "pitch": -26.0, "altitude_basis": "authored"}, layer_intent={"recorded-route": True, "sightings": True}),
                SceneShotSpec(ordinal=3, kind="sighting", title="Rushaga Silverback Bamboo Sanctuary", caption="Canopy approach over habituated mountain gorilla territory.", duration_ms=5000, camera_intent={"height": 2600.0, "heading": 190.0, "pitch": -24.0, "altitude_basis": "authored"}, layer_intent={"sightings": True}),
                SceneShotSpec(ordinal=4, kind="reflection", title="Lake Bunyonyi Terraced Dawn", caption="Calm island-studded finale overlooking terraced Kigezi hills.", duration_ms=4800, camera_intent={"height": 2400.0, "heading": 165.0, "pitch": -22.0, "altitude_basis": "authored"}, layer_intent={"recorded-route": True, "sightings": True}),
            ],
        ),
        (
            SHOWCASE_POST_TRIP_ID,
            "gps-sofia",
            "sofia-bwindi-memoir-flyover",
            "Bwindi Gorilla Memoir 3D Replay",
            [
                SceneShotSpec(ordinal=1, kind="overview", title="Mihingo to Buhoma Circuit Overview", caption="Complete retrospective arc of Sofia Rossi's Uganda journey.", duration_ms=4600, camera_intent={"height": 58000.0, "heading": 240.0, "pitch": -34.0, "altitude_basis": "authored"}, layer_intent={"recorded-route": True, "sightings": True}),
                SceneShotSpec(ordinal=2, kind="sighting", title="Buhoma Silverback Trailhead", caption="Hovering above the dense misty ridge of Bwindi Impenetrable Forest.", duration_ms=5000, camera_intent={"height": 2500.0, "heading": 215.0, "pitch": -24.0, "altitude_basis": "authored"}, layer_intent={"sightings": True}),
            ],
        ),
    ]
    for cid, prefix, s_key, s_title, shots in flagship_configs:
        fc = await repo.get(cid)
        if fc is None:
            continue
        if fc.current_step == SafariJourneyStep.IN_TRIP and (not fc.location_sharing_enabled or fc.location_sharing_scope != "trackers"):
            fc.location_sharing_enabled = True
            fc.location_sharing_scope = "trackers"
            await repo.save(fc)
        fev = await _ensure_location_samples_and_events(session, repo, fc, prefix)
        if await _ensure_published_scene_and_replay(
            session,
            map_repo,
            fc,
            fev,
            company_id=company_id,
            scene_key=s_key,
            scene_title=s_title,
            shots_specs=shots,
        ):
            scenes_published.append(fc.id)

    await session.commit()
    return {
        "expeditions_seeded": seeded,
        "scenes_published": scenes_published,
    }
