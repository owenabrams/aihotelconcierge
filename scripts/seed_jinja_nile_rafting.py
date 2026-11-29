import asyncio
from datetime import datetime, timezone, timedelta
import json
import os
from pathlib import Path
import sys
import uuid

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

if "DATABASE_URL" not in os.environ and os.environ.get("FORCE_POSTGRES") != "1":
    os.environ["DATABASE_URL"] = "sqlite+aiosqlite:///./safari_cases.db"

from sqlalchemy import text
from app.db import session_scope, CaseRepository
from app.map_repository import MapRepository
from app.map_schema import SceneDraftCreate, SceneShotSpec
from app.scenes.service import SceneDirectorService
from app.adapters.media import get_media_storage
from app.road_network import snap_to_road_network, JINJA_NILE_CORRIDORS
from app.settings import get_settings
from app.state_schema import (
    SafariCase,
    SafariJourneyStep,
    ClientProfile,
    TripPreferences,
    ProposalRecord,
    BookingSnapshot,
    BookingLodgeSnapshot,
    SightingRecord,
    SightingPhoto,
    CaseEvent,
)

async def seed_jinja_nile_rafting_case():
    print("=" * 80)
    print("🌊 REBUILDING JINJA NILE RAFTING EXPEDITION WITH REAL RAFTAFRICA (NRE) DATA")
    print("=" * 80)

    now = datetime.now(timezone.utc)
    jinja_case_id = "case_jinja_nile_rafting_extreme"
    jinja_token = "jinja_rafting_token_2026"
    nepal_case_id = "case_nepal_melamchi_godseye"
    company_id = get_settings().DEFAULT_COMPANY_ID

    async with session_scope() as session:
        await session.execute(text("PRAGMA foreign_keys = OFF;"))

        # 1. Clean out Nepal case if present
        print(f"Purging Nepal case {nepal_case_id}...")
        await session.execute(text("DELETE FROM cases WHERE id = :cid"), {"cid": nepal_case_id})
        await session.execute(text("DELETE FROM case_events WHERE case_id = :cid"), {"cid": nepal_case_id})
        await session.execute(text("DELETE FROM location_samples WHERE case_id = :cid"), {"cid": nepal_case_id})
        await session.execute(text("DELETE FROM journey_scene_shots WHERE scene_id IN (SELECT id FROM journey_scenes WHERE case_id = :cid)"), {"cid": nepal_case_id})
        await session.execute(text("DELETE FROM journey_scenes WHERE case_id = :cid"), {"cid": nepal_case_id})
        await session.execute(text("DELETE FROM journey_replay_shots WHERE replay_id IN (SELECT id FROM journey_replays WHERE case_id = :cid)"), {"cid": nepal_case_id})
        await session.execute(text("DELETE FROM journey_replays WHERE case_id = :cid"), {"cid": nepal_case_id})
        print("  ✓ Purged Nepal records.")

        # 2. Clean existing Jinja rafting case to rebuild freshly
        print(f"Deleting previous {jinja_case_id} records...")
        await session.execute(text("DELETE FROM cases WHERE id = :cid"), {"cid": jinja_case_id})
        await session.execute(text("DELETE FROM case_events WHERE case_id = :cid"), {"cid": jinja_case_id})
        await session.execute(text("DELETE FROM location_samples WHERE case_id = :cid"), {"cid": jinja_case_id})
        await session.execute(text("DELETE FROM journey_scene_shots WHERE scene_id IN (SELECT id FROM journey_scenes WHERE case_id = :cid)"), {"cid": jinja_case_id})
        await session.execute(text("DELETE FROM journey_scenes WHERE case_id = :cid"), {"cid": jinja_case_id})
        await session.execute(text("DELETE FROM journey_replay_shots WHERE replay_id IN (SELECT id FROM journey_replays WHERE case_id = :cid)"), {"cid": jinja_case_id})
        await session.execute(text("DELETE FROM journey_replays WHERE case_id = :cid"), {"cid": jinja_case_id})
        await session.commit()
        print("  ✓ Cleaned previous Jinja case.")

        repo = CaseRepository(session)
        map_repo = MapRepository(session)

        # 3. Define Real Nile River Explorers (Raft Africa) Lodges & Camps
        lodges = [
            BookingLodgeSnapshot(
                id="lodge-explorers-river-camp",
                name="Nile River Explorers River Camp (Bujagali)",
                park="Upper Victoria Nile Reserve",
                country="Uganda",
                nights=1,
                lat=0.4841,
                lng=33.1636,
                hero_image_url="/client/landing/nile-explorers-camp-morning.webp",
            ),
            BookingLodgeSnapshot(
                id="lodge-the-haven-jinja",
                name="The Haven Eco River Lodge",
                park="Victoria Nile Overlook",
                country="Uganda",
                nights=1,
                lat=0.5427,
                lng=33.0896,
                hero_image_url="/client/landing/crater-lake.webp",
            ),
            BookingLodgeSnapshot(
                id="lodge-wildwaters-island",
                name="Lemala Wildwaters Private River Island Lodge",
                park="Kalagala & Itanda Falls Reserve",
                country="Uganda",
                nights=1,
                lat=0.5950,
                lng=33.0530,
                hero_image_url="/client/landing/zanzibar-beach.webp",
            ),
        ]

        # 4. Define 10 Authentic Stages Based on raftafrica.com Trip Info, River Map & Bujagali Map
        # 100% faithful to Nile River Explorers Grade 5 White Water Rafting Itinerary
        stops_def = [
            {
                "name": "Explorers River Camp: Breakfast & Equipment Briefing (09:00 AM)",
                "category": "Camp Meeting Point & Gear Fitting",
                "lat": 0.4841,
                "lng": 33.1636,
                "alt": 1150,
                "day": 1,
                "note": "Start the morning with a delicious breakfast overlooking the Nile at Explorers River Camp at Bujagali. After an initial briefing from our guide, rafters are fitted with life jackets and helmets before boarding the overland safari truck to the river start point. https://www.youtube.com/watch?v=Gk6j7lF-4wE&start=10&end=50",
                "photo_file": "nile-explorers-camp-morning.webp",
            },
            {
                "name": "River Edge Launch: Safety Briefing & Capsize Drills (10:00 AM)",
                "category": "River Launch & Practical Instruction",
                "lat": 0.5020,
                "lng": 33.1320,
                "alt": 1130,
                "day": 1,
                "note": "On arrival at the river's edge, meet fellow rafters and Africa's most qualified river crew. Receive a detailed safety briefing followed by practical paddling instruction and recovery drills on the calm flat pool with our dedicated safety raft and kayakers. https://www.youtube.com/watch?v=Gk6j7lF-4wE&start=50&end=90",
                "photo_file": "nile-safety-briefing-launch.webp",
            },
            {
                "name": "Overtime Rapid: 4-Meter Stepped Waterfall Drop (Grade 5)",
                "category": "Grade 5 Steep Waterfall Drop",
                "lat": 0.5450,
                "lng": 33.0880,
                "alt": 1105,
                "day": 1,
                "note": "As the river meanders through beautiful equatorial scenery, we guide the rafts into the mighty challenges of some of the biggest and safest white water in the world. Guides stop before the drop to explain the route: a 4-meter stepped waterfall drop creating exploding hydraulic pillows and thrilling air time! https://www.youtube.com/watch?v=DbqRexFxv3k&start=10&end=45",
                "photo_file": "nile-overtime-drop-grade5.webp",
            },
            {
                "name": "Retrospect Rapid: High Roller Wave Train (Grade 4)",
                "category": "Grade 4 High-Volume Wave Train",
                "lat": 0.5510,
                "lng": 33.0830,
                "alt": 1098,
                "day": 1,
                "note": "Technical wave train through the granite gorge. Powerful rolling river waves crash over the bow as the crew leans in on guide commands. Calm stretches of warm water separate the rapids—perfect for getting your breath back, taking a swim, and enjoying the gorge scenery. https://www.youtube.com/watch?v=DbqRexFxv3k&start=45&end=80",
                "photo_file": "nile-retrospect-wave-grade4.webp",
            },
            {
                "name": "Bubugo Rapids: Island Channels & Swimming Stretches (Grade 3/4)",
                "category": "Grade 3/4 Island Channel Navigation",
                "lat": 0.5670,
                "lng": 33.0700,
                "alt": 1088,
                "day": 1,
                "note": "Navigating the split island channels of Bubugo. Rafters enjoy thrilling wave crests followed by a peaceful flat stretch where anyone can hop out of the raft to float through the warm Nile waters in their high-buoyancy lifejackets while watching river wildlife. https://www.youtube.com/watch?v=4Gfj8kHyjkk&start=15&end=45",
                "photo_file": "nile-bubugo-island-rapids.webp",
            },
            {
                "name": "Midway Flat Pool: Uganda Juicy Pineapple & Biscuit Feast (01:00 PM)",
                "category": "Mid-River Flat Pool & Snack Stop",
                "lat": 0.5590,
                "lng": 33.0760,
                "alt": 1082,
                "day": 1,
                "note": "Midway through the trip, on one of the flat tranquil pools, the rafts tie together. Guides serve cold drinking water, biscuits, and Uganda's famous sweet, juicy pineapples. Once everyone has eaten their fill and sated their thirst amidst the lush river bluffs, we push off for the afternoon's biggest white water action. https://www.youtube.com/watch?v=4Gfj8kHyjkk&start=45&end=75",
                "photo_file": "nile-midway-pineapple-feast.webp",
            },
            {
                "name": "Itanda Falls & The Bad Place: Africa's Largest Hydraulic Wave (Grade 5)",
                "category": "Grade 5+ Sacred Cataracts & Monster Wave Hole",
                "lat": 0.5750,
                "lng": 33.0645,
                "alt": 1060,
                "day": 1,
                "note": "Approaching the roar of Itanda Falls. Guides explain the route through: rafters who prefer can join the safety boat or walk around the granite ledge, while the adrenaline crew lines up for 'The Bad Place'—a massive pulsing 5-meter hydraulic hole that delivers weightless flips and adrenaline rushes under the watchful eyes of safety kayakers! https://www.youtube.com/watch?v=HTwd724Hs2g&start=15&end=60",
                "photo_file": "nile-the-bad-place-itanda.webp",
            },
            {
                "name": "Vengeance Rapid: Rapid-Fire Roller Coaster (Grade 4/5)",
                "category": "Grade 4/5 Rapid-Fire Wave Train",
                "lat": 0.6090,
                "lng": 33.0540,
                "alt": 1050,
                "day": 1,
                "note": "Continuous, rapid-fire standing waves surging between forested river islands. Crew executes powerful synchronized forward paddles to carve across deep green troughs and punch through the cresting rooster tails. https://www.youtube.com/watch?v=AUnqJ5z-jUw&start=10&end=45",
                "photo_file": "nile-vengeance-rapid-grade5.webp",
            },
            {
                "name": "River Take-out: Cold Beers, Sodas & Fresh Chicken Wraps (04:00 PM)",
                "category": "River Take-out & Fresh Chicken Wraps Reward",
                "lat": 0.6170,
                "lng": 33.0505,
                "alt": 1042,
                "day": 1,
                "note": "Cold beer (Nile Special lagers), assorted sodas, and freshly rolled chicken wraps are a welcome reward as we pull into the take-out eddy and pack up the rafts, paddles, and helmets onto the Nile River Explorers truck for the drive back to Jinja. https://www.youtube.com/watch?v=AUnqJ5z-jUw&start=45&end=80",
                "photo_file": "nile-takeout-wraps-beer.webp",
            },
            {
                "name": "Explorers River Camp: Sunset on the Nile & High-Res Media (05:30 PM)",
                "category": "Camp Bar Nile Sunset & Free Photos/Videos",
                "lat": 0.4841,
                "lng": 33.1636,
                "alt": 1150,
                "day": 1,
                "note": "Back at Explorers River Camp at Bujagali, there is no better way to finish the day than by enjoying the unequalled views of a golden sunset on the Nile from the camp bar deck. Rafters receive their FREE high-res photos and GoPro video footage, reliving every flip, drop, and wave with fellow adventurers. https://www.youtube.com/watch?v=Gk6j7lF-4wE&start=110&end=150",
                "photo_file": "nile-explorers-sunset-finish.webp",
            },
        ]

        # 5. Build high-density river water trail snapped strictly to the Nile channel
        river_snapped = snap_to_road_network(
            [(p[0], p[1]) for p in JINJA_NILE_CORRIDORS[0]],
            region="jinja_nile",
        )
        river_waypoints = []
        for i, pt in enumerate(river_snapped):
            t_sample = now - timedelta(hours=8 - (i * 0.1))
            elev = round(1140.0 - (i * 3.2), 1)
            river_waypoints.append({
                "lat": pt[1],
                "lng": pt[0],
                "latitude": pt[1],
                "longitude": pt[0],
                "altitude": elev + 240.0,
                "ts": t_sample.isoformat(),
                "recorded_at": t_sample.isoformat(),
                "accuracy_m": 3.0,
            })

        # 6. Build Sighting Records with real photos and media store entries
        sightings_data = []
        media_storage = get_media_storage(get_settings())
        img_landing_dir = Path("app/static/client-portal/landing")

        for idx, stop in enumerate(stops_def):
            sid = str(uuid.uuid4())
            img_path = img_landing_dir / stop["photo_file"]
            if not img_path.exists():
                img_path = img_landing_dir / "nile-rafting.webp"
            img_bytes = img_path.read_bytes()

            # Store real photo bytes in media storage
            await media_storage.put(jinja_case_id, f"sighting-{sid}", img_bytes, "image/webp")

            s_rec = SightingRecord(
                id=sid,
                captured_at=(now - timedelta(hours=8 - idx * 0.8)).isoformat(),
                note=stop["note"],
                lat=stop["lat"],
                lng=stop["lng"],
                accuracy_m=3.0,
                photo=SightingPhoto(
                    artifact_id=f"sighting-{sid}",
                    content_type="image/webp",
                    size_bytes=len(img_bytes),
                ),
                species_slugs=[f"{idx + 1:02d} · {stop['name']}"],
                provenance=f"Raft Africa · {stop['name']} · {stop['lat']:.4f}°N, {stop['lng']:.4f}°E ({stop['alt']}m)",
                location_source="client_gps",
                location_precision="exact",
                location_consent=True,
                media_consent=True,
                moderation_status="approved",
            )
            sightings_data.append(s_rec)

        # 7. Create SafariCase with Raft Africa (NRE) Itinerary Details & Includes
        itinerary_summary = (
            "Nile River Explorers Grade 5 Full-Day White Water Rafting on the Victoria Nile. "
            "Includes: Africa's most qualified river crew, safety briefing, breakfast overlooking the Nile, "
            "Overtime (Grade 5), Retrospect (Grade 4), Bubugo (Grade 3/4), mid-river juicy pineapple feast, "
            "Itanda Falls & The Bad Place (Grade 5), Vengeance (Grade 4/5), cold Nile Special beers, "
            "sodas & fresh chicken wraps at the take-out, FREE night accommodation at Explorers River Camp, "
            "and FREE high-res photos & video package."
        )

        jinja_case = SafariCase(
            id=jinja_case_id,
            user_id=f"user_{jinja_case_id}",
            company_id=company_id,
            current_step=SafariJourneyStep.IN_TRIP,
            travel_date=now.strftime("%Y-%m-%d"),
            client=ClientProfile(
                name="Dr. Julian & Sarah Vance",
                email="vance.expeditions@adventures.example.com",
                phone="+256 772 100 200",
                country="Uganda",
            ),
            preferences=TripPreferences(
                duration_days=2,
                party_size=4,
                budget_usd=145,
                tier="signature",
                interests=["Nile River Explorers", "Grade 5 Rafting", "Overtime Drop", "The Bad Place", "Itanda Falls", "Explorers Camp"],
            ),
            proposals=[
                ProposalRecord(
                    version=1,
                    package_id="jinja-nile-explorers-grade-5-rafting",
                    price_usd=580.0,
                    html_artifact_id=f"proposal_{jinja_case_id}_v1",
                    token=jinja_token,
                )
            ],
            booking=BookingSnapshot(
                proposal_version=1,
                package_id="jinja-nile-explorers-grade-5-rafting",
                package_name="🌊 Nile River Explorers: Grade 5 Full-Day White Water Rafting (Jinja, Uganda)",
                price_usd=580.0,
                duration_days=2,
                itinerary=[],
                lodges=lodges,
            ),
            sightings=sightings_data,
            location_trail=river_waypoints,
            location_sharing_enabled=True,
        )

        await repo.create(jinja_case)
        print(f"  ✓ Created SafariCase {jinja_case_id} with {len(sightings_data)} Raft Africa beats and {len(river_waypoints)} water trail points.")

        # 8. Record Location Samples in SQLite
        for i, pt in enumerate(river_waypoints):
            sample_id = f"gps-jinja-{i:03d}-{uuid.uuid4().hex[:6]}"
            ts_str = pt["recorded_at"].replace("T", " ")[:19]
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
                    "case_id": jinja_case_id,
                    "sample_id": f"samp-jinja-{i:03d}",
                    "lat": pt["latitude"],
                    "lng": pt["longitude"],
                    "captured_at": ts_str,
                    "received_at": ts_str,
                    "expires_at": "2030-01-01 00:00:00",
                    "created_at": ts_str,
                },
            )
        await session.commit()
        print(f"  ✓ Inserted {len(river_waypoints)} GPS location samples into SQLite.")

        # Record case events for trail and location sharing
        base_time = now - timedelta(hours=8)
        ev_toggle = CaseEvent(
            case_id=jinja_case_id,
            kind="location_sharing_toggled",
            actor="client",
            payload={"enabled": True},
            ts=base_time - timedelta(seconds=10),
        )
        await repo.append_event(jinja_case_id, ev_toggle)
        jinja_events = [ev_toggle]

        for i, pt in enumerate(river_waypoints):
            t_evt = base_time + timedelta(minutes=i * 5)
            ev_pt = CaseEvent(
                case_id=jinja_case_id,
                kind="location_update",
                actor="client",
                payload={"lat": pt["latitude"], "lng": pt["longitude"], "altitude": pt["altitude"]},
                ts=t_evt,
            )
            await repo.append_event(jinja_case_id, ev_pt)
            jinja_events.append(ev_pt)
        print(f"  ✓ Recorded {len(river_waypoints)} GPS telemetry events for case.")

        # 9. Create 3D Scene Draft & Shots with Drone Dwell Holds along the river
        authored_shots = [
            SceneShotSpec(
                ordinal=1,
                kind="overview",
                title="Explorers River Camp at Bujagali",
                caption="Breakfast overlooking the Nile, gear fitting, and guide briefing at Nile River Explorers basecamp.",
                duration_ms=5000,
                camera_intent={"height": 1380.0, "heading": 350.0, "pitch": -26.0, "altitude_basis": "authored"},
                layer_intent={"recorded-route": True, "sightings": True},
            ),
            SceneShotSpec(
                ordinal=2,
                kind="journey_segment",
                title="Overtime (Grade 5 Stepped Drop)",
                caption="The famous 4-meter stepped drop creating massive exploding white-water pillows.",
                duration_ms=5500,
                camera_intent={"height": 1320.0, "heading": 340.0, "pitch": -28.0, "altitude_basis": "authored"},
                layer_intent={"recorded-route": True, "sightings": True},
            ),
            SceneShotSpec(
                ordinal=3,
                kind="day_stop",
                title="Midway Pool: Uganda Pineapple Feast",
                caption="Rafts rafted together on the calm pool with freshly sliced juicy Ugandan pineapples and biscuits.",
                duration_ms=5000,
                camera_intent={"height": 1300.0, "heading": 25.0, "pitch": -25.0, "altitude_basis": "authored"},
                layer_intent={"recorded-route": True, "sightings": True},
            ),
            SceneShotSpec(
                ordinal=4,
                kind="sighting",
                title="Itanda Falls & The Bad Place (Grade 5)",
                caption="Approaching Africa's biggest hydraulic hole with weightless flips under safety kayaker escort.",
                duration_ms=6000,
                camera_intent={"height": 1280.0, "heading": 345.0, "pitch": -30.0, "altitude_basis": "authored"},
                layer_intent={"recorded-route": True, "sightings": True},
            ),
            SceneShotSpec(
                ordinal=5,
                kind="sighting",
                title="Vengeance & River Take-out",
                caption="Rapid-fire wave trains followed by ice-cold Nile Special beers and fresh chicken wraps at take-out.",
                duration_ms=6500,
                camera_intent={"height": 1260.0, "heading": 330.0, "pitch": -32.0, "altitude_basis": "authored"},
                layer_intent={"recorded-route": True, "sightings": True},
            ),
            SceneShotSpec(
                ordinal=6,
                kind="reflection",
                title="Explorers River Camp Sunset Over the Nile",
                caption="Unequalled sunset views over the Nile from the camp deck, reliving the day's high-res media.",
                duration_ms=5500,
                camera_intent={"height": 1240.0, "heading": 355.0, "pitch": -24.0, "altitude_basis": "authored"},
                layer_intent={"recorded-route": True, "sightings": True},
            ),
        ]

        try:
            scene_draft = await map_repo.create_scene_draft(
                case_id=jinja_case_id,
                tenant_id=company_id,
                body=SceneDraftCreate(
                    scene_key="jinja-nile-explorers-rafting-flyover",
                    title="Nile River Explorers: Grade 5 Rafting 3D Flyover",
                    source_revision="rev-1",
                    audience="community",
                    config={"default_terrain": "ellipsoid", "default_preset": "natural"},
                    shots=authored_shots,
                ),
                actor="system_seed",
            )
            await map_repo.scene_action(scene_draft.id, action="review", expected_revision=1, actor="system_seed")
            await map_repo.scene_action(scene_draft.id, action="publish", expected_revision=2, actor="system_seed")
            print(f"  ✓ Published 6 Raft Africa authored replay shots for case {jinja_case_id}.")
        except Exception as exc:
            print(f"  Note on authored scene creation: {exc}")

        # 10. Authorize and publish JourneyReplay
        try:
            director = SceneDirectorService(session)
            replay, published_shots = await director.authorize(jinja_case, jinja_events)
            await director.publish(replay.id)
            print(f"  ✓ Published 3D JourneyReplay {replay.id} with {len(published_shots)} timeline shots.")
        except Exception as exc:
            print(f"  Note on JourneyReplay: {exc}")

        await session.execute(text("PRAGMA foreign_keys = ON;"))
        await session.commit()

    print("\n" + "=" * 80)
    print("🎉 RAFTAFRICA (NILE RIVER EXPLORERS) EXPEDITION REBUILT & READY!")
    print(f"URL: http://localhost:8000/client/?case_id={jinja_case_id}&t={jinja_token}")
    print("=" * 80 + "\n")

async def main():
    await seed_jinja_nile_rafting_case()

if __name__ == "__main__":
    asyncio.run(main())
