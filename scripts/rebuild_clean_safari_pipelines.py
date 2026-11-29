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
"""Purge legacy/orphan Safari pipelines and recreate a clean, zero-orphan dataset.

Preserves all Hotel Fleet tables (``hotel_*``, ``properties``) and the active
company logo asset while rebuilding:
1. All 12 published TourPackages (8 canonical catalogue circuits + 4 Ugandan
   expedition circuits), geo-located photo-backed Lodges, PackageLodge links,
   published PackageItineraryDay rows, approved Points of Interest, and active
   MediaAsset rows.
2. 12 complete Safari pipelines covering every stage of ``SafariJourneyStep``
   and recreating all 5 existing 2D/3D journeys (Uganda Gorilla Circuit,
   Tanzania Great Migration, Jinja White Nile Rafting, Rwenzori Margherita Peak,
   and Mount Elgon & Sipi Falls) plus a complete Bwindi Gorilla Memoir.
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
import os
import shutil
import sys
import uuid
from collections.abc import Sequence
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont
from sqlalchemy import delete, select, text

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

if "DATABASE_URL" not in os.environ and os.environ.get("FORCE_POSTGRES") != "1":
    os.environ["DATABASE_URL"] = "sqlite+aiosqlite:///./safari_cases.db"

from app.adapters.artifacts import content_addressed_artifact_id
from app.adapters.media import get_media_storage
from app.admin_models import (
    LodgeAvailabilityORM,
    LodgeORM,
    MediaAssetORM,
    PackageItineraryDayORM,
    PackageLodgeORM,
    PointOfInterestORM,
    TourPackageORM,
)
from app.admin_repo import AdminRepository
from app.booking_snapshot import booking_snapshot_from_proposal
from app.checklist import build_checklist_for_package, clear_checklist_definitions, set_checklist_definitions
from app.db import (
    CaseRepository,
    ensure_canonical_package_itineraries,
    ensure_default_company,
    seed_campfire_prompt_definitions_for_company,
    seed_catalogue_from_json,
    seed_company_faq_for_company,
    seed_website_landing_for_company,
    session_scope,
)
from app.live_safari import (
    LiveSafariManager,
    make_proposal_token,
)
from app.map_repository import MapRepository
from app.map_schema import SceneDraftCreate, SceneShotSpec
from app.memoir import generate_memoir
from app.road_network import JINJA_NILE_CORRIDORS, snap_to_road_network
from app.scenes.service import SceneDirectorService
from app.settings import get_settings
from app.state_schema import (
    BookingLodgeSnapshot,
    BookingSnapshot,
    CaseEvent,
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
    TravelDocumentRecord,
    TripBriefRecord,
    TripPreferences,
)
from app.tools.catalogue_tools import calculate_package_price
from app.tools.geo import country_for_park, country_for_parks
from app.tools.package_matcher import refresh_db_catalogue
from app.tools.proposal_generator import (
    ProposalAdjustments,
    _build_itinerary,
    build_what_to_expect,
    compute_adjusted_pricing,
    proposal_html_to_pdf,
    render_proposal_html,
    render_proposal_premium_html,
    templates_env,
)
from scripts.seed_rich_safari_maps import (
    RWENZORI_BREADCRUMBS,
    SERENGETI_BREADCRUMBS,
    UGANDA_BREADCRUMBS,
)

COMPANY_ID = "default"
COMPANY_NAME = "Big Ten Safaris"
LOGO_ASSET_ID = "d5e60e2eb24d45aea88dd70e07825a5c"
LOGO_URL = f"/api/admin/media/{LOGO_ASSET_ID}/file"
LANDING_DIR = Path("app/static/client-portal/landing")

MOUNT_ELGON_TRAIL = [
    (1.0784, 34.1755),
    (1.093, 34.185994),
    (1.1076, 34.196489),
    (1.1222, 34.206983),
    (1.1368, 34.217478),
    (1.1514, 34.227972),
    (1.166, 34.238467),
    (1.1806, 34.248961),
    (1.1952, 34.259456),
    (1.2098, 34.26995),
    (1.2244, 34.280444),
    (1.239, 34.290939),
    (1.2536, 34.301433),
    (1.2682, 34.311928),
    (1.2828, 34.322422),
    (1.2974, 34.332917),
    (1.312, 34.343411),
    (1.3266, 34.353906),
    (1.3412, 34.3644),
    (1.33215, 34.3763),
    (1.3231, 34.3882),
    (1.31405, 34.4001),
    (1.305, 34.412),
    (1.291333, 34.423111),
    (1.277667, 34.434222),
    (1.264, 34.445333),
    (1.250333, 34.456444),
    (1.236667, 34.467556),
    (1.223, 34.478667),
    (1.209333, 34.489778),
    (1.195667, 34.500889),
    (1.182, 34.512),
    (1.16675, 34.5195),
    (1.1515, 34.527),
    (1.13625, 34.5345),
    (1.121, 34.542),
]

LODGE_ENRICHMENTS: dict[str, dict[str, Any]] = {
    "lm-public-campsite": {
        "name": "Lake Manyara Public Campsite",
        "park": "Lake Manyara",
        "country": "Tanzania",
        "nightly_rate_usd": 140.0,
        "capacity": 24,
        "lat": -3.6020,
        "lng": 35.8180,
        "hero": "/client/landing/zebra-plains-800.webp",
        "description": "Acacia-shaded campsite overlooking the alkaline Lake Manyara Rift Valley escarpment.",
    },
    "serengeti-public-campsite": {
        "name": "Serengeti Public Campsite",
        "park": "Serengeti",
        "country": "Tanzania",
        "nightly_rate_usd": 180.0,
        "capacity": 24,
        "lat": -2.4410,
        "lng": 34.8260,
        "hero": "/client/landing/migration-crossing-800.webp",
        "description": "Classic canvas tented pitch in Central Serengeti along the Seronera wildlife corridor.",
    },
    "ngorongoro-simba-campsite": {
        "name": "Ngorongoro Simba Campsite",
        "park": "Ngorongoro Crater",
        "country": "Tanzania",
        "nightly_rate_usd": 175.0,
        "capacity": 24,
        "lat": -3.1980,
        "lng": 35.5020,
        "hero": "/client/landing/summit-clouds-800.webp",
        "description": "Highland rim campsite perched at 2,300m above the Ngorongoro Caldera dawn mist.",
    },
    "tarangire-safari-lodge": {
        "name": "Tarangire Safari Lodge",
        "park": "Tarangire",
        "country": "Tanzania",
        "nightly_rate_usd": 390.0,
        "capacity": 35,
        "lat": -3.8310,
        "lng": 35.9520,
        "hero": "/client/landing/desert-elephants-800.webp",
        "description": "Panorama bluff tents above the Tarangire River baobab and elephant corridor.",
    },
    "ngorongoro-serena": {
        "name": "Ngorongoro Serena Safari Lodge",
        "park": "Ngorongoro Crater",
        "country": "Tanzania",
        "nightly_rate_usd": 520.0,
        "capacity": 40,
        "lat": -3.2040,
        "lng": 35.4890,
        "hero": "/client/landing/crater-lake-800.webp",
        "description": "Stone-clad rim sanctuary carved into ancient volcanic rock facing the crater floor.",
    },
    "serengeti-serena": {
        "name": "Serengeti Serena Safari Lodge",
        "park": "Serengeti",
        "country": "Tanzania",
        "nightly_rate_usd": 540.0,
        "capacity": 44,
        "lat": -2.4120,
        "lng": 34.7650,
        "hero": "/client/landing/cheetah-family-800.webp",
        "description": "Rondavel suites nestled on an acacia ridge overlooking the western migration plains.",
    },
    "manyara-tree-lodge": {
        "name": "andBeyond Lake Manyara Tree Lodge",
        "park": "Lake Manyara",
        "country": "Tanzania",
        "nightly_rate_usd": 1150.0,
        "capacity": 18,
        "lat": -3.6580,
        "lng": 35.7880,
        "hero": "/client/landing/uganda-poster-800.webp",
        "description": "Stilted mahogany treehouse suites hidden inside ancient groundwater forest.",
    },
    "tarangire-treetops": {
        "name": "Tarangire Treetops",
        "park": "Tarangire",
        "country": "Tanzania",
        "nightly_rate_usd": 980.0,
        "capacity": 20,
        "lat": -3.8500,
        "lng": 36.0000,
        "hero": "/client/landing/desert-elephants-800.webp",
        "description": "Elevated open-front treehouses wrapped around centuries-old marula and baobab trees.",
    },
    "ngorongoro-crater-lodge": {
        "name": "andBeyond Ngorongoro Crater Lodge",
        "park": "Ngorongoro Crater",
        "country": "Tanzania",
        "nightly_rate_usd": 1650.0,
        "capacity": 24,
        "lat": -3.1920,
        "lng": 35.4810,
        "hero": "/client/landing/summit-clouds-800.webp",
        "description": "Opulent Maasai-baroque suites cantilevered directly on the western crater rim.",
    },
    "singita-sasakwa": {
        "name": "Singita Sasakwa Lodge",
        "park": "Serengeti",
        "country": "Tanzania",
        "nightly_rate_usd": 2100.0,
        "capacity": 18,
        "lat": -1.9640,
        "lng": 34.4820,
        "hero": "/client/landing/balloon-canopy-800.webp",
        "description": "Edwardian manor overlooking the Grumeti Reserve plains along the Great Migration path.",
    },
    "arusha-coffee-lodge": {
        "name": "Arusha Coffee Lodge",
        "park": "Arusha National Park",
        "country": "Tanzania",
        "nightly_rate_usd": 620.0,
        "capacity": 30,
        "lat": -3.3670,
        "lng": 36.6830,
        "hero": "/client/landing/crater-lake-800.webp",
        "description": "Plantation cottages set amid working bourbon arabica groves beneath Mount Meru.",
    },
    "highlands-ngorongoro": {
        "name": "The Highlands Ngorongoro",
        "park": "Ngorongoro Conservation Area",
        "country": "Tanzania",
        "nightly_rate_usd": 1120.0,
        "capacity": 16,
        "lat": -3.2160,
        "lng": 35.5340,
        "hero": "/client/landing/summit-clouds-800.webp",
        "description": "Geodesic canvas domes on the high Olmoti Volcano slopes above Empakaai Crater.",
    },
    "four-seasons-serengeti": {
        "name": "Four Seasons Safari Lodge Serengeti",
        "park": "Serengeti",
        "country": "Tanzania",
        "nightly_rate_usd": 1480.0,
        "capacity": 36,
        "lat": -2.4500,
        "lng": 34.9000,
        "hero": "/client/landing/lion-pride-800.webp",
        "description": "Infinity-pool savannah sanctuary overlooking an active Seronera elephant waterhole.",
    },
    "sayari-camp-mara": {
        "name": "Sayari Camp Mara River",
        "park": "Serengeti",
        "country": "Tanzania",
        "nightly_rate_usd": 1390.0,
        "capacity": 20,
        "lat": -1.5500,
        "lng": 35.0500,
        "hero": "/client/landing/balloon-sky-800.webp",
        "description": "Solar-powered riverfront suites steps from the Northern Serengeti Mara crossing points.",
    },
    "naivasha-sopa": {
        "name": "Lake Naivasha Sopa Resort",
        "park": "Lake Naivasha",
        "country": "Kenya",
        "nightly_rate_usd": 360.0,
        "capacity": 48,
        "lat": -0.7680,
        "lng": 36.3820,
        "hero": "/client/landing/jinja-nile-calm-kayak-800.webp",
        "description": "Acacia-parkland cottages bordering Crescent Island and resident giraffe herds.",
    },
    "mara-serena": {
        "name": "Mara Serena Safari Lodge",
        "park": "Masai Mara",
        "country": "Kenya",
        "nightly_rate_usd": 590.0,
        "capacity": 40,
        "lat": -1.4040,
        "lng": 35.0120,
        "hero": "/client/landing/lion-pride-800.webp",
        "description": "Hilltop Maasai-inspired lodge commanding sweeping views of the Mara Triangle.",
    },
    "mara-angama": {
        "name": "Angama Mara",
        "park": "Masai Mara",
        "country": "Kenya",
        "nightly_rate_usd": 1580.0,
        "capacity": 24,
        "lat": -1.3650,
        "lng": 34.9620,
        "hero": "/client/landing/balloon-canopy-800.webp",
        "description": "Glass-fronted tented pavilions suspended 300 meters above the Great Rift floor.",
    },
    "amboseli-tortilis": {
        "name": "Tortilis Camp Amboseli",
        "park": "Amboseli",
        "country": "Kenya",
        "nightly_rate_usd": 1080.0,
        "capacity": 20,
        "lat": -2.6950,
        "lng": 37.2120,
        "hero": "/client/landing/desert-elephants-800.webp",
        "description": "Thatched bush tents facing Mount Kilimanjaro and giant-tusker elephant families.",
    },
    "mburo-eagle-nest": {
        "name": "Mihingo Lodge",
        "park": "Lake Mburo",
        "country": "Uganda",
        "nightly_rate_usd": 520.0,
        "capacity": 22,
        "lat": -0.6200,
        "lng": 30.9450,
        "hero": "/client/landing/lodge-mihingo-kopje-800.webp",
        "description": "Granite kopje eco-lodge perched above savanna salt licks and Lake Mburo wetlands.",
    },
    "mweya-safari-lodge": {
        "name": "Mweya Safari Lodge",
        "park": "Queen Elizabeth National Park",
        "country": "Uganda",
        "nightly_rate_usd": 490.0,
        "capacity": 36,
        "lat": -0.2500,
        "lng": 29.9200,
        "hero": "/client/landing/kazinga-hippos-800.webp",
        "description": "Peninsula lodge overlooking the hippo-lined Kazinga Channel and Lake Edward.",
    },
    "bwindi-gorilla-safari-lodge": {
        "name": "Bwindi Gorilla Safari Lodge",
        "park": "Bwindi Impenetrable Forest",
        "country": "Uganda",
        "nightly_rate_usd": 680.0,
        "capacity": 22,
        "lat": -1.0330,
        "lng": 29.6800,
        "hero": "/client/landing/lodge-bwindi-forest-villa-800.webp",
        "description": "Timber-and-thatch forest cottages minutes from the Rushaga and Buhoma trailheads.",
    },
    "birdnest-resort-bunyonyi": {
        "name": "Birdnest Resort Lake Bunyonyi",
        "park": "Lake Bunyonyi",
        "country": "Uganda",
        "nightly_rate_usd": 380.0,
        "capacity": 24,
        "lat": -1.2850,
        "lng": 29.9850,
        "hero": "/client/landing/lake-bunyonyi-800.webp",
        "description": "Lakeside terraced sanctuary overlooking Lake Bunyonyi's 29 bilharzia-free islands.",
    },
    "lodge-explorers-river-camp": {
        "name": "Nile River Explorers River Camp (Bujagali)",
        "park": "Upper Victoria Nile Reserve",
        "country": "Uganda",
        "nightly_rate_usd": 190.0,
        "capacity": 32,
        "lat": 0.4841,
        "lng": 33.1636,
        "hero": "/client/landing/jinja-bujagali-camp-800.webp",
        "description": "Cliffside Bujagali basecamp overlooking the Upper Victoria Nile launch rapids.",
    },
    "lodge-the-haven-jinja": {
        "name": "The Haven Eco River Lodge",
        "park": "Upper Victoria Nile Reserve",
        "country": "Uganda",
        "nightly_rate_usd": 290.0,
        "capacity": 24,
        "lat": 0.5427,
        "lng": 33.0896,
        "hero": "/client/landing/jinja-bungee-gorge-800.webp",
        "description": "Peaceful thatched bandas perched above the roaring white-water headwaters near Overtime.",
    },
    "lodge-wildwaters-island": {
        "name": "Lemala Wildwaters Private River Island Lodge",
        "park": "Upper Victoria Nile Reserve",
        "country": "Uganda",
        "nightly_rate_usd": 790.0,
        "capacity": 20,
        "lat": 0.5950,
        "lng": 33.0530,
        "hero": "/client/landing/jinja-source-nile-boat-800.webp",
        "description": "Mid-stream forested granite island suite reachable only by boat near Kalagala Falls.",
    },
    "rwenzori-nyakalengija": {
        "name": "Nyakalengija RMS Basecamp & Ibanda Gateway",
        "park": "Rwenzori Mountains National Park",
        "country": "Uganda",
        "nightly_rate_usd": 240.0,
        "capacity": 20,
        "lat": 0.3486,
        "lng": 30.0250,
        "hero": "/client/landing/rwenzori-trail-sun-800.webp",
        "description": "Alpine trailhead basecamp at 1,615m below the towering Mubuku River valley.",
    },
    "rwenzori-nyabitaba-hut": {
        "name": "Nyabitaba Alpine Hut (Mubuku Ridge)",
        "park": "Rwenzori Mountains National Park",
        "country": "Uganda",
        "nightly_rate_usd": 280.0,
        "capacity": 20,
        "lat": 0.3595,
        "lng": 29.9650,
        "hero": "/client/landing/rwenzori-boardwalk-800.webp",
        "description": "Montane heather ridge hut at 2,651m with views toward the Portal Peaks.",
    },
    "rwenzori-john-matte-hut": {
        "name": "John Matte Hut & Lower Bigo Bog",
        "park": "Rwenzori Mountains National Park",
        "country": "Uganda",
        "nightly_rate_usd": 310.0,
        "capacity": 18,
        "lat": 0.3750,
        "lng": 29.9150,
        "hero": "/client/landing/rwenzori-giant-lobelia-800.webp",
        "description": "Afro-alpine camp at 3,505m facing the hanging glaciers of Mount Stanley.",
    },
    "rwenzori-bujuku-hut": {
        "name": "Bujuku Alpine Hut (Lake Bujuku)",
        "park": "Rwenzori Mountains National Park",
        "country": "Uganda",
        "nightly_rate_usd": 340.0,
        "capacity": 18,
        "lat": 0.3820,
        "lng": 29.8850,
        "hero": "/client/landing/rwenzori-lake-800.webp",
        "description": "High-altitude glacial cirque refuge at 3,962m beneath Mount Speke and Mount Baker.",
    },
    "rwenzori-elena-hut": {
        "name": "Elena Glacier High Camp",
        "park": "Rwenzori Mountains National Park",
        "country": "Uganda",
        "nightly_rate_usd": 390.0,
        "capacity": 16,
        "lat": 0.3840,
        "lng": 29.8780,
        "hero": "/client/landing/rwenzori-glacier-800.webp",
        "description": "Rocky summit-staging hut at 4,541m on the edge of the Elena and Margherita glaciers.",
    },
    "elgon-mbale-gateway": {
        "name": "Mbale Gateway Base Lodge",
        "park": "Mount Elgon National Park",
        "country": "Uganda",
        "nightly_rate_usd": 220.0,
        "capacity": 28,
        "lat": 1.0784,
        "lng": 34.1755,
        "hero": "/client/landing/mbale-wanale-ridge-800.webp",
        "description": "Foothills staging lodge in Mbale beneath Wanale Ridge and Mount Elgon approaches.",
    },
    "elgon-sipi-falls-lodge": {
        "name": "Sipi Falls Triple Cascade Lodge",
        "park": "Mount Elgon National Park",
        "country": "Uganda",
        "nightly_rate_usd": 310.0,
        "capacity": 24,
        "lat": 1.3412,
        "lng": 34.3644,
        "hero": "/client/landing/elgon-sipi-lodge-800.webp",
        "description": "Cliff-edge bandas overlooking Sipi's 100-meter waterfall gorge and Bugisu coffee farms.",
    },
    "elgon-kapkwai-camp": {
        "name": "Kapkwai Forest Exploration Camp",
        "park": "Mount Elgon National Park",
        "country": "Uganda",
        "nightly_rate_usd": 260.0,
        "capacity": 20,
        "lat": 1.3050,
        "lng": 34.4120,
        "hero": "/client/landing/uganda-poster-800.webp",
        "description": "Montane bamboo and Podocarpus forest camp at the Kapkwai climbing gateway.",
    },
    "elgon-mude-cave-camp": {
        "name": "Mude Cave Alpine Camp",
        "park": "Mount Elgon National Park",
        "country": "Uganda",
        "nightly_rate_usd": 280.0,
        "capacity": 20,
        "lat": 1.1820,
        "lng": 34.5120,
        "hero": "/client/landing/summit-group-800.webp",
        "description": "High-altitude moorland camp at 3,500m preparing trekkers for Wagagai Peak and the caldera.",
    },
    "bisate-lodge": {
        "name": "Bisate Lodge",
        "park": "Volcanoes National Park",
        "country": "Rwanda",
        "nightly_rate_usd": 1750.0,
        "capacity": 12,
        "lat": -1.4540,
        "lng": 29.5280,
        "hero": "/client/landing/volcanoes-virunga-bisate-800.webp",
        "description": "Forest-canopy spherical villas sculpted into an eroded Virunga volcanic amphitheatre.",
    },
    "zanzibar-white-sand-villa": {
        "name": "White Sand Luxury Villas & Spa",
        "park": "Zanzibar Coast",
        "country": "Tanzania",
        "nightly_rate_usd": 820.0,
        "capacity": 28,
        "lat": -6.2710,
        "lng": 39.5320,
        "hero": "/client/landing/zanzibar-beach-800.webp",
        "description": "Private oceanfront pool villas framed by turquoise reef lagoons on Paje Beach.",
    },
}

PACKAGE_CHECKLIST_EXTRAS: dict[str, list[dict[str, str]]] = {
    "tz-serengeti-budget-camping-6d": [
        {"key": "tz_evisa_camp", "label": "Tanzania e-Visa & Yellow Fever certificate"},
    ],
    "tz-serengeti-classic-7d": [
        {"key": "tz_evisa_classic", "label": "Tanzania e-Visa & soft-sided 15kg flight duffel"},
    ],
    "tz-northern-circuit-luxury-9d": [
        {"key": "balloon_flight_form", "label": "Hot air balloon flight weight & dawn pickup brief"},
        {"key": "tz_luxury_visa", "label": "Tanzania e-Visa & Yellow Fever certificate"},
    ],
    "ke-masai-mara-classic-6d": [
        {"key": "ke_eta_classic", "label": "Kenya eTA travel authorization"},
    ],
    "ke-masai-mara-luxury-8d": [
        {"key": "ke_eta_luxury", "label": "Kenya eTA authorization & bush-flight luggage check"},
    ],
    "ug-bwindi-gorilla-classic-5d": [
        {"key": "gorilla_permit", "label": "UWA Bwindi Gorilla Trekking Permit"},
        {"key": "trekking_boots", "label": "Waterproof hiking boots, gaiters & gardening gloves check"},
    ],
    "rw-volcanoes-luxury-4d": [
        {"key": "rdb_gorilla_permit", "label": "RDB Volcanoes Gorilla Trekking Permit"},
    ],
    "zz-zanzibar-beach-addon-4d": [
        {"key": "zanzibar_insurance", "label": "Zanzibar inbound travel insurance policy"},
    ],
    "ug-gorilla-primate-luxury-7d": [
        {"key": "gorilla_permit", "label": "UWA Bwindi Gorilla Trekking Permit"},
        {"key": "ea_tourist_visa", "label": "Uganda / East Africa Tourist Visa & Yellow Fever proof"},
    ],
    "ug-jinja-nile-rafting-2d": [
        {"key": "river_waiver", "label": "Nile Grade 5 River Safety Waiver & swimmer check"},
    ],
    "ug-rwenzori-margherita-summit-8d": [
        {"key": "uwa_mountaineering_permit", "label": "UWA Rwenzori Mountaineering Permit & alpine rescue insurance"},
        {"key": "glacier_kit", "label": "Crampons, ice axe, harness & sub-zero thermal kit check"},
    ],
    "ug-mount-elgon-sipi-trek-5d": [
        {"key": "elgon_trek_permit", "label": "UWA Mount Elgon & Sipi Falls Trekking Permit"},
    ],
}

EXPEDITION_PACKAGES: list[dict[str, Any]] = [
    {
        "id": "ug-gorilla-primate-luxury-7d",
        "name": "Uganda Gorilla & Primate Luxury Circuit",
        "tier": "luxury",
        "duration_days": 7,
        "parks": [
            "Lake Mburo",
            "Queen Elizabeth National Park",
            "Bwindi Impenetrable Forest",
            "Lake Bunyonyi",
        ],
        "price_usd": 7600.0,
        "includes": [
            "UWA mountain gorilla trekking permits (Buhoma/Rushaga)",
            "Kazinga Channel private boat cruise",
            "4x4 luxury Land Cruiser with specialist guide",
            "Full-board eco-luxury lodges across 4 ecosystems",
        ],
        "excludes": ["International flights", "Gratuities"],
        "best_months": ["jun", "jul", "aug", "sep", "dec", "jan", "feb"],
        "hero": "/client/landing/rwenzori-boardwalk-800.webp",
        "lodges": [
            ("mburo-eagle-nest", 1),
            ("mweya-safari-lodge", 2),
            ("bwindi-gorilla-safari-lodge", 2),
            ("birdnest-resort-bunyonyi", 2),
        ],
        "days": [
            (1, "Entebbe Arrival & Lake Mburo Rock Sanctuary", "Lake Mburo", "mburo-eagle-nest", "Meet your specialist guide at Entebbe, cross the Equator, and settle into Mihingo Lodge above Lake Mburo for a sunset bush walk.", ["Lunch", "Dinner"]),
            (2, "Kazinga Channel Boat Cruise & Crater Rim", "Queen Elizabeth National Park", "mweya-safari-lodge", "Drive west across Ankole grasslands to Queen Elizabeth NP for a private boat glide past hippos and Nile crocodiles.", ["Breakfast", "Lunch", "Dinner"]),
            (3, "Bunyaruguru Volcanic Craters & Savannah Track", "Queen Elizabeth National Park", "mweya-safari-lodge", "Dawn explosion-crater drive beneath the distant Rwenzori peaks followed by afternoon lion tracking.", ["Breakfast", "Lunch", "Dinner"]),
            (4, "Ishasha Tree-Climbing Lions to Bwindi Canopy", "Bwindi Impenetrable Forest", "bwindi-gorilla-safari-lodge", "Search fig-tree limbs in southern Ishasha for resting lions before climbing into the cool mist of Bwindi.", ["Breakfast", "Lunch", "Dinner"]),
            (5, "Mountain Gorilla Trekking in Bwindi", "Bwindi Impenetrable Forest", "bwindi-gorilla-safari-lodge", "Full guided forest trek with UWA rangers to spend one unforgettable hour with a habituated mountain gorilla family.", ["Breakfast", "Packed Lunch", "Dinner"]),
            (6, "Bwindi Ridge Trail to Lake Bunyonyi", "Lake Bunyonyi", "birdnest-resort-bunyonyi", "Morning Batwa cultural trail above Buhoma followed by scenic highlands descent to terraced Lake Bunyonyi.", ["Breakfast", "Lunch", "Dinner"]),
            (7, "Dugout Canoe Dawn & Return Flight", "Lake Bunyonyi", "birdnest-resort-bunyonyi", "Sunrise canoe paddle across island channels before flight transfer back to Entebbe International Airport.", ["Breakfast", "Lunch"]),
        ],
    },
    {
        "id": "ug-jinja-nile-rafting-2d",
        "name": "Nile River Explorers: Grade 5 White Water Rafting",
        "tier": "classic",
        "duration_days": 2,
        "parks": ["Upper Victoria Nile Reserve"],
        "price_usd": 580.0,
        "includes": [
            "Full-day Grade 5 Victoria Nile white water rafting",
            "Expert safety kayakers and safety raft escort",
            "Mid-river pineapple feast and take-out wraps",
            "Overnight Nile River Explorers Camp & Haven overlook",
        ],
        "excludes": ["Transport from Entebbe if booked flight-only"],
        "best_months": ["jan", "feb", "mar", "jun", "jul", "aug", "sep", "dec"],
        "hero": "/client/landing/nile-rafting-800.webp",
        "lodges": [
            ("lodge-explorers-river-camp", 1),
            ("lodge-wildwaters-island", 1),
        ],
        "days": [
            (1, "Bujagali Briefing, Overtime Drop & Itanda Falls", "Upper Victoria Nile Reserve", "lodge-explorers-river-camp", "Breakfast above the Nile, capsize drills, then tackle Overtime (Grade 5), Retrospect, Bubugo, and Itanda's The Bad Place.", ["Breakfast", "River Feast", "Dinner"]),
            (2, "Kalagala Island Morning & Sunset Nile Farewell", "Upper Victoria Nile Reserve", "lodge-wildwaters-island", "Relaxed morning overlooking rushing Kalagala cataracts before high-res GoPro media review and transfer.", ["Breakfast", "Lunch"]),
        ],
    },
    {
        "id": "ug-rwenzori-margherita-summit-8d",
        "name": "Rwenzori Mountains of the Moon: Margherita Peak Summit",
        "tier": "luxury",
        "duration_days": 8,
        "parks": ["Rwenzori Mountains National Park"],
        "price_usd": 8450.0,
        "includes": [
            "UWA Rwenzori trekking permits and UIAGM/RMS mountain guides",
            "Dedicated alpine porters, chef and private hut bookings",
            "Technical glacier ropes, crampons and summit support",
            "Pre/post trek comfortable camp transfers from Kasese/Entebbe",
        ],
        "excludes": ["Personal thermal sleeping bag (-10C rated)"],
        "best_months": ["jan", "feb", "jun", "jul", "aug", "dec"],
        "hero": "/client/landing/rwenzori-glacier-800.webp",
        "lodges": [
            ("rwenzori-nyakalengija", 1),
            ("rwenzori-nyabitaba-hut", 1),
            ("rwenzori-john-matte-hut", 2),
            ("rwenzori-bujuku-hut", 1),
            ("rwenzori-elena-hut", 2),
        ],
        "days": [
            (1, "Nyakalengija Basecamp Gear Check (1,615m)", "Rwenzori Mountains National Park", "rwenzori-nyakalengija", "Arrive at the foothills in Ibanda for equipment weighing and guide briefing facing the Portal Peaks.", ["Lunch", "Dinner"]),
            (2, "Mubuku River Ascent to Nyabitaba Hut (2,651m)", "Rwenzori Mountains National Park", "rwenzori-nyabitaba-hut", "Hike through montane fern forest and elephant grass to the first high ridge cabin.", ["Breakfast", "Lunch", "Dinner"]),
            (3, "Kurt Shafer Bridge & Bamboo Zone to John Matte (3,505m)", "Rwenzori Mountains National Park", "rwenzori-john-matte-hut", "Cross roaring glacial rivers through heather forest draped in Old Man's Beard lichen.", ["Breakfast", "Lunch", "Dinner"]),
            (4, "Bigo Bog Boardwalks & Giant Lobelias", "Rwenzori Mountains National Park", "rwenzori-john-matte-hut", "Acclimatisation trek across the Lower Bigo Bog boardwalks amid giant groundsels and lobelias.", ["Breakfast", "Lunch", "Dinner"]),
            (5, "Lake Bujuku Glacial Cirque (3,962m)", "Rwenzori Mountains National Park", "rwenzori-bujuku-hut", "Follow the Upper Bigo Bog Valley into the dramatic amphitheatre walled by Mount Stanley, Speke, and Baker.", ["Breakfast", "Lunch", "Dinner"]),
            (6, "Scott Elliot Pass to Elena Glacier High Camp (4,541m)", "Rwenzori Mountains National Park", "rwenzori-elena-hut", "Scramble granite boulders beside alpine tarns to reach the snowline staging camp.", ["Breakfast", "Lunch", "Dinner"]),
            (7, "Margherita Peak Summit (5,109m) & Elena Descent", "Rwenzori Mountains National Park", "rwenzori-elena-hut", "Pre-dawn roped glacier traverse across the Stanley Plateau to Africa's third-highest summit.", ["Breakfast", "Summit Rations", "Dinner"]),
            (8, "Descent to Nyakalengija & Celebration Transfer", "Rwenzori Mountains National Park", "rwenzori-nyakalengija", "Descend through the emerald Mubuku gorge back to basecamp for warm showers and certificate presentation.", ["Breakfast", "Lunch"]),
        ],
    },
    {
        "id": "ug-mount-elgon-sipi-trek-5d",
        "name": "Mount Elgon Caldera & Sipi Falls Trek",
        "tier": "classic",
        "duration_days": 5,
        "parks": ["Mount Elgon National Park"],
        "price_usd": 3250.0,
        "includes": [
            "UWA Mount Elgon conservation and trekking permits",
            "Sipi Falls guided abseil & Bugisu Arabica coffee experience",
            "Porters, mountain chef, and highland camp logistics",
            "4x4 transfer from Entebbe/Kampala via Jinja and Mbale",
        ],
        "excludes": ["International flights"],
        "best_months": ["jan", "feb", "mar", "jun", "jul", "aug", "sep", "dec"],
        "hero": "/client/landing/rwenzori-trail-sun-800.webp",
        "lodges": [
            ("elgon-mbale-gateway", 1),
            ("elgon-sipi-falls-lodge", 1),
            ("elgon-kapkwai-camp", 1),
            ("elgon-mude-cave-camp", 2),
        ],
        "days": [
            (1, "Mbale Foothills Assembly & Wanale Ridge", "Mount Elgon National Park", "elgon-mbale-gateway", "Arrive in Mbale, meet your mountain crew, and organize daypacks below Wanale's basalt cliffs.", ["Lunch", "Dinner"]),
            (2, "Sipi Falls Triple Cascade & Coffee Highlands", "Mount Elgon National Park", "elgon-sipi-falls-lodge", "Trace the 100-meter Sipi cascades and roast sun-dried Bugisu coffee above the Karamoja plains.", ["Breakfast", "Lunch", "Dinner"]),
            (3, "Kapkwai Forest Belt to Mude Cave Camp (3,500m)", "Mount Elgon National Park", "elgon-kapkwai-camp", "Climb from Kapkwai Exploration Center through giant bamboo and Podocarpus forest onto alpine moorland.", ["Breakfast", "Lunch", "Dinner"]),
            (4, "Wagagai Peak (4,321m) & Volcanic Caldera Rim", "Mount Elgon National Park", "elgon-mude-cave-camp", "Dawn summit push to Wagagai Peak overlooking the largest intact volcanic caldera on Earth.", ["Breakfast", "Lunch", "Dinner"]),
            (5, "Sasa Descent & Return Journey to Entebbe", "Mount Elgon National Park", "elgon-mude-cave-camp", "Scenic moorland descent to Sasa Gate with celebratory lunch overlooking Sipi Valley.", ["Breakfast", "Lunch"]),
        ],
    },
]

NORTHERN_CIRCUIT_LODGES: list[tuple[str, int]] = [
    ("arusha-coffee-lodge", 1),
    ("tarangire-treetops", 2),
    ("highlands-ngorongoro", 2),
    ("four-seasons-serengeti", 2),
    ("sayari-camp-mara", 2),
]

APPROVED_POIS: list[dict[str, Any]] = [
    {
        "id": "map-example-lion-pride",
        "name": "Ranger lion pride observation",
        "category": "wildlife",
        "park": "Serengeti",
        "thing_kind": "wildlife",
        "category_slug": "waterhole",
        "species_slugs": ["lion"],
        "tags": ["big_five", "conservation"],
        "provenance": "guide",
        "lat": -2.333,
        "lng": 34.833,
        "radius": 3000.0,
        "hero": "/client/landing/lion-pride-800.webp",
        "description": "Long-standing Moru and Seronera pride territory favored during morning game drives.",
    },
    {
        "id": "map-example-elephant-herd",
        "name": "Elephant herd observation",
        "category": "wildlife",
        "park": "Serengeti",
        "thing_kind": "wildlife",
        "category_slug": "waterhole",
        "species_slugs": ["african-elephant"],
        "tags": ["big_five", "conservation"],
        "provenance": "operator",
        "lat": -2.427,
        "lng": 34.881,
        "radius": 2500.0,
        "hero": "/client/landing/desert-elephants-800.webp",
        "description": "Seronera riverine crossing favored by breeding matriarch herds at dusk.",
    },
    {
        "id": "map-example-migration-corridor",
        "name": "Great migration corridor",
        "category": "event",
        "park": "Serengeti",
        "thing_kind": "event",
        "category_slug": "event",
        "species_slugs": ["wildebeest"],
        "tags": ["migration", "seasonal"],
        "provenance": "operator",
        "lat": -2.255,
        "lng": 34.773,
        "radius": 5000.0,
        "hero": "/client/landing/migration-crossing-800.webp",
        "description": "Primary seasonal wildebeest and zebra column pathway toward Northern Serengeti.",
    },
    {
        "id": "poi-seronera-balloon",
        "name": "Seronera Dawn Balloon Launchpad",
        "category": "experience",
        "park": "Serengeti",
        "thing_kind": "place",
        "category_slug": "viewpoint",
        "species_slugs": ["hot-air-balloon"],
        "tags": ["balloon", "sunrise"],
        "provenance": "operator",
        "lat": -2.4500,
        "lng": 34.9000,
        "radius": 1500.0,
        "hero": "/client/landing/balloon-canopy-800.webp",
        "description": "Pre-dawn launch site for silent low-level balloon drifts across Central Serengeti.",
    },
    {
        "id": "poi-mara-river-crossing-4",
        "name": "Kogatende Mara River Crossing #4",
        "category": "event",
        "park": "Serengeti",
        "thing_kind": "event",
        "category_slug": "event",
        "species_slugs": ["wildebeest", "nile-crocodile"],
        "tags": ["migration", "river-crossing"],
        "provenance": "guide",
        "lat": -1.5500,
        "lng": 35.0500,
        "radius": 2000.0,
        "hero": "/client/landing/migration-crossing-800.webp",
        "description": "Iconic granite crossing point where northern herds ford the Mara River.",
    },
    {
        "id": "poi-ngorongoro-caldera-floor",
        "name": "Ngorongoro Black Rhino Caldera Sanctuary",
        "category": "wildlife",
        "park": "Ngorongoro Crater",
        "thing_kind": "wildlife",
        "category_slug": "wildlife",
        "species_slugs": ["black-rhino", "flamingo"],
        "tags": ["big_five", "caldera"],
        "provenance": "guide",
        "lat": -3.2160,
        "lng": 35.5340,
        "radius": 3500.0,
        "hero": "/client/landing/crater-lake-800.webp",
        "description": "Grassland basin and soda lake shoreline protecting critically endangered black rhinos.",
    },
    {
        "id": "poi-tarangire-baobab-river",
        "name": "Tarangire Baobab & Elephant Riverbed",
        "category": "wildlife",
        "park": "Tarangire",
        "thing_kind": "wildlife",
        "category_slug": "waterhole",
        "species_slugs": ["african-elephant"],
        "tags": ["elephants", "baobab"],
        "provenance": "guide",
        "lat": -3.8500,
        "lng": 36.0000,
        "radius": 2500.0,
        "hero": "/client/landing/desert-elephants-800.webp",
        "description": "Dry-season sand-river springs beneath thousand-year-old baobabs.",
    },
    {
        "id": "poi-manyara-groundwater",
        "name": "Lake Manyara Hippo & Flamingo Marsh",
        "category": "wildlife",
        "park": "Lake Manyara",
        "thing_kind": "wildlife",
        "category_slug": "waterhole",
        "species_slugs": ["hippopotamus", "flamingo"],
        "tags": ["rift_valley", "birding"],
        "provenance": "operator",
        "lat": -3.6000,
        "lng": 35.8167,
        "radius": 2200.0,
        "hero": "/client/landing/zebra-plains-800.webp",
        "description": "Shallow soda flats backed by towering Great Rift Valley mahogany forest.",
    },
    {
        "id": "poi-zanzibar-mnemba-atoll",
        "name": "Paje Reef & Stone Town Spice Coast",
        "category": "coastal",
        "park": "Zanzibar Coast",
        "thing_kind": "place",
        "category_slug": "viewpoint",
        "species_slugs": ["sea-turtle"],
        "tags": ["coastal", "snorkeling"],
        "provenance": "operator",
        "lat": -6.1357,
        "lng": 39.3621,
        "radius": 3000.0,
        "hero": "/client/landing/zanzibar-beach-800.webp",
        "description": "Turquoise Indian Ocean coral gardens and historic spice farm coastline.",
    },
    {
        "id": "poi-masai-mara-talek",
        "name": "Masai Mara Cheetah & Ballon Triangle Overlook",
        "category": "wildlife",
        "park": "Masai Mara",
        "thing_kind": "wildlife",
        "category_slug": "viewpoint",
        "species_slugs": ["cheetah", "lion"],
        "tags": ["big_cats", "savannah"],
        "provenance": "guide",
        "lat": -1.5000,
        "lng": 35.1500,
        "radius": 3000.0,
        "hero": "/client/landing/cheetah-family-800.webp",
        "description": "Open termite-mound grasslands frequented by cheetahs scanning for Thomson gazelles.",
    },
    {
        "id": "poi-amboseli-kilimanjaro-marsh",
        "name": "Amboseli Observation Hill & Tusker Swamps",
        "category": "wildlife",
        "park": "Amboseli",
        "thing_kind": "wildlife",
        "category_slug": "viewpoint",
        "species_slugs": ["african-elephant"],
        "tags": ["elephants", "kilimanjaro"],
        "provenance": "operator",
        "lat": -2.6500,
        "lng": 37.2667,
        "radius": 2800.0,
        "hero": "/client/landing/desert-elephants-800.webp",
        "description": "Kilimanjaro meltwater marshes hosting Africa's most iconic giant-tusker herds.",
    },
    {
        "id": "poi-naivasha-crescent",
        "name": "Lake Naivasha Crescent Walking Sanctuary",
        "category": "wildlife",
        "park": "Lake Naivasha",
        "thing_kind": "place",
        "category_slug": "viewpoint",
        "species_slugs": ["giraffe", "zebra"],
        "tags": ["walking_safari", "lake"],
        "provenance": "operator",
        "lat": -0.7610,
        "lng": 36.3640,
        "radius": 2000.0,
        "hero": "/client/landing/zebra-plains-800.webp",
        "description": "Predator-free caldera peninsula ideal for guided walking safaris beside giraffes.",
    },
    {
        "id": "poi-volcanoes-kinigi",
        "name": "Volcanoes Kinigi Mountain Gorilla Trailhead",
        "category": "wildlife",
        "park": "Volcanoes National Park",
        "thing_kind": "wildlife",
        "category_slug": "trailhead",
        "species_slugs": ["mountain-gorilla", "golden-monkey"],
        "tags": ["gorillas", "virunga"],
        "provenance": "guide",
        "lat": -1.4560,
        "lng": 29.5320,
        "radius": 2500.0,
        "hero": "/client/landing/volcanoes-virunga-bisate-800.webp",
        "description": "Mist-wrapped bamboo gateway below Mount Karisimbi and Sabyinyo for RDB briefings.",
    },
    {
        "id": "poi-mburo-kopjes",
        "name": "Lake Mburo Acacia Kopjes & Salt Lick",
        "category": "wildlife",
        "park": "Lake Mburo",
        "thing_kind": "wildlife",
        "category_slug": "waterhole",
        "species_slugs": ["burchells-zebra", "eland"],
        "tags": ["uganda", "savanna"],
        "provenance": "guide",
        "lat": -0.6200,
        "lng": 30.9450,
        "radius": 2000.0,
        "hero": "/client/landing/lodge-mihingo-kopje-800.webp",
        "description": "Golden acacia plains alive with zebra, impala, and Uganda's largest antelope, the eland.",
    },
    {
        "id": "poi-kazinga-hippos",
        "name": "Kazinga Channel Hippo & Fish Eagle Reach",
        "category": "wildlife",
        "park": "Queen Elizabeth National Park",
        "thing_kind": "wildlife",
        "category_slug": "waterhole",
        "species_slugs": ["hippopotamus", "cape-buffalo"],
        "tags": ["boat_safari", "wetlands"],
        "provenance": "guide",
        "lat": -0.1980,
        "lng": 29.9880,
        "radius": 2500.0,
        "hero": "/client/landing/kazinga-hippos-800.webp",
        "description": "Natural channel linking Lakes George and Edward with dense shoreline hippo pods.",
    },
    {
        "id": "poi-ishasha-fig-lions",
        "name": "Ishasha Sycamore Fig Tree Lions",
        "category": "wildlife",
        "park": "Queen Elizabeth National Park",
        "thing_kind": "wildlife",
        "category_slug": "wildlife",
        "species_slugs": ["lion"],
        "tags": ["tree_lions", "ishasha"],
        "provenance": "guide",
        "lat": -0.5840,
        "lng": 29.7420,
        "radius": 2200.0,
        "hero": "/client/landing/lion-pride-800.webp",
        "description": "Southern savannah figs famed worldwide for prides lounging high in horizontal branches.",
    },
    {
        "id": "poi-bwindi-rushaga-gorillas",
        "name": "Rushaga Silverback Sanctuary Trailhead",
        "category": "wildlife",
        "park": "Bwindi Impenetrable Forest",
        "thing_kind": "wildlife",
        "category_slug": "trailhead",
        "species_slugs": ["mountain-gorilla"],
        "tags": ["gorillas", "ancient_forest"],
        "provenance": "guide",
        "lat": -1.0540,
        "lng": 29.7020,
        "radius": 2500.0,
        "hero": "/client/landing/gorilla-silverback-800.webp",
        "description": "Southern Bwindi montane forest sector home to multiple habituated gorilla troops.",
    },
    {
        "id": "poi-bunyonyi-cranes",
        "name": "Lake Bunyonyi Terraced Islands & Cranes",
        "category": "scenic",
        "park": "Lake Bunyonyi",
        "thing_kind": "place",
        "category_slug": "viewpoint",
        "species_slugs": ["grey-crowned-crane"],
        "tags": ["canoeing", "highlands"],
        "provenance": "guide",
        "lat": -1.2850,
        "lng": 29.9850,
        "radius": 2200.0,
        "hero": "/client/landing/lake-bunyonyi-800.webp",
        "description": "Terraced Kigezi crater lake sanctuary with resident grey crowned cranes.",
    },
    {
        "id": "poi-nile-overtime-rapid",
        "name": "Overtime Rapid: 4m Stepped Waterfall Drop",
        "category": "adventure",
        "park": "Upper Victoria Nile Reserve",
        "thing_kind": "place",
        "category_slug": "trailhead",
        "species_slugs": ["whitewater-grade-5"],
        "tags": ["rafting", "nile"],
        "provenance": "guide",
        "lat": 0.5450,
        "lng": 33.0880,
        "radius": 1000.0,
        "hero": "/client/landing/nile-rafting-800.webp",
        "description": "Iconic Grade 5 stepped waterfall drop along the Upper Victoria Nile gorge.",
    },
    {
        "id": "poi-nile-itanda-bad-place",
        "name": "Itanda Falls & The Bad Place Rapid",
        "category": "adventure",
        "park": "Upper Victoria Nile Reserve",
        "thing_kind": "place",
        "category_slug": "viewpoint",
        "species_slugs": ["whitewater-grade-5"],
        "tags": ["rafting", "cataracts"],
        "provenance": "guide",
        "lat": 0.5750,
        "lng": 33.0645,
        "radius": 1200.0,
        "hero": "/client/landing/jinja-itanda-falls-800.webp",
        "description": "Africa's largest river hydraulic wave flanked by sacred granite river ledges.",
    },
    {
        "id": "poi-rwenzori-bigo-bog",
        "name": "Lower Bigo Bog Boardwalks & Giant Lobelias",
        "category": "alpine",
        "park": "Rwenzori Mountains National Park",
        "thing_kind": "place",
        "category_slug": "viewpoint",
        "species_slugs": ["giant-lobelia"],
        "tags": ["alpine", "boardwalk"],
        "provenance": "guide",
        "lat": 0.3750,
        "lng": 29.9150,
        "radius": 1800.0,
        "hero": "/client/landing/rwenzori-giant-lobelia-800.webp",
        "description": "Surreal Afro-alpine valley boardwalk at 3,505m surrounded by towering groundsels.",
    },
    {
        "id": "poi-rwenzori-margherita-peak",
        "name": "Margherita Peak Summit (5,109m)",
        "category": "alpine",
        "park": "Rwenzori Mountains National Park",
        "thing_kind": "place",
        "category_slug": "viewpoint",
        "species_slugs": ["equatorial-glacier"],
        "tags": ["summit", "glacier"],
        "provenance": "guide",
        "lat": 0.3855,
        "lng": 29.8719,
        "radius": 1500.0,
        "hero": "/client/landing/rwenzori-glacier-800.webp",
        "description": "Roof of the Rwenzori range crowning the Equatorial Stanley Plateau glacier.",
    },
    {
        "id": "poi-elgon-sipi-falls",
        "name": "Sipi Falls Triple Cascade Overlook",
        "category": "scenic",
        "park": "Mount Elgon National Park",
        "thing_kind": "place",
        "category_slug": "viewpoint",
        "species_slugs": ["waterfall"],
        "tags": ["waterfall", "hiking"],
        "provenance": "guide",
        "lat": 1.3412,
        "lng": 34.3644,
        "radius": 1800.0,
        "hero": "/client/landing/sipi-falls-cascade-800.webp",
        "description": "Dramatic 100-meter basalt cliff plunge watering lush Bugisu arabica terraces.",
    },
    {
        "id": "poi-elgon-wagagai-peak",
        "name": "Wagagai Peak & Caldera Rim (4,321m)",
        "category": "alpine",
        "park": "Mount Elgon National Park",
        "thing_kind": "place",
        "category_slug": "viewpoint",
        "species_slugs": ["volcanic-caldera"],
        "tags": ["summit", "caldera"],
        "provenance": "guide",
        "lat": 1.1210,
        "lng": 34.5420,
        "radius": 2000.0,
        "hero": "/client/landing/summit-group-800.webp",
        "description": "Highest summit on Mount Elgon looking across a 40-square-kilometer ancient caldera.",
    },
]


def _make_avatar_png(initials: str, bg: tuple[int, int, int]) -> bytes:
    """Create a crisp circular-framed explorer avatar PNG using Pillow."""
    img = Image.new("RGB", (192, 192), bg)
    draw = ImageDraw.Draw(img)
    ring = (min(255, bg[0] + 65), min(255, bg[1] + 55), min(255, bg[2] + 40))
    draw.ellipse([10, 10, 182, 182], outline=ring, width=6)
    cx, cy = 96, 96
    text = initials[:2].upper()
    draw.text((cx - 12, cy - 8), text, fill=(255, 250, 240))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _load_card_font(size: int) -> ImageFont.ImageFont | ImageFont.FreeTypeFont:
    for candidate in (
        "/System/Library/Fonts/Helvetica.ttc",
        "/System/Library/Fonts/Supplemental/Arial.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ):
        if Path(candidate).is_file():
            try:
                return ImageFont.truetype(candidate, size=size)
            except OSError:
                continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def _render_travel_doc_canvas(
    title: str,
    subtitle: str,
    *,
    doc_type: str = "permit",
    holder_name: str = "Confirmed Safari Guest",
    ref_code: str = "BTS-2026-PASS",
) -> Image.Image:
    """Render a crisp 1200x760 luxury Safari Pass card (PNG/PDF ready, zero emojis)."""
    img = Image.new("RGB", (1200, 760), (249, 245, 236))
    draw = ImageDraw.Draw(img)
    font_kicker = _load_card_font(22)
    font_title = _load_card_font(40)
    font_body = _load_card_font(26)
    font_label = _load_card_font(20)
    font_value = _load_card_font(26)

    # Outer frame & top forest masthead
    draw.rectangle([28, 28, 1172, 732], outline=(42, 69, 49), width=4)
    draw.rectangle([28, 28, 1172, 162], fill=(28, 56, 39))
    draw.rectangle([28, 158, 1172, 166], fill=(192, 138, 45))

    badge = doc_type.replace("_", " ").upper()
    draw.text((64, 58), f"BIG TEN SAFARIS  |  OFFICIAL {badge}", fill=(242, 206, 138), font=font_kicker)
    draw.text((64, 98), title[:54], fill=(252, 249, 242), font=font_title)

    # Body details card
    draw.rectangle([64, 210, 1136, 480], fill=(255, 255, 255), outline=(218, 209, 191), width=2)
    draw.text((96, 238), "ISSUING DETAILS & CLEARANCE NOTES", fill=(122, 108, 86), font=font_label)
    draw.text((96, 276), subtitle[:72], fill=(31, 27, 19), font=font_body)
    if len(subtitle) > 72:
        draw.text((96, 314), subtitle[72:144], fill=(31, 27, 19), font=font_body)

    draw.text((96, 376), "TRAVELER / CASE HOLDER", fill=(122, 108, 86), font=font_label)
    draw.text((96, 408), holder_name[:42], fill=(28, 56, 39), font=font_value)

    draw.text((640, 376), "REFERENCE NUMBER", fill=(122, 108, 86), font=font_label)
    draw.text((640, 408), ref_code[:24], fill=(28, 56, 39), font=font_value)

    # Verification footer seal
    draw.rectangle([64, 524, 1136, 684], fill=(242, 247, 241), outline=(93, 134, 96), width=2)
    draw.text((96, 554), "VERIFICATION STATUS: CONFIRMED FOR SAFARI PASS & FIELD OPS", fill=(36, 91, 52), font=font_body)
    draw.text((96, 604), "Presented digitally at airport immigration, park gates, and lodge check-in.", fill=(74, 86, 72), font=font_label)
    return img


def _make_document_card_png(
    title: str,
    subtitle: str,
    *,
    doc_type: str = "permit",
    holder_name: str = "Confirmed Safari Guest",
    ref_code: str = "BTS-2026-PASS",
) -> bytes:
    """Create a crisp 1200x760 PNG travel document pass card."""
    img = _render_travel_doc_canvas(
        title,
        subtitle,
        doc_type=doc_type,
        holder_name=holder_name,
        ref_code=ref_code,
    )
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _make_valid_pdf(
    title: str,
    subtitle: str,
    *,
    doc_type: str = "document",
    holder_name: str = "Confirmed Safari Guest",
    ref_code: str = "BTS-2026-PASS",
) -> bytes:
    """Create high-resolution valid PDF bytes via Pillow for Safari Pass docs."""
    img = _render_travel_doc_canvas(
        title,
        subtitle,
        doc_type=doc_type,
        holder_name=holder_name,
        ref_code=ref_code,
    )
    buf = io.BytesIO()
    img.save(buf, format="PDF")
    return buf.getvalue()


def _read_landing_bytes(preferred_name: str, fallback_name: str = "nile-rafting.webp") -> bytes:
    path = LANDING_DIR / preferred_name
    if path.is_file():
        return path.read_bytes()
    fb = LANDING_DIR / fallback_name
    if fb.is_file():
        return fb.read_bytes()
    for candidate in LANDING_DIR.glob("*.webp"):
        return candidate.read_bytes()
    raise FileNotFoundError(f"No landing webp files found in {LANDING_DIR}")


async def _phase1_purge_old_pipelines() -> None:
    """Delete all old Safari cases, orphan child rows, and stale disk artifacts."""
    print("[Phase 1] Purging old Safari pipelines and orphan rows (preserving Hotel Fleet + logo)...")
    purge_tables = (
        "case_events",
        "campfire_prompts",
        "campfire_turns",
        "campfire_messages",
        "case_embeddings",
        "case_media_variants",
        "case_ratings",
        "case_story_progress",
        "journey_replay_shots",
        "journey_replays",
        "journey_scene_shots",
        "journey_scenes",
        "journey_track_segments",
        "location_samples",
        "aggregated_trail_points",
        "memoir_editions",
        "memoir_jobs",
        "story_media",
        "story_media_jobs",
        "story_backfill_checkpoints",
        "proposal_acceptances",
        "proposal_access_links",
        "proposal_approvals",
        "proposal_artifacts",
        "proposal_deliveries",
        "proposal_documents",
        "proposal_drafts",
        "proposal_revisions",
        "push_subscriptions",
        "webhook_events",
        "outbox_events",
        "presence_active",
        "presence_memberships",
        "cases",
    )
    async with session_scope() as session:
        await session.execute(text("PRAGMA foreign_keys = OFF"))
        for table in purge_tables:
            await session.execute(text(f'DELETE FROM "{table}"'))
        await session.execute(
            text("DELETE FROM media_assets WHERE id != :logo_id"),
            {"logo_id": LOGO_ASSET_ID},
        )
        await session.execute(
            text(
                "UPDATE media_assets SET asset_kind = 'logo', usage = 'brand_logo', is_active = 1 "
                "WHERE id = :logo_id"
            ),
            {"logo_id": LOGO_ASSET_ID},
        )
        await session.execute(text("PRAGMA foreign_keys = ON"))
        await session.commit()

    safari_root = Path("local_artifacts/safari")
    if safari_root.exists():
        for entry in list(safari_root.iterdir()):
            if entry.name == "admin":
                continue
            if entry.is_dir():
                shutil.rmtree(entry, ignore_errors=True)
            else:
                entry.unlink(missing_ok=True)
        admin_dir = safari_root / "admin"
        if admin_dir.exists():
            for child in list(admin_dir.iterdir()):
                if child.name != "company":
                    shutil.rmtree(child, ignore_errors=True) if child.is_dir() else child.unlink(missing_ok=True)
    outbox_dir = Path("local_artifacts/outbox")
    if outbox_dir.exists():
        for f in outbox_dir.glob("*"):
            if f.is_file():
                f.unlink(missing_ok=True)
    print("  Purged all old pipelines and cleaned local_artifacts.")


async def _phase2_rebuild_catalogue() -> None:
    """Rebuild all 12 tours, geo-located photo-backed lodges, itineraries, POIs, and media."""
    print("[Phase 2] Rebuilding 12 published TourPackages, Lodges, POIs, and MediaAssets...")
    now = datetime.now(timezone.utc)
    async with session_scope() as session:
        await ensure_default_company(session)
        await seed_campfire_prompt_definitions_for_company(session, COMPANY_ID)
        await seed_company_faq_for_company(session, COMPANY_ID)
        await seed_website_landing_for_company(session, COMPANY_ID)

        # Ensure base 8 catalogue packages exist before enrichment
        await seed_catalogue_from_json(session)
        await ensure_canonical_package_itineraries(session)

        # Upsert all enriched lodges with coordinates and realistic nightly rates
        for lodge_id, info in LODGE_ENRICHMENTS.items():
            row = await session.get(LodgeORM, lodge_id)
            if row is None:
                row = LodgeORM(
                    id=lodge_id,
                    company_id=COMPANY_ID,
                    name=info["name"],
                    park=info["park"],
                    country=info["country"],
                    nightly_rate_usd=info["nightly_rate_usd"],
                    capacity=info["capacity"],
                    description=info["description"],
                    location_lat=info["lat"],
                    location_lng=info["lng"],
                    is_active=True,
                )
                session.add(row)
            else:
                row.name = info["name"]
                row.park = info["park"]
                row.country = info["country"]
                row.nightly_rate_usd = info["nightly_rate_usd"]
                row.capacity = info["capacity"]
                row.description = info["description"]
                row.location_lat = info["lat"]
                row.location_lng = info["lng"]
                row.is_active = True
        await session.flush()

        # Enrich existing 8 canonical packages: publish status, checklist extras, country
        all_pkgs = (
            await session.execute(select(TourPackageORM).where(TourPackageORM.company_id == COMPANY_ID))
        ).scalars().all()
        for pkg in all_pkgs:
            pkg.country = pkg.country or country_for_parks(pkg.parks)
            pkg.is_active = True
            pkg.itinerary_status = "published"
            pkg.itinerary_revision = pkg.itinerary_revision or 1
            pkg.published_at = pkg.published_at or now
            if pkg.id in PACKAGE_CHECKLIST_EXTRAS:
                pkg.pre_departure_checklist_extras = PACKAGE_CHECKLIST_EXTRAS[pkg.id]

        # Align tz-northern-circuit-luxury-9d lodges + days to Tariq & Yasmin's 9-day circuit
        tz_pkg = await session.get(TourPackageORM, "tz-northern-circuit-luxury-9d")
        if tz_pkg is not None:
            tz_pkg.parks = ["Arusha National Park", "Tarangire", "Ngorongoro Conservation Area", "Serengeti"]
            tz_pkg.country = "Tanzania"
            tz_pkg.price_usd = 9800.0
            tz_pkg.pre_departure_checklist_extras = PACKAGE_CHECKLIST_EXTRAS["tz-northern-circuit-luxury-9d"]
            await session.execute(
                delete(PackageLodgeORM).where(PackageLodgeORM.package_id == tz_pkg.id)
            )
            for idx, (lid, nights) in enumerate(NORTHERN_CIRCUIT_LODGES):
                session.add(PackageLodgeORM(package_id=tz_pkg.id, lodge_id=lid, nights=nights, sort_order=idx))
            tz_days = (
                (1, "Kilimanjaro Arrival & Arusha Coffee Estates", "Arusha National Park", "arusha-coffee-lodge", "Settle beneath Mount Meru inside lush bourbon arabica coffee groves for briefing and jet-lag recovery.", ["Dinner"]),
                (2, "Tarangire River Baobab & Elephant Herds", "Tarangire", "tarangire-treetops", "Full afternoon game drive beneath giant baobabs watching huge elephant herds along the sand river.", ["Breakfast", "Lunch", "Dinner"]),
                (3, "Tarangire Walking Safari & Treehouse Sundowners", "Tarangire", "tarangire-treetops", "Guided bush walk with Maasai tracker followed by canopy cocktails over the Tarangire plains.", ["Breakfast", "Lunch", "Dinner"]),
                (4, "Ascent to the Highlands above Ngorongoro", "Ngorongoro Conservation Area", "highlands-ngorongoro", "Ascend the Rift Valley escarpment past Mto wa Mbu cultural gardens into misty crater highlands.", ["Breakfast", "Lunch", "Dinner"]),
                (5, "Ngorongoro Caldera Dawn & Black Rhinos", "Ngorongoro Conservation Area", "highlands-ngorongoro", "06:15 AM descent onto the caldera floor tracking Eastern black rhinos and soda lake flamingos.", ["Breakfast", "Picnic Lunch", "Dinner"]),
                (6, "Olduvai Gorge to Central Serengeti Kopjes", "Serengeti", "four-seasons-serengeti", "Cross Naabi Hill onto endless short-grass plains searching Moru Kopjes for resident lion prides.", ["Breakfast", "Lunch", "Dinner"]),
                (7, "Hot Air Balloon Dawn Flight & Waterhole Dusk", "Serengeti", "four-seasons-serengeti", "Sunrise balloon flight over acacia woodlands with bush champagne breakfast and afternoon cheetah tracking.", ["Breakfast", "Lunch", "Dinner"]),
                (8, "Northern Serengeti Mara River Crossing #4", "Serengeti", "sayari-camp-mara", "Fly north to Kogatende to witness dramatic wildebeest and zebra herds plunging across the Mara River.", ["Breakfast", "Lunch", "Dinner"]),
                (9, "Final Morning Drive & Departure", "Serengeti", "sayari-camp-mara", "Sunrise wildlife farewell drive along the Lamai Wedge before light-aircraft transfer to Kilimanjaro.", ["Breakfast"]),
            )
            await session.execute(
                delete(PackageItineraryDayORM).where(PackageItineraryDayORM.package_id == tz_pkg.id)
            )
            for day_num, headline, loc, lid, desc, meals in tz_days:
                session.add(
                    PackageItineraryDayORM(
                        package_id=tz_pkg.id,
                        sort_order=day_num,
                        day_number=day_num,
                        headline=headline,
                        location=loc,
                        description=desc,
                        lodge_id=lid,
                        meals=meals,
                    )
                )

        # Upsert the 4 Ugandan Expedition Packages + Lodges + Days
        for spec in EXPEDITION_PACKAGES:
            pkg = await session.get(TourPackageORM, spec["id"])
            if pkg is None:
                pkg = TourPackageORM(
                    id=spec["id"],
                    company_id=COMPANY_ID,
                    name=spec["name"],
                    tier=spec["tier"],
                    duration_days=spec["duration_days"],
                    parks=spec["parks"],
                    country="Uganda",
                    price_usd=spec["price_usd"],
                    price_basis="per_person_sharing",
                    seasonal_multipliers={"jul": 1.15, "aug": 1.15, "dec": 1.1},
                    includes=spec["includes"],
                    excludes=spec["excludes"],
                    best_months=spec["best_months"],
                    pre_departure_checklist_extras=PACKAGE_CHECKLIST_EXTRAS.get(spec["id"], []),
                    default_slots_per_month=8,
                    is_active=True,
                    itinerary_status="published",
                    itinerary_revision=1,
                    published_at=now,
                )
                session.add(pkg)
            else:
                pkg.name = spec["name"]
                pkg.tier = spec["tier"]
                pkg.duration_days = spec["duration_days"]
                pkg.parks = spec["parks"]
                pkg.country = "Uganda"
                pkg.price_usd = spec["price_usd"]
                pkg.includes = spec["includes"]
                pkg.excludes = spec["excludes"]
                pkg.best_months = spec["best_months"]
                pkg.pre_departure_checklist_extras = PACKAGE_CHECKLIST_EXTRAS.get(spec["id"], [])
                pkg.is_active = True
                pkg.itinerary_status = "published"
                pkg.itinerary_revision = 1
                pkg.published_at = now
            await session.flush()

            await session.execute(delete(PackageLodgeORM).where(PackageLodgeORM.package_id == spec["id"]))
            for idx, (lid, nights) in enumerate(spec["lodges"]):
                session.add(PackageLodgeORM(package_id=spec["id"], lodge_id=lid, nights=nights, sort_order=idx))

            await session.execute(delete(PackageItineraryDayORM).where(PackageItineraryDayORM.package_id == spec["id"]))
            for day_num, headline, loc, lid, desc, meals in spec["days"]:
                session.add(
                    PackageItineraryDayORM(
                        package_id=spec["id"],
                        sort_order=day_num,
                        day_number=day_num,
                        headline=headline,
                        location=loc,
                        description=desc,
                        lodge_id=lid,
                        meals=meals,
                    )
                )

        # Rebuild POIs cleanly (zero orphans, zero emojis)
        await session.execute(delete(PointOfInterestORM).where(PointOfInterestORM.company_id == COMPANY_ID))
        for p in APPROVED_POIS:
            session.add(
                PointOfInterestORM(
                    id=p["id"],
                    company_id=COMPANY_ID,
                    name=p["name"],
                    category=p["category"],
                    park=p["park"],
                    thing_kind=p["thing_kind"],
                    category_slug=p["category_slug"],
                    species_slugs=p["species_slugs"],
                    tags=p["tags"],
                    provenance=p["provenance"],
                    observed_at=now,
                    location_precision="area",
                    safety_radius_m=p["radius"],
                    moderation_status="approved",
                    vocabulary_version="2026-08-01",
                    description=p["description"],
                    location_lat=p["lat"],
                    location_lng=p["lng"],
                    is_active=True,
                )
            )
            session.add(
                MediaAssetORM(
                    id=f"media_poi_{p['id']}",
                    company_id=COMPANY_ID,
                    entity_type="point_of_interest",
                    entity_id=p["id"],
                    asset_kind="hero",
                    usage="poi_primary",
                    storage_url=p["hero"],
                    alt_text=p["name"],
                    sort_order=0,
                    is_active=True,
                )
            )

        # Seed curated hero MediaAssetORM entries for ALL 12 packages + ALL lodges
        pkg_hero_map = {
            "tz-serengeti-budget-camping-6d": "/client/landing/pkg-serengeti-budget-camping-800.webp",
            "tz-serengeti-classic-7d": "/client/landing/pkg-serengeti-classic-800.webp",
            "tz-northern-circuit-luxury-9d": "/client/landing/pkg-northern-circuit-luxury-800.webp",
            "ke-masai-mara-classic-6d": "/client/landing/pkg-masai-mara-classic-800.webp",
            "ke-masai-mara-luxury-8d": "/client/landing/pkg-masai-mara-luxury-800.webp",
            "ug-bwindi-gorilla-classic-5d": "/client/landing/pkg-bwindi-gorilla-classic-800.webp",
            "rw-volcanoes-luxury-4d": "/client/landing/pkg-volcanoes-luxury-800.webp",
            "zz-zanzibar-beach-addon-4d": "/client/landing/pkg-zanzibar-beach-800.webp",
            "ug-gorilla-primate-luxury-7d": "/client/landing/pkg-uganda-primate-luxury-800.webp",
            "ug-jinja-nile-rafting-2d": "/client/landing/pkg-jinja-nile-rafting-800.webp",
            "ug-rwenzori-margherita-summit-8d": "/client/landing/pkg-rwenzori-margherita-800.webp",
            "ug-mount-elgon-sipi-trek-5d": "/client/landing/pkg-mount-elgon-sipi-800.webp",
        }
        for pid, url in pkg_hero_map.items():
            session.add(
                MediaAssetORM(
                    id=f"media_pkg_{pid}",
                    company_id=COMPANY_ID,
                    entity_type="package",
                    entity_id=pid,
                    asset_kind="hero",
                    usage="package_hero",
                    storage_url=url,
                    alt_text=pid,
                    sort_order=0,
                    is_active=True,
                )
            )
        for lid, info in LODGE_ENRICHMENTS.items():
            session.add(
                MediaAssetORM(
                    id=f"media_lodge_{lid}",
                    company_id=COMPANY_ID,
                    entity_type="lodge",
                    entity_id=lid,
                    asset_kind="hero",
                    usage="lodge_hero",
                    storage_url=info["hero"],
                    alt_text=info["name"],
                    sort_order=0,
                    is_active=True,
                )
            )

        await session.commit()
        await refresh_db_catalogue(COMPANY_ID, session)
    print(f"  Catalogue ready: 12 packages, {len(LODGE_ENRICHMENTS)} lodges, {len(APPROVED_POIS)} POIs.")


async def _load_package_dict(session, package_id: str) -> dict[str, Any]:
    """Assemble the exact enriched package dict expected by proposal_generator & matcher."""
    pkg = await session.get(TourPackageORM, package_id)
    if pkg is None:
        raise KeyError(f"Package {package_id} not found")
    pkg_lodge_rows = (
        await session.execute(
            select(PackageLodgeORM, LodgeORM)
            .join(LodgeORM, PackageLodgeORM.lodge_id == LodgeORM.id)
            .where(PackageLodgeORM.package_id == package_id)
            .order_by(PackageLodgeORM.sort_order.asc())
        )
    ).all()
    lodges_payload: list[dict[str, Any]] = []
    for pl, lodge in pkg_lodge_rows:
        hero = LODGE_ENRICHMENTS.get(lodge.id, {}).get("hero")
        lodges_payload.append(
            {
                "id": lodge.id,
                "name": lodge.name,
                "park": lodge.park,
                "country": lodge.country or country_for_park(lodge.park),
                "nights": pl.nights,
                "lat": lodge.location_lat,
                "lng": lodge.location_lng,
                "hero_image_url": hero,
            }
        )
    day_rows = (
        await session.execute(
            select(PackageItineraryDayORM)
            .where(PackageItineraryDayORM.package_id == package_id)
            .order_by(PackageItineraryDayORM.sort_order.asc())
        )
    ).scalars().all()
    itinerary_days = []
    lodge_lookup = {l["id"]: l for l in lodges_payload}
    for d in day_rows:
        l_obj = lodge_lookup.get(d.lodge_id or "")
        itinerary_days.append(
            {
                "day_number": d.day_number,
                "headline": d.headline,
                "location": d.location,
                "description": d.description,
                "meals": d.meals or [],
                "lodge": l_obj,
                "lodge_id": d.lodge_id,
                "lodge_name": l_obj["name"] if l_obj else None,
                "lodge_hero_image_url": l_obj["hero_image_url"] if l_obj else None,
                "lodge_lat": l_obj["lat"] if l_obj else None,
                "lodge_lng": l_obj["lng"] if l_obj else None,
            }
        )
    pkg_dict = {
        "id": pkg.id,
        "name": pkg.name,
        "tier": pkg.tier,
        "duration_days": pkg.duration_days,
        "parks": list(pkg.parks or []),
        "country": pkg.country or country_for_parks(pkg.parks),
        "price_usd": float(pkg.price_usd),
        "price_basis": pkg.price_basis,
        "seasonal_multipliers": dict(pkg.seasonal_multipliers or {}),
        "includes": list(pkg.includes or []),
        "excludes": list(pkg.excludes or []),
        "best_months": list(pkg.best_months or []),
        "pre_departure_checklist_extras": list(pkg.pre_departure_checklist_extras or []),
        "lodges": lodges_payload,
        "itinerary": itinerary_days,
        "itinerary_days": itinerary_days,
        "itinerary_status": pkg.itinerary_status or "published",
        "hero_image_url": next(
            (m.storage_url for m in (
                await session.execute(
                    select(MediaAssetORM).where(
                        MediaAssetORM.entity_type == "package",
                        MediaAssetORM.entity_id == package_id,
                        MediaAssetORM.is_active.is_(True),
                    )
                )
            ).scalars().all()),
            "/client/landing/migration-crossing-800.webp",
        ),
    }
    return pkg_dict


async def _attach_proposal_to_case(
    session,
    manager: LiveSafariManager,
    case: SafariCase,
    pkg_dict: dict[str, Any],
    *,
    version: int = 1,
    party_size: int = 2,
    month: str = "jul",
    discount_pct: float = 0.0,
    pinned_token: str | None = None,
) -> ProposalRecord:
    """Render and store Proposal HTML + Premium HTML + WeasyPrint PDF + snapshot."""
    base_pricing = calculate_package_price(pkg_dict, party_size, month)
    adjustments = ProposalAdjustments(discount_pct=discount_pct)
    pricing = compute_adjusted_pricing(base_pricing, adjustments, max_discount_pct=10.0)
    follow_up = build_what_to_expect(pkg_dict, month)
    token = pinned_token or make_proposal_token(case.id, version, secret=get_settings().PROPOSAL_TOKEN_SECRET)
    accept_url = f"http://127.0.0.1:8000/client/?case_id={case.id}&t={token}"
    pdf_url = f"http://127.0.0.1:8000/api/proposals/{case.id}/{version}/pdf?t={token}"

    html = render_proposal_html(
        case,
        pkg_dict,
        pricing,
        version,
        accept_url,
        company_logo_url=LOGO_URL,
        company_name=COMPANY_NAME,
        assigned_specialist="Sarah Namukasa",
        follow_up=follow_up,
        pdf_url=pdf_url,
    )
    artifact_id = content_addressed_artifact_id(f"proposal-v{version}", html.encode("utf-8"))
    await manager.store_artifact(case.id, artifact_id, html, title=pkg_dict["name"], kind="proposal")

    premium_html = render_proposal_premium_html(
        case,
        pkg_dict,
        version,
        accept_url,
        company_logo_url=LOGO_URL,
        company_name=COMPANY_NAME,
        assigned_specialist="Sarah Namukasa",
    )
    premium_html_id = content_addressed_artifact_id(
        f"proposal-v{version}-premium", premium_html.encode("utf-8")
    )
    await manager.store_artifact(
        case.id, premium_html_id, premium_html, title=pkg_dict["name"], kind="proposal_premium"
    )

    pdf_bytes = await asyncio.to_thread(proposal_html_to_pdf, premium_html)
    pdf_artifact_id = content_addressed_artifact_id(f"proposal-v{version}-premium-pdf", pdf_bytes)
    await manager.store_artifact_bytes(
        case.id,
        pdf_artifact_id,
        pdf_bytes,
        content_type="application/pdf",
        title=pkg_dict["name"],
        kind="proposal_pdf",
    )
    itinerary_snap = _build_itinerary(pkg_dict)
    proposal = ProposalRecord(
        version=version,
        package_id=pkg_dict["id"],
        price_usd=pricing.total_usd,
        html_artifact_id=artifact_id,
        token=token,
        premium_html_artifact_id=premium_html_id,
        premium_pdf_artifact_id=pdf_artifact_id,
        assigned_specialist="Sarah Namukasa",
        follow_up=follow_up,
        hero_image_url=pkg_dict["hero_image_url"],
        itinerary_snapshot=itinerary_snap,
        delivery_status="sent",
        delivery_provider="console",
        delivery_idempotency_key=f"rebuild:{case.id}:v{version}",
    )
    proposal = proposal.model_copy(
        update={
            "booking_snapshot": booking_snapshot_from_proposal(
                proposal,
                legacy_package=pkg_dict,
                legacy_normalized=False,
            )
        }
    )
    return proposal


def _build_booking_from_package(pkg_dict: dict[str, Any], proposal: ProposalRecord) -> BookingSnapshot:
    lodges = [
        BookingLodgeSnapshot(
            id=l["id"],
            name=l["name"],
            park=l["park"],
            country=l.get("country"),
            nights=l["nights"],
            lat=l.get("lat"),
            lng=l.get("lng"),
            hero_image_url=l.get("hero_image_url"),
        )
        for l in pkg_dict.get("lodges", [])
    ]
    days: list[ItineraryDaySnapshot] = []
    lodge_by_id = {l.id: l for l in lodges}
    for d in pkg_dict.get("itinerary_days", []):
        l_id = (d.get("lodge") or {}).get("id")
        days.append(
            ItineraryDaySnapshot(
                day_number=d["day_number"],
                headline=d.get("headline"),
                location=d.get("location"),
                description=d.get("description"),
                meals=d.get("meals"),
                lodge=lodge_by_id.get(l_id),
            )
        )
    return BookingSnapshot(
        proposal_version=proposal.version,
        package_id=pkg_dict["id"],
        package_name=pkg_dict["name"],
        price_usd=proposal.price_usd,
        duration_days=pkg_dict["duration_days"],
        itinerary=days,
        lodges=lodges,
        pre_departure_checklist_extras=pkg_dict.get("pre_departure_checklist_extras", []),
        hero_image_url=pkg_dict.get("hero_image_url"),
    )


async def _create_avatar_and_docs(
    media_storage,
    case: SafariCase,
    *,
    initials: str,
    bg_rgb: tuple[int, int, int],
    doc_specs: list[tuple[str, str, str | None, str]],
) -> tuple[str, list[TravelDocumentRecord]]:
    """Store explorer portrait PNG and valid PDF/PNG Safari Pass travel docs."""
    avatar_id = f"avatar-{uuid.uuid4().hex}"
    await media_storage.put(case.id, avatar_id, _make_avatar_png(initials, bg_rgb), "image/png")

    docs: list[TravelDocumentRecord] = []
    holder = (case.client.name or case.client.email or case.id)
    for idx, (doc_type, title, checklist_key, subtitle) in enumerate(doc_specs, start=1):
        art_id = f"doc-{uuid.uuid4().hex}"
        slug = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in title.lower())[:36].strip("_") or "doc"
        ref_code = f"BTS-{case.id[-6:].upper()}-0{idx}"
        if doc_type in {"visa", "permit"}:
            file_bytes = _make_document_card_png(
                title,
                subtitle,
                doc_type=doc_type,
                holder_name=holder,
                ref_code=ref_code,
            )
            content_type = "image/png"
            ext = "png"
        else:
            file_bytes = _make_valid_pdf(
                title,
                subtitle,
                doc_type=doc_type,
                holder_name=holder,
                ref_code=ref_code,
            )
            content_type = "application/pdf"
            ext = "pdf"
        await media_storage.put(case.id, art_id, file_bytes, content_type)
        docs.append(
            TravelDocumentRecord(
                doc_type=doc_type,  # type: ignore[arg-type]
                title=title,
                checklist_key=checklist_key,
                filename=f"{slug}.{ext}",
                content_type=content_type,
                size_bytes=len(file_bytes),
                artifact_id=art_id,
            )
        )
    return avatar_id, docs


def _apply_docs_to_checklist(
    checklist: list[ChecklistItem],
    docs: list[TravelDocumentRecord],
    *,
    mark_all_done: bool = False,
) -> list[ChecklistItem]:
    now = datetime.now(timezone.utc)
    by_key = {d.checklist_key: d for d in docs if d.checklist_key}
    out: list[ChecklistItem] = []
    for item in checklist:
        if item.key in by_key:
            doc = by_key[item.key]
            out.append(
                item.model_copy(
                    update={
                        "status": "done",
                        "note": f"Uploaded: {doc.title}",
                        "updated_at": now,
                        "updated_by": "client",
                    }
                )
            )
        elif mark_all_done:
            out.append(
                item.model_copy(
                    update={
                        "status": "done",
                        "note": "Confirmed prior to departure",
                        "updated_at": now,
                        "updated_by": "client",
                    }
                )
            )
        else:
            out.append(item)
    return out


async def _attach_trip_brief(
    manager: LiveSafariManager,
    case: SafariCase,
    pkg_dict: dict[str, Any],
) -> TripBriefRecord:
    now = datetime.now(timezone.utc)
    travel_date = case.preferences.travel_date if case.preferences else None
    summary = (
        f"{pkg_dict['duration_days']}-day {pkg_dict['name']} operational briefing "
        f"for {case.client.name or 'Guest'}."
    )
    sections = [
        {
            "heading": "Packing & Layering",
            "body": (
                f"Prepared for {', '.join(pkg_dict.get('parks', []))}: "
                "pack breathable neutral daytime layers, warm fleece for dawn departures, "
                "light rain shell, and sturdy trail footwear."
            ),
        },
        {
            "heading": "Lodge & Rendezvous Brief",
            "body": (
                "Confirmed stays: "
                + ", ".join(f"{l['name']} ({l['nights']}n)" for l in pkg_dict.get("lodges", []))
                + ". Your specialist driver-guide confirms daily departure times each evening."
            ),
        },
        {
            "heading": "Permits & Border Readiness",
            "body": "Carry printed and Safari Pass copies of your visa, Yellow Fever certificate, and UWA/park permits.",
        },
    ]
    html = templates_env().get_template("trip_brief.html.j2").render(
        client_name=case.client.name,
        travel_date=travel_date.isoformat() if travel_date else None,
        summary=summary,
        sections=sections,
        version=1,
        hero_image_url=pkg_dict.get("hero_image_url"),
        as_of=now.isoformat(),
        expires_at=None,
        sources=[],
    )
    art_id = content_addressed_artifact_id("trip-brief-v1", html.encode("utf-8"))
    await manager.store_artifact(case.id, art_id, html, title="Trip Brief", kind="trip_brief")
    return TripBriefRecord(
        version=1,
        html_artifact_id=art_id,
        summary=summary,
        as_of=now,
    )


async def _seed_pipeline_early_stages(session, repo: CaseRepository, manager: LiveSafariManager, media_storage) -> None:
    """Create pipelines 1..6 spanning INQUIRY_RECEIVED -> PRE_DEPARTURE."""
    now = datetime.now(timezone.utc)

    # 1. INQUIRY_RECEIVED - Amara Okafor
    pkg_ser = await _load_package_dict(session, "tz-serengeti-classic-7d")
    amara = SafariCase(
        id="pipe_01_inquiry_amara",
        user_id="amara.okafor@example.com",
        company_id=COMPANY_ID,
        current_step=SafariJourneyStep.INQUIRY_RECEIVED,
        client=ClientProfile(
            name="Amara Okafor",
            email="amara.okafor@example.com",
            phone="+234 802 555 0143",
            country="Nigeria",
        ),
        preferences=TripPreferences(
            party_size=2,
            budget_usd=9500,
            travel_month="sep",
            interests=["big cats", "birding"],
            duration_days=7,
        ),
        wishlist=["Big Five in Serengeti", "Morning crater drive"],
    )
    await repo.create(amara)
    await repo.append_event(
        amara.id,
        CaseEvent(actor="client", kind="inquiry_created", detail="Website inquiry with WhatsApp contact", ts=now - timedelta(hours=3)),
    )

    # 2. QUALIFYING - Marcus Chen (with Top 3 Tailored Catalogue Matches)
    pkg_bwindi = await _load_package_dict(session, "ug-bwindi-gorilla-classic-5d")
    pkg_ug_lux = await _load_package_dict(session, "ug-gorilla-primate-luxury-7d")
    pkg_rw = await _load_package_dict(session, "rw-volcanoes-luxury-4d")
    marcus = SafariCase(
        id="pipe_02_qualifying_marcus",
        user_id="marcus.chen@example.com",
        company_id=COMPANY_ID,
        current_step=SafariJourneyStep.QUALIFYING,
        client=ClientProfile(
            name="Marcus Chen",
            email="marcus.chen@example.com",
            phone="+1 415 555 0187",
            country="United States",
        ),
        preferences=TripPreferences(
            party_size=4,
            budget_usd=18000,
            travel_month="jul",
            interests=["gorillas", "family eco-lodges"],
            duration_days=5,
        ),
        latest_matches=[
            {
                "package_id": pkg_bwindi["id"],
                "name": pkg_bwindi["name"],
                "tier": pkg_bwindi["tier"],
                "duration_days": pkg_bwindi["duration_days"],
                "lodges_count": len(pkg_bwindi["lodges"]),
                "parks": pkg_bwindi["parks"],
                "country": "Uganda",
                "best_for": "Mountain gorilla trekking",
                "price_usd": pkg_bwindi["price_usd"],
                "hero_image_url": pkg_bwindi["hero_image_url"],
                "score": 97,
                "reasons": ["Matches gorilla trekking", "Ideal July dry season", "Fits 4-person budget"],
                "discovery_status": "published",
            },
            {
                "package_id": pkg_ug_lux["id"],
                "name": pkg_ug_lux["name"],
                "tier": pkg_ug_lux["tier"],
                "duration_days": pkg_ug_lux["duration_days"],
                "lodges_count": len(pkg_ug_lux["lodges"]),
                "parks": pkg_ug_lux["parks"],
                "country": "Uganda",
                "best_for": "Primate luxury circuit",
                "price_usd": pkg_ug_lux["price_usd"],
                "hero_image_url": pkg_ug_lux["hero_image_url"],
                "score": 92,
                "reasons": ["Includes Lake Mburo & Kazinga boat", "Luxury eco-lodges"],
                "discovery_status": "published",
            },
            {
                "package_id": pkg_rw["id"],
                "name": pkg_rw["name"],
                "tier": pkg_rw["tier"],
                "duration_days": pkg_rw["duration_days"],
                "lodges_count": len(pkg_rw["lodges"]),
                "parks": pkg_rw["parks"],
                "country": "Rwanda",
                "best_for": "Short luxury primate escape",
                "price_usd": pkg_rw["price_usd"],
                "hero_image_url": pkg_rw["hero_image_url"],
                "score": 88,
                "reasons": ["Short drive from Kigali", "Bisate eco-villas"],
                "discovery_status": "published",
            },
        ],
    )
    await repo.create(marcus)
    await repo.append_event(
        marcus.id,
        CaseEvent(actor="agent", kind="package_matches", detail="Matched 3 gorilla packages", ts=now - timedelta(hours=2)),
    )

    # 3. PROPOSAL_SENT - Priya Sharma
    priya = SafariCase(
        id="pipe_03_proposal_priya",
        user_id="priya.sharma@example.com",
        company_id=COMPANY_ID,
        current_step=SafariJourneyStep.PROPOSAL_SENT,
        client=ClientProfile(
            name="Priya Sharma",
            email="priya.sharma@example.com",
            phone="+91 98 2055 0176",
            country="India",
        ),
        preferences=TripPreferences(
            party_size=2,
            budget_usd=18500,
            travel_month="oct",
            interests=["honeymoon", "luxury gorilla villas"],
            duration_days=4,
        ),
        latest_matches=[
            {
                "package_id": pkg_rw["id"],
                "name": pkg_rw["name"],
                "tier": pkg_rw["tier"],
                "duration_days": pkg_rw["duration_days"],
                "lodges_count": len(pkg_rw["lodges"]),
                "parks": pkg_rw["parks"],
                "country": "Rwanda",
                "best_for": "Honeymoon sanctuary",
                "price_usd": pkg_rw["price_usd"],
                "hero_image_url": pkg_rw["hero_image_url"],
                "score": 98,
                "reasons": ["Tailored honeymoon sanctuary"],
                "discovery_status": "published",
            }
        ],
    )
    priya_p1 = await _attach_proposal_to_case(session, manager, priya, pkg_rw, version=1, party_size=2, month="oct")
    priya.proposals = [priya_p1]
    await repo.create(priya)
    await repo.append_event(
        priya.id,
        CaseEvent(actor="agent", kind="proposal_created", detail="Proposal v1 sent", payload={"version": 1}, ts=now - timedelta(hours=4)),
    )

    # 4. NEGOTIATING - Liam O'Sullivan (v1 + v2 5% discount + pending Mobile Money notice)
    pkg_mara_cls = await _load_package_dict(session, "ke-masai-mara-classic-6d")
    liam = SafariCase(
        id="pipe_04_negotiating_liam",
        user_id="liam.osullivan@example.com",
        company_id=COMPANY_ID,
        current_step=SafariJourneyStep.NEGOTIATING,
        client=ClientProfile(
            name="Liam O'Sullivan",
            email="liam.osullivan@example.com",
            phone="+353 87 555 0129",
            country="Ireland",
        ),
        preferences=TripPreferences(
            party_size=2,
            budget_usd=9000,
            travel_month="nov",
            interests=["photography", "big cats"],
            duration_days=6,
        ),
    )
    liam_p1 = await _attach_proposal_to_case(session, manager, liam, pkg_mara_cls, version=1, party_size=2, month="nov")
    liam_p2 = await _attach_proposal_to_case(
        session, manager, liam, pkg_mara_cls, version=2, party_size=2, month="nov", discount_pct=5.0
    )
    liam.proposals = [liam_p1, liam_p2]
    await repo.create(liam)
    await repo.append_event(
        liam.id,
        CaseEvent(
            actor="client",
            kind="payment_submitted",
            detail="Client submitted Mobile Money deposit notice",
            payload={
                "method": "mobile_money",
                "provider_label": "MTN MoMo",
                "phone_number": "+353 87 555 0129",
                "reference": "MOMO-LIAM-2026",
                "amount_usd": round(liam_p2.price_usd * 0.30, 2),
                "submitted_at": now.isoformat(),
            },
            ts=now - timedelta(minutes=25),
        ),
    )

    # 5. DEPOSIT_PAID - Fatima Al-Rashid
    pkg_mara_lux = await _load_package_dict(session, "ke-masai-mara-luxury-8d")
    fatima = SafariCase(
        id="pipe_05_deposit_fatima",
        user_id="fatima.alrashid@example.com",
        company_id=COMPANY_ID,
        current_step=SafariJourneyStep.DEPOSIT_PAID,
        client=ClientProfile(
            name="Fatima Al-Rashid",
            email="fatima.alrashid@example.com",
            phone="+971 50 555 0198",
            country="United Arab Emirates",
        ),
        preferences=TripPreferences(
            party_size=4,
            budget_usd=42000,
            travel_month="dec",
            interests=["multi-generational family", "private camp"],
            duration_days=8,
            travel_date=(now + timedelta(days=35)).date(),
        ),
    )
    fat_p1 = await _attach_proposal_to_case(session, manager, fatima, pkg_mara_lux, version=1, party_size=4, month="dec")
    fatima.proposals = [fat_p1]
    fatima.booking = _build_booking_from_package(pkg_mara_lux, fat_p1)
    deposit_cents = int(round(fat_p1.price_usd * 0.30 * 100))
    fat_dep = PaymentRecord(
        checkout_session_id=f"cs_{fatima.id}",
        amount=deposit_cents,
        currency="USD",
        event_id=f"pay_{fatima.id}",
        provider="stripe",
        status="confirmed",
        kind="deposit",
    )
    fatima.payment = fat_dep
    fatima.payments = [fat_dep]
    await repo.create(fatima)
    await repo.append_event(
        fatima.id,
        CaseEvent(actor="webhook", kind="payment_confirmed", detail="Stripe 30% deposit settled", ts=now - timedelta(hours=1)),
    )

    # 6. PRE_DEPARTURE - Noah Bergstrom (with Safari Pass docs + Vaccinations + Trip Brief)
    noah_travel_date = (now + timedelta(days=14)).date()
    noah = SafariCase(
        id="pipe_06_predep_noah",
        user_id="noah.bergstrom@example.com",
        company_id=COMPANY_ID,
        current_step=SafariJourneyStep.PRE_DEPARTURE,
        client=ClientProfile(
            name="Noah Bergstrom",
            email="noah.bergstrom@example.com",
            phone="+46 70 555 0164",
            country="Sweden",
        ),
        preferences=TripPreferences(
            party_size=2,
            budget_usd=13000,
            travel_month="jul",
            interests=["gorillas", "hiking"],
            duration_days=5,
            travel_date=noah_travel_date,
        ),
    )
    noah_p1 = await _attach_proposal_to_case(session, manager, noah, pkg_bwindi, version=1, party_size=2, month="jul")
    noah.proposals = [noah_p1]
    noah.booking = _build_booking_from_package(pkg_bwindi, noah_p1)
    noah_dep = PaymentRecord(
        checkout_session_id=f"cs_{noah.id}",
        amount=int(round(noah_p1.price_usd * 0.30 * 100)),
        currency="USD",
        event_id=f"pay_{noah.id}",
        provider="manual",
        kind="deposit",
        payment_method="bank_transfer",
        reference="BANK-SE-9941",
        status="confirmed",
    )
    noah_permit_upgrade = ExtraChargeRecord(
        id="chg_noah_habituation_upgrade",
        category="permit",
        title="Additional Gorilla Habituation Permit Upgrade",
        description="Full-day Bwindi Rushaga habituation upgrade for 2 guests (UWA supplement)",
        amount_cents=45000,
        currency="USD",
        incurred_at=now - timedelta(hours=3),
        stage="PRE_DEPARTURE",
        added_by="ops@bigtensafaris.com",
        status="open",
    )
    noah.payment = noah_dep
    noah.payments = [noah_dep]
    noah.extra_charges = [noah_permit_upgrade]
    avatar_id, docs = await _create_avatar_and_docs(
        media_storage,
        noah,
        initials="NB",
        bg_rgb=(46, 66, 41),
        doc_specs=[
            ("visa", "Uganda E-Visa Approval", "visa", "Passport SE-884122 - Entry Granted"),
            ("vaccination", "Yellow Fever International Certificate", "vaccinations", "WHO ICVP Verified Lot YF-2026"),
        ],
    )
    noah.client.avatar_artifact_id = avatar_id
    noah.client.avatar_content_type = "image/png"
    noah.travel_documents = docs
    noah.checklist = _apply_docs_to_checklist(build_checklist_for_package(pkg_bwindi), docs, mark_all_done=False)
    noah.trip_brief = await _attach_trip_brief(manager, noah, pkg_bwindi)
    await repo.create(noah)
    await repo.append_event(
        noah.id,
        CaseEvent(actor="client", kind="checklist_updated", detail="visa & vaccinations verified via Safari Pass upload"),
    )
    await repo.append_event(
        noah.id,
        CaseEvent(
            actor="ops",
            kind="folio_charge_added",
            detail="Added extra charge: Additional Gorilla Habituation Permit Upgrade ($450.00 USD)",
            payload=noah_permit_upgrade.model_dump(mode="json"),
        ),
    )
    print("  Created pipelines 1..6 (Amara, Marcus, Priya, Liam, Fatima, Noah).")


def _distribute_trail_timestamps(
    raw_points: Sequence[Any],
    travel_date: date,
    duration_days: int,
    now: datetime,
    *,
    accuracy_m: float = 4.0,
    coord_format: str = "lonlat",
) -> list[dict[str, Any]]:
    """Stamp GPS trail coordinates evenly across `[travel_date 07:30 UTC .. day_end 17:30 UTC]`."""
    start_dt = datetime(travel_date.year, travel_date.month, travel_date.day, 7, 30, tzinfo=timezone.utc)
    end_date = travel_date + timedelta(days=max(duration_days - 1, 0))
    raw_end = datetime(end_date.year, end_date.month, end_date.day, 17, 30, tzinfo=timezone.utc)
    cap_end = now - timedelta(minutes=5)
    end_dt = min(raw_end, cap_end)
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
        else:  # "lonlat" from snap_to_road_network
            lng, lat = float(pt[0]), float(pt[1])
        frac = (idx / (n - 1)) if n > 1 else 0.0
        ts = start_dt + timedelta(seconds=total_secs * frac)
        result.append({"lat": lat, "lng": lng, "accuracy_m": accuracy_m, "ts": ts.isoformat()})
    return result


async def _store_location_samples_and_events(
    session,
    repo: CaseRepository,
    case_id: str,
    trail_points: list[dict[str, Any]],
    *,
    prefix: str,
) -> list[CaseEvent]:
    """Write location_samples rows and append matching location_sharing_toggled + location_update events."""
    now = datetime.now(timezone.utc)
    first_ts = datetime.fromisoformat(trail_points[0]["ts"]) if trail_points else now
    expires_at = (now + timedelta(days=30)).strftime("%Y-%m-%d %H:%M:%S")
    ev_toggle = CaseEvent(
        case_id=case_id,
        kind="location_sharing_toggled",
        actor="client",
        payload={"enabled": True},
        ts=first_ts - timedelta(seconds=15),
    )
    await repo.append_event(case_id, ev_toggle)
    events: list[CaseEvent] = [ev_toggle]

    sample_count = len(trail_points)
    event_step = max(1, sample_count // 28)

    for i, pt in enumerate(trail_points):
        ts_str = pt["ts"]
        sql_ts = ts_str.replace("T", " ")[:19]
        await session.execute(
            text(
                "INSERT INTO location_samples ("
                "id, case_id, sample_id, participant_ref, source, lat, lng, accuracy_m, "
                "captured_at, received_at, expires_at, created_at"
                ") VALUES ("
                ":id, :case_id, :sample_id, 'client-device', 'own_gps', :lat, :lng, :acc, "
                ":captured_at, :received_at, :expires_at, :created_at"
                ")"
            ),
            {
                "id": str(uuid.uuid4()),
                "case_id": case_id,
                "sample_id": f"{prefix}-{i:04d}-{uuid.uuid4().hex[:6]}",
                "lat": float(pt["lat"]),
                "lng": float(pt["lng"]),
                "acc": float(pt.get("accuracy_m") or 4.0),
                "captured_at": sql_ts,
                "received_at": sql_ts,
                "expires_at": expires_at,
                "created_at": sql_ts,
            },
        )
        if i % event_step == 0 or i == sample_count - 1:
            t_ev = datetime.fromisoformat(ts_str)
            ev_pt = CaseEvent(
                case_id=case_id,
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
            await repo.append_event(case_id, ev_pt)
            events.append(ev_pt)
    return events


async def _publish_scene_and_replay(
    session,
    map_repo: MapRepository,
    case: SafariCase,
    events: list[CaseEvent],
    *,
    scene_key: str,
    scene_title: str,
    shots_specs: list[SceneShotSpec],
) -> None:
    """Create & publish BOTH the authored 3D JourneyScene AND deterministic JourneyReplay."""
    draft = await map_repo.create_scene_draft(
        case_id=case.id,
        tenant_id=COMPANY_ID,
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

    scene_settings = get_settings().model_copy(update={"SCENES_ENABLED": True})
    director = SceneDirectorService(session, settings=scene_settings)
    replay, _ = await director.authorize(case, events)
    await director.publish(replay.id)


async def _phase3_recreate_journeys() -> None:
    """Recreate all 5 existing 2D/3D journeys plus a complete Bwindi Gorilla Memoir."""
    print("[Phase 3] Recreating all 12 complete pipelines including 5 2D/3D journeys + 2 POST_TRIP memoirs...")
    now = datetime.now(timezone.utc)

    async with session_scope() as session:
        defs = await AdminRepository(session).list_definitions(company_id=COMPANY_ID, active_only=True)
        set_checklist_definitions(defs)
        repo = CaseRepository(session)
        map_repo = MapRepository(session)
        manager = LiveSafariManager(repo=repo)
        media_storage = get_media_storage(get_settings())

        await _seed_pipeline_early_stages(session, repo, manager, media_storage)

        # ------------------------------------------------------------------
        # 7. IN_TRIP #1: Uganda Gorilla Circuit (a69ca2b5583943ad8591446b23c439bf)
        # ------------------------------------------------------------------
        ug_id = "a69ca2b5583943ad8591446b23c439bf"
        ug_pkg = await _load_package_dict(session, "ug-gorilla-primate-luxury-7d")
        ug_travel_date = (now - timedelta(days=6)).date()
        ug_snapped = snap_to_road_network([(p["lat"], p["lng"]) for p in UGANDA_BREADCRUMBS], region="uganda")
        ug_trail = _distribute_trail_timestamps(
            ug_snapped, ug_travel_date, 7, now, accuracy_m=4.2, coord_format="lonlat"
        )
        ug_sightings_spec = [
            ("Burchell's Zebra & Eland Herd", -0.6200, 30.9450, "Day 1: Afternoon bush walk in Mihingo foothills beside a dazzling herd of Burchell's zebra and majestic eland.", "lodge-mihingo-kopje.webp", "Lake Mburo National Park", 6),
            ("Kazinga Channel Hippo Pod & Nile Buffaloes", -0.1980, 29.9880, "Day 2: Twin-engine UWA boat glide within 15 meters of a huge Kazinga hippo pod and lone buffalo bulls.", "kazinga-hippos.webp", "Queen Elizabeth National Park", 5),
            ("Bunyaruguru Volcanic Craters & Olive Baboons", -0.2500, 29.9200, "Day 3: Sunrise drive along emerald Bunyaruguru explosion craters with olive baboons along the rim.", "crater-lake.webp", "Queen Elizabeth National Park", 4),
            ("Tree-Climbing Lions of Ishasha Fig Trees", -0.5840, 29.7420, "Day 4: Lionesses and dark-maned male resting effortlessly on horizontal sycamore fig branches in Ishasha.", "lion-pride.webp", "Ishasha Sector", 3),
            ("Albertine Montane Ridge & Forest Canopy", -0.9850, 29.6150, "Day 5: High ridge walk above Buhoma learning traditional forest lore through towering fern valleys.", "lodge-bwindi-forest-villa.webp", "Bwindi Impenetrable Forest", 2),
            ("Mountain Gorilla Silverback Troop (Mubare Family)", -1.0540, 29.7020, "Day 6: Sixty unforgettable minutes watching the dominant silverback and infants in Rushaga mist.", "gorilla-silverback.webp", "Bwindi Impenetrable Forest", 1),
            ("Lake Bunyonyi Terraced Islands & Crested Cranes", -1.2850, 29.9850, "Day 7: Dawn dugout canoe glide across Lake Bunyonyi as grey crowned cranes rose through morning mist.", "lake-bunyonyi.webp", "Lake Bunyonyi", 0),
        ]
        ug_sightings = []
        ug_kinds = ["fauna", "fauna", "flora", "fauna", "flora", "fauna", "culture_audio"]
        ug_slug_overrides = [
            ["zebra", "eland"],
            ["hippo", "buffalo"],
            ["crater_flora"],
            ["lion"],
            ["tree_fern"],
            ["mountain_gorilla"],
            ["crested_crane"],
        ]
        for idx, (species, lat, lng, note, fname, prov, days_ago) in enumerate(ug_sightings_spec):
            sid = str(uuid.uuid4())
            b = _read_landing_bytes(fname)
            await media_storage.put(ug_id, f"sighting-{sid}", b, "image/webp")
            is_gorilla = idx == 5
            ug_sightings.append(
                SightingRecord(
                    id=sid,
                    captured_at=(now - timedelta(days=days_ago, hours=2)).isoformat(),
                    note=note,
                    lat=lat,
                    lng=lng,
                    accuracy_m=3.6,
                    photo=SightingPhoto(artifact_id=f"sighting-{sid}", content_type="image/webp", size_bytes=len(b)),
                    moment_kind=ug_kinds[idx],
                    visibility_scope="trail_pulse" if is_gorilla else ("guide" if idx >= 3 else "private"),
                    species_slugs=ug_slug_overrides[idx],
                    tags=["tracker_shared", "sensitive_species_sector_only"] if is_gorilla else [],
                    provenance=prov,
                    location_source="client_gps",
                    location_precision="sector_only" if is_gorilla else "exact",
                    location_consent=True,
                    media_consent=True,
                    moderation_status="approved",
                )
            )
        ug_case = SafariCase(
            id=ug_id,
            user_id=f"user_{ug_id}",
            company_id=COMPANY_ID,
            current_step=SafariJourneyStep.IN_TRIP,
            trip_started_at=now - timedelta(days=6),
            client=ClientProfile(
                name="Elena & Daniel",
                email="safari-traveler@example.com",
                phone="+256 701 234 567",
                country="United States",
            ),
            preferences=TripPreferences(
                party_size=2,
                budget_usd=15200,
                travel_month="jul",
                interests=["gorillas", "tree-climbing lions", "luxury eco-lodges"],
                duration_days=7,
                travel_date=ug_travel_date,
            ),
            sightings=ug_sightings,
            location_sharing_enabled=True,
            location_trail=ug_trail,
        )
        ug_prop = await _attach_proposal_to_case(
            session, manager, ug_case, ug_pkg, version=1, party_size=2, month="jul", pinned_token="6bce66a92a85eb25e767a2627e5fe131"
        )
        ug_case.proposals = [ug_prop]
        ug_case.booking = _build_booking_from_package(ug_pkg, ug_prop)
        ug_case.payment = PaymentRecord(
            checkout_session_id=f"cs_{ug_id}",
            amount=int(round(ug_prop.price_usd * 0.30 * 100)),
            currency="USD",
            event_id=f"pay_{ug_id}",
            provider="stripe",
            status="confirmed",
        )
        av_ug, docs_ug = await _create_avatar_and_docs(
            media_storage,
            ug_case,
            initials="ED",
            bg_rgb=(44, 72, 46),
            doc_specs=[
                ("permit", "UWA Rushaga Mountain Gorilla Permit", "gorilla_permit", "2 Visitors - Rushaga Sector"),
                ("visa", "East Africa Tourist Visa (Uganda)", "ea_tourist_visa", "Multiple Entry E-Visa Approved"),
                ("vaccination", "Yellow Fever International Certificate", "vaccinations", "WHO ICVP Verified"),
            ],
        )
        ug_case.client.avatar_artifact_id = av_ug
        ug_case.client.avatar_content_type = "image/png"
        ug_case.travel_documents = docs_ug
        ug_case.checklist = _apply_docs_to_checklist(build_checklist_for_package(ug_pkg), docs_ug, mark_all_done=True)
        ug_case.trip_brief = await _attach_trip_brief(manager, ug_case, ug_pkg)
        await repo.create(ug_case)
        ug_events = await _store_location_samples_and_events(session, repo, ug_id, ug_trail, prefix="gps-ug")
        await _publish_scene_and_replay(
            session,
            map_repo,
            ug_case,
            ug_events,
            scene_key="uganda-gorilla-circuit-3d-flyover",
            scene_title="Uganda Gorilla & Primate Luxury Circuit 3D Flyover",
            shots_specs=[
                SceneShotSpec(ordinal=1, kind="overview", title="Entebbe to Western Rift Valley Overview", caption="Orbital staging across Lake Mburo, Queen Elizabeth, and Bwindi.", duration_ms=4500, camera_intent={"height": 85000.0, "heading": 245.0, "pitch": -35.0, "altitude_basis": "authored"}, layer_intent={"recorded-route": True, "sightings": True}),
                SceneShotSpec(ordinal=2, kind="journey_segment", title="Kazinga Channel & Ishasha Glide", caption="Low-altitude river sweep past Kazinga hippos and Ishasha tree lions.", duration_ms=4500, camera_intent={"height": 3200.0, "heading": 200.0, "pitch": -25.0, "altitude_basis": "authored"}, layer_intent={"recorded-route": True, "sightings": True}),
                SceneShotSpec(ordinal=3, kind="sighting", title="Bwindi Rushaga Gorilla Canopy", caption="Hovering above the misty bamboo slopes of the Mubare family.", duration_ms=5200, camera_intent={"height": 2800.0, "heading": 165.0, "pitch": -22.0, "altitude_basis": "authored"}, layer_intent={"sightings": True}),
                SceneShotSpec(ordinal=4, kind="reflection", title="Lake Bunyonyi Sunset Finale", caption="Calm sunset orbit above the 29 volcanic islands of Bunyonyi.", duration_ms=4800, camera_intent={"height": 2600.0, "heading": 120.0, "pitch": -20.0, "altitude_basis": "authored"}, layer_intent={"recorded-route": True, "sightings": True}),
            ],
        )

        # ------------------------------------------------------------------
        # 8. IN_TRIP #2: Tanzania Great Migration (case_tz_migration_2026)
        # ------------------------------------------------------------------
        tz_id = "case_tz_migration_2026"
        tz_pkg = await _load_package_dict(session, "tz-northern-circuit-luxury-9d")
        tz_travel_date = (now - timedelta(days=8)).date()
        tz_snapped = snap_to_road_network([(p["lat"], p["lng"]) for p in SERENGETI_BREADCRUMBS], region="tanzania")
        tz_trail = _distribute_trail_timestamps(
            tz_snapped, tz_travel_date, 9, now, accuracy_m=4.0, coord_format="lonlat"
        )
        tz_sightings_spec = [
            ("Arusha Coffee Estate & Blue Monkeys", -3.3670, 36.6830, "Day 1: Bourbon arabica estate walk under Mount Meru with playful blue monkeys.", "crater-lake.webp", "Arusha National Park", 8),
            ("African Bush Elephant Breeding Herd", -3.8500, 36.0000, "Day 2: Over seventy elephants descending red silt riverbanks under ancient Tarangire baobabs.", "desert-elephants.webp", "Tarangire National Park", 7),
            ("Eastern Black Rhinoceros Sanctuary", -3.2160, 35.5340, "Day 4: Critically endangered black rhino grazing near pink flamingos on Lake Magadi.", "zebra-plains.webp", "Ngorongoro Crater", 5),
            ("Moru Kopjes Resident Lion Pride", -2.5500, 34.8500, "Day 5: Pride of nine lions warming atop golden granite outcrops in Serengeti dusk.", "lion-pride.webp", "Serengeti National Park", 4),
            ("Serengeti Cheetah Mother & Cubs", -2.4800, 34.8800, "Day 6: Sleek cheetah mother scanning open grassland termite mounds with three playful cubs.", "cheetah-family.webp", "Serengeti National Park", 3),
            ("Hot Air Balloon Dawn Flight at 380m AGL", -2.4500, 34.9000, "Day 7: Silent sunrise drift over the waking Serengeti plains with champagne bush breakfast.", "balloon-canopy.webp", "Central Serengeti", 2),
            ("Mara River Wildebeest Crossing #4", -1.5500, 35.0500, "Day 8: Thousands of wildebeest surging across the rushing Mara River at Kogatende.", "migration-crossing.webp", "Northern Serengeti", 0),
        ]
        tz_sightings = []
        tz_kinds = ["flora", "fauna", "fauna", "fauna", "fauna", "milestone", "milestone"]
        for t_idx, (species, lat, lng, note, fname, prov, days_ago) in enumerate(tz_sightings_spec):
            sid = str(uuid.uuid4())
            b = _read_landing_bytes(fname)
            await media_storage.put(tz_id, f"sighting-{sid}", b, "image/webp")
            is_rhino = t_idx == 2
            is_recent = days_ago <= 2
            tz_sightings.append(
                SightingRecord(
                    id=sid,
                    captured_at=(now - timedelta(days=days_ago, hours=2)).isoformat(),
                    note=note,
                    lat=lat,
                    lng=lng,
                    accuracy_m=3.8,
                    photo=SightingPhoto(artifact_id=f"sighting-{sid}", content_type="image/webp", size_bytes=len(b)),
                    moment_kind=tz_kinds[t_idx],
                    visibility_scope="trail_pulse" if (is_rhino or is_recent) else "guide",
                    species_slugs=["rhino"] if is_rhino else [species],
                    tags=(
                        ["tracker_shared", "sensitive_species_sector_only"]
                        if is_rhino
                        else (["tracker_shared"] if is_recent else [])
                    ),
                    provenance=prov,
                    location_source="client_gps",
                    location_precision="sector_only" if is_rhino else "exact",
                    location_consent=True,
                    media_consent=True,
                    moderation_status="approved",
                )
            )
        tz_case = SafariCase(
            id=tz_id,
            user_id=f"user_{tz_id}",
            company_id=COMPANY_ID,
            current_step=SafariJourneyStep.IN_TRIP,
            trip_started_at=now - timedelta(days=8),
            client=ClientProfile(
                name="Tariq & Yasmin Mansoor",
                email="delivered+tariq@resend.dev",
                phone="+255 784 123 456",
                country="United Arab Emirates",
            ),
            preferences=TripPreferences(
                party_size=2,
                budget_usd=21000,
                travel_month="jul",
                interests=["great migration", "hot air balloon", "luxury camps"],
                duration_days=9,
                travel_date=tz_travel_date,
            ),
            sightings=tz_sightings,
            location_sharing_enabled=True,
            location_trail=tz_trail,
        )
        tz_prop = await _attach_proposal_to_case(
            session, manager, tz_case, tz_pkg, version=1, party_size=2, month="jul", pinned_token="7d8f303869a52bdb10c2147e1ad0902c"
        )
        tz_case.proposals = [tz_prop]
        tz_case.booking = _build_booking_from_package(tz_pkg, tz_prop)
        tz_case.payment = PaymentRecord(
            checkout_session_id=f"cs_{tz_id}",
            amount=int(round(tz_prop.price_usd * 0.30 * 100)),
            currency="USD",
            event_id=f"pay_{tz_id}",
            provider="stripe",
            status="confirmed",
        )
        av_tz, docs_tz = await _create_avatar_and_docs(
            media_storage,
            tz_case,
            initials="TM",
            bg_rgb=(120, 74, 34),
            doc_specs=[
                ("visa", "Tanzania Electronic Tourist Visa", "tz_luxury_visa", "Kilimanjaro Entry Approved"),
                ("flight", "Serengeti Dawn Hot Air Balloon Boarding Voucher", "balloon_flight_form", "Central Seronera Flight Confirmed"),
            ],
        )
        tz_case.client.avatar_artifact_id = av_tz
        tz_case.client.avatar_content_type = "image/png"
        tz_case.travel_documents = docs_tz
        tz_case.checklist = _apply_docs_to_checklist(build_checklist_for_package(tz_pkg), docs_tz, mark_all_done=True)
        tz_case.trip_brief = await _attach_trip_brief(manager, tz_case, tz_pkg)
        await repo.create(tz_case)
        tz_events = await _store_location_samples_and_events(session, repo, tz_id, tz_trail, prefix="gps-tz")
        await _publish_scene_and_replay(
            session,
            map_repo,
            tz_case,
            tz_events,
            scene_key="tanzania-migration-3d-flyover",
            scene_title="Tanzania Great Migration & Balloon 3D Flyover",
            shots_specs=[
                SceneShotSpec(ordinal=1, kind="overview", title="Arusha to Mara River Grand Corridor", caption="Orbital arc from Tarangire baobabs across the Ngorongoro rim into Serengeti.", duration_ms=4800, camera_intent={"height": 95000.0, "heading": 325.0, "pitch": -36.0, "altitude_basis": "authored"}, layer_intent={"recorded-route": True, "sightings": True}),
                SceneShotSpec(ordinal=2, kind="journey_segment", title="Ngorongoro Rim & Caldera Floor", caption="Sweeping descent along the ancient volcanic amphitheatre wall.", duration_ms=4500, camera_intent={"height": 3400.0, "heading": 310.0, "pitch": -28.0, "altitude_basis": "authored"}, layer_intent={"recorded-route": True, "sightings": True}),
                SceneShotSpec(ordinal=3, kind="sighting", title="Seronera Hot Air Balloon Glide", caption="Morning flight trajectory above Moru Kopjes and cheetah plains.", duration_ms=5200, camera_intent={"height": 2200.0, "heading": 350.0, "pitch": -22.0, "altitude_basis": "authored"}, layer_intent={"sightings": True}),
                SceneShotSpec(ordinal=4, kind="reflection", title="Kogatende Mara River Ford", caption="Final river crossing overlook across Northern Serengeti.", duration_ms=5000, camera_intent={"height": 1800.0, "heading": 10.0, "pitch": -24.0, "altitude_basis": "authored"}, layer_intent={"recorded-route": True, "sightings": True}),
            ],
        )

        # ------------------------------------------------------------------
        # 9. IN_TRIP #3: Jinja White Nile Rafting (case_jinja_nile_rafting_extreme)
        # ------------------------------------------------------------------
        jn_id = "case_jinja_nile_rafting_extreme"
        jn_pkg = await _load_package_dict(session, "ug-jinja-nile-rafting-2d")
        jn_travel_date = (now - timedelta(days=1)).date()
        jn_snapped = snap_to_road_network([(p[0], p[1]) for p in JINJA_NILE_CORRIDORS[0]], region="jinja_nile")
        jn_trail = _distribute_trail_timestamps(
            jn_snapped, jn_travel_date, 2, now, accuracy_m=3.0, coord_format="lonlat"
        )
        jn_day1_base = datetime(jn_travel_date.year, jn_travel_date.month, jn_travel_date.day, 8, 30, tzinfo=timezone.utc)
        jn_day2_date = now.date()
        jn_day2_base = min(
            datetime(jn_day2_date.year, jn_day2_date.month, jn_day2_date.day, 9, 0, tzinfo=timezone.utc),
            now - timedelta(hours=3),
        )
        jn_sightings_spec = [
            ("Day 1 - Explorers River Camp Briefing", 0.4841, 33.1636, "Day 1: Breakfast overlooking Bujagali rapids before helmet fitting with Africa's top river crew.", "jinja-bujagali-camp.webp", jn_day1_base),
            ("Day 1 - Overtime Rapid (4m Grade 5 Drop)", 0.5450, 33.0880, "Day 1: Launching over the famous 4-meter stepped waterfall drop in exploding white spray.", "nile-rafting.webp", jn_day1_base + timedelta(hours=2)),
            ("Day 1 - Itanda Falls & The Bad Place (Grade 5)", 0.5750, 33.0645, "Day 1: Navigating the roaring 5-meter hydraulic pillow of Itanda with safety kayaker escort.", "jinja-itanda-falls.webp", jn_day1_base + timedelta(hours=4)),
            ("Day 1 - Bujagali Drumming & Riverbank Sunset", 0.6170, 33.0505, "Day 1: Traditional riverbank celebration and sunset media review above Bujagali gorge.", "dancer.webp", jn_day1_base + timedelta(hours=7)),
            ("Day 2 - Nile High Gorge Overlook & Bungee Deck", 0.4910, 33.1520, "Day 2: Morning cliffside gorge panorama looking across the turquoise Victoria Nile canyon.", "jinja-bungee-gorge.webp", jn_day2_base),
            ("Day 2 - Source of the Nile Lake Victoria Cruise", 0.4220, 33.1950, "Day 2: Timber boat cruise weaving around papyrus bird islands at Lake Victoria's outlet.", "jinja-source-nile-boat.webp", jn_day2_base + timedelta(hours=1, minutes=20)),
            ("Day 2 - Mid-Stream Island Lunch & Calm Eddy", 0.5950, 33.0530, "Day 2: Peaceful lakeside finale over terraced granite channels at Lemala Wildwaters island.", "lake-bunyonyi.webp", jn_day2_base + timedelta(hours=2, minutes=30)),
        ]
        jn_sightings = []
        jn_kinds = ["milestone", "milestone", "milestone", "culture_audio", "milestone", "flora", "culture_audio"]
        for j_idx, (title, lat, lng, note, fname, cap_ts) in enumerate(jn_sightings_spec):
            sid = str(uuid.uuid4())
            b = _read_landing_bytes(fname)
            await media_storage.put(jn_id, f"sighting-{sid}", b, "image/webp")
            jn_sightings.append(
                SightingRecord(
                    id=sid,
                    captured_at=cap_ts.isoformat(),
                    note=note,
                    lat=lat,
                    lng=lng,
                    accuracy_m=3.0,
                    photo=SightingPhoto(artifact_id=f"sighting-{sid}", content_type="image/webp", size_bytes=len(b)),
                    moment_kind=jn_kinds[j_idx],
                    visibility_scope="trail_pulse" if j_idx in (1, 2) else "guide",
                    species_slugs=[title],
                    tags=["tracker_shared"] if j_idx in (1, 2) else [],
                    provenance="Upper Victoria Nile Corridor",
                    location_source="client_gps",
                    location_precision="exact",
                    location_consent=True,
                    media_consent=True,
                    moderation_status="approved",
                )
            )
        jn_case = SafariCase(
            id=jn_id,
            user_id=f"user_{jn_id}",
            company_id=COMPANY_ID,
            current_step=SafariJourneyStep.IN_TRIP,
            trip_started_at=datetime(jn_travel_date.year, jn_travel_date.month, jn_travel_date.day, 7, 30, tzinfo=timezone.utc),
            client=ClientProfile(
                name="Dr. Julian & Sarah Vance",
                email="vance.expeditions@adventures.example.com",
                phone="+256 772 100 200",
                country="Uganda",
            ),
            preferences=TripPreferences(
                party_size=4,
                budget_usd=2600,
                travel_month="jul",
                interests=["white water rafting", "itanda falls", "jinja"],
                duration_days=2,
                travel_date=jn_travel_date,
            ),
            sightings=jn_sightings,
            location_sharing_enabled=True,
            location_trail=jn_trail,
        )
        jn_prop = await _attach_proposal_to_case(
            session, manager, jn_case, jn_pkg, version=1, party_size=4, month="jul", pinned_token="jinja_rafting_token_2026"
        )
        jn_case.proposals = [jn_prop]
        jn_case.booking = _build_booking_from_package(jn_pkg, jn_prop)
        jn_case.payment = PaymentRecord(
            checkout_session_id=f"cs_{jn_id}",
            amount=int(round(jn_prop.price_usd * 0.30 * 100)),
            currency="USD",
            event_id=f"pay_{jn_id}",
            provider="manual",
            payment_method="mobile_money",
            reference="MOMO-NILE-2026",
            status="confirmed",
        )
        av_jn, docs_jn = await _create_avatar_and_docs(
            media_storage,
            jn_case,
            initials="JV",
            bg_rgb=(32, 82, 94),
            doc_specs=[
                ("permit", "Nile Grade 5 Whitewater Safety Waiver", "river_waiver", "4 Experienced Rafters Cleared"),
                ("insurance", "Adventure Activity Cover Certificate", "travel_insurance", "Emergency Evacuation Included"),
            ],
        )
        jn_case.client.avatar_artifact_id = av_jn
        jn_case.client.avatar_content_type = "image/png"
        jn_case.travel_documents = docs_jn
        jn_case.checklist = _apply_docs_to_checklist(build_checklist_for_package(jn_pkg), docs_jn, mark_all_done=True)
        jn_case.trip_brief = await _attach_trip_brief(manager, jn_case, jn_pkg)
        await repo.create(jn_case)
        jn_events = await _store_location_samples_and_events(session, repo, jn_id, jn_trail, prefix="gps-jinja")
        await _publish_scene_and_replay(
            session,
            map_repo,
            jn_case,
            jn_events,
            scene_key="jinja-nile-explorers-rafting-flyover",
            scene_title="Nile River Explorers: Grade 5 Rafting 3D Flyover",
            shots_specs=[
                SceneShotSpec(ordinal=1, kind="overview", title="Explorers River Camp at Bujagali", caption="Morning safety briefing above the Upper Victoria Nile rapids.", duration_ms=4800, camera_intent={"height": 1480.0, "heading": 345.0, "pitch": -26.0, "altitude_basis": "authored"}, layer_intent={"recorded-route": True, "sightings": True}),
                SceneShotSpec(ordinal=2, kind="journey_segment", title="Overtime (Grade 5 Stepped Drop)", caption="Descending into Overtime's 4-meter stepped waterfall drop.", duration_ms=5200, camera_intent={"height": 1320.0, "heading": 335.0, "pitch": -28.0, "altitude_basis": "authored"}, layer_intent={"recorded-route": True, "sightings": True}),
                SceneShotSpec(ordinal=3, kind="day_stop", title="Midway Pool & Bubugo Channels", caption="Tranquil river pool flanked by verdant granite river islands.", duration_ms=4600, camera_intent={"height": 1300.0, "heading": 20.0, "pitch": -25.0, "altitude_basis": "authored"}, layer_intent={"recorded-route": True, "sightings": True}),
                SceneShotSpec(ordinal=4, kind="sighting", title="Itanda Falls & The Bad Place", caption="Dramatic Grade 5 hydraulic hole below sacred cataracts.", duration_ms=5600, camera_intent={"height": 1280.0, "heading": 340.0, "pitch": -30.0, "altitude_basis": "authored"}, layer_intent={"sightings": True}),
                SceneShotSpec(ordinal=5, kind="sighting", title="Vengeance Rapid & Take-out Eddy", caption="High-velocity standing waves through the final forested gorge.", duration_ms=5200, camera_intent={"height": 1260.0, "heading": 330.0, "pitch": -30.0, "altitude_basis": "authored"}, layer_intent={"recorded-route": True, "sightings": True}),
                SceneShotSpec(ordinal=6, kind="reflection", title="Bujagali Camp Sunset Over the Nile", caption="Evening deck panorama looking north down the river corridor.", duration_ms=4800, camera_intent={"height": 1240.0, "heading": 355.0, "pitch": -24.0, "altitude_basis": "authored"}, layer_intent={"recorded-route": True, "sightings": True}),
            ],
        )

        # ------------------------------------------------------------------
        # 10. IN_TRIP #4: Rwenzori Margherita Summit (case_rwenzori_margherita_summit)
        # ------------------------------------------------------------------
        rw_id = "case_rwenzori_margherita_summit"
        rw_pkg = await _load_package_dict(session, "ug-rwenzori-margherita-summit-8d")
        rw_travel_date = (now - timedelta(days=7)).date()
        rw_trail = _distribute_trail_timestamps(
            RWENZORI_BREADCRUMBS, rw_travel_date, 8, now, accuracy_m=3.0, coord_format="dict"
        )
        rw_sightings_spec = [
            ("01 - Nyakalengija RMS Basecamp (1,615m)", 0.3486, 30.0250, "Day 1: Equipment weighing below the sunlit Portal Peaks at Mubuku gateway.", "mbale-wanale-ridge.webp", 7, "milestone", "guide", 1615.0, ["hut_arrival"]),
            ("02 - Kurt Shafer Bridge & Montane Forest", 0.3540, 29.9880, "Day 2: Crossing the Mahoma confluence past blue monkeys and giant tree ferns.", "rwenzori-trail-sun.webp", 6, "fauna", "guide", 2150.0, ["blue_monkey"]),
            ("03 - Nyabitaba Ridge & Bamboo Clouds (2,651m)", 0.3595, 29.9650, "Day 3: Climbing above Nyabitaba into mossy heather draped with glowing Usnea lichen.", "rwenzori-boardwalk.webp", 5, "flora", "guide", 2651.0, ["usnea_lichen", "heather_moss"]),
            ("04 - Lower Bigo Bog & Giant Lobelias (3,505m)", 0.3750, 29.9150, "Day 4: Tracing timber boardwalks through prehistoric giant groundsels in Bigo Bog.", "rwenzori-giant-lobelia.webp", 4, "flora", "guide", 3505.0, ["giant_lobelia", "giant_groundsel"]),
            ("05 - Lake Bujuku Glacial Cirque (3,920m)", 0.3800, 29.8920, "Day 5: Glacial reflections of Mount Baker and Mount Speke over still alpine waters.", "rwenzori-lake.webp", 3, "milestone", "guide", 3920.0, ["glacial_tarn"]),
            ("06 - Elena Glacier High Camp (4,541m)", 0.3840, 29.8780, "Day 6: Afternoon crampon and ice-axe briefing on rock shelves beside the Elena glacier.", "rwenzori-glacier.webp", 2, "milestone", "trail_pulse", 4541.0, ["crampon_point"]),
            ("07 - Stanley Plateau Ice Field (4,850m)", 0.3850, 29.8745, "Day 7: Pre-dawn roped traverse across crisp snowfields beneath breaking pink sky.", "summit-clouds.webp", 1, "milestone", "trail_pulse", 4850.0, ["summit_push"]),
            ("08 - Margherita Peak Summit (5,109m)", 0.3855, 29.8719, "Day 8: Standing atop Uganda's highest glacial peak overlooking both Congo and the Rift Valley.", "summit-group.webp", 0, "milestone", "trail_pulse", 5109.0, ["summit_push"]),
        ]
        rw_sightings = []
        for title, lat, lng, note, fname, days_ago, m_kind, v_scope, elev_m, s_slugs in rw_sightings_spec:
            sid = str(uuid.uuid4())
            b = _read_landing_bytes(fname)
            await media_storage.put(rw_id, f"sighting-{sid}", b, "image/webp")
            rw_sightings.append(
                SightingRecord(
                    id=sid,
                    captured_at=(now - timedelta(days=days_ago, hours=1)).isoformat(),
                    note=note,
                    lat=lat,
                    lng=lng,
                    accuracy_m=3.0,
                    photo=SightingPhoto(artifact_id=f"sighting-{sid}", content_type="image/webp", size_bytes=len(b)),
                    moment_kind=m_kind,
                    visibility_scope=v_scope,
                    elevation_m=elev_m,
                    species_slugs=s_slugs,
                    tags=["tracker_shared"] if v_scope == "trail_pulse" else [],
                    provenance="Rwenzori Central Circuit",
                    location_source="client_gps",
                    location_precision="exact",
                    location_consent=True,
                    media_consent=True,
                    moderation_status="approved",
                )
            )
        rw_sightings.append(
            SightingRecord(
                id=str(uuid.uuid4()),
                captured_at=(now - timedelta(days=3) + timedelta(hours=3)).isoformat(),
                note="Shared ginger tea and weather window notes at Bujuku Hut with botanist Clara Lindqvist and Guide Samuel.",
                lat=0.3802,
                lng=29.8920,
                accuracy_m=5.0,
                photo=None,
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
                media_consent=False,
                moderation_status="approved",
            )
        )
        rw_case = SafariCase(
            id=rw_id,
            user_id=f"user_{rw_id}",
            company_id=COMPANY_ID,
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
                travel_date=rw_travel_date,
            ),
            sightings=rw_sightings,
            location_sharing_enabled=True,
            location_sharing_scope="trackers",
            location_trail=rw_trail,
        )
        rw_prop = await _attach_proposal_to_case(
            session, manager, rw_case, rw_pkg, version=1, party_size=2, month="jul", pinned_token="rwenzori_summit_token_2026"
        )
        rw_case.proposals = [rw_prop]
        rw_case.booking = _build_booking_from_package(rw_pkg, rw_prop)
        rw_pkg_cents = int(round(rw_prop.price_usd * 100))
        rw_dep_cents = int(round(rw_prop.price_usd * 0.30 * 100))
        rw_bal_cents = rw_pkg_cents - rw_dep_cents
        rw_dep_pay = PaymentRecord(
            checkout_session_id=f"cs_{rw_id}_dep",
            amount=rw_dep_cents,
            currency="USD",
            paid_at=now - timedelta(days=45),
            event_id=f"pay_{rw_id}_dep",
            provider="stripe",
            status="confirmed",
            kind="deposit",
        )
        rw_bal_pay = PaymentRecord(
            checkout_session_id=f"manual:{rw_id}_bal",
            amount=rw_bal_cents,
            currency="USD",
            paid_at=now - timedelta(days=20),
            event_id=f"pay_{rw_id}_bal",
            provider="manual",
            status="confirmed",
            kind="balance",
            payment_method="bank_transfer",
            reference="WIRE-RWZ-2026-884",
            notes="Pre-departure 70% balance settled",
        )
        rw_porter_chg = ExtraChargeRecord(
            id="chg_rw_emergency_porter",
            category="gear_porter",
            title="Emergency High-Altitude Porter & Crampon Rental",
            description="Extra summit support porter and technical crampons issued at Elena Camp",
            amount_cents=28000,
            currency="USD",
            incurred_at=now - timedelta(hours=18),
            stage="IN_TRIP",
            added_by="ops@bigtensafaris.com",
            status="open",
        )
        rw_oxy_chg = ExtraChargeRecord(
            id="chg_rw_elena_sat_oxy",
            category="lodge_incidentals",
            title="Elena Camp Satellite Phone & Oxygen Check",
            description="Glacier weather dispatch check and pulse-oximeter medical review",
            amount_cents=14000,
            currency="USD",
            incurred_at=now - timedelta(hours=10),
            stage="IN_TRIP",
            added_by="ops@bigtensafaris.com",
            status="open",
        )
        rw_case.payment = rw_bal_pay
        rw_case.payments = [rw_dep_pay, rw_bal_pay]
        rw_case.extra_charges = [rw_porter_chg, rw_oxy_chg]
        av_rw, docs_rw = await _create_avatar_and_docs(
            media_storage,
            rw_case,
            initials="AS",
            bg_rgb=(42, 62, 78),
            doc_specs=[
                ("permit", "UWA Rwenzori Mountaineering & Summit Permit", "uwa_mountaineering_permit", "Central Circuit 8-Day Party"),
                ("insurance", "High-Altitude Glacier Helicopter Rescue Policy", "travel_insurance", "Covered up to 6,000m"),
            ],
        )
        rw_case.client.avatar_artifact_id = av_rw
        rw_case.client.avatar_content_type = "image/png"
        rw_case.travel_documents = docs_rw
        rw_case.checklist = _apply_docs_to_checklist(build_checklist_for_package(rw_pkg), docs_rw, mark_all_done=True)
        rw_case.trip_brief = await _attach_trip_brief(manager, rw_case, rw_pkg)
        await repo.create(rw_case)
        rw_events = await _store_location_samples_and_events(session, repo, rw_id, rw_trail, prefix="gps-rw")
        await _publish_scene_and_replay(
            session,
            map_repo,
            rw_case,
            rw_events,
            scene_key="rwenzori-margherita-ascent-flyover",
            scene_title="Rwenzori Margherita Summit 3D Ascent",
            shots_specs=[
                SceneShotSpec(ordinal=1, kind="overview", title="Mountains of the Moon Orbital Overview", caption="Ascending view from Nyakalengija up the Mubuku and Bujuku valleys.", duration_ms=4500, camera_intent={"height": 7500.0, "heading": 275.0, "pitch": -35.0, "altitude_basis": "authored"}, layer_intent={"recorded-route": True, "sightings": True}),
                SceneShotSpec(ordinal=2, kind="journey_segment", title="Bigo Bog & Heather Valley Glide", caption="Cruising above alpine boardwalks toward Lake Bujuku.", duration_ms=4400, camera_intent={"height": 4200.0, "heading": 295.0, "pitch": -28.0, "altitude_basis": "authored"}, layer_intent={"recorded-route": True, "sightings": True}),
                SceneShotSpec(ordinal=3, kind="sighting", title="Lake Bujuku & Stanley Glacier Face", caption="Direct approach over Elena Camp toward the glacial snowline.", duration_ms=5200, camera_intent={"height": 4500.0, "heading": 285.0, "pitch": -25.0, "altitude_basis": "authored"}, layer_intent={"sightings": True}),
                SceneShotSpec(ordinal=4, kind="reflection", title="Margherita Peak 5,109m Summit Orbit", caption="360-degree summit orbit over the Equatorial glaciers of Rwenzori.", duration_ms=5200, camera_intent={"height": 5400.0, "heading": 260.0, "pitch": -24.0, "altitude_basis": "authored"}, layer_intent={"recorded-route": True, "sightings": True}),
            ],
        )

        # ------------------------------------------------------------------
        # 11. POST_TRIP #5: Mount Elgon & Sipi Falls (case_studio_ea6f090d) + MEMOIR
        # ------------------------------------------------------------------
        el_id = "case_studio_ea6f090d"
        el_pkg = await _load_package_dict(session, "ug-mount-elgon-sipi-trek-5d")
        el_travel_date = (now - timedelta(days=4)).date()
        el_trail = _distribute_trail_timestamps(
            MOUNT_ELGON_TRAIL, el_travel_date, 5, now, accuracy_m=3.5, coord_format="latlng"
        )
        el_sightings_spec = [
            ("01 - Mbale Gateway Base", 1.0784, 34.1755, "Day 1: Expedition briefing in Mbale foothills beneath Wanale Ridge.", "mbale-wanale-ridge.webp", 4),
            ("02 - Sipi Falls Triple Cascade", 1.3412, 34.3644, "Day 2: Misty 100-meter Sipi waterfall gorge framed by Arabica coffee slopes.", "sipi-falls-cascade.webp", 3),
            ("03 - Kapkwai Forest Exploration Center", 1.3050, 34.4120, "Day 3: Ascending through giant bamboo and Podocarpus rainforest canopy.", "rwenzori-boardwalk.webp", 2),
            ("04 - Mude Cave Alpine Camp (3,500m)", 1.1820, 34.5120, "Day 4: Starlit moorland camp surrounded by Afro-alpine lobelias.", "rwenzori-giant-lobelia.webp", 1),
            ("05 - Wagagai Peak: Caldera Rim (4,321m)", 1.1210, 34.5420, "Day 5: Dawn summit overlooking the 40-square-kilometer Mount Elgon volcanic caldera.", "summit-group.webp", 0),
        ]
        el_sightings = []
        for title, lat, lng, note, fname, days_ago in el_sightings_spec:
            sid = str(uuid.uuid4())
            b = _read_landing_bytes(fname)
            await media_storage.put(el_id, f"sighting-{sid}", b, "image/webp")
            cap_day = el_travel_date + timedelta(days=(4 - days_ago))
            cap_dt = datetime(cap_day.year, cap_day.month, cap_day.day, 10, 15, tzinfo=timezone.utc)
            if cap_dt > now - timedelta(hours=5):
                cap_dt = now - timedelta(hours=5)
            el_sightings.append(
                SightingRecord(
                    id=sid,
                    captured_at=cap_dt.isoformat(),
                    note=note,
                    lat=lat,
                    lng=lng,
                    accuracy_m=3.5,
                    photo=SightingPhoto(artifact_id=f"sighting-{sid}", content_type="image/webp", size_bytes=len(b)),
                    species_slugs=[title],
                    provenance="Mount Elgon National Park",
                    location_source="client_gps",
                    location_precision="exact",
                    location_consent=True,
                    media_consent=True,
                    moderation_status="approved",
                )
            )
        el_case = SafariCase(
            id=el_id,
            user_id=f"user_{el_id}",
            company_id=COMPANY_ID,
            current_step=SafariJourneyStep.POST_TRIP,
            trip_started_at=datetime(el_travel_date.year, el_travel_date.month, el_travel_date.day, 7, 30, tzinfo=timezone.utc),
            trip_ended_at=now - timedelta(hours=4),
            client=ClientProfile(
                name="Sarah & Liam Explorer",
                email="sarah.liam.elgon@example.com",
                phone="+256 782 410 889",
                country="Uganda",
            ),
            preferences=TripPreferences(
                party_size=2,
                budget_usd=6800,
                travel_month="jul",
                interests=["sipi falls", "mount elgon", "caldera trekking"],
                duration_days=5,
                travel_date=el_travel_date,
            ),
            sightings=el_sightings,
            location_sharing_enabled=True,
            location_trail=el_trail,
        )
        el_prop = await _attach_proposal_to_case(
            session, manager, el_case, el_pkg, version=1, party_size=2, month="jul", pinned_token="mount_elgon_sipi_token_2026"
        )
        el_case.proposals = [el_prop]
        el_case.booking = _build_booking_from_package(el_pkg, el_prop)
        el_case.payment = PaymentRecord(
            checkout_session_id=f"cs_{el_id}",
            amount=int(round(el_prop.price_usd * 0.30 * 100)),
            currency="USD",
            event_id=f"pay_{el_id}",
            provider="stripe",
            status="confirmed",
        )
        av_el, docs_el = await _create_avatar_and_docs(
            media_storage,
            el_case,
            initials="SL",
            bg_rgb=(54, 72, 44),
            doc_specs=[
                ("permit", "UWA Mount Elgon & Wagagai Trekking Permit", "elgon_trek_permit", "2 Hikers - Sasa & Sipi Trail"),
                ("vaccination", "Yellow Fever Certificate", "vaccinations", "Valid International Certificate"),
            ],
        )
        el_case.client.avatar_artifact_id = av_el
        el_case.client.avatar_content_type = "image/png"
        el_case.travel_documents = docs_el
        el_case.checklist = _apply_docs_to_checklist(build_checklist_for_package(el_pkg), docs_el, mark_all_done=True)
        el_case.trip_brief = await _attach_trip_brief(manager, el_case, el_pkg)
        await repo.create(el_case)
        el_events = await _store_location_samples_and_events(session, repo, el_id, el_trail, prefix="gps-elgon")
        await repo.append_event(
            el_id,
            CaseEvent(
                actor="client",
                kind="campfire_response",
                detail="Zaabu reflection",
                payload={"prompt": "Most unforgettable vista", "response": "Watching sunrise break across the vast Mount Elgon caldera from Wagagai Peak while sipping warm spiced coffee."},
                ts=now - timedelta(hours=12),
            ),
        )
        await repo.append_event(
            el_id,
            CaseEvent(
                actor="client",
                kind="rating_submitted",
                detail="5-star guest rating",
                payload={"rating": 5, "comment": "Unmatched Sipi Falls and Wagagai trail logistics from start to finish."},
                ts=now - timedelta(hours=10),
            ),
        )
        await session.flush()
        el_memoir_id = await generate_memoir(el_case, manager, session)
        el_case.memoir_artifact_id = el_memoir_id
        el_case.memoir_version = 1
        el_case.memoir_generated_at = now
        await repo.save(el_case)
        await _publish_scene_and_replay(
            session,
            map_repo,
            el_case,
            el_events,
            scene_key="mount-elgon-sipi-3d-flyover",
            scene_title="Mount Elgon Caldera & Sipi Falls Trek 3D Flyover",
            shots_specs=[
                SceneShotSpec(ordinal=1, kind="overview", title="Mbale to Wagagai Caldera Overview", caption="Aerial vista from Sipi Falls waterfalls up to Mount Elgon's crater rim.", duration_ms=4500, camera_intent={"height": 38000.0, "heading": 85.0, "pitch": -35.0, "altitude_basis": "authored"}, layer_intent={"recorded-route": True, "sightings": True}),
                SceneShotSpec(ordinal=2, kind="journey_segment", title="Sipi Falls & Kapkwai Forest Ascent", caption="Climbing across triple waterfall ridges into bamboo cloud forest.", duration_ms=4500, camera_intent={"height": 3400.0, "heading": 115.0, "pitch": -25.0, "altitude_basis": "authored"}, layer_intent={"recorded-route": True, "sightings": True}),
                SceneShotSpec(ordinal=3, kind="sighting", title="Mude Cave Alpine Moorland", caption="Approaching the lobelia-dotted slopes below the summit crest.", duration_ms=4800, camera_intent={"height": 4200.0, "heading": 135.0, "pitch": -24.0, "altitude_basis": "authored"}, layer_intent={"sightings": True}),
                SceneShotSpec(ordinal=4, kind="reflection", title="Wagagai Peak 4,321m Caldera Panorama", caption="Summit hold overlooking East Africa's largest volcanic caldera.", duration_ms=5200, camera_intent={"height": 4900.0, "heading": 200.0, "pitch": -22.0, "altitude_basis": "authored"}, layer_intent={"recorded-route": True, "sightings": True}),
            ],
        )

        # ------------------------------------------------------------------
        # 12. POST_TRIP #6: Sofia Rossi Bwindi Gorilla Memoir (case_sofia_bwindi_memoir_2026)
        # ------------------------------------------------------------------
        sf_id = "case_sofia_bwindi_memoir_2026"
        sf_pkg = await _load_package_dict(session, "ug-bwindi-gorilla-classic-5d")
        sf_travel_date = (now - timedelta(days=4)).date()
        sf_trail_raw = [
            (0.0442, 32.4435),
            (-0.3410, 31.7380),
            (-0.6200, 30.9450),
            (-0.6333, 30.9500),
            (-0.9200, 29.6500),
            (-0.9850, 29.6150),
            (-1.0540, 29.7020),
        ]
        sf_snapped = snap_to_road_network(sf_trail_raw, region="uganda")
        sf_trail = _distribute_trail_timestamps(
            sf_snapped, sf_travel_date, 5, now, accuracy_m=4.0, coord_format="lonlat"
        )
        sf_sightings_spec = [
            ("Burchell's Zebra Crossing at Mburo", -0.6200, 30.9450, "Day 1: Late-afternoon bush drive overlooking golden acacia plains at Mihingo Lodge.", "lodge-mihingo-kopje.webp", 0),
            ("Kigezi Mist Ridges Above Bwindi", -0.9850, 29.6150, "Day 2: Misty emerald canopy rolling into the Impenetrable Forest boundary.", "lodge-bwindi-forest-villa.webp", 1),
            ("Habituated Silverback Gorilla Family", -1.0540, 29.7020, "Day 3: Gentle dominant silverback watching quietly as two infants wrestled in bamboo vines.", "gorilla-silverback.webp", 2),
            ("Crater Valley Sunset Farewell", -0.9200, 29.6500, "Day 4: Sunset reflections over the terraced emerald valleys on our return route.", "lake-bunyonyi.webp", 3),
        ]
        sf_sightings = []
        for title, lat, lng, note, fname, day_offset in sf_sightings_spec:
            sid = str(uuid.uuid4())
            b = _read_landing_bytes(fname)
            await media_storage.put(sf_id, f"sighting-{sid}", b, "image/webp")
            cap_day = sf_travel_date + timedelta(days=day_offset)
            cap_dt = datetime(cap_day.year, cap_day.month, cap_day.day, 10, 30, tzinfo=timezone.utc)
            sf_sightings.append(
                SightingRecord(
                    id=sid,
                    captured_at=cap_dt.isoformat(),
                    note=note,
                    lat=lat,
                    lng=lng,
                    accuracy_m=3.8,
                    photo=SightingPhoto(artifact_id=f"sighting-{sid}", content_type="image/webp", size_bytes=len(b)),
                    species_slugs=[title],
                    provenance="Bwindi & Lake Mburo Circuit",
                    location_source="client_gps",
                    location_precision="exact",
                    location_consent=True,
                    media_consent=True,
                    moderation_status="approved",
                )
            )
        sf_case = SafariCase(
            id=sf_id,
            user_id=f"user_{sf_id}",
            company_id=COMPANY_ID,
            current_step=SafariJourneyStep.POST_TRIP,
            trip_started_at=datetime(sf_travel_date.year, sf_travel_date.month, sf_travel_date.day, 7, 30, tzinfo=timezone.utc),
            trip_ended_at=now - timedelta(hours=6),
            client=ClientProfile(
                name="Sofia Rossi",
                email="sofia.rossi@example.com",
                phone="+39 347 555 0112",
                country="Italy",
            ),
            preferences=TripPreferences(
                party_size=2,
                budget_usd=12000,
                travel_month="jul",
                interests=["gorillas", "photography", "cultural walk"],
                duration_days=5,
                travel_date=sf_travel_date,
            ),
            sightings=sf_sightings,
            location_sharing_enabled=True,
            location_trail=sf_trail,
        )
        sf_prop = await _attach_proposal_to_case(
            session, manager, sf_case, sf_pkg, version=1, party_size=2, month="jul"
        )
        sf_case.proposals = [sf_prop]
        sf_case.booking = _build_booking_from_package(sf_pkg, sf_prop)
        sf_pkg_cents = int(round(sf_prop.price_usd * 100))
        sf_dep_cents = int(round(sf_prop.price_usd * 0.30 * 100))
        sf_bal_cents = sf_pkg_cents - sf_dep_cents
        sf_dep_pay = PaymentRecord(
            checkout_session_id=f"cs_{sf_id}_dep",
            amount=sf_dep_cents,
            currency="USD",
            paid_at=now - timedelta(days=52),
            event_id=f"pay_{sf_id}_dep",
            provider="stripe",
            status="confirmed",
            kind="deposit",
        )
        sf_bal_pay = PaymentRecord(
            checkout_session_id=f"manual:{sf_id}_bal",
            amount=sf_bal_cents,
            currency="USD",
            paid_at=now - timedelta(days=25),
            event_id=f"pay_{sf_id}_bal",
            provider="manual",
            status="confirmed",
            kind="balance",
            payment_method="bank_transfer",
            reference="WIRE-ROSSI-2026-409",
        )
        sf_extra_pay = PaymentRecord(
            id="pay_rec_sf_extra",
            checkout_session_id=f"cs_{sf_id}_extra",
            amount=32000,
            currency="USD",
            paid_at=now - timedelta(hours=8),
            event_id=f"pay_{sf_id}_extra",
            provider="stripe",
            status="confirmed",
            kind="extra_settlement",
        )
        sf_spa_charge = ExtraChargeRecord(
            id="chg_sf_spa_bush_dinner",
            category="lodge_incidentals",
            title="Bwindi Forest Spa & Private Bush Dinner",
            description="Post-trek wellness treatment and private candlelit forest dinner",
            amount_cents=32000,
            currency="USD",
            incurred_at=now - timedelta(days=1),
            stage="POST_TRIP",
            added_by="ops@bigtensafaris.com",
            status="settled",
            settled_by_payment_id=sf_extra_pay.id,
        )
        sf_case.payment = sf_extra_pay
        sf_case.payments = [sf_dep_pay, sf_bal_pay, sf_extra_pay]
        sf_case.extra_charges = [sf_spa_charge]
        av_sf, docs_sf = await _create_avatar_and_docs(
            media_storage,
            sf_case,
            initials="SR",
            bg_rgb=(110, 56, 48),
            doc_specs=[
                ("permit", "UWA Bwindi Gorilla Permit", "gorilla_permit", "Rushaga Family Confirmed"),
                ("visa", "Uganda Tourist E-Visa", "visa", "Passport IT-663210 Approved"),
                ("vaccination", "Yellow Fever Certificate", "vaccinations", "WHO Certificate Verified"),
            ],
        )
        sf_case.client.avatar_artifact_id = av_sf
        sf_case.client.avatar_content_type = "image/png"
        sf_case.travel_documents = docs_sf
        sf_case.checklist = _apply_docs_to_checklist(build_checklist_for_package(sf_pkg), docs_sf, mark_all_done=True)
        sf_case.trip_brief = await _attach_trip_brief(manager, sf_case, sf_pkg)
        await repo.create(sf_case)
        sf_events = await _store_location_samples_and_events(session, repo, sf_id, sf_trail, prefix="gps-sofia")
        await repo.append_event(
            sf_id,
            CaseEvent(
                actor="client",
                kind="campfire_response",
                detail="Zaabu reflection",
                payload={"prompt": "Favorite campfire memory", "response": "Sitting in pure silence ten meters from the silverback while rain pattered softly on wild fern leaves."},
                ts=now - timedelta(hours=18),
            ),
        )
        await repo.append_event(
            sf_id,
            CaseEvent(
                actor="client",
                kind="rating_submitted",
                detail="5-star guest rating",
                payload={"rating": 5, "comment": "Zaabu, Zuri, and the Safari Pass kept every detail effortless."},
                ts=now - timedelta(hours=16),
            ),
        )
        await session.flush()
        sf_memoir_id = await generate_memoir(sf_case, manager, session)
        sf_case.memoir_artifact_id = sf_memoir_id
        sf_case.memoir_version = 1
        sf_case.memoir_generated_at = now
        await repo.save(sf_case)
        await _publish_scene_and_replay(
            session,
            map_repo,
            sf_case,
            sf_events,
            scene_key="bwindi-gorilla-memoir-3d-flyover",
            scene_title="Bwindi Gorilla Classic 3D Memoir Flyover",
            shots_specs=[
                SceneShotSpec(ordinal=1, kind="overview", title="Lake Mburo to Bwindi Forest Corridor", caption="Overview across southern Uganda savannahs to the Albertine Rift forest.", duration_ms=4400, camera_intent={"height": 78000.0, "heading": 240.0, "pitch": -34.0, "altitude_basis": "authored"}, layer_intent={"recorded-route": True, "sightings": True}),
                SceneShotSpec(ordinal=2, kind="journey_segment", title="Mihingo Kopjes Approach", caption="Low aerial sweep above Lake Mburo rock outcrops.", duration_ms=4200, camera_intent={"height": 2800.0, "heading": 225.0, "pitch": -25.0, "altitude_basis": "authored"}, layer_intent={"recorded-route": True, "sightings": True}),
                SceneShotSpec(ordinal=3, kind="sighting", title="Bwindi Silverback Canopy", caption="Holding over the montane forest clearing in Rushaga.", duration_ms=5000, camera_intent={"height": 2600.0, "heading": 190.0, "pitch": -22.0, "altitude_basis": "authored"}, layer_intent={"sightings": True}),
                SceneShotSpec(ordinal=4, kind="reflection", title="Kigezi Highlands Farewell Orbit", caption="Evening twilight sweep over terraced valley ridges.", duration_ms=4600, camera_intent={"height": 3200.0, "heading": 110.0, "pitch": -20.0, "altitude_basis": "authored"}, layer_intent={"recorded-route": True, "sightings": True}),
            ],
        )

        # ------------------------------------------------------------------
        # 13. IN_TRIP #5: Clara Lindqvist Botanical Trek on SAME Rwenzori Spine
        # ------------------------------------------------------------------
        clara_id = "case_rwenzori_clara_botanical"
        clara_travel_date = (now - timedelta(days=5)).date()
        clara_breadcrumbs = [
            {"lat": 0.3486, "lng": 30.0250},
            {"lat": 0.3518, "lng": 30.0085},
            {"lat": 0.3540, "lng": 29.9880},
            {"lat": 0.3595, "lng": 29.9650},
            {"lat": 0.3665, "lng": 29.9420},
            {"lat": 0.3712, "lng": 29.9275},
            {"lat": 0.3750, "lng": 29.9150},
            {"lat": 0.3788, "lng": 29.8985},  # Irene Lakes Botanical Detour Loop
            {"lat": 0.3822, "lng": 29.9035},
            {"lat": 0.3834, "lng": 29.8960},
            {"lat": 0.3802, "lng": 29.8920},  # Rejoins Bujuku Hut
            {"lat": 0.3818, "lng": 29.8885},  # Upper Bujuku Birding Spur
        ]
        clara_trail = _distribute_trail_timestamps(
            clara_breadcrumbs, clara_travel_date, 6, now, accuracy_m=3.2, coord_format="dict"
        )
        clara_specs = [
            (
                "Day 1 - Guide Samuel & Head Porter Bosco at Nyakalengija",
                0.3486,
                30.0250,
                "Day 1: Morning briefing with Rwenzori Mountain Guide Samuel and Head Porter Bosco before entering the Mubuku forest.",
                "rwenzori-trail-sun.webp",
                now - timedelta(days=5),
                "person_met",
                "private",
                1615.0,
                [],
                "Samuel & Head Porter Bosco",
                "guide",
                None,
                ["person_met", "role:guide"],
                "Nyakalengija Basecamp (1,615m)",
            ),
            (
                "Day 2 - Crimson-Winged Ruwenzori Turaco in Bamboo Zone",
                0.3552,
                29.9830,
                "Day 2: Endemic Ruwenzori Turaco flashing crimson wings across sunlit bamboo above Kurt Shafer Bridge.",
                "sipi-falls-cascade.webp",
                now - timedelta(days=4),
                "fauna",
                "trail_pulse",
                2420.0,
                ["ruwenzori_turaco"],
                None,
                None,
                None,
                ["tracker_shared"],
                "Mahoma Bamboo Zone",
            ),
            (
                "Day 3 - Bearded Usnea Lichen & Tree Heather",
                0.3601,
                29.9635,
                "Day 3: Cloud-soaked tree heather draped in emerald Usnea lichen and highland ferns along Nyabitaba Ridge.",
                "rwenzori-boardwalk.webp",
                now - timedelta(days=3),
                "flora",
                "guide",
                2980.0,
                ["usnea_lichen", "heather_moss"],
                None,
                None,
                None,
                [],
                "Nyabitaba Ridge (2,980m)",
            ),
            (
                "Day 4 - Three-Horned Chameleon near John Matte",
                0.3712,
                29.9275,
                "Day 4: Slow-moving Three-horned Rwenzori Chameleon clinging to a frosty heather branch beside the bog boardwalk.",
                "mbale-wanale-ridge.webp",
                now - timedelta(days=2),
                "fauna",
                "trail_pulse",
                3410.0,
                ["three_horned_chameleon"],
                None,
                None,
                None,
                ["tracker_shared"],
                "John Matte Bog (3,410m)",
            ),
            (
                "Day 5 - Giant Lobelia & Dendrosenecio on Irene Lakes Detour",
                0.3822,
                29.9035,
                "Day 5: Sculptural Lobelia wollastonii and Dendrosenecio groves mirrored in the quiet upper Irene Lakes tarn.",
                "rwenzori-giant-lobelia.webp",
                now - timedelta(days=1, hours=3),
                "flora",
                "trail_pulse",
                3890.0,
                ["giant_lobelia", "giant_groundsel"],
                None,
                None,
                None,
                ["tracker_shared"],
                "Irene Lakes Botanical Loop (3,890m)",
            ),
            (
                "Day 5 - Ginger Tea with Dr. Alistair & Elena at Bujuku Hut",
                0.3802,
                29.8920,
                "Day 5: Crossed paths at Bujuku Hut hearth — swapped glacier weather notes with Dr. Alistair & Elena over hot ginger tea.",
                "rwenzori-lake.webp",
                now - timedelta(days=1) + timedelta(hours=1),
                "person_met",
                "private",
                3920.0,
                [],
                "Dr. Alistair & Elena",
                "fellow_traveler",
                rw_id,
                ["person_met", "role:fellow_traveler"],
                "Bujuku Hut (3,920m)",
            ),
            (
                "Day 6 - Evening Bakonzo Mountain Trail Song & Glacier Wind",
                0.3818,
                29.8885,
                "Day 6: Recorded the porters' rhythmic Bakonzo climbing song echoing off Mount Baker cliffs under first dusk light.",
                "summit-clouds.webp",
                now - timedelta(hours=4),
                "culture_audio",
                "guide",
                3960.0,
                ["bakonzo_trail_song"],
                None,
                None,
                None,
                [],
                "Upper Bujuku Spur (3,960m)",
            ),
        ]
        clara_sightings = []
        for (
            _title,
            lat,
            lng,
            note,
            fname,
            cap_dt,
            m_kind,
            v_scope,
            elev_m,
            s_slugs,
            p_name,
            p_role,
            enc_cid,
            s_tags,
            prov_label,
        ) in clara_specs:
            sid = str(uuid.uuid4())
            b = _read_landing_bytes(fname)
            await media_storage.put(clara_id, f"sighting-{sid}", b, "image/webp")
            clara_sightings.append(
                SightingRecord(
                    id=sid,
                    captured_at=cap_dt.isoformat(),
                    note=note,
                    lat=lat,
                    lng=lng,
                    accuracy_m=3.2,
                    photo=SightingPhoto(artifact_id=f"sighting-{sid}", content_type="image/webp", size_bytes=len(b)),
                    moment_kind=m_kind,
                    visibility_scope=v_scope,
                    person_name=p_name,
                    person_role=p_role,
                    encounter_case_id=enc_cid,
                    elevation_m=elev_m,
                    species_slugs=s_slugs,
                    tags=s_tags,
                    provenance=prov_label,
                    location_source="client_gps",
                    location_precision="exact",
                    location_consent=True,
                    media_consent=True,
                    moderation_status="approved",
                )
            )
        clara_case = SafariCase(
            id=clara_id,
            user_id=f"user_{clara_id}",
            company_id=COMPANY_ID,
            current_step=SafariJourneyStep.IN_TRIP,
            trip_started_at=now - timedelta(days=5),
            client=ClientProfile(
                name="Clara Lindqvist",
                email="clara.lindqvist@botanical.example.com",
                phone="+46 70 442 8810",
                country="Sweden",
            ),
            preferences=TripPreferences(
                party_size=1,
                budget_usd=9800,
                travel_month="jul",
                interests=["alpine flora", "giant lobelia", "birding", "rwenzori"],
                duration_days=8,
                travel_date=clara_travel_date,
            ),
            sightings=clara_sightings,
            location_sharing_enabled=True,
            location_sharing_scope="trackers",
            location_trail=clara_trail,
        )
        clara_prop = await _attach_proposal_to_case(
            session,
            manager,
            clara_case,
            rw_pkg,
            version=1,
            party_size=1,
            month="jul",
            pinned_token="rwenzori_clara_token_2026",
        )
        clara_case.proposals = [clara_prop]
        clara_case.booking = _build_booking_from_package(rw_pkg, clara_prop)
        clara_pkg_cents = int(round(clara_prop.price_usd * 100))
        clara_dep_cents = int(round(clara_prop.price_usd * 0.30 * 100))
        clara_bal_cents = clara_pkg_cents - clara_dep_cents
        clara_dep_pay = PaymentRecord(
            checkout_session_id=f"cs_{clara_id}_dep",
            amount=clara_dep_cents,
            currency="USD",
            paid_at=now - timedelta(days=42),
            event_id=f"pay_{clara_id}_dep",
            provider="stripe",
            status="confirmed",
            kind="deposit",
        )
        clara_bal_pay = PaymentRecord(
            checkout_session_id=f"manual:{clara_id}_bal",
            amount=clara_bal_cents,
            currency="USD",
            paid_at=now - timedelta(days=16),
            event_id=f"pay_{clara_id}_bal",
            provider="manual",
            status="confirmed",
            kind="balance",
            payment_method="bank_transfer",
            reference="WIRE-CLARA-2026-22",
        )
        clara_extra_pay = PaymentRecord(
            id="pay_rec_clara_extra",
            checkout_session_id=f"manual:{clara_id}_extra",
            amount=18000,
            currency="USD",
            paid_at=now - timedelta(days=2),
            event_id=f"pay_{clara_id}_extra",
            provider="manual",
            status="confirmed",
            kind="extra_settlement",
            payment_method="mobile_money",
            reference="MOMO-UG-99412",
        )
        clara_botanical_chg = ExtraChargeRecord(
            id="chg_clara_irene_botanist",
            category="activity",
            title="Irene Lakes Botanical Guide Extension",
            description="Dedicated Rwenzori flora specialist for the off-spine Irene Lakes detour",
            amount_cents=18000,
            currency="USD",
            incurred_at=now - timedelta(days=3),
            stage="IN_TRIP",
            added_by="ops@bigtensafaris.com",
            status="settled",
            settled_by_payment_id=clara_extra_pay.id,
        )
        clara_case.payment = clara_extra_pay
        clara_case.payments = [clara_dep_pay, clara_bal_pay, clara_extra_pay]
        clara_case.extra_charges = [clara_botanical_chg]
        av_clara, docs_clara = await _create_avatar_and_docs(
            media_storage,
            clara_case,
            initials="CL",
            bg_rgb=(36, 92, 62),
            doc_specs=[
                ("permit", "UWA Rwenzori Botanical & Alpine Trek Permit", "uwa_mountaineering_permit", "Solo Botanical Researcher Approved"),
                ("insurance", "High-Altitude Alpine Rescue Cover", "travel_insurance", "Covered up to 6,000m"),
            ],
        )
        clara_case.client.avatar_artifact_id = av_clara
        clara_case.client.avatar_content_type = "image/png"
        clara_case.travel_documents = docs_clara
        clara_case.checklist = _apply_docs_to_checklist(build_checklist_for_package(rw_pkg), docs_clara, mark_all_done=True)
        clara_case.trip_brief = await _attach_trip_brief(manager, clara_case, rw_pkg)
        await repo.create(clara_case)
        clara_events = await _store_location_samples_and_events(session, repo, clara_id, clara_trail, prefix="gps-clara")
        await _publish_scene_and_replay(
            session,
            map_repo,
            clara_case,
            clara_events,
            scene_key="rwenzori-clara-botanical-3d",
            scene_title="Rwenzori Botanical Loop & Irene Lakes 3D Journey",
            shots_specs=[
                SceneShotSpec(ordinal=1, kind="overview", title="Mubuku Forest to Irene Lakes Corridor", caption="Clara's botanical field route diverging east from the Central Circuit spine.", duration_ms=4400, camera_intent={"height": 6800.0, "heading": 290.0, "pitch": -34.0, "altitude_basis": "authored"}, layer_intent={"recorded-route": True, "sightings": True}),
                SceneShotSpec(ordinal=2, kind="sighting", title="Nyabitaba Bamboo & Usnea Lichen Canopy", caption="Hovering above endemic turaco habitat and mossy heather ridges.", duration_ms=4600, camera_intent={"height": 3400.0, "heading": 280.0, "pitch": -28.0, "altitude_basis": "authored"}, layer_intent={"sightings": True}),
                SceneShotSpec(ordinal=3, kind="journey_segment", title="Irene Lakes Giant Lobelia Detour", caption="Off-spine botanical valley loop at 3,890m elevation.", duration_ms=5000, camera_intent={"height": 3600.0, "heading": 245.0, "pitch": -25.0, "altitude_basis": "authored"}, layer_intent={"recorded-route": True, "sightings": True}),
                SceneShotSpec(ordinal=4, kind="reflection", title="Bujuku Hut Encounter Above Lake Bujuku", caption="Evening hearth meetup with Guide Samuel and Dr. Alistair & Elena.", duration_ms=4800, camera_intent={"height": 3900.0, "heading": 265.0, "pitch": -22.0, "altitude_basis": "authored"}, layer_intent={"recorded-route": True, "sightings": True}),
            ],
        )

        await session.commit()
    print("  Recreated all 7 expedition & memoir pipelines (including two distinct Mt. Rwenzori journeys on the same huts).")


async def rebuild_all() -> None:
    await _phase1_purge_old_pipelines()
    await _phase2_rebuild_catalogue()
    try:
        await _phase3_recreate_journeys()
    finally:
        clear_checklist_definitions()
    print("\nClean zero-orphan Safari rebuild complete (13 pipelines, 12 packages, 6+1 2D/3D journeys).")


if __name__ == "__main__":
    asyncio.run(rebuild_all())
