import { useEffect, useRef, useState } from "react";
import type { ReactElement } from "react";
import "leaflet/dist/leaflet.css";
import type { RendererProps } from "./rendererTypes";
import { entityDrawOptions, leafletEntityOptions, leafletTrailOptions, trailLineDescriptor } from "./entityTrailAdapters";
import { generateCurvedTrail } from "../trails/trailGeometry";

type BaseStyleId = "osm" | "topo" | "satellite";

const ZERO_KEY_BASE_LAYERS: Record<
  BaseStyleId,
  { label: string; url: string; attribution: string; maxZoom: number; subdomains?: string[] }
> = {
  osm: {
    label: "Topographic Atlas (English)",
    url: "https://services.arcgisonline.com/ArcGIS/rest/services/World_Topo_Map/MapServer/tile/{z}/{y}/{x}",
    attribution: 'Tiles &copy; <a href="https://www.esri.com/">Esri</a>, HERE, Garmin, USGS',
    maxZoom: 19,
  },
  topo: {
    label: "National Geographic (English)",
    url: "https://services.arcgisonline.com/ArcGIS/rest/services/NatGeo_World_Map/MapServer/tile/{z}/{y}/{x}",
    attribution:
      'Tiles &copy; <a href="https://www.esri.com/">Esri</a> &mdash; National Geographic',
    maxZoom: 16,
  },
  satellite: {
    label: "Satellite Imagery",
    url: "https://services.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
    attribution: "Tiles &copy; Esri",
    maxZoom: 18,
  },
};

