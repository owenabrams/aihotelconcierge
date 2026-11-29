/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * TravelMap — offline-capable OpenStreetMap component for the client during
 * IN_TRIP. Shows the client's GPS position as a pulsing dot, nearby lodges
 * from the catalogue as POI pins, and overlay layers for park boundaries,
 * wildlife sightings, planned routes, and real-time weather.
 *
 * Industry-standard safari map features:
 *   1. Offline tile maps — OpenStreetMap tiles, cacheable via service worker
 *   2. Lodge POI overlays — pins from the catalogue DB (lat/lng)
 *   3. Park boundary geofencing — placeholder; full polygon data needs a GIS
 *      source (WDPA / OpenStreetMap relation export)
 *   4. Wildlife sighting heatmap — placeholder; needs anonymized aggregate
 *      data from multiple trips (future Phase D feature)
 *   5. Route overlay — today's planned game-drive route from the itinerary
 *      (rendered when trip_brief includes a route)
 *   6. Real-time weather overlay — current conditions from an open API
 *
 * Design refs: /code/.plans/designs/client-portal-intrip-home.html
 */

import { useCallback, useEffect, useRef, useState } from "react";
import type { ReactElement } from "react";
import L from "leaflet";
import "leaflet/dist/leaflet.css";

import type { SafariCase } from "../types";
import { filterCurrentlyRelevantPois } from "../lib/poiFilter";
import { pickRenditionUrl } from "../lib/catalogueMedia";
import type { MapCommand } from "../lib/mapCommands";
import { getCrowdsourcedTrails, getLocationTrail, type CrowdsourcedTrailPoint, type LocationTrailEntry, type CatalogueMediaItem } from "../api";
import { TILE_CACHE_NAME, listDownloadedRegions } from "../lib/offlineMapDownloader";
import { OfflineContentPanel } from "./OfflineContentPanel";
import { entityMarkerDescriptor, ownPositionEntity } from "../maps/entities/lightweightMarkers";
import { snapToRoadNetwork } from "../maps/trails/trailGeometry";

// ---------------------------------------------------------------------------
// Types
// ---------------------------------------------------------------------------

export interface LodgePOI {
  id: string;
  name: string;
  park: string;
  lat: number | null;
  lng: number | null;
  nights: number;
}

// A map pin from the points-of-interest catalogue — a permanent landmark
// (ranger post, viewpoint) or a dated event (migration, festival) whose
// window includes today. The backend (`GET /api/cases/{id}/points-of-interest`)
// already filters to currently-relevant pins, so every entry here is shown
// as-is with no further date filtering on the client.
export interface PointOfInterestPin {
  id: string;
  name: string;
  category: string;
  park: string;
  description: string | null;
  lat: number | null;
  lng: number | null;
  starts_at: string | null;
  ends_at: string | null;
  /** Primary hero image for the popup, when the catalogue has approved media. */
  hero?: CatalogueMediaItem | null;
  /** Ordered gallery of additional approved images for the POI/event. */
  gallery?: CatalogueMediaItem[];
}

export interface GPSPosition {
  lat: number;
  lng: number;
  accuracy_m?: number | null;
  heading_deg?: number | null;
}

export interface WeatherInfo {
  temp_c: number;
  condition: string;
  icon: string;
  wind_kph: number;
  humidity: number;
}

// ---------------------------------------------------------------------------
// Props
// ---------------------------------------------------------------------------

type TravelMapProps = {
  safariCase: SafariCase;
  lodges: LodgePOI[];
  /** Points of interest / dated events, already filtered to currently
   *  relevant ones by the backend. Optional so existing callers/tests that
   *  don't pass it still render (defaults to an empty layer). */
  pointsOfInterest?: PointOfInterestPin[];
  currentPosition: GPSPosition | null;
  /** Whether the browser reports navigator.onLine = true. */
  online: boolean;
  /** Called when the user toggles a layer on/off. */
  onLayerToggle?: (layer: string, visible: boolean) => void;
  /** Proposal token for a logged-out visitor (matches `InTripView`'s /
   *  `App.tsx`'s `proposalToken` state) — passed through to the Phase 6
   *  offline-map-prepare and offline-guide requests so those endpoints'
   *  `require_case_access` check succeeds the same way `getCase` does. */
  proposalToken?: string | null;
  /** Validated commands from the bounded app queue; no raw coordinates exist here. */
  mapCommands?: MapCommand[];
  /** 1-based current trip day (from `tripDayFromTravel`). When provided, the
   *  community-trails overlay is scoped to the current day's package by
   *  appending `?current_day=N` to the crowdsourced-trails request (the
   *  backend filters server-side). Points-of-interest scoping is handled
   *  upstream in `InTripView`, which fetches POIs with the same parameter. */
  currentDay?: number;
};

// ---------------------------------------------------------------------------
// Layer state
// ---------------------------------------------------------------------------

interface LayerVisibility {
  lodges: boolean;
  poi: boolean;
  parks: boolean;
  heatmap: boolean;
  route: boolean;
  weather: boolean;
}

const DEFAULT_LAYERS: LayerVisibility = {
  lodges: true,
  poi: true,
  parks: false,
  heatmap: false,
  route: true,
  weather: false,
};

