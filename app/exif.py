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
"""EXIF extraction + GPS reconciliation for sighting photos (Phase B, §3).

Pure, unit-testable helpers used by the sighting-sync upload path
(`app/fast_api_app.py`). Three design decisions from the Phase B plan hold here:

* **EXIF is the fallback, never the primary source.** iOS/Safari camera capture
  frequently strips GPS EXIF, so the client-reported GPS fix wins when present;
  EXIF GPS is the reconciliation signal + fallback. ``reconcile_location``
  records a ``location_source`` and a ``location_discrepancy`` flag — nothing is
  silently auto-corrected (ops surfaces the flag).
* **EXIF extraction never raises.** Corrupt, absent, or hostile bytes yield
  ``ExifData()`` (all-``None``); the upload path also independently rejects
  non-decodable bytes via ``is_decodable_image`` (415) so EXIF parsing only ever
  sees real images.
* **EXIF datetimes carry no timezone.** ``taken_at`` is tz-naive trip-local;
  ``reconcile_location`` compares it to ``captured_at`` *naively* (wall-clock to
  wall-clock, dropping any tzinfo on ``captured_at``) — documented limitation.
"""

from __future__ import annotations

import math
from datetime import datetime
from io import BytesIO
from typing import Literal

from PIL import ExifTags, Image
from pydantic import BaseModel

# Reconciliation thresholds (Phase B §3).
_LOCATION_DISCREPANCY_KM = 1.0
_TIME_DISCREPANCY_MINUTES = 15.0

# EXIF ``DateTimeOriginal`` is "YYYY:MM:DD HH:MM:SS".
_EXIF_DATETIME_FORMAT = "%Y:%m:%d %H:%M:%S"


class ExifData(BaseModel):
    """A normalised slice of a photo's EXIF: capture time + GPS fix.

    All fields are ``None`` when EXIF is absent, partial, or unparseable.
    """

    taken_at: datetime | None = None  # DateTimeOriginal (tz-naive, trip-local)
    lat: float | None = None
    lng: float | None = None


class ImageFraming(BaseModel):
    """Display-oriented dimensions and framing classification for an image."""

    width: int | None = None
    height: int | None = None
    orientation: int | None = None
    aspect_ratio: float | None = None
    framing_hint: Literal["portrait", "landscape", "square"] | None = None


def _parse_datetime(raw: object) -> datetime | None:
    """Parse an EXIF ``DateTimeOriginal`` string into a tz-naive datetime."""
    if not isinstance(raw, str):
        return None
    try:
        return datetime.strptime(raw.strip(), _EXIF_DATETIME_FORMAT)
    except ValueError:
        return None


def _dms_to_decimal(value: object, ref: object) -> float | None:
    """Convert an EXIF GPS DMS rational triple to signed decimal degrees.

    ``value`` is a 3-element sequence of rationals (degrees, minutes, seconds);
    ``ref`` is the hemisphere (``"N"``/``"S"``/``"E"``/``"W"``). Returns ``None``
    for missing/malformed input. Hemisphere refs apply the sign.
    """
    if value is None:
        return None
    try:
        degrees, minutes, seconds = value
        decimal = float(degrees) + float(minutes) / 60.0 + float(seconds) / 3600.0
    except (TypeError, ValueError):
        return None
    if isinstance(ref, str) and ref.strip().upper() in ("S", "W"):
        decimal = -decimal
    return decimal


