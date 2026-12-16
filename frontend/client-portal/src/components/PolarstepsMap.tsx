/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * PolarstepsMap — a Polarsteps-style in-trip safari map built on Mapbox GL JS
 * v3. Lives alongside the existing Leaflet `TravelMap.tsx`; both renderers are
 * available, with WebGL detection choosing Mapbox GL JS and Leaflet remaining
 * the offline / no-WebGL fallback.
 *
 * Mapbox GL JS renders into a WebGL canvas, so this component first checks for
 * WebGL support and `online`. When either is unavailable it transparently
 * renders the Leaflet `TravelMap` instead (mirroring the same props surface),
 * so callers can mount `<PolarstepsMap>` unconditionally and get the right
 * renderer automatically.
 *
 * Map tiles come from the same same-origin backend proxy the Leaflet map uses
 * for its satellite layer (`/api/map-tile/mapbox/{z}/{x}/{y}`) — no Mapbox
 * `pk` access token is ever sent to the browser. The base style is a warm
 * "safari" cream background; the satellite raster layer is an opt-in toggle.
 *
 * Design refs:
 *   /code/.plans/designs/polarsteps-map-main.html
 *   /code/.plans/designs/polarsteps-map-photo-expanded.html
 *   /code/.plans/designs/design-plan-polarsteps.json
 */

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { ReactElement } from "react";
import mapboxgl from "mapbox-gl";
import "mapbox-gl/dist/mapbox-gl.css";
import type { Expression, LngLatBoundsLike, StyleSpecification } from "mapbox-gl";

import type {
  CaseEnvelope,
  SafariCase,
  SightingRecord,
  TrackerSightingItem,
  TrailCompanionItem,
} from "../types";
import type { LodgePOI, PointOfInterestMapPin, SafetyNotice } from "../api";
import { getLocationTrail, mutateRouteWaypoints } from "../api";
import type { MapCommand } from "../lib/mapCommands";
import {
  formatPersonRole,
  MOMENT_KIND_META,
  type MomentKind,
} from "../lib/momentCatalog";
import type { GPSPosition } from "./TravelMap";
import { TravelMap } from "./TravelMap";
import { OfflineContentPanel } from "./OfflineContentPanel";
import { tripDayFromTravel, formatTimeOfDay } from "../utils";
import { filterCurrentlyRelevantPois } from "../lib/poiFilter";
import { filterMappableRecords, mapLabel } from "../lib/mapData";
import { supportsWebGL } from "../lib/webgl";
import { entityMarkerDescriptor, ownPositionEntity } from "../maps/entities/lightweightMarkers";
import { getYouTubeThumbnail, parseNoteMedia } from "../lib/youtube";
import { YouTubeModalPlayer } from "./YouTubeModalPlayer";
import { generateCurvedTrail, snapToRoadNetwork } from "../maps/trails/trailGeometry";
import "./PolarstepsMap.css";

// ---------------------------------------------------------------------------
// Props
// ---------------------------------------------------------------------------

type PolarstepsMapProps = {
  safariCase: SafariCase;
  lodges: LodgePOI[];
  /** Points of interest / dated events (same shape TravelMap accepts). */
  pointsOfInterest?: PointOfInterestMapPin[];
  /** Photo waypoints — the client's recorded sightings, shown as photo
   *  bubbles along the trail. TravelMap has no equivalent layer. */
  sightings?: SightingRecord[];
  currentPosition: GPSPosition | null;
  online: boolean;
  onLayerToggle?: (layer: string, visible: boolean) => void;
  proposalToken?: string | null;
  mapCommands?: MapCommand[];
  /** 1-based current trip day (from `tripDayFromTravel`), passed down by
   *  `InTripView`. When set, the rendered POIs are scoped to the current
   *  day's itinerary stop (the lodge waypoint whose `day === currentDay`),
   *  so only that park's POIs are shown. Falls back to the internally
   *  computed day when omitted. */
  currentDay?: number;
  /** Trip-day-scoped safety notices pinned to map locations, shown as a
   *  separate toggleable layer (danger/warning/info markers with popups).
   *  Fetched upstream by `InTripView` via `getNotices`. */
  notices?: SafetyNotice[];
  /** Memoir mode keeps the full published curated context visible while the
   * selected day still drives the route/replay state. */
  scopePoisToCurrentDay?: boolean;
  /** Controlled journal selection supplied by the in-trip story surface. */
  selectedSightingId?: string | null;
  onSelectSighting?: (id: string | null) => void;
  onCaseUpdated?: (envelope: CaseEnvelope) => void;
  trailCompanions?: TrailCompanionItem[];
  trailPulse?: TrackerSightingItem[];
  onLogEncounter?: (companion: TrailCompanionItem) => void;
  onForkPulseSighting?: (item: TrackerSightingItem) => void;
};

// ---------------------------------------------------------------------------
// Layer state
// ---------------------------------------------------------------------------

interface LayerVisibility {
  trail: boolean;
  photos: boolean;
  lodges: boolean;
  pois: boolean;
  wildlife: boolean;
  companions: boolean;
  pulse: boolean;
  topo: boolean;
  satellite: boolean;
  notices: boolean;
}

const DEFAULT_LAYERS: LayerVisibility = {
  trail: true,
  photos: true,
  lodges: true,
  pois: true,
  wildlife: true,
  companions: true,
  pulse: true,
  topo: false,
  satellite: false,
  notices: true,
};

const LAYER_PILLS: { key: keyof LayerVisibility; label: string; cls: string }[] = [
  { key: "trail", label: "Trail", cls: "trail" },
  { key: "photos", label: "Moments", cls: "photos" },
  { key: "lodges", label: "Huts & Lodges", cls: "lodges" },
  { key: "companions", label: "People Live", cls: "companions" },
  { key: "pulse", label: "Trail Pulse", cls: "pulse" },
  { key: "pois", label: "POIs", cls: "pois" },
  { key: "wildlife", label: "Wildlife areas", cls: "wildlife" },
  { key: "notices", label: "Notices", cls: "notices" },
  { key: "topo", label: "Topo", cls: "topo" },
  { key: "satellite", label: "Satellite", cls: "satellite" },
];

// ---------------------------------------------------------------------------
// Constants — tiles, palette, defaults, offline cache interceptor
// ---------------------------------------------------------------------------

const MAPBOX_DEFAULT_TOKEN =
  (import.meta as unknown as { env?: Record<string, string | undefined> }).env?.VITE_MAPBOX_PUBLIC_TOKEN || "keyless-raster-shim";
if (mapboxgl) {
  mapboxgl.accessToken = MAPBOX_DEFAULT_TOKEN;
}

// Global offline cache tile interceptor & keyless Mapbox GL v3 session shim:
// 1. Serves downloaded map tiles directly from `offline-map-tiles-v1` Cache API.
// 2. Intercepts Mapbox GL v3 telemetry/session pings (`api.mapbox.com/map-sessions`
//    and `events.mapbox.com`) so raster OpenStreetMap / Esri layers render with
//    zero Mapbox API key dependency and never trigger 401 fallbacks.
if (typeof window !== "undefined" && !(window as unknown as { __safariTileFetchPatched?: boolean }).__safariTileFetchPatched) {
  (window as unknown as { __safariTileFetchPatched?: boolean }).__safariTileFetchPatched = true;
  const originalFetch = window.fetch.bind(window);
  window.fetch = async (input, init) => {
    const url = typeof input === "string" ? input : input instanceof Request ? input.url : "";
    if (
      url.includes("api.mapbox.com/map-sessions") ||
      url.includes("events.mapbox.com")
    ) {
      return new Response("{}", {
        status: 200,
        headers: { "Content-Type": "application/json" },
      });
    }
    if ((url.includes("/api/map-tile/") || url.includes("arcgisonline.com")) && typeof caches !== "undefined") {
      try {
        const cache = await caches.open("offline-map-tiles-v1");
        const match =
          (await cache.match(url)) ||
          (await cache.match(new URL(url, window.location.href).pathname));
        if (match) return match.clone();
      } catch {
        // Fall back to network
      }
    }
    return originalFetch(input, init);
  };
}

const OSM_TILE_URLS = [
  "https://services.arcgisonline.com/ArcGIS/rest/services/World_Topo_Map/MapServer/tile/{z}/{y}/{x}",
];
const OSM_ATTRIBUTION =
  'Tiles &copy; <a href="https://www.esri.com/">Esri</a> &mdash; Esri, DeLorme, NAVTEQ, TomTom, Intermap, iPC, USGS, FAO, NPS, NRCAN, GeoBase, Kadaster NL, Ordnance Survey, Esri Japan, METI';
const PROXY_TILE_URL =
  typeof window !== "undefined"
    ? `${window.location.origin}${(window as unknown as { __APP_BASE_PATH__?: string }).__APP_BASE_PATH__ || ""}/api/map-tile/mapbox/{z}/{x}/{y}`
    : "/api/map-tile/mapbox/{z}/{x}/{y}";
const MAPBOX_ATTRIBUTION =
  '© <a href="https://www.mapbox.com/about/maps/">Mapbox</a> ' +
  '© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors ' +
  '<a href="https://www.mapbox.com/map-feedback/">Improve this map</a>';

const BG_CREAM = "#FAF3E0";
const TRAIL_DONE = "#C08A2D"; // champagne gold — completed portion
const TRAIL_UP = "#E8B47C"; // warm luminous gold — upcoming portion

// Mapbox uses [lng, lat]; Leaflet (TravelMap) uses [lat, lng]. East Africa safari center.
const DEFAULT_CENTER: [number, number] = [35.0, -2.0];
const DEFAULT_ZOOM = 7;

// ---------------------------------------------------------------------------
// Inline marker / icon SVGs (reused from the product's existing icon set)
// ---------------------------------------------------------------------------

const LODGE_PIN_SVG =
  '<svg class="ps-lodge-pin" width="28" height="36" viewBox="0 0 28 36" fill="none">' +
  '<path d="M14 0C6.3 0 0 6.3 0 14c0 10.5 14 22 14 22s14-11.5 14-22C28 6.3 21.7 0 14 0z" ' +
  'fill="var(--brand-terracotta)" stroke="#fff" stroke-width="1.5"/>' +
  '<circle cx="14" cy="13" r="5" fill="#fff"/></svg>';

const POI_SVG =
  '<svg width="26" height="26" viewBox="0 0 26 26" fill="none">' +
  '<circle cx="13" cy="13" r="11" fill="var(--brand-gold)" stroke="#fff" stroke-width="2"/>' +
  '<circle cx="13" cy="13" r="4" fill="#fff"/></svg>';

const WILDLIFE_SVG =
  '<svg width="26" height="26" viewBox="0 0 26 26" fill="none">' +
  '<circle cx="13" cy="13" r="11" fill="var(--brand-sage)" stroke="#fff" stroke-width="2"/>' +
  '<circle cx="13" cy="13" r="4" fill="#fff"/></svg>';

const CAM_SVG =
  '<svg class="ps-cam" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" ' +
  'stroke-linecap="round" stroke-linejoin="round">' +
  '<path d="M4 7h3l1.5-2h7L17 7h3a1 1 0 0 1 1 1v10a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V8a1 1 0 0 1 1-1Z"/>' +
  '<circle cx="12" cy="12.5" r="3.4"/></svg>';

// Safety-notice marker icons — urgency drives the shape/colour so a danger
// notice reads as more prominent than an info one at a glance. Danger uses a
// larger warning triangle than warning; info uses a blue circle.
const NOTICE_DANGER_SVG =
  '<svg class="ps-notice-mk ps-notice-danger" width="34" height="34" viewBox="0 0 24 24" fill="none">' +
  '<path d="M10.3 3.9 1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0Z" ' +
  'fill="#c0392b" stroke="#fff" stroke-width="1.6" stroke-linejoin="round"/>' +
  '<path d="M12 9v5" stroke="#fff" stroke-width="2.4" stroke-linecap="round"/>' +
  '<circle cx="12" cy="17.2" r="1.3" fill="#fff"/></svg>';

const NOTICE_WARNING_SVG =
  '<svg class="ps-notice-mk ps-notice-warning" width="28" height="28" viewBox="0 0 24 24" fill="none">' +
  '<path d="M10.3 3.9 1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0Z" ' +
  'fill="#d68910" stroke="#fff" stroke-width="1.4" stroke-linejoin="round"/>' +
  '<path d="M12 9v5" stroke="#fff" stroke-width="2.2" stroke-linecap="round"/>' +
  '<circle cx="12" cy="17.2" r="1.2" fill="#fff"/></svg>';

const NOTICE_INFO_SVG =
  '<svg class="ps-notice-mk ps-notice-info" width="26" height="26" viewBox="0 0 24 24" fill="none">' +
  '<circle cx="12" cy="12" r="10.5" fill="#2b6cb0" stroke="#fff" stroke-width="1.4"/>' +
  '<path d="M12 11v6" stroke="#fff" stroke-width="2.2" stroke-linecap="round"/>' +
  '<circle cx="12" cy="7.6" r="1.2" fill="#fff"/></svg>';

