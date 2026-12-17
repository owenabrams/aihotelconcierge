"""Gemini AI Journey Flight Director & Physics-Clamped Beat Calibration.

Calibrates every existing and future tourist journey's 3D trail flyover
(altitude AGL while hovering along the trail, dwell altitude on each beat,
look-ahead horizon, pitch, pace multiplier, and camera cue) so every trip
plays with the smooth terrain-hugging hover of Rwenzori while respecting its
unique biome, elevation profile, and leg spacing.
"""

from __future__ import annotations

import asyncio
import json
import logging
import math
import re
from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.adapters.gemini_decision_client import resolve_gemini_decision_api_key
from app.agent_models import get_effective_fast_model_id
from app.embeddings import _has_genai_credentials
from app.story_schema import JourneyStoryItem, JourneyStoryPage
from app.terrain_profile import TerrainArchetype, TerrainProfile

logger = logging.getLogger(__name__)

_DIRECTOR_CACHE: dict[tuple[str, str], "JourneyFlightDirectorPlan"] = {}
_MAX_DIRECTOR_CACHE = 400

_EMOJI_STRIP_RE = re.compile(
    "["
    "\U0001F300-\U0001F5FF"
    "\U0001F600-\U0001F64F"
    "\U0001F680-\U0001F6FF"
    "\U0001F900-\U0001F9FF"
    "\U0001FA70-\U0001FAFF"
    "]+",
    flags=re.UNICODE,
)

_ARCHETYPE_ENVELOPES: dict[TerrainArchetype, dict[str, float]] = {
    "river_gorge": {
        "hover_min": 180.0,
        "hover_max": 520.0,
        "beat_min": 240.0,
        "beat_max": 680.0,
        "look_min": 240.0,
        "look_max": 750.0,
        "default_hover": 270.0,
        "default_beat": 360.0,
        "default_pitch": -25.0,
        "default_look": 400.0,
    },
    "alpine": {
        "hover_min": 320.0,
        "hover_max": 1200.0,
        "beat_min": 420.0,
        "beat_max": 1450.0,
        "look_min": 360.0,
        "look_max": 1100.0,
        "default_hover": 520.0,
        "default_beat": 780.0,
        "default_pitch": -29.0,
        "default_look": 620.0,
    },
    "coastal_lake": {
        "hover_min": 220.0,
        "hover_max": 780.0,
        "beat_min": 300.0,
        "beat_max": 950.0,
        "look_min": 320.0,
        "look_max": 1000.0,
        "default_hover": 340.0,
        "default_beat": 460.0,
        "default_pitch": -24.0,
        "default_look": 520.0,
    },
    "savannah_plains": {
        "hover_min": 380.0,
        "hover_max": 1250.0,
        "beat_min": 480.0,
        "beat_max": 1500.0,
        "look_min": 550.0,
        "look_max": 1800.0,
        "default_hover": 580.0,
        "default_beat": 820.0,
        "default_pitch": -26.0,
        "default_look": 1050.0,
    },
}


class BeatFlightDirective(BaseModel):
    stop_id: str
    hover_agl_m: float = Field(ge=160.0, le=1800.0)
    beat_agl_m: float = Field(ge=220.0, le=2200.0)
    pitch_deg: float = Field(ge=-42.0, le=-16.0)
    look_ahead_m: float = Field(ge=200.0, le=2000.0)
    dwell_ms: int = Field(ge=3000, le=10000)
    pace_multiplier: float = Field(ge=0.65, le=1.45)
    camera_cue: str = Field(min_length=1, max_length=180)


class JourneyFlightDirectorPlan(BaseModel):
    schema_version: Literal["flight_director.v1"] = "flight_director.v1"
    story_revision: str
    source: Literal["gemini_director", "deterministic_profile"] = "deterministic_profile"
    model_id: str | None = None
    archetype: TerrainArchetype
    director_summary: str
    beats: list[BeatFlightDirective] = Field(default_factory=list)
    calibrated_at: str


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _strip_emojis(text: str, fallback: str) -> str:
    cleaned = " ".join(_EMOJI_STRIP_RE.sub("", text or "").split()).strip()
    return cleaned[:180] if cleaned else fallback


