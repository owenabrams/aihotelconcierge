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
"""SVG placeholder generator for missing or fallback media assets.

Generates beautiful, lightweight, self-contained SVG images tailored to
Big Ten Safaris' luxury design system (savannah golds, forest greens, deep dusk).
Ensures that no broken image icons or hard 404s appear in any UI portal,
proposal artifact, or PDF printout even when local disk assets are missing.
"""

from __future__ import annotations

import html


def generate_safari_svg(
    title: str,
    subtitle: str = "Big Ten Safaris",
    entity_type: str = "package",
    width: int = 800,
    height: int = 500,
) -> bytes:
    """Generate a clean, high-resolution SVG placeholder.

    Args:
        title: Main label to render (e.g. package or lodge name).
        subtitle: Secondary label or category (e.g. 'Masai Mara Safari • Hero').
        entity_type: Determines the color palette ('package', 'lodge', 'company', etc.).
        width: ViewBox width in pixels.
        height: ViewBox height in pixels.

    Returns:
        UTF-8 encoded SVG bytes with mime-type 'image/svg+xml'.
    """
    clean_title = html.escape(title[:60] if title else "Big Ten Safaris")
    clean_sub = html.escape(subtitle[:80] if subtitle else "Luxury African Expeditions")
    clean_badge = html.escape(entity_type.upper() if entity_type else "SAFARI")

    # Color themes tailored to entity type
    if entity_type == "lodge":
        # Deep forest night & emerald
        grad_start = "#0f1f17"
        grad_mid = "#1b3327"
        grad_end = "#101d16"
        accent = "#62a373"
        badge_bg = "#234433"
        badge_border = "#3d7355"
        icon_path = (
            "M400,160 L460,220 L440,220 L440,260 L360,260 L360,220 L340,220 Z "
            "M350,260 L450,260 L450,265 L350,265 Z"
        )
    elif entity_type == "company":
        # Obsidian & warm metallic gold
        grad_start = "#121417"
        grad_mid = "#1f242b"
        grad_end = "#0d0f12"
        accent = "#d4af37"
        badge_bg = "#2d281a"
        badge_border = "#6b5828"
        icon_path = (
            "M400,160 L415,205 L462,205 L424,233 L438,278 L400,250 L362,278 "
            "L376,233 L338,205 L385,205 Z"
        )
    elif entity_type in ("sighting", "wildlife"):
        # Earth terracotta & savannah gold
        grad_start = "#26130b"
        grad_mid = "#3d1f12"
        grad_end = "#1c0c06"
        accent = "#e07a5f"
        badge_bg = "#472315"
        badge_border = "#7a3e25"
        icon_path = (
            "M370,180 C360,180 350,190 350,205 C350,225 380,245 400,265 "
            "C420,245 450,225 450,205 C450,190 440,180 430,180 "
            "C418,180 408,188 400,196 C392,188 382,180 370,180 Z"
        )
    else:
        # Default package / savannah dusk & sunset amber
        grad_start = "#1c140a"
        grad_mid = "#2e2112"
        grad_end = "#140e06"
        accent = "#e5a93b"
        badge_bg = "#3d2a13"
        badge_border = "#6b4a1f"
        # Acacia tree stylized path
        icon_path = (
            "M397,270 L397,220 C397,205 385,195 365,185 C395,185 410,175 425,160 "
            "C440,175 455,185 485,185 C465,195 453,205 453,220 L453,270 Z"
        )

    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="100%" height="100%">
  <defs>
    <linearGradient id="bg" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="{grad_start}" />
      <stop offset="60%" stop-color="{grad_mid}" />
      <stop offset="100%" stop-color="{grad_end}" />
    </linearGradient>
    <linearGradient id="horizon" x1="0%" y1="0%" x2="100%" y2="0%">
      <stop offset="0%" stop-color="{accent}" stop-opacity="0" />
      <stop offset="50%" stop-color="{accent}" stop-opacity="0.35" />
      <stop offset="100%" stop-color="{accent}" stop-opacity="0" />
    </linearGradient>
    <radialGradient id="glow" cx="50%" cy="40%" r="50%">
      <stop offset="0%" stop-color="{accent}" stop-opacity="0.18" />
      <stop offset="100%" stop-color="{accent}" stop-opacity="0" />
    </radialGradient>
    <pattern id="grid" width="40" height="40" patternUnits="userSpaceOnUse">
      <path d="M 40 0 L 0 0 0 40" fill="none" stroke="{accent}" stroke-width="0.5" stroke-opacity="0.06"/>
    </pattern>
  </defs>

  <!-- Background -->
  <rect width="{width}" height="{height}" fill="url(#bg)" />
  <rect width="{width}" height="{height}" fill="url(#grid)" />
  <circle cx="{width / 2}" cy="{height * 0.4}" r="{min(width, height) * 0.45}" fill="url(#glow)" />

  <!-- Outer frame border -->
  <rect x="12" y="12" width="{width - 24}" height="{height - 24}" rx="16" fill="none" stroke="{accent}" stroke-width="1" stroke-opacity="0.25" />
  <rect x="16" y="16" width="{width - 32}" height="{height - 32}" rx="12" fill="none" stroke="#ffffff" stroke-width="0.5" stroke-opacity="0.08" />

  <!-- Center Icon Graphic -->
  <g transform="translate({(width - 800) / 2}, {(height - 500) / 2})">
    <circle cx="400" cy="220" r="48" fill="{badge_bg}" stroke="{badge_border}" stroke-width="1.5" />
    <path d="{icon_path}" fill="{accent}" opacity="0.95" />
  </g>

  <!-- Horizon line -->
  <line x1="{width * 0.15}" y1="{height * 0.62}" x2="{width * 0.85}" y2="{height * 0.62}" stroke="url(#horizon)" stroke-width="1.5" />

  <!-- Text Group -->
  <g text-anchor="middle" font-family="-apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif">
    <!-- Category Badge -->
    <rect x="{width / 2 - 60}" y="{height * 0.65}" width="120" height="22" rx="11" fill="{badge_bg}" stroke="{badge_border}" stroke-width="1" />
    <text x="{width / 2}" y="{height * 0.65 + 15}" fill="{accent}" font-size="10" font-weight="700" letter-spacing="1.5">{clean_badge}</text>

    <!-- Main Title -->
    <text x="{width / 2}" y="{height * 0.77}" fill="#f8fafc" font-size="{min(24, max(16, int(width / 32)))}" font-weight="600" letter-spacing="0.3">{clean_title}</text>

    <!-- Subtitle -->
    <text x="{width / 2}" y="{height * 0.84}" fill="#94a3b8" font-size="{min(13, max(11, int(width / 55)))}" font-weight="400">{clean_sub}</text>

    <!-- Branding footer -->
    <text x="{width / 2}" y="{height - 28}" fill="{accent}" font-size="9" font-weight="600" letter-spacing="2" opacity="0.6">✦ BIG TEN SAFARIS ✦</text>
  </g>
</svg>
""".strip()
    return svg.encode("utf-8")
