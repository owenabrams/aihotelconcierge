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
"""Seed physical safari imagery and ensure complete media assets coverage.

Restores missing files for existing active database records and seeds
hero and gallery images for all tour catalogue packages, lodges, and company
profiles, guaranteeing zero 404 broken image links across all portals.
"""

from __future__ import annotations

import asyncio
import io
import math
import os
import uuid
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont
from sqlalchemy import select

from app.admin_models import MediaAssetORM
from app.tools.package_matcher import refresh_db_catalogue
from app.db import session_scope
from app.settings import get_settings
from app.website_models import WebsiteMediaORM

LOCAL_SAFARI_ROOT = Path("local_artifacts") / "safari"

PALETTES = {
    "serengeti": {
        "sky_top": (25, 18, 10),
        "sky_mid": (168, 86, 32),
        "sky_bottom": (235, 160, 54),
        "ground": (42, 26, 12),
        "accent": (245, 190, 80),
        "silhouette": "savannah",
    },
    "mara": {
        "sky_top": (30, 20, 15),
        "sky_mid": (180, 75, 40),
        "sky_bottom": (240, 150, 60),
        "ground": (35, 22, 12),
        "accent": (255, 200, 90),
        "silhouette": "savannah",
    },
    "gorilla": {
        "sky_top": (10, 25, 20),
        "sky_mid": (25, 65, 45),
        "sky_bottom": (50, 110, 80),
        "ground": (12, 30, 20),
        "accent": (110, 195, 140),
        "silhouette": "mountains",
    },
    "zanzibar": {
        "sky_top": (15, 35, 60),
        "sky_mid": (30, 100, 140),
        "sky_bottom": (80, 175, 190),
        "ground": (210, 190, 150),
        "accent": (255, 220, 120),
        "silhouette": "coastal",
    },
    "lodge": {
        "sky_top": (18, 24, 32),
        "sky_mid": (35, 48, 62),
        "sky_bottom": (65, 85, 105),
        "ground": (22, 28, 20),
        "accent": (212, 175, 55),
        "silhouette": "lodge",
    },
    "default": {
        "sky_top": (20, 20, 22),
        "sky_mid": (55, 45, 35),
        "sky_bottom": (120, 90, 55),
        "ground": (25, 20, 15),
        "accent": (212, 175, 55),
        "silhouette": "savannah",
    },
}


def _pick_palette(key: str) -> dict:
    k = key.lower()
    if "gorilla" in k or "bwindi" in k or "volcano" in k:
        return PALETTES["gorilla"]
    if "zanzibar" in k or "beach" in k:
        return PALETTES["zanzibar"]
    if "mara" in k:
        return PALETTES["mara"]
    if "serengeti" in k or "manyara" in k or "crater" in k:
        return PALETTES["serengeti"]
    if "lodge" in k or "camp" in k:
        return PALETTES["lodge"]
    return PALETTES["default"]