def _select_primary_stops(story: JourneyStoryPage) -> list[JourneyStoryItem]:
    located_sightings = [i for i in story.items if i.kind == "sighting" and i.location is not None]
    return located_sightings if located_sightings else [i for i in story.items if i.location is not None]


def build_deterministic_flight_plan(
    story: JourneyStoryPage,
    terrain_profile: TerrainProfile,
) -> JourneyFlightDirectorPlan:
    """Compute a deterministic Rwenzori-grade hover plan calibrated to terrain & leg geometry."""
    arch = terrain_profile.archetype
    env = _ARCHETYPE_ENVELOPES.get(arch, _ARCHETYPE_ENVELOPES["savannah_plains"])
    stops = _select_primary_stops(story)
    directives: list[BeatFlightDirective] = []

    prev_chainage_m = 0.0
    for idx, stop in enumerate(stops):
        cur_chainage_m = (
            float(stop.route_chainage_m)
            if stop.route_chainage_m is not None
            else (terrain_profile.corridor_length_m * (idx / max(1, len(stops) - 1)))
        )
        leg_m = max(400.0, abs(cur_chainage_m - prev_chainage_m))
        prev_chainage_m = cur_chainage_m

        leg_scale = _clamp(math.sqrt(leg_m / 4000.0), 0.72, 1.38)
        hover_agl = round(_clamp(env["default_hover"] * leg_scale, env["hover_min"], env["hover_max"]), 1)
        beat_agl = round(_clamp(env["default_beat"] * (0.85 + 0.2 * leg_scale), env["beat_min"], env["beat_max"]), 1)
        look_ahead = round(_clamp(env["default_look"] * _clamp(leg_m / 6000.0, 0.65, 1.45), env["look_min"], env["look_max"]), 1)
        pitch = round(
            _clamp(
                terrain_profile.recommended_pitch_deg
                - (2.0 if stop.elevation_m and stop.elevation_m >= 3200.0 else 0.0),
                -36.0,
                -18.0,
            ),
            1,
        )
        has_video = any(m.kind == "video" for m in (stop.media or [])) or bool(
            stop.description and ("youtube.com" in stop.description or "youtu.be" in stop.description)
        )
        dwell_ms = 7000 if has_video else (5600 if stop.kind == "sighting" else 4600)
        pace_multiplier = round(_clamp(1.12 - (leg_scale - 0.8) * 0.25, 0.80, 1.25), 2)
        cue = f"Hover along {arch.replace('_', ' ')} corridor into {stop.title[:60]}"
        directives.append(
            BeatFlightDirective(
                stop_id=stop.id,
                hover_agl_m=hover_agl,
                beat_agl_m=beat_agl,
                pitch_deg=pitch,
                look_ahead_m=look_ahead,
                dwell_ms=dwell_ms,
                pace_multiplier=pace_multiplier,
                camera_cue=_strip_emojis(cue, "Trail-following hover"),
            )
        )

    return JourneyFlightDirectorPlan(
        story_revision=story.revision,
        source="deterministic_profile",
        model_id=None,
        archetype=arch,
        director_summary=(
            f"Calibrated {len(directives)} trail-hugging beat(s) for {arch.replace('_', ' ')} "
            f"relief ({terrain_profile.min_elev_m:.0f}m-{terrain_profile.max_elev_m:.0f}m)."
        ),
        beats=directives,
        calibrated_at=datetime.now(timezone.utc).isoformat(),
    )