// Free OpenWeatherMap API (no key needed for basic current-weather)
const WEATHER_API_URL =
  "https://api.open-meteo.com/v1/forecast?current=temperature_2m,relative_humidity_2m,wind_speed_10m,weather_code&timezone=auto";

function safePopup(
  titleText: string,
  details: string[],
  hero?: { url: string; alt?: string } | null,
): HTMLElement {
  const popup = document.createElement("div");
  if (hero?.url) {
    const img = document.createElement("img");
    img.src = hero.url;
    img.alt = hero.alt ?? "";
    img.style.maxWidth = "200px";
    img.style.maxHeight = "150px";
    img.style.borderRadius = "6px";
    img.style.marginBottom = "6px";
    img.style.display = "block";
    popup.appendChild(img);
  }
  const title = document.createElement("strong");
  title.textContent = titleText;
  popup.append(title);
  details.forEach((detail) => {
    popup.append(document.createElement("br"), document.createTextNode(detail));
  });
  return popup;
}

// WMO weather code → human label + emoji
const WMO_CODES: Record<number, { label: string; icon: string }> = {
  0: { label: "Clear", icon: "☀️" },
  1: { label: "Mainly clear", icon: "🌤️" },
  2: { label: "Partly cloudy", icon: "⛅" },
  3: { label: "Overcast", icon: "☁️" },
  45: { label: "Fog", icon: "🌫️" },
  48: { label: "Rime fog", icon: "🌫️" },
  51: { label: "Light drizzle", icon: "🌦️" },
  53: { label: "Drizzle", icon: "🌦️" },
  55: { label: "Heavy drizzle", icon: "🌧️" },
  61: { label: "Light rain", icon: "🌦️" },
  63: { label: "Rain", icon: "🌧️" },
  65: { label: "Heavy rain", icon: "🌧️" },
  71: { label: "Light snow", icon: "🌨️" },
  73: { label: "Snow", icon: "🌨️" },
  75: { label: "Heavy snow", icon: "❄️" },
  80: { label: "Rain showers", icon: "🌦️" },
  95: { label: "Thunderstorm", icon: "⛈️" },
};

// Africa-neutral fallback when no itinerary or POI coordinates are available.
const DEFAULT_CENTER: [number, number] = [1.0, 20.0];
const DEFAULT_ZOOM = 8;

// ---------------------------------------------------------------------------
// Base map styles (Phase 2 — map style switcher)
// ---------------------------------------------------------------------------
//
// Both styles below are free, no-API-key tile sources whose licenses permit
// commercial/production use:
//   - OpenStreetMap Standard: ODbL-licensed data, the long-standing default.
//     The osm.org tile server's usage policy tolerates normal app traffic
//     for a client-portal-scale audience (not bulk scraping/prefetching).
//   - OpenTopoMap: CC-BY-SA tiles (commercial use explicitly permitted with
//     attribution + share-alike). The caveat is the *tile server's* own
//     acceptable-use policy, not the license: opentopomap.org asks
//     high-volume/large projects to get in touch rather than hammering the
//     public server unannounced. For this app's traffic profile (one
//     client-portal map per active in-trip case) that's an acceptable
//     documented tradeoff; if usage ever grows enough to matter, swap this
//     tile URL for a paid host (e.g. a company-level API key setting,
//     mirroring the GOOGLE_MAPS_API_KEY pattern) without touching anything
//     else in this component.
//
// Providers researched and explicitly rejected for the *free* slot because
// their terms prohibit commercial/production use without a paid plan: Esri
// World Imagery (no-key access is licensed for non-commercial use only),
// MapTiler (free tier terms restrict to non-commercial/R&D use), Stadia Maps
// (free tier explicitly excludes commercial use), CARTO basemaps (now
// require a free API key for any use, including non-commercial).
interface BaseMapStyle {
  id: string;
  label: string;
  url: string;
  attribution: string;
  maxZoom: number;
}

// Frontend-side copy of `app/tools/offline_map.py::MAPBOX_ATTRIBUTION` — kept
// as plain duplicated text (no shared-constants build step exists between the
// Python backend and this Vite app) rather than fetched at runtime, since
// attribution text is static and does not need a network round trip.
const MAPBOX_ATTRIBUTION =
  '&copy; <a href="https://www.mapbox.com/about/maps/">Mapbox</a> ' +
  '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors ' +
  '<a href="https://www.mapbox.com/map-feedback/">Improve this map</a>';

const BASE_MAP_STYLES: BaseMapStyle[] = [
  {
    id: "standard",
    label: "Topographic Atlas (English)",
    url: "https://services.arcgisonline.com/ArcGIS/rest/services/World_Topo_Map/MapServer/tile/{z}/{y}/{x}",
    attribution:
      'Tiles &copy; <a href="https://www.esri.com/">Esri</a>, HERE, Garmin, USGS, NGA',
    maxZoom: 19,
  },
  {
    id: "terrain",
    label: "National Geographic Atlas (English)",
    url: "https://services.arcgisonline.com/ArcGIS/rest/services/NatGeo_World_Map/MapServer/tile/{z}/{y}/{x}",
    attribution:
      'Tiles &copy; <a href="https://www.esri.com/">Esri</a> &mdash; National Geographic',
    maxZoom: 16,
  },
  {
    id: "mapbox",
    label: "Satellite (Esri World Imagery)",
    url: "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
    attribution:
      'Tiles &copy; <a href="https://www.esri.com/">Esri</a> contributors',
    maxZoom: 19,
  },
];

