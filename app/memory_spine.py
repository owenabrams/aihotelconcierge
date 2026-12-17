"""Tourist Memory Evidence Spine helpers.

Computes deterministic evidence-confidence tiers from client GPS, camera EXIF,
and timing checks, plus orthogonal route-corridor chainage projection so
memories taken along a safari traverse sort and display cleanly even when
timestamps tie.
"""

from __future__ import annotations

import math
from datetime import datetime
from typing import Literal, Sequence

EvidenceTier = Literal[
    "verified_exif_gps",
    "device_gps",
    "exif_only",
    "discrepancy_review",
    "route_inferred",
    "unverified_note",
]

_MAX_CORRIDOR_SNAP_DISTANCE_M = 25_000.0
_METERS_PER_DEG_LAT = 111_320.0


def compute_evidence_tier(
    *,
    location_source: Literal["client_gps", "exif", "none"],
    location_discrepancy: bool,
    accuracy_m: float | None = None,
    exif_taken_at: datetime | None = None,
    exif_lat: float | None = None,
    exif_lng: float | None = None,
    captured_at: datetime | None = None,
    has_photo: bool = False,
    has_video: bool = False,
    has_day_or_route_anchor: bool = False,
) -> tuple[EvidenceTier, str]:
    """Classify the provenance strength of one sighting or story stop."""
    del captured_at, has_photo, has_video  # reserved for future audit weighting

    if location_discrepancy:
        return ("discrepancy_review", "Location/Time Review Needed")

    acc_suffix = (
        f" (±{int(round(accuracy_m))}m)"
        if accuracy_m is not None and math.isfinite(accuracy_m) and accuracy_m > 0
        else ""
    )

    if location_source == "client_gps" and exif_lat is not None and exif_lng is not None:
        return ("verified_exif_gps", f"Verified GPS & EXIF{acc_suffix}")

    if location_source == "exif" and exif_taken_at is not None:
        return ("verified_exif_gps", "Verified Photo EXIF GPS")

    if location_source == "client_gps":
        return (
            "device_gps",
            f"Device GPS{acc_suffix}" if acc_suffix else "Device GPS Fix",
        )

    if location_source == "exif":
        return ("exif_only", "Photo EXIF GPS")

    if has_day_or_route_anchor:
        return ("route_inferred", "Time-Anchored Route Note")

    return ("unverified_note", "Field Note (No GPS)")


def _haversine_meters(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    radius_m = 6_371_000.0
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lng2 - lng1)
    a = (
        math.sin(d_phi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2.0) ** 2
    )
    return 2.0 * radius_m * math.asin(min(1.0, math.sqrt(max(0.0, a))))


def project_point_to_corridor_chainage(
    lat: float,
    lng: float,
    corridor_lng_lat: Sequence[tuple[float, float] | Sequence[float]],
) -> tuple[float | None, float | None, float | None]:
    """Project `(lat, lng)` onto an ordered `[lng, lat]` polyline corridor.

    Returns ``(chainage_m, progress_pct, cross_track_m)`` or ``(None, None, None)``
    when the corridor is empty/degenerate or the nearest point lies further than
    25 km from the corridor.
    """
    if (
        len(corridor_lng_lat) < 2
        or not math.isfinite(lat)
        or not math.isfinite(lng)
    ):
        return (None, None, None)

    cumulative_m = 0.0
    best_dist_m = float("inf")
    best_chainage_m = 0.0

    for idx in range(len(corridor_lng_lat) - 1):
        p0 = corridor_lng_lat[idx]
        p1 = corridor_lng_lat[idx + 1]
        if len(p0) < 2 or len(p1) < 2:
            continue
        lng0, lat0 = float(p0[0]), float(p0[1])
        lng1, lat1 = float(p1[0]), float(p1[1])
        if not (
            math.isfinite(lat0)
            and math.isfinite(lng0)
            and math.isfinite(lat1)
            and math.isfinite(lng1)
        ):
            continue

        seg_len_m = _haversine_meters(lat0, lng0, lat1, lng1)
        mid_lat_rad = math.radians((lat0 + lat1) * 0.5)
        cos_lat = max(0.05, abs(math.cos(mid_lat_rad)))

        # Local tangent-plane projection in meters relative to segment start.
        ax, ay = 0.0, 0.0
        bx = (lng1 - lng0) * _METERS_PER_DEG_LAT * cos_lat
        by = (lat1 - lat0) * _METERS_PER_DEG_LAT
        px = (lng - lng0) * _METERS_PER_DEG_LAT * cos_lat
        py = (lat - lat0) * _METERS_PER_DEG_LAT

        ab2 = (bx - ax) ** 2 + (by - ay) ** 2
        if ab2 <= 1e-9:
            t = 0.0
            proj_x, proj_y = ax, ay
        else:
            t = ((px - ax) * (bx - ax) + (py - ay) * (by - ay)) / ab2
            t = max(0.0, min(1.0, t))
            proj_x = ax + t * (bx - ax)
            proj_y = ay + t * (by - ay)

        cross_m = math.hypot(px - proj_x, py - proj_y)
        chainage_candidate = cumulative_m + t * seg_len_m
        if cross_m < best_dist_m:
            best_dist_m = cross_m
            best_chainage_m = chainage_candidate

        cumulative_m += seg_len_m

    if cumulative_m <= 0.0 or not math.isfinite(best_dist_m):
        return (None, None, None)

    if best_dist_m > _MAX_CORRIDOR_SNAP_DISTANCE_M:
        return (None, None, None)

    progress_pct = round(min(100.0, max(0.0, (best_chainage_m / cumulative_m) * 100.0)), 2)
    return (round(best_chainage_m, 1), progress_pct, round(best_dist_m, 1))


__all__ = [
    "EvidenceTier",
    "compute_evidence_tier",
    "project_point_to_corridor_chainage",
]
