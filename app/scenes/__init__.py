"""Authored replay scenes (plan Task 16): Nepal-style shot direction.

The director here produces renderer-neutral, private shot records for the
journey replay. It is deliberately a pure function of the privacy-filtered
story read model so that the same authored shot list is deterministic and
never introduces a coordinate that was not already redacted upstream.
"""

from __future__ import annotations

from app.scenes.director import (
    SHOT_KINDS,
    TRANSITIONS,
    AuthoredShot,
    direct_shots,
)

__all__ = ["SHOT_KINDS", "TRANSITIONS", "AuthoredShot", "direct_shots"]
