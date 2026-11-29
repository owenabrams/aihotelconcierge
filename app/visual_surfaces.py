"""Closed image registry and deterministic visual-surface resolution.

Only entries in :data:`IMAGE_CONFIGURABLE_SURFACES` may be supplied by
operator or client media. Decorative scrims, blooms, controls, status colours,
and fallback gradients intentionally stay in templates/CSS.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any


class VisualSurface(StrEnum):
    """Named image bases that may be configured with a media asset."""

    PACKAGE_HERO = "package_hero"
    PACKAGE_COVER = "package_cover"
    PROPOSAL_HERO = "proposal_hero"
    TRIP_BRIEF_HERO = "trip_brief_hero"
    LODGE_HERO = "lodge_hero"
    COMPANY_HERO = "company_hero"
    POI_PRIMARY = "poi_primary"
    POI_GALLERY = "poi_gallery"
    SIGHTING_PRIMARY = "sighting_primary"
    SIGHTING_GALLERY = "sighting_gallery"
    MEMOIR_COVER = "memoir_cover"
    MOMENT_PLAYER = "moment_player"
    CLIENT_STORY = "client_story"
    INSTAGRAM_EXPORT = "instagram_export"


IMAGE_CONFIGURABLE_SURFACES = frozenset(surface.value for surface in VisualSurface)
"""The complete, deliberately closed allowlist of image-configurable surfaces."""

# An asset is allowed to drive only the entity/surface combinations below.  Do
# not add technical/status/email surfaces here: those remain code-owned CSS.
_ALLOWED_ENTITIES: dict[str, frozenset[str]] = {
    VisualSurface.PACKAGE_HERO: frozenset({"package"}),
    VisualSurface.PACKAGE_COVER: frozenset({"package"}),
    VisualSurface.PROPOSAL_HERO: frozenset({"package", "company", "lodge"}),
    VisualSurface.TRIP_BRIEF_HERO: frozenset({"package", "company", "lodge"}),
    VisualSurface.LODGE_HERO: frozenset({"lodge"}),
    VisualSurface.COMPANY_HERO: frozenset({"company"}),
    VisualSurface.POI_PRIMARY: frozenset({"point_of_interest"}),
    VisualSurface.POI_GALLERY: frozenset({"point_of_interest"}),
    VisualSurface.SIGHTING_PRIMARY: frozenset({"sighting"}),
    VisualSurface.SIGHTING_GALLERY: frozenset({"sighting"}),
    VisualSurface.MEMOIR_COVER: frozenset({"sighting"}),
    VisualSurface.MOMENT_PLAYER: frozenset({"sighting"}),
    VisualSurface.CLIENT_STORY: frozenset({"sighting"}),
    VisualSurface.INSTAGRAM_EXPORT: frozenset({"sighting"}),
}

# Exact usage wins. These legacy kind aliases are read-only compatibility for
# media created before usage was introduced; writers always send a surface.
_LEGACY_KIND_SURFACE: dict[tuple[str, str], str] = {
    ("package", "hero"): VisualSurface.PACKAGE_HERO,
    ("lodge", "hero"): VisualSurface.LODGE_HERO,
    ("point_of_interest", "hero"): VisualSurface.POI_PRIMARY,
    ("point_of_interest", "gallery"): VisualSurface.POI_GALLERY,
    ("company", "logo"): VisualSurface.COMPANY_HERO,
    ("sighting", "hero"): VisualSurface.SIGHTING_PRIMARY,
    ("sighting", "gallery"): VisualSurface.SIGHTING_GALLERY,
}


@dataclass(frozen=True)
class ResolvedVisual:
    """The selected image base, or ``None`` when CSS fallback must render."""

    surface: str
    url: str | None
    media_id: str | None = None
    alt_text: str | None = None


def validate_visual_surface(value: str) -> str:
    """Validate an operator-provided surface name without accepting aliases."""
    if value not in IMAGE_CONFIGURABLE_SURFACES:
        allowed = ", ".join(sorted(IMAGE_CONFIGURABLE_SURFACES))
        raise ValueError(f"usage must be one of: {allowed}")
    return value


def allowed_visual_surfaces(entity_type: str) -> frozenset[str]:
    """Return the closed image-surface choices for one supported entity type."""
    return frozenset(
        surface for surface, entities in _ALLOWED_ENTITIES.items() if entity_type in entities
    )


def validate_media_surface(entity_type: str, usage: str | None) -> str | None:
    """Validate an explicit media usage for its target entity.

    ``None`` is retained for historical generic hero/logo rows. New callers
    should always send a value selected from :func:`allowed_visual_surfaces`.
    """
    if usage is None:
        return None
    surface = validate_visual_surface(usage)
    if entity_type not in _ALLOWED_ENTITIES[surface]:
        raise ValueError(f"usage {surface!r} is not valid for {entity_type!r} media")
    return surface


def _value(asset: Mapping[str, Any] | Any, field: str, default: Any = None) -> Any:
    if isinstance(asset, Mapping):
        return asset.get(field, default)
    return getattr(asset, field, default)


def asset_surface(asset: Mapping[str, Any] | Any) -> str | None:
    """Return an asset's registered surface, with legacy read compatibility."""
    usage = _value(asset, "usage")
    if usage in IMAGE_CONFIGURABLE_SURFACES:
        return usage
    return _LEGACY_KIND_SURFACE.get((_value(asset, "entity_type"), _value(asset, "asset_kind")))


