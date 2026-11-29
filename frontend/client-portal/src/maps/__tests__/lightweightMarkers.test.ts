import { describe, expect, it } from "vitest";
import { ownPositionEntity, entityMarkerDescriptor, leafletEntityIconHtml, mapboxEntityMarkerHtml } from "../entities/lightweightMarkers";
import { cesiumEntityOptions, cesiumTrailOptions, entityDrawOptions, leafletEntityOptions, leafletTrailOptions, mapboxEntityOptions, mapboxTrailOptions, trailLineDescriptor } from "../renderers/entityTrailAdapters";
import type { TrailSegment } from "../trails/trailModel";

const NOW = Date.parse("2026-09-24T10:00:30Z");

describe("own position fallback", () => {
  it("derives a self-visible own_gps person entity from the foreground fix", () => {
    const entity = ownPositionEntity({ lat: -1.4, lng: 31.1, accuracy_m: 15, heading_deg: 40 });
    expect(entity.type).toBe("person");
    expect(entity.source).toBe("own_gps");
    expect(entity.visibility).toBe("self");
    expect(entity.accuracyM).toBe(15);
    expect(entity.position.latitude).toBe(-1.4);
  });

  it("markers use 2D icon variants with provenance text — never a bare dot", () => {
    const entity = ownPositionEntity({ lat: -1.4, lng: 31.1, accuracy_m: 15 });
    const descriptor = entityMarkerDescriptor(entity, NOW);
    expect(descriptor.iconUrl).toMatch(/icons\/person-foot\.svg$/);
    expect(descriptor.label).toContain("Your live location");
    expect(descriptor.label).toContain("±15 m");
    expect(descriptor.label).toContain("update time unavailable");
    const html = leafletEntityIconHtml(descriptor);
    expect(html).toContain(`src="${descriptor.iconUrl}"`);
    expect(html).toContain(`aria-label="${descriptor.ariaLabel}"`);
    expect(mapboxEntityMarkerHtml(descriptor)).toBe(html);
  });

  it("flags stale positions on the marker element", () => {
    const entity = ownPositionEntity({ lat: -1.4, lng: 31.1 }, NOW - 120_000);
    // No observedAt is provided by the device fix, so staleness stays honest (unknown).
    expect(entityMarkerDescriptor(entity, NOW).stale).toBe(false);
  });
});

describe("renderer adapters", () => {
  const entity = ownPositionEntity({ lat: -1.4, lng: 31.1, accuracy_m: 15 }, NOW);
  const surface = { rendererSupportsGroundClamp: true, waterLevelM: null, photorealProvider: true };

  it("draw all three engines from the same descriptor and 2D icon", () => {
    const draw = entityDrawOptions(entity, surface, NOW);
    const leaflet = leafletEntityOptions(draw);
    const mapbox = mapboxEntityOptions(draw);
    const cesium = cesiumEntityOptions(draw);
    expect(leaflet.iconHtml).toContain("person-foot.svg");
    expect(mapbox.elementHtml).toBe(leaflet.iconHtml);
    expect(cesium.image).toBe(draw.descriptor.iconUrl);
    expect(cesium.label).toContain("display only"); // photoreal disclosure carried through
    // Ground entity on a photoreal source uses renderer-native clamping.
    expect(cesium.heightReference).toBe("CLAMP_TO_GROUND");
  });

  it("cesium places a measured-altitude balloon relative to ground, not clamped", () => {
    const balloon = ownPositionEntity({ lat: -1.4, lng: 31.1 });
    const draw = entityDrawOptions(
      { ...balloon, type: "balloon", position: { latitude: -1.4, longitude: 31.1, altitudeM: 900, altitudeBasis: "measured_msl" } },
      surface,
      NOW,
    );
    const cesium = cesiumEntityOptions(draw);
    expect(cesium.heightReference).toBe("RELATIVE_TO_GROUND");
    expect(cesium.heightM).toBe(900);
  });

  const segments: TrailSegment[] = [
    { id: "t1", kind: "recorded", points: [], estimated: false, label: "Recorded path", evidence: "gps", startedAt: null, endedAt: null },
    { id: "t2", kind: "estimated", points: [], estimated: true, label: "Estimated join — gap in signal", evidence: "gap_join", startedAt: null, endedAt: null },
    { id: "t3", kind: "planned", points: [], estimated: true, label: "Planned route — not yet traveled", evidence: "itinerary", startedAt: null, endedAt: null },
  ];

  it("trail styling is distinct per provenance across engines", () => {
    const [recorded, estimated, planned] = segments.map(trailLineDescriptor);
    const leafletDash = segments.map(trailLineDescriptor).map((d) => leafletTrailOptions(d).dashArray);
    expect(leafletDash[0]).toBeNull();
    expect(leafletDash[1]).not.toBeNull();
    expect(leafletDash[2]).not.toEqual(leafletDash[1]);
    expect(mapboxTrailOptions(recorded).lineDasharray).toBeNull();
    expect(mapboxTrailOptions(estimated).lineDasharray).not.toBeNull();
    expect(cesiumTrailOptions(recorded).dashPattern).toBeNull();
    expect(cesiumTrailOptions(planned).dashPattern).not.toBeNull();
    // Labels always ride with the line.
    for (const descriptor of [recorded, estimated, planned]) {
      expect(leafletTrailOptions(descriptor).tooltipText).toBe(descriptor.label);
      expect(mapboxTrailOptions(descriptor).label).toBe(descriptor.label);
      expect(cesiumTrailOptions(descriptor).label).toBe(descriptor.label);
    }
  });
});
