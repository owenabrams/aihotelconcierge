import { describe, expect, it } from "vitest";
import { buildPlannedSegment, buildTrailSegments, segmentFromJourneyStory, TRAIL_STYLES, type TrailSegment } from "../trails/trailModel";

const T0 = Date.parse("2026-09-24T08:00:00Z");
const at = (offsetMs: number) => new Date(T0 + offsetMs).toISOString();
const sample = (offsetMs: number, overrides: Partial<{ latitude: number; longitude: number; consentOn: boolean; accuracyM: number }> = {}) => ({
  latitude: -1.4,
  longitude: 31.1 + offsetMs / 3_600_000_000,
  at: at(offsetMs),
  consentOn: true,
  accuracyM: 6,
  ...overrides,
});

describe("buildTrailSegments", () => {
  it("keeps continuous consented samples as one recorded segment", () => {
    const segments = buildTrailSegments([sample(0), sample(5_000), sample(10_000)]);
    expect(segments).toHaveLength(1);
    expect(segments[0].kind).toBe("recorded");
    expect(segments[0].estimated).toBe(false);
    expect(segments[0].points).toHaveLength(3);
  });

  it("breaks recorded geometry on consent-off intervals — no synthesized trail", () => {
    const segments = buildTrailSegments([sample(0), sample(5_000), sample(60_000, { consentOn: false }), sample(65_000, { consentOn: false }), sample(70_000)]);
    expect(segments.filter((segment) => segment.kind === "estimated")).toHaveLength(0);
    const recorded = segments.filter((segment) => segment.kind === "recorded");
    expect(recorded).toHaveLength(1);
    // Only the two pre-consent-break samples survive; nothing bridges the gap.
    expect(recorded[0].points.map((point) => point.at)).toEqual([at(0), at(5_000)]);
  });

  it("turns long GPS gaps into estimated joins with only the boundary points", () => {
    const segments = buildTrailSegments([sample(0), sample(5_000), sample(3_600_000), sample(3_605_000)]);
    expect(segments).toHaveLength(3);
    expect(segments[1].kind).toBe("estimated");
    expect(segments[1].evidence).toBe("gap_join");
    expect(segments[1].points).toHaveLength(2); // boundary samples only, no invented interior
    expect(segments[1].label).toContain("Estimated join");
  });

  it("orders out-of-order samples and drops points without consent evidence", () => {
    const segments = buildTrailSegments([sample(10_000), sample(0), sample(5_000)]);
    expect(segments).toHaveLength(1);
    expect(segments[0].points.map((point) => point.at)).toEqual([at(0), at(5_000), at(10_000)]);
    // An unconsented middle point breaks the recorded run — it is never bridged.
    const withBreak = buildTrailSegments([sample(10_000), sample(0), sample(5_000, { consentOn: false })]);
    expect(withBreak).toHaveLength(0);
  });

  it("never treats a lone surviving point as a trail", () => {
    expect(buildTrailSegments([sample(0), sample(5_000, { consentOn: false }), sample(10_000)])).toHaveLength(0);
  });
});

describe("provenance styling", () => {
  it("distinguishes recorded, estimated and planned by pattern AND text — not color alone", () => {
    expect(TRAIL_STYLES.recorded.dashArray).toBeNull();
    expect(TRAIL_STYLES.estimated.dashArray).not.toBeNull();
    expect(TRAIL_STYLES.planned.dashArray).not.toBeNull();
    expect(TRAIL_STYLES.estimated.dashArray).not.toEqual(TRAIL_STYLES.planned.dashArray);
    expect(TRAIL_STYLES.recorded.label).toContain("Recorded");
    expect(TRAIL_STYLES.estimated.label).toContain("Estimated join");
    expect(TRAIL_STYLES.planned.label).toContain("not yet traveled");
  });

  it("builds the optional planned forward route from the traveler's own itinerary", () => {
    expect(buildPlannedSegment([{ latitude: -1.4, longitude: 31.1 }])).toBeNull();
    const planned = buildPlannedSegment([{ latitude: -1.4, longitude: 31.1 }, { latitude: -1.5, longitude: 31.2 }]);
    expect(planned?.kind).toBe("planned");
    expect(planned?.estimated).toBe(true);
    expect(planned?.evidence).toBe("itinerary");
    expect(planned?.label).toContain("Planned route");
  });
});

describe("segmentFromJourneyStory", () => {
  it("maps server story segments to provenance-true trails", () => {
    const recorded = segmentFromJourneyStory({ id: "s1", kind: "recorded", coordinates: [[-1.4, 31.1], [-1.5, 31.2]], started_at: at(0), ended_at: at(5_000) });
    const estimated = segmentFromJourneyStory({ id: "s2", kind: "estimated", coordinates: [[-1.5, 31.2], [-1.6, 31.3]], started_at: null, ended_at: null });
    const planned = segmentFromJourneyStory({ id: "s3", kind: "planned", coordinates: [[-1.6, 31.3], [-1.7, 31.4]], started_at: null, ended_at: null });
    const kinds = new Map<string, TrailSegment["kind"]>([[recorded.id, recorded.kind], [estimated.id, estimated.kind], [planned.id, planned.kind]]);
    expect(kinds.get("s1")).toBe("recorded");
    expect(kinds.get("s2")).toBe("estimated");
    expect(kinds.get("s3")).toBe("planned");
    expect(estimated.label).toContain("Estimated join");
    expect(planned.label).toContain("not yet traveled");
    expect(recorded.points.every((point) => point.consentOn)).toBe(true);
    // NaN/invalid coordinates are dropped rather than rendered.
    expect(segmentFromJourneyStory({ id: "s4", kind: "recorded", coordinates: [[-1.4, 31.1], [Number.NaN, 31.2]], started_at: null, ended_at: null }).points).toHaveLength(1);
  });
});
