/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Display-only trail geometry (plan §8 Task 13).
 *
 * Terrain-following trails tessellate/clamp DISPLAY-ONLY geometry and keep raw
 * recorded positions and provenance unchanged. Google photogrammetry is not
 * survey-grade: sampled surface heights may align a line on screen but are
 * never persisted, exported, or represented as measured route data
 * (`exportElevationProfile` always throws). Interpolation between validated
 * samples stays bounded and is always marked estimated.
 */

import { MAX_INTERPOLATION_GAP_MS } from "../entities/animation";
import { snapToRoadNetwork } from "./roadRouter";
export { snapToRoadNetwork };

const EARTH_RADIUS_M = 6_371_000;

export type GeoPoint = { latitude: number; longitude: number; at?: string | null };

export function haversineMeters(a: GeoPoint, b: GeoPoint): number {
  const toRad = Math.PI / 180;
  const dLat = (b.latitude - a.latitude) * toRad;
  const dLng = (b.longitude - a.longitude) * toRad;
  const lat1 = a.latitude * toRad;
  const lat2 = b.latitude * toRad;
  const h =
    Math.sin(dLat / 2) ** 2 + Math.cos(lat1) * Math.cos(lat2) * Math.sin(dLng / 2) ** 2;
  return 2 * EARTH_RADIUS_M * Math.asin(Math.min(1, Math.sqrt(h)));
}

/** Initial course over ground from `a` to `b`, degrees 0-360. */
export function bearingDeg(a: GeoPoint, b: GeoPoint): number {
  const toRad = Math.PI / 180;
  const lat1 = a.latitude * toRad;
  const lat2 = b.latitude * toRad;
  const dLng = (b.longitude - a.longitude) * toRad;
  const y = Math.sin(dLng) * Math.cos(lat2);
  const x = Math.cos(lat1) * Math.sin(lat2) - Math.sin(lat1) * Math.cos(lat2) * Math.cos(dLng);
  return (Math.atan2(y, x) * (180 / Math.PI) + 360) % 360;
}

export function segmentLengthMeters(points: GeoPoint[]): number {
  let total = 0;
  for (let index = 1; index < points.length; index += 1) {
    total += haversineMeters(points[index - 1], points[index]);
  }
  return total;
}

/**
 * Bounded interpolation between two validated samples over a short gap.
 * Returns null when timestamps are missing/invalid/out of order or the gap
 * exceeds `MAX_INTERPOLATION_GAP_MS`; the trail model then renders an
 * estimated join instead of an animated fill.
 */
export function interpolateOverGap(
  a: GeoPoint & { at: string | null },
  b: GeoPoint & { at: string | null },
  atMs: number,
): { latitude: number; longitude: number; estimated: true } | null {
  const from = a.at ? Date.parse(a.at) : Number.NaN;
  const to = b.at ? Date.parse(b.at) : Number.NaN;
  if (!Number.isFinite(from) || !Number.isFinite(to) || to <= from) return null;
  if (to - from > MAX_INTERPOLATION_GAP_MS) return null;
  if (atMs < from || atMs > to) return null;
  const fraction = (atMs - from) / (to - from);
  return {
    latitude: a.latitude + (b.latitude - a.latitude) * fraction,
    longitude: a.longitude + (b.longitude - a.longitude) * fraction,
    estimated: true,
  };
}

/** Light display decimation: drop points closer than `toleranceM` to the last kept point. */
export function simplifyForDisplay(points: GeoPoint[], toleranceM: number = 5): GeoPoint[] {
  if (points.length <= 2 || toleranceM <= 0) return points;
  const kept: GeoPoint[] = [points[0]];
  for (let index = 1; index < points.length - 1; index += 1) {
    const last = kept[kept.length - 1];
    if (haversineMeters(last, points[index]) >= toleranceM) kept.push(points[index]);
  }
  kept.push(points[points.length - 1]);
  return kept;
}

export type HeightSampler = (latitude: number, longitude: number) => number | null;

