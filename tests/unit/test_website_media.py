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
"""Unit tests for the Phase 2 website media processing pipeline."""

from __future__ import annotations

import io

import pytest
from PIL import Image

from app.website_media import (
    WebsiteMediaInvalid,
    WebsiteMediaTooLarge,
    store_website_image,
)


class _Sink:
    """In-memory stand-in for the shared ``MediaStorage`` singleton."""

    def __init__(self) -> None:
        self.objects: dict[tuple[str, str], tuple[bytes, str]] = {}

    async def put(self, case_id: str, artifact_id: str, data: bytes, content_type: str) -> str:
        self.objects[(case_id, artifact_id)] = (data, content_type)
        return artifact_id

    async def get(self, case_id: str, artifact_id: str) -> tuple[bytes, str]:
        return self.objects[(case_id, artifact_id)]

    async def exists(self, case_id: str, artifact_id: str) -> bool:
        return (case_id, artifact_id) in self.objects


def _png(width: int = 2400, height: int = 1200) -> bytes:
    image = Image.new("RGBA", (width, height), (200, 80, 40, 255))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


async def test_store_generates_both_webp_renditions_at_expected_widths() -> None:
    sink = _Sink()
    data = _png(2400, 1200)

    result = await store_website_image(
        sink, company_id="c1", media_id="abc", data=data, max_bytes=10_000_000
    )

    assert result["width"] == 2400
    assert result["height"] == 1200
    assert result["mime_type"] == "image/png"
    assert len(result["sha256"]) == 64
    assert result["byte_size"] == len(data)
    assert result["renditions"] == {"src800": "abc.src800", "src1600": "abc.src1600"}

    for variant, expected_width in (("src800", 800), ("src1600", 1600)):
        stored, content_type = sink.objects[("website/c1", f"abc.{variant}")]
        assert content_type == "image/webp"
        reopened = Image.open(io.BytesIO(stored))
        assert reopened.format == "WEBP"
        assert reopened.width == expected_width


async def test_store_never_upscales_small_logo() -> None:
    sink = _Sink()
    data = _png(120, 40)

    result = await store_website_image(sink, company_id="c1", media_id="abc", data=data, max_bytes=1_000_000)

    for variant in ("src800", "src1600"):
        stored, _ = sink.objects[("website/c1", f"abc.{variant}")]
        assert Image.open(io.BytesIO(stored)).width == 120


async def test_store_rejects_oversized_source() -> None:
    sink = _Sink()
    with pytest.raises(WebsiteMediaTooLarge):
        await store_website_image(sink, company_id="c1", media_id="abc", data=b"x" * 11, max_bytes=10)


async def test_store_rejects_non_image() -> None:
    sink = _Sink()
    with pytest.raises(WebsiteMediaInvalid):
        await store_website_image(sink, company_id="c1", media_id="abc", data=b"not an image", max_bytes=1_000_000)