def generate_safari_image_bytes(
    title: str,
    subtitle: str = "Big Ten Safaris",
    theme_key: str = "default",
    width: int = 1200,
    height: int = 800,
    format: str = "JPEG",
) -> bytes:
    """Generate a rich, high-resolution safari scenery image."""
    pal = _pick_palette(f"{theme_key} {title}")
    img = Image.new("RGB", (width, height))
    draw = ImageDraw.Draw(img)

    # Sky gradient
    for y in range(int(height * 0.72)):
        ratio = y / (height * 0.72)
        if ratio < 0.5:
            sub = ratio / 0.5
            r = int(pal["sky_top"][0] + (pal["sky_mid"][0] - pal["sky_top"][0]) * sub)
            g = int(pal["sky_top"][1] + (pal["sky_mid"][1] - pal["sky_top"][1]) * sub)
            b = int(pal["sky_top"][2] + (pal["sky_mid"][2] - pal["sky_top"][2]) * sub)
        else:
            sub = (ratio - 0.5) / 0.5
            r = int(pal["sky_mid"][0] + (pal["sky_bottom"][0] - pal["sky_mid"][0]) * sub)
            g = int(pal["sky_mid"][1] + (pal["sky_bottom"][1] - pal["sky_mid"][1]) * sub)
            b = int(pal["sky_mid"][2] + (pal["sky_bottom"][2] - pal["sky_mid"][2]) * sub)
        draw.line([(0, y), (width, y)], fill=(r, g, b))

    # Sun / Moon in sky
    sun_x = int(width * 0.75)
    sun_y = int(height * 0.35)
    sun_r = int(min(width, height) * 0.12)
    for sr in range(sun_r, 0, -1):
        alpha_factor = (sun_r - sr) / sun_r
        sun_col = (
            int(255 - (255 - pal["accent"][0]) * (1 - alpha_factor)),
            int(240 - (240 - pal["accent"][1]) * (1 - alpha_factor)),
            int(200 - (200 - pal["accent"][2]) * (1 - alpha_factor)),
        )
        draw.ellipse([sun_x - sr, sun_y - sr, sun_x + sr, sun_y + sr], fill=sun_col)

    # Distant hills
    hill_color = (
        int(pal["ground"][0] * 1.5),
        int(pal["ground"][1] * 1.5),
        int(pal["ground"][2] * 1.5),
    )
    horizon_y = int(height * 0.68)
    hill_points = [(0, horizon_y)]
    for x in range(0, width + 50, 50):
        hy = horizon_y - int(30 * math.sin(x * 0.005) + 15 * math.cos(x * 0.01))
        hill_points.append((x, hy))
    hill_points.extend([(width, height), (0, height)])
    draw.polygon(hill_points, fill=hill_color)

    # Ground foreground
    ground_points = [(0, horizon_y + 15)]
    for x in range(0, width + 40, 40):
        gy = horizon_y + 15 + int(10 * math.sin(x * 0.01))
        ground_points.append((x, gy))
    ground_points.extend([(width, height), (0, height)])
    draw.polygon(ground_points, fill=pal["ground"])

    # Acacia tree silhouettes / landscape features
    sil = pal["silhouette"]
    if sil == "mountains":
        # Misty mountain peaks
        m_pts = [(100, horizon_y), (350, horizon_y - 140), (600, horizon_y)]
        draw.polygon(m_pts, fill=(15, 40, 28))
        m2_pts = [(450, horizon_y), (700, horizon_y - 180), (950, horizon_y)]
        draw.polygon(m2_pts, fill=(12, 34, 24))
    elif sil == "coastal":
        # Palm trees
        for tx in (220, 260):
            draw.line([(tx, horizon_y + 30), (tx - 15, horizon_y - 100)], fill=(30, 25, 20), width=6)
            for angle in (-40, -15, 10, 35, 60):
                rad = math.radians(angle)
                fx = int(tx - 15 + 65 * math.cos(rad))
                fy = int(horizon_y - 100 - 45 * math.sin(rad))
                draw.line([(tx - 15, horizon_y - 100), (fx, fy)], fill=(20, 25, 15), width=3)
    else:
        # Classic acacia tree silhouette
        tree_x = int(width * 0.28)
        tree_base_y = horizon_y + 25
        tree_top_y = horizon_y - 130
        draw.line([(tree_x, tree_base_y), (tree_x, tree_top_y)], fill=(18, 12, 8), width=8)
        draw.line([(tree_x, tree_top_y + 40), (tree_x - 60, tree_top_y + 10)], fill=(18, 12, 8), width=5)
        draw.line([(tree_x, tree_top_y + 30), (tree_x + 70, tree_top_y)], fill=(18, 12, 8), width=5)
        # Umbrella foliage
        draw.ellipse([tree_x - 140, tree_top_y - 35, tree_x + 140, tree_top_y + 15], fill=(15, 10, 6))
        draw.ellipse([tree_x - 90, tree_top_y - 20, tree_x + 100, tree_top_y + 25], fill=(18, 12, 8))

    # Dark translucent overlay at bottom for readability
    scrim = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    scrim_draw = ImageDraw.Draw(scrim)
    scrim_start = int(height * 0.6)
    for y in range(scrim_start, height):
        alpha = int(220 * ((y - scrim_start) / (height - scrim_start)) ** 1.3)
        scrim_draw.line([(0, y), (width, y)], fill=(10, 8, 6, alpha))
    img.paste(Image.alpha_composite(img.convert("RGBA"), scrim).convert("RGB"))
    draw = ImageDraw.Draw(img)

    # Frame border
    draw.rectangle([16, 16, width - 16, height - 16], outline=pal["accent"], width=2)

    # Text overlays
    gold = pal["accent"]
    white = (255, 255, 255)
    gray = (200, 210, 215)

    # Header branding
    draw.text((40, 36), "BIG TEN SAFARIS", fill=gold)

    # Main title & subtitle
    clean_title = title.upper()[:48]
    clean_sub = subtitle[:64]
    draw.text((40, height - 110), clean_title, fill=white)
    draw.text((40, height - 65), clean_sub, fill=gold)

    buf = io.BytesIO()
    if format.upper() == "WEBP":
        img.save(buf, format="WEBP", quality=88)
    else:
        img.save(buf, format="JPEG", quality=90)
    return buf.getvalue()


