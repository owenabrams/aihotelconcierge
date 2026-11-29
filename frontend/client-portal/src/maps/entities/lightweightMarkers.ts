/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Lightweight marker fallbacks for the in-trip maps (plan §8 Task 13).
 *
 * `PolarstepsMap`/`TravelMap` never require 3D assets: the own-position and
 * context markers use the model registry's 2D icon variants with honest
 * provenance text (source, freshness, accuracy). Structurally compatible with
 * `TravelMap`'s `GPSPosition` without importing the component module.
 */

import {
  ENTITY_TYPE_LABELS,
  entityAccessibilityLabel,
  type MapEntity,
} from "./entityModel";
import { iconForEntityType } from "./modelRegistry";

export type OwnPositionInput = {
  lat: number;
  lng: number;
  accuracy_m?: number | null;
  heading_deg?: number | null;
  /** Observation time of the fix, when the caller has one (ISO 8601). */
  observedAt?: string | null;
};

/**
 * Derive the traveler's own-position entity from an authorized foreground GPS
 * fix. The source is always `own_gps` with `self` visibility; nothing here
 * uploads, persists or shares the position.
 */
export function ownPositionEntity(position: OwnPositionInput, nowMs: number = Date.now()): MapEntity {
  void nowMs;
  return {
    id: "own-position",
    type: "person",
    source: "own_gps",
    position: {
      latitude: position.lat,
      longitude: position.lng,
      altitudeM: null,
      altitudeBasis: "unknown",
    },
    observedAt: position.observedAt ?? null,
    accuracyM: position.accuracy_m ?? null,
    headingDeg: position.heading_deg ?? null,
    context: { label: "You" },
    modelId: null,
    visibility: "self",
  };
}

export type EntityMarkerDescriptor = {
  id: string;
  iconUrl: string;
  /** Always-present non-color provenance text (tooltip, popup, aria). */
  label: string;
  ariaLabel: string;
  lngLat: [number, number];
  stale: boolean;
};

/**
 * Renderer-neutral marker descriptor. Every renderer renders the 2D icon
 * variant plus the provenance label — never a bare colored dot for entities.
 */
export function entityMarkerDescriptor(entity: MapEntity, nowMs: number = Date.now()): EntityMarkerDescriptor {
  const stale = entity.observedAt ? Date.parse(entity.observedAt) + 60_000 < nowMs : false;
  return {
    id: entity.id,
    iconUrl: iconForEntityType(entity.type),
    label: entityAccessibilityLabel(entity, nowMs),
    ariaLabel: `${ENTITY_TYPE_LABELS[entity.type]}: ${entityAccessibilityLabel(entity, nowMs)}`,
    lngLat: [entity.position.longitude, entity.position.latitude],
    stale,
  };
}

/** DivIcon-compatible HTML for Leaflet-style markers. */
export function leafletEntityIconHtml(descriptor: EntityMarkerDescriptor, sizePx: number = 30): string {
  return (
    `<div class="entity-marker${descriptor.stale ? " entity-marker--stale" : ""}" role="img" aria-label="${escapeHtml(descriptor.ariaLabel)}">` +
    `<img src="${descriptor.iconUrl}" alt="" width="${sizePx}" height="${sizePx}" draggable="false" />` +
    `</div>`
  );
}

/** Inner HTML for Mapbox GL DOM markers. */
export function mapboxEntityMarkerHtml(descriptor: EntityMarkerDescriptor, sizePx: number = 30): string {
  return leafletEntityIconHtml(descriptor, sizePx);
}

function escapeHtml(value: string): string {
  return value.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
}
