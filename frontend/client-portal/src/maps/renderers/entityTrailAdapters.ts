/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Renderer adapters that turn the renderer-neutral entity/placement model into
 * per-engine draw options for the lazy Cesium/Mapbox/Leaflet renderers. No
 * engine is imported here: adapters return plain option objects each renderer
 * applies. All three engines fall back to the 2D icon variants — no renderer
 * requires a GLB, and every marker carries the provenance label.
 */

import type { MapEntity } from "../entities/entityModel";
import { resolvePlacement, type SurfaceContext } from "../entities/placement";
import { entityMarkerDescriptor, mapboxEntityMarkerHtml, type EntityMarkerDescriptor } from "../entities/lightweightMarkers";
import { TRAIL_STYLES, type TrailSegment } from "../trails/trailModel";

export type EntityDrawOptions = {
  descriptor: EntityMarkerDescriptor;
  placement: ReturnType<typeof resolvePlacement>;
};

/** Resolve draw options (marker + placement decision) for one entity. */
export function entityDrawOptions(entity: MapEntity, surface: SurfaceContext, nowMs: number = Date.now()): EntityDrawOptions {
  return { descriptor: entityMarkerDescriptor(entity, nowMs), placement: resolvePlacement(entity, surface) };
}

// --- Leaflet ---------------------------------------------------------------

export type LeafletEntityOptions = {
  iconHtml: string;
  className: string;
  iconSize: [number, number];
  iconAnchor: [number, number];
  popupText: string;
};

export function leafletEntityOptions(draw: EntityDrawOptions): LeafletEntityOptions {
  const size = 30;
  return {
    iconHtml: mapboxEntityMarkerHtml(draw.descriptor, size),
    className: "entity-leaflet-icon",
    iconSize: [size, size],
    iconAnchor: [size / 2, size / 2],
    popupText: `${draw.descriptor.label}${draw.placement.disclosure ? ` — ${draw.placement.disclosure}` : ""}`,
  };
}

// --- Mapbox GL -------------------------------------------------------------

export type MapboxEntityOptions = {
  elementHtml: string;
  anchor: "center";
  /** Accessible name set on the marker element. */
  ariaLabel: string;
};

export function mapboxEntityOptions(draw: EntityDrawOptions): MapboxEntityOptions {
  return {
    elementHtml: mapboxEntityMarkerHtml(draw.descriptor, 30),
    anchor: "center",
    ariaLabel: draw.descriptor.ariaLabel,
  };
}

// --- Cesium ----------------------------------------------------------------

export type CesiumEntityOptions = {
  image: string;
  scaleLabel: string;
  /** Clamped-to-ground for ground entities; explicit height otherwise. */
  heightReference: "CLAMP_TO_GROUND" | "RELATIVE_TO_GROUND" | "NONE";
  heightM: number | null;
  label: string;
};

export function cesiumEntityOptions(draw: EntityDrawOptions): CesiumEntityOptions {
  const placement = draw.placement;
  const heightReference =
    placement.mode === "terrain_clamped"
      ? "CLAMP_TO_GROUND"
      : placement.mode === "water_surface" || placement.mode === "measured_altitude" || placement.mode === "authored_altitude"
        ? "RELATIVE_TO_GROUND"
        : "NONE";
  return {
    image: draw.descriptor.iconUrl,
    scaleLabel: "2D icon fallback",
    heightReference,
    heightM: placement.heightM,
    label: `${draw.descriptor.label}${placement.disclosure ? ` — ${placement.disclosure}` : ""}`,
  };
}

// --- Trail line adapters ---------------------------------------------------

export type TrailLineDescriptor = {
  id: string;
  kind: TrailSegment["kind"];
  /** [longitude, latitude] pairs, display order preserved. */
  coordinates: Array<[number, number]>;
  /** Non-color textual provenance label, always rendered with the line. */
  label: string;
};

export function trailLineDescriptor(segment: TrailSegment): TrailLineDescriptor {
  return {
    id: segment.id,
    kind: segment.kind,
    coordinates: segment.points.map((point) => [point.longitude, point.latitude]),
    label: segment.label,
  };
}

export type LeafletTrailOptions = { dashArray: string | null; tooltipText: string; weight: number };

export function leafletTrailOptions(descriptor: TrailLineDescriptor): LeafletTrailOptions {
  const dash = TRAIL_STYLES[descriptor.kind].dashArray;
  return {
    dashArray: dash ? dash.join(" ") : null,
    tooltipText: descriptor.label,
    weight: descriptor.kind === "recorded" ? 4 : 3,
  };
}

export type MapboxTrailOptions = { lineDasharray: number[] | null; label: string; lineWidth: number };

export function mapboxTrailOptions(descriptor: TrailLineDescriptor): MapboxTrailOptions {
  return {
    lineDasharray: TRAIL_STYLES[descriptor.kind].dashArray,
    label: descriptor.label,
    lineWidth: descriptor.kind === "recorded" ? 4 : 3,
  };
}

export type CesiumTrailOptions = { dashPattern: number | null; label: string; width: number };

/** Cesium dash patterns are 16-bit bitmasks: solid, dashed, dotted per provenance. */
const CESIUM_DASH_PATTERNS: Record<TrailSegment["kind"], number | null> = {
  recorded: null,
  estimated: 0x0f0f,
  planned: 0x0303,
};

export function cesiumTrailOptions(descriptor: TrailLineDescriptor): CesiumTrailOptions {
  return {
    dashPattern: CESIUM_DASH_PATTERNS[descriptor.kind],
    label: descriptor.label,
    width: descriptor.kind === "recorded" ? 4 : 3,
  };
}