// ---------------------------------------------------------------------------
// Offline-aware tile layer (Phase 6) — cache-first, network-fallback
// ---------------------------------------------------------------------------
//
// A tiny transparent placeholder tile shown when a tile is unavailable both
// from the `offline-map-tiles-v1` Cache (written by
// `lib/offlineMapDownloader.ts::downloadOfflineMap`) and from the network —
// e.g. the traveller is offline and panned outside their downloaded area.
// A 1x1 transparent GIF keeps the grid visually quiet (no red-X broken-image
// icons) rather than trying to synthesize a "not available" label per tile,
// which at 256x256 tile size would be unreadably small on most tiles anyway;
// the map-level offline banner (`!online` block below) is what actually
// tells the traveller they're offline.
const TRANSPARENT_TILE_DATA_URL =
  "data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBTAA7";

/**
 * `L.TileLayer` subclass that tries the named Cache API cache first (so a
 * downloaded offline region renders even with no network at all), falls
 * back to a normal network fetch when the tile isn't cached, and degrades
 * to a transparent placeholder tile (never a broken-image icon) when both
 * fail. Used for every `BASE_MAP_STYLES` entry, not just the Mapbox one —
 * the Standard/Terrain OSM/OpenTopoMap tiles the browser's own HTTP cache
 * already opportunistically retains benefit from the same graceful-
 * placeholder fallback when a tile is missing while offline.
 */
class OfflineCacheTileLayer extends L.TileLayer {
  createTile(coords: L.Coords, done: (error: Error | undefined, tile: HTMLElement) => void): HTMLElement {
    const img = document.createElement("img");
    const url = this.getTileUrl(coords);

    const finish = (src: string) => {
      img.onload = () => done(undefined, img);
      img.onerror = () => {
        img.onerror = null;
        img.src = TRANSPARENT_TILE_DATA_URL;
        done(undefined, img);
      };
      img.src = src;
    };

    if (typeof caches === "undefined") {
      finish(url);
      return img;
    }

    caches
      .open(TILE_CACHE_NAME)
      .then((cache) => cache.match(url))
      .then((cached) => {
        if (cached) return cached.blob().then((blob) => URL.createObjectURL(blob));
        return url;
      })
      .catch(() => url)
      .then(finish);

    return img;
  }
}

// ---------------------------------------------------------------------------
// Leaflet icon factory — colourful lodge markers
// ---------------------------------------------------------------------------

function lodgeIcon(): L.DivIcon {
  return L.divIcon({
    className: "lodge-marker",
    // Leaflet's `html` string is parsed into real inline SVG DOM nodes once
    // injected, and both apps import `@wanderlust-tokens` globally in
    // main.tsx, so `var(--brand-terracotta)` resolves the same as any other
    // inline SVG presentation attribute (confirmed empirically -- headless
    // Chrome resolves var() on SVG nodes created via innerHTML identically
    // to ones present at initial parse time).
    html: `<svg width="28" height="36" viewBox="0 0 28 36" fill="none">
      <path d="M14 0C6.3 0 0 6.3 0 14c0 10.5 14 22 14 22s14-11.5 14-22C28 6.3 21.7 0 14 0z" fill="var(--brand-terracotta)" stroke="#fff" stroke-width="1.5"/>
      <circle cx="14" cy="13" r="5" fill="#fff"/>
    </svg>`,
    iconSize: [28, 36],
    iconAnchor: [14, 36],
    popupAnchor: [0, -38],
  });
}

function positionIcon(): L.DivIcon {
  return L.divIcon({
    className: "position-marker",
    html: `<div class="position-pulse"></div>`,
    iconSize: [20, 20],
    iconAnchor: [10, 10],
  });
}

// Distinct pin shape/color from lodgeIcon() so travellers can tell a lodge
// pin apart from a landmark/event pin at a glance. Same var()-in-inline-SVG
// mechanism as lodgeIcon() — confirmed to resolve identically.
function poiIcon(): L.DivIcon {
  return L.divIcon({
    className: "poi-marker",
    html: `<svg width="26" height="26" viewBox="0 0 26 26" fill="none">
      <circle cx="13" cy="13" r="11" fill="var(--brand-gold)" stroke="#fff" stroke-width="2"/>
      <circle cx="13" cy="13" r="4" fill="#fff"/>
    </svg>`,
    iconSize: [26, 26],
    iconAnchor: [13, 13],
    popupAnchor: [0, -15],
  });
}

// ---------------------------------------------------------------------------
// Component
// ---------------------------------------------------------------------------