def clamp_director_plan_to_physics(
    candidate: dict[str, Any],
    baseline: JourneyFlightDirectorPlan,
    terrain_profile: TerrainProfile,
    *,
    model_id: str | None = None,
) -> JourneyFlightDirectorPlan:
    """Clamp Gemini AI camera suggestions strictly within terrain-safe flight bounds."""
    env = _ARCHETYPE_ENVELOPES.get(terrain_profile.archetype, _ARCHETYPE_ENVELOPES["savannah_plains"])
    raw_beats = candidate.get("beats") if isinstance(candidate, dict) else None
    ai_by_stop: dict[str, dict[str, Any]] = {}
    if isinstance(raw_beats, list):
        for entry in raw_beats:
            if isinstance(entry, dict) and isinstance(entry.get("stop_id"), str):
                ai_by_stop[entry["stop_id"]] = entry

    calibrated_beats: list[BeatFlightDirective] = []
    for base_beat in baseline.beats:
        ai_entry = ai_by_stop.get(base_beat.stop_id, {})
        hover_raw = ai_entry.get("hover_agl_m", base_beat.hover_agl_m)
        beat_raw = ai_entry.get("beat_agl_m", base_beat.beat_agl_m)
        pitch_raw = ai_entry.get("pitch_deg", base_beat.pitch_deg)
        look_raw = ai_entry.get("look_ahead_m", base_beat.look_ahead_m)
        dwell_raw = ai_entry.get("dwell_ms", base_beat.dwell_ms)
        pace_raw = ai_entry.get("pace_multiplier", base_beat.pace_multiplier)
        cue_raw = ai_entry.get("camera_cue", base_beat.camera_cue)

        try:
            hover_agl = round(_clamp(float(hover_raw), env["hover_min"], env["hover_max"]), 1)
        except (TypeError, ValueError):
            hover_agl = base_beat.hover_agl_m
        try:
            beat_agl = round(_clamp(float(beat_raw), env["beat_min"], env["beat_max"]), 1)
        except (TypeError, ValueError):
            beat_agl = base_beat.beat_agl_m
        try:
            pitch_deg = round(_clamp(float(pitch_raw), -36.0, -18.0), 1)
        except (TypeError, ValueError):
            pitch_deg = base_beat.pitch_deg
        try:
            look_ahead = round(_clamp(float(look_raw), env["look_min"], env["look_max"]), 1)
        except (TypeError, ValueError):
            look_ahead = base_beat.look_ahead_m
        try:
            dwell_ms = int(round(_clamp(float(dwell_raw), 3500.0, 9000.0)))
        except (TypeError, ValueError):
            dwell_ms = base_beat.dwell_ms
        try:
            pace_mult = round(_clamp(float(pace_raw), 0.65, 1.45), 2)
        except (TypeError, ValueError):
            pace_mult = base_beat.pace_multiplier

        cue = _strip_emojis(str(cue_raw or ""), base_beat.camera_cue)
        calibrated_beats.append(
            BeatFlightDirective(
                stop_id=base_beat.stop_id,
                hover_agl_m=hover_agl,
                beat_agl_m=beat_agl,
                pitch_deg=pitch_deg,
                look_ahead_m=look_ahead,
                dwell_ms=dwell_ms,
                pace_multiplier=pace_mult,
                camera_cue=cue,
            )
        )

    summary_raw = candidate.get("director_summary") if isinstance(candidate, dict) else None
    summary = _strip_emojis(str(summary_raw or ""), baseline.director_summary)

    return JourneyFlightDirectorPlan(
        story_revision=baseline.story_revision,
        source="gemini_director" if ai_by_stop else baseline.source,
        model_id=model_id if ai_by_stop else baseline.model_id,
        archetype=terrain_profile.archetype,
        director_summary=summary,
        beats=calibrated_beats,
        calibrated_at=datetime.now(timezone.utc).isoformat(),
    )


def get_cached_flight_plan(case_id: str, story_revision: str) -> JourneyFlightDirectorPlan | None:
    """Return cached Gemini/physics flight director plan for `(case_id, story_revision)` if present."""
    return _DIRECTOR_CACHE.get((case_id, story_revision))


def store_cached_flight_plan(case_id: str, plan: JourneyFlightDirectorPlan) -> None:
    """Cache a calibrated flight director plan keyed by `(case_id, story_revision)`."""
    if len(_DIRECTOR_CACHE) >= _MAX_DIRECTOR_CACHE:
        oldest_key = next(iter(_DIRECTOR_CACHE))
        _DIRECTOR_CACHE.pop(oldest_key, None)
    _DIRECTOR_CACHE[(case_id, plan.story_revision)] = plan


