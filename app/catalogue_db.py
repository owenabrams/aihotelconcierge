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
"""DB-to-dict catalogue bridge — reads the admin ORM tables and returns the
exact catalogue dict shape the existing agent tool chain consumes.

`app/tools/package_matcher.py` and `app/tools/catalogue_tools.py` were written
against the static `app/profiles/tour_catalogue.json` file and operate on plain
dicts (``{"packages": [...], "policy": {...}, "currency": "USD"}`` with the
package dict shape documented below). This module is the read-side bridge that
reconstructs that same shape from the multi-company admin tables
(``TourPackageORM`` / ``PackageLodgeORM`` / ``LodgeORM``) so the tools can be
re-pointed at the database with no changes to their dict-consuming logic.

No pydantic models are produced here — the package dicts are built by hand to
match the JSON catalogue field-for-field so they remain drop-in replacements.

Package dict shape (matches ``tour_catalogue.json`` exactly):

    {
        "id": str,
        "name": str,
        "tier": str,
        "duration_days": int,
        "parks": list[str],
        "lodges": [
            {
                "id": str,
                "name": str,
                "nights": int,
                "park": str,
                "hero_image_url": str | None,
            },
            ...,
        ],
        "price_usd": float,
        "price_basis": str,
        "seasonal_multipliers": dict[str, float],
        "includes": list[str],
        "excludes": list[str],
        "best_months": list[str],
        "maps_places": dict | None,
        "availability": {"default_slots_per_month": int},
        "pre_departure_checklist_extras": list[dict],
        "hero_image_url": str | None,
    }
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.admin_models import (
    LodgeORM,
    MediaAssetORM,
    PackageItineraryDayORM,
    PackageLodgeORM,
    PackageTransportORM,
    TourPackageORM,
    TransportLegORM,
)
from app.settings import get_settings
from app.visual_surfaces import VisualSurface, resolve_visual_surface

# Single source of truth for the catalogue currency. The JSON catalogue is
# USD-denominated and the admin schema stores per-package ``price_usd``; no
# per-company currency override exists yet (Stream B / Task 13), so this is a
# constant until then.
_CATALOGUE_CURRENCY = "USD"


def _build_package_dict(
    row: TourPackageORM,
    lodges: list[dict[str, Any]],
    itinerary: list[dict[str, Any]] | None = None,
    hero_image_url: str | None = None,
) -> dict[str, Any]:
    """Build the client-facing package dict from a ``TourPackageORM`` row.

    ``lodges`` is the already-sorted list of ``{id, name, nights, park}`` dicts
    for this package (see ``_fetch_lodges_by_package``). ``hero_image_url`` is
    the ``storage_url`` of the first active ``hero`` media asset for the package
    (see ``_fetch_hero_images_by_package``), or ``None`` when no hero media
    exists — the downstream portals keep their gradient-placeholder fallback.
    JSON columns are defensively coerced to their expected container types so a
    NULL stored in a NOT-NULL-default column (e.g. via a raw SQL insert in tests)
    cannot surface as ``None`` where the tool chain expects a list/dict.
    """
    return {
        "id": row.id,
        "company_id": row.company_id,
        "name": row.name,
        "tier": row.tier,
        "duration_days": row.duration_days,
        "itinerary_status": row.itinerary_status or "needs_review",
        "itinerary_revision": row.itinerary_revision,
        "published_at": row.published_at,
        "itinerary": itinerary or [],
        "parks": list(row.parks or []),
        "country": row.country,
        "lodges": lodges,
        "price_usd": float(row.price_usd),
        "price_basis": row.price_basis,
        "seasonal_multipliers": dict(row.seasonal_multipliers or {}),
        "includes": list(row.includes or []),
        "excludes": list(row.excludes or []),
        "best_months": list(row.best_months or []),
        "maps_places": row.maps_places,
        "availability": {"default_slots_per_month": row.default_slots_per_month},
        "pre_departure_checklist_extras": list(row.pre_departure_checklist_extras or []),
        "hero_image_url": hero_image_url,
    }


async def _fetch_itinerary_by_package(
    package_ids: list[str], session: AsyncSession
) -> dict[str, list[dict[str, Any]]]:
    """Return exact authored days, preserving repeated lodge assignments."""
    if not package_ids:
        return {}
    result = await session.execute(
        select(
            PackageItineraryDayORM,
            LodgeORM.name,
            LodgeORM.location_lat,
            LodgeORM.location_lng,
        )
        .outerjoin(LodgeORM, LodgeORM.id == PackageItineraryDayORM.lodge_id)
        .where(PackageItineraryDayORM.package_id.in_(package_ids))
        .order_by(
            PackageItineraryDayORM.package_id,
            PackageItineraryDayORM.sort_order,
            PackageItineraryDayORM.id,
        )
    )
    days: dict[str, list[dict[str, Any]]] = {}
    for day, lodge_name, lodge_lat, lodge_lng in result.all():
        days.setdefault(day.package_id, []).append(
            {
                "day_number": day.day_number,
                "sort_order": day.sort_order,
                "headline": day.headline,
                "location": day.location,
                "description": day.description,
                "lodge_id": day.lodge_id,
                "lodge_name": lodge_name,
                "lodge_lat": lodge_lat,
                "lodge_lng": lodge_lng,
                "meals": list(day.meals or []),
            }
        )
    return days


async def _fetch_lodges_by_package(
    package_ids: list[str], session: AsyncSession
) -> dict[str, list[dict[str, Any]]]:
    """Return ``{package_id: [lodge_dict, ...]}`` for the given package ids.

    Joins ``PackageLodgeORM`` to ``LodgeORM`` to pull each lodge's name/park
    alongside the per-package night count. Within a package, lodges are ordered
    by ``sort_order`` (then ``lodge_id`` as a stable tiebreaker) so the
    itinerary reads in the same order the admin portal authored it. Packages
    with no lodge rows map to an empty list.

    Each lodge dict also carries ``hero_image_url`` — the ``storage_url`` of
    the lodge's first active ``hero`` media asset (entity_type="lodge"), or
    ``None`` when the lodge has no hero media — batch-fetched via
    ``_fetch_hero_images_by_entity`` so this stays a single extra query
    regardless of how many lodges are involved (no N+1). This lets
    proposal-rendering (``app/tools/proposal_generator.py::_build_itinerary``)
    show a real lodge photo on the "Where you'll stay" cards instead of the
    CSS gradient placeholder, once a hero image is uploaded.
    """
    if not package_ids:
        return {}
    result = await session.execute(
        select(PackageLodgeORM, LodgeORM)
        .join(LodgeORM, LodgeORM.id == PackageLodgeORM.lodge_id)
        .where(
            PackageLodgeORM.package_id.in_(package_ids),
            LodgeORM.is_active.is_(True),
        )
        .order_by(
            PackageLodgeORM.package_id,
            PackageLodgeORM.sort_order,
            PackageLodgeORM.lodge_id,
        )
    )
    rows = result.all()
    lodge_ids = sorted({lodge.id for _pl, lodge in rows})
    lodge_heroes = await _fetch_hero_images_by_entity("lodge", lodge_ids, session)
    lodges_by_package: dict[str, list[dict[str, Any]]] = {}
    for pl, lodge in rows:
        lodges_by_package.setdefault(pl.package_id, []).append(
            {
                "id": lodge.id,
                "name": lodge.name,
                "nights": pl.nights,
                "park": lodge.park,
                "lat": lodge.location_lat,
                "lng": lodge.location_lng,
                "hero_image_url": lodge_heroes.get(lodge.id),
            }
        )
    return lodges_by_package


def _media_asset_dict(row: MediaAssetORM) -> dict[str, Any]:
    """Build a dict of all media asset fields from a ``MediaAssetORM`` row.

    Shared by the admin media routes and the catalogue bridge so the admin and
    client-facing views of a media asset are field-for-field identical — the same
    sharing contract as ``_transport_leg_dict``.
    """
    payload = {
        "id": row.id,
        "company_id": row.company_id,
        "entity_type": row.entity_type,
        "entity_id": row.entity_id,
        "asset_kind": row.asset_kind,
        "usage": getattr(row, "usage", None),
        "storage_url": row.storage_url,
        "alt_text": row.alt_text,
        "sort_order": row.sort_order,
        "is_active": row.is_active,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
    }
    # Pre-additive ORM-shaped records do not carry a case link at all.
    if hasattr(row, "case_id"):
        payload["case_id"] = row.case_id
    return payload


async def _fetch_media_by_entity(
    entity_type: str, entity_id: str, session: AsyncSession
) -> list[dict[str, Any]]:
    """Return the active media asset dicts for ``(entity_type, entity_id)``.

    Ordered by ``sort_order`` (then ``id``) so the admin portal's gallery reads
    in the order the operator authored it. Only active rows are returned — the
    catalogue / admin-list views never surface a soft-deleted asset. Used by the
    admin media routes to populate the PackageEdit / LodgeEdit / CompanySettings
    thumbnail grids.
    """
    result = await session.execute(
        select(MediaAssetORM)
        .where(
            MediaAssetORM.entity_type == entity_type,
            MediaAssetORM.entity_id == entity_id,
            MediaAssetORM.is_active.is_(True),
        )
        .order_by(MediaAssetORM.sort_order, MediaAssetORM.id)
    )
    return [_media_asset_dict(row) for row in result.scalars()]


async def _fetch_hero_images_by_entity(
    entity_type: str,
    entity_ids: list[str],
    session: AsyncSession,
    asset_kind: str | None = None,
) -> dict[str, str | None]:
    """Return ``{entity_id: hero_url}`` for the given ids of ``entity_type``.

    The hero URL is the ``storage_url`` of the first active matching media
    asset for each entity (ordered by ``sort_order`` then ``id``); entities
    with no matching media map to ``None`` so the caller keeps its
    gradient-placeholder fallback. Batched in a single query (no N+1),
    mirroring ``_fetch_lodges_by_package``. Generalizes the package-only
    ``_fetch_hero_images_by_package`` (its original name/signature, kept as a
    thin wrapper below for call-site clarity) so lodges, points of interest,
    and companies can reuse the exact same batched-lookup contract.

    ``asset_kind`` defaults to ``"hero"`` for package/lodge/point_of_interest.
    Companies upload their logo under ``asset_kind="logo"`` (see
    ``CompanySettings.tsx``'s ``<MediaPicker kinds={["logo"]} .../>``), so
    every company call site must pass ``asset_kind="logo"`` explicitly --
    a company entity will never have a ``"hero"``-kind asset to find.
    """
    if not entity_ids:
        return {}
    kind = asset_kind or "hero"
    result = await session.execute(
        select(MediaAssetORM)
        .where(
            MediaAssetORM.entity_type == entity_type,
            MediaAssetORM.entity_id.in_(entity_ids),
            MediaAssetORM.is_active.is_(True),
        )
        .order_by(MediaAssetORM.entity_id, MediaAssetORM.sort_order, MediaAssetORM.id)
    )
    surface_by_target = {
        ("package", "hero"): VisualSurface.PACKAGE_HERO,
        ("lodge", "hero"): VisualSurface.LODGE_HERO,
        ("point_of_interest", "hero"): VisualSurface.POI_PRIMARY,
        ("company", "logo"): VisualSurface.COMPANY_HERO,
    }
    surface = surface_by_target.get((entity_type, kind))
    rows = list(result.scalars())
    heroes: dict[str, str | None] = {}
    for entity_id in entity_ids:
        scoped = [row for row in rows if row.entity_id == entity_id]
        if surface is not None:
            heroes[entity_id] = resolve_visual_surface(surface, scoped).url
        else:
            heroes[entity_id] = next(
                (row.storage_url for row in scoped if row.asset_kind == kind), None
            )
    return heroes


async def _fetch_hero_images_by_package(
    package_ids: list[str], session: AsyncSession
) -> dict[str, str | None]:
    """Package-scoped convenience wrapper around ``_fetch_hero_images_by_entity``.

    Kept as a separate name (rather than inlining ``entity_type="package"`` at
    every call site) because it is the original, most-used entry point in this
    module and in tests (``tests/integration/test_admin_media.py``).
    """
    return await _fetch_hero_images_by_entity("package", package_ids, session)


def _transport_leg_dict(row: TransportLegORM) -> dict[str, Any]:
    """Build a dict of all transport leg fields from a ``TransportLegORM`` row.

    Shared by the admin transport routes and ``_fetch_transports_by_package`` so
    the admin and catalogue views of a leg are field-for-field identical.
    ``duration_hours`` is nullable, so it is returned as-is (float or None)
    rather than coerced through ``float()``.
    """
    return {
        "id": row.id,
        "company_id": row.company_id,
        "from_lodge_id": row.from_lodge_id,
        "to_lodge_id": row.to_lodge_id,
        "from_park": row.from_park,
        "to_park": row.to_park,
        "type": row.type,
        "duration_hours": row.duration_hours,
        "notes": row.notes,
        "is_active": row.is_active,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
    }


async def _fetch_transports_by_package(
    package_id: str, session: AsyncSession
) -> list[dict[str, Any]]:
    """Return the transport leg dicts for ``package_id``, in itinerary order.

    Joins ``PackageTransportORM`` to ``TransportLegORM`` in a single query (no
    N+1) so each entry carries the full transport leg fields alongside the
    per-package ``sort_order`` and ``package_id``. Legs are ordered by
    ``sort_order`` (then ``transport_leg_id`` as a stable tiebreaker) so the
    itinerary reads in the order the admin portal authored it — the same
    ordering contract as ``_fetch_lodges_by_package``.
    """
    result = await session.execute(
        select(PackageTransportORM, TransportLegORM)
        .join(
            TransportLegORM, TransportLegORM.id == PackageTransportORM.transport_leg_id
        )
        .where(PackageTransportORM.package_id == package_id)
        .order_by(
            PackageTransportORM.sort_order,
            PackageTransportORM.transport_leg_id,
        )
    )
    transports: list[dict[str, Any]] = []
    for pt, leg in result.all():
        entry = _transport_leg_dict(leg)
        entry["package_id"] = pt.package_id
        entry["sort_order"] = pt.sort_order
        transports.append(entry)
    return transports


async def get_packages_from_db(company_id: str, session: AsyncSession) -> list[dict[str, Any]]:
    """Return the active packages for ``company_id`` as catalogue-shaped dicts.

    Only ``is_active=True`` packages are returned — this is the client-facing
    catalogue view, mirroring the static JSON file which never contained
    deactivated packages. Ordering is by ``created_at`` (then ``id``) so the
    seeded catalogue order is preserved, keeping ``package_matcher``'s
    catalogue-order tie-breaking behaviour stable once it delegates here.
    """
    result = await session.execute(
        select(TourPackageORM)
        .where(
            TourPackageORM.company_id == company_id,
            TourPackageORM.is_active.is_(True),
            TourPackageORM.itinerary_status == "published",
        )
        .order_by(TourPackageORM.created_at, TourPackageORM.id)
    )
    rows = result.scalars().all()
    package_ids = [row.id for row in rows]
    lodges_by_package = await _fetch_lodges_by_package(package_ids, session)
    itinerary_by_package = await _fetch_itinerary_by_package(package_ids, session)
    heroes_by_package = await _fetch_hero_images_by_package(package_ids, session)
    return [
        _build_package_dict(
            row,
            lodges_by_package.get(row.id, []),
            itinerary=itinerary_by_package.get(row.id, []),
            hero_image_url=heroes_by_package.get(row.id),
        )
        for row in rows
    ]


async def get_discovery_packages_from_db(
    company_id: str, session: AsyncSession
) -> list[dict[str, Any]]:
    """Return active packages that Zuri may show during early discovery.

    This is intentionally separate from ``get_packages_from_db``'s offerable
    projection. Draft and needs-review packages are useful preliminary options,
    but callers must preserve their ``itinerary_status`` and never treat them
    as proposal or booking candidates.
    """
    result = await session.execute(
        select(TourPackageORM)
        .where(
            TourPackageORM.company_id == company_id,
            TourPackageORM.is_active.is_(True),
            TourPackageORM.itinerary_status.in_(("needs_review", "draft", "published")),
        )
        .order_by(TourPackageORM.created_at, TourPackageORM.id)
    )
    rows = result.scalars().all()
    package_ids = [row.id for row in rows]
    lodges_by_package = await _fetch_lodges_by_package(package_ids, session)
    itinerary_by_package = await _fetch_itinerary_by_package(package_ids, session)
    heroes_by_package = await _fetch_hero_images_by_package(package_ids, session)
    return [
        _build_package_dict(
            row,
            lodges_by_package.get(row.id, []),
            itinerary=itinerary_by_package.get(row.id, []),
            hero_image_url=heroes_by_package.get(row.id),
        )
        for row in rows
    ]


async def get_package_from_db(package_id: str, session: AsyncSession) -> dict[str, Any] | None:
    """Return a single package dict by id, or ``None`` if no such row exists.

    Unlike ``get_packages_from_db`` this does **not** filter by ``is_active``:
    a direct lookup by id returns the package regardless of active status, so a
    package already referenced by an in-flight proposal can still be resolved
    for display/pricing even if an admin has since deactivated it. The list /
    catalogue endpoints remain the active-only client-facing view.
    """
    row = await session.get(TourPackageORM, package_id)
    if row is None:
        return None
    lodges_by_package = await _fetch_lodges_by_package([package_id], session)
    itinerary_by_package = await _fetch_itinerary_by_package([package_id], session)
    heroes_by_package = await _fetch_hero_images_by_package([package_id], session)
    return _build_package_dict(
        row,
        lodges_by_package.get(package_id, []),
        itinerary=itinerary_by_package.get(package_id, []),
        hero_image_url=heroes_by_package.get(package_id),
    )


async def load_catalogue_from_db(company_id: str, session: AsyncSession) -> dict[str, Any]:
    """Return the full DB-backed catalogue dict for ``company_id``.

    Shape: ``{"packages": [...], "policy": {...}, "currency": "USD",
    "transports": [...]}`` — the exact top-level shape of
    ``tour_catalogue.json`` (minus ``catalogue_version``, which has no DB
    equivalent) plus a ``transports`` list. The ``policy`` block is sourced from
    ``Settings`` (``DEPOSIT_PCT`` / ``MAX_DISCOUNT_PCT``) until per-company
    policy overrides land in Stream B / Task 13. The ``transports`` list is the
    concatenation, across every active package, of that package's transport legs
    (each a full transport leg dict plus ``package_id`` and ``sort_order``);
    packages with no transport rows contribute nothing.
    """
    packages = await get_packages_from_db(company_id, session)
    transports: list[dict[str, Any]] = []
    for pkg in packages:
        transports.extend(await _fetch_transports_by_package(pkg["id"], session))
    settings = get_settings()
    return {
        "packages": packages,
        "policy": {
            "deposit_pct": settings.DEPOSIT_PCT,
            "max_auto_discount_pct": settings.MAX_DISCOUNT_PCT,
        },
        "currency": _CATALOGUE_CURRENCY,
        "transports": transports,
    }


__all__ = [
    "get_discovery_packages_from_db",
    "get_package_from_db",
    "get_packages_from_db",
    "load_catalogue_from_db",
]
