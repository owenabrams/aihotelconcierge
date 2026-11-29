"""Fail-closed safari story capability evaluation."""

from __future__ import annotations

from types import SimpleNamespace

from app.settings import Settings
from app.story_features import effective_story_capabilities


def _tenant(**overrides: bool | None) -> SimpleNamespace:
    values = {
        "story_experience_enabled": True,
        "memoir_jobs_enabled": True,
        "map_3d_enabled": True,
        "zaabu_post_trip_enabled": True,
        "community_map_enabled": True,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def test_global_defaults_override_enabled_tenant() -> None:
    capabilities = effective_story_capabilities(Settings(), _tenant())

    assert capabilities.as_dict() == {
        "story_experience": False,
        "memoir_jobs": False,
        "immersive_map": False,
        "terrain": False,
        "zaabu_post_trip": False,
        "community_map": False,
    }


def test_each_dependent_capability_requires_its_global_gate() -> None:
    settings = Settings(
        STORY_EXPERIENCE_ENABLED=True,
        MEMOIR_JOBS_ENABLED=True,
        IMMERSIVE_MAP_ENABLED=True,
        IMMERSIVE_MAP_PROVIDERS_ENABLED=True,
        IMMERSIVE_MAP_TERRAIN_ENABLED=True,
    )

    capabilities = effective_story_capabilities(settings, _tenant())

    assert all(capabilities.as_dict().values())


def test_nullable_legacy_flags_are_disabled() -> None:
    settings = Settings(
        STORY_EXPERIENCE_ENABLED=True,
        MEMOIR_JOBS_ENABLED=True,
        IMMERSIVE_MAP_ENABLED=True,
        IMMERSIVE_MAP_PROVIDERS_ENABLED=True,
        IMMERSIVE_MAP_TERRAIN_ENABLED=True,
    )

    capabilities = effective_story_capabilities(
        settings,
        _tenant(
            story_experience_enabled=None,
            memoir_jobs_enabled=None,
            map_3d_enabled=None,
            zaabu_post_trip_enabled=None,
            community_map_enabled=None,
        ),
    )

    assert not any(capabilities.as_dict().values())