def extract_exif(data: bytes) -> ExifData:
    """Extract ``DateTimeOriginal`` + GPS lat/lng from image bytes.

    Uses ``PIL.Image.open(BytesIO(data)).getexif()`` plus the GPS IFD. Corrupt,
    absent, or hostile files return ``ExifData()`` (all-``None``) — this function
    **never raises**. Partial EXIF is preserved (e.g. a timestamp with no GPS).
    """
    try:
        img = Image.open(BytesIO(data))
        exif = img.getexif()
    except Exception:
        return ExifData()

    taken_at: datetime | None = None
    lat: float | None = None
    lng: float | None = None

    try:
        taken_at = _parse_datetime(exif.get(ExifTags.Base.DateTimeOriginal))
    except Exception:
        taken_at = None

    try:
        gps = exif.get_ifd(ExifTags.IFD.GPSInfo)
        lat = _dms_to_decimal(
            gps.get(ExifTags.GPS.GPSLatitude),
            gps.get(ExifTags.GPS.GPSLatitudeRef),
        )
        lng = _dms_to_decimal(
            gps.get(ExifTags.GPS.GPSLongitude),
            gps.get(ExifTags.GPS.GPSLongitudeRef),
        )
    except Exception:
        lat = lng = None

    return ExifData(taken_at=taken_at, lat=lat, lng=lng)


def is_decodable_image(data: bytes) -> bool:
    """Return ``True`` iff Pillow can fully decode ``data`` as an image.

    The upload path uses this to reject content-type spoofing with HTTP 415
    before storing or extracting EXIF. Never raises.
    """
    try:
        with Image.open(BytesIO(data)) as img:
            img.load()
        return True
    except Exception:
        return False


# Pillow ``img.format`` -> canonical media type. The sighting-sync path stores
# the *detected* type (not the client-declared ``Content-Type``) so a spoofed
# header cannot mislabel stored bytes; unknown formats fall through to ``None``
# and the caller decides a default.
_FORMAT_TO_MEDIA_TYPE: dict[str, str] = {
    "JPEG": "image/jpeg",
    "PNG": "image/png",
    "WEBP": "image/webp",
}


def image_media_type(data: bytes) -> str | None:
    """Return the canonical image media type Pillow detects for ``data``.

    Maps Pillow's ``img.format`` (e.g. ``"JPEG"``) to a media type, or returns
    ``None`` when the bytes are not a decodable image or are an unsupported
    format. Never raises — the upload path pairs this with
    ``is_decodable_image`` (which fully decodes) to both validate and label.
    """
    try:
        with Image.open(BytesIO(data)) as img:
            return _FORMAT_TO_MEDIA_TYPE.get((img.format or "").upper())
    except Exception:
        return None


def is_valid_video(data: bytes) -> bool:
    """Return ``True`` iff ``data`` has a valid video container signature.

    Recognises MP4 / QuickTime (ISO Base Media File Format box signatures
    ftyp, moov, mdat, wide, skip, free) and WebM/Matroska EBML signatures.
    Never raises.
    """
    if len(data) < 8:
        return False
    # WebM / Matroska EBML header: 0x1A 0x45 0xDF 0xA3
    if data.startswith(b"\x1a\x45\xdf\xa3"):
        return True
    # ISO Base Media File Format: 4-byte box size followed by 4-byte box name
    box = data[4:8]
    if box in (b"ftyp", b"moov", b"mdat", b"wide", b"skip", b"free"):
        return True
    return False


def video_media_type(data: bytes, declared_type: str | None = None) -> str | None:
    """Return canonical video media type for ``data`` (or fallback from declared_type).

    Returns 'video/webm', 'video/quicktime', or 'video/mp4'. Never raises.
    """
    if len(data) < 8:
        return None
    if data.startswith(b"\x1a\x45\xdf\xa3"):
        return "video/webm"
    box = data[4:8]
    if box in (b"ftyp", b"moov", b"mdat", b"wide", b"skip", b"free"):
        if declared_type and "quicktime" in declared_type.lower():
            return "video/quicktime"
        if len(data) >= 12 and data[8:12] == b"qt  ":
            return "video/quicktime"
        return "video/mp4"
    if declared_type and declared_type.lower() in ("video/mp4", "video/webm", "video/quicktime"):
        return declared_type.lower()
    return None



