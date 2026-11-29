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
"""Park/region -> country lookup (answers "which country is this safari/lodge in").

Before this module existed, neither `TourPackageORM` nor `LodgeORM` had a
`country` column — only `parks` (park/region names like "Serengeti", "Masai
Mara"). The only place a country was informally encoded was a 2-letter prefix
baked into catalogue package ids (e.g. ``"tz-serengeti-budget-camping-6d"``),
which is a naming convention only, not a real/queryable schema field, and is
never parsed anywhere in code.

The real fix is two-part:

1. `TourPackageORM.country` / `LodgeORM.country` are now first-class, nullable,
   admin-editable columns (Alembic-free MVP: added via a lightweight
   `ALTER TABLE ... ADD COLUMN` in `app/db.py::create_all_tables`, then
   backfilled for the seeded catalogue rows in `app/db.py::seed_catalogue_from_json`
   using this module's lookup, keyed by each package's/lodge's own
   ``parks``/``park`` field).
2. This module is the deterministic, explicit park -> country map used to
   backfill/derive a country whenever an explicit one isn't set — e.g. legacy
   rows, or anywhere in the codebase that only has a park name on hand (never
   the id-prefix convention).

Extend `_PARK_COUNTRY` whenever a new park is added to the catalogue; a park
missing here (and with no explicit `country` set on its package/lodge row)
resolves to `None` rather than guessing.
"""

from __future__ import annotations

# Keyed by lowercased park/region name exactly as it appears in
# `TourPackageORM.parks` / `LodgeORM.park` / `tour_catalogue.json`. Zanzibar is
# politically part of Tanzania (a semi-autonomous archipelago region of it),
# so "zanzibar coast" maps to Tanzania here even though the catalogue's
# informal id-prefix convention uses a separate, non-ISO "zz-" prefix for it.
_PARK_COUNTRY: dict[str, str] = {
    "serengeti": "Tanzania",
    "ngorongoro crater": "Tanzania",
    "lake manyara": "Tanzania",
    "tarangire": "Tanzania",
    "zanzibar coast": "Tanzania",
    "masai mara": "Kenya",
    "lake naivasha": "Kenya",
    "amboseli": "Kenya",
    "bwindi impenetrable forest": "Uganda",
    "lake mburo": "Uganda",
    "queen elizabeth national park": "Uganda",
    "lake bunyonyi": "Uganda",
    "upper victoria nile reserve": "Uganda",
    "jinja & victoria nile": "Uganda",
    "rwenzori mountains national park": "Uganda",
    "mount elgon national park": "Uganda",
    "arusha national park": "Tanzania",
    "ngorongoro conservation area": "Tanzania",
    "volcanoes national park": "Rwanda",
}


def country_for_park(park: str | None) -> str | None:
    """Return the country a single park/region name is in, or `None` if unknown."""
    if not park:
        return None
    return _PARK_COUNTRY.get(park.strip().lower())


def country_for_parks(parks: list[str] | None) -> str | None:
    """Return the country for a package's `parks` list.

    Uses the FIRST park in the list that resolves to a known country (a
    package's parks are ordered itinerary-first, so this is the country the
    trip primarily starts in). Returns `None` if no park in the list is
    recognized, rather than guessing.
    """
    for park in parks or []:
        country = country_for_park(park)
        if country is not None:
            return country
    return None


# Approximate park/region center coordinates (WGS84), used only as a display
# fallback for the memoir route map (`app/memoir.py::_build_route_waypoints`)
# when a `LodgeORM` row has no explicit `location_lat`/`location_lng` — which
# is the case for every lodge seeded from `tour_catalogue.json` today (the
# JSON has no coordinates; `app/db.py::seed_catalogue_from_json` leaves
# `location_lat`/`location_lng` unset). These are not precise lodge
# locations, just a park-level anchor good enough for a keepsake route map at
# print resolution — an admin-entered per-lodge coordinate always takes
# priority when present. Keyed identically to `_PARK_COUNTRY` above.
_PARK_CENTER: dict[str, tuple[float, float]] = {
    "serengeti": (-2.3333, 34.8333),
    "ngorongoro crater": (-3.2000, 35.5000),
    "lake manyara": (-3.6000, 35.8167),
    "tarangire": (-3.8300, 35.9500),
    "zanzibar coast": (-6.1357, 39.3621),
    "masai mara": (-1.5000, 35.1500),
    "lake naivasha": (-0.7167, 36.3500),
    "amboseli": (-2.6500, 37.2667),
    "bwindi impenetrable forest": (-1.0330, 29.6670),
    "lake mburo": (-0.6333, 30.9500),
    "queen elizabeth national park": (-0.2000, 30.0000),
    "lake bunyonyi": (-1.2850, 29.9850),
    "upper victoria nile reserve": (0.5427, 33.0896),
    "jinja & victoria nile": (0.5427, 33.0896),
    "rwenzori mountains national park": (0.3750, 29.9150),
    "mount elgon national park": (1.1820, 34.5120),
    "arusha national park": (-3.3670, 36.6830),
    "ngorongoro conservation area": (-3.2160, 35.5340),
    "volcanoes national park": (-1.4833, 29.5000),
}


def park_center(park: str | None) -> tuple[float, float] | None:
    """Return an approximate ``(lat, lng)`` center for a park/region name.

    Returns `None` when the park is unrecognized, so callers can skip the
    waypoint rather than guessing a location.
    """
    if not park:
        return None
    return _PARK_CENTER.get(park.strip().lower())


__all__ = ["country_for_park", "country_for_parks", "park_center"]