function noticeIcon(n: SafetyNotice): string {
  if (n.urgency === "danger") return NOTICE_DANGER_SVG;
  if (n.urgency === "warning") return NOTICE_WARNING_SVG;
  return NOTICE_INFO_SVG;
}

function urgencyLabel(u: SafetyNotice["urgency"]): string {
  return u === "danger" ? "Danger" : u === "warning" ? "Warning" : "Info";
}

/** Human-readable "expires <date>" / "no expiry" label for a notice popup. */
function noticeExpiryLabel(expiresAt: string | null): string | null {
  if (!expiresAt) return null;
  const t = parseMs(expiresAt);
  if (t == null) return null;
  try {
    return `Expires ${new Date(t).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" })}`;
  } catch {
    return `Expires ${expiresAt}`;
  }
}

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

const ESC_MAP: Record<string, string> = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" };
function esc(value: string | null | undefined): string {
  return (value ?? "").replace(/[&<>"]/g, (c) => ESC_MAP[c]);
}

function shortName(name: string, max = 22): string {
  return name.length > max ? name.slice(0, max - 1) + "…" : name;
}

/** Mapbox visibility string helper (keeps the literal type narrow for the API). */
function vis(on: boolean): "visible" | "none" {
  return on ? "visible" : "none";
}

function parseMs(iso: string | null | undefined): number | null {
  if (!iso) return null;
  const t = Date.parse(iso);
  return Number.isNaN(t) ? null : t;
}

/** UTC midnight (epoch ms) of the trip day `day` (1-based) relative to travel_date. */
function dayStartTimeMs(travelDate: string | null, day: number): number {
  if (!travelDate) return day * 86_400_000;
  const parts = travelDate.split("-").map(Number);
  if (parts.length < 3 || parts.some((n) => Number.isNaN(n))) return day * 86_400_000;
  const [y, m, d] = parts;
  return Date.UTC(y, m - 1, d + (day - 1));
}

/** 1-based trip day of a sighting, relative to travel_date (UTC, like
 *  utils.tripDayFromTravel but anchored to the sighting's captured_at). */
function dayOffsetFromTravel(travelDate: string | null, isoTs: string | null): number | null {
  if (!travelDate || !isoTs) return null;
  const start = parseMs(travelDate);
  const when = parseMs(isoTs);
  if (start == null || when == null) return null;
  const utcStart = Date.UTC(new Date(travelDate).getUTCFullYear(), new Date(travelDate).getUTCMonth(), new Date(travelDate).getUTCDate());
  const utcWhen = Date.UTC(new Date(isoTs).getUTCFullYear(), new Date(isoTs).getUTCMonth(), new Date(isoTs).getUTCDate());
  const diff = utcWhen - utcStart;
  if (diff < 0) return null;
  return Math.floor(diff / 86_400_000) + 1;
}

/** UTC midnight (epoch ms) for any parseable ISO timestamp. */
function utcMidnightMs(isoTs: string | null | undefined): number | null {
  if (!isoTs) return null;
  const parsed = Date.parse(isoTs);
  if (Number.isNaN(parsed)) return null;
  const d = new Date(parsed);
  return Date.UTC(d.getUTCFullYear(), d.getUTCMonth(), d.getUTCDate());
}

/** Earliest capture UTC midnight across sightings (for relative multi-day inference when travelDate is unset). */
function resolveEarliestSightingDayMs(sightings: SightingRecord[]): number | null {
  let minMs: number | null = null;
  for (const s of sightings) {
    const ms = utcMidnightMs(s.captured_at);
    if (ms != null && (minMs == null || ms < minMs)) minMs = ms;
  }
  return minMs;
}

/** 1-based trip day of a sighting: uses travel_date when valid, otherwise falls back to
 *  calendar-day offset from the earliest captured sighting (bounded to maxDays when known). */
function resolveSightingDay(
  travelDate: string | null,
  isoTs: string | null,
  earliestSightingMs: number | null,
  maxDays?: number | null,
): number {
  const fromTravel = dayOffsetFromTravel(travelDate, isoTs);
  if (fromTravel != null) {
    return maxDays != null && maxDays >= 1 ? Math.min(maxDays, Math.max(1, fromTravel)) : Math.max(1, fromTravel);
  }
  const sMs = utcMidnightMs(isoTs);
  if (sMs != null && earliestSightingMs != null) {
    const inferred = Math.floor((sMs - earliestSightingMs) / 86_400_000) + 1;
    const bounded = Math.max(1, inferred);
    return maxDays != null && maxDays >= 1 ? Math.min(maxDays, bounded) : bounded;
  }
  return 1;
}

function dayDateLabel(travelDate: string | null, day: number): string {
  if (!travelDate) return `Day ${day}`;
  const ms = dayStartTimeMs(travelDate, day);
  try {
    return new Date(ms).toLocaleDateString(undefined, { day: "numeric", month: "short", timeZone: "UTC" });
  } catch {
    return `Day ${day}`;
  }
}

function formatDayDate(iso: string): string {
  try {
    return new Date(iso).toLocaleDateString(undefined, { day: "numeric", month: "short" });
  } catch {
    return iso;
  }
}

function boundsOf(coords: [number, number][]): [number, number, number, number] {
  let minLng = Infinity;
  let minLat = Infinity;
  let maxLng = -Infinity;
  let maxLat = -Infinity;
  for (const [lng, lat] of coords) {
    if (lng < minLng) minLng = lng;
    if (lat < minLat) minLat = lat;
    if (lng > maxLng) maxLng = lng;
    if (lat > maxLat) maxLat = lat;
  }
  return [minLng, minLat, maxLng, maxLat];
}

// ---------------------------------------------------------------------------
// Trail gradient — two-tone via line-progress (terracotta done → gold upcoming)
// ---------------------------------------------------------------------------

function trailGradient(progress: number): Expression {
  const p = Math.max(0, Math.min(1, progress));
  if (p <= 0.001) {
    return ["interpolate", ["linear"], ["line-progress"], 0, TRAIL_UP, 1, TRAIL_UP];
  }
  if (p >= 0.999) {
    return ["interpolate", ["linear"], ["line-progress"], 0, TRAIL_DONE, 1, TRAIL_DONE];
  }
  const p0 = Math.max(0.0001, Math.min(0.9997, p - 0.0001));
  const p1 = Math.max(p0 + 0.0001, Math.min(0.9999, p + 0.0001));
  return [
    "interpolate",
    ["linear"],
    ["line-progress"],
    0,
    TRAIL_DONE,
    p0,
    TRAIL_DONE,
    p1,
    TRAIL_UP,
    1,
    TRAIL_UP,
  ];
}

// ---------------------------------------------------------------------------
// Waypoints + day cards (derived from lodges + sightings + travel_date)
// ---------------------------------------------------------------------------

interface Waypoint {
  id: string;
  kind: "lodge" | "sighting";
  day: number;
  time: number;
  lng: number;
  lat: number;
  label: string;
  lodge?: LodgePOI;
  sighting?: SightingRecord;
}

interface DayCardData {
  day: number;
  dateLabel: string;
  isToday: boolean;
  route: string;
  lodgeName: string | null;
  lodgeDone: boolean;
  status: "done" | "current" | "upcoming";
  photoCount: number;
  sightingCount: number;
  waypoint: Waypoint | null;
  firstPhotoUrl: string | null;
  daySightings: SightingRecord[];
  segClass: "done" | "up" | "idle";
}

/** Chronological journey waypoints = lodges (itinerary order) + sightings
 *  (by captured_at), sorted by trip day then time. Drives both the trail
 *  LineString and the "Play trail" flyTo sequence. */
function buildWaypoints(
  lodges: LodgePOI[],
  sightings: SightingRecord[],
  travelDate: string | null,
  maxDays?: number | null,
): Waypoint[] {
  const wps: Waypoint[] = [];
  const earliestSightingMs = resolveEarliestSightingDayMs(sightings);
  let dayCursor = 0;
  for (const lodge of lodges) {
    const day = dayCursor + 1;
    if (lodge.lat != null && lodge.lng != null) {
      wps.push({
        id: `lodge:${lodge.id}`,
        kind: "lodge",
        day,
        time: dayStartTimeMs(travelDate, day),
        lng: lodge.lng,
        lat: lodge.lat,
        label: lodge.name,
        lodge,
      });
    }
    // Advance the day cursor by nights even for lodges without coords, so
    // day numbering for later lodges / sightings stays consistent.
    dayCursor += Math.max(0, lodge.nights);
  }
  for (const s of sightings) {
    if (s.lat == null || s.lng == null) continue;
    const day = resolveSightingDay(travelDate, s.captured_at, earliestSightingMs, maxDays);
    wps.push({
      id: `sighting:${s.id}`,
      kind: "sighting",
      day,
      time: parseMs(s.captured_at) ?? dayStartTimeMs(travelDate, day),
      lng: s.lng,
      lat: s.lat,
      label: s.note ?? "Sighting",
      sighting: s,
    });
  }
  wps.sort((a, b) => a.day - b.day || a.time - b.time || (a.kind === "lodge" ? -1 : 1));
  return wps;
}

/** Day-by-day timeline cards. Days are derived from lodge nights
 *  (total days = nights + 1, or preferences.duration_days when set). */
function buildDayCards(
  lodges: LodgePOI[],
  sightings: SightingRecord[],
  travelDate: string | null,
  currentDay: number,
  durationDays: number | null,
): DayCardData[] {
  const totalNights = lodges.reduce((sum, l) => sum + Math.max(0, l.nights), 0);
  const totalDays = durationDays ?? (lodges.length ? totalNights + 1 : 1);
  const earliestSightingMs = resolveEarliestSightingDayMs(sightings);

  const lodgeForDay = new Map<number, LodgePOI>();
  let cursor = 0;
  for (const lodge of lodges) {
    for (let k = 1; k <= Math.max(0, lodge.nights); k++) lodgeForDay.set(cursor + k, lodge);
    cursor += Math.max(0, lodge.nights);
  }
  const lastLodge = lodges[lodges.length - 1] ?? null;

  const sightingsByDay = new Map<number, SightingRecord[]>();
  for (const s of sightings) {
    const d = resolveSightingDay(travelDate, s.captured_at, earliestSightingMs, totalDays);
    if (!sightingsByDay.has(d)) sightingsByDay.set(d, []);
    sightingsByDay.get(d)!.push(s);
  }

  const cards: DayCardData[] = [];
  for (let d = 1; d <= totalDays; d++) {
    const lodge = lodgeForDay.get(d) ?? null;
    const prevLodge = lodgeForDay.get(d - 1) ?? null;
    const status: DayCardData["status"] = d < currentDay ? "done" : d === currentDay ? "current" : "upcoming";

    let route: string;
    if (lodge && prevLodge && lodge.id !== prevLodge.id) {
      route = `${shortName(prevLodge.name)} → ${shortName(lodge.name)}`;
    } else if (lodge) {
      route = lodge.park ? `${shortName(lodge.name)} — ${lodge.park}` : shortName(lodge.name);
    } else {
      route = `${lastLodge ? shortName(lastLodge.name) : "Trip"} → Departure`;
    }

    const daySightings = sightingsByDay.get(d) ?? [];
    const photoCount = daySightings.filter((s) => s.photo.has_photo).length;

    let waypoint: Waypoint | null = null;
    if (lodge && lodge.lat != null && lodge.lng != null) {
      waypoint = {
        id: `lodge:${lodge.id}`,
        kind: "lodge",
        day: d,
        time: dayStartTimeMs(travelDate, d),
        lng: lodge.lng,
        lat: lodge.lat,
        label: lodge.name,
        lodge,
      };
    } else {
      const s = daySightings.find((x) => x.lat != null && x.lng != null);
      if (s) {
        waypoint = {
          id: `sighting:${s.id}`,
          kind: "sighting",
          day: d,
          time: parseMs(s.captured_at) ?? dayStartTimeMs(travelDate, d),
          lng: s.lng as number,
          lat: s.lat as number,
          label: s.note ?? "Sighting",
          sighting: s,
        };
      }
    }

    const firstPhotoSighting = daySightings.find((s) => s.photo?.has_photo && s.photo?.url);
    const firstPhotoUrl = firstPhotoSighting?.photo?.url ?? null;

    cards.push({
      day: d,
      dateLabel: status === "current" ? "Today" : dayDateLabel(travelDate, d),
      isToday: status === "current",
      route,
      lodgeName: lodge?.name ?? (d === totalDays ? "Departure" : null),
      lodgeDone: status === "done",
      status,
      photoCount,
      sightingCount: daySightings.length,
      waypoint,
      firstPhotoUrl,
      daySightings,
      segClass: status === "done" ? "done" : "up",
    });
  }
  return cards;
}

// ---------------------------------------------------------------------------
// Map style (programmatic — warm safari base + opt-in satellite raster)
// ---------------------------------------------------------------------------

const STYLE_SPEC = {
  version: 8,
  sources: {
    basemap: {
      type: "raster",
      tiles: OSM_TILE_URLS,
      tileSize: 256,
      maxzoom: 19,
      attribution: OSM_ATTRIBUTION,
    },
    topo: {
      type: "raster",
      tiles: [
        "https://services.arcgisonline.com/ArcGIS/rest/services/World_Topo_Map/MapServer/tile/{z}/{y}/{x}",
      ],
      tileSize: 256,
      maxzoom: 18,
      attribution:
        'Tiles &copy; <a href="https://www.esri.com/">Esri</a> Topographic',
    },
    satellite: {
      type: "raster",
      tiles: [
        "https://services.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
      ],
      tileSize: 256,
      maxzoom: 18,
      attribution:
        'Tiles &copy; <a href="https://www.esri.com/">Esri</a> contributors',
    },
    trail: {
      type: "geojson",
      lineMetrics: true,
      data: { type: "FeatureCollection", features: [] },
    },
    "canonical-spine": {
      type: "geojson",
      data: { type: "FeatureCollection", features: [] },
    },
  },
  layers: [
    { id: "background", type: "background", paint: { "background-color": BG_CREAM } },
    {
      id: "basemap",
      type: "raster",
      source: "basemap",
      paint: { "raster-opacity": 1 },
    },
    {
      id: "topo",
      type: "raster",
      source: "topo",
      paint: { "raster-opacity": 1 },
      layout: { visibility: "none" },
    },
    {
      id: "satellite",
      type: "raster",
      source: "satellite",
      paint: { "raster-opacity": 1 },
      layout: { visibility: "none" },
    },
    {
      id: "canonical-spine-line",
      type: "line",
      source: "canonical-spine",
      paint: {
        "line-color": "#475569",
        "line-width": 2.2,
        "line-dasharray": [3, 3],
        "line-opacity": 0.65,
      },
      layout: { "line-cap": "round", "line-join": "round" },
    },
    {
      id: "trail-glow",
      type: "line",
      source: "trail",
      paint: { "line-color": "#18140f", "line-width": 9, "line-blur": 1, "line-opacity": 0.55 },
      layout: { "line-cap": "round", "line-join": "round" },
    },
    {
      id: "trail-line",
      type: "line",
      source: "trail",
      paint: { "line-width": 4.5, "line-gradient": trailGradient(1) },
      layout: { "line-cap": "round", "line-join": "round" },
    },
  ],
} as unknown as StyleSpecification;

/** Approximate a radius in metres as a polygon for the map command overlay. */
function approximateCircle(lat: number, lng: number, radiusM: number): GeoJSON.Feature<GeoJSON.Polygon> {
  const steps = 48;
  const latRadians = (lat * Math.PI) / 180;
  const points: [number, number][] = [];
  for (let i = 0; i <= steps; i += 1) {
    const angle = (i / steps) * Math.PI * 2;
    points.push([
      lng + (radiusM * Math.cos(angle)) / (111_320 * Math.max(Math.cos(latRadians), 0.01)),
      lat + (radiusM * Math.sin(angle)) / 110_540,
    ]);
  }
  return { type: "Feature", properties: {}, geometry: { type: "Polygon", coordinates: [points] } };
}

function addUncertaintyCircle(
  map: mapboxgl.Map,
  ids: string[],
  location: { lat: number; lng: number; radius_m: number },
  color: string,
): void {
  const id = `command-radius-${ids.length}`;
  map.addSource(id, { type: "geojson", data: approximateCircle(location.lat, location.lng, location.radius_m) });
  map.addLayer({ id, type: "fill", source: id, paint: { "fill-color": color, "fill-opacity": 0.16 } });
  map.addLayer({ id: `${id}-outline`, type: "line", source: id, paint: { "line-color": color, "line-width": 1.5, "line-opacity": 0.8 } });
  ids.push(id, `${id}-outline`);
}

// ---------------------------------------------------------------------------
// Component
// ---------------------------------------------------------------------------

export function PolarstepsMap({
  safariCase,
  lodges,
  pointsOfInterest,
  sightings: sightingsProp,
  currentPosition,
  online,
  onLayerToggle,
  proposalToken,
  mapCommands = [],
  currentDay: currentDayProp,
  notices: noticesProp,
  scopePoisToCurrentDay = true,
  selectedSightingId: selectedSightingIdProp,
  onSelectSighting,
  onCaseUpdated,
  trailCompanions = [],
  trailPulse = [],
  onLogEncounter,
  onForkPulseSighting,
}: PolarstepsMapProps): ReactElement {
  const travelDate = safariCase.travel_date ?? null;
  // The prop (from `InTripView`'s `tripDayFromTravel`) wins when present; fall
  // back to the internally computed day (which defaults to 1) so the timeline
  // / trail keep behaving exactly as before when the prop is omitted.
  const currentDay = currentDayProp ?? tripDayFromTravel(travelDate) ?? 1;
  const durationDays = safariCase.preferences?.duration_days ?? null;

  // Stabilise the optional array props and allow live tourist route editing.
  const [localSightings, setLocalSightings] = useState<SightingRecord[]>(() => sightingsProp ?? []);
  useEffect(() => {
    setLocalSightings(sightingsProp ?? []);
  }, [sightingsProp]);
  const sightings = localSightings;
  const pois = useMemo(() => pointsOfInterest ?? [], [pointsOfInterest]);
  const notices = useMemo(() => noticesProp ?? [], [noticesProp]);

  const [webglSupported] = useState(() => supportsWebGL());
  const [mapReady, setMapReady] = useState(false);
  const [initFailed, setInitFailed] = useState(false);
  const [layers, setLayers] = useState<LayerVisibility>(DEFAULT_LAYERS);
  const [playing, setPlaying] = useState(false);
  const [playStepLabel, setPlayStepLabel] = useState<string | null>(null);
  const [showOfflinePanel, setShowOfflinePanel] = useState(false);
  const [selectedSightingId, setSelectedSightingId] = useState<string | null>(null);
  const effectiveSelectedSightingId = selectedSightingIdProp ?? selectedSightingId;
  const [sheetDismissed, setSheetDismissed] = useState(true);

  useEffect(() => {
    if (selectedSightingIdProp) {
      setSheetDismissed(false);
    }
  }, [selectedSightingIdProp]);
  const [modalVideo, setModalVideo] = useState<{ id?: string | null; url?: string | null; title?: string } | null>(null);
  const [isFullscreen, setIsFullscreen] = useState(false);
  const [isZenMode, setIsZenMode] = useState(false);
  const [timelineCollapsed, setTimelineCollapsed] = useState(false);
  const [activePlaySighting, setActivePlaySighting] = useState<SightingRecord | null>(null);

  // Interactive Route Editor state ("Edit Route / Add Missed Stop")
  const [isEditingRoute, setIsEditingRoute] = useState(false);
  const [hasCustomRouteEdits, setHasCustomRouteEdits] = useState(false);
  const [newStopTitle, setNewStopTitle] = useState("");
  const [newStopDay, setNewStopDay] = useState<number>(1);
  const [newStopLat, setNewStopLat] = useState<string>("");
  const [newStopLng, setNewStopLng] = useState<string>("");
  const [routeEditStatus, setRouteEditStatus] = useState<string | null>(null);

  // Fallback to accepted booking lodges if dedicated lodges prop is not yet populated
  const baseLodges = useMemo(() => {
    if (lodges && lodges.length > 0) return lodges;
    if (safariCase.booking?.lodges && safariCase.booking.lodges.length > 0) {
      return safariCase.booking.lodges.map((l) => ({
        id: l.id || l.name || "lodge",
        name: l.name || "Safari Lodge",
        park: l.park || "",
        country: l.country || "",
        nights: l.nights || 1,
        lat: l.lat ?? null,
        lng: l.lng ?? null,
      }));
    }
    return [];
  }, [lodges, safariCase.booking?.lodges]);
  const [localLodges, setLocalLodges] = useState<LodgePOI[]>(() => baseLodges);
  useEffect(() => {
    setLocalLodges(baseLodges);
  }, [baseLodges]);
  const effectiveLodges = localLodges;

  // GPS trail coordinates (from authoritative case or telemetry endpoint)
  const [gpsTrail, setGpsTrail] = useState<[number, number][]>(() => {
    if (safariCase.location_trail && safariCase.location_trail.length >= 2) {
      return safariCase.location_trail
        .filter((pt) => typeof pt.lng === "number" && typeof pt.lat === "number")
        .map((pt) => [pt.lng, pt.lat] as [number, number]);
    }
    return [];
  });

  useEffect(() => {
    let cancelled = false;
    getLocationTrail(safariCase.id, proposalToken || safariCase.access_token)
      .then((data) => {
        if (cancelled) return;
        if (data.trail && data.trail.length >= 2) {
          const coords = data.trail
            .filter((pt) => typeof pt.lng === "number" && typeof pt.lat === "number")
            .map((pt) => [pt.lng, pt.lat] as [number, number]);
          if (coords.length >= 2) {
            setGpsTrail(coords);
          }
        }
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [safariCase.id, proposalToken, safariCase.access_token]);

  // Derived data
  const earliestSightingMs = useMemo(
    () => resolveEarliestSightingDayMs(sightings),
    [sightings],
  );
  const waypoints = useMemo(
    () => buildWaypoints(effectiveLodges, sightings, travelDate, durationDays),
    [effectiveLodges, sightings, travelDate, durationDays],
  );
  // Parks associated with the current trip day's itinerary stop — the lodge
  // waypoints whose `day === currentDay`. Used to scope the POI layer so only
  // the current day's park's POIs are shown (per the trip-day-scoped map
  // requirement). Empty when the current day has no lodge waypoint (e.g. an
  // unknown/late day), in which case POI scoping is skipped (all POIs shown).
  const currentDayParks = useMemo(() => {
    const parks = new Set<string>();
    for (const wp of waypoints) {
      if (wp.day === currentDay && wp.kind === "lodge" && wp.lodge?.park) {
        parks.add(wp.lodge.park);
      }
    }
    return parks;
  }, [waypoints, currentDay]);
  // POIs scoped to the current day's park(s). Only applied when the
  // `currentDay` prop was explicitly provided (so non-InTrip callers that
  // mount this map without a day keep showing every POI). When the day is set
  // but no park matches, fall back to all POIs so the layer never goes blank.
  const visiblePois = useMemo(() => {
    const relevant = filterMappableRecords(filterCurrentlyRelevantPois(pois));
    if (!scopePoisToCurrentDay || currentDayProp == null || currentDayParks.size === 0) return relevant;
    const scoped = relevant.filter((poi) => poi.park != null && currentDayParks.has(poi.park));
    return scoped.length > 0 ? scoped : relevant;
  }, [pois, currentDayParks, currentDayProp, scopePoisToCurrentDay]);
  const mappableLodges = useMemo(() => filterMappableRecords(effectiveLodges), [effectiveLodges]);
  const mappableNotices = useMemo(() => filterMappableRecords(notices), [notices]);
  const realProgress = useMemo(() => {
    if (waypoints.length < 2) return 1;
    let lastDoneIdx = -1;
    for (let i = 0; i < waypoints.length; i++) {
      if (waypoints[i].day <= currentDay) lastDoneIdx = i;
    }
    if (lastDoneIdx < 0) return 0;
    return lastDoneIdx / (waypoints.length - 1);
  }, [waypoints, currentDay]);
  const dayCards = useMemo(
    () => buildDayCards(effectiveLodges, sightings, travelDate, currentDay, durationDays),
    [effectiveLodges, sightings, travelDate, currentDay, durationDays],
  );
  const currentLodgeId = useMemo(() => {
    let cursor = 0;
    for (const lodge of effectiveLodges) {
      const start = cursor + 1;
      const end = cursor + Math.max(0, lodge.nights);
      if (currentDay >= start && currentDay <= end) return lodge.id;
      cursor += Math.max(0, lodge.nights);
    }
    return null;
  }, [effectiveLodges, currentDay]);
  const currentPlace = useMemo(() => {
    const lodge = effectiveLodges.find((l) => l.id === currentLodgeId);
    return lodge?.name ?? "On safari";
  }, [effectiveLodges, currentLodgeId]);
  const selectedSighting = useMemo(
    () => sightings.find((s) => s.id === effectiveSelectedSightingId) ?? null,
    [sightings, effectiveSelectedSightingId],
  );

  // Refs — map instance, marker handles, playback timers.
  const containerRef = useRef<HTMLDivElement | null>(null);
  const mapRef = useRef<mapboxgl.Map | null>(null);
  const markerRefs = useRef<mapboxgl.Marker[]>([]);
  const commandMarkerRefs = useRef<mapboxgl.Marker[]>([]);
  const photoElsRef = useRef<Map<string, HTMLElement>>(new Map());
  const lodgeElsRef = useRef<HTMLElement[]>([]);
  const poiElsRef = useRef<HTMLElement[]>([]);
  const noticeElsRef = useRef<HTMLElement[]>([]);
  const companionElsRef = useRef<HTMLElement[]>([]);
  const pulseElsRef = useRef<HTMLElement[]>([]);
  const commandElsRef = useRef<HTMLElement[]>([]);
  const commandOverlayIdsRef = useRef<string[]>([]);
  const posElRef = useRef<HTMLElement | null>(null);
  const hasFitRef = useRef(false);
  const playTimerRef = useRef<number | null>(null);
  const playingRef = useRef(false);
  const playMarkerRef = useRef<mapboxgl.Marker | null>(null);
  const prevSelRef = useRef<string | null>(null);
  const prevDayPropRef = useRef<number | undefined>(currentDayProp);

  // Mirror derived values into refs so the stable playback callbacks read the
  // latest data without re-creating on every change.
  const waypointsRef = useRef(waypoints);
  waypointsRef.current = waypoints;
  const realProgressRef = useRef(realProgress);
  realProgressRef.current = realProgress;

  // -------------------------------------------------------------------------
  // Stable callbacks (declared before the effects that reference them).
  // -------------------------------------------------------------------------
  const selectSighting = useCallback((s: SightingRecord | null) => {
    setSelectedSightingId(s?.id ?? null);
    setSheetDismissed(!s);
    onSelectSighting?.(s?.id ?? null);
  }, [onSelectSighting]);

  const closeSheet = useCallback(() => {
    setSheetDismissed(true);
    selectSighting(null);
  }, [selectSighting]);

  const stopPlay = useCallback(() => {
    if (playTimerRef.current != null) {
      clearTimeout(playTimerRef.current);
      playTimerRef.current = null;
    }
    if (playMarkerRef.current) {
      playMarkerRef.current.remove();
      playMarkerRef.current = null;
    }
    playingRef.current = false;
    setPlaying(false);
    setPlayStepLabel(null);
    setActivePlaySighting(null);
    const map = mapRef.current;
    if (map && map.getSource("trail")) {
      map.setPaintProperty("trail-line", "line-gradient", trailGradient(realProgressRef.current));
    }
  }, []);

  const playTrail = useCallback(() => {
    const map = mapRef.current;
    const rawWps = waypointsRef.current;
    if (!map || rawWps.length === 0 || playingRef.current) return;

    // Deduplicate co-located lodge+sighting stops so playback flows smoothly
    // from start to end without pausing twice at the exact same coordinate.
    const wps: Waypoint[] = [];
    for (const wp of rawWps) {
      const prev = wps[wps.length - 1];
      if (prev && Math.hypot(wp.lng - prev.lng, wp.lat - prev.lat) < 0.0008) {
        if (wp.sighting && !prev.sighting) {
          wps[wps.length - 1] = wp;
        }
        continue;
      }
      wps.push(wp);
    }

    playingRef.current = true;
    setPlaying(true);
    setSheetDismissed(true);

    // Create a live traveler cursor marker that moves chronologically from Stop 1 to Stop N
    if (playMarkerRef.current) {
      playMarkerRef.current.remove();
    }
    const cursorEl = document.createElement("div");
    cursorEl.className = "ps-play-cursor-mk";
    cursorEl.innerHTML =
      `<div class="ps-play-cursor-ring"></div>` +
      `<div class="ps-play-cursor-core"><svg width="11" height="11" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><polygon points="6 4 20 12 6 20 6 4"/></svg></div>`;
    playMarkerRef.current = new mapboxgl.Marker(cursorEl, { anchor: "center" })
      .setLngLat([wps[0].lng, wps[0].lat])
      .addTo(map);

    const n = wps.length;
    let i = 0;
    const step = () => {
      if (!playingRef.current) return;
      const wp = wps[i];
      const cleanLabel = parseNoteMedia(wp.label).cleanNote || wp.label;
      setPlayStepLabel(`Playing Day ${wp.day} (${i + 1}/${n}) · ${cleanLabel.slice(0, 38)}`);
      playMarkerRef.current?.setLngLat([wp.lng, wp.lat]);
      if (wp.sighting) {
        setSelectedSightingId(wp.sighting.id);
        setActivePlaySighting(wp.sighting);
      } else {
        setActivePlaySighting(null);
      }
      map.flyTo({ center: [wp.lng, wp.lat], zoom: 13.5, duration: 1650, essential: true });
      if (map.getSource("trail")) {
        map.setPaintProperty("trail-line", "line-gradient", trailGradient(n > 1 ? i / (n - 1) : 1));
      }
      i += 1;
      if (i < n) {
        playTimerRef.current = window.setTimeout(step, 2000);
      } else {
        playTimerRef.current = window.setTimeout(() => {
          if (playMarkerRef.current) {
            playMarkerRef.current.remove();
            playMarkerRef.current = null;
          }
          playingRef.current = false;
          setPlaying(false);
          setPlayStepLabel(null);
          setActivePlaySighting(null);
          if (map.getSource("trail")) {
            map.setPaintProperty("trail-line", "line-gradient", trailGradient(realProgressRef.current));
          }
        }, 1900);
      }
    };
    step();
  }, []);

  const toggleLayer = useCallback(
    (key: keyof LayerVisibility) => {
      setLayers((prev) => {
        const next = { ...prev, [key]: !prev[key] };
        onLayerToggle?.(key, next[key]);
        return next;
      });
    },
    [onLayerToggle],
  );

  // -------------------------------------------------------------------------
  // Initialise the Mapbox GL map. Re-runs if connectivity returns so a map
  // created while offline gets a fresh canvas once tiles can load.
  // -------------------------------------------------------------------------
  useEffect(() => {
    if (!webglSupported) return;
    const container = containerRef.current;
    if (!container || mapRef.current) return;

    let map: mapboxgl.Map;
    try {
      map = new mapboxgl.Map({
        container,
        style: STYLE_SPEC,
        center: DEFAULT_CENTER,
        zoom: DEFAULT_ZOOM,
        maxZoom: 19,
        pitch: 0,
      });
    } catch (err) {
      console.warn("Mapbox GL init failed, falling back to 2D travel map:", err);
      setInitFailed(true);
      return;
    }
    mapRef.current = map;
    (window as unknown as { _psMap?: mapboxgl.Map })._psMap = map;
    const canvas = map.getCanvas();
    canvas.style.cursor = "grab";

    const handleContextLost = (e: Event) => {
      e.preventDefault();
      console.warn("Mapbox GL WebGL context lost; gracefully activating 2D travel map fallback.");
      setInitFailed(true);
    };
    canvas.addEventListener("webglcontextlost", handleContextLost, false);

    const onReady = () => {
      map.resize();
      setMapReady(true);
    };

    map.on("style.load", () => {
      onReady();
    });

    map.on("load", () => {
      onReady();
    });

    map.on("error", (e) => {
      console.debug("Mapbox GL tile / style event:", e.error);
      const msg = e.error?.message || "";
      const status = (e.error as unknown as { status?: number })?.status;
      if (
        msg.includes("WebGL context was lost") ||
        msg.includes("Failed to initialize WebGL") ||
        status === 401 ||
        status === 403 ||
        msg.includes("access token") ||
        msg.includes("Forbidden") ||
        msg.includes("Unauthorized")
      ) {
        console.warn("Mapbox error or token restriction detected; gracefully falling back to 2D Leaflet travel map:", e.error);
        setInitFailed(true);
      }
    });

    // ResizeObserver ensures canvas always measures container correctly
    const resizeObserver = new ResizeObserver(() => {
      if (mapRef.current) {
        mapRef.current.resize();
      }
    });
    resizeObserver.observe(container);

    return () => {
      canvas.removeEventListener("webglcontextlost", handleContextLost);
      resizeObserver.disconnect();
      if (playTimerRef.current != null) clearTimeout(playTimerRef.current);
      playingRef.current = false;
      map.remove();
      mapRef.current = null;
      setMapReady(false);
    };
  }, [webglSupported, online]);

  // -------------------------------------------------------------------------
  // Trail line + two-tone gradient + canonical spine comparison + visibility.
  // -------------------------------------------------------------------------
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !mapReady) return;
    const src = map.getSource("trail") as mapboxgl.GeoJSONSource | undefined;
    if (!src) return;
    const visibility = vis(layers.trail);

    const spineSrc = map.getSource("canonical-spine") as mapboxgl.GeoJSONSource | undefined;
    if (spineSrc) {
      if (mappableLodges.length >= 2) {
        const spineCoords = mappableLodges.map((l) => [l.lng, l.lat] as [number, number]);
        spineSrc.setData({
          type: "FeatureCollection",
          features: [
            {
              type: "Feature",
              properties: {},
              geometry: { type: "LineString", coordinates: spineCoords },
            },
          ],
        });
        if (map.getLayer("canonical-spine-line")) {
          map.setLayoutProperty("canonical-spine-line", "visibility", visibility);
        }
      } else {
        spineSrc.setData({ type: "FeatureCollection", features: [] });
        if (map.getLayer("canonical-spine-line")) {
          map.setLayoutProperty("canonical-spine-line", "visibility", "none");
        }
      }
    }

    const pointsToDraw: [number, number][] =
      !hasCustomRouteEdits && gpsTrail.length >= 2
        ? gpsTrail
        : waypoints.length >= 2
        ? waypoints.map((w) => [w.lng, w.lat])
        : [];

    if (pointsToDraw.length >= 2) {
      const roadSnappedCoordinates = snapToRoadNetwork(pointsToDraw);
      const feature: GeoJSON.Feature<GeoJSON.LineString> = {
        type: "Feature",
        properties: {},
        geometry: {
          type: "LineString",
          coordinates: roadSnappedCoordinates,
        },
      };
      src.setData({ type: "FeatureCollection", features: [feature] });
      map.setLayoutProperty("trail-line", "visibility", visibility);
      map.setLayoutProperty("trail-glow", "visibility", visibility);
      // The Play-trail animation owns the gradient while playing; otherwise
      // reflect the real trip progress (terracotta done → gold upcoming).
      if (!playing) {
        map.setPaintProperty("trail-line", "line-gradient", trailGradient(realProgress));
      }
    } else {
      src.setData({ type: "FeatureCollection", features: [] });
      map.setLayoutProperty("trail-line", "visibility", "none");
      map.setLayoutProperty("trail-glow", "visibility", "none");
    }
  }, [mapReady, mappableLodges, waypoints, gpsTrail, hasCustomRouteEdits, realProgress, playing, layers.trail]);

  // Allow clicking on the map to prefill coordinates when Route Editor is open
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !mapReady || !isEditingRoute) return;
    const canvas = map.getCanvas();
    canvas.style.cursor = "crosshair";
    const onMapClick = (e: mapboxgl.MapMouseEvent) => {
      setNewStopLat(e.lngLat.lat.toFixed(5));
      setNewStopLng(e.lngLat.lng.toFixed(5));
      setRouteEditStatus(`Pinned ${e.lngLat.lat.toFixed(4)}°, ${e.lngLat.lng.toFixed(4)}° — ready to insert.`);
    };
    map.on("click", onMapClick);
    return () => {
      canvas.style.cursor = "grab";
      map.off("click", onMapClick);
    };
  }, [mapReady, isEditingRoute]);

  const handleAddMissedStop = useCallback(async () => {
    const lat = parseFloat(newStopLat);
    const lng = parseFloat(newStopLng);
    if (Number.isNaN(lat) || Number.isNaN(lng)) {
      setRouteEditStatus("Click anywhere on the map or enter valid Latitude & Longitude.");
      return;
    }
    const title = newStopTitle.trim() || `Day ${newStopDay} Waypoint`;
    const tsMs = dayStartTimeMs(travelDate, newStopDay) + 2 * 3600_000;
    const tempId = `custom-${Date.now()}`;
    const optimisticSighting: SightingRecord = {
      id: tempId,
      captured_at: new Date(tsMs).toISOString(),
      note: title,
      lat,
      lng,
      accuracy_m: 5.0,
      photo: { has_photo: false, url: null, content_type: null, is_video: false },
      heading_deg: null,
      location_source: "client_gps",
      location_discrepancy: false,
      recorded_by: "You",
      synced_at: new Date().toISOString(),
    };
    setHasCustomRouteEdits(true);
    setLocalSightings((prev) => [...prev, optimisticSighting]);
    setNewStopTitle("");
    setRouteEditStatus(`Added "${title}" to Day ${newStopDay} — route spline updated.`);
    try {
      const env = await mutateRouteWaypoints(
        safariCase.id,
        { action: "add_stop", title, note: title, day: newStopDay, lat, lng },
        proposalToken || safariCase.access_token,
      );
      if (env.case?.sightings) {
        setLocalSightings(env.case.sightings);
      }
      onCaseUpdated?.(env);
    } catch {
      // Optimistic local state already updated
    }
  }, [newStopLat, newStopLng, newStopTitle, newStopDay, travelDate, safariCase.id, safariCase.access_token, proposalToken, onCaseUpdated]);

  const handleUpdateStopDay = useCallback(
    async (wp: Waypoint, nextDay: number) => {
      if (wp.kind !== "sighting" || !wp.sighting) return;
      const sId = wp.sighting.id;
      const tsMs = dayStartTimeMs(travelDate, nextDay) + 2 * 3600_000;
      const nextIso = new Date(tsMs).toISOString();
      setHasCustomRouteEdits(true);
      setLocalSightings((prev) =>
        prev.map((s) => (s.id === sId ? { ...s, captured_at: nextIso } : s)),
      );
      setRouteEditStatus(`Moved "${parseNoteMedia(wp.label).cleanNote || wp.label}" to Day ${nextDay}.`);
      try {
        const env = await mutateRouteWaypoints(
          safariCase.id,
          { action: "update_stop", stop_id: sId, kind: "sighting", day: nextDay, lat: wp.lat, lng: wp.lng },
          proposalToken || safariCase.access_token,
        );
        onCaseUpdated?.(env);
      } catch {
        // Optimistic update already applied
      }
    },
    [travelDate, safariCase.id, safariCase.access_token, proposalToken, onCaseUpdated],
  );

  const handleDeleteStop = useCallback(
    async (wp: Waypoint) => {
      if (wp.kind !== "sighting" || !wp.sighting) return;
      const sId = wp.sighting.id;
      setHasCustomRouteEdits(true);
      setLocalSightings((prev) => prev.filter((s) => s.id !== sId));
      setRouteEditStatus("Removed stop and recalculated route.");
      try {
        const env = await mutateRouteWaypoints(
          safariCase.id,
          { action: "delete_stop", stop_id: sId, kind: "sighting" },
          proposalToken || safariCase.access_token,
        );
        onCaseUpdated?.(env);
      } catch {
        // Optimistic update already applied
      }
    },
    [safariCase.id, safariCase.access_token, proposalToken, onCaseUpdated],
  );

  // -------------------------------------------------------------------------
  // Build / rebuild all upright DOM markers when data changes.
  // (layers intentionally excluded from deps — the layer-display effect below
  //  toggles marker display, so a rebuild on every toggle is unnecessary.)
  // -------------------------------------------------------------------------
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !mapReady) return;

    // Remove previous markers.
    markerRefs.current.forEach((m) => m.remove());
    markerRefs.current = [];
    photoElsRef.current.clear();
    lodgeElsRef.current = [];
    poiElsRef.current = [];
    noticeElsRef.current = [];
    companionElsRef.current = [];
    pulseElsRef.current = [];
    posElRef.current = null;

    // Lodges — terracotta teardrop + name/nights callout (draggable when editing route).
    for (const lodge of mappableLodges) {
      const el = document.createElement("div");
      el.className = "ps-mk ps-lodge-mk ps-dim";
      const nightsLabel =
        lodge.nights > 0 ? `${lodge.nights} night${lodge.nights > 1 ? "s" : ""}` : "Lodge";
      el.innerHTML =
        `<div class="ps-lodge-callout${lodge.id === currentLodgeId ? " current" : ""}">` +
        `<span class="ln">${esc(lodge.name)}</span>` +
        `<span class="lt">${nightsLabel} · ${esc(lodge.park || "")}</span></div>` +
        LODGE_PIN_SVG;
      if (!layers.lodges) el.style.display = "none";
      const m = new mapboxgl.Marker({ element: el, anchor: "bottom", draggable: isEditingRoute })
        .setLngLat([lodge.lng, lodge.lat])
        .addTo(map);
      if (isEditingRoute) {
        m.on("dragend", () => {
          const pos = m.getLngLat();
          setHasCustomRouteEdits(true);
          setLocalLodges((prev) =>
            prev.map((l) => (l.id === lodge.id ? { ...l, lat: pos.lat, lng: pos.lng } : l)),
          );
          setRouteEditStatus(`Updated ${lodge.name} position to ${pos.lat.toFixed(4)}°, ${pos.lng.toFixed(4)}°.`);
          void mutateRouteWaypoints(
            safariCase.id,
            { action: "update_stop", stop_id: lodge.id, kind: "lodge", lat: pos.lat, lng: pos.lng },
            proposalToken || safariCase.access_token,
          ).catch(() => {});
        });
      }
      lodgeElsRef.current.push(el);
      markerRefs.current.push(m);
    }

    // Photo waypoints — sightings with coordinates (draggable when editing route).
    for (const s of sightings) {
      if (s.lat == null || s.lng == null) continue;
      const day = resolveSightingDay(travelDate, s.captured_at, earliestSightingMs, durationDays);
      const mKind: MomentKind = (s.moment_kind as MomentKind | undefined) ?? "fauna";
      const kindMeta = MOMENT_KIND_META[mKind] ?? MOMENT_KIND_META.fauna;
      const el = document.createElement("div");
      el.className = `ps-photo-bubble ps-dim${day === currentDay ? " current" : ""}`;
      el.dataset.momentKind = mKind;
      el.setAttribute("role", "button");
      el.tabIndex = 0;
      el.setAttribute("aria-label", `Day ${day} ${kindMeta.label}: ${s.note ?? "moment"}`);
      const kindBadgeHtml =
        mKind !== "fauna"
          ? `<span class="ps-kind-pill" style="background:${kindMeta.color}">${esc(kindMeta.shortLabel)}</span>`
          : "";
      if (s.photo?.has_photo && s.photo?.url) {
        const pfx = (window as unknown as { __prefixAppPath?: (u: string) => string }).__prefixAppPath;
        const resolvedUrl = typeof pfx === "function" ? pfx(s.photo.url) : s.photo.url;
        el.style.backgroundImage = `url("${resolvedUrl}")`;
        el.classList.add("has-thumb");
        el.innerHTML = `${kindBadgeHtml}<span class="ps-daytag">Day ${day}</span>`;
      } else {
        el.innerHTML = `${kindBadgeHtml}${CAM_SVG}<span class="ps-daytag">Day ${day}</span>`;
      }
      if (!layers.photos) el.style.display = "none";
      const onActivate = () => selectSighting(s);
      el.addEventListener("click", onActivate);
      el.addEventListener("keydown", (e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          onActivate();
        }
      });
      const m = new mapboxgl.Marker({ element: el, anchor: "bottom", draggable: isEditingRoute })
        .setLngLat([s.lng, s.lat])
        .addTo(map);
      if (isEditingRoute) {
        m.on("dragend", () => {
          const pos = m.getLngLat();
          setHasCustomRouteEdits(true);
          setLocalSightings((prev) =>
            prev.map((item) => (item.id === s.id ? { ...item, lat: pos.lat, lng: pos.lng } : item)),
          );
          setRouteEditStatus(`Moved Day ${day} stop to ${pos.lat.toFixed(4)}°, ${pos.lng.toFixed(4)}°.`);
          void mutateRouteWaypoints(
            safariCase.id,
            { action: "update_stop", stop_id: s.id, kind: "sighting", day, lat: pos.lat, lng: pos.lng },
            proposalToken || safariCase.access_token,
          ).catch(() => {});
        });
      }
      photoElsRef.current.set(s.id, el);
      markerRefs.current.push(m);
    }

    // POIs — gold circle + label, with a click popup. Scoped to the current
    // day's park(s) via `visiblePois` when `currentDay` is provided.
    for (const poi of visiblePois) {
      const el = document.createElement("div");
      el.className = "ps-poi-mk ps-mk ps-dim";
      el.innerHTML = `${POI_SVG}<span class="ps-poi-label">${esc(mapLabel(poi.name, "Point of interest"))}</span>`;
      if (!layers.pois) el.style.display = "none";
      const popup = new mapboxgl.Popup({ offset: 14 }).setHTML(
        `<strong>${esc(mapLabel(poi.name, "Point of interest"))}</strong>` +
          (poi.category || poi.park ? `<br>${esc(poi.category)}${poi.park ? ` · ${esc(poi.park)}` : ""}` : "") +
          (poi.description ? `<br>${esc(poi.description)}` : ""),
      );
      const m = new mapboxgl.Marker(el, { anchor: "center" })
        .setLngLat([poi.lng, poi.lat])
        .setPopup(popup)
        .addTo(map);
      poiElsRef.current.push(el);
      markerRefs.current.push(m);
    }

    // Safety notices — urgency-shaped markers (danger/warning/info) with a
    // popup showing name, description, an urgency badge, and expiry time.
    for (const n of mappableNotices) {
      const el = document.createElement("div");
      el.className = "ps-notice-mk-wrap ps-mk ps-dim";
      el.innerHTML = noticeIcon(n);
      if (!layers.notices) el.style.display = "none";
      const expiry = noticeExpiryLabel(n.expires_at);
      const popup = new mapboxgl.Popup({ offset: 16, maxWidth: "260px" }).setHTML(
        `<strong>${esc(mapLabel(n.name, "Safety notice"))}</strong>` +
          `<span class="ps-notice-badge ps-notice-${esc(n.urgency)}">${esc(urgencyLabel(n.urgency))}</span>` +
          (n.park ? `<br><span class="ps-notice-park">${esc(n.park)}</span>` : "") +
          (n.description ? `<br><span class="ps-notice-desc">${esc(n.description)}</span>` : "") +
          (expiry ? `<br><span class="ps-notice-expiry">${esc(expiry)}</span>` : ""),
      );
      const m = new mapboxgl.Marker(el, { anchor: "bottom" })
        .setLngLat([n.lng, n.lat])
        .setPopup(popup)
        .addTo(map);
      noticeElsRef.current.push(el);
      markerRefs.current.push(m);
    }

    // Live opted-in trail companions — interactive 'We Met Here' pins.
    for (const comp of trailCompanions) {
      if (typeof comp.lat !== "number" || typeof comp.lng !== "number") continue;
      const el = document.createElement("div");
      el.className = "ps-companion-mk ps-mk ps-dim";
      el.innerHTML =
        `<span class="ps-companion-dot" aria-hidden="true"></span>` +
        `<span>${esc(comp.display_label.split(" (")[0])}</span>`;
      if (!layers.companions) el.style.display = "none";

      const popupNode = document.createElement("div");
      popupNode.className = "ps-popup-card";
      const titleEl = document.createElement("strong");
      titleEl.textContent = comp.display_label;
      popupNode.appendChild(titleEl);
      const actEl = document.createElement("span");
      actEl.style.fontSize = "11px";
      actEl.style.color = "#57534e";
      actEl.textContent =
        comp.elevation_m != null
          ? `${comp.activity_label} · ${Math.round(comp.elevation_m).toLocaleString()} m`
          : comp.activity_label;
      popupNode.appendChild(actEl);
      if (onLogEncounter) {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "ps-popup-btn";
        btn.textContent = "Log 'We Met Here'";
        btn.addEventListener("click", (ev) => {
          ev.stopPropagation();
          onLogEncounter(comp);
        });
        popupNode.appendChild(btn);
      }

      const popup = new mapboxgl.Popup({ offset: 14, maxWidth: "250px" }).setDOMContent(popupNode);
      const m = new mapboxgl.Marker({ element: el, anchor: "center" })
        .setLngLat([comp.lng, comp.lat])
        .setPopup(popup)
        .addTo(map);
      companionElsRef.current.push(el);
      markerRefs.current.push(m);
    }

    // Park Trail Pulse — non-own 24-72h community wildlife & flora pins.
    for (const pulse of trailPulse) {
      if (pulse.is_own) continue;
      if (typeof pulse.lat !== "number" || typeof pulse.lng !== "number") continue;
      const pKind: MomentKind = (pulse.moment_kind as MomentKind | undefined) ?? "fauna";
      const kindMeta = MOMENT_KIND_META[pKind] ?? MOMENT_KIND_META.fauna;
      const el = document.createElement("div");
      el.className = `ps-pulse-mk ps-mk ps-dim${pulse.sensitive_protected ? " is-protected" : ""}`;
      el.textContent = `${kindMeta.shortLabel}: ${pulse.species_label}`;
      if (!layers.pulse) el.style.display = "none";

      const popupNode = document.createElement("div");
      popupNode.className = "ps-popup-card";
      const titleEl = document.createElement("strong");
      titleEl.textContent = `${pulse.species_label} (${kindMeta.label})`;
      popupNode.appendChild(titleEl);
      const byEl = document.createElement("span");
      byEl.style.fontSize = "11px";
      byEl.style.color = "#57534e";
      byEl.textContent =
        `${pulse.tracker_handle}` +
        (pulse.park_label ? ` · ${pulse.park_label}` : "") +
        (pulse.sensitive_protected ? " · 11 km protected sector" : "");
      popupNode.appendChild(byEl);
      if (pulse.note) {
        const noteEl = document.createElement("span");
        noteEl.style.fontSize = "11.5px";
        noteEl.textContent = pulse.note;
        popupNode.appendChild(noteEl);
      }
      if (onForkPulseSighting) {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "ps-popup-btn secondary";
        btn.textContent = "I saw this too";
        btn.addEventListener("click", (ev) => {
          ev.stopPropagation();
          onForkPulseSighting(pulse);
        });
        popupNode.appendChild(btn);
      }

      const popup = new mapboxgl.Popup({ offset: 14, maxWidth: "260px" }).setDOMContent(popupNode);
      const m = new mapboxgl.Marker({ element: el, anchor: "center" })
        .setLngLat([pulse.lng, pulse.lat])
        .setPopup(popup)
        .addTo(map);
      pulseElsRef.current.push(el);
      markerRefs.current.push(m);
    }

    // Current GPS position — Task 13 lightweight fallback: approved 2D person
    // icon over the existing pulse, with honest provenance in the accessible
    // label (live location, accuracy). Never a 3D asset requirement.
    if (currentPosition) {
      const descriptor = entityMarkerDescriptor(ownPositionEntity(currentPosition));
      const el = document.createElement("div");
      el.className = "ps-pos-mk ps-dim";
      el.setAttribute("role", "img");
      el.setAttribute("aria-label", descriptor.ariaLabel);
      el.title = descriptor.label;
      el.innerHTML =
        `<div style="position:relative;width:20px;height:20px;">` +
        `<div class="ps-position-pulse"></div>` +
        `<img src="${descriptor.iconUrl}" alt="" width="16" height="16" draggable="false" ` +
        `style="position:absolute;left:2px;top:2px;" />` +
        `</div>`;
      posElRef.current = el;
      const m = new mapboxgl.Marker(el, { anchor: "center" })
        .setLngLat([currentPosition.lng, currentPosition.lat])
        .addTo(map);
      markerRefs.current.push(m);
    }
  }, [mapReady, mappableLodges, visiblePois, mappableNotices, sightings, trailCompanions, trailPulse, onLogEncounter, onForkPulseSighting, currentPosition, travelDate, currentDay, currentLodgeId, layers.lodges, layers.photos, layers.pois, layers.notices, layers.companions, layers.pulse, selectSighting, isEditingRoute, safariCase.id, safariCase.access_token, proposalToken]);

  // -------------------------------------------------------------------------
  // Layer visibility — satellite raster + marker group display (including the
  // command overlay elements, which carry a data-layer tag).
  // -------------------------------------------------------------------------
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !mapReady) return;
    if (map.getLayer("topo")) {
      map.setLayoutProperty("topo", "visibility", vis(layers.topo));
    }
    if (map.getLayer("satellite")) {
      map.setLayoutProperty("satellite", "visibility", vis(layers.satellite));
    }
    if (map.getLayer("canonical-spine-line")) {
      map.setLayoutProperty("canonical-spine-line", "visibility", vis(layers.trail));
    }
    const show = (on: boolean) => (on ? "" : "none");
    lodgeElsRef.current.forEach((el) => (el.style.display = show(layers.lodges)));
    poiElsRef.current.forEach((el) => (el.style.display = show(layers.pois)));
    noticeElsRef.current.forEach((el) => (el.style.display = show(layers.notices)));
    photoElsRef.current.forEach((el) => (el.style.display = show(layers.photos)));
    companionElsRef.current.forEach((el) => (el.style.display = show(layers.companions)));
    pulseElsRef.current.forEach((el) => (el.style.display = show(layers.pulse)));
    commandElsRef.current.forEach((el) => {
      const tag = el.dataset.layer;
      const on = tag === "wildlife" ? layers.wildlife : tag === "pois" ? layers.pois : true;
      el.style.display = show(on);
    });
  }, [mapReady, layers]);

  // -------------------------------------------------------------------------
  // Photo selection — dim other markers, highlight the selected bubble, and
  // flyTo it (only when the selection itself changes, not on data updates).
  // -------------------------------------------------------------------------
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !mapReady) return;
    const sId = effectiveSelectedSightingId;

    photoElsRef.current.forEach((el, id) => {
      el.classList.toggle("selected", id === sId);
      el.classList.toggle("dimmed", sId != null && id !== sId);
    });
    lodgeElsRef.current.forEach((el) => el.classList.toggle("dimmed", sId != null));
    poiElsRef.current.forEach((el) => el.classList.toggle("dimmed", sId != null));
    noticeElsRef.current.forEach((el) => el.classList.toggle("dimmed", sId != null));
    commandElsRef.current.forEach((el) => el.classList.toggle("dimmed", sId != null));
    if (posElRef.current) posElRef.current.classList.toggle("dimmed", sId != null);

    if (prevSelRef.current !== sId) {
      prevSelRef.current = sId;
      const s = sightings.find((x) => x.id === sId);
      if (s && s.lat != null && s.lng != null) {
        map.flyTo({ center: [s.lng, s.lat], zoom: 14, duration: 1200, essential: true });
      }
    }
  }, [mapReady, effectiveSelectedSightingId, sightings, lodges, pois, notices, currentPosition]);

  // -------------------------------------------------------------------------
  // Initial fit to the trail / known coordinates (once).
  // -------------------------------------------------------------------------
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !mapReady || hasFitRef.current) return;
    map.resize();
    const coords: [number, number][] = [];
    if (gpsTrail.length >= 2) {
      coords.push(...gpsTrail);
    } else {
      coords.push(...waypoints.map((w) => [w.lng, w.lat] as [number, number]));
    }
    if (currentPosition) coords.push([currentPosition.lng, currentPosition.lat]);
    if (coords.length >= 2) {
      map.fitBounds(boundsOf(coords), { padding: 48, maxZoom: 11 });
      hasFitRef.current = true;
    } else if (coords.length === 1) {
      map.flyTo({ center: coords[0], zoom: 11 });
      hasFitRef.current = true;
    }
  }, [mapReady, waypoints, gpsTrail, currentPosition]);

  // In read-only memoir mode, the selected day is controlled by the external
  // journal rail. Focus it once it changes; manual pan/zoom remains untouched.
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !mapReady || currentDayProp == null) return;
    if (prevDayPropRef.current === currentDayProp) return;
    prevDayPropRef.current = currentDayProp;
    const waypoint = waypoints.find((item) => item.day === currentDayProp);
    if (waypoint) map.flyTo({ center: [waypoint.lng, waypoint.lat], zoom: 13, duration: 900, essential: true });
  }, [mapReady, currentDayProp, waypoints]);

  // -------------------------------------------------------------------------
  // Imperative concierge commands (same set as TravelMap).
  // -------------------------------------------------------------------------
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !mapReady) return;

    // Clear the previous command overlay.
    commandMarkerRefs.current.forEach((m) => m.remove());
    commandMarkerRefs.current = [];
    commandElsRef.current = [];
    commandOverlayIdsRef.current.forEach((id) => {
      if (map.getLayer(id)) map.removeLayer(id);
    });
    commandOverlayIdsRef.current.forEach((id) => {
      if (map.getSource(id)) map.removeSource(id);
    });
    commandOverlayIdsRef.current = [];

    const command = mapCommands[mapCommands.length - 1];
    if (!command) return;

    if (command.command === "track_tourist_trail") {
      playTrail();
      return;
    }

    if (command.command === "fly_to_poi") {
      const { label, location } = command.payload;
      addUncertaintyCircle(map, commandOverlayIdsRef.current, location, "#c08a2d");
      const el = document.createElement("div");
      el.className = "ps-poi-mk ps-mk ps-dim";
      el.dataset.layer = "pois";
      el.innerHTML = POI_SVG;
      if (!layers.pois) el.style.display = "none";
      const popup = new mapboxgl.Popup({ offset: 14 }).setHTML(
        `<strong>${esc(label)}</strong><br>Approximate location`,
      );
      const m = new mapboxgl.Marker(el, { anchor: "center" })
        .setLngLat([location.lng, location.lat])
        .setPopup(popup)
        .addTo(map);
      commandMarkerRefs.current.push(m);
      commandElsRef.current.push(el);
      map.flyTo({ center: [location.lng, location.lat], zoom: 12, duration: 1500, essential: true });
      return;
    }

    // show_wildlife_location
    const pts: [number, number][] = [];
    for (const obs of command.payload.observations) {
      const { location, label } = obs;
      addUncertaintyCircle(map, commandOverlayIdsRef.current, location, "#c2653d");
      const el = document.createElement("div");
      el.className = "ps-wildlife-mk ps-mk ps-dim";
      el.dataset.layer = "wildlife";
      el.innerHTML = WILDLIFE_SVG;
      if (!layers.wildlife) el.style.display = "none";
      const popup = new mapboxgl.Popup({ offset: 14 }).setHTML(
        `<strong>${esc(label)}</strong><br>Approximate wildlife observation`,
      );
      const m = new mapboxgl.Marker(el, { anchor: "center" })
        .setLngLat([location.lng, location.lat])
        .setPopup(popup)
        .addTo(map);
      commandMarkerRefs.current.push(m);
      commandElsRef.current.push(el);
      pts.push([location.lng, location.lat]);
    }
    if (pts.length === 1) {
      map.flyTo({ center: pts[0], zoom: 12, duration: 1500, essential: true });
    } else if (pts.length > 1) {
      map.fitBounds(boundsOf(pts), { padding: 48, maxZoom: 12 });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [mapReady, mapCommands]);

  // -------------------------------------------------------------------------
  // Map tool handlers.
  // -------------------------------------------------------------------------
  const resetNorth = () => {
    const map = mapRef.current;
    if (!map) return;
    map.resize();
    map.easeTo({ bearing: 0, pitch: 0, duration: 500 });
  };

  const recenter = () => {
    const map = mapRef.current;
    if (!map) return;
    map.resize();
    selectSighting(null);
    if (currentPosition) {
      map.flyTo({
        center: [currentPosition.lng, currentPosition.lat],
        zoom: 14,
        duration: 1200,
        essential: true,
      });
      return;
    }
    const coords: [number, number][] = waypoints.map((w) => [w.lng, w.lat]);
    if (coords.length >= 2) {
      map.fitBounds(boundsOf(coords), { padding: 48, maxZoom: 11, duration: 1200 });
    } else if (coords.length === 1) {
      map.flyTo({ center: coords[0], zoom: 12, duration: 1200, essential: true });
    } else {
      map.flyTo({ center: DEFAULT_CENTER, zoom: DEFAULT_ZOOM, duration: 1200, essential: true });
    }
  };

  const flyToDay = (card: DayCardData) => {
    const map = mapRef.current;
    if (!map) return;
    const daySightings = card.daySightings ?? [];
    const validCoords: [number, number][] = [];

    if (card.waypoint && card.waypoint.lng != null && card.waypoint.lat != null) {
      validCoords.push([card.waypoint.lng, card.waypoint.lat]);
    }
    for (const s of daySightings) {
      if (s.lng != null && s.lat != null) {
        validCoords.push([s.lng, s.lat]);
      }
    }

    if (daySightings.length > 0) {
      selectSighting(daySightings[0]);
    } else {
      selectSighting(null);
    }

    if (validCoords.length > 1) {
      map.fitBounds(boundsOf(validCoords), {
        padding: { top: 80, bottom: 220, left: 80, right: 80 },
        maxZoom: 14,
        duration: 1500,
        essential: true,
      });
    } else if (validCoords.length === 1) {
      map.flyTo({
        center: validCoords[0],
        zoom: 13.5,
        duration: 1500,
        essential: true,
      });
    } else {
      recenter();
    }
  };

  const flyToSelected = () => {
    const map = mapRef.current;
    const s = selectedSighting;
    if (!map) {
      console.warn("flyToSelected: map instance is not ready yet");
      return;
    }
    if (!s || s.lat == null || s.lng == null) {
      console.warn("flyToSelected: selected sighting has no coordinates", s);
      return;
    }
    map.resize();
    selectSighting(null);
    map.flyTo({
      center: [s.lng, s.lat],
      zoom: 15,
      pitch: 30,
      duration: 1500,
      essential: true,
    });
  };

  useEffect(() => {
    const prevOverflow = document.body.style.overflow;
    if (isFullscreen) {
      document.body.style.overflow = "hidden";
      const handleKeyDown = (e: KeyboardEvent) => {
        if (e.key === "Escape") setIsFullscreen(false);
      };
      window.addEventListener("keydown", handleKeyDown);
      const timer = setTimeout(() => {
        mapRef.current?.resize();
      }, 100);
      return () => {
        document.body.style.overflow = prevOverflow;
        window.removeEventListener("keydown", handleKeyDown);
        clearTimeout(timer);
        setTimeout(() => {
          mapRef.current?.resize();
        }, 100);
      };
    } else {
      const timer = setTimeout(() => {
        mapRef.current?.resize();
      }, 100);
      return () => clearTimeout(timer);
    }
  }, [isFullscreen]);

  useEffect(() => {
    const timer = setTimeout(() => {
      mapRef.current?.resize();
    }, 120);
    return () => clearTimeout(timer);
  }, [timelineCollapsed]);

  // -------------------------------------------------------------------------
  // Render
  //
  // When WebGL is unavailable, we're offline, or Mapbox init failed, fall back
  // to the Leaflet `TravelMap` so the client always has a usable map. This
  // return sits AFTER every hook so React's rules of hooks hold regardless of
  // which branch renders — `initFailed` can only flip after mount, and all
  // hooks above have already run by then.
  // -------------------------------------------------------------------------

  if (!webglSupported || !online || initFailed) {
    return (
      <TravelMap
        safariCase={safariCase}
        lodges={lodges}
        pointsOfInterest={pointsOfInterest}
        currentPosition={currentPosition}
        online={online}
        onLayerToggle={onLayerToggle}
        proposalToken={proposalToken}
        mapCommands={mapCommands}
        currentDay={currentDayProp}
      />
    );
  }

  return (
    <div className={`polarsteps-map${isFullscreen ? " ps-fullscreen" : ""}${isZenMode ? " ps-zen-mode" : ""}`}>
      <div className="ps-map-scene">
        <div ref={containerRef} className="ps-canvas" />

        {/* Top controls */}
        {!isZenMode ? (
          <div className="ps-top">
            <div className="ps-day-pill">
              <span className="ps-ddot" />{" "}
              {playStepLabel ? playStepLabel : `Day ${currentDay} · ${currentPlace}`}
            </div>
            <span className="ps-spacer" />
            <div className="ps-tools">
              <button
                type="button"
                className={`ps-edit-route-pill${isEditingRoute ? " active" : ""}`}
                aria-label={isEditingRoute ? "Finish editing route" : "Edit route and stops"}
                aria-expanded={isEditingRoute}
                onClick={() => setIsEditingRoute((e) => !e)}
              >
                {isEditingRoute ? "✓ Done Editing" : "✎ Edit Route"}
              </button>
              <button
                type="button"
                className="ps-tool-btn"
                aria-label="Zen mode (hide tools)"
                title="Zen mode (hide tools)"
                onClick={() => setIsZenMode(true)}
              >
                <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                  <path d="M2 12s3-7 10-7 10 7 10 7-3 7-10 7-10-7-10-7Z" />
                  <circle cx="12" cy="12" r="3" />
                </svg>
              </button>
              <button
                type="button"
                className={`ps-tool-btn${isFullscreen ? " active" : ""}`}
                aria-label={isFullscreen ? "Exit full screen" : "Full screen"}
                title={isFullscreen ? "Exit full screen" : "Full screen"}
                onClick={() => setIsFullscreen((f) => !f)}
              >
                {isFullscreen ? (
                  <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                    <path d="M8 3v3a2 2 0 0 1-2 2H3m18 0h-3a2 2 0 0 1-2-2V3m0 18v-3a2 2 0 0 1 2-2h3M3 16h3a2 2 0 0 1 2 2v3" />
                  </svg>
                ) : (
                  <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                    <path d="M15 3h6v6M9 21H3v-6M21 3l-7 7M3 21l7-7" />
                  </svg>
                )}
              </button>
              <button type="button" className="ps-tool-btn" aria-label="Reset north" title="Reset north" onClick={resetNorth}>
                <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                  <circle cx="12" cy="12" r="9" />
                  <path d="m15 9-3 6-3-6 3-1z" fill="currentColor" />
                </svg>
              </button>
              <button type="button" className="ps-tool-btn" aria-label="Recenter on my position" title="Recenter" onClick={recenter}>
                <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                  <circle cx="12" cy="12" r="3" />
                  <path d="M12 2v3M12 19v3M2 12h3M19 12h3" />
                </svg>
              </button>
            </div>
          </div>
        ) : (
          <button
            type="button"
            className="ps-zen-exit-pill"
            onClick={() => setIsZenMode(false)}
            aria-label="Exit Serene view"
          >
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z" />
              <circle cx="12" cy="12" r="3" />
            </svg>
            Exit Serene View
          </button>
        )}

        {/* Play trail FAB */}
        {!isZenMode && (
          <button
            type="button"
            className={`ps-play-fab${playing ? " playing" : ""}`}
            aria-label={playing ? "Stop trail animation" : "Play trail animation"}
            onClick={() => (playing ? stopPlay() : playTrail())}
          >
            <span className="ps-play-label">{playing ? "Stop" : "Play trail"}</span>
            {playing ? (
              <svg width="20" height="20" viewBox="0 0 24 24" fill="currentColor">
                <rect x="6" y="6" width="12" height="12" rx="2" />
              </svg>
            ) : (
              <svg width="22" height="22" viewBox="0 0 24 24" fill="currentColor">
                <path d="M8 5v14l11-7z" />
              </svg>
            )}
          </button>
        )}

        {/* Interactive Route Editor Drawer ("Edit Route / Add Missed Stop") */}
        {!isZenMode && isEditingRoute && (
          <div className="ps-route-editor" role="region" aria-label="Edit route and missed stops">
            <div className="ps-route-editor-head">
              <div>
                <span className="eyebrow">ROUTE &amp; CHRONOLOGY STUDIO</span>
                <h3>Edit Route or Add a Missed Stop</h3>
              </div>
              <button type="button" className="ps-route-editor-close" onClick={() => setIsEditingRoute(false)}>
                Done ✕
              </button>
            </div>
            <p className="ps-route-editor-hint">
              <strong>Tip:</strong> Drag any lodge or sighting pin directly on the map to adjust its position, or click anywhere on the map to drop coordinates for a missed stop.
            </p>
            {routeEditStatus && <div className="ps-route-editor-status">{routeEditStatus}</div>}

            <div className="ps-route-add-box">
              <div className="ps-route-add-row">
                <input
                  type="text"
                  placeholder="Missed stop or viewpoint name (e.g. Suspension Bridge Overlook)"
                  value={newStopTitle}
                  onChange={(e) => setNewStopTitle(e.target.value)}
                  className="ps-route-input-title"
                />
                <select
                  value={newStopDay}
                  onChange={(e) => setNewStopDay(Number(e.target.value))}
                  className="ps-route-select-day"
                  aria-label="Trip day for new stop"
                >
                  {Array.from({ length: Math.max(durationDays ?? 9, dayCards.length, 9) }, (_, idx) => idx + 1).map(
                    (d) => (
                      <option key={d} value={d}>
                        Day {d}
                      </option>
                    ),
                  )}
                </select>
              </div>
              <div className="ps-route-add-row">
                <input
                  type="text"
                  placeholder="Latitude (or click map)"
                  value={newStopLat}
                  onChange={(e) => setNewStopLat(e.target.value)}
                  className="ps-route-input-coord"
                />
                <input
                  type="text"
                  placeholder="Longitude (or click map)"
                  value={newStopLng}
                  onChange={(e) => setNewStopLng(e.target.value)}
                  className="ps-route-input-coord"
                />
                <button type="button" className="ps-route-add-btn" onClick={() => void handleAddMissedStop()}>
                  + Insert Stop
                </button>
              </div>
            </div>

            <div className="ps-route-stop-list">
              {waypoints.map((wp, idx) => {
                const cleanTitle = parseNoteMedia(wp.label).cleanNote || wp.label;
                return (
                  <div key={wp.id} className="ps-route-stop-row">
                    <span className="ps-route-stop-num">{String(idx + 1).padStart(2, "0")}</span>
                    <div className="ps-route-stop-info">
                      <strong>{cleanTitle.slice(0, 44)}</strong>
                      <span>
                        {wp.kind === "lodge" ? "Lodge" : "Stop"} · {wp.lat.toFixed(3)}°, {wp.lng.toFixed(3)}°
                      </span>
                    </div>
                    {wp.kind === "sighting" ? (
                      <div className="ps-route-stop-actions">
                        <select
                          value={wp.day}
                          onChange={(e) => void handleUpdateStopDay(wp, Number(e.target.value))}
                          aria-label={`Change trip day for ${cleanTitle}`}
                        >
                          {Array.from(
                            { length: Math.max(durationDays ?? 9, dayCards.length, 9) },
                            (_, dIdx) => dIdx + 1,
                          ).map((d) => (
                            <option key={d} value={d}>
                              Day {d}
                            </option>
                          ))}
                        </select>
                        <button
                          type="button"
                          className="ps-route-del-btn"
                          title="Remove stop"
                          onClick={() => void handleDeleteStop(wp)}
                        >
                          ✕
                        </button>
                      </div>
                    ) : (
                      <span className="ps-route-day-fixed">Day {wp.day}</span>
                    )}
                  </div>
                );
              })}
            </div>
          </div>
        )}

        {/* Floating Replay HUD Card: Compact, Airbnb-luxury aesthetic, never blocks map */}
        {playing && (activePlaySighting || playStepLabel) && (() => {
          const media = activePlaySighting ? parseNoteMedia(activePlaySighting.note) : { cleanNote: "" };
          const hasPhoto = Boolean(activePlaySighting?.photo?.has_photo && activePlaySighting?.photo?.url);
          const dayNum = activePlaySighting
            ? resolveSightingDay(travelDate, activePlaySighting.captured_at, earliestSightingMs, durationDays)
            : null;
          return (
            <div className="ps-replay-floating-card" role="status" aria-live="polite">
              {hasPhoto ? (
                <div className="ps-replay-floating-thumb">
                  {activePlaySighting?.photo?.is_video ? (
                    <div className="ps-replay-vid-badge">
                      <svg width="14" height="14" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><polygon points="6 4 20 12 6 20 6 4"/></svg>
                    </div>
                  ) : (
                    <img src={activePlaySighting!.photo.url!} alt="Replay thumbnail" />
                  )}
                </div>
              ) : (
                <div className="ps-replay-floating-icon" aria-hidden="true">
                  <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
                    <path d="M12 2a8 8 0 0 0-8 8c0 5 8 12 8 12s8-7 8-12a8 8 0 0 0-8-8Z" />
                    <circle cx="12" cy="10" r="2.5" />
                  </svg>
                </div>
              )}
              <div className="ps-replay-floating-info">
                {dayNum !== null && (
                  <div className="ps-replay-floating-badge">
                    Day {dayNum}
                  </div>
                )}
                <div className="ps-replay-floating-title">
                  {media.cleanNote || activePlaySighting?.note || playStepLabel || "Waypoint"}
                </div>
              </div>
            </div>
          );
        })()}

        {/* Photo expanded bottom sheet: Only opens on explicit tap outside playback, responsive & compact */}
        {!playing && !sheetDismissed && selectedSighting && (() => {
          const sightingMedia = parseNoteMedia(selectedSighting.note);
          const currentSightingDay = resolveSightingDay(travelDate, selectedSighting.captured_at, earliestSightingMs, durationDays);
          const daySightings = sightings.filter(
            (s) => resolveSightingDay(travelDate, s.captured_at, earliestSightingMs, durationDays) === currentSightingDay,
          );
          const currentIdx = daySightings.findIndex((s) => s.id === selectedSighting.id);
          return (
            <>
              <div className="ps-scrim" onClick={closeSheet} />
              <div className="ps-photo-sheet" role="dialog" aria-label="Photo and sighting details">
                <div className="ps-sheet-grip" />
                <div className="ps-sheet-head">
                  <span className="badge">Day {currentSightingDay}</span>
                  {daySightings.length > 1 && (
                    <span
                      className="ps-sheet-multi-count"
                      style={{ fontSize: "11px", fontWeight: 700, color: "var(--brand-terracotta, #b45309)" }}
                    >
                      {currentIdx + 1} of {daySightings.length} photos
                    </span>
                  )}
                  {daySightings.length > 1 && (
                    <div className="ps-sheet-day-stepper" style={{ display: "inline-flex", gap: "4px" }}>
                      <button
                        type="button"
                        onClick={() => {
                          const prev = daySightings[currentIdx > 0 ? currentIdx - 1 : daySightings.length - 1];
                          if (prev) selectSighting(prev);
                        }}
                        style={{
                          border: "1px solid var(--dls-border, #d1c7b7)",
                          background: "#fff",
                          borderRadius: "6px",
                          padding: "2px 7px",
                          fontSize: "11px",
                          cursor: "pointer",
                        }}
                        title="Previous photo on this day"
                      >
                        ❮
                      </button>
                      <button
                        type="button"
                        onClick={() => {
                          const next = daySightings[currentIdx < daySightings.length - 1 ? currentIdx + 1 : 0];
                          if (next) selectSighting(next);
                        }}
                        style={{
                          border: "1px solid var(--dls-border, #d1c7b7)",
                          background: "#fff",
                          borderRadius: "6px",
                          padding: "2px 7px",
                          fontSize: "11px",
                          cursor: "pointer",
                        }}
                        title="Next photo on this day"
                      >
                        ❯
                      </button>
                    </div>
                  )}
                  <span className="where">
                    {formatDayDate(selectedSighting.captured_at)} · {formatTimeOfDay(selectedSighting.captured_at)}
                  </span>
                  <span className="spacer" />
                  <button
                    type="button"
                    className="ps-sheet-close"
                    aria-label="Close photo"
                    onClick={closeSheet}
                  >
                    ✕
                  </button>
                </div>

                <div className="ps-sheet-body">
                  <div
                    className="ps-photo-frame"
                    role="img"
                    aria-label={selectedSighting.note ?? "Sighting photo"}
                  >
                    {selectedSighting.photo.has_photo && selectedSighting.photo.url ? (
                      selectedSighting.photo.is_video ? (
                        <div
                          className="ps-youtube-thumb-wrap"
                          onClick={() =>
                            setModalVideo({
                              url: selectedSighting.photo.url,
                              title: sightingMedia.cleanNote || selectedSighting.note || "Safari Sighting Video",
                            })
                          }
                          style={{
                            cursor: "pointer",
                            position: "relative",
                            width: "100%",
                            height: "100%",
                            display: "flex",
                            alignItems: "center",
                            justifyContent: "center",
                            background: "#000",
                          }}
                        >
                          <video
                            src={selectedSighting.photo.url}
                            preload="metadata"
                            muted
                            playsInline
                            style={{ width: "100%", height: "100%", objectFit: "cover" }}
                          />
                          <div
                            style={{
                              position: "absolute",
                              inset: 0,
                              background: "rgba(0,0,0,0.35)",
                              display: "flex",
                              alignItems: "center",
                              justifyContent: "center",
                            }}
                          >
                            <div
                              style={{
                                width: "52px",
                                height: "52px",
                                borderRadius: "50%",
                                background: "rgba(24, 20, 14, 0.75)",
                                backdropFilter: "blur(10px)",
                                WebkitBackdropFilter: "blur(10px)",
                                color: "#fff",
                                display: "flex",
                                alignItems: "center",
                                justifyContent: "center",
                                paddingLeft: "3px",
                                border: "1px solid rgba(255,255,255,0.25)",
                                boxShadow: "0 6px 20px rgba(0,0,0,0.35)",
                              }}
                            >
                              <svg width="20" height="20" viewBox="0 0 24 24" fill="currentColor">
                                <polygon points="5 3 19 12 5 21 5 3" />
                              </svg>
                            </div>
                          </div>
                        </div>
                      ) : (
                        <img src={selectedSighting.photo.url} alt={selectedSighting.note ?? "Sighting"} />
                      )
                    ) : sightingMedia.youtubeId ? (
                      <div
                        className="ps-youtube-thumb-wrap"
                        onClick={() =>
                          setModalVideo({
                            id: sightingMedia.youtubeId,
                            title: sightingMedia.cleanNote || "Sighting Video",
                          })
                        }
                        style={{ cursor: "pointer", position: "relative", width: "100%", height: "100%", display: "flex", alignItems: "center", justifyContent: "center" }}
                      >
                        <img
                          src={getYouTubeThumbnail(sightingMedia.youtubeId, "hq")}
                          alt={sightingMedia.cleanNote || "Sighting Video"}
                          style={{ width: "100%", height: "100%", objectFit: "cover" }}
                          onError={(e) => {
                            (e.currentTarget as HTMLElement).style.display = "none";
                          }}
                        />
                        <div
                          style={{
                            position: "absolute",
                            inset: 0,
                            background: "rgba(0,0,0,0.35)",
                            display: "flex",
                            alignItems: "center",
                            justifyContent: "center",
                          }}
                        >
                          <div
                            style={{
                              width: "52px",
                              height: "52px",
                              borderRadius: "50%",
                              background: "rgba(24, 20, 14, 0.75)",
                              backdropFilter: "blur(10px)",
                              WebkitBackdropFilter: "blur(10px)",
                              color: "#fff",
                              display: "flex",
                              alignItems: "center",
                              justifyContent: "center",
                              paddingLeft: "3px",
                              border: "1px solid rgba(255,255,255,0.25)",
                              boxShadow: "0 6px 20px rgba(0,0,0,0.35)",
                            }}
                          >
                            <svg width="20" height="20" viewBox="0 0 24 24" fill="currentColor">
                              <polygon points="5 3 19 12 5 21 5 3" />
                            </svg>
                          </div>
                        </div>
                      </div>
                    ) : (
                      <div className="ph-label">
                        {CAM_SVG}
                        Day {resolveSightingDay(travelDate, selectedSighting.captured_at, earliestSightingMs, durationDays)} ·{" "}
                        {formatDayDate(selectedSighting.captured_at)}
                      </div>
                    )}
                  </div>

                  <div className="ps-sheet-meta">
                    {(() => {
                      const sKind: MomentKind = (selectedSighting.moment_kind as MomentKind | undefined) ?? "fauna";
                      const sMeta = MOMENT_KIND_META[sKind] ?? MOMENT_KIND_META.fauna;
                      return (
                        <span
                          className="ps-time-chip"
                          style={{
                            backgroundColor: sMeta.tintBg,
                            color: sMeta.color,
                            border: `1px solid ${sMeta.borderColor}`,
                            fontWeight: 700,
                          }}
                        >
                          {sMeta.label}
                        </span>
                      );
                    })()}
                    {selectedSighting.moment_kind === "person_met" && selectedSighting.person_name && (
                      <span className="ps-time-chip" style={{ color: "#3730a3", fontWeight: 700 }}>
                        Met {selectedSighting.person_name} ({formatPersonRole(selectedSighting.person_role)})
                      </span>
                    )}
                    {selectedSighting.elevation_m != null && (
                      <span className="ps-time-chip">
                        {Math.round(selectedSighting.elevation_m).toLocaleString()} m
                      </span>
                    )}
                    <span className="ps-loc-chip">
                      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                        <path d="M12 2a8 8 0 0 0-8 8c0 5 8 12 8 12s8-7 8-12a8 8 0 0 0-8-8Z" />
                        <circle cx="12" cy="10" r="3" />
                      </svg>
                      {selectedSighting.lat != null && selectedSighting.lng != null
                        ? `${Math.abs(selectedSighting.lat).toFixed(3)}° ${selectedSighting.lat < 0 ? "S" : "N"}, ${Math.abs(selectedSighting.lng).toFixed(3)}° ${selectedSighting.lng < 0 ? "W" : "E"}`
                        : "Field coordinates pending"}
                    </span>
                    <span className="ps-time-chip">
                      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                        <circle cx="12" cy="12" r="9" />
                        <path d="M12 7v5l3 2" />
                      </svg>
                      {formatDayDate(selectedSighting.captured_at)} · {formatTimeOfDay(selectedSighting.captured_at)}
                    </span>
                  </div>

                  <h2 className="ps-sheet-caption">{sightingMedia.cleanNote || selectedSighting.note || "Wild Sighting"}</h2>

                  <p className="ps-sheet-desc">
                    Captured {selectedSighting.recorded_by ? `by ${selectedSighting.recorded_by}` : "in the wild"}
                    {selectedSighting.location_source === "exif" || selectedSighting.location_discrepancy
                      ? " · verified on site"
                      : ""}
                  </p>

                  <div className="ps-sheet-actions">
                    <button type="button" className="ps-act-btn primary" onClick={closeSheet}>
                      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
                        <path d="M9 12l2 2 4-4" />
                        <path d="M4 6h16v12H4z" />
                      </svg>
                      View in journal
                    </button>
                    {selectedSighting.photo.has_photo && selectedSighting.photo.url && selectedSighting.photo.is_video && (
                      <button
                        type="button"
                        className="ps-act-btn ps-act-video"
                        onClick={() =>
                          setModalVideo({
                            url: selectedSighting.photo.url,
                            title: sightingMedia.cleanNote || selectedSighting.note || "Safari Video",
                          })
                        }
                      >
                        <svg viewBox="0 0 24 24" fill="currentColor" width="14" height="14">
                          <polygon points="5 3 19 12 5 21 5 3" />
                        </svg>
                        Watch video
                      </button>
                    )}
                    {sightingMedia.youtubeId && (
                      <button
                        type="button"
                        className="ps-act-btn ps-act-video"
                        onClick={() =>
                          setModalVideo({
                            id: sightingMedia.youtubeId,
                            title: sightingMedia.cleanNote || "Safari Sighting Video",
                          })
                        }
                      >
                        <svg viewBox="0 0 24 24" fill="currentColor" width="14" height="14">
                          <polygon points="5 3 19 12 5 21 5 3" />
                        </svg>
                        Watch video
                      </button>
                    )}
                    <button type="button" className="ps-act-btn" onClick={flyToSelected}>
                      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                        <path d="M12 2a8 8 0 0 0-8 8c0 5 8 12 8 12s8-7 8-12a8 8 0 0 0-8-8Z" />
                        <circle cx="12" cy="10" r="3" />
                      </svg>
                      Fly here
                    </button>
                  </div>
                </div>
              </div>
            </>
          );
        })()}
        {modalVideo && (
          <YouTubeModalPlayer
            videoId={modalVideo.id ?? undefined}
            videoUrl={modalVideo.url ?? undefined}
            onClose={() => setModalVideo(null)}
            title={modalVideo.title || "Safari Sighting Video"}
          />
        )}
      </div>

      {/* Layer toggle bar */}
      {!isZenMode && !timelineCollapsed && (
        <div className="ps-layer-bar">
          {LAYER_PILLS.map((pill) => (
            <button
              key={pill.key}
              type="button"
              className={`ps-layer-pill ${pill.cls}${layers[pill.key] ? " active" : ""}`}
              onClick={() => toggleLayer(pill.key)}
            >
              <span className="ldot" />
              {pill.label}
            </button>
          ))}
        </div>
      )}

      {!isZenMode && (
        <button
          type="button"
          className="ps-offline-btn"
          onClick={() => setShowOfflinePanel((open) => !open)}
        >
          {showOfflinePanel ? "Close offline downloads" : "Download map for offline use"}
        </button>
      )}
      {showOfflinePanel && (
        <OfflineContentPanel
          caseId={safariCase.id}
          proposalToken={proposalToken}
          onClose={() => setShowOfflinePanel(false)}
        />
      )}

      {/* Day-by-day timeline */}
      {!isZenMode && (
        <div className={`ps-timeline${timelineCollapsed ? " collapsed" : ""}`}>
          <div
            className="ps-timeline-grip"
            onClick={() => setTimelineCollapsed((c) => !c)}
            style={{ cursor: "pointer" }}
            title={timelineCollapsed ? "Expand timeline" : "Collapse timeline"}
          />
          <div className="ps-timeline-head">
            <h2>Trip timeline</h2>
            <span className="sub">
              {dayCards.length} {dayCards.length === 1 ? "day" : "days"} · {lodges.length}{" "}
              {lodges.length === 1 ? "lodge" : "lodges"}
            </span>
            <span className="spacer" />
            <button
              type="button"
              className="ps-tl-toggle-btn"
              onClick={() => setTimelineCollapsed((c) => !c)}
              aria-label={timelineCollapsed ? "Expand timeline" : "Collapse timeline"}
            >
              {timelineCollapsed ? "Show timeline ▲" : "Hide timeline ▼"}
            </button>
            <span className="legend">
              <span>
                <i className="ld" /> Photo
              </span>
              <span>
                <i className="ll" /> Lodge
              </span>
            </span>
          </div>
          {!timelineCollapsed && (
            <div className="ps-timeline-track">
              {dayCards.map((card) => (
                <button
                  key={card.day}
                  type="button"
                  className={`ps-tl-day${card.status === "done" ? " done" : card.status === "current" ? " current" : ""}`}
                  aria-current={card.isToday ? "date" : undefined}
                  aria-label={`Day ${card.day}, ${card.route}`}
                  onClick={() => flyToDay(card)}
                >
                  <span className="hd">
                    <span className="dn">Day {card.day}</span>
                    <span className="dl">{card.dateLabel}</span>
                  </span>
                  <span className="route">{card.route}</span>
                  {card.lodgeName && (
                    <span className={`lodge${card.lodgeDone ? " done" : ""}`}>{card.lodgeName}</span>
                  )}
                  <span className="ps-tl-mini">
                    <span className={`seg ${card.segClass}`} />
                  </span>
                  <span className="ps-tl-photos">
                    {card.sightingCount === 0 ? (
                      <span className="nodots">No entries yet</span>
                    ) : card.firstPhotoUrl ? (
                      <div className="ps-tl-thumb-wrap" title={`Day ${card.day} · ${card.sightingCount} moment${card.sightingCount > 1 ? "s" : ""}`}>
                        <img src={card.firstPhotoUrl} alt={`Day ${card.day} moment`} className="ps-tl-thumb-img" />
                        {card.sightingCount > 1 && (
                          <span className="ps-tl-badge">+{card.sightingCount - 1}</span>
                        )}
                      </div>
                    ) : (
                      Array.from({ length: card.sightingCount }).map((_, i) => (
                        <span
                          key={i}
                          className={`ps-tl-photo${i >= card.photoCount ? " sighting" : ""}`}
                        />
                      ))
                    )}
                  </span>
                </button>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

export default PolarstepsMap;