def _haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Great-circle distance between two lat/lng points in kilometres."""
    radius_km = 6371.0
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lng2 - lng1)
    a = (
        math.sin(d_phi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2.0) ** 2
    )
    return 2.0 * radius_km * math.asin(math.sqrt(a))


def _naive_abs_delta_minutes(a: datetime, b: datetime) -> float:
    """Absolute difference in minutes, compared wall-clock-naively.

    EXIF ``taken_at`` is tz-naive; ``captured_at`` may be tz-aware (UTC from the
    PWA). We drop any tzinfo and compare wall-clock values directly — the EXIF
    timestamp is trip-local and not timezone-corrected (documented limitation).
    """
    a_naive = a.replace(tzinfo=None) if a.tzinfo is not None else a
    b_naive = b.replace(tzinfo=None) if b.tzinfo is not None else b
    return abs((a_naive - b_naive).total_seconds()) / 60.0


def reconcile_location(
    client_lat: float | None,
    client_lng: float | None,
    client_captured_at: datetime,
    exif: ExifData,
) -> tuple[Literal["client_gps", "exif", "none"], bool]:
    """Pick a location source and flag a discrepancy for a sighting.

    Returns ``(location_source, location_discrepancy)``:

    * ``location_source`` — client GPS wins when present (``"client_gps"``);
      otherwise valid EXIF GPS is used (``"exif"``); else ``"none"``. A
      "fix" requires *both* lat and lng to be present on that source. EXIF
      remains persisted with the photo as an auditable source and discrepancy
      evidence; it is used only when the client did not supply a complete fix.
    * ``location_discrepancy`` — ``True`` when **both** fixes exist and are more
      than 1 km apart (haversine), **or** when ``exif.taken_at`` exists and
      differs from ``client_captured_at`` by more than 15 minutes (naive
      wall-clock comparison — see ``_naive_abs_delta_minutes``).

    The discrepancy is recorded for ops; nothing is auto-corrected.
    """
    client_fix = client_lat is not None and client_lng is not None
    exif_fix = exif.lat is not None and exif.lng is not None

    if client_fix:
        source: Literal["client_gps", "exif", "none"] = "client_gps"
    elif exif_fix:
        source = "exif"
    else:
        source = "none"

    discrepancy = False
    # Inline the None-checks so the values narrow for the haversine call.
    if (
        client_lat is not None
        and client_lng is not None
        and exif.lat is not None
        and exif.lng is not None
        and _haversine_km(client_lat, client_lng, exif.lat, exif.lng)
        > _LOCATION_DISCREPANCY_KM
    ):
        discrepancy = True
    if exif.taken_at is not None and (
        _naive_abs_delta_minutes(exif.taken_at, client_captured_at) > _TIME_DISCREPANCY_MINUTES
    ):
        discrepancy = True

    return source, discrepancy


_EXIF_ORIENTATION_SWAP_VALUES = frozenset({5, 6, 7, 8})
_EXIF_ORIENTATION_TAG_ID = 274


def extract_image_framing(data: bytes) -> ImageFraming:
    """Return display dimensions, EXIF orientation, aspect ratio, and framing hint.

    Swaps width/height when EXIF Orientation indicates 90/270 degree rotation
    (tags 5, 6, 7, 8) so portrait mobile captures are classified accurately.
    Never raises on corrupt or non-image inputs.
    """
    try:
        with Image.open(BytesIO(data)) as img:
            width, height = img.size
            orientation_raw: object = None
            try:
                exif = img.getexif()
                orientation_raw = exif.get(_EXIF_ORIENTATION_TAG_ID)
            except Exception:
                orientation_raw = None
    except Exception:
        return ImageFraming()

    orientation: int | None = None
    if isinstance(orientation_raw, int) and 1 <= orientation_raw <= 8:
        orientation = orientation_raw
        if orientation in _EXIF_ORIENTATION_SWAP_VALUES:
            width, height = height, width

    if width <= 0 or height <= 0:
        return ImageFraming(orientation=orientation)

    aspect_ratio = round(width / height, 4)
    if aspect_ratio < 0.88:
        framing_hint: Literal["portrait", "landscape", "square"] = "portrait"
    elif aspect_ratio > 1.15:
        framing_hint = "landscape"
    else:
        framing_hint = "square"

    return ImageFraming(
        width=width,
        height=height,
        orientation=orientation,
        aspect_ratio=aspect_ratio,
        framing_hint=framing_hint,
    )