export default function LeafletRenderer({
  camera,
  onCameraChange,
  onError,
  entities = [],
  trailSegments = [],
  storyItems = [],
  selectedStop = null,
  onSelectStop,
  isEditMode = false,
  isSnappingEnabled = true,
  onMoveStop,
  onAddStop,
  onUpdateTrail,
}: RendererProps): ReactElement {
  const host = useRef<HTMLDivElement>(null);
  const mapRef = useRef<import("leaflet").Map | undefined>(undefined);
  const tileLayerRef = useRef<import("leaflet").TileLayer | undefined>(undefined);
  const overlayRef = useRef<import("leaflet").LayerGroup | undefined>(undefined);
  const hasFitBoundsRef = useRef(false);
  const [baseStyle, setBaseStyle] = useState<BaseStyleId>("osm");

  const initialCameraRef = useRef(camera);
  const lastCameraRef = useRef<RendererProps["camera"]>(null);

  useEffect(() => {
    let map: import("leaflet").Map | undefined;
    let resizeObserver: ResizeObserver | undefined;
    void import("leaflet")
      .then(({ default: L }) => {
        if (!host.current) return;
        const initCam = initialCameraRef.current;
        const defaultLat =
          initCam?.latitude ??
          selectedStop?.location?.lat ??
          storyItems.find((s) => s.location != null)?.location?.lat ??
          trailSegments[0]?.points[0]?.latitude ??
          -1.5;
        const defaultLng =
          initCam?.longitude ??
          selectedStop?.location?.lng ??
          storyItems.find((s) => s.location != null)?.location?.lng ??
          trailSegments[0]?.points[0]?.longitude ??
          35.0;

        map = L.map(host.current, { zoomControl: true }).setView([defaultLat, defaultLng], 8);
        const cfg = ZERO_KEY_BASE_LAYERS.osm;
        tileLayerRef.current = L.tileLayer(cfg.url, {
          attribution: cfg.attribution,
          maxZoom: cfg.maxZoom,
          subdomains: cfg.subdomains ?? ["a", "b", "c"],
        }).addTo(map);

        mapRef.current = map;
        overlayRef.current = L.layerGroup().addTo(map);

        setTimeout(() => {
          map?.invalidateSize();
        }, 80);

        resizeObserver = new ResizeObserver(() => {
          map?.invalidateSize();
        });
        resizeObserver.observe(host.current);

        map.on("moveend", () => {
          if (!map) return;
          const nextCam = {
            longitude: map.getCenter().lng,
            latitude: map.getCenter().lat,
            height: 0,
            heading: 0,
            pitch: -89,
          };
          lastCameraRef.current = nextCam;
          onCameraChange(nextCam);
        });
      })
      .catch(() => onError("The fallback map could not load."));

    return () => {
      resizeObserver?.disconnect();
      map?.remove();
      mapRef.current = undefined;
      tileLayerRef.current = undefined;
      overlayRef.current = undefined;
      hasFitBoundsRef.current = false;
    };
  }, [onCameraChange, onError]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;
    void import("leaflet").then(({ default: L }) => {
      if (!mapRef.current) return;
      if (tileLayerRef.current) {
        mapRef.current.removeLayer(tileLayerRef.current);
      }
      const cfg = ZERO_KEY_BASE_LAYERS[baseStyle];
      tileLayerRef.current = L.tileLayer(cfg.url, {
        attribution: cfg.attribution,
        maxZoom: cfg.maxZoom,
        ...(cfg.subdomains ? { subdomains: cfg.subdomains } : {}),
      }).addTo(mapRef.current);
    });
  }, [baseStyle]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !camera) return;
    if (
      lastCameraRef.current &&
      Math.abs(lastCameraRef.current.longitude - camera.longitude) < 0.0001 &&
      Math.abs(lastCameraRef.current.latitude - camera.latitude) < 0.0001
    ) {
      return;
    }
    lastCameraRef.current = camera;
    map.panTo([camera.latitude, camera.longitude], { animate: true, duration: 1 });
  }, [camera]);

  // Draw two-layer Champagne Gold cased trails, numbered story pins, and entity markers
  useEffect(() => {
    const map = mapRef.current;
    const overlay = overlayRef.current;
    if (!map || !overlay) return;
    let cancelled = false;
    void import("leaflet")
      .then(({ default: L }) => {
        if (cancelled) return;
        overlay.clearLayers();
        const allBoundsLatLngs: [number, number][] = [];

        for (const segment of trailSegments) {
          const descriptor = trailLineDescriptor(segment);
          if (descriptor.coordinates.length < 2) continue;
          const options = leafletTrailOptions(descriptor);
          const curved = generateCurvedTrail(descriptor.coordinates as [number, number][], 10);
          const latLngs = curved.map(([lng, lat]) => [lat, lng] as [number, number]);
          allBoundsLatLngs.push(...latLngs);

          // Outer dark obsidian casing for high contrast over OSM/Topo/Satellite
          L.polyline(latLngs, {
            color: "#18140f",
            weight: options.weight + 5,
            opacity: 0.65,
            lineCap: "round",
            lineJoin: "round",
          }).addTo(overlay);

          // Inner Champagne Gold core (interactive rope in edit mode)
          const coreLine = L.polyline(latLngs, {
            color: "#d8954e",
            dashArray: options.dashArray ?? undefined,
            weight: Math.max(4, options.weight + 1),
            opacity: 0.96,
            lineCap: "round",
            lineJoin: "round",
          });

          if (isEditMode) {
            coreLine.bindTooltip("🪢 Click line to bend trail rope", { sticky: true });
            coreLine.on("click", (e: { latlng: { lat: number; lng: number } }) => {
              const clickLat = e.latlng.lat;
              const clickLng = e.latlng.lng;
              let bestIdx = 1;
              let bestDist = Infinity;
              for (let i = 0; i < latLngs.length - 1; i++) {
                const d = Math.hypot(latLngs[i][0] - clickLat, latLngs[i][1] - clickLng);
                if (d < bestDist) {
                  bestDist = d;
                  bestIdx = i + 1;
                }
              }
              const newTrail = [...latLngs];
              newTrail.splice(bestIdx, 0, [clickLat, clickLng]);
              if (onUpdateTrail) {
                void onUpdateTrail(newTrail);
              }
            });

            // Sample bend knot handles along the polyline so user can grab and bend the rope anywhere
            const step = Math.max(6, Math.floor(latLngs.length / 16));
            for (let k = step; k < latLngs.length - 2; k += step) {
              const [kLat, kLng] = latLngs[k];
              const knotIdx = k;
              const knotMarker = L.marker([kLat, kLng], {
                draggable: true,
                icon: L.divIcon({
                  className: "leaflet-rope-bend-knot",
                  html: '<div style="width:12px;height:12px;border-radius:50%;background:#ffd700;border:2px solid #18140f;box-shadow:0 0 6px rgba(255,215,0,0.8);cursor:grab;" title="Drag to bend trail rope curve"></div>',
                  iconSize: [12, 12],
                  iconAnchor: [6, 6],
                }),
                zIndexOffset: 1100,
              });

              knotMarker.on("drag", (dragEv: { target: { getLatLng: () => { lat: number; lng: number } } }) => {
                const pos = dragEv.target.getLatLng();
                const updated = [...latLngs];
                updated[knotIdx] = [pos.lat, pos.lng];
                if (knotIdx > 0) {
                  updated[knotIdx - 1] = [
                    (updated[knotIdx - 1][0] + pos.lat) / 2,
                    (updated[knotIdx - 1][1] + pos.lng) / 2,
                  ];
                }
                if (knotIdx < updated.length - 1) {
                  updated[knotIdx + 1] = [
                    (updated[knotIdx + 1][0] + pos.lat) / 2,
                    (updated[knotIdx + 1][1] + pos.lng) / 2,
                  ];
                }
                coreLine.setLatLngs(updated);
              });

              knotMarker.on("dragend", (dragEv: { target: { getLatLng: () => { lat: number; lng: number } } }) => {
                const pos = dragEv.target.getLatLng();
                const updated = [...latLngs];
                updated[knotIdx] = [pos.lat, pos.lng];
                if (onUpdateTrail) {
                  void onUpdateTrail(updated);
                }
              });

              knotMarker.addTo(overlay);
            }
          } else {
            coreLine.bindTooltip(options.tooltipText, { sticky: true });
          }

          coreLine.addTo(overlay);
        }

        // Numbered story-beat pins
        const locatedStops = storyItems.filter((s) => s.location != null);
        if (allBoundsLatLngs.length === 0 && locatedStops.length >= 2) {
          const raw = locatedStops.map((s) => [s.location!.lng, s.location!.lat] as [number, number]);
          const curved = generateCurvedTrail(raw, 12);
          const latLngs = curved.map(([lng, lat]) => [lat, lng] as [number, number]);
          allBoundsLatLngs.push(...latLngs);
          L.polyline(latLngs, { color: "#18140f", weight: 8, opacity: 0.65 }).addTo(overlay);
          L.polyline(latLngs, { color: "#d8954e", weight: 4, opacity: 0.96 }).addTo(overlay);
        }

        locatedStops.forEach((item, idx) => {
          const { lat, lng } = item.location!;
          allBoundsLatLngs.push([lat, lng]);
          const badgeNum = String(idx + 1).padStart(2, "0");
          const isSelected = selectedStop?.id === item.id;
          const marker = L.marker([lat, lng], {
            draggable: isEditMode,
            icon: L.divIcon({
              className: "leaflet-story-beat-pin",
              html: `<div style="display:inline-flex;align-items:center;gap:5px;padding:3px 8px;border-radius:999px;background:${
                isSelected ? "#ff385c" : isEditMode ? "#c08a2d" : "rgba(18,15,12,0.92)"
              };color:#f7f4ed;border:1.5px solid ${isEditMode ? "#ffd700" : "#e8b47c"};font-size:11px;font-weight:700;white-space:nowrap;box-shadow:0 4px 12px rgba(0,0,0,0.45);cursor:${isEditMode ? "grab" : "pointer"};"><span style="color:${
                isSelected || isEditMode ? "#ffffff" : "#e8b47c"
              };">${badgeNum}</span><span>${(item.title || "Stop").slice(0, 22)}</span>${isEditMode ? " ✥" : ""}</div>`,
              iconSize: [140, 26],
              iconAnchor: [70, 13],
            }),
            zIndexOffset: isSelected ? 1200 : 900,
          });

          if (isEditMode) {
            marker.on("dragend", (e: { target: { getLatLng: () => { lat: number; lng: number } } }) => {
              const pos = e.target.getLatLng();
              if (onMoveStop) {
                void onMoveStop(item.id, pos.lat, pos.lng);
              }
            });
          }

          marker.on("click", () => {
            if (onSelectStop) onSelectStop(item.id);
          });
          marker
            .bindPopup(
              `<strong>${badgeNum} · ${item.title}</strong><br/><span>${
                item.description ? item.description.slice(0, 140) : ""
              }</span>${isEditMode ? "<br/><em style='color:#c08a2d;'>Drag pin to move anywhere</em>" : ""}`,
            )
            .addTo(overlay);

          // Add interactive ghost '+' midpoints between consecutive stops in Edit Mode
          if (isEditMode && idx < locatedStops.length - 1) {
            const nextStop = locatedStops[idx + 1];
            const midLat = (lat + nextStop.location!.lat) / 2;
            const midLng = (lng + nextStop.location!.lng) / 2;
            const midMarker = L.marker([midLat, midLng], {
              icon: L.divIcon({
                className: "leaflet-midpoint-add-pin",
                html: '<div style="display:flex;align-items:center;justify-content:center;width:20px;height:20px;border-radius:50%;background:#ff385c;color:#ffffff;font-weight:700;font-size:13px;box-shadow:0 2px 8px rgba(0,0,0,0.35);cursor:pointer;border:2px solid #ffffff;" title="Click to insert a new stop here">+</div>',
                iconSize: [20, 20],
                iconAnchor: [10, 10],
              }),
              zIndexOffset: 1500,
            });
            midMarker.on("click", () => {
              if (onAddStop) {
                void onAddStop(midLat, midLng);
              }
            });
            midMarker.addTo(overlay);
          }
        });

        const surface = { rendererSupportsGroundClamp: false, waterLevelM: null, photorealProvider: false };
        for (const entity of entities) {
          allBoundsLatLngs.push([entity.position.latitude, entity.position.longitude]);
          const options = leafletEntityOptions(entityDrawOptions(entity, surface));
          L.marker([entity.position.latitude, entity.position.longitude], {
            icon: L.divIcon({
              className: options.className,
              html: options.iconHtml,
              iconSize: options.iconSize,
              iconAnchor: options.iconAnchor,
            }),
            zIndexOffset: 1000,
          })
            .bindPopup(options.popupText)
            .addTo(overlay);
        }

        if (!hasFitBoundsRef.current && allBoundsLatLngs.length >= 2) {
          hasFitBoundsRef.current = true;
          map.fitBounds(L.latLngBounds(allBoundsLatLngs), { padding: [36, 36], maxZoom: 13 });
        }
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [entities, trailSegments, storyItems, selectedStop, onSelectStop, isEditMode]);

  return (
    <div style={{ position: "relative", width: "100%", height: "100%" }}>
      <div className="map-renderer-canvas" ref={host} aria-label="2D map" style={{ width: "100%", height: "100%" }} />
      <div
        style={{
          position: "absolute",
          top: 12,
          right: 12,
          zIndex: 500,
          display: "flex",
          gap: 6,
          background: "rgba(18, 15, 12, 0.88)",
          padding: "5px 8px",
          borderRadius: 999,
          border: "1px solid rgba(216, 149, 78, 0.42)",
          backdropFilter: "blur(12px)",
        }}
      >
        {(Object.keys(ZERO_KEY_BASE_LAYERS) as BaseStyleId[]).map((id) => (
          <button
            key={id}
            type="button"
            onClick={() => setBaseStyle(id)}
            style={{
              minHeight: 26,
              padding: "3px 10px",
              borderRadius: 999,
              border: baseStyle === id ? "1px solid #e8b47c" : "1px solid transparent",
              background: baseStyle === id ? "#c08a2d" : "transparent",
              color: "#f7f4ed",
              fontSize: 11,
              fontWeight: 600,
              cursor: "pointer",
            }}
          >
            {ZERO_KEY_BASE_LAYERS[id].label}
          </button>
        ))}
      </div>
    </div>
  );
}
