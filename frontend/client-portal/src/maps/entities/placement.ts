/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Entity placement (plan §8 Task 13).
 *
 * Ground entities use transient scene/terrain clamping where supported and
 * legally allowed, with model contact offsets and no underground interpolation.
 * Boats use an approved water surface/known water datum or a labeled
 * approximate water placement — never the land mesh. Balloons use measured
 * altitude with a datum/source or an explicitly authored altitude, never a
 * ground clamp presented as measured flight.
 *
 * Google photogrammetry is not survey-grade: surface alignment here is
 * display-only. No sampled elevation is persisted, exported or represented as
 * measured route data (see `exportSurfaceElevation`, which always throws).
 */

import type { AltitudeBasis, MapEntity } from "./entityModel";

export type SurfaceContext = {
  /** Renderer can clamp to terrain/3D tiles surface this frame. */
  rendererSupportsGroundClamp: boolean;
  /** Approved water datum height in meters, when licensed/known; null otherwise. */
  waterLevelM: number | null;
  /** True when the water datum is approximate rather than surveyed. */
  waterApproximate?: boolean;
  /** True when the active source is Google photogrammetry (display-only rules). */
  photorealProvider: boolean;
  /** Known mesh holes/cliffs where surface resolution fails. */
  surfaceUnreliable?: boolean;
};

export type PlacementMode =
  | "terrain_clamped"
  | "water_surface"
  | "measured_altitude"
  | "authored_altitude"
  | "floating_disclosed";

export type PlacementDecision = {
  mode: PlacementMode;
  /** Meters, datum per mode. Null when the renderer must resolve or float. */
  heightM: number | null;
  /** Plain-language disclosure shown near the entity when placement is approximate. */
  disclosure: string | null;
  /** Always true — placement geometry is presentational only. */
  displayOnly: true;
};

/** Marker note rendered for every display-only surface alignment. */
export const DISPLAY_ONLY_NOTE =
  "Surface alignment is for display only — not a measurement.";

/**
 * Guard for the prohibited action: sampled surface elevation must never be
 * persisted, exported, or passed off as measured route data. Any code path
 * that would do so must route through here and fail loudly.
 */
export function exportSurfaceElevation(): never {
  throw new Error(
    "Surface elevation sampling is display-only: it is never persisted, exported, or represented as measured route data.",
  );
}

function altitudeDecision(entity: MapEntity): PlacementDecision | null {
  const basis: AltitudeBasis = entity.position.altitudeBasis;
  if (basis === "measured_msl" || basis === "measured_agl") {
    return {
      mode: "measured_altitude",
      heightM: entity.position.altitudeM,
      disclosure: entity.position.altitudeM === null ? "Altitude source did not report a value." : null,
      displayOnly: true,
    };
  }
  if (basis === "authored") {
    return {
      mode: "authored_altitude",
      heightM: entity.position.altitudeM,
      disclosure: "Illustrative altitude — not a measured flight.",
      displayOnly: true,
    };
  }
  return null;
}

/**
 * Resolve how an entity should be placed relative to the surface this frame.
 * Never returns an underground height: any resolved height at or below the
 * surface is clamped to sit on it (no underground interpolation).
 */
export function resolvePlacement(entity: MapEntity, surface: SurfaceContext): PlacementDecision {
  // Balloons fly: measured altitude with a datum, or explicitly authored —
  // never a ground clamp presented as measured flight.
  if (entity.type === "balloon") {
    return (
      altitudeDecision(entity) ?? {
        mode: "floating_disclosed",
        heightM: null,
        disclosure: "Flight altitude unavailable — shown floating without a terrain claim.",
        displayOnly: true,
      }
    );
  }

  // Boats sit on water, or float disclosed. Never clamped to the land mesh.
  if (entity.type === "boat") {
    if (surface.waterLevelM !== null && Number.isFinite(surface.waterLevelM)) {
      return {
        mode: "water_surface",
        heightM: surface.waterLevelM,
        disclosure: surface.waterApproximate ? "Approximate water surface — not a surveyed datum." : null,
        displayOnly: true,
      };
    }
    return {
      mode: "floating_disclosed",
      heightM: null,
      disclosure: "Water level unavailable — shown floating instead of pinned to land.",
      displayOnly: true,
    };
  }

  // Person / safari vehicle / bicycle: ground clamp where supported.
  if (entity.position.altitudeBasis === "measured_msl" || entity.position.altitudeBasis === "measured_agl") {
    const measured = altitudeDecision(entity);
    if (measured) return measured;
  }
  if (surface.rendererSupportsGroundClamp && !surface.surfaceUnreliable) {
    return {
      mode: "terrain_clamped",
      heightM: null,
      disclosure: surface.photorealProvider ? DISPLAY_ONLY_NOTE : null,
      displayOnly: true,
    };
  }
  return {
    mode: "floating_disclosed",
    heightM: null,
    disclosure:
      surface.surfaceUnreliable
        ? "Terrain could not be resolved here (steep slope or missing surface) — shown floating, not underground."
        : "This view cannot align to terrain — shown floating with a label.",
    displayOnly: true,
  };
}

/**
 * Keep a resolved height at or above the local surface height. Used by
 * renderer adapters so interpolated presentation can never dip underground.
 */
export function clampAboveSurface(heightM: number, surfaceHeightM: number | null): number {
  if (surfaceHeightM === null || !Number.isFinite(surfaceHeightM)) return heightM;
  return Math.max(heightM, surfaceHeightM);
}
