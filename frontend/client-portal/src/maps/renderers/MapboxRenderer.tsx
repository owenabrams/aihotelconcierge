import { useEffect, useRef } from "react";
import type { ReactElement } from "react";
import "mapbox-gl/dist/mapbox-gl.css";
import type { RendererProps } from "./rendererTypes";
import { entityDrawOptions, mapboxEntityOptions, mapboxTrailOptions, trailLineDescriptor } from "./entityTrailAdapters";
import { TRAIL_STYLES } from "../trails/trailModel";

const TRAIL_SOURCE_ID = "safari-trails";
const MAPBOX_DEFAULT_TOKEN =
  (import.meta as unknown as { env?: Record<string, string | undefined> }).env?.VITE_MAPBOX_PUBLIC_TOKEN || "keyless-raster-shim";

function ensureKeylessMapboxShim() {
  if (typeof window !== "undefined" && !(window as unknown as { __safariTileFetchPatched?: boolean }).__safariTileFetchPatched) {
    (window as unknown as { __safariTileFetchPatched?: boolean }).__safariTileFetchPatched = true;
    const originalFetch = window.fetch.bind(window);
    window.fetch = async (input, init) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : "";
      if (url.includes("api.mapbox.com/map-sessions") || url.includes("events.mapbox.com")) {
        return new Response("{}", { status: 200, headers: { "Content-Type": "application/json" } });
      }
      return originalFetch(input, init);
    };
  }
}