async def seed_media_assets():
    """Ensure all media assets have physical files and catalogue coverage."""
    settings = get_settings()
    company_id = settings.DEFAULT_COMPANY_ID or "bigten"

    print("=" * 70)
    print("SAFARI MEDIA ASSETS SEEDER")
    print("=" * 70)

    # 1. Restore physical files for all active MediaAssetORM rows
    async with session_scope() as session:
        active_assets = (
            await session.execute(
                select(MediaAssetORM).where(MediaAssetORM.is_active.is_(True))
            )
        ).scalars().all()

        print(f"\n1. Checking physical storage for {len(active_assets)} active MediaAssetORM rows...")
        restored_count = 0
        for asset in active_assets:
            target_dir = LOCAL_SAFARI_ROOT / "admin" / asset.entity_type / asset.entity_id / "media"
            target_dir.mkdir(parents=True, exist_ok=True)
            target_file = target_dir / f"{asset.id}.jpg"

            if not target_file.exists():
                title = asset.alt_text or asset.entity_id.replace("-", " ").title()
                sub = f"{asset.entity_type.title()} • {asset.asset_kind.title()}"
                img_bytes = generate_safari_image_bytes(
                    title=title,
                    subtitle=sub,
                    theme_key=f"{asset.entity_type} {asset.entity_id}",
                    width=1200,
                    height=800,
                    format="JPEG",
                )
                target_file.write_bytes(img_bytes)
                restored_count += 1
                print(f"  [CREATED] {target_file}")
            else:
                print(f"  [EXISTS]  {target_file}")

        print(f"Physical restoration complete: {restored_count} files created.")

        # 2. Check website media rows
        print("\n2. Checking website media renditions...")
        web_rows = (await session.execute(select(WebsiteMediaORM))).scalars().all()
        for w in web_rows:
            target_dir = LOCAL_SAFARI_ROOT / "website" / w.company_id / "media"
            target_dir.mkdir(parents=True, exist_ok=True)
            for variant, rend_id in (w.renditions or {}).items():
                f_path = target_dir / f"{rend_id}.webp"
                if not f_path.exists():
                    dim = (800, 600) if "800" in variant else (1600, 1200)
                    webp_bytes = generate_safari_image_bytes(
                        title=w.alt_text or "Big Ten Safaris",
                        subtitle=f"Official {w.kind.title()}",
                        theme_key="zanzibar" if w.kind == "favicon" else "default",
                        width=dim[0],
                        height=dim[1],
                        format="WEBP",
                    )
                    f_path.write_bytes(webp_bytes)
                    print(f"  [CREATED] {f_path}")
                else:
                    print(f"  [EXISTS]  {f_path}")

        # 3. Ensure every package in the catalogue has an active hero image
        print("\n3. Ensuring all tour catalogue packages have active hero images...")
        packages = [
            ("tz-serengeti-budget-camping-6d", "Serengeti Budget Camping Safari", "Serengeti National Park • 6 Days"),
            ("tz-serengeti-classic-7d", "Serengeti Classic Safari", "Tarangire & Ngorongoro Crater • 7 Days"),
            ("tz-northern-circuit-luxury-9d", "Northern Circuit Luxury Explorer", "Manyara, Tarangire & Serengeti • 9 Days"),
            ("ke-masai-mara-classic-6d", "Masai Mara Migration Classic", "Great Rift Valley & Mara Reserve • 6 Days"),
            ("ke-masai-mara-luxury-8d", "Masai Mara Luxury Migration Camp", "Amboseli & Angama Mara • 8 Days"),
            ("ug-bwindi-gorilla-classic-5d", "Bwindi Gorilla Trek Classic", "Impenetrable Forest Gorilla Habitat • 5 Days"),
            ("rw-volcanoes-luxury-4d", "Volcanoes Gorilla Luxury Escape", "Virunga Volcanoes Rainforest • 4 Days"),
            ("zz-zanzibar-beach-addon-4d", "Zanzibar Beach Add-On", "Paje White Sands & Indian Ocean • 4 Days"),
        ]

        for pkg_id, name, desc in packages:
            existing_hero = (
                await session.execute(
                    select(MediaAssetORM).where(
                        MediaAssetORM.entity_type == "package",
                        MediaAssetORM.entity_id == pkg_id,
                        MediaAssetORM.asset_kind == "hero",
                        MediaAssetORM.is_active.is_(True),
                    )
                )
            ).scalars().first()

            if existing_hero is None:
                media_id = uuid.uuid4().hex
                row = MediaAssetORM(
                    id=media_id,
                    company_id=company_id,
                    entity_type="package",
                    entity_id=pkg_id,
                    asset_kind="hero",
                    usage="hero",
                    storage_url=f"/api/admin/media/{media_id}/file",
                    alt_text=name,
                    sort_order=0,
                    is_active=True,
                )
                session.add(row)

                target_dir = LOCAL_SAFARI_ROOT / "admin" / "package" / pkg_id / "media"
                target_dir.mkdir(parents=True, exist_ok=True)
                target_file = target_dir / f"{media_id}.jpg"
                img_bytes = generate_safari_image_bytes(
                    title=name,
                    subtitle=desc,
                    theme_key=pkg_id,
                    width=1200,
                    height=800,
                    format="JPEG",
                )
                target_file.write_bytes(img_bytes)
                print(f"  [ADDED HERO] {pkg_id} -> {target_file.name}")
            else:
                print(f"  [HERO OK]    {pkg_id} (id={existing_hero.id})")

        # 4. Ensure lodges have hero images
        print("\n4. Ensuring key safari lodges have hero images...")
        lodges = [
            ("lm-public-campsite", "Lake Manyara Campsite", "Lake Manyara National Park"),
            ("serengeti-public-campsite", "Serengeti Campsite", "Central Serengeti Seronera"),
            ("ngorongoro-simba-campsite", "Ngorongoro Simba Campsite", "Crater Rim Wilderness"),
            ("tarangire-safari-lodge", "Tarangire Safari Lodge", "Tarangire River Baobab Valley"),
            ("ngorongoro-serena", "Ngorongoro Serena Lodge", "Crater View Luxury Suite"),
            ("serengeti-serena", "Serengeti Serena Lodge", "Central Serengeti Kopje Ridge"),
            ("manyara-tree-lodge", "Manyara Tree Lodge", "Lake Manyara Mahogany Forest"),
            ("tarangire-treetops", "Tarangire Treetops", "Private Baobab Treehouse"),
            ("ngorongoro-crater-lodge", "Ngorongoro Crater Lodge", "Architectural Wonder on the Rim"),
            ("singita-sasakwa", "Singita Sasakwa Lodge", "Grumeti Reserves Panoramic Villa"),
            ("naivasha-sopa", "Lake Naivasha Sopa Resort", "Great Rift Valley Crescent Island"),
            ("mara-serena", "Mara Serena Safari Lodge", "Mara Triangle Mara River Crossing"),
            ("amboseli-tortilis", "Amboseli Tortilis Camp", "Mount Kilimanjaro Views"),
            ("mara-angama", "Angama Mara", "Oloololo Escarpment Luxury"),
            ("mburo-eagle-nest", "Mburo Eagle's Nest", "Lake Mburo Hilltop Tents"),
            ("bwindi-gorilla-safari-lodge", "Bwindi Gorilla Safari Lodge", "Bwindi Impenetrable Forest"),
            ("bisate-lodge", "Bisate Lodge", "Volcanoes National Park Luxury Nest"),
            ("zanzibar-white-sand-villa", "Zanzibar White Sands Villa", "Paje Beachfront Luxury"),
        ]

        for lodge_id, name, desc in lodges:
            existing_hero = (
                await session.execute(
                    select(MediaAssetORM).where(
                        MediaAssetORM.entity_type == "lodge",
                        MediaAssetORM.entity_id == lodge_id,
                        MediaAssetORM.asset_kind == "hero",
                        MediaAssetORM.is_active.is_(True),
                    )
                )
            ).scalars().first()

            if existing_hero is None:
                media_id = uuid.uuid4().hex
                row = MediaAssetORM(
                    id=media_id,
                    company_id=company_id,
                    entity_type="lodge",
                    entity_id=lodge_id,
                    asset_kind="hero",
                    usage="hero",
                    storage_url=f"/api/admin/media/{media_id}/file",
                    alt_text=name,
                    sort_order=0,
                    is_active=True,
                )
                session.add(row)

                target_dir = LOCAL_SAFARI_ROOT / "admin" / "lodge" / lodge_id / "media"
                target_dir.mkdir(parents=True, exist_ok=True)
                target_file = target_dir / f"{media_id}.jpg"
                img_bytes = generate_safari_image_bytes(
                    title=name,
                    subtitle=desc,
                    theme_key="lodge",
                    width=1200,
                    height=800,
                    format="JPEG",
                )
                target_file.write_bytes(img_bytes)
                print(f"  [ADDED HERO] {lodge_id} -> {target_file.name}")
            else:
                print(f"  [HERO OK]    {lodge_id} (id={existing_hero.id})")

        await session.commit()

        # 5. Refresh catalogue so hero URLs propagate to catalogue cache
        print("\n5. Refreshing DB catalogue cache...")
        await refresh_db_catalogue(company_id, session)
        await session.commit()
        print("Catalogue refresh complete!")


if __name__ == "__main__":
    asyncio.run(seed_media_assets())
