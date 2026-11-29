"""Fail-closed capability evaluation for the safari story release."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Protocol

from app.settings import Settings


class TenantStoryFlags(Protocol):
    """Small structural type shared by ORM rows and focused test fixtures."""

    story_experience_enabled: bool | None
    memoir_jobs_enabled: bool | None
    map_3d_enabled: bool | None
    zaabu_post_trip_enabled: bool | None
    community_map_enabled: bool | None


@dataclass(frozen=True, slots=True)
class StoryCapabilities:
    """Effective, non-secret capabilities safe to return to an authorized UI."""

    story_experience: bool
    memoir_jobs: bool
    immersive_map: bool
    terrain: bool
    zaabu_post_trip: bool
    community_map: bool

    def as_dict(self) -> dict[str, bool]:
        return asdict(self)


def effective_story_capabilities(
    settings: Settings, tenant: TenantStoryFlags
) -> StoryCapabilities:
    """Combine process-wide kills with nullable tenant controls.

    A tenant can opt into a staged capability only after every required global
    admission switch is enabled. Missing legacy values always mean disabled.
    """

    story = bool(
        settings.STORY_EXPERIENCE_ENABLED and tenant.story_experience_enabled
    )
    immersive = bool(
        story
        and settings.IMMERSIVE_MAP_ENABLED
        and settings.IMMERSIVE_MAP_PROVIDERS_ENABLED
        and tenant.map_3d_enabled
    )
    return StoryCapabilities(
        story_experience=story,
        memoir_jobs=bool(
            story and settings.MEMOIR_JOBS_ENABLED and tenant.memoir_jobs_enabled
        ),
        immersive_map=immersive,
        terrain=bool(immersive and settings.IMMERSIVE_MAP_TERRAIN_ENABLED),
        zaabu_post_trip=bool(story and tenant.zaabu_post_trip_enabled),
        community_map=bool(story and tenant.community_map_enabled),
    )


__all__ = ["StoryCapabilities", "TenantStoryFlags", "effective_story_capabilities"]