export default function MapboxRenderer({ camera, onCameraChange, onError, entities = [], trailSegments = [] }: RendererProps): ReactElement {
  const host = useRef<HTMLDivElement>(null);
  const mapRef = useRef<import("mapbox-gl").Map | undefined>(undefined);
  const glRef = useRef<typeof import("mapbox-gl").default | undefined>(undefined);
  const markerRefs = useRef<Array<{ el: HTMLElement; marker: import("mapbox-gl").Marker }>>([]);
  const hasFitRef = useRef(false);
  const dataRef = useRef<{ entities: NonNullable<RendererProps["entities"]>; trailSegments: NonNullable<RendererProps["trailSegments"]> }>({ entities, trailSegments });
  dataRef.current = { entities, trailSegments };

  function drawOverlays() {
    const map = mapRef.current;
    const mapboxgl = glRef.current;
    if (!map || !mapboxgl) return;
    for (const entry of markerRefs.current) entry.marker.remove();
    markerRefs.current = [];
    const { entities: currentEntities, trailSegments: currentSegments } = dataRef.current;
    const allCoords: Array<[number, number]> = [];
    // Lightweight entity markers: 2D icon fallbacks with provenance labels.
    const surface = { rendererSupportsGroundClamp: false, waterLevelM: null, photorealProvider: false };
    for (const entity of currentEntities) {
      const draw = entityDrawOptions(entity, surface);
      const options = mapboxEntityOptions(draw);
      const el = document.createElement("div");
      el.setAttribute("role", "img");
      el.setAttribute("aria-label", options.ariaLabel);
      el.innerHTML = options.elementHtml;
      const marker = new mapboxgl.Marker(el, { anchor: options.anchor })
        .setLngLat([entity.position.longitude, entity.position.latitude])
        .addTo(map);
      markerRefs.current.push({ el, marker });
      allCoords.push([entity.position.longitude, entity.position.latitude]);
    }
    // Provenance trails through one GeoJSON source styled per kind.
    const source = map.getSource(TRAIL_SOURCE_ID);
    if (source && "setData" in source) {
      const descriptors = currentSegments
        .map(trailLineDescriptor)
        .filter((descriptor) => descriptor.coordinates.length >= 2);
      for (const d of descriptors) {
        for (const c of d.coordinates) allCoords.push(c);
      }
      const features = descriptors.map((descriptor) => ({
        type: "Feature" as const,
        properties: { kind: descriptor.kind, label: mapboxTrailOptions(descriptor).label },
        geometry: { type: "LineString" as const, coordinates: descriptor.coordinates },
      }));
      (source as import("mapbox-gl").GeoJSONSource).setData({ type: "FeatureCollection", features });
    }
    if (!hasFitRef.current && allCoords.length >= 2 && typeof map.fitBounds === "function") {
      let minLng = Infinity, minLat = Infinity, maxLng = -Infinity, maxLat = -Infinity;
      for (const [lng, lat] of allCoords) {
        if (lng < minLng) minLng = lng;
        if (lat < minLat) minLat = lat;
        if (lng > maxLng) maxLng = lng;
        if (lat > maxLat) maxLat = lat;
      }
      if (Number.isFinite(minLng) && Number.isFinite(minLat)) {
        hasFitRef.current = true;
        map.fitBounds([[minLng, minLat], [maxLng, maxLat]], { padding: 48, maxZoom: 12, duration: 0 });
      }
    }
  }

  const initialCameraRef = useRef(camera);
  const lastCameraRef = useRef<RendererProps["camera"]>(null);

  useEffect(() => {
    ensureKeylessMapboxShim();
    let map: import("mapbox-gl").Map | undefined;
    void import("mapbox-gl").then(({ default: mapboxgl }) => {
      if (!host.current) return;
      if (mapboxgl) mapboxgl.accessToken = MAPBOX_DEFAULT_TOKEN;
      glRef.current = mapboxgl;
      const initCam = initialCameraRef.current;
      map = new mapboxgl.Map({
        container: host.current,
        style: {
          version: 8,
          sources: {
            safari: {
              type: "raster",
              tiles: [
                "https://services.arcgisonline.com/ArcGIS/rest/services/World_Topo_Map/MapServer/tile/{z}/{y}/{x}",
              ],
              tileSize: 256,
              attribution: "Tiles © Esri — World Topographic Map",
            },
          },
          layers: [{ id: "safari", type: "raster", source: "safari" }],
        },
        center: [initCam?.longitude ?? 20, initCam?.latitude ?? 1],
        zoom: 5,
      });
      map.on("load", () => {
        mapRef.current = map;
        map!.addSource(TRAIL_SOURCE_ID, { type: "geojson", data: { type: "FeatureCollection", features: [] } });
        for (const kind of Object.keys(TRAIL_STYLES) as Array<keyof typeof TRAIL_STYLES>) {
          const dashArray = TRAIL_STYLES[kind].dashArray;
          map!.addLayer({
            id: `safari-trail-${kind}-casing`,
            type: "line",
            source: TRAIL_SOURCE_ID,
            filter: ["==", ["get", "kind"], kind],
            layout: { "line-join": "round", "line-cap": "round" },
            paint: {
              "line-color": "#18140f",
              "line-width": kind === "recorded" ? 8.5 : 6.5,
              "line-opacity": 0.65,
            },
          });
          map!.addLayer({
            id: `safari-trail-${kind}`,
            type: "line",
            source: TRAIL_SOURCE_ID,
            filter: ["==", ["get", "kind"], kind],
            layout: { "line-join": "round", "line-cap": "round" },
            paint: {
              "line-color": kind === "recorded" ? "#C08A2D" : "#D8954E",
              "line-width": kind === "recorded" ? 4.5 : 3.5,
              ...(dashArray ? { "line-dasharray": dashArray } : {}),
            },
          });
        }
        drawOverlays();
      });
      map.on("moveend", () => {
        if (!map) return;
        const nextCam = {
          longitude: map.getCenter().lng,
          latitude: map.getCenter().lat,
          height: 0,
          heading: map.getBearing(),
          pitch: map.getPitch(),
        };
        lastCameraRef.current = nextCam;
        onCameraChange(nextCam);
      });
      map.on("error", () => onError("The Mapbox map could not load."));
    }).catch(() => onError("The Mapbox map could not load."));
    return () => {
      for (const entry of markerRefs.current) entry.marker.remove();
      markerRefs.current = [];
      map?.remove();
      mapRef.current = undefined;
      glRef.current = undefined;
    };
  }, [onCameraChange, onError]);

  // Handle external camera intents (North, Reset, etc.)
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !camera) return;
    if (
      lastCameraRef.current &&
      Math.abs(lastCameraRef.current.longitude - camera.longitude) < 0.0001 &&
      Math.abs(lastCameraRef.current.latitude - camera.latitude) < 0.0001 &&
      Math.abs(lastCameraRef.current.heading - camera.heading) < 0.2
    ) {
      return;
    }
    lastCameraRef.current = camera;
    map.flyTo({
      center: [camera.longitude, camera.latitude],
      bearing: camera.heading,
      pitch: Math.max(0, -camera.pitch),
      duration: 1000,
    });
  }, [camera]);

  // Redraw overlays when the authorized data changes (keyed by stable IDs).
  const overlayKey = `${entities.map((entity) => entity.id).join(",")}|${trailSegments.map((segment) => segment.id).join(",")}`;
  useEffect(() => {
    drawOverlays();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [overlayKey]);

  return <div className="map-renderer-canvas" ref={host} aria-label="Mapbox map" />;
}
