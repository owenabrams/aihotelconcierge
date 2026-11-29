"""Seed rich, cohesive safari map data, realistic curved trails, and Nepal-style flyover keyframes.

Updates the active testing case (a69ca2b5583943ad8591446b23c439bf) and seeds
a complementary Tanzania Great Migration & Serengeti Hot Air Balloon case.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import uuid
from datetime import datetime, timezone, timedelta
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

if "DATABASE_URL" not in os.environ and os.environ.get("FORCE_POSTGRES") != "1":
    os.environ["DATABASE_URL"] = "sqlite+aiosqlite:///./safari_cases.db"

from sqlalchemy import text

from app.db import session_scope, CaseRepository
from app.map_repository import MapRepository
from app.map_schema import SceneDraftCreate, SceneShotSpec
from app.live_safari import make_proposal_token
from app.adapters.media import get_media_storage
from app.settings import get_settings
from app.scenes.service import SceneDirectorService
from app.road_network import snap_to_road_network
from app.state_schema import (
    CaseEvent,
    SafariCase,
    SafariJourneyStep,
    ProposalRecord,
    ClientProfile,
    TripPreferences,
    SightingRecord,
    SightingPhoto,
    BookingLodgeSnapshot,
    BookingSnapshot,
)

ACTIVE_CASE_ID = "a69ca2b5583943ad8591446b23c439bf"
COMPANY_ID = "default"

# ---------------------------------------------------------------------------
# Fine-grained Uganda Gorilla Circuit trail coordinates (22 points)
# ---------------------------------------------------------------------------
UGANDA_BREADCRUMBS = [
    {"lat": 0.0442, "lng": 32.4435, "label": "Entebbe International Airport"},
    {"lat": 0.1380, "lng": 32.2000, "label": "Mpigi Transit Waypoint"},
    {"lat": 0.0000, "lng": 31.9800, "label": "Equator Monument Crossing"},
    {"lat": -0.3410, "lng": 31.7380, "label": "Masaka Historical Gateway"},
    {"lat": -0.4850, "lng": 31.2200, "label": "Lyantonde Acacia Plains"},
    {"lat": -0.6200, "lng": 30.9450, "label": "Mihingo Lodge Salt Lick Point"},
    {"lat": -0.6333, "lng": 30.9500, "label": "Lake Mburo National Park Entrance"},
    {"lat": -0.6070, "lng": 30.6540, "label": "Mbarara Transit Crossroads"},
    {"lat": -0.5400, "lng": 30.1800, "label": "Bushenyi Terraced Tea Plantations"},
    {"lat": -0.3900, "lng": 30.1000, "label": "Kalinzu Central Forest Reserve"},
    {"lat": -0.1600, "lng": 30.0800, "label": "Queen Elizabeth North Kyambura Gorge"},
    {"lat": -0.1980, "lng": 29.9880, "label": "Kazinga Channel Boat Launch"},
    {"lat": -0.2500, "lng": 29.9200, "label": "Mweya Peninsula Viewpoint"},
    {"lat": -0.3800, "lng": 29.8500, "label": "Edward Flats Wildlife Corridor"},
    {"lat": -0.5840, "lng": 29.7420, "label": "Ishasha River Fig Trees (Tree Lions)"},
    {"lat": -0.6800, "lng": 29.7100, "label": "Ntungwe River Escarpment"},
    {"lat": -0.7500, "lng": 29.7000, "label": "Kihihi Savanna Road"},
    {"lat": -0.9200, "lng": 29.6500, "label": "Kayonza Valley Approach"},
    {"lat": -0.9850, "lng": 29.6150, "label": "Bwindi Buhoma Gorilla Sanctuary Hub"},
    {"lat": -1.0100, "lng": 29.6700, "label": "The Neck Valley Pass"},
    {"lat": -1.0330, "lng": 29.6800, "label": "Bwindi Montane Ridge"},
    {"lat": -1.0540, "lng": 29.7020, "label": "Rushaga Gorilla Trekking Trailhead"},
    {"lat": -1.1000, "lng": 29.6800, "label": "Rubuguri Mountain Pass"},
    {"lat": -1.2200, "lng": 29.8200, "label": "Muko Highlands Overlook"},
    {"lat": -1.2850, "lng": 29.9850, "label": "Lake Bunyonyi Terraced Sanctuary"},
]

# ---------------------------------------------------------------------------
# Fine-grained Tanzania Serengeti & Northern Circuit trail coordinates (22 points)
# ---------------------------------------------------------------------------
SERENGETI_BREADCRUMBS = [
    {"lat": -3.3670, "lng": 36.6830, "label": "Arusha Coffee Lodge Gateway"},
    {"lat": -3.4500, "lng": 36.3500, "label": "Monduli Plains Transit"},
    {"lat": -3.5500, "lng": 35.9500, "label": "Makuyuni Crossroads"},
    {"lat": -3.3500, "lng": 35.8500, "label": "Mto wa Mbu Cultural Village"},
    {"lat": -3.3400, "lng": 35.6600, "label": "Rift Valley Wall Ascent"},
    {"lat": -3.2500, "lng": 35.5000, "label": "Karatu Red Soil Highlands"},
    {"lat": -3.2000, "lng": 35.4800, "label": "Ngorongoro Loduare Conservation Gate"},
    {"lat": -3.1800, "lng": 35.5200, "label": "Ngorongoro Crater Rim Road"},
    {"lat": -3.2160, "lng": 35.5340, "label": "Ngorongoro Crater Floor (Black Rhinos)"},
    {"lat": -3.1200, "lng": 35.3200, "label": "Seneto Descent & Lerai Forest"},
    {"lat": -2.9900, "lng": 35.3500, "label": "Olduvai Gorge Paleontological Site"},
    {"lat": -2.8350, "lng": 34.9950, "label": "Naabi Hill Gate — Serengeti Plains Entrance"},
    {"lat": -2.6800, "lng": 34.9200, "label": "Simba Kopjes Granite Outcrops"},
    {"lat": -2.5500, "lng": 34.7800, "label": "Moru Kopjes Lion Pride Sanctuary"},
    {"lat": -2.4400, "lng": 34.8250, "label": "Seronera River Valley Hippo Pools"},
    {"lat": -2.2500, "lng": 34.8500, "label": "Retima Hippo Pool & Balloon Launchpad"},
    {"lat": -2.0500, "lng": 34.9500, "label": "Togoro Plains Migration Trail"},
    {"lat": -1.8500, "lng": 35.0500, "label": "Lobo Kopjes Northern Ridge"},
    {"lat": -1.6800, "lng": 35.0800, "label": "Kogatende Airstrip & Mara Crossing"},
    {"lat": -1.5500, "lng": 35.0500, "label": "Sayari Camp & Mara River Ford #4"},
    {"lat": -1.4800, "lng": 35.0200, "label": "Lamai Wedge Northern Wilderness"},
]

# ---------------------------------------------------------------------------
# Authentic 32-point Bhote Koshi–Trishuli River Centerline (Nepal God's Eye View)
# Sampled directly from Bilawal Sidhu's gods-eye-view (bhoteKoshiFloodPath.js & event.json)
# ---------------------------------------------------------------------------
NEPAL_BREADCRUMBS = [
    {"lat": 28.3325, "lng": 85.4848, "label": "Upper Lende Khola Glacial Gorge Source"},
    {"lat": 28.3263, "lng": 85.4694, "label": "Upper Lende Bend #1"},
    {"lat": 28.3204, "lng": 85.4517, "label": "Upper Lende Canyon Reach"},
    {"lat": 28.3132, "lng": 85.4375, "label": "Tibet Gorge Approach"},
    {"lat": 28.3087, "lng": 85.4241, "label": "Kerung Gorge Upper Narrow"},
    {"lat": 28.3029, "lng": 85.4119, "label": "Kerung Valley Steep Drop"},
    {"lat": 28.2943, "lng": 85.3999, "label": "Lende–Kerung Confluence"},
    {"lat": 28.2856, "lng": 85.3883, "label": "Friendship Bridge Upstream Approach"},
    {"lat": 28.2793, "lng": 85.3802, "label": "01 · Immediate Post-Collapse Viewpoint"},
    {"lat": 28.2784, "lng": 85.3792, "label": "Kerung–Rasuwagadhi Friendship Bridge"},
    {"lat": 28.2781, "lng": 85.3788, "label": "02 · Rasuwagadhi Customs & EV Yard"},
    {"lat": 28.2747, "lng": 85.3779, "label": "03 · Rasuwagadhi Hydropower Headworks"},
    {"lat": 28.2685, "lng": 85.3725, "label": "Ghattekhola Confluence"},
    {"lat": 28.2610, "lng": 85.3679, "label": "04 · Timure Dry Port & Bridge"},
    {"lat": 28.2480, "lng": 85.3620, "label": "Timure Lower Gorge"},
    {"lat": 28.2310, "lng": 85.3590, "label": "Dalphedi Canyon Bend"},
    {"lat": 28.2105, "lng": 85.3578, "label": "Lingling Gorge Terrace"},
    {"lat": 28.1880, "lng": 85.3490, "label": "Briddhim Lower Reach"},
    {"lat": 28.1636, "lng": 85.3350, "label": "05 · Syafrubesi Confluence Bend"},
    {"lat": 28.1618, "lng": 85.3342, "label": "06 · Syafrubesi Suspension Bridge"},
    {"lat": 28.1410, "lng": 85.3180, "label": "chilime Hydropower Tailrace"},
    {"lat": 28.1180, "lng": 85.3020, "label": "Mailung Steep Wall"},
    {"lat": 28.0985, "lng": 85.2912, "label": "Dhunche–Trishuli Valley"},
    {"lat": 28.0740, "lng": 85.2420, "label": "Hakubesi Gorge"},
    {"lat": 28.0558, "lng": 85.1973, "label": "07 · Trishuli 3B Power Hub"},
    {"lat": 28.0210, "lng": 85.1905, "label": "Pahirobesi Terrace"},
    {"lat": 27.9912, "lng": 85.1844, "label": "Uttargaya Confluence"},
    {"lat": 27.9560, "lng": 85.1680, "label": "Betrawati Historic Bridge"},
    {"lat": 27.9218, "lng": 85.1494, "label": "Trishuli–Bidur Reach"},
    {"lat": 27.8586, "lng": 85.1139, "label": "08 · Devighat Hydropower Corridor"},
]

# ---------------------------------------------------------------------------
# Authentic 24-point Rwenzori Mountains Central Circuit Trail (Margherita Peak 5,109m)
# Strictly monotonic forward & upward progression from Nyakalengija (1,615m) to Summit (5,109m)
# ---------------------------------------------------------------------------
RWENZORI_BREADCRUMBS = [
    {"lat": 0.3486, "lng": 30.0250, "label": "01 · Nyakalengija RMS Basecamp & Ibanda Gateway (1,615m)"},
    {"lat": 0.3502, "lng": 30.0120, "label": "Mubuku River Valley Trailhead"},
    {"lat": 0.3520, "lng": 29.9980, "label": "Montane Forest Lower Reach"},
    {"lat": 0.3540, "lng": 29.9880, "label": "02 · Kurt Shafer Bridge & Mahoma River Confluence (2,050m)"},
    {"lat": 0.3562, "lng": 29.9760, "label": "Mahoma Ridge Bamboo Switchbacks"},
    {"lat": 0.3595, "lng": 29.9650, "label": "03 · Nyabitaba Alpine Hut & Mubuku Ridge (2,651m)"},
    {"lat": 0.3620, "lng": 29.9550, "label": "Mubuku River Suspension Bridge #2"},
    {"lat": 0.3645, "lng": 29.9470, "label": "Heather & Moss Forest Zone"},
    {"lat": 0.3660, "lng": 29.9400, "label": "Guy Yeoman Junction Trail"},
    {"lat": 0.3690, "lng": 29.9320, "label": "Nyamuleju Rock Shelter (3,300m)"},
    {"lat": 0.3720, "lng": 29.9240, "label": "Giant Heather Forest Descent"},
    {"lat": 0.3750, "lng": 29.9150, "label": "04 · John Matte Hut & Lower Bigo Bog (3,505m)"},
    {"lat": 0.3770, "lng": 29.9070, "label": "Lower Bigo Bog Boardwalks (Lobelia Zone)"},
    {"lat": 0.3785, "lng": 29.9010, "label": "Upper Bigo Bog Stream Crossing"},
    {"lat": 0.3792, "lng": 29.8970, "label": "Bujuku Valley Glacial Moraine"},
    {"lat": 0.3800, "lng": 29.8920, "label": "05 · Lake Bujuku Alpine Cirque Shore (3,920m)"},
    {"lat": 0.3812, "lng": 29.8880, "label": "Lake Bujuku North Shore"},
    {"lat": 0.3820, "lng": 29.8850, "label": "Bujuku Alpine Hut (3,962m)"},
    {"lat": 0.3828, "lng": 29.8820, "label": "Scott Elliot Pass Junction"},
    {"lat": 0.3835, "lng": 29.8800, "label": "Elena Glacier Moraine Ramp"},
    {"lat": 0.3840, "lng": 29.8780, "label": "06 · Elena Glacier Hut & Rocky Ridge (4,541m)"},
    {"lat": 0.3846, "lng": 29.8760, "label": "Stanley Plateau Ice Field Entry (4,750m)"},
    {"lat": 0.3850, "lng": 29.8745, "label": "07 · Margherita Glacier Fixed Ropes (4,850m)"},
    {"lat": 0.3855, "lng": 29.8719, "label": "08 · Margherita Peak Summit (5,109m)"},
]


async def update_active_uganda_case():
    print("\n" + "=" * 80)
    print(f"🌿 1. UPDATING ACTIVE CASE: {ACTIVE_CASE_ID}")
    print("=" * 80)

    now = datetime.now(timezone.utc)

    async with session_scope() as session:
        repo = CaseRepository(session)
        map_repo = MapRepository(session)
        case = await repo.get(ACTIVE_CASE_ID)

        lodges_list = [
            BookingLodgeSnapshot(
                id="mburo-eagle-nest",
                name="Mihingo Lodge",
                park="Lake Mburo National Park",
                country="Uganda",
                nights=1,
                lat=-0.6200,
                lng=30.9450,
                hero_image_url="/client/landing/crater-lake.webp",
            ),
            BookingLodgeSnapshot(
                id="mweya-safari-lodge",
                name="Mweya Safari Lodge",
                park="Queen Elizabeth National Park",
                country="Uganda",
                nights=2,
                lat=-0.2500,
                lng=29.9200,
                hero_image_url="/client/landing/lake-bunyonyi.webp",
            ),
            BookingLodgeSnapshot(
                id="bwindi-gorilla-safari-lodge",
                name="Bwindi Gorilla Safari Lodge",
                park="Bwindi Impenetrable Forest",
                country="Uganda",
                nights=2,
                lat=-1.0330,
                lng=29.6800,
                hero_image_url="/client/landing/zebra-plains.webp",
            ),
            BookingLodgeSnapshot(
                id="birdnest-resort-bunyonyi",
                name="Birdnest Resort Lake Bunyonyi",
                park="Lake Bunyonyi Terraces",
                country="Uganda",
                nights=2,
                lat=-1.2850,
                lng=29.9850,
                hero_image_url="/client/landing/lake-bunyonyi.webp",
            ),
        ]

        if not case:
            case = SafariCase(
                id=ACTIVE_CASE_ID,
                user_id=f"user_{ACTIVE_CASE_ID}",
                company_id=COMPANY_ID,
                current_step=SafariJourneyStep.IN_TRIP,
                client=ClientProfile(
                    name="Elena & Daniel",
                    email="safari-traveler@example.com",
                    phone="+256 701 234 567",
                    country="United States",
                ),
                proposals=[
                    ProposalRecord(
                        version=1,
                        package_id="ug-gorilla-primate-luxury-7d",
                        price_usd=7600.0,
                        html_artifact_id=f"proposal_{ACTIVE_CASE_ID}_v1",
                        token="6bce66a92a85eb25e767a2627e5fe131",
                    )
                ],
                booking=BookingSnapshot(
                    proposal_version=1,
                    package_id="ug-gorilla-primate-luxury-7d",
                    package_name="Uganda Gorilla & Primate Luxury Circuit",
                    price_usd=7600.0,
                    duration_days=7,
                    itinerary=[],
                    lodges=lodges_list,
                ),
            )
            await repo.create(case)
            print(f"  ✓ Created brand-new active case {ACTIVE_CASE_ID} at IN_TRIP step.")
        else:
            case.client.name = "Elena & Daniel"
            case.client.email = "safari-traveler@example.com"
            if case.booking:
                case.booking.lodges = lodges_list

        # 2. Update Sightings with coherent coordinates and authentic media
        media_storage = get_media_storage(get_settings())
        img_landing_dir = Path("app/static/client-portal/landing")
        zebra_img = (img_landing_dir / "zebra-plains.webp").read_bytes()
        hippo_img = (img_landing_dir / "nile-rafting.webp").read_bytes() if (img_landing_dir / "nile-rafting.webp").exists() else (img_landing_dir / "lake-bunyonyi.webp").read_bytes()
        crater_img = (img_landing_dir / "crater-lake.webp").read_bytes()
        lion_img = (img_landing_dir / "lion-pride.webp").read_bytes()
        gorilla_img = (img_landing_dir / "uganda-poster.webp").read_bytes() if (img_landing_dir / "uganda-poster.webp").exists() else (img_landing_dir / "crater-lake.webp").read_bytes()
        boardwalk_img = (img_landing_dir / "rwenzori-boardwalk.webp").read_bytes()
        bunyonyi_img = (img_landing_dir / "lake-bunyonyi.webp").read_bytes()

        s1_id = str(uuid.uuid4())
        s2_id = str(uuid.uuid4())
        s3_id = str(uuid.uuid4())
        s4_id = str(uuid.uuid4())
        s5_id = str(uuid.uuid4())
        s6_id = str(uuid.uuid4())
        s7_id = str(uuid.uuid4())

        await media_storage.put(ACTIVE_CASE_ID, f"sighting-{s1_id}", zebra_img, "image/webp")
        await media_storage.put(ACTIVE_CASE_ID, f"sighting-{s2_id}", hippo_img, "image/webp")
        await media_storage.put(ACTIVE_CASE_ID, f"sighting-{s3_id}", crater_img, "image/webp")
        await media_storage.put(ACTIVE_CASE_ID, f"sighting-{s4_id}", lion_img, "image/webp")
        await media_storage.put(ACTIVE_CASE_ID, f"sighting-{s5_id}", boardwalk_img, "image/webp")
        await media_storage.put(ACTIVE_CASE_ID, f"sighting-{s6_id}", gorilla_img, "image/webp")
        await media_storage.put(ACTIVE_CASE_ID, f"sighting-{s7_id}", bunyonyi_img, "image/webp")

        sightings_data = [
            SightingRecord(
                id=s1_id,
                captured_at=(now - timedelta(days=6, hours=-2)).isoformat(),
                note="Day 1 · Golden Hour at Mihingo Rock: Arrived after the drive from Entebbe across the Equator. Sitting on the granite kopje with passionfruit juice as a herd of Burchell's zebras and three massive eland stepped out from the acacia scrub toward the waterhole. Guide Moses pointed out a juvenile bushbaby calling in the fever tree above our tent. Nikon Z8, 400mm f/4.5.",
                lat=-0.6200,
                lng=30.9450,
                accuracy_m=4.0,
                photo=SightingPhoto(
                    artifact_id=f"sighting-{s1_id}",
                    content_type="image/webp",
                    size_bytes=len(zebra_img),
                ),
                species_slugs=["Burchell's Zebra & Eland Herd"],
                provenance="Mihingo Rock Waterhole · Lake Mburo",
                location_source="client_gps",
                location_precision="exact",
                location_consent=True,
                media_consent=True,
                moderation_status="approved",
            ),
            SightingRecord(
                id=s2_id,
                captured_at=(now - timedelta(days=5, hours=-2)).isoformat(),
                note="Day 2 · Kazinga Channel Water Safari: Boarded the twin-engine UWA boat at Mweya jetty. Within twenty minutes, we drifted within 15 meters of an immense hippo pod—at least 45 individuals. One colossal bull performed a wide territorial yawn right as an African fish eagle called overhead. Along the southern bank, a lone buffalo bull was wallowing in red mud. Unbelievable light reflecting off Lake Edward. https://www.youtube.com/watch?v=O1m_W9V03C8&start=12&end=45",
                lat=-0.1980,
                lng=29.9880,
                accuracy_m=4.5,
                photo=SightingPhoto(
                    artifact_id=f"sighting-{s2_id}",
                    content_type="image/webp",
                    size_bytes=len(hippo_img),
                ),
                species_slugs=["Kazinga Channel Hippo Pod & Nile Buffaloes"],
                provenance="Kazinga Channel Waterfront · Queen Elizabeth National Park",
                location_source="client_gps",
                location_precision="exact",
                location_consent=True,
                media_consent=True,
                moderation_status="approved",
            ),
            SightingRecord(
                id=s3_id,
                captured_at=(now - timedelta(days=4, hours=-2)).isoformat(),
                note="Day 3 · Sunrise over Bunyaruguru Explosion Craters: Early morning drive along the crater rim ridge. The morning mist was burning off emerald crater lakes formed eight thousand years ago. Guide Moses stopped the cruiser as a troop of olive baboons groomed along the volcanic rim while Rwenzori peak silhouettes stood faint on the western horizon.",
                lat=-0.2500,
                lng=29.9200,
                accuracy_m=3.9,
                photo=SightingPhoto(
                    artifact_id=f"sighting-{s3_id}",
                    content_type="image/webp",
                    size_bytes=len(crater_img),
                ),
                species_slugs=["Bunyaruguru Volcanic Craters & Olive Baboons"],
                provenance="Mweya Peninsula Overlook · Queen Elizabeth",
                location_source="client_gps",
                location_precision="exact",
                location_consent=True,
                media_consent=True,
                moderation_status="approved",
            ),
            SightingRecord(
                id=s4_id,
                captured_at=(now - timedelta(days=3, hours=-2)).isoformat(),
                note="Day 4 · The Tree-Climbing Lions of Ishasha: Moses took us down the Ntungwe river track under heavy midday heat. High in the twisted horizontal limbs of an ancient sycamore fig tree, two young lionesses and a large male with a dark blonde mane were fast asleep, legs dangling over the branches to escape tsetse flies. We watched for an hour as Uganda kob grazed nervously 80 meters out in the open savanna. https://www.youtube.com/watch?v=5Uf3s1pWJq8&start=5&end=35",
                lat=-0.5840,
                lng=29.7420,
                accuracy_m=3.8,
                photo=SightingPhoto(
                    artifact_id=f"sighting-{s4_id}",
                    content_type="image/webp",
                    size_bytes=len(lion_img),
                ),
                species_slugs=["Tree-Climbing Lions of Ishasha Fig Trees"],
                provenance="Ntungwe River Fig Trees · Ishasha Sector",
                location_source="client_gps",
                location_precision="exact",
                location_consent=True,
                media_consent=True,
                moderation_status="approved",
            ),
            SightingRecord(
                id=s5_id,
                captured_at=(now - timedelta(days=2, hours=-2)).isoformat(),
                note="Day 5 · Bwindi Montane Ridge Walk & Batwa Trail: Hiked along the high ridge trail above Buhoma with Batwa elder Tumwesigye. Learned how tree ferns and wild mushrooms are used in herbal remedies, and listened to ancient hunting songs echoing across the cloud forest valleys. Saw a flash of iridescent emerald plumage as an African emerald cuckoo darted through the mossy canopy.",
                lat=-0.9850,
                lng=29.6150,
                accuracy_m=4.1,
                photo=SightingPhoto(
                    artifact_id=f"sighting-{s5_id}",
                    content_type="image/webp",
                    size_bytes=len(boardwalk_img),
                ),
                species_slugs=["Albertine Montane Ridge & Forest Canopy"],
                provenance="Buhoma Ridge Trail · Bwindi Impenetrable National Park",
                location_source="client_gps",
                location_precision="exact",
                location_consent=True,
                media_consent=True,
                moderation_status="approved",
            ),
            SightingRecord(
                id=s6_id,
                captured_at=(now - timedelta(days=1, hours=-2)).isoformat(),
                note="Day 6 · The Silverback Encounter in Rushaga: Trekked for 2.5 hours through dense montane bamboo and wild celery at 2,250m elevation. Tracker Kabagambe signaled silence. Suddenly, the foliage parted to reveal the dominant silverback of the Mubare family sitting peacefully, chewing thistle stems while two infants tumbled across his muscular shoulders. Eye contact with a wild mountain gorilla is something you feel in your chest. 60 unforgettable minutes. https://www.youtube.com/watch?v=2f37c35_1aE&start=10&end=50",
                lat=-1.0540,
                lng=29.7020,
                accuracy_m=3.2,
                photo=SightingPhoto(
                    artifact_id=f"sighting-{s6_id}",
                    content_type="image/webp",
                    size_bytes=len(gorilla_img),
                ),
                species_slugs=["Mountain Gorilla Silverback Troop (Mubare Family)"],
                provenance="Rushaga Mist Canopy · Bwindi Impenetrable Forest",
                location_source="client_gps",
                location_precision="exact",
                location_consent=True,
                media_consent=True,
                moderation_status="approved",
            ),
            SightingRecord(
                id=s7_id,
                captured_at=(now - timedelta(hours=3)).isoformat(),
                note="Day 7 · Sunrise Mist on Lake Bunyonyi: Glided across the glass-still waters of Lake Bunyonyi in a traditional carved dugout canoe as dawn broke over the terraced hillsides. The mist clung to the valleys like cotton wool between the 29 islands. A pair of crested cranes landed on a floating reed bed near our lodge. The most tranquil ending imaginable to an intense week of tracking.",
                lat=-1.2850,
                lng=29.9850,
                accuracy_m=3.5,
                photo=SightingPhoto(
                    artifact_id=f"sighting-{s7_id}",
                    content_type="image/webp",
                    size_bytes=len(bunyonyi_img),
                ),
                species_slugs=["Lake Bunyonyi Terraced Islands & Crested Cranes"],
                provenance="Lake Bunyonyi Terraces · Southwestern Uganda",
                location_source="client_gps",
                location_precision="exact",
                location_consent=True,
                media_consent=True,
                moderation_status="approved",
            ),
        ]
        case.sightings = sightings_data
        ug_travel_date = (now - timedelta(days=6)).strftime("%Y-%m-%d")
        case.preferences = TripPreferences(
            travel_date=ug_travel_date,
            duration_days=7,
            group_size=2,
            tier="luxury",
        )

        case.location_sharing_enabled = True

        # Build active road-snapped trail coordinates across the last 105 minutes (within 2-hour retention)
        base_time = now - timedelta(minutes=105)
        ug_snapped = snap_to_road_network([(p["lat"], p["lng"]) for p in UGANDA_BREADCRUMBS], region="uganda")
        uganda_trail = []
        step_sec = 6300.0 / max(1, len(ug_snapped) - 1)
        for i, pt in enumerate(ug_snapped):
            t = base_time + timedelta(seconds=i * step_sec)
            uganda_trail.append({
                "lat": pt[1],
                "lng": pt[0],
                "accuracy_m": 4.5,
                "ts": t.isoformat(),
            })
        case.location_trail = uganda_trail

        # Save case
        await repo.save(case)
        print(f"  ✓ Updated case profile, lodges (3 lodges), and sightings (4 sightings) with {len(uganda_trail)} road-snapped trail points.")

        # 3. Clean and Populate fine-grained Location Samples (Breadcrumbs)
        # Clear out existing samples for clean trajectory
        await session.execute(
            text("DELETE FROM location_samples WHERE case_id = :cid"),
            {"cid": ACTIVE_CASE_ID},
        )
        for i, pt in enumerate(uganda_trail):
            sample_id = f"gps-sample-{i:03d}-{uuid.uuid4().hex[:6]}"
            await session.execute(
                text("""
                INSERT INTO location_samples (
                    id, case_id, sample_id, participant_ref, source,
                    lat, lng, accuracy_m, captured_at, received_at, expires_at, created_at
                ) VALUES (
                    :id, :case_id, :sample_id, :pref, 'own_gps',
                    :lat, :lng, 4.5, :captured_at, :received_at, :expires_at, :created_at
                )
                """),
                {
                    "id": str(uuid.uuid4()),
                    "case_id": ACTIVE_CASE_ID,
                    "sample_id": sample_id,
                    "pref": "client-device",
                    "lat": pt["lat"],
                    "lng": pt["lng"],
                    "captured_at": pt["ts"].replace("T", " ")[:19],
                    "received_at": pt["ts"].replace("T", " ")[:19],
                    "expires_at": (now + timedelta(days=7)).strftime("%Y-%m-%d %H:%M:%S"),
                    "created_at": pt["ts"].replace("T", " ")[:19],
                },
            )
        print(f"  ✓ Recorded {len(uganda_trail)} continuous road-snapped GPS trail points along Uganda Circuit.")

        # Record location sharing toggle and location update events so consented route segments exist in story
        ev_toggle = CaseEvent(
            case_id=ACTIVE_CASE_ID,
            kind="location_sharing_toggled",
            actor="client",
            payload={"enabled": True},
            ts=base_time - timedelta(seconds=10),
        )
        await repo.append_event(ACTIVE_CASE_ID, ev_toggle)
        uganda_events = [ev_toggle]

        for i, pt in enumerate(UGANDA_BREADCRUMBS):
            t = base_time + timedelta(minutes=i * 5)
            ev_pt = CaseEvent(
                case_id=ACTIVE_CASE_ID,
                kind="location_update",
                actor="client",
                payload={
                    "lat": pt["lat"],
                    "lng": pt["lng"],
                    "accuracy_m": 4.5,
                    "ts": t.isoformat(),
                },
                ts=t,
            )
            await repo.append_event(ACTIVE_CASE_ID, ev_pt)
            uganda_events.append(ev_pt)
        print(f"  ✓ Emitted {len(UGANDA_BREADCRUMBS)} audit events for 3D terrain-clamped story trail segments.")

        # 4. Seed Authored Replay Scene with Nepal-Style Camera Flyover Keyframes
        authored_shots = [
            SceneShotSpec(
                ordinal=1,
                kind="overview",
                title="Albertine Rift & Savannah Staging",
                caption="High orbital staging across Lake Mburo and the Albertine Rift Valley.",
                duration_ms=4200,
                camera_intent={"height": 16000.0, "heading": 210.0, "pitch": -45.0, "altitude_basis": "authored"},
                layer_intent={"recorded-route": True, "sightings": True},
            ),
            SceneShotSpec(
                ordinal=2,
                kind="journey_segment",
                title="Kazinga Channel Low Waterway Glide",
                caption="Low glide descending along hippo-lined waterway with morning mist.",
                duration_ms=3800,
                camera_intent={"height": 3800.0, "heading": 195.0, "pitch": -25.0, "altitude_basis": "authored"},
                layer_intent={"recorded-route": True, "live-contacts": True},
            ),
            SceneShotSpec(
                ordinal=3,
                kind="sighting",
                title="Tree-Climbing Lions of Ishasha",
                caption="Settle on sighting node: pride resting in ancient fig branches.",
                duration_ms=4500,
                camera_intent={"height": 2900.0, "heading": 180.0, "pitch": -22.0, "altitude_basis": "authored"},
                layer_intent={"sightings": True},
            ),
            SceneShotSpec(
                ordinal=4,
                kind="reflection",
                title="Bwindi Mountain Gorilla Sanctuary Canopy",
                caption="360-degree twilight orbit over mountain gorilla sanctuary canopy.",
                duration_ms=5000,
                camera_intent={"height": 3500.0, "heading": 135.0, "pitch": -25.0, "altitude_basis": "authored"},
                layer_intent={"recorded-route": True, "sightings": True},
            ),
            SceneShotSpec(
                ordinal=5,
                kind="reflection",
                title="Lake Bunyonyi 29 Islands Sunrise Reflection",
                caption="Tranquil dawn orbit across the 29 terraced islands and mirror-still waters of Lake Bunyonyi.",
                duration_ms=5200,
                camera_intent={"height": 2400.0, "heading": 180.0, "pitch": -25.0, "altitude_basis": "authored"},
                layer_intent={"recorded-route": True, "sightings": True},
            ),
        ]

        try:
            # Delete old scene if exists
            old_scenes = await map_repo.list_scenes(ACTIVE_CASE_ID)
            for sc in old_scenes:
                await session.execute(text("DELETE FROM journey_scene_shots WHERE scene_id = :sid"), {"sid": sc.id})
                await session.execute(text("DELETE FROM journey_scenes WHERE id = :sid"), {"sid": sc.id})

            scene_draft = await map_repo.create_scene_draft(
                case_id=ACTIVE_CASE_ID,
                tenant_id=COMPANY_ID,
                body=SceneDraftCreate(
                    scene_key="active-case-nepal-flyover",
                    title="Uganda Gorilla Expedition 3D Flyover",
                    source_revision="rev-1",
                    audience="community",
                    config={"default_terrain": "ellipsoid", "default_preset": "natural"},
                    shots=authored_shots,
                ),
                actor="system_seed",
            )
            await map_repo.scene_action(scene_draft.id, action="review", expected_revision=1, actor="system_seed")
            await map_repo.scene_action(scene_draft.id, action="publish", expected_revision=2, actor="system_seed")
            print(f"  ✓ Published 4 Nepal-style authored replay shots for case {ACTIVE_CASE_ID}.")
        except Exception as exc:
            print(f"  Note on authored scene creation: {exc}")

        try:
            director = SceneDirectorService(session)
            replay, shots = await director.authorize(case, uganda_events)
            await director.publish(replay.id)
            print(f"  ✓ Authorized & published {len(shots)} JourneyReplay timeline shots for Nepal replay.")
        except Exception as exc:
            print(f"  Note on JourneyReplay creation: {exc}")

        await session.commit()
        print("  ✓ Active case successfully enhanced and committed!")


async def seed_tanzania_serengeti_case():
    print("\n" + "=" * 80)
    print("🦁 2. SEEDING TANZANIA GREAT MIGRATION & HOT AIR BALLOON EXPEDITION")
    print("=" * 80)

    now = datetime.now(timezone.utc)
    tanzania_case_id = "case_tz_migration_2026"
    proposal_token = make_proposal_token(tanzania_case_id, 1)

    async with session_scope() as session:
        repo = CaseRepository(session)
        map_repo = MapRepository(session)

        # Create or update case
        existing = await repo.get(tanzania_case_id)
        if existing:
            tz_case = existing
            tz_case.current_step = SafariJourneyStep.IN_TRIP
            tz_case.client = ClientProfile(
                name="Tariq & Yasmin Mansoor",
                email="delivered+tariq@resend.dev",
                phone="+255 784 123 456",
                country="United Arab Emirates",
            )
            tz_case.proposals = [
                ProposalRecord(
                    version=1,
                    package_id="tz-northern-circuit-luxury-9d",
                    price_usd=9800.0,
                    html_artifact_id=f"proposal_{tanzania_case_id}_v1",
                    token=proposal_token,
                )
            ]
        else:
            tz_case = SafariCase(
                id=tanzania_case_id,
                user_id=f"user_{tanzania_case_id}",
                company_id=COMPANY_ID,
                current_step=SafariJourneyStep.IN_TRIP,
                client=ClientProfile(
                    name="Tariq & Yasmin Mansoor",
                    email="delivered+tariq@resend.dev",
                    phone="+255 784 123 456",
                    country="United Arab Emirates",
                ),
                proposals=[
                    ProposalRecord(
                        version=1,
                        package_id="tz-northern-circuit-luxury-9d",
                        price_usd=9800.0,
                        html_artifact_id=f"proposal_{tanzania_case_id}_v1",
                        token=proposal_token,
                    )
                ],
            )

        tz_case.booking = BookingSnapshot(
            proposal_version=1,
            package_id="tz-northern-circuit-luxury-9d",
            package_name="Tanzania Northern Circuit Luxury Safari",
            price_usd=9800.0,
            duration_days=9,
            itinerary=[],
            lodges=[
                BookingLodgeSnapshot(
                    id="arusha-coffee-lodge",
                    name="Arusha Coffee Lodge",
                    park="Arusha National Park",
                    nights=1,
                    lat=-3.3670,
                    lng=36.6830,
                    hero_image_url="/client/landing/crater-lake.webp",
                ),
                BookingLodgeSnapshot(
                    id="tarangire-treetops",
                    name="Tarangire Treetops",
                    park="Tarangire National Park",
                    nights=2,
                    lat=-3.8500,
                    lng=36.0000,
                    hero_image_url="/client/landing/lake-bunyonyi.webp",
                ),
                    BookingLodgeSnapshot(
                        id="highlands-ngorongoro",
                        name="The Highlands Ngorongoro",
                        park="Ngorongoro Conservation Area",
                        nights=2,
                        lat=-3.2160,
                        lng=35.5340,
                        hero_image_url="/client/landing/zebra-plains.webp",
                    ),
                    BookingLodgeSnapshot(
                        id="four-seasons-serengeti",
                        name="Four Seasons Safari Lodge Serengeti",
                        park="Central Serengeti",
                        nights=2,
                        lat=-2.4500,
                        lng=34.9000,
                        hero_image_url="/client/landing/cheetah-family.webp",
                    ),
                    BookingLodgeSnapshot(
                        id="sayari-camp-mara",
                        name="Sayari Camp Mara River",
                        park="Northern Serengeti",
                        nights=2,
                        lat=-1.5500,
                        lng=35.0500,
                        hero_image_url="/client/landing/crater-lake.webp",
                    ),
                ],
            )

        media_storage = get_media_storage(get_settings())
        img_landing_dir = Path("app/static/client-portal/landing")
        coffee_img = (img_landing_dir / "crater-lake.webp").read_bytes()
        elephants_img = (img_landing_dir / "desert-elephants.webp").read_bytes()
        rhino_img = (img_landing_dir / "crater-lake.webp").read_bytes()
        tz_lion_img = (img_landing_dir / "lion-pride.webp").read_bytes()
        cheetah_img = (img_landing_dir / "cheetah-family.webp").read_bytes()
        balloon_img = (img_landing_dir / "balloon-canopy.webp").read_bytes()
        migration_img = (img_landing_dir / "migration-crossing.webp").read_bytes()

        tz_s1_id = str(uuid.uuid4())
        tz_s2_id = str(uuid.uuid4())
        tz_s3_id = str(uuid.uuid4())
        tz_s4_id = str(uuid.uuid4())
        tz_s5_id = str(uuid.uuid4())
        tz_s6_id = str(uuid.uuid4())
        tz_s7_id = str(uuid.uuid4())

        await media_storage.put(tanzania_case_id, f"sighting-{tz_s1_id}", coffee_img, "image/webp")
        await media_storage.put(tanzania_case_id, f"sighting-{tz_s2_id}", elephants_img, "image/webp")
        await media_storage.put(tanzania_case_id, f"sighting-{tz_s3_id}", rhino_img, "image/webp")
        await media_storage.put(tanzania_case_id, f"sighting-{tz_s4_id}", tz_lion_img, "image/webp")
        await media_storage.put(tanzania_case_id, f"sighting-{tz_s5_id}", cheetah_img, "image/webp")
        await media_storage.put(tanzania_case_id, f"sighting-{tz_s6_id}", balloon_img, "image/webp")
        await media_storage.put(tanzania_case_id, f"sighting-{tz_s7_id}", migration_img, "image/webp")

        tz_case.sightings = [
            SightingRecord(
                id=tz_s1_id,
                captured_at=(now - timedelta(days=8, hours=-2)).isoformat(),
                note="Day 1 · Arusha Foothills & Coffee Plantation Arrival: Touched down at Kilimanjaro Airport and drove through emerald coffee plantations beneath Mount Meru's dormant volcanic cone. Welcomed at the lodge with freshly roasted bourbon arabica coffee while blue monkeys foraged in the jacaranda canopy above our veranda. The crisp mountain air was invigorating.",
                lat=-3.3670,
                lng=36.6830,
                accuracy_m=4.2,
                photo=SightingPhoto(
                    artifact_id=f"sighting-{tz_s1_id}",
                    content_type="image/webp",
                    size_bytes=len(coffee_img),
                ),
                species_slugs=["Arusha Coffee Estate & Blue Monkeys"],
                provenance="Arusha Plantation Foothills · Mount Meru",
                location_source="client_gps",
                location_precision="exact",
                location_consent=True,
                media_consent=True,
                moderation_status="approved",
            ),
            SightingRecord(
                id=tz_s2_id,
                captured_at=(now - timedelta(days=7, hours=-2)).isoformat(),
                note="Day 2 · Tarangire River Elephant Gathering: Guide Juma parked under a thousand-year-old baobab tree along the red sand riverbed. Over seventy African bush elephants descended the clay escarpment in family groups. Six playful calves rolled in the cool silt and sprayed red mud over their ears while matriarchs kept watch. The deep infrasonic rumbling vibrating through our vehicle chassis was astonishing.",
                lat=-3.8500,
                lng=36.0000,
                accuracy_m=4.0,
                photo=SightingPhoto(
                    artifact_id=f"sighting-{tz_s2_id}",
                    content_type="image/webp",
                    size_bytes=len(elephants_img),
                ),
                species_slugs=["African Bush Elephant Breeding Herd"],
                provenance="Tarangire River Sandbanks · Tarangire National Park",
                location_source="client_gps",
                location_precision="exact",
                location_consent=True,
                media_consent=True,
                moderation_status="approved",
            ),
            SightingRecord(
                id=tz_s3_id,
                captured_at=(now - timedelta(days=5, hours=-2)).isoformat(),
                note="Day 4 · Ngorongoro Caldera Dawn & Black Rhino: Descended the steep Seneto track at 06:15 AM through swirling cloud forest onto the caldera floor. As the sun burnt off the lake mist, Juma spotted a solitary critically endangered Eastern black rhino grazing alongside thousands of pink flamingos on Lake Magadi. The sheer amphitheater of the 600m caldera walls encircling us felt prehistoric. https://www.youtube.com/watch?v=1F_E31Qe3_s&start=15&end=45",
                lat=-3.2160,
                lng=35.5340,
                accuracy_m=3.8,
                photo=SightingPhoto(
                    artifact_id=f"sighting-{tz_s3_id}",
                    content_type="image/webp",
                    size_bytes=len(rhino_img),
                ),
                species_slugs=["Eastern Black Rhinoceros Sanctuary"],
                provenance="Ngorongoro Caldera Floor · Ngorongoro Conservation Area",
                location_source="client_gps",
                location_precision="exact",
                location_consent=True,
                media_consent=True,
                moderation_status="approved",
            ),
            SightingRecord(
                id=tz_s4_id,
                captured_at=(now - timedelta(days=4, hours=-2)).isoformat(),
                note="Day 5 · Sunset on Moru Kopjes: Reached the ancient granite inselbergs just as golden hour lit the Serengeti sea of grass. A resident pride of nine lions, including four lively 3-month-old cubs, climbed atop the highest granite boulder to warm in the dying rays. One lioness scanned the open plains where zebra stallions were sounding sharp alarm barks. True Lion King terrain.",
                lat=-2.5500,
                lng=34.8500,
                accuracy_m=3.5,
                photo=SightingPhoto(
                    artifact_id=f"sighting-{tz_s4_id}",
                    content_type="image/webp",
                    size_bytes=len(tz_lion_img),
                ),
                species_slugs=["Moru Kopjes Resident Lion Pride"],
                provenance="Moru Kopjes Granite Outcrops · Central Serengeti",
                location_source="client_gps",
                location_precision="exact",
                location_consent=True,
                media_consent=True,
                moderation_status="approved",
            ),
            SightingRecord(
                id=tz_s5_id,
                captured_at=(now - timedelta(days=3, hours=-2)).isoformat(),
                note="Day 6 · Seronera Cheetah Mother & Three Cubs: Encountered a slender female cheetah resting on a termite mound with three fuzzy 4-month-old cubs. We watched through binoculars as she patiently stalked a Thomson's gazelle through the blonde grass before opting to rest as midday heat mounted. The cubs practiced playful pounces on each other's tails.",
                lat=-2.4800,
                lng=34.8800,
                accuracy_m=3.9,
                photo=SightingPhoto(
                    artifact_id=f"sighting-{tz_s5_id}",
                    content_type="image/webp",
                    size_bytes=len(cheetah_img),
                ),
                species_slugs=["Serengeti Cheetah Mother & Cubs"],
                provenance="Seronera River Plains · Central Serengeti",
                location_source="client_gps",
                location_precision="exact",
                location_consent=True,
                media_consent=True,
                moderation_status="approved",
            ),
            SightingRecord(
                id=tz_s6_id,
                captured_at=(now - timedelta(days=2, hours=-2)).isoformat(),
                note="Day 7 · Serengeti Balloon Float at Dawn: Silent liftoff with Captain David as the burner breathed golden flame into the dawn chill. Gliding at 380m AGL above the Seronera river line, we looked directly down into hippos splashing in Retima pool and watched hundreds of gazelles casting long, surreal morning shadows across the savanna. Landed on the open plains for a champagne breakfast. https://www.youtube.com/watch?v=kYv_8nE1_pU&start=8&end=42",
                lat=-2.4500,
                lng=34.9000,
                accuracy_m=4.2,
                photo=SightingPhoto(
                    artifact_id=f"sighting-{tz_s6_id}",
                    content_type="image/webp",
                    size_bytes=len(balloon_img),
                ),
                species_slugs=["Hot Air Balloon Dawn Flight at 380m AGL"],
                provenance="Seronera Valley Launch · Central Serengeti",
                location_source="client_gps",
                location_precision="exact",
                location_consent=True,
                media_consent=True,
                moderation_status="approved",
            ),
            SightingRecord(
                id=tz_s7_id,
                captured_at=(now - timedelta(hours=2)).isoformat(),
                note="Day 8 · The Great Mara River Plunge (Crossing #4): Parked on the northern granite bluff near Kogatende. Over three hours of unbearable tension as thousands of wildebeest paced the dusty riverbank. Suddenly, one brave zebra plunged into the churning brown torrent, and pandemonium erupted—thousands of animals surged down the steep embankment in an avalanche of dust, hooves, and spray. Giant Nile crocodiles patrolled the currents. Pure, raw Africa. https://www.youtube.com/watch?v=vVj4xeqL5oI&start=20&end=55",
                lat=-1.5500,
                lng=35.0500,
                accuracy_m=3.6,
                photo=SightingPhoto(
                    artifact_id=f"sighting-{tz_s7_id}",
                    content_type="image/webp",
                    size_bytes=len(migration_img),
                ),
                species_slugs=["Mara River Wildebeest Crossing #4"],
                provenance="Kogatende Mara River · Northern Serengeti",
                location_source="client_gps",
                location_precision="exact",
                location_consent=True,
                media_consent=True,
                moderation_status="approved",
            ),
        ]
        tz_travel_date = (now - timedelta(days=8)).strftime("%Y-%m-%d")
        tz_case.preferences = TripPreferences(
            travel_date=tz_travel_date,
            duration_days=9,
            group_size=2,
            tier="luxury",
        )

        tz_case.location_sharing_enabled = True

        # Build active road-snapped trail coordinates across the last 105 minutes (within 2-hour retention)
        base_time = now - timedelta(minutes=105)
        tz_snapped = snap_to_road_network([(p["lat"], p["lng"]) for p in SERENGETI_BREADCRUMBS], region="tanzania")
        tz_trail = []
        step_sec = 6300.0 / max(1, len(tz_snapped) - 1)
        for i, pt in enumerate(tz_snapped):
            t = base_time + timedelta(seconds=i * step_sec)
            tz_trail.append({
                "lat": pt[1],
                "lng": pt[0],
                "accuracy_m": 4.0,
                "ts": t.isoformat(),
            })
        tz_case.location_trail = tz_trail

        if existing:
            await repo.save(tz_case)
        else:
            await repo.create(tz_case)
        print(f"  ✓ Saved Tanzania case {tanzania_case_id} (Tariq & Yasmin Mansoor) with {len(tz_trail)} road-snapped points.")

        # Insert fine-grained Serengeti trail coordinates
        await session.execute(
            text("DELETE FROM location_samples WHERE case_id = :cid"),
            {"cid": tanzania_case_id},
        )
        for i, pt in enumerate(tz_trail):
            sample_id = f"gps-tz-{i:03d}-{uuid.uuid4().hex[:6]}"
            await session.execute(
                text("""
                INSERT INTO location_samples (
                    id, case_id, sample_id, participant_ref, source,
                    lat, lng, accuracy_m, captured_at, received_at, expires_at, created_at
                ) VALUES (
                    :id, :case_id, :sample_id, :pref, 'own_gps',
                    :lat, :lng, 4.0, :captured_at, :received_at, :expires_at, :created_at
                )
                """),
                {
                    "id": str(uuid.uuid4()),
                    "case_id": tanzania_case_id,
                    "sample_id": sample_id,
                    "pref": "client-device",
                    "lat": pt["lat"],
                    "lng": pt["lng"],
                    "captured_at": pt["ts"].replace("T", " ")[:19],
                    "received_at": pt["ts"].replace("T", " ")[:19],
                    "expires_at": (now + timedelta(days=7)).strftime("%Y-%m-%d %H:%M:%S"),
                    "created_at": pt["ts"].replace("T", " ")[:19],
                },
            )
        print(f"  ✓ Inserted {len(tz_trail)} road-snapped trail points across Serengeti Northern Circuit.")

        # Record location sharing toggle and location update events so consented route segments exist in story
        ev_tz_toggle = CaseEvent(
            case_id=tanzania_case_id,
            kind="location_sharing_toggled",
            actor="client",
            payload={"enabled": True},
            ts=base_time - timedelta(seconds=10),
        )
        await repo.append_event(tanzania_case_id, ev_tz_toggle)
        tz_events = [ev_tz_toggle]

        for i, pt in enumerate(SERENGETI_BREADCRUMBS):
            t = base_time + timedelta(minutes=i * 5)
            ev_tz_pt = CaseEvent(
                case_id=tanzania_case_id,
                kind="location_update",
                actor="client",
                payload={
                    "lat": pt["lat"],
                    "lng": pt["lng"],
                    "accuracy_m": 4.0,
                    "ts": t.isoformat(),
                },
                ts=t,
            )
            await repo.append_event(tanzania_case_id, ev_tz_pt)
            tz_events.append(ev_tz_pt)
        print(f"  ✓ Emitted {len(SERENGETI_BREADCRUMBS)} audit events for Tanzania 3D terrain-clamped story trail.")

        # Seed Nepal-Style Authored Replay Shots for Tanzania
        tz_shots = [
            SceneShotSpec(
                ordinal=1,
                kind="overview",
                title="Ngorongoro Highlands & Crater Rim Staging",
                caption="High orbital staging over the crater rim and volcanic highlands.",
                duration_ms=4200,
                camera_intent={"height": 18000.0, "heading": 190.0, "pitch": -48.0, "altitude_basis": "authored"},
                layer_intent={"recorded-route": True, "sightings": True},
            ),
            SceneShotSpec(
                ordinal=2,
                kind="journey_segment",
                title="Serengeti Savannah Ground Hugging Glide",
                caption="Sweeping low glide following the winding track across the open plains.",
                duration_ms=3800,
                camera_intent={"height": 4200.0, "heading": 210.0, "pitch": -22.0, "altitude_basis": "authored"},
                layer_intent={"recorded-route": True, "live-contacts": True},
            ),
            SceneShotSpec(
                ordinal=3,
                kind="sighting",
                title="Dawn Hot Air Balloon Drift over Acacia",
                caption="Elevated perspective alongside the hot air balloon drifting at 380m altitude.",
                duration_ms=4800,
                camera_intent={"height": 3200.0, "heading": 110.0, "pitch": -20.0, "altitude_basis": "authored"},
                layer_intent={"sightings": True, "live-contacts": True},
            ),
            SceneShotSpec(
                ordinal=4,
                kind="reflection",
                title="Mara River Crossing & Lamai Wedge",
                caption="Gentle orbit over the Mara River crossing corridor.",
                duration_ms=5000,
                camera_intent={"height": 3600.0, "heading": 150.0, "pitch": -24.0, "altitude_basis": "authored"},
                layer_intent={"recorded-route": True, "sightings": True},
            ),
        ]

        try:
            old_tz_scenes = await map_repo.list_scenes(tanzania_case_id)
            for sc in old_tz_scenes:
                await session.execute(text("DELETE FROM journey_scene_shots WHERE scene_id = :sid"), {"sid": sc.id})
                await session.execute(text("DELETE FROM journey_scenes WHERE id = :sid"), {"sid": sc.id})

            scene_draft = await map_repo.create_scene_draft(
                case_id=tanzania_case_id,
                tenant_id=COMPANY_ID,
                body=SceneDraftCreate(
                    scene_key="tanzania-serengeti-nepal-flyover",
                    title="Tanzania Great Migration 3D Flyover",
                    source_revision="rev-1",
                    audience="community",
                    config={"default_terrain": "ellipsoid", "default_preset": "natural"},
                    shots=tz_shots,
                ),
                actor="system_seed",
            )
            await map_repo.scene_action(scene_draft.id, action="review", expected_revision=1, actor="system_seed")
            await map_repo.scene_action(scene_draft.id, action="publish", expected_revision=2, actor="system_seed")
            print(f"  ✓ Published 4 Nepal-style authored replay shots for Tanzania case.")
        except Exception as exc:
            print(f"  Note on Tanzania scene creation: {exc}")

        try:
            director = SceneDirectorService(session)
            replay, shots = await director.authorize(tz_case, tz_events)
            await director.publish(replay.id)
            print(f"  ✓ Authorized & published {len(shots)} JourneyReplay timeline shots for Tanzania case.")
        except Exception as exc:
            print(f"  Note on Tanzania JourneyReplay creation: {exc}")

        await session.commit()

        print("\n" + "=" * 80)
        print("🎉 RICH SAFARI MAP SEEDING FINISHED!")
        print("=" * 80)
        print(f"ACTIVE CASE (Your current browser link):")
        print(f"http://localhost:8000/client/?case_id={ACTIVE_CASE_ID}&t=6bce66a92a85eb25e767a2627e5fe131")
        print(f"\nNEW TANZANIA MIGRATION & HOT AIR BALLOON CASE:")
        print(f"http://localhost:8000/client/?case_id={tanzania_case_id}&t={proposal_token}")
        print("=" * 80 + "\n")


async def seed_jinja_white_nile_rafting_case():
    print("\n" + "=" * 80)
    print("🌊 3. SEEDING JINJA WHITE NILE EXTREME RAFTING EXPEDITION")
    print("=" * 80)
    from scripts.seed_jinja_nile_rafting import seed_jinja_nile_rafting_case
    await seed_jinja_nile_rafting_case()


async def seed_rwenzori_mountains_case():
    print("\n" + "=" * 80)
    print("🏔️ 4. SEEDING RWENZORI MOUNTAINS OF THE MOON EXPEDITION (MARGHERITA PEAK 5,109M)")
    print("=" * 80)

    now = datetime.now(timezone.utc)
    rwenzori_case_id = "case_rwenzori_margherita_summit"
    proposal_token = "rwenzori_summit_token_2026"

    async with session_scope() as session:
        repo = CaseRepository(session)
        map_repo = MapRepository(session)

        lodges_list = [
            BookingLodgeSnapshot(
                id="rwenzori-nyakalengija",
                name="Nyakalengija RMS Basecamp & Ibanda Gateway",
                park="Rwenzori Mountains National Park",
                country="Uganda",
                nights=1,
                lat=0.3486,
                lng=30.0250,
                hero_image_url="/client/landing/rwenzori-trail-sun.webp",
            ),
            BookingLodgeSnapshot(
                id="rwenzori-nyabitaba-hut",
                name="Nyabitaba Alpine Hut (Mubuku Ridge)",
                park="Rwenzori Central Circuit",
                country="Uganda",
                nights=1,
                lat=0.3595,
                lng=29.9650,
                hero_image_url="/client/landing/rwenzori-boardwalk.webp",
            ),
            BookingLodgeSnapshot(
                id="rwenzori-john-matte-hut",
                name="John Matte Hut & Lower Bigo Bog",
                park="Rwenzori Heather & Afro-Alpine Zone",
                country="Uganda",
                nights=2,
                lat=0.3750,
                lng=29.9150,
                hero_image_url="/client/landing/rwenzori-boardwalk.webp",
            ),
            BookingLodgeSnapshot(
                id="rwenzori-bujuku-hut",
                name="Bujuku Alpine Hut (Lake Bujuku)",
                park="Mount Speke & Baker Cirque",
                country="Uganda",
                nights=1,
                lat=0.3820,
                lng=29.8850,
                hero_image_url="/client/landing/rwenzori-lake.webp",
            ),
            BookingLodgeSnapshot(
                id="rwenzori-elena-hut",
                name="Elena Glacier High Camp",
                park="Mount Stanley Glacier Sector",
                country="Uganda",
                nights=2,
                lat=0.3840,
                lng=29.8780,
                hero_image_url="/client/landing/rwenzori-glacier.webp",
            ),
            BookingLodgeSnapshot(
                id="rwenzori-margherita-summit",
                name="Margherita Peak Summit (5,109m)",
                park="Roof of the Rwenzori",
                country="Uganda",
                nights=1,
                lat=0.3855,
                lng=29.8719,
                hero_image_url="/client/landing/summit-group.webp",
            ),
        ]

        rwenzori_case = SafariCase(
            id=rwenzori_case_id,
            user_id=f"user_{rwenzori_case_id}",
            company_id=COMPANY_ID,
            current_step=SafariJourneyStep.IN_TRIP,
            client=ClientProfile(
                name="Dr. Alistair & Elena Mountaineering Expedition",
                email="rwenzori@alpinists.example.com",
                phone="+256 772 554321",
                country="United Kingdom",
            ),
            proposals=[
                ProposalRecord(
                    version=1,
                    package_id="rwenzori-margherita-summit-8d",
                    price_usd=8450.0,
                    html_artifact_id=f"proposal_{rwenzori_case_id}_v1",
                    token=proposal_token,
                )
            ],
            booking=BookingSnapshot(
                proposal_version=1,
                package_id="rwenzori-margherita-summit-8d",
                package_name="Rwenzori Mountains of the Moon: Margherita Peak Summit (8 Days)",
                price_usd=8450.0,
                duration_days=8,
                itinerary=[],
                lodges=lodges_list,
            ),
        )

        media_storage = get_media_storage(get_settings())
        img_landing_dir = Path("app/static/client-portal/landing")
        trail_sun_img = (img_landing_dir / "rwenzori-trail-sun.webp").read_bytes()
        boardwalk_img = (img_landing_dir / "rwenzori-boardwalk.webp").read_bytes()
        lake_img = (img_landing_dir / "rwenzori-lake.webp").read_bytes()
        glacier_img = (img_landing_dir / "rwenzori-glacier.webp").read_bytes()
        clouds_img = (img_landing_dir / "summit-clouds.webp").read_bytes()
        summit_img = (img_landing_dir / "summit-group.webp").read_bytes()

        r_ids = [str(uuid.uuid4()) for _ in range(8)]
        r_imgs = [
            trail_sun_img,
            trail_sun_img,
            boardwalk_img,
            boardwalk_img,
            lake_img,
            glacier_img,
            clouds_img,
            summit_img,
        ]
        for sid, img_bytes in zip(r_ids, r_imgs):
            await media_storage.put(rwenzori_case_id, f"sighting-{sid}", img_bytes, "image/webp")

        sightings_data = [
            SightingRecord(
                id=r_ids[0],
                captured_at=(now - timedelta(days=7, hours=-2)).isoformat(),
                note="Expedition staging at RMS Nyakalengija base (1,615m). Guides and porters weigh equipment under morning sun illuminating the Portal Peaks.",
                lat=0.3486,
                lng=30.0250,
                accuracy_m=3.0,
                photo=SightingPhoto(
                    artifact_id=f"sighting-{r_ids[0]}",
                    content_type="image/webp",
                    size_bytes=len(trail_sun_img),
                ),
                species_slugs=["01 · Nyakalengija RMS Basecamp & Portal Peaks"],
                provenance="Day 1 · Nyakalengija Gateway · 0.3486°N, 30.0250°E (1,615m)",
                location_source="client_gps",
                location_precision="exact",
                location_consent=True,
                media_consent=True,
                moderation_status="approved",
            ),
            SightingRecord(
                id=r_ids[1],
                captured_at=(now - timedelta(days=6, hours=-2)).isoformat(),
                note="Crossing Kurt Shafer Bridge over the roaring Mahoma River. Montane forest with giant tree ferns, blue monkeys, and colorful Rwenzori turacos.",
                lat=0.3540,
                lng=29.9880,
                accuracy_m=3.0,
                photo=SightingPhoto(
                    artifact_id=f"sighting-{r_ids[1]}",
                    content_type="image/webp",
                    size_bytes=len(trail_sun_img),
                ),
                species_slugs=["02 · Kurt Shafer Bridge & Montane Rainforest"],
                provenance="Day 2 · Mahoma River Confluence · 0.3540°N, 29.9880°E (2,050m)",
                location_source="client_gps",
                location_precision="exact",
                location_consent=True,
                media_consent=True,
                moderation_status="approved",
            ),
            SightingRecord(
                id=r_ids[2],
                captured_at=(now - timedelta(days=5, hours=-2)).isoformat(),
                note="Ascending the rocky ridge above Nyabitaba Hut (2,651m) into the bamboo cloud forest. Mist swirls through hanging Usnea lichens as the trail enters the heather zone.",
                lat=0.3595,
                lng=29.9650,
                accuracy_m=3.0,
                photo=SightingPhoto(
                    artifact_id=f"sighting-{r_ids[2]}",
                    content_type="image/webp",
                    size_bytes=len(boardwalk_img),
                ),
                species_slugs=["03 · Nyabitaba Ridge & Bamboo Cloud Forest"],
                provenance="Day 3 · Nyabitaba Hut Spur · 0.3595°N, 29.9650°E (2,651m)",
                location_source="client_gps",
                location_precision="exact",
                location_consent=True,
                media_consent=True,
                moderation_status="approved",
            ),
            SightingRecord(
                id=r_ids[3],
                captured_at=(now - timedelta(days=4, hours=-2)).isoformat(),
                note="Navigating wooden boardwalks across Lower Bigo Bog (3,505m). Towering prehistoric giant groundsels (Senecio) and endemic giant lobelias create a surreal Afro-alpine world.",
                lat=0.3750,
                lng=29.9150,
                accuracy_m=3.0,
                photo=SightingPhoto(
                    artifact_id=f"sighting-{r_ids[3]}",
                    content_type="image/webp",
                    size_bytes=len(boardwalk_img),
                ),
                species_slugs=["04 · Lower Bigo Bog Boardwalks & Giant Lobelias"],
                provenance="Day 4 · John Matte Hut & Bigo Bog · 0.3750°N, 29.9150°E (3,505m)",
                location_source="client_gps",
                location_precision="exact",
                location_consent=True,
                media_consent=True,
                moderation_status="approved",
            ),
            SightingRecord(
                id=r_ids[4],
                captured_at=(now - timedelta(days=3, hours=-2)).isoformat(),
                note="Reaching pristine glacial waters of Lake Bujuku (3,920m). Dramatic reflections of Mount Baker and Mount Speke precipices in the crisp high-alpine air.",
                lat=0.3800,
                lng=29.8920,
                accuracy_m=3.0,
                photo=SightingPhoto(
                    artifact_id=f"sighting-{r_ids[4]}",
                    content_type="image/webp",
                    size_bytes=len(lake_img),
                ),
                species_slugs=["05 · Lake Bujuku Cirque & Mount Speke Reflection"],
                provenance="Day 5 · Lake Bujuku Alpine Basin · 0.3800°N, 29.8920°E (3,920m)",
                location_source="client_gps",
                location_precision="exact",
                location_consent=True,
                media_consent=True,
                moderation_status="approved",
            ),
            SightingRecord(
                id=r_ids[5],
                captured_at=(now - timedelta(days=2, hours=-2)).isoformat(),
                note="Arriving at Elena Hut (4,541m), perched on a sheer granite ridge below the glaciers. Fitting crampons, ice axes, and ropes for the pre-dawn alpine summit push.",
                lat=0.3840,
                lng=29.8780,
                accuracy_m=3.0,
                photo=SightingPhoto(
                    artifact_id=f"sighting-{r_ids[5]}",
                    content_type="image/webp",
                    size_bytes=len(glacier_img),
                ),
                species_slugs=["06 · Elena Glacier High Camp & Ice Briefing"],
                provenance="Day 6 · Elena Glacier Ridge · 0.3840°N, 29.8780°E (4,541m)",
                location_source="client_gps",
                location_precision="exact",
                location_consent=True,
                media_consent=True,
                moderation_status="approved",
            ),
            SightingRecord(
                id=r_ids[6],
                captured_at=(now - timedelta(days=1, hours=-2)).isoformat(),
                note="Sunrise traverse across the Stanley Plateau ice sheet (4,850m). Scaling fixed ropes on Margherita Glacier above endless equatorial cloud banks spilling into the Congo Basin.",
                lat=0.3850,
                lng=29.8745,
                accuracy_m=3.0,
                photo=SightingPhoto(
                    artifact_id=f"sighting-{r_ids[6]}",
                    content_type="image/webp",
                    size_bytes=len(clouds_img),
                ),
                species_slugs=["07 · Stanley Plateau Ice Field & Margherita Glacier"],
                provenance="Day 7 · Stanley Plateau Ice Field · 0.3850°N, 29.8745°E (4,850m)",
                location_source="client_gps",
                location_precision="exact",
                location_consent=True,
                media_consent=True,
                moderation_status="approved",
            ),
            SightingRecord(
                id=r_ids[7],
                captured_at=now.isoformat(),
                note="Summit victory at Margherita Peak (5,109m), highest point of Mount Stanley, Uganda, and DR Congo. 360-degree panorama of equatorial ice fields and the Albertine Rift Valley.",
                lat=0.3855,
                lng=29.8719,
                accuracy_m=3.0,
                photo=SightingPhoto(
                    artifact_id=f"sighting-{r_ids[7]}",
                    content_type="image/webp",
                    size_bytes=len(summit_img),
                ),
                species_slugs=["08 · Margherita Peak Summit: 5,109m Roof of Rwenzori"],
                provenance="Day 8 · Margherita Peak Summit · 0.3855°N, 29.8719°E (5,109m)",
                location_source="client_gps",
                location_precision="exact",
                location_consent=True,
                media_consent=True,
                moderation_status="approved",
            ),
        ]
        rwenzori_case.sightings = sightings_data
        rw_travel_date = (now - timedelta(days=7)).strftime("%Y-%m-%d")
        rwenzori_case.preferences = TripPreferences(
            travel_date=rw_travel_date,
            duration_days=8,
            group_size=4,
            tier="luxury",
        )
        rwenzori_case.location_sharing_enabled = True

        base_time = now - timedelta(minutes=105)
        rw_snapped = snap_to_road_network([(p["lat"], p["lng"]) for p in RWENZORI_BREADCRUMBS], region="rwenzori")
        rwenzori_trail = []
        step_sec = 6300.0 / max(1, len(rw_snapped) - 1)
        for i, pt in enumerate(rw_snapped):
            t = base_time + timedelta(seconds=i * step_sec)
            rwenzori_trail.append({
                "lat": pt[1],
                "lng": pt[0],
                "accuracy_m": 3.0,
                "ts": t.isoformat(),
            })
        rwenzori_case.location_trail = rwenzori_trail
        await repo.create(rwenzori_case)
        print(f"  ✓ Created 1:1 Rwenzori Mountains case {rwenzori_case_id} with {len(sightings_data)} geolocated alpine nodes and {len(rwenzori_trail)} mountain corridor trail points.")

        for i, pt in enumerate(rwenzori_trail):
            sample_id = f"gps-rwenzori-{i:03d}-{uuid.uuid4().hex[:6]}"
            await session.execute(
                text("""
                INSERT INTO location_samples (
                    id, case_id, sample_id, participant_ref, source,
                    lat, lng, accuracy_m, captured_at, received_at, expires_at, created_at
                ) VALUES (
                    :id, :case_id, :sample_id, 'traveler', 'own_gps',
                    :lat, :lng, 3.0, :captured_at, :received_at, :expires_at, :created_at
                )
                """),
                {
                    "id": sample_id,
                    "case_id": rwenzori_case_id,
                    "sample_id": f"samp-rw-{i:03d}",
                    "lat": pt["lat"],
                    "lng": pt["lng"],
                    "captured_at": pt["ts"].replace("T", " ")[:19],
                    "received_at": pt["ts"].replace("T", " ")[:19],
                    "expires_at": (now + timedelta(days=7)).strftime("%Y-%m-%d %H:%M:%S"),
                    "created_at": pt["ts"].replace("T", " ")[:19],
                },
            )

        ev_toggle = CaseEvent(
            case_id=rwenzori_case_id,
            kind="location_sharing_toggled",
            actor="client",
            payload={"enabled": True},
            ts=base_time - timedelta(seconds=10),
        )
        await repo.append_event(rwenzori_case_id, ev_toggle)
        rwenzori_events = [ev_toggle]

        for i, pt in enumerate(RWENZORI_BREADCRUMBS):
            t = base_time + timedelta(minutes=i * 4)
            ev_pt = CaseEvent(
                case_id=rwenzori_case_id,
                kind="location_update",
                actor="client",
                payload={
                    "lat": pt["lat"],
                    "lng": pt["lng"],
                    "accuracy_m": 3.0,
                    "ts": t.isoformat(),
                },
                ts=t,
            )
            await repo.append_event(rwenzori_case_id, ev_pt)
            rwenzori_events.append(ev_pt)
        print(f"  ✓ Recorded {len(RWENZORI_BREADCRUMBS)} continuous mountain GPS fixes along Rwenzori Central Circuit.")

        rwenzori_shots = [
            SceneShotSpec(
                ordinal=1,
                kind="overview",
                title="Mountains of the Moon High Orbital Overview",
                caption="High orbital establishing shot over the Albertine Rift Valley and snowcapped Mount Stanley crest.",
                duration_ms=4500,
                camera_intent={"height": 7500.0, "heading": 275.0, "pitch": -35.0, "altitude_basis": "authored"},
                layer_intent={"recorded-route": True, "sightings": True},
            ),
            SceneShotSpec(
                ordinal=2,
                kind="journey_segment",
                title="Bigo Bog & Heather Valley Aerial Glide",
                caption="Mid-altitude glide ascending along Lower Bigo Bog boardwalks and prehistoric giant groundsels.",
                duration_ms=4200,
                camera_intent={"height": 4200.0, "heading": 295.0, "pitch": -28.0, "altitude_basis": "authored"},
                layer_intent={"recorded-route": True, "live-contacts": True},
            ),
            SceneShotSpec(
                ordinal=3,
                kind="sighting",
                title="Lake Bujuku & Mount Stanley Glacier Viewpoint",
                caption="Low alpine approach over Lake Bujuku glacial cirque looking up toward Elena Glacier.",
                duration_ms=5200,
                camera_intent={"height": 4400.0, "heading": 285.0, "pitch": -25.0, "altitude_basis": "authored"},
                layer_intent={"sightings": True},
            ),
            SceneShotSpec(
                ordinal=4,
                kind="reflection",
                title="Margherita Peak Summit 360° Alpine Panorama",
                caption="360-degree summit sweep around Margherita Peak (5,109m) overlooking equatorial glaciers and Congo clouds.",
                duration_ms=5000,
                camera_intent={"height": 5350.0, "heading": 260.0, "pitch": -24.0, "altitude_basis": "authored"},
                layer_intent={"recorded-route": True, "sightings": True},
            ),
        ]

        try:
            scene_draft = await map_repo.create_scene_draft(
                case_id=rwenzori_case_id,
                tenant_id=COMPANY_ID,
                body=SceneDraftCreate(
                    scene_key="rwenzori-margherita-ascent-flyover",
                    title="Rwenzori Margherita Summit 3D Ascent",
                    source_revision="rev-1",
                    audience="community",
                    config={"default_terrain": "ellipsoid", "default_preset": "natural"},
                    shots=rwenzori_shots,
                ),
                actor="system_seed",
            )
            await map_repo.scene_action(scene_draft.id, action="review", expected_revision=1, actor="system_seed")
            await map_repo.scene_action(scene_draft.id, action="publish", expected_revision=2, actor="system_seed")
            print(f"  ✓ Published 4 Rwenzori authored replay shots for case {rwenzori_case_id}.")
        except Exception as exc:
            print(f"  Note on Rwenzori scene creation: {exc}")

        try:
            director = SceneDirectorService(session)
            replay, shots = await director.authorize(rwenzori_case, rwenzori_events)
            await director.publish(replay.id)
            print(f"  ✓ Authorized & published {len(shots)} JourneyReplay timeline shots for Rwenzori case.")
        except Exception as exc:
            print(f"  Note on Rwenzori JourneyReplay creation: {exc}")

        await session.commit()

        print("\n" + "=" * 80)
        print("🎉 1:1 RWENZORI MOUNTAIN EXPEDITION SEEDING FINISHED!")
        print("=" * 80)
        print(f"🏔️ RWENZORI MARGHERITA PEAK SUMMIT EXPEDITION REPLAY:")
        print(f"http://localhost:8000/client/?case_id={rwenzori_case_id}&t={proposal_token}")
        print("=" * 80 + "\n")


async def clean_database():
    print("\n" + "=" * 80)
    print("🧹 PURGING ALL PREVIOUS CASES & MAP/REPLAY DATA")
    print("=" * 80)
    async with session_scope() as session:
        await session.execute(text("PRAGMA foreign_keys = OFF;"))
        tables_to_purge = [
            "location_samples",
            "journey_scene_shots",
            "journey_scenes",
            "journey_replay_shots",
            "journey_replays",
            "aggregated_trail_points",
            "case_media_variants",
            "case_embeddings",
            "case_story_progress",
            "story_media_jobs",
            "story_media",
            "media_processing_jobs",
            "campfire_messages",
            "campfire_turns",
            "campfire_prompts",
            "memoir_jobs",
            "memoir_editions",
            "case_ratings",
            "proposal_artifacts",
            "proposal_acceptances",
            "proposal_access_links",
            "proposal_deliveries",
            "proposal_approvals",
            "proposal_revisions",
            "proposal_drafts",
            "proposal_documents",
            "journey_track_segments",
            "outbox_events",
            "webhook_events",
            "case_events",
            "cases",
        ]
        for tbl in tables_to_purge:
            try:
                await session.execute(text(f"DELETE FROM {tbl}"))
                await session.commit()
                print(f"  ✓ Purged {tbl}")
            except Exception:
                await session.rollback()
        await session.execute(text("PRAGMA foreign_keys = ON;"))
    print("  ✓ Database cleanly purged.\n")


async def main():
    await clean_database()
    await update_active_uganda_case()
    await seed_tanzania_serengeti_case()
    await seed_jinja_white_nile_rafting_case()
    await seed_rwenzori_mountains_case()


if __name__ == "__main__":
    asyncio.run(main())
