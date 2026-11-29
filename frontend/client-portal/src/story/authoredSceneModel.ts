/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Renderer-neutral authored replay scene model (plan Task 16).
 *
 * The server-authored shot list references story geometry *by id* and its
 * `camera_intent` carries only enum names — never coordinates. This module
 * turns that list into (a) a camera plan an immersive renderer can execute
 * (including terrain-clamped travel) and (b) a textual, coordinate-free
 * sequence that remains complete under reduced motion and in 2D.
 */

import type { AuthoredReplayShot, JourneyStoryItem, JourneyStoryPage, JourneyStorySegment } from "../types";
import type { MapCameraMode } from "../maps/mapTypes";

export type AuthoredCameraIntent = {
  mode: MapCameraMode;
  transition: AuthoredReplayShot["camera_intent"]["transition"];
  /** Terrain-following camera travel (altitude_basis === "ground_clamp"). */
  terrainClamped: boolean;
};

export type ResolvedShotRef =
  | { kind: "item"; id: string; title: string; item: JourneyStoryItem }
  | { kind: "segment"; id: string; title: string; segment: JourneyStorySegment }
  | { kind: "none"; id: null; title: string };

export type ReducedMotionCard = {
  ordinal: number;
  kind: AuthoredReplayShot["kind"];
  label: string;
  title: string | null;
  stopId: string | null;
};

const SHOT_KINDS = new Set<AuthoredReplayShot["kind"]>(["overview", "travel", "settle", "hold"]);
const TRANSITIONS = new Set<AuthoredReplayShot["camera_intent"]["transition"]>(["cut", "fade", "orbit", "tilt"]);
const MODES = new Set<AuthoredReplayShot["camera_intent"]["mode"]>([
  "global",
  "follow",
  "top-down",
  "tilt",
  "north",
]);
const ALTITUDE_BASIS = new Set<AuthoredReplayShot["camera_intent"]["altitude_basis"]>([
  "ground_clamp",
  "authored",
]);

/** Defensive normalizer: drop anything that is not a well-formed shot. */
export function validateAuthoredShots(input: AuthoredReplayShot[]): AuthoredReplayShot[] {
  return input.filter((shot) => {
    if (typeof shot !== "object" || shot == null) return false;
    if (!Number.isInteger(shot.ordinal) || shot.ordinal < 0) return false;
    if (!SHOT_KINDS.has(shot.kind)) return false;
    const intent = shot.camera_intent;
    if (typeof intent !== "object" || intent == null) return false;
    if (!MODES.has(intent.mode)) return false;
    if (!TRANSITIONS.has(intent.transition)) return false;
    if (!ALTITUDE_BASIS.has(intent.altitude_basis)) return false;
    return true;
  });
}

/** The camera plan for one shot: mode, transition, and terrain-clamping. */
export function cameraIntentForShot(shot: AuthoredReplayShot): AuthoredCameraIntent {
  return {
    mode: shot.camera_intent.mode,
    transition: shot.camera_intent.transition,
    terrainClamped: shot.camera_intent.altitude_basis === "ground_clamp",
  };
}

const KIND_LABELS: Record<AuthoredReplayShot["kind"], string> = {
  overview: "Journey overview",
  travel: "Travel along the route",
  settle: "Arrive at a stop",
  hold: "Memory",
};

/** Resolve a shot's id reference against the authorized story read model. */
export function resolveShotRef(
  shot: AuthoredReplayShot,
  page: JourneyStoryPage,
): ResolvedShotRef {
  if (shot.stop_id) {
    const item = page.items.find((candidate) => candidate.id === shot.stop_id);
    if (item) {
      return { kind: "item", id: item.id, title: item.title, item };
    }
    const segment = page.segments.find((candidate) => candidate.id === shot.stop_id);
    if (segment) {
      const title =
        segment.kind === "planned"
          ? "Planned route"
          : segment.kind === "estimated"
            ? "Estimated route"
            : "Recorded route";
      return { kind: "segment", id: segment.id, title, segment };
    }
  }
  return { kind: "none", id: null, title: KIND_LABELS[shot.kind] };
}

/**
 * A complete, coordinate-free textual sequence. This is the reduced-motion and
 * 2D equivalent of the authored replay: every story memory is represented, and
 * no camera travel (and therefore no coordinate) is involved.
 */
export function reducedMotionSequence(
  shots: AuthoredReplayShot[],
  page: JourneyStoryPage,
): ReducedMotionCard[] {
  return validateAuthoredShots(shots)
    .slice()
    .sort((a, b) => a.ordinal - b.ordinal)
    .map((shot) => {
      const resolved = resolveShotRef(shot, page);
      return {
        ordinal: shot.ordinal,
        kind: shot.kind,
        label: KIND_LABELS[shot.kind],
        title: resolved.title ?? null,
        stopId: resolved.id,
      };
    });
}

export { KIND_LABELS };
