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
"""Unit tests for `app/exif.py` — EXIF extraction + GPS reconciliation.

Test JPEGs are built programmatically with Pillow (no binary fixtures in the
repo): GPS coordinates are written as DMS rationals under the GPS IFD with
hemisphere refs, and `DateTimeOriginal` is written as an EXIF string.
"""

from __future__ import annotations

from datetime import datetime, timezone
from io import BytesIO

import pytest
from PIL import ExifTags, Image, TiffImagePlugin

from app.exif import (
    ExifData,
    extract_exif,
    is_decodable_image,
    is_valid_video,
    reconcile_location,
    video_media_type,
)

# --- Fixture-image helpers ---------------------------------------------------

_RGB = (123, 200, 50)


def _dms(deg: float, minute: float, sec: float) -> list[TiffImagePlugin.IFDRational]:
    """Build a DMS rational triple (degrees, minutes, seconds) for a GPS coord."""
    return [TiffImagePlugin.IFDRational(deg), TiffImagePlugin.IFDRational(minute),
            TiffImagePlugin.IFDRational(sec)]


def _gps_jpeg(
    lat_ref: str,
    lat_dms: list[TiffImagePlugin.IFDRational],
    lng_ref: str,
    lng_dms: list[TiffImagePlugin.IFDRational],
    taken_at: str | None = "2025:07:15 14:30:00",
) -> bytes:
    """Render a JPEG carrying GPS lat/lng (DMS + hemisphere refs) + DateTimeOriginal."""
    img = Image.new("RGB", (8, 8), color=_RGB)
    exif = img.getexif()
    if taken_at is not None:
        exif[ExifTags.Base.DateTimeOriginal] = taken_at
    exif[ExifTags.IFD.GPSInfo] = {
        ExifTags.GPS.GPSLatitudeRef: lat_ref,
        ExifTags.GPS.GPSLatitude: lat_dms,
        ExifTags.GPS.GPSLongitudeRef: lng_ref,
        ExifTags.GPS.GPSLongitude: lng_dms,
    }
    buf = BytesIO()
    img.save(buf, format="JPEG", exif=exif.tobytes())
    return buf.getvalue()


def _dateonly_jpeg(taken_at: str = "2025:07:15 14:30:00") -> bytes:
    """Render a JPEG with only DateTimeOriginal (no GPS) — partial EXIF."""
    img = Image.new("RGB", (8, 8), color=_RGB)
    exif = img.getexif()
    exif[ExifTags.Base.DateTimeOriginal] = taken_at
    buf = BytesIO()
    img.save(buf, format="JPEG", exif=exif.tobytes())
    return buf.getvalue()


def _png_bytes() -> bytes:
    """Render a PNG with no EXIF at all."""
    buf = BytesIO()
    Image.new("RGB", (8, 8), color=_RGB).save(buf, format="PNG")
    return buf.getvalue()


# --- extract_exif ------------------------------------------------------------

def test_extract_exif_jpeg_with_gps_and_date() -> None:
    data = _gps_jpeg("N", _dms(0, 24, 18), "E", _dms(32, 35, 12))
    exif = extract_exif(data)

    assert exif.taken_at == datetime(2025, 7, 15, 14, 30, 0)
    assert exif.taken_at.tzinfo is None  # tz-naive, trip-local
    assert exif.lat == pytest.approx(0.405, abs=1e-6)
    assert exif.lng == pytest.approx(32.586667, abs=1e-6)


def test_extract_exif_png_no_exif_yields_all_none() -> None:
    exif = extract_exif(_png_bytes())
    assert exif == ExifData()


def test_extract_exif_corrupt_bytes_yields_all_none() -> None:
    # All-zero bytes are not a decodable image; extraction must never raise.
    exif = extract_exif(b"\x00" * 200)
    assert exif == ExifData()


def test_extract_exif_never_raises_on_hostile_input() -> None:
    for hostile in (b"", b"\xff", b"not an image", b"\xff\xd8\xff\xe0\x00"):
        assert extract_exif(hostile) == ExifData()


def test_extract_exif_preserves_partial_exif() -> None:
    # DateTimeOriginal present, GPS absent -> timestamp kept, coords None.
    exif = extract_exif(_dateonly_jpeg())
    assert exif.taken_at == datetime(2025, 7, 15, 14, 30, 0)
    assert exif.lat is None
    assert exif.lng is None


@pytest.mark.parametrize(
    ("lat_ref", "lat_dms", "lat_expected", "lng_ref", "lng_dms", "lng_expected"),
    [
        ("N", (0, 24, 18), 0.405, "E", (32, 35, 12), 32.586667),
        ("S", (33, 51, 36), -33.86, "W", (151, 12, 36), -151.21),
    ],
    ids=["north-east-positive", "south-west-negative"],
)
def test_gps_hemisphere_normalization(
    lat_ref: str,
    lat_dms: tuple[int, int, int],
    lat_expected: float,
    lng_ref: str,
    lng_dms: tuple[int, int, int],
    lng_expected: float,
) -> None:
    data = _gps_jpeg(lat_ref, _dms(*lat_dms), lng_ref, _dms(*lng_dms))
    exif = extract_exif(data)
    assert exif.lat == pytest.approx(lat_expected, abs=1e-4)
    assert exif.lng == pytest.approx(lng_expected, abs=1e-4)


