/** Renderer-neutral, serializable map state. No provider SDK types belong here. */
export type MapRendererId = "cesium" | "mapbox" | "leaflet" | "text";

export type MapSourceId =
  | "google-photoreal-direct"
  | "google-photoreal-ion"
  | "ion-bing-aerial"
  | "ion-bing-labels"
  | "esri-satellite"
  | "mapbox-globe"
  | "mapbox-satellite"
  | "osm-standard"
  | "offline-raster"
  | "offline-story";

export type MapTerrainId = "ion-world-terrain" | "reearth-mapterhorn" | "mapbox-dem" | "ellipsoid";
export type MapPresetId = "calm" | "natural" | "contrast" | "nvg" | "flir" | "crt" | "noir" | "snow";
export type MapCameraMode = "follow" | "top-down" | "tilt" | "north" | "reset" | "global";

export type MapCamera = {
  longitude: number;
  latitude: number;
  height: number;
  heading: number;
  pitch: number;
};

export type MapLayerId = "recorded-route" | "estimated-route" | "planned-route" | "sightings" | "entities";

export type MapViewState = {
  sourceId: MapSourceId | null;
  terrainId: MapTerrainId;
  presetId: MapPresetId;
  camera: MapCamera | null;
  layers: Record<MapLayerId, boolean>;
  selectedStopId: string | null;
  followEntityId: string | null;
};

export const DEFAULT_MAP_LAYERS: Record<MapLayerId, boolean> = {
  "recorded-route": true,
  "estimated-route": true,
  "planned-route": false,
  sightings: true,
  entities: true,
};
