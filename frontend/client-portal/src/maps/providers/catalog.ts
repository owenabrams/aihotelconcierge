import type { MapRendererId, MapSourceId, MapTerrainId } from "../mapTypes";

export type ProviderSource = {
  id: MapSourceId;
  label: string;
  renderer: MapRendererId;
  attribution: string;
  terrain: readonly MapTerrainId[];
  requiresBrowserCredential: boolean;
};

/** Static product catalogue. Availability always comes from an authorized server config. */
export const PROVIDER_CATALOG: Record<MapSourceId, ProviderSource> = {
  "google-photoreal-direct": { id: "google-photoreal-direct", label: "Google Photorealistic 3D", renderer: "cesium", attribution: "© Google", terrain: ["ellipsoid"], requiresBrowserCredential: true },
  "google-photoreal-ion": { id: "google-photoreal-ion", label: "Google Photorealistic 3D via Cesium ion", renderer: "cesium", attribution: "© Google · © Cesium ion", terrain: ["ion-world-terrain", "ellipsoid"], requiresBrowserCredential: true },
  "ion-bing-aerial": { id: "ion-bing-aerial", label: "Bing Aerial via Cesium ion", renderer: "cesium", attribution: "© Microsoft · © Cesium ion", terrain: ["ion-world-terrain", "ellipsoid"], requiresBrowserCredential: true },
  "ion-bing-labels": { id: "ion-bing-labels", label: "Bing Aerial with labels via Cesium ion", renderer: "cesium", attribution: "© Microsoft · © Cesium ion", terrain: ["ion-world-terrain", "ellipsoid"], requiresBrowserCredential: true },
  "esri-satellite": { id: "esri-satellite", label: "Esri satellite", renderer: "cesium", attribution: "Tiles © Esri", terrain: ["ellipsoid"], requiresBrowserCredential: false },
  "mapbox-globe": { id: "mapbox-globe", label: "Mapbox globe", renderer: "mapbox", attribution: "© Mapbox · © OpenStreetMap contributors", terrain: ["mapbox-dem", "ellipsoid"], requiresBrowserCredential: false },
  "mapbox-satellite": { id: "mapbox-satellite", label: "Mapbox satellite", renderer: "mapbox", attribution: "© Mapbox · © OpenStreetMap contributors", terrain: ["mapbox-dem", "ellipsoid"], requiresBrowserCredential: false },
  "osm-standard": { id: "osm-standard", label: "OpenStreetMap", renderer: "leaflet", attribution: "© OpenStreetMap contributors", terrain: ["ellipsoid"], requiresBrowserCredential: false },
  "offline-raster": { id: "offline-raster", label: "Downloaded map", renderer: "leaflet", attribution: "Downloaded authorized map area", terrain: ["ellipsoid"], requiresBrowserCredential: false },
  "offline-story": { id: "offline-story", label: "Text journey", renderer: "text", attribution: "No map imagery is available", terrain: ["ellipsoid"], requiresBrowserCredential: false },
};

export const DEFAULT_PROVIDER_PRECEDENCE: readonly MapSourceId[] = [
  "google-photoreal-direct", "google-photoreal-ion", "esri-satellite", "mapbox-globe", "mapbox-satellite", "osm-standard", "offline-raster", "offline-story",
];
