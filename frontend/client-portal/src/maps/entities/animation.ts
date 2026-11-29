/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Entity motion presentation (plan §8 Task 13).
 *
 * Follow path orientation with bounded smoothing and heading unwrap; halt
 * stale live entities rather than dead-reckoning them; interpolate only
 * between validated samples over bounded short gaps, and never write an
 * interpolated sample back as an observation.
 */

import { isStale, type MapEntity } from "./entityModel";

/** Interpolation across longer gaps is prohibited — the trail model records an estimated join instead. */
export const MAX_INTERPOLATION_GAP_MS = 30_000;

/** Maximum presentation turn rate; keeps heading changes bounded and smooth. */
export const MAX_HEADING_RATE_DEG_PER_S = 120;

/** Shortest-arc unwrap: bring `nextDeg` within ±180° of `previousDeg`. */
export function unwrapHeading(previousDeg: number, nextDeg: number): number {
  let delta = (nextDeg - previousDeg) % 360;
  if (delta > 180) delta -= 360;
  if (delta < -180) delta += 360;
  return previousDeg + delta;
}

/** Move `currentDeg` toward `targetDeg` by at most `MAX_HEADING_RATE_DEG_PER_S * dtSeconds`. */
export function smoothHeading(currentDeg: number, targetDeg: number, dtSeconds: number): number {
  const safeDt = Number.isFinite(dtSeconds) && dtSeconds > 0 ? dtSeconds : 0;
  const target = unwrapHeading(currentDeg, targetDeg);
  const maxStep = MAX_HEADING_RATE_DEG_PER_S * safeDt;
  const delta = target - currentDeg;
  if (Math.abs(delta) <= maxStep) return target;
  return currentDeg + Math.sign(delta) * maxStep;
}

export type MotionState = "idle" | "moving" | "halted_stale";

export type MotionStep = {
  state: MotionState;
  /** Unwrapped, bounded presentation heading in degrees; null when unknown. */
  headingDeg: number | null;
  /** True only when the position came from bounded interpolation, never an observation. */
  interpolated: boolean;
  /** Plain-language label for the presented motion state. */
  label: string;
};

function headingBetween(previous: MapEntity, next: MapEntity): number | null {
  if (next.headingDeg !== null && Number.isFinite(next.headingDeg)) return next.headingDeg;
  // Course over ground from the validated sample pair (used whenever the
  // source did not report a heading).
  const dLat = next.position.latitude - previous.position.latitude;
  const dLng = next.position.longitude - previous.position.longitude;
  if (dLat === 0 && dLng === 0) return previous.headingDeg;
  const y = Math.sin((dLng * Math.PI) / 180) * Math.cos((next.position.latitude * Math.PI) / 180);
  const x =
    Math.cos((previous.position.latitude * Math.PI) / 180) * Math.sin((next.position.latitude * Math.PI) / 180) -
    Math.sin((previous.position.latitude * Math.PI) / 180) *
      Math.cos((next.position.latitude * Math.PI) / 180) *
      Math.cos((dLng * Math.PI) / 180);
  const bearing = (Math.atan2(y, x) * 180) / Math.PI;
  return (bearing + 360) % 360;
}

/**
 * Derive the presented motion state from the previous validated sample and the
 * newest authorized sample. Stale live entities halt (and are labeled), they
 * are never dead-reckoned. Samples across a gap larger than
 * `MAX_INTERPOLATION_GAP_MS` do not animate through the gap.
 */
export function deriveMotionStep(previous: MapEntity | null, next: MapEntity, nowMs: number): MotionStep {
  const stale = isStale(next, nowMs);
  if (stale === true) {
    return {
      state: "halted_stale",
      headingDeg: next.headingDeg,
      interpolated: false,
      label: "Updates stopped — position held at last report",
    };
  }

  const observedAt = next.observedAt ? Date.parse(next.observedAt) : Number.NaN;
  const previousAt = previous?.observedAt ? Date.parse(previous.observedAt) : Number.NaN;
  const hasBothTimes = Number.isFinite(observedAt) && Number.isFinite(previousAt);
  const gapMs = hasBothTimes ? observedAt - previousAt : Number.NaN;

  if (previous && hasBothTimes && gapMs >= 0 && gapMs <= MAX_INTERPOLATION_GAP_MS) {
    return {
      state: "moving",
      headingDeg: headingBetween(previous, next),
      interpolated: false,
      label: "Moving (recent updates)",
    };
  }

  return {
    state: "idle",
    headingDeg: next.headingDeg,
    interpolated: false,
    label: hasBothTimes && gapMs > MAX_INTERPOLATION_GAP_MS ? "Paused — long gap since last update" : "Waiting for next update",
  };
}

/**
 * Bounded interpolation between two validated samples, for presentation only.
 * Returns null when either sample lacks a valid time, the ordering is wrong,
 * or the gap exceeds `MAX_INTERPOLATION_GAP_MS` — callers must then show the
 * estimated join from the trail model instead of an animated position.
 */
export function interpolatePosition(
  previous: MapEntity,
  next: MapEntity,
  atMs: number,
): { latitude: number; longitude: number; estimated: true } | null {
  const from = previous.observedAt ? Date.parse(previous.observedAt) : Number.NaN;
  const to = next.observedAt ? Date.parse(next.observedAt) : Number.NaN;
  if (!Number.isFinite(from) || !Number.isFinite(to) || to <= from) return null;
  if (atMs < from || atMs > to) return null;
  if (to - from > MAX_INTERPOLATION_GAP_MS) return null;
  const fraction = (atMs - from) / (to - from);
  return {
    latitude: previous.position.latitude + (next.position.latitude - previous.position.latitude) * fraction,
    longitude: previous.position.longitude + (next.position.longitude - previous.position.longitude) * fraction,
    estimated: true,
  };
}
