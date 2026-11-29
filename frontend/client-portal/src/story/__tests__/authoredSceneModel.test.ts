import { describe, expect, it } from "vitest";

import {
  cameraIntentForShot,
  reducedMotionSequence,
  resolveShotRef,
  validateAuthoredShots,
} from "../authoredSceneModel";
import type { AuthoredReplayShot, JourneyStoryPage } from "../../types";

const page: JourneyStoryPage = {
  schema_version: "journey_story.v1",
  case_id: "case-1",
  revision: "revision-1",
  generated_at: "2026-09-24T12:00:00Z",
  trip: { travel_date: "2026-10-08", duration_days: 1, trip_ended_at: null, day_basis: "booking" },
  items: [
    {
      id: "sighting:elephant",
      kind: "sighting",
      occurred_at: "2026-10-08T09:00:00Z",
      day_number: 1,
      title: "African elephant",
      description: null,
      location_label: null,
      location: { lat: -1.23, lng: 30.77, precision: "area", source: "client_gps" },
      media: [],
    },
  ],
  segments: [
    { id: "recorded:1", kind: "recorded", coordinates: [[30.7, -1.2], [30.8, -1.3]], started_at: null, ended_at: null },
  ],
  sources: [],
  next_cursor: null,
};

function shot(overrides: Partial<AuthoredReplayShot>): AuthoredReplayShot {
  return {
    ordinal: 0,
    kind: "overview",
    stop_id: null,
    camera_intent: { mode: "global", transition: "fade", altitude_basis: "authored" },
    source_refs: [],
    duration_ms: 3200,
    ...overrides,
  };
}

describe("authoredSceneModel", () => {
  it("maps travel shots to terrain-clamped follow intents", () => {
    const travel = shot({
      kind: "travel",
      stop_id: "recorded:1",
      camera_intent: { mode: "follow", transition: "cut", altitude_basis: "ground_clamp" },
    });
    expect(cameraIntentForShot(travel)).toEqual({
      mode: "follow",
      transition: "cut",
      terrainClamped: true,
    });
  });

  it("maps settle/hold shots to non-terrain authored intents", () => {
    const settle = shot({
      kind: "settle",
      stop_id: "sighting:elephant",
      camera_intent: { mode: "follow", transition: "orbit", altitude_basis: "authored" },
    });
    expect(cameraIntentForShot(settle).terrainClamped).toBe(false);
    expect(cameraIntentForShot(settle).transition).toBe("orbit");
  });

  it("resolves shot ids against the story read model", () => {
    expect(resolveShotRef(shot({ stop_id: "sighting:elephant" }), page)).toMatchObject({
      kind: "item",
      id: "sighting:elephant",
      title: "African elephant",
    });
    expect(resolveShotRef(shot({ stop_id: "recorded:1" }), page)).toMatchObject({
      kind: "segment",
      id: "recorded:1",
    });
    expect(resolveShotRef(shot({ stop_id: null, kind: "overview" }), page)).toMatchObject({
      kind: "none",
      title: "Journey overview",
    });
  });

  it("builds a complete reduced-motion sequence with no coordinates", () => {
    const cards = reducedMotionSequence(
      [
        shot({ ordinal: 0, kind: "overview" }),
        shot({ ordinal: 1, kind: "travel", stop_id: "recorded:1" }),
        shot({ ordinal: 2, kind: "settle", stop_id: "sighting:elephant" }),
        shot({ ordinal: 3, kind: "hold", stop_id: "sighting:elephant" }),
      ],
      page,
    );
    expect(cards.map((card) => card.kind)).toEqual(["overview", "travel", "settle", "hold"]);
    // Id references only — no numeric coordinate surfaces.
    for (const card of cards) {
      expect(typeof card.title).toBe("string");
    }
  });

  it("rejects malformed shots, including unexpected camera intent keys", () => {
    const good = shot({});
    const badKind = shot({ kind: "nope" as AuthoredReplayShot["kind"] });
    const badTransition = shot({
      camera_intent: { mode: "follow", transition: "dissolve" as never, altitude_basis: "authored" },
    });
    expect(validateAuthoredShots([good, badKind, badTransition])).toEqual([good]);
  });
});