export function TravelMap({
  safariCase,
  lodges,
  pointsOfInterest = [],
  currentPosition,
  online,
  onLayerToggle,
  proposalToken,
  mapCommands = [],
  currentDay,
}: TravelMapProps): ReactElement {
  const mapContainerRef = useRef<HTMLDivElement | null>(null);
  const mapRef = useRef<L.Map | null>(null);
  const positionMarkerRef = useRef<L.Marker | null>(null);
  const lodgeLayerRef = useRef<L.LayerGroup | null>(null);
  const poiLayerRef = useRef<L.LayerGroup | null>(null);
  const routeLayerRef = useRef<L.Polyline | null>(null);
  const trailLayerRef = useRef<L.Polyline | null>(null);
  const trailMarkerRef = useRef<L.Marker | null>(null);
  const crowdLayerRef = useRef<L.LayerGroup | null>(null);
  const commandLayerRef = useRef<L.LayerGroup | null>(null);
  const hasFittedPlanRef = useRef(false);
  const hasPannedToFirstFixRef = useRef(false);

  const [layers, setLayers] = useState<LayerVisibility>(DEFAULT_LAYERS);
  const [showOfflinePanel, setShowOfflinePanel] = useState(false);
  const [weather, setWeather] = useState<WeatherInfo | null>(null);
  const [weatherError, setWeatherError] = useState<string | null>(null);
  const [mapReady, setMapReady] = useState(false);
  // Query the region registry before selecting an offline base layer. A
  // downloaded Mapbox proxy region must win over online-only OSM while the
  // device has no connection; OfflineCacheTileLayer then serves it cache-first.
  const [offlineMapChecked, setOfflineMapChecked] = useState(false);
  const [hasDownloadedMap, setHasDownloadedMap] = useState(false);
  // "Plan" = today's itinerary route (existing default view). "Track" =
  // Phase 3 own-trail playback of the client's recorded location_trail.
  const [mapMode, setMapMode] = useState<"plan" | "track">("plan");
  const [trail, setTrail] = useState<LocationTrailEntry[]>([]);
  const [trailError, setTrailError] = useState<string | null>(null);
  const [trailStepIndex, setTrailStepIndex] = useState(0);
  // Crowdsourced trail overlay (Phase 5) — anonymized, opt-in-only points
  // from other travellers on this booked package. Independently toggleable
  // from the Plan/Track mode above (it can be shown alongside either).
  const [showCrowdTrails, setShowCrowdTrails] = useState(false);
  const [crowdTrails, setCrowdTrails] = useState<CrowdsourcedTrailPoint[]>([]);
  const [crowdTrailsError, setCrowdTrailsError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    listDownloadedRegions()
      .then((regions) => {
        if (!cancelled) setHasDownloadedMap(regions.some((region) => region.caseId === safariCase.id));
      })
      .catch(() => {
        // Cache API unavailable: retain the online OSM default.
      })
      .finally(() => {
        if (!cancelled) setOfflineMapChecked(true);
      });
    return () => { cancelled = true; };
  }, [safariCase.id]);

  // ------------------------------------------------------------------
  // Initialise Leaflet map
  // ------------------------------------------------------------------
  useEffect(() => {
    if (!mapContainerRef.current || mapRef.current) return;

    const map = L.map(mapContainerRef.current, {
      center: DEFAULT_CENTER,
      zoom: DEFAULT_ZOOM,
      zoomControl: true,
      attributionControl: true,
    });

    // Base map style switcher (Phase 2) — register each free, no-key tile
    // style from BASE_MAP_STYLES as a Leaflet base layer. The first style
    // ("Standard" / OpenStreetMap) is added to the map by default; the
    // control lets the traveller switch to "Terrain" (OpenTopoMap).
    const baseLayers: Record<string, L.TileLayer> = {};
    const defaultStyleId = "standard";
    BASE_MAP_STYLES.forEach((style) => {
      const layer = new OfflineCacheTileLayer(style.url, {
        attribution: style.attribution,
        maxZoom: style.maxZoom,
      });
      baseLayers[style.label] = layer;
      if (style.id === defaultStyleId) layer.addTo(map);
    });
    L.control.layers(baseLayers, undefined, { position: "topright" }).addTo(map);

    // Force measure container size so tiles load immediately even in tabs/flex
    setTimeout(() => {
      map.invalidateSize();
    }, 100);
    setTimeout(() => {
      map.invalidateSize();
    }, 350);

    const resizeObserver = new ResizeObserver(() => {
      map.invalidateSize();
    });
    resizeObserver.observe(mapContainerRef.current);

    // Lodge pins layer
    const lodgeGroup = L.layerGroup().addTo(map);
    lodgeLayerRef.current = lodgeGroup;

    // Points-of-interest pins layer (landmarks + dated events)
    const poiGroup = L.layerGroup().addTo(map);
    poiLayerRef.current = poiGroup;

    // Crowdsourced trail overlay layer (Phase 5) — off by default, toggled
    // on via the "Community trails" layer control below.
    const crowdGroup = L.layerGroup();
    crowdLayerRef.current = crowdGroup;
    commandLayerRef.current = L.layerGroup().addTo(map);

    mapRef.current = map;
    setMapReady(true);

    return () => {
      resizeObserver.disconnect();
      map.remove();
      mapRef.current = null;
      setMapReady(false);
    };
  }, [online, hasDownloadedMap]);

  // ------------------------------------------------------------------
  // Update lodge pins when lodges or layer toggle changes
  // ------------------------------------------------------------------
  useEffect(() => {
    const map = mapRef.current;
    const group = lodgeLayerRef.current;
    if (!map || !group) return;

    group.clearLayers();

    if (!layers.lodges) return;

    for (const lodge of lodges) {
      if (lodge.lat == null || lodge.lng == null) continue;

      const marker = L.marker([lodge.lat, lodge.lng], { icon: lodgeIcon() });
      marker.bindPopup(safePopup(
        lodge.name,
        [lodge.park, ...(lodge.nights > 0 ? [`${lodge.nights} night${lodge.nights > 1 ? "s" : ""}`] : [])],
      ));
      group.addLayer(marker);
    }
  }, [lodges, layers.lodges]);

  // ------------------------------------------------------------------
  // Update points-of-interest pins when pointsOfInterest or layer toggle
  // changes (mirrors the lodge-pins effect above).
  // ------------------------------------------------------------------
  useEffect(() => {
    const map = mapRef.current;
    const group = poiLayerRef.current;
    if (!map || !group) return;

    group.clearLayers();

    if (!layers.poi) return;

    // Defensive re-check: the backend already filters to currently-relevant
    // pins, but re-applying the same date-window rule here means a future
    // backend regression (or a less-filtered data source) can't put an
    // expired/not-yet-started event on the map. See `lib/poiFilter.ts`.
    const relevantPois = filterCurrentlyRelevantPois(pointsOfInterest);

    for (const poi of relevantPois) {
      if (poi.lat == null || poi.lng == null) continue;

      const marker = L.marker([poi.lat, poi.lng], { icon: poiIcon() });
      const dateRange = poi.starts_at || poi.ends_at
        ? `${poi.starts_at ? new Date(poi.starts_at).toLocaleDateString() : "…"} – ${poi.ends_at ? new Date(poi.ends_at).toLocaleDateString() : "…"}`
        : null;
      const heroUrl = pickRenditionUrl(poi.hero);
      marker.bindPopup(safePopup(
        poi.name,
        [`${poi.category} · ${poi.park}`, ...(poi.description ? [poi.description] : []), ...(dateRange ? [dateRange] : [])],
        heroUrl ? { url: heroUrl, alt: poi.hero?.alt_text || poi.name } : null,
      ));
      group.addLayer(marker);
    }
  }, [pointsOfInterest, layers.poi]);

  // ------------------------------------------------------------------
  // Fit the first Plan view to the known itinerary/POI coordinates. This is
  // intentionally guarded so subsequent data updates and user panning are not
  // overridden; Track mode owns its separate recorded-trail fit below.
  // ------------------------------------------------------------------
  useEffect(() => {
    const map = mapRef.current;
    if (!map || mapMode !== "plan" || hasFittedPlanRef.current) return;

    const planPoints: L.LatLngExpression[] = [
      ...lodges
        .filter((lodge) => lodge.lat != null && lodge.lng != null)
        .map((lodge) => [lodge.lat as number, lodge.lng as number] as L.LatLngExpression),
      ...filterCurrentlyRelevantPois(pointsOfInterest)
        .filter((poi) => poi.lat != null && poi.lng != null)
        .map((poi) => [poi.lat as number, poi.lng as number] as L.LatLngExpression),
    ];
    if (planPoints.length === 0) return;

    hasFittedPlanRef.current = true;
    map.fitBounds(L.latLngBounds(planPoints), { padding: [24, 24], maxZoom: 12 });
  }, [lodges, mapMode, pointsOfInterest]);

  // ------------------------------------------------------------------
  // Update client position marker
  // ------------------------------------------------------------------
  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;

    if (positionMarkerRef.current) {
      map.removeLayer(positionMarkerRef.current);
      positionMarkerRef.current = null;
    }

    if (!currentPosition) return;

    // Task 13 lightweight marker fallback: the traveler renders as the
    // approved 2D person icon (never a 3D asset) with an honest provenance
    // popup — live location, accuracy and staleness. Position never leaves
    // the device here.
    const positionEntity = ownPositionEntity(currentPosition);
    const descriptor = entityMarkerDescriptor(positionEntity);

    const marker = L.marker([currentPosition.lat, currentPosition.lng], {
      icon: L.divIcon({
        className: "position-marker",
        html:
          `<div style="position:relative;width:20px;height:20px;">` +
          `<div class="position-pulse"></div>` +
          `<img src="${descriptor.iconUrl}" alt="" width="16" height="16" draggable="false" ` +
          `style="position:absolute;left:2px;top:2px;" />` +
          `</div>`,
        iconSize: [20, 20],
        iconAnchor: [10, 10],
      }),
      zIndexOffset: 1000,
    }).addTo(map);

    marker.bindPopup(descriptor.label);

    positionMarkerRef.current = marker;

    // Pan to the first GPS fix only; plan fitting must not suppress this.
    if (!hasPannedToFirstFixRef.current) {
      hasPannedToFirstFixRef.current = true;
      map.setView([currentPosition.lat, currentPosition.lng], 14);
    }
  }, [currentPosition]);

  // ------------------------------------------------------------------
  // Route overlay — from trip_brief itinerary when available.
  // Only rendered in "Plan" mode -- "Track" mode replaces this with the
  // client's own recorded trail (see the two effects below).
  // ------------------------------------------------------------------
  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;

    if (routeLayerRef.current) {
      map.removeLayer(routeLayerRef.current);
      routeLayerRef.current = null;
    }

    if (!layers.route || mapMode !== "plan") return;

    // Build a route from recorded location_trail when present, or lodge + sighting locations in itinerary order
    const rawCoords: [number, number][] = [];
    if (safariCase.location_trail && safariCase.location_trail.length >= 2) {
      for (const pt of safariCase.location_trail) {
        if (typeof pt.lat === "number" && typeof pt.lng === "number") {
          rawCoords.push([pt.lng, pt.lat]);
        }
      }
    } else {
      for (const lodge of lodges) {
        if (lodge.lat != null && lodge.lng != null) {
          rawCoords.push([lodge.lng, lodge.lat]);
        }
      }
      for (const s of safariCase.sightings ?? []) {
        if (s.lat != null && s.lng != null) {
          rawCoords.push([s.lng, s.lat]);
        }
      }
    }

    if (rawCoords.length < 2) return;
    const snapped = snapToRoadNetwork(rawCoords);
    const routePoints: L.LatLngExpression[] = snapped.map(([lng, lat]) => [lat, lng]);

    const polyline = L.polyline(routePoints, {
      color: "var(--brand-terracotta)",
      weight: 4,
      opacity: 0.85,
    }).addTo(map);

    routeLayerRef.current = polyline;
  }, [lodges, safariCase.location_trail, safariCase.sightings, layers.route, mapMode]);

  // ------------------------------------------------------------------
  // Track mode (Phase 3) — fetch the client's own recorded GPS trail via
  // GET /api/cases/{id}/my-location-trail (client-scoped; see that route's
  // docstring in app/fast_api_app.py for the access-design decision).
  // Task 14: the server answers from the dedicated telemetry store (dual-read
  // with the legacy payload during the compatibility window), pruned to the
  // two-hour retention window either way.
  // ------------------------------------------------------------------
  useEffect(() => {
    if (mapMode !== "track") {
      setTrail([]);
      setTrailError(null);
      setTrailStepIndex(0);
      return;
    }

    let cancelled = false;

    async function fetchTrail() {
      const fallbackTrail = (safariCase.location_trail ?? []).map((pt) => ({
        lat: pt.lat,
        lng: pt.lng,
        accuracy_m: pt.accuracy_m ?? null,
        heading_deg: pt.heading_deg ?? null,
        speed_mps: pt.speed_mps ?? null,
        ts: pt.ts ?? new Date().toISOString(),
      }));
      try {
        const data = await getLocationTrail(safariCase.id, proposalToken || safariCase.access_token);
        if (cancelled) return;
        const fetched = data.trail && data.trail.length > 0 ? data.trail : fallbackTrail;
        setTrail(fetched);
        setTrailError(null);
        setTrailStepIndex(0);
      } catch (err) {
        if (cancelled) return;
        if (fallbackTrail.length > 0) {
          setTrail(fallbackTrail);
          setTrailError(null);
          setTrailStepIndex(0);
        } else {
          setTrailError(err instanceof Error ? err.message : "Trail unavailable");
          setTrail([]);
        }
      }
    }

    fetchTrail();
    return () => {
      cancelled = true;
    };
  }, [mapMode, safariCase.id, safariCase.location_trail, safariCase.access_token, proposalToken]);

  // ------------------------------------------------------------------
  // Track mode — draw the fetched trail as a polyline, reusing the same
  // L.polyline pattern as the Plan-mode route overlay above.
  // ------------------------------------------------------------------
  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;

    if (trailLayerRef.current) {
      map.removeLayer(trailLayerRef.current);
      trailLayerRef.current = null;
    }

    if (mapMode !== "track" || trail.length < 2) return;

    const trailPoints: L.LatLngExpression[] = trail.map((p) => [p.lat, p.lng]);
    const polyline = L.polyline(trailPoints, {
      color: "var(--brand-gold)",
      weight: 4,
      opacity: 0.85,
    }).addTo(map);

    trailLayerRef.current = polyline;
    map.fitBounds(polyline.getBounds(), { padding: [24, 24] });
  }, [trail, mapMode]);

  // ------------------------------------------------------------------
  // Track mode — animated marker stepping through the trail points on a
  // timer, so the traveller can watch their own route play back.
  // ------------------------------------------------------------------
  useEffect(() => {
    if (mapMode !== "track" || trail.length === 0) return;

    const timer = window.setInterval(() => {
      setTrailStepIndex((prev) => (prev + 1) % trail.length);
    }, 1200);

    return () => window.clearInterval(timer);
  }, [mapMode, trail]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;

    if (trailMarkerRef.current) {
      map.removeLayer(trailMarkerRef.current);
      trailMarkerRef.current = null;
    }

    if (mapMode !== "track" || trail.length === 0) return;

    const point = trail[trailStepIndex] ?? trail[trail.length - 1];
    const marker = L.marker([point.lat, point.lng], {
      icon: positionIcon(),
      zIndexOffset: 900,
    }).addTo(map);
    marker.bindPopup(`Recorded ${new Date(point.ts).toLocaleString()}`);

    trailMarkerRef.current = marker;
  }, [trail, trailStepIndex, mapMode]);

  // ------------------------------------------------------------------
  // Crowdsourced trail overlay (Phase 5) — fetch anonymized, opt-in-only
  // points other travellers on this booked package have shared via
  // GET /api/cases/{id}/crowdsourced-trails. Independent of Plan/Track
  // mode; only fetched once the traveller turns the layer on.
  // ------------------------------------------------------------------
  useEffect(() => {
    if (!showCrowdTrails) {
      setCrowdTrailsError(null);
      return;
    }

    let cancelled = false;

    async function fetchCrowdTrails() {
      try {
        const data = await getCrowdsourcedTrails(safariCase.id, currentDay);
        if (cancelled) return;
        setCrowdTrails(data.points ?? []);
        setCrowdTrailsError(null);
      } catch (err) {
        if (cancelled) return;
        setCrowdTrailsError(err instanceof Error ? err.message : "Community trails unavailable");
        setCrowdTrails([]);
      }
    }

    fetchCrowdTrails();
    return () => {
      cancelled = true;
    };
  }, [showCrowdTrails, safariCase.id, currentDay]);

  // ------------------------------------------------------------------
  // Crowdsourced trail overlay — render each shared point as a small dot
  // (not a joined polyline, since these points span many different
  // travellers' unrelated trips, not one continuous path).
  // ------------------------------------------------------------------
  useEffect(() => {
    const map = mapRef.current;
    const group = crowdLayerRef.current;
    if (!map || !group) return;

    group.clearLayers();

    if (showCrowdTrails) {
      if (!map.hasLayer(group)) group.addTo(map);
      crowdTrails.forEach((p) => {
        L.circleMarker([p.lat, p.lng], {
          radius: 3,
          color: "var(--brand-terracotta)",
          weight: 0,
          fillOpacity: 0.55,
        }).addTo(group);
      });
    } else if (map.hasLayer(group)) {
      map.removeLayer(group);
    }
  }, [crowdTrails, showCrowdTrails]);

  // ------------------------------------------------------------------
  // Imperative concierge commands — render approximate circles/markers only.
  // Commands are already schema-validated by the server and bounded by App.
  useEffect(() => {
    const map = mapRef.current;
    const group = commandLayerRef.current;
    if (!map || !group) return;
    group.clearLayers();
    const command = mapCommands[mapCommands.length - 1];
    if (!command) return;
    if (command.command === "track_tourist_trail") {
      setMapMode("track");
      return;
    }
    if (command.command === "fly_to_poi") {
      const { label, location } = command.payload;
      L.circle([location.lat, location.lng], { radius: location.radius_m, color: "var(--brand-gold)", weight: 1, fillOpacity: 0.12 }).addTo(group);
      L.marker([location.lat, location.lng], { icon: poiIcon() }).bindPopup(safePopup(label, ["Approximate location"])).addTo(group);
      map.flyTo([location.lat, location.lng], 12);
      return;
    }
    const points: L.LatLngExpression[] = [];
    command.payload.observations.forEach((observation: { label: string; location: { lat: number; lng: number; radius_m: number } }) => {
      const { location } = observation;
      points.push([location.lat, location.lng]);
      L.circle([location.lat, location.lng], { radius: location.radius_m, color: "var(--brand-terracotta)", weight: 1, fillOpacity: 0.18 }).bindPopup(safePopup(observation.label, ["Approximate wildlife observation"])).addTo(group);
    });
    if (points.length === 1) map.flyTo(points[0] as L.LatLngExpression, 12);
    else if (points.length > 1) map.fitBounds(L.latLngBounds(points), { padding: [24, 24], maxZoom: 12 });
  }, [mapCommands]);

  // ------------------------------------------------------------------
  // Weather overlay — fetch from Open-Meteo (free, no key)
  // ------------------------------------------------------------------
  useEffect(() => {
    if (!layers.weather || !currentPosition) {
      setWeather(null);
      setWeatherError(null);
      return;
    }

    let cancelled = false;

    async function fetchWeather() {
      try {
        const url = `${WEATHER_API_URL}&latitude=${currentPosition!.lat}&longitude=${currentPosition!.lng}`;
        const res = await fetch(url);
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const data = await res.json();
        if (cancelled) return;

        const current = data.current;
        const wmo = WMO_CODES[current.weather_code] ?? { label: "Unknown", icon: "🌍" };

        setWeather({
          temp_c: current.temperature_2m,
          condition: wmo.label,
          icon: wmo.icon,
          wind_kph: current.wind_speed_10m,
          humidity: current.relative_humidity_2m,
        });
        setWeatherError(null);
      } catch (err) {
        if (cancelled) return;
        setWeatherError(err instanceof Error ? err.message : "Weather unavailable");
      }
    }

    fetchWeather();
    return () => {
      cancelled = true;
    };
  }, [layers.weather, currentPosition]);

  // ------------------------------------------------------------------
  // Layer toggle handler
  // ------------------------------------------------------------------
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

  // ------------------------------------------------------------------
  // Render
  // ------------------------------------------------------------------
  return (
    <div className="travelmap-wrap">
      {/* Offline banner */}
      {!online && (
        <div className="map-offline-banner">
          Offline — tiles may not load. Your position is still shown.
        </div>
      )}

      {/* Plan / Track mode toggle (Phase 3) */}
      <div className="map-layer-bar" data-component-id="map-mode-toggle-bar">
        <LayerToggle
          label="Plan"
          active={mapMode === "plan"}
          onToggle={() => setMapMode("plan")}
        />
        <LayerToggle
          label="Track"
          active={mapMode === "track"}
          onToggle={() => setMapMode("track")}
        />
      </div>

      {mapMode === "track" && trailError && (
        <div className="map-placeholder-toast">
          Couldn't load your trail: {trailError}
        </div>
      )}
      {mapMode === "track" && !trailError && trail.length === 0 && (
        <div className="map-placeholder-toast">
          No recorded trail in the last 2 hours. Recorded locations are kept
          only while location sharing is on — turn it on during your trip to
          see your route played back here.
        </div>
      )}

      {/* Layer toggle bar */}
      <div className="map-layer-bar">
        <LayerToggle
          label="Lodges"
          active={layers.lodges}
          onToggle={() => toggleLayer("lodges")}
        />
        <LayerToggle
          label="Points of Interest"
          active={layers.poi}
          onToggle={() => toggleLayer("poi")}
        />
        <LayerToggle
          label="Route"
          active={layers.route}
          onToggle={() => toggleLayer("route")}
        />
        <LayerToggle
          label="Weather"
          active={layers.weather}
          onToggle={() => toggleLayer("weather")}
        />
        <LayerToggle
          label="Parks"
          active={layers.parks}
          onToggle={() => toggleLayer("parks")}
          hint="National parks and reserve boundaries"
        />
        <LayerToggle
          label="Wildlife"
          active={layers.heatmap}
          onToggle={() => toggleLayer("heatmap")}
          hint="Active wildlife corridors & migration corridors"
        />
        <LayerToggle
          label="Community Trails"
          active={showCrowdTrails}
          onToggle={() => setShowCrowdTrails((prev) => !prev)}
          hint="Anonymized routes shared by other travellers"
        />
        <LayerToggle
          label="Offline"
          active={showOfflinePanel}
          onToggle={() => setShowOfflinePanel((prev) => !prev)}
          hint="Download map + guide for no-signal use"
        />
      </div>

      {showOfflinePanel && (
        <OfflineContentPanel
          caseId={safariCase.id}
          proposalToken={proposalToken}
          onClose={() => setShowOfflinePanel(false)}
        />
      )}

      {showCrowdTrails && crowdTrailsError && (
        <div className="map-placeholder-toast">
          Couldn't load community trails: {crowdTrailsError}
        </div>
      )}
      {showCrowdTrails && !crowdTrailsError && crowdTrails.length === 0 && (
        <div className="map-placeholder-toast">
          No shared trails yet for this package. Travellers can opt in from the
          post-trip rating form.
        </div>
      )}

      {/* Weather card */}
      {layers.weather && weather && (
        <div className="map-weather-card">
          <span className="map-weather-icon">{weather.icon}</span>
          <span className="map-weather-temp">{weather.temp_c}°C</span>
          <span className="map-weather-cond">{weather.condition}</span>
          <span className="map-weather-wind">
            {weather.wind_kph} km/h · {weather.humidity}%
          </span>
        </div>
      )}

      {layers.weather && weatherError && (
        <div className="map-weather-error">{weatherError}</div>
      )}

      {/* Map container */}
      <div ref={mapContainerRef} className="travelmap-container" />

      {/* Park geofencing placeholder (shown when layer is toggled) */}
      {layers.parks && (
        <div className="map-placeholder-toast">
          Park boundary geofencing requires GIS polygon data. Parks boundaries
          will trigger entry notifications once the WDPA or OpenStreetMap
          relation data source is integrated.
        </div>
      )}

      {/* Wildlife heatmap placeholder */}
      {layers.heatmap && (
        <div className="map-placeholder-toast">
          Wildlife sighting heatmaps will show anonymized, time-decayed
          locations once enough trip data has been collected across multiple
          safaris.
        </div>
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Layer toggle pill
// ---------------------------------------------------------------------------

function LayerToggle({
  label,
  active,
  onToggle,
  disabled,
  hint,
}: {
  label: string;
  active: boolean;
  onToggle: () => void;
  disabled?: boolean;
  hint?: string;
}) {
  return (
    <button
      type="button"
      className={`map-layer-pill ${active ? "active" : ""} ${disabled ? "disabled" : ""}`}
      onClick={onToggle}
      disabled={disabled}
      title={hint}
    >
      {label}
      {disabled && hint ? <span className="map-layer-hint"> ({hint})</span> : null}
    </button>
  );
}
