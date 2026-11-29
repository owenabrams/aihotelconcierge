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
"""Unit tests for SVG placeholder generation and graceful media fallbacks."""

import pytest
from app.utils.svg_placeholder import generate_safari_svg


def test_generate_safari_svg_basic():
    svg_bytes = generate_safari_svg(
        title="Masai Mara Safari",
        subtitle="6 Days Classic",
        entity_type="package",
    )
    assert isinstance(svg_bytes, bytes)
    svg_str = svg_bytes.decode("utf-8")
    assert "<svg" in svg_str
    assert "</svg>" in svg_str
    assert "Masai Mara Safari" in svg_str
    assert "6 Days Classic" in svg_str
    assert "BIG TEN SAFARIS" in svg_str


def test_generate_safari_svg_escapes_xml():
    svg_bytes = generate_safari_svg(
        title="Lodge & Camp <Special> 'Luxury'",
        subtitle="Virunga & Bwindi",
        entity_type="lodge",
    )
    svg_str = svg_bytes.decode("utf-8")
    assert "&amp;" in svg_str
    assert "&lt;Special&gt;" in svg_str
    assert "LODGE" in svg_str


def test_generate_safari_svg_palettes():
    for entity in ("package", "lodge", "company", "sighting", "wildlife", "unknown"):
        svg_bytes = generate_safari_svg(
            title="Test Title",
            subtitle="Test Subtitle",
            entity_type=entity,
        )
        assert len(svg_bytes) > 200
        assert b"<svg" in svg_bytes
