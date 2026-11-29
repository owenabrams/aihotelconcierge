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
"""Curated East African safari and lodge imagery fallbacks.

Guarantees that proposal heroes, "Where you'll stay" lodge cards, and package
comparison cards always display authentic regional photography even when an
operator has not yet uploaded custom package or lodge photography — and never
stretches a company logo into a hero/lodge card.
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping, Sequence
from typing import Any

CURATED_SAFARI_IMAGES: dict[str, str] = {
    "pkg_serengeti_budget_camping": "/client/landing/pkg-serengeti-budget-camping-800.webp",
    "pkg_serengeti_classic": "/client/landing/pkg-serengeti-classic-800.webp",
    "pkg_northern_circuit_luxury": "/client/landing/pkg-northern-circuit-luxury-800.webp",
    "pkg_masai_mara_classic": "/client/landing/pkg-masai-mara-classic-800.webp",
    "pkg_masai_mara_luxury": "/client/landing/pkg-masai-mara-luxury-800.webp",
    "pkg_bwindi_gorilla_classic": "/client/landing/pkg-bwindi-gorilla-classic-800.webp",
    "pkg_volcanoes_luxury": "/client/landing/pkg-volcanoes-luxury-800.webp",
    "pkg_zanzibar_beach": "/client/landing/pkg-zanzibar-beach-800.webp",
    "pkg_uganda_primate_luxury": "/client/landing/pkg-uganda-primate-luxury-800.webp",
    "pkg_jinja_nile_rafting": "/client/landing/pkg-jinja-nile-rafting-800.webp",
    "pkg_rwenzori_margherita": "/client/landing/pkg-rwenzori-margherita-800.webp",
    "pkg_mount_elgon_sipi": "/client/landing/pkg-mount-elgon-sipi-800.webp",
    "rwenzori_sun": "/client/landing/rwenzori-trail-sun-800.webp",
    "rwenzori_boardwalk": "/client/landing/rwenzori-boardwalk-800.webp",
    "rwenzori_glacier": "/client/landing/rwenzori-glacier-800.webp",
    "rwenzori_lake": "/client/landing/rwenzori-lake-800.webp",
    "rwenzori_lobelia": "/client/landing/rwenzori-giant-lobelia-800.webp",
    "bunyonyi": "/client/landing/lake-bunyonyi-800.webp",
    "crater_lake": "/client/landing/crater-lake-800.webp",
    "summit": "/client/landing/summit-clouds-800.webp",
    "summit_group": "/client/landing/summit-group-800.webp",
    "migration": "/client/landing/migration-crossing-800.webp",
    "cheetah": "/client/landing/cheetah-family-800.webp",
    "zebra": "/client/landing/zebra-plains-800.webp",
    "lion": "/client/landing/lion-pride-800.webp",
    "elephants": "/client/landing/desert-elephants-800.webp",
    "balloon_sky": "/client/landing/balloon-sky-800.webp",
    "balloon_canopy": "/client/landing/balloon-canopy-800.webp",
    "zanzibar": "/client/landing/zanzibar-beach-800.webp",
    "dancer": "/client/landing/dancer-800.webp",
    "uganda_poster": "/client/landing/uganda-poster-800.webp",
    "nile": "/client/landing/nile-rafting-800.webp",
    "gorilla": "/client/landing/gorilla-silverback-800.webp",
    "volcanoes_bisate": "/client/landing/volcanoes-virunga-bisate-800.webp",
    "kazinga_hippos": "/client/landing/kazinga-hippos-800.webp",
    "sipi_falls": "/client/landing/sipi-falls-cascade-800.webp",
    "mbale_wanale": "/client/landing/mbale-wanale-ridge-800.webp",
    "jinja_bujagali": "/client/landing/jinja-bujagali-camp-800.webp",
    "jinja_itanda": "/client/landing/jinja-itanda-falls-800.webp",
    "jinja_source": "/client/landing/jinja-source-nile-boat-800.webp",
    "jinja_bungee": "/client/landing/jinja-bungee-gorge-800.webp",
    "jinja_nile_calm_kayak": "/client/landing/jinja-nile-calm-kayak-800.webp",
    "elgon_sipi_lodge": "/client/landing/elgon-sipi-lodge-800.webp",
    "lodge_mihingo": "/client/landing/lodge-mihingo-kopje-800.webp",
    "lodge_bwindi_villa": "/client/landing/lodge-bwindi-forest-villa-800.webp",
}

_EXCLUSIVE_PACKAGE_IMAGES: dict[str, str] = {
    "tz-serengeti-budget-camping-6d": CURATED_SAFARI_IMAGES["pkg_serengeti_budget_camping"],
    "tz-serengeti-classic-7d": CURATED_SAFARI_IMAGES["pkg_serengeti_classic"],
    "tz-northern-circuit-luxury-9d": CURATED_SAFARI_IMAGES["pkg_northern_circuit_luxury"],
    "ke-masai-mara-classic-6d": CURATED_SAFARI_IMAGES["pkg_masai_mara_classic"],
    "ke-masai-mara-luxury-8d": CURATED_SAFARI_IMAGES["pkg_masai_mara_luxury"],
    "ug-bwindi-gorilla-classic-5d": CURATED_SAFARI_IMAGES["pkg_bwindi_gorilla_classic"],
    "rw-volcanoes-luxury-4d": CURATED_SAFARI_IMAGES["pkg_volcanoes_luxury"],
    "zz-zanzibar-beach-addon-4d": CURATED_SAFARI_IMAGES["pkg_zanzibar_beach"],
    "ug-gorilla-primate-luxury-7d": CURATED_SAFARI_IMAGES["pkg_uganda_primate_luxury"],
    "ug-jinja-nile-rafting-2d": CURATED_SAFARI_IMAGES["pkg_jinja_nile_rafting"],
    "ug-rwenzori-margherita-summit-8d": CURATED_SAFARI_IMAGES["pkg_rwenzori_margherita"],
    "ug-mount-elgon-sipi-trek-5d": CURATED_SAFARI_IMAGES["pkg_mount_elgon_sipi"],
}

_LODGE_PHOTO_POOL: tuple[str, ...] = (
    CURATED_SAFARI_IMAGES["lodge_mihingo"],
    CURATED_SAFARI_IMAGES["lodge_bwindi_villa"],
    CURATED_SAFARI_IMAGES["volcanoes_bisate"],
    CURATED_SAFARI_IMAGES["jinja_bujagali"],
    CURATED_SAFARI_IMAGES["balloon_canopy"],
    CURATED_SAFARI_IMAGES["bunyonyi"],
    CURATED_SAFARI_IMAGES["crater_lake"],
    CURATED_SAFARI_IMAGES["rwenzori_sun"],
    CURATED_SAFARI_IMAGES["rwenzori_lobelia"],
    CURATED_SAFARI_IMAGES["rwenzori_lake"],
    CURATED_SAFARI_IMAGES["kazinga_hippos"],
    CURATED_SAFARI_IMAGES["elgon_sipi_lodge"],
    CURATED_SAFARI_IMAGES["mbale_wanale"],
    CURATED_SAFARI_IMAGES["zebra"],
    CURATED_SAFARI_IMAGES["elephants"],
    CURATED_SAFARI_IMAGES["lion"],
    CURATED_SAFARI_IMAGES["zanzibar"],
    CURATED_SAFARI_IMAGES["cheetah"],
    CURATED_SAFARI_IMAGES["jinja_nile_calm_kayak"],
    CURATED_SAFARI_IMAGES["jinja_source"],
    CURATED_SAFARI_IMAGES["summit"],
    CURATED_SAFARI_IMAGES["balloon_sky"],
    CURATED_SAFARI_IMAGES["uganda_poster"],
)

_FALLBACK_PACKAGE_POOL: tuple[str, ...] = (
    CURATED_SAFARI_IMAGES["pkg_northern_circuit_luxury"],
    CURATED_SAFARI_IMAGES["pkg_bwindi_gorilla_classic"],
    CURATED_SAFARI_IMAGES["pkg_volcanoes_luxury"],
    CURATED_SAFARI_IMAGES["pkg_mount_elgon_sipi"],
    CURATED_SAFARI_IMAGES["pkg_rwenzori_margherita"],
    CURATED_SAFARI_IMAGES["pkg_masai_mara_classic"],
    CURATED_SAFARI_IMAGES["pkg_serengeti_classic"],
    CURATED_SAFARI_IMAGES["pkg_serengeti_budget_camping"],
    CURATED_SAFARI_IMAGES["pkg_uganda_primate_luxury"],
    CURATED_SAFARI_IMAGES["pkg_masai_mara_luxury"],
    CURATED_SAFARI_IMAGES["pkg_jinja_nile_rafting"],
    CURATED_SAFARI_IMAGES["pkg_zanzibar_beach"],
)


def _stable_index(seed: str, mod: int) -> int:
    digest = hashlib.sha256(seed.encode("utf-8")).digest()
    return int.from_bytes(digest[:4], "big") % max(mod, 1)


def curated_package_photo_url(
    package: Mapping[str, Any] | None = None,
    *,
    package_id: str = "",
    name: str = "",
    parks: Sequence[str] = (),
    country: str = "",
) -> str:
    """Return a curated East African photography URL for a safari package."""
    pkg = package or {}
    pid = str(pkg.get("id") or pkg.get("package_id") or package_id or "").strip()
    if pid in _EXCLUSIVE_PACKAGE_IMAGES:
        return _EXCLUSIVE_PACKAGE_IMAGES[pid]
    pname = str(pkg.get("name") or name or "")
    pparks = " ".join(str(p) for p in (pkg.get("parks") or parks or ()))
    pcountry = str(pkg.get("country") or country or "")
    haystack = f"{pid} {pname} {pparks} {pcountry}".lower()

    if any(k in haystack for k in ("zanzibar", "pemba", "mafia", "beach", "coast", "diani", "mombasa")):
        return CURATED_SAFARI_IMAGES["pkg_zanzibar_beach"]
    if any(k in haystack for k in ("elgon", "sipi", "mbale", "wagagai", "caldera")):
        return CURATED_SAFARI_IMAGES["pkg_mount_elgon_sipi"]
    if any(k in haystack for k in ("rwenzori", "margherita", "bujuku", "elena", "glacier")):
        return CURATED_SAFARI_IMAGES["pkg_rwenzori_margherita"]
    if any(k in haystack for k in ("kilimanjaro", "kenya mountain", "summit", "peaks", "alpine")):
        return CURATED_SAFARI_IMAGES["summit"]
    if any(k in haystack for k in ("nile", "jinja", "raft", "itanda", "bujagali", "murchison", "falls")):
        return CURATED_SAFARI_IMAGES["pkg_jinja_nile_rafting"]
    if any(k in haystack for k in ("volcanoes", "virunga", "rwanda", "bisate")):
        return CURATED_SAFARI_IMAGES["pkg_volcanoes_luxury"]
    if any(k in haystack for k in ("bwindi", "mgahinga", "gorilla")):
        if "luxury" in haystack or "primate" in haystack:
            return CURATED_SAFARI_IMAGES["pkg_uganda_primate_luxury"]
        return CURATED_SAFARI_IMAGES["pkg_bwindi_gorilla_classic"]
    if any(k in haystack for k in ("bunyonyi", "kigezi", "queen elizabeth", "kibale", "chimpanzee", "chimp", "crater", "arusha")):
        return CURATED_SAFARI_IMAGES["pkg_uganda_primate_luxury"]
    if any(k in haystack for k in ("mara", "masai", "maasai")):
        return CURATED_SAFARI_IMAGES["pkg_masai_mara_luxury"] if "luxury" in haystack or "balloon" in haystack else CURATED_SAFARI_IMAGES["pkg_masai_mara_classic"]
    if any(k in haystack for k in ("serengeti", "migration", "ndutu", "grumeti")):
        if "northern" in haystack or "migration" in haystack or "luxury" in haystack:
            return CURATED_SAFARI_IMAGES["pkg_northern_circuit_luxury"]
        if "budget" in haystack or "camping" in haystack:
            return CURATED_SAFARI_IMAGES["pkg_serengeti_budget_camping"]
        return CURATED_SAFARI_IMAGES["pkg_serengeti_classic"]
    if any(k in haystack for k in ("ngorongoro", "tarangire", "amboseli", "tsavo", "samburu", "elephant")):
        return CURATED_SAFARI_IMAGES["pkg_northern_circuit_luxury"]
    if any(k in haystack for k in ("uganda", "rwanda")):
        return CURATED_SAFARI_IMAGES["pkg_bwindi_gorilla_classic"]
    if any(k in haystack for k in ("kenya", "tanzania")):
        return CURATED_SAFARI_IMAGES["pkg_serengeti_classic"]

    seed = pid or pname or haystack or "safari"
    return _FALLBACK_PACKAGE_POOL[_stable_index(seed, len(_FALLBACK_PACKAGE_POOL))]


def curated_lodge_photo_url(
    lodge_name: str,
    park: str = "",
    index: int = 0,
    exclude: set[str] | None = None,
) -> str:
    """Return a curated photography URL for a lodge card in 'Where you'll stay'."""
    haystack = f"{lodge_name} {park}".lower()
    if any(k in haystack for k in ("mihingo", "mburo")):
        base_idx = 0
    elif any(k in haystack for k in ("bwindi", "rushaga", "buhoma", "nkuringo", "gorillas villa", "sanctuary forest")):
        base_idx = 1
    elif any(k in haystack for k in ("volcanoes", "bisate", "virunga", "rwanda", "kinigi")):
        base_idx = 2
    elif any(k in haystack for k in ("bujagali", "explorers", "jinja", "nile")):
        base_idx = 3
    elif any(k in haystack for k in ("kazinga", "mweya", "queen elizabeth")):
        base_idx = 10
    elif any(k in haystack for k in ("sipi", "elgon")):
        base_idx = 11
    elif any(k in haystack for k in ("mbale", "wanale")):
        base_idx = 12
    elif any(k in haystack for k in ("lobelia", "john matte", "bigo", "nyabitaba")):
        base_idx = 8
    elif any(k in haystack for k in ("bujuku", "elena", "rwenzori", "nyakalengija")):
        base_idx = 9
    elif any(k in haystack for k in ("zanzibar", "beach", "stone town", "nungwi", "kendwa", "paje")):
        base_idx = 16
    elif any(k in haystack for k in ("bunyonyi", "entebbe", "victoria")):
        base_idx = 5
    elif any(k in haystack for k in ("kibale", "fort portal", "crater", "ngorongoro", "arusha", "manyara")):
        base_idx = 6
    elif any(k in haystack for k in ("tarangire", "amboseli")):
        base_idx = 14
    elif any(k in haystack for k in ("mara", "serengeti", "ol pejeta", "laikipia")):
        base_idx = 4
    else:
        base_idx = _stable_index(f"{lodge_name}:{park}", len(_LODGE_PHOTO_POOL))

    blocked = exclude or set()
    pool_len = len(_LODGE_PHOTO_POOL)
    start = (base_idx + max(0, int(index))) % pool_len
    for offset in range(pool_len):
        candidate = _LODGE_PHOTO_POOL[(start + offset) % pool_len]
        if candidate not in blocked:
            return candidate
    for candidate in _LODGE_PHOTO_POOL:
        if candidate not in blocked:
            return candidate
    for candidate in CURATED_SAFARI_IMAGES.values():
        if candidate not in blocked and not candidate.startswith("/client/landing/pkg-"):
            return candidate
    return _LODGE_PHOTO_POOL[start]


__all__ = [
    "CURATED_SAFARI_IMAGES",
    "curated_lodge_photo_url",
    "curated_package_photo_url",
]