# --- is_decodable_image ------------------------------------------------------

def test_is_decodable_image() -> None:
    assert is_decodable_image(_gps_jpeg("N", _dms(0, 24, 18), "E", _dms(32, 35, 12))) is True
    assert is_decodable_image(_png_bytes()) is True
    assert is_decodable_image(b"\x00" * 200) is False
    assert is_decodable_image(b"not an image at all") is False


# --- reconcile_location ------------------------------------------------------

_CAPTURED = datetime(2025, 7, 15, 14, 30, 0)      # client clock at capture (naive)
_CLOSE_TAKEN = datetime(2025, 7, 15, 14, 35, 0)   # +5 min  -> within 15-min window
_FAR_TAKEN = datetime(2025, 7, 15, 15, 45, 0)     # +75 min -> beyond 15-min window
_AGREE = (0.405, 32.586667)                        # same fix on both sources
_FAR = (0.505, 32.586667)                          # ~11 km north of _AGREE -> > 1 km


@pytest.mark.parametrize(
    ("client_lat", "client_lng", "exif", "captured_at", "expected"),
    [
        # client GPS only -> client_gps, no discrepancy
        (_AGREE[0], _AGREE[1], ExifData(), _CAPTURED, ("client_gps", False)),
        # EXIF GPS only (timestamp within window) -> exif, no discrepancy
        (None, None, ExifData(lat=_AGREE[0], lng=_AGREE[1], taken_at=_CLOSE_TAKEN),
         _CAPTURED, ("exif", False)),
        # both fixes agree on distance + time -> client_gps, no discrepancy
        (_AGREE[0], _AGREE[1], ExifData(lat=_AGREE[0], lng=_AGREE[1], taken_at=_CLOSE_TAKEN),
         _CAPTURED, ("client_gps", False)),
        # both fixes present, > 1 km apart -> client_gps, discrepancy (distance)
        (_AGREE[0], _AGREE[1], ExifData(lat=_FAR[0], lng=_FAR[1], taken_at=_CLOSE_TAKEN),
         _CAPTURED, ("client_gps", True)),
        # both fixes agree on distance, but timestamps differ > 15 min -> discrepancy (time)
        (_AGREE[0], _AGREE[1], ExifData(lat=_AGREE[0], lng=_AGREE[1], taken_at=_FAR_TAKEN),
         _CAPTURED, ("client_gps", True)),
        # neither source has a fix -> none, no discrepancy
        (None, None, ExifData(taken_at=_CLOSE_TAKEN), _CAPTURED, ("none", False)),
    ],
    ids=[
        "client-only",
        "exif-only",
        "both-agree",
        "disagree-distance",
        "disagree-time",
        "neither",
    ],
)
def test_reconcile_location_matrix(
    client_lat: float | None,
    client_lng: float | None,
    exif: ExifData,
    captured_at: datetime,
    expected: tuple[str, bool],
) -> None:
    assert reconcile_location(client_lat, client_lng, captured_at, exif) == expected


def test_reconcile_time_discrepancy_handles_tz_aware_captured_at() -> None:
    # captured_at is tz-aware UTC (as sent by the PWA); exif.taken_at is tz-naive.
    # The naive wall-clock comparison must drop tzinfo and not raise.
    captured_utc = datetime(2025, 7, 15, 14, 30, tzinfo=timezone.utc)

    far = ExifData(lat=_AGREE[0], lng=_AGREE[1], taken_at=_FAR_TAKEN)
    assert reconcile_location(_AGREE[0], _AGREE[1], captured_utc, far) == ("client_gps", True)

    close = ExifData(lat=_AGREE[0], lng=_AGREE[1], taken_at=_CLOSE_TAKEN)
    assert reconcile_location(_AGREE[0], _AGREE[1], captured_utc, close) == ("client_gps", False)


def test_is_valid_video_and_video_media_type() -> None:
    # MP4 with ftyp box
    mp4_bytes = b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00isommp42"
    assert is_valid_video(mp4_bytes) is True
    assert video_media_type(mp4_bytes) == "video/mp4"

    # QuickTime MOV with qt brand
    mov_bytes = b"\x00\x00\x00\x14ftypqt  \x00\x00\x00\x00"
    assert is_valid_video(mov_bytes) is True
    assert video_media_type(mov_bytes) == "video/quicktime"

    # WebM with EBML signature
    webm_bytes = b"\x1a\x45\xdf\xa3\x9f\x42\x86\x81\x01\x42\xf7\x81\x01"
    assert is_valid_video(webm_bytes) is True
    assert video_media_type(webm_bytes) == "video/webm"

    # Invalid / non-video bytes
    assert is_valid_video(b"NOT_A_VIDEO_FILE") is False
    assert video_media_type(b"NOT_A_VIDEO_FILE") is None
    assert is_valid_video(b"") is False

