from __future__ import annotations

import pytest

from app.visual_surfaces import (
    VisualSurface,
    allowed_visual_surfaces,
    resolve_case_image_base,
    resolve_visual_surface,
    validate_media_surface,
    validate_visual_surface,
)


def asset(**overrides):
    row = {
        "id": "asset",
        "entity_type": "package",
        "entity_id": "package",
        "asset_kind": "hero",
        "usage": None,
        "storage_url": "https://example.test/image.jpg",
        "sort_order": 0,
        "is_active": True,
        "alt_text": "A safari",
    }
    row.update(overrides)
    return row


def test_registry_is_closed_and_excludes_code_owned_treatments() -> None:
    assert "proposal_hero" in allowed_visual_surfaces("package")
    assert "poi_primary" in allowed_visual_surfaces("point_of_interest")
    assert "scrim" not in allowed_visual_surfaces("package")
    with pytest.raises(ValueError, match="usage must be one of"):
        validate_visual_surface("email_gradient")
    with pytest.raises(ValueError, match="not valid"):
        validate_media_surface("package", "poi_primary")


def test_explicit_usage_wins_before_legacy_kind_and_sort_order() -> None:
    resolved = resolve_visual_surface(
        VisualSurface.PACKAGE_HERO,
        [
            asset(id="legacy", sort_order=0),
            asset(id="explicit", usage="package_hero", sort_order=99),
        ],
        entity_ids=["package"],
    )
    assert resolved.media_id == "explicit"


def test_resolver_respects_entity_surface_and_current_day_precedence() -> None:
    assets = [
        asset(id="company", entity_type="company", entity_id="company", usage="proposal_hero"),
        asset(id="package", usage="proposal_hero"),
        asset(id="lodge", entity_type="lodge", entity_id="lodge", usage="proposal_hero"),
        asset(id="poi", entity_type="point_of_interest", entity_id="poi", usage="poi_primary"),
    ]
    resolved = resolve_case_image_base(
        VisualSurface.PROPOSAL_HERO,
        assets,
        current_lodge_id="lodge",
        package_id="package",
        company_id="company",
    )
    assert resolved.media_id == "lodge"
    assert resolve_visual_surface(VisualSurface.PROPOSAL_HERO, [assets[-1]]).url is None


def test_proposal_and_trip_brief_allow_generic_legacy_hero_fallback() -> None:
    legacy = asset(id="legacy-package", usage=None)
    assert resolve_visual_surface(VisualSurface.PROPOSAL_HERO, [legacy]).media_id == "legacy-package"
    assert resolve_visual_surface(VisualSurface.TRIP_BRIEF_HERO, [legacy]).media_id == "legacy-package"
