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
"""Unit tests for `app/memoir.py::_build_photo_data_uris`.

Covers the base64-data-URI embedding used by the memoir template's
`.photo-tile` (photo grid) and `.carousel-thumb` (day-by-day carousel)
sections, so they render the real uploaded photo instead of always falling
back to their `repeating-linear-gradient` placeholder stripe -- the same
"gradient is default, real image replaces it" pattern already covered for
route-map waypoints in `test_memoir_waypoints.py`.
"""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from app.memoir import _build_photo_data_uris
from app.state_schema import ClientProfile, SafariCase, SightingPhoto, SightingRecord

pytestmark = pytest.mark.asyncio


def _case(**overrides) -> SafariCase:
    base = {
        "user_id": "user-1",
        "client": ClientProfile(name="Amara Okafor", email="amara@example.com"),
    }
    base.update(overrides)
    return SafariCase(**base)


def _sighting(sid: str, *, photo: SightingPhoto | None = None) -> SightingRecord:
    return SightingRecord(
        id=sid,
        captured_at=datetime(2026, 7, 5, 9, 0, tzinfo=timezone.utc),
        lat=None,
        lng=None,
        photo=photo,
    )


async def test_no_sightings_yields_empty_dict():
    case = _case()
    result = await _build_photo_data_uris(case, [])
    assert result == {}


async def test_sightings_without_photo_are_skipped():
    case = _case()
    sightings = [_sighting("s1", photo=None)]
    result = await _build_photo_data_uris(case, sightings)
    assert result == {}


async def test_photo_sighting_produces_base64_data_uri(monkeypatch):
    class _FakeMediaStorage:
        async def get(self, case_id: str, artifact_id: str):
            assert case_id == "case-1"
            assert artifact_id == "photo-1"
            return b"fake-jpeg-bytes", "image/jpeg"

    monkeypatch.setattr(
        "app.adapters.media.get_media_storage", lambda: _FakeMediaStorage()
    )

    case = _case(id="case-1")
    photo = SightingPhoto(artifact_id="photo-1", content_type="image/jpeg", size_bytes=1234)
    sightings = [_sighting("s1", photo=photo)]

    result = await _build_photo_data_uris(case, sightings)

    assert set(result.keys()) == {"photo-1"}
    assert result["photo-1"].startswith("data:image/jpeg;base64,")
    # Round-trip: decoding the payload after the data-URI prefix returns the
    # original bytes.
    import base64

    encoded = result["photo-1"].split(",", 1)[1]
    assert base64.b64decode(encoded) == b"fake-jpeg-bytes"


async def test_duplicate_artifact_ids_are_fetched_once(monkeypatch):
    calls: list[str] = []

    class _FakeMediaStorage:
        async def get(self, case_id: str, artifact_id: str):
            calls.append(artifact_id)
            return b"bytes", "image/jpeg"

    monkeypatch.setattr(
        "app.adapters.media.get_media_storage", lambda: _FakeMediaStorage()
    )

    case = _case(id="case-1")
    photo = SightingPhoto(artifact_id="shared-photo", content_type="image/jpeg", size_bytes=10)
    sightings = [
        _sighting("s1", photo=photo),
        _sighting("s2", photo=photo),
    ]

    result = await _build_photo_data_uris(case, sightings)

    assert calls == ["shared-photo"]
    assert set(result.keys()) == {"shared-photo"}


async def test_single_photo_fetch_failure_degrades_to_missing_key_not_raise(monkeypatch):
    class _FakeMediaStorage:
        async def get(self, case_id: str, artifact_id: str):
            if artifact_id == "broken":
                raise RuntimeError("gcs read failed")
            return b"ok-bytes", "image/jpeg"

    monkeypatch.setattr(
        "app.adapters.media.get_media_storage", lambda: _FakeMediaStorage()
    )

    case = _case(id="case-1")
    broken_photo = SightingPhoto(artifact_id="broken", content_type="image/jpeg", size_bytes=1)
    ok_photo = SightingPhoto(artifact_id="ok", content_type="image/jpeg", size_bytes=1)
    sightings = [
        _sighting("s1", photo=broken_photo),
        _sighting("s2", photo=ok_photo),
    ]

    result = await _build_photo_data_uris(case, sightings)

    assert "broken" not in result
    assert "ok" in result


async def test_media_storage_unavailable_degrades_to_empty_dict_not_raise(monkeypatch):
    def fake_get_media_storage():
        raise RuntimeError("media storage misconfigured")

    monkeypatch.setattr("app.adapters.media.get_media_storage", fake_get_media_storage)

    case = _case(id="case-1")
    photo = SightingPhoto(artifact_id="photo-1", content_type="image/jpeg", size_bytes=1)
    sightings = [_sighting("s1", photo=photo)]

    result = await _build_photo_data_uris(case, sightings)

    assert result == {}

async def test_selected_cover_wins_and_is_base64_embedded(monkeypatch):
    from app.memoir import _build_cover_image_data_uri

    class _ScalarSession:
        async def scalar(self, _statement):
            return "selected-cover"

    class _FakeMediaStorage:
        async def get(self, case_id: str, artifact_id: str):
            assert artifact_id == "selected-cover"
            return b"cover-bytes", "image/png"

    monkeypatch.setattr("app.adapters.media.get_media_storage", lambda: _FakeMediaStorage())
    case = _case(id="case-1", memoir_cover_media_id="selected-cover")
    uri = await _build_cover_image_data_uri(case, [], _ScalarSession())
    assert uri == "data:image/png;base64,Y292ZXItYnl0ZXM="


async def test_cover_uses_first_chronological_photo_when_unselected(monkeypatch):
    from app.memoir import _build_cover_image_data_uri

    class _FakeMediaStorage:
        async def get(self, case_id: str, artifact_id: str):
            return artifact_id.encode(), "image/jpeg"

    monkeypatch.setattr("app.adapters.media.get_media_storage", lambda: _FakeMediaStorage())
    older = _sighting("older", photo=SightingPhoto(artifact_id="older", content_type="image/jpeg", size_bytes=1))
    newer = _sighting("newer", photo=SightingPhoto(artifact_id="newer", content_type="image/jpeg", size_bytes=1))
    older = older.model_copy(update={"captured_at": datetime(2026, 7, 4, tzinfo=timezone.utc)})
    uri = await _build_cover_image_data_uri(_case(id="case-1"), [newer, older], object())
    assert uri == "data:image/jpeg;base64,b2xkZXI="
