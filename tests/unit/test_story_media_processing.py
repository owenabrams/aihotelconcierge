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
"""Media processing primitives (Task 17) — no external binaries required."""

from __future__ import annotations

import io

import pytest
from PIL import Image

from app.settings import Settings
from app.story_media_processing import (
    DefaultMediaProcessors,
    MediaProcessingUnavailableError,
    ProcessingBudget,
    budget_reasons,
    photo_derivatives,
    processing_budget_from_settings,
    sha256_hex,
    transcode_video,
    transcribe,
)


def _png_bytes(width: int = 60, height: int = 40) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), (200, 30, 10)).save(buffer, format="PNG")
    return buffer.getvalue()


def test_sha256_hex_is_deterministic() -> None:
    assert sha256_hex(b"abc") == sha256_hex(b"abc")
    assert len(sha256_hex(b"abc")) == 64


def test_photo_derivatives_renders_three_named_webp_variants() -> None:
    variants = photo_derivatives(_png_bytes())
    assert set(variants) == {"src480", "src800", "src1600"}
    for name, data in variants.items():
        assert data[:4] == b"RIFF" or data[:12].startswith(b"RIFF")  # WebP container
        assert len(data) > 0


def test_photo_derivatives_resizes_large_sources() -> None:
    variants = photo_derivatives(_png_bytes(width=2000, height=100))
    for name, expected_width in (("src480", 480), ("src800", 800), ("src1600", 1600)):
        size = Image.open(io.BytesIO(variants[name])).size[0]
        assert size == expected_width


def test_photo_derivatives_fails_closed_on_undecodable_bytes() -> None:
    with pytest.raises(MediaProcessingUnavailableError):
        photo_derivatives(b"not an image")


def test_budget_reasons_flags_each_exceeded_dimension() -> None:
    budget = ProcessingBudget(
        max_source_bytes=10, max_video_seconds=5.0, max_variants=2, max_output_bytes=9
    )
    reasons = budget_reasons(
        budget, source_bytes=11, video_seconds=6.0, variant_count=3, output_bytes=10
    )
    assert set(reasons) == {
        "source_bytes_over_budget",
        "video_duration_over_budget",
        "variant_count_over_budget",
        "output_bytes_over_budget",
    }


def test_budget_reasons_within_budget_is_empty() -> None:
    budget = ProcessingBudget(
        max_source_bytes=20, max_video_seconds=5.0, max_variants=2, max_output_bytes=20
    )
    assert (
        budget_reasons(
            budget, source_bytes=20, video_seconds=5.0, variant_count=2, output_bytes=20
        )
        == []
    )


def test_budget_from_settings_wires_video_seconds_as_float() -> None:
    budget = processing_budget_from_settings(
        Settings(
            MEDIA_PROCESSING_MAX_SOURCE_BYTES=11,
            MEDIA_PROCESSING_MAX_VIDEO_SECONDS=7,
            MEDIA_PROCESSING_MAX_VARIANTS=3,
            MEDIA_PROCESSING_MAX_OUTPUT_BYTES=13,
            _env_file=None,
        )
    )
    assert budget.max_source_bytes == 11
    assert budget.max_video_seconds == 7.0
    assert budget.max_variants == 3
    assert budget.max_output_bytes == 13


def test_transcription_returns_none_without_provider() -> None:
    assert transcribe(b"video-bytes") is None
    assert transcribe(b"video-bytes", provider_available=True) is None
    assert DefaultMediaProcessors().transcribe(b"video-bytes") is None


def test_transcode_without_ffmpeg_fails_closed() -> None:
    from app.story_media_processing import ffmpeg_available

    if ffmpeg_available():  # pragma: no cover - depends on the host
        pytest.skip("ffmpeg present on host; skipping absence path")

    with pytest.raises(MediaProcessingUnavailableError):
        transcode_video(b"not-a-video")