def resolve_visual_surface(
    surface: str | VisualSurface,
    assets: Iterable[Mapping[str, Any] | Any],
    *,
    entity_ids: Iterable[str] | None = None,
) -> ResolvedVisual:
    """Resolve one closed surface from active assets in deterministic order.

    Exact ``usage`` matches sort before legacy kind compatibility, then lower
    ``sort_order`` and id. ``entity_ids`` may encode caller precedence (for
    example current lodge, then package, then company); the first entity in the
    sequence wins before per-asset ordering is considered.
    """
    surface_value = validate_visual_surface(str(surface))
    allowed_entities = _ALLOWED_ENTITIES[surface_value]
    requested_ids = list(entity_ids or [])
    priority = {entity_id: index for index, entity_id in enumerate(requested_ids)}
    candidates: list[tuple[int, int, int, str, Mapping[str, Any] | Any]] = []
    for asset in assets:
        if not _value(asset, "is_active", True):
            continue
        entity_type = _value(asset, "entity_type")
        entity_id = _value(asset, "entity_id")
        if entity_type not in allowed_entities:
            continue
        if requested_ids and entity_id not in priority:
            continue
        resolved = asset_surface(asset)
        # The named surface is preferred; a generic entity hero is the
        # documented compatibility fallback for proposal/trip-stage bases.
        # It is deliberately not a fallback for POI/sighting galleries.
        generic_surface = {
            "package": VisualSurface.PACKAGE_HERO.value,
            "lodge": VisualSurface.LODGE_HERO.value,
            "company": VisualSurface.COMPANY_HERO.value,
        }.get(entity_type)
        proposal_surfaces = {
            VisualSurface.PROPOSAL_HERO.value,
            VisualSurface.TRIP_BRIEF_HERO.value,
        }
        package_fallback_surfaces = {
            VisualSurface.PROPOSAL_HERO.value,
            VisualSurface.PACKAGE_COVER.value,
        }
        if resolved != surface_value and not (
            (surface_value in proposal_surfaces and resolved == generic_surface)
            or (
                surface_value == VisualSurface.PACKAGE_HERO.value
                and entity_type == "package"
                and resolved in package_fallback_surfaces
            )
        ):
            continue
        exact_usage = _value(asset, "usage") == surface_value
        candidates.append(
            (
                priority.get(entity_id, 0),
                0 if exact_usage else 1,
                int(_value(asset, "sort_order", 0) or 0),
                str(_value(asset, "id", "")),
                asset,
            )
        )
    if not candidates:
        return ResolvedVisual(surface=surface_value, url=None)
    asset = min(candidates)[4]
    return ResolvedVisual(
        surface=surface_value,
        url=_value(asset, "storage_url"),
        media_id=_value(asset, "id"),
        alt_text=_value(asset, "alt_text"),
    )


def resolve_case_image_base(
    surface: str | VisualSurface,
    assets: Iterable[Mapping[str, Any] | Any],
    *,
    current_lodge_id: str | None = None,
    package_id: str | None = None,
    company_id: str | None = None,
) -> ResolvedVisual:
    """Resolve case imagery with explicit current-day/lodge precedence.

    Current-day lodge media has priority, followed by the booked package and
    finally company media. Proposal/package surfaces remain package-first;
    callers without a current-day lodge get package then company naturally.
    """
    ids = [value for value in (current_lodge_id, package_id, company_id) if value]
    return resolve_visual_surface(surface, assets, entity_ids=ids)


__all__ = [
    "IMAGE_CONFIGURABLE_SURFACES",
    "ResolvedVisual",
    "VisualSurface",
    "allowed_visual_surfaces",
    "asset_surface",
    "resolve_case_image_base",
    "resolve_visual_surface",
    "validate_media_surface",
    "validate_visual_surface",
]
