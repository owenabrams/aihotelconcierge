"""Unit tests for the Tourist Memory Evidence Spine & EXIF framing helpers."""

from __future__ import annotations

from datetime import date, datetime, timezone
from io import BytesIO

from PIL import Image

from app.exif import ImageFraming, extract_image_framing
from app.journey_story import build_journey_story
from app.memory_spine import compute_evidence_tier, project_point_to_corridor_chainage
from app.state_schema import (
    BookingLodgeSnapshot,
    BookingSnapshot,
    CaseEvent,
    ClientProfile,
    ItineraryDaySnapshot,
    SafariCase,
    SightingPhoto,
    SightingRecord,
    TripPreferences,
)


def _jpeg_bytes(width: int, height: int, *, orientation: int | None = None) -> bytes:
    img = Image.new("RGB", (width, height), color=(140, 110, 70))
    buf = BytesIO()
    if orientation is not None:
        exif = img.getexif()
        exif[274] = orientation
        img.save(buf, format="JPEG", exif=exif.tobytes())
    else:
        img.save(buf, format="JPEG")
    return buf.getvalue()


def test_extract_image_framing_classifies_orientations_and_handles_corrupt_bytes() -> None:
    land = extract_image_framing(_jpeg_bytes(1600, 900))
    assert land.width == 1600
    assert land.height == 900
    assert land.framing_hint == "landscape"

    port = extract_image_framing(_jpeg_bytes(900, 1600))
    assert port.framing_hint == "portrait"

    sq = extract_image_framing(_jpeg_bytes(1000, 1000))
    assert sq.framing_hint == "square"

    # Sensor is wide (1600x900) but camera EXIF Orientation=6 rotates 90 deg -> portrait display.
    rotated_port = extract_image_framing(_jpeg_bytes(1600, 900, orientation=6))
    assert rotated_port.orientation == 6
    assert rotated_port.width == 900
    assert rotated_port.height == 1600
    assert rotated_port.framing_hint == "portrait"

    assert extract_image_framing(b"not-an-image") == ImageFraming()


def test_compute_evidence_tier_covers_all_six_provenance_tiers() -> None:
    t1, l1 = compute_evidence_tier(
        location_source="client_gps",
        location_discrepancy=False,
        accuracy_m=8.4,
        exif_lat=-1.0,
        exif_lng=29.6,
        has_photo=True,
    )
    assert t1 == "verified_exif_gps"
    assert l1 == "Verified GPS & EXIF (±8m)"

    t2, l2 = compute_evidence_tier(
        location_source="client_gps",
        location_discrepancy=False,
        accuracy_m=15.0,
    )
    assert t2 == "device_gps"
    assert l2 == "Device GPS (±15m)"

    t3, _ = compute_evidence_tier(
        location_source="exif",
        location_discrepancy=False,
        exif_lat=-1.0,
        exif_lng=29.6,
    )
    assert t3 == "exif_only"

    t4, l4 = compute_evidence_tier(
        location_source="client_gps",
        location_discrepancy=True,
    )
    assert t4 == "discrepancy_review"
    assert "Review Needed" in l4

    t5, _ = compute_evidence_tier(
        location_source="none",
        location_discrepancy=False,
        has_day_or_route_anchor=True,
    )
    assert t5 == "route_inferred"

    t6, _ = compute_evidence_tier(
        location_source="none",
        location_discrepancy=False,
        has_day_or_route_anchor=False,
    )
    assert t6 == "unverified_note"


def test_project_point_to_corridor_chainage_and_rejects_far_outliers() -> None:
    corridor = [
        (30.0, 0.0),
        (30.1, 0.0),
        (30.1, 0.1),
    ]
    c_start, p_start, _ = project_point_to_corridor_chainage(0.001, 30.01, corridor)
    c_mid, p_mid, _ = project_point_to_corridor_chainage(0.002, 30.08, corridor)
    c_end, p_end, _ = project_point_to_corridor_chainage(0.09, 30.099, corridor)

    assert c_start is not None and c_mid is not None and c_end is not None
    assert 0.0 <= c_start < c_mid < c_end
    assert 0.0 <= p_start < p_mid < p_end <= 100.0

    # Far off-continent point (> 25 km) returns None instead of distorting sorting.
    assert project_point_to_corridor_chainage(12.0, 45.0, corridor) == (None, None, None)


def test_build_journey_story_chainage_sorting_framing_and_showcase_consent() -> None:
    same_ts = datetime(2026, 9, 2, 12, 0, tzinfo=timezone.utc)
    corridor_events = [
        CaseEvent(actor="client", kind="location_sharing_toggled", payload={"enabled": True}, ts=same_ts),
        CaseEvent(actor="client", kind="location_update", payload={"lat": 0.0, "lng": 30.0}, ts=same_ts),
        CaseEvent(actor="client", kind="location_update", payload={"lat": 0.0, "lng": 30.15}, ts=same_ts),
    ]
    lodge = BookingLodgeSnapshot(id="l1", name="Rwenzori Base", park="Rwenzori", nights=2, lat=0.0, lng=30.0)
    case = SafariCase(
        id="case-spine",
        user_id="user-spine",
        client=ClientProfile(name="Elena", email="elena@example.com"),
        preferences=TripPreferences(travel_date=date(2026, 9, 1)),
        booking=BookingSnapshot(
            proposal_version=1,
            package_id="rwenzori-2d",
            price_usd=2200,
            duration_days=2,
            itinerary=[
                ItineraryDaySnapshot(day_number=1, headline="Day 1", location="Portal", lodge=lodge),
            ],
        ),
        sightings=[
            # Same timestamp, FURTHER along corridor (30.12)
            SightingRecord(
                id="sight-far",
                captured_at=same_ts,
                lat=0.001,
                lng=30.12,
                accuracy_m=9.0,
                location_source="client_gps",
                location_consent=True,
                location_precision="exact",
                media_consent=True,
                moderation_status="approved",
                showcase_consent=True,
                showcase_attribution="Elena K.",
                photo=SightingPhoto(
                    artifact_id="art-far",
                    content_type="image/jpeg",
                    size_bytes=1234,
                    width=900,
                    height=1600,
                    aspect_ratio=0.5625,
                    framing_hint="portrait",
                ),
            ),
            # Same timestamp, EARLIER along corridor (30.02)
            SightingRecord(
                id="sight-near",
                captured_at=same_ts,
                lat=0.001,
                lng=30.02,
                accuracy_m=11.0,
                location_source="client_gps",
                location_consent=True,
                location_precision="exact",
                moment_kind="person_met",
                person_name="Ranger Musa",
                media_consent=True,
                moderation_status="approved",
                # Privacy invariant must strip showcase_consent on person_met!
                showcase_consent=True,
                showcase_attribution="Elena K.",
            ),
        ],
    )

    story = build_journey_story(case, corridor_events)
    sighting_items = [item for item in story.items if item.kind == "sighting"]
    assert [item.id for item in sighting_items] == ["sighting:sight-near", "sighting:sight-far"]

    near_item, far_item = sighting_items
    assert near_item.route_chainage_m is not None and far_item.route_chainage_m is not None
    assert near_item.route_chainage_m < far_item.route_chainage_m
    assert near_item.showcase_consent is False
    assert near_item.showcase_attribution is None

    assert far_item.evidence_tier == "device_gps"
    assert far_item.evidence_summary == "Device GPS (±9m)"
    assert far_item.showcase_consent is True
    assert far_item.showcase_attribution == "Elena K."
    assert far_item.media[0].framing_hint == "portrait"
    assert far_item.media[0].width == 900
    assert far_item.media[0].height == 1600