export type DisplayClampedPoint = {
  latitude: number;
  longitude: number;
  /** Presentational surface height; null when the renderer must clamp natively. */
  displayHeightM: number | null;
};

/**
 * Tessellate/clamp a trail for display only. When the renderer supports
 * native clamp-to-ground the sampler is null and no heights are computed at
 * all — the renderer resolves alignment itself. Recorded positions are
 * returned unchanged (simplification is presentation-only); provenance lives
 * in the trail model, not here.
 */
export function clampTrailForDisplay(points: GeoPoint[], sampler: HeightSampler | null): DisplayClampedPoint[] {
  return points.map((point) => ({
    latitude: point.latitude,
    longitude: point.longitude,
    displayHeightM: sampler && Number.isFinite(point.latitude) && Number.isFinite(point.longitude) ? sampler(point.latitude, point.longitude) : null,
  }));
}

/**
 * Smooth Catmull-Rom spline generator for natural terrain trails (Polarsteps / AllTrails style).
 * Takes key itinerary waypoints and generates smoothly curved coordinates hugging realistic paths.
 * Densifies segments adaptively so that 3D terrain-clamping hugs topography accurately for any
 * user-inserted journey anywhere on Earth.
 */
export function generateCurvedTrail(
  points: [number, number][],
  segmentsPerLeg: number = 16,
): [number, number][] {
  if (points.length === 0) return [];
  if (points.length === 1) return points;

  // Snap to authentic GIS road & safari track network if available
  const snapped = snapToRoadNetwork(points);
  if (snapped.length > points.length) {
    return snapped;
  }

  if (points.length === 2) {
    // Densify 2-point legs with geodesic intermediate steps so 3D terrain clamping hugs topography
    const [p0, p1] = points;
    const distDeg = Math.hypot(p1[0] - p0[0], p1[1] - p0[1]);
    const steps = Math.max(8, Math.min(64, Math.round(distDeg * 60)));
    const res: [number, number][] = [];
    for (let i = 0; i <= steps; i++) {
      const frac = i / steps;
      res.push([p0[0] + (p1[0] - p0[0]) * frac, p0[1] + (p1[1] - p0[1]) * frac]);
    }
    return res;
  }
  const result: [number, number][] = [];

  for (let i = 0; i < points.length - 1; i++) {
    const p0 = points[Math.max(0, i - 1)];
    const p1 = points[i];
    const p2 = points[i + 1];
    const p3 = points[Math.min(points.length - 1, i + 2)];

    const legDist = Math.hypot(p2[0] - p1[0], p2[1] - p1[1]);
    const effectiveSteps = Math.max(segmentsPerLeg, Math.min(64, Math.round(legDist * 60)));

    for (let t = 0; t <= 1; t += 1 / effectiveSteps) {
      if (t === 0 && i > 0) continue; // avoid duplicate points
      const t2 = t * t;
      const t3 = t2 * t;

      // Catmull-Rom spline formulation
      const lng =
        0.5 *
        (2 * p1[0] +
          (-p0[0] + p2[0]) * t +
          (2 * p0[0] - 5 * p1[0] + 4 * p2[0] - p3[0]) * t2 +
          (-p0[0] + 3 * p1[0] - 3 * p2[0] + p3[0]) * t3);

      const lat =
        0.5 *
        (2 * p1[1] +
          (-p0[1] + p2[1]) * t +
          (2 * p0[1] - 5 * p1[1] + 4 * p2[1] - p3[1]) * t2 +
          (-p0[1] + 3 * p1[1] - 3 * p2[1] + p3[1]) * t3);

      result.push([lng, lat]);
    }
  }
  return result;
}

/**
 * Guard for the prohibited action: an elevation profile exported from sampled
 * surface data must never be produced, persisted or presented as measured
 * route data.
 */
export function exportElevationProfile(): never {
  throw new Error(
    "Surface elevation sampling is display-only: it is never persisted, exported, or represented as measured route data.",
  );
}