def _call_gemini_sync(api_key: str | None, model_id: str, prompt: str) -> dict[str, Any]:
    from google import genai
    from google.genai import types

    client = genai.Client(api_key=api_key) if api_key else genai.Client()
    resp = client.models.generate_content(
        model=model_id,
        contents=prompt,
        config=types.GenerateContentConfig(
            temperature=0.2,
            response_mime_type="application/json",
            max_output_tokens=1024,
        ),
    )
    text = (getattr(resp, "text", None) or "").strip()
    if not text:
        return {}
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.IGNORECASE | re.DOTALL).strip()
    parsed = json.loads(text)
    return parsed if isinstance(parsed, dict) else {}


async def calibrate_flight_plan_with_gemini(
    story: JourneyStoryPage,
    terrain_profile: TerrainProfile,
    *,
    force_refresh: bool = False,
    api_key_override: str | None = None,
) -> JourneyFlightDirectorPlan:
    """Calibrate per-beat trail hover parameters using Gemini + terrain physics clamping."""
    cache_key = (story.case_id, story.revision)
    if not force_refresh and cache_key in _DIRECTOR_CACHE:
        return _DIRECTOR_CACHE[cache_key]

    baseline = build_deterministic_flight_plan(story, terrain_profile)
    api_key = resolve_gemini_decision_api_key(api_key_override)
    use_vertex = False
    if not api_key:
        import os

        is_test_runtime = (
            os.getenv("ENVIRONMENT") == "test" or bool(os.getenv("PYTEST_CURRENT_TEST"))
        )
        use_vertex = (not is_test_runtime) and _has_genai_credentials()
    if (not api_key and not use_vertex) or not baseline.beats:
        store_cached_flight_plan(story.case_id, baseline)
        return baseline

    model_id = get_effective_fast_model_id()
    env = _ARCHETYPE_ENVELOPES.get(terrain_profile.archetype, _ARCHETYPE_ENVELOPES["savannah_plains"])
    stops_brief = [
        {
            "stop_id": s.id,
            "title": s.title,
            "moment_kind": s.moment_kind,
            "elevation_m": s.elevation_m,
            "chainage_m": s.route_chainage_m,
            "progress_pct": s.route_progress_pct,
            "baseline_hover_agl_m": b.hover_agl_m,
            "baseline_beat_agl_m": b.beat_agl_m,
        }
        for s, b in zip(_select_primary_stops(story), baseline.beats, strict=False)
    ]
    prompt = (
        "You are a 3D terrain camera flight director for safari & mountain expedition replays. "
        "Calibrate each beat so the camera hovers smoothly directly above the curved trail "
        "hugging the terrain (like Rwenzori alpine flights), adapting height, pitch, look-ahead, "
        "dwell_ms, and pace_multiplier to each beat's terrain relief, biome, and memory significance. "
        "Return strict JSON matching keys: {\"director_summary\": string, \"beats\": [{\"stop_id\": string, "
        "\"hover_agl_m\": number, \"beat_agl_m\": number, \"pitch_deg\": number, \"look_ahead_m\": number, "
        "\"dwell_ms\": integer, \"pace_multiplier\": number, \"camera_cue\": string}]}. "
        f"Respect archetype={terrain_profile.archetype}, elev={terrain_profile.min_elev_m}..{terrain_profile.max_elev_m}m, "
        f"hover bounds {env['hover_min']}..{env['hover_max']}m, beat bounds {env['beat_min']}..{env['beat_max']}m, "
        "pitch -36..-18, dwell_ms 3500..9000, pace_multiplier 0.7..1.4, zero emojis.\n"
        f"Stops JSON: {json.dumps(stops_brief)}"
    )

    try:
        candidate = await asyncio.wait_for(
            asyncio.to_thread(_call_gemini_sync, api_key, model_id, prompt),
            timeout=6.5,
        )
        plan = clamp_director_plan_to_physics(
            candidate,
            baseline,
            terrain_profile,
            model_id=model_id,
        )
    except Exception as exc:
        logger.warning(
            "Gemini Flight Director fallback to deterministic profile for case %s: %s",
            story.case_id,
            exc,
        )
        plan = baseline

    store_cached_flight_plan(story.case_id, plan)
    return plan


__all__ = [
    "BeatFlightDirective",
    "JourneyFlightDirectorPlan",
    "build_deterministic_flight_plan",
    "calibrate_flight_plan_with_gemini",
    "clamp_director_plan_to_physics",
    "get_cached_flight_plan",
    "store_cached_flight_plan",
]
