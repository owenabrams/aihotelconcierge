import React, { Component, type ErrorInfo, lazy, Suspense, useCallback, useEffect, useMemo, useState } from "react";
import type { ReactElement } from "react";

import type { JourneyStoryItem } from "../types";
import type { MapEntity } from "./entities/entityModel";
import type { TrailSegment } from "./trails/trailModel";
import { applyCameraIntent } from "./camera/cameraController";
import { DEFAULT_MAP_LAYERS, type MapCameraMode, type MapLayerId, type MapPresetId, type MapSourceId } from "./mapTypes";
import { MOMENT_KIND_META, MOMENT_KIND_ORDER, type MomentKind } from "../lib/momentCatalog";
import { PROVIDER_CATALOG } from "./providers/catalog";
import type { ImmersiveMapConfig } from "./providers/config";
import { effectiveProvider } from "./providers/fallback";
import type { RendererProps } from "./renderers/rendererTypes";
import { MapEditToolbar } from "./hud/MapEditToolbar";
import { ContactsDrawer } from "./hud/ContactsDrawer";
import { StreetLevelPanel } from "./streetLevel/StreetLevelPanel";
import { getShowcaseClientLink, mutateRouteWaypoints } from "../api";
import { generateCurvedTrail } from "./trails/trailGeometry";

const CesiumRenderer = lazy(() => import("./renderers/CesiumRenderer"));
const MapboxRenderer = lazy(() => import("./renderers/MapboxRenderer"));
const LeafletRenderer = lazy(() => import("./renderers/LeafletRenderer"));

class MapErrorBoundary extends Component<
  { children: React.ReactNode; onFallback: () => void },
  { hasError: boolean; error: Error | null }
> {
  constructor(props: { children: React.ReactNode; onFallback: () => void }) {
    super(props);
    this.state = { hasError: false, error: null };
  }

  static getDerivedStateFromError(error: Error) {
    return { hasError: true, error };
  }

  componentDidCatch(error: Error, errorInfo: ErrorInfo) {
    console.warn("Map experience caught render error:", error, errorInfo);
  }

  render() {
    if (this.state.hasError) {
      const isChunkError =
        this.state.error?.message?.includes("dynamically imported module") ||
        this.state.error?.message?.includes("Failed to fetch") ||
        this.state.error?.message?.includes("Loading chunk");
      return (
        <div className="map-experience-fallback" role="alert" style={{ textAlign: "center", padding: "2.5rem 1.5rem" }}>
          <strong style={{ fontSize: "1.1rem" }}>
            {isChunkError ? "App Update Available" : "Map Imagery Notice"}
          </strong>
          <p style={{ margin: "0.75rem auto 1.25rem", maxWidth: "420px", color: "#57534e", fontSize: "0.9rem" }}>
            {isChunkError
              ? "A fresh version was deployed. Reloading synchronizes the 3D globe with the latest updates."
              : (this.state.error?.message || "Immersive 3D layer encountered a display interruption.")}
          </p>
          <div style={{ display: "flex", gap: "0.75rem", justifyContent: "center" }}>
            <button
              type="button"
              onClick={() => window.location.reload()}
              style={{
                padding: "0.6rem 1.2rem",
                background: "var(--brand-gold, #C08A2D)",
                color: "#fff",
                border: "none",
                borderRadius: "20px",
                cursor: "pointer",
                fontWeight: 600,
              }}
            >
              Reload Page
            </button>
            <button
              type="button"
              onClick={() => {
                this.setState({ hasError: false, error: null });
                this.props.onFallback();
              }}
              style={{
                padding: "0.6rem 1.2rem",
                background: "rgba(255,255,255,0.8)",
                border: "1px solid #d6d3d1",
                borderRadius: "20px",
                cursor: "pointer",
                fontWeight: 600,
              }}
            >
              Continue in 2D Map
            </button>
          </div>
        </div>
      );
    }
    return this.props.children;
  }
}

type Props = {
  caseId?: string;
  config: ImmersiveMapConfig;
  selectedStop: JourneyStoryItem | null;
  onClose: () => void;
  /** Authorized live/replay entities for the entity layer. */
  entities?: MapEntity[];
  /** Provenance-true recorded/estimated/planned trail segments. */
  trailSegments?: TrailSegment[];
  /** Authored replay shots for Nepal-style timeline playback. */
  replayShots?: import("../types").AuthoredReplayShot[];
  /** Full list of journey story items (days, lodges, sightings). */
  storyItems?: import("../types").JourneyStoryItem[];
  /** Calibrated server-side DEM terrain profile for mountain/river/plains flight tuning. */
  terrainProfile?: import("../types").TerrainProfile | null;
  /** Callback when user selects a stop. */
  onSelectStop?: (stopId: string) => void;
  /** Open 'We Met Here' encounter modal from 3D contacts roster. */
  onLogEncounter?: (entity: MapEntity) => void;
  /** Invoke Gemini + terrain physics Flight Director calibration live. */
  onCalibrateFlight?: () => Promise<import("../types").JourneyFlightDirectorPlan | null>;
};

function target(stop: JourneyStoryItem | null): { longitude: number; latitude: number } | null {
  return stop?.location ? { longitude: stop.location.lng, latitude: stop.location.lat } : null;
}

/** One-canvas renderer host. Provider selection is server-configured and every switch unmounts the old renderer. */
export function MapExperience({ caseId, config, selectedStop, onClose, entities = [], trailSegments = [], replayShots = [], storyItems = [], terrainProfile = null, onSelectStop, onLogEncounter, onCalibrateFlight }: Props): ReactElement {
  const [requestedSource, setRequestedSource] = useState<MapSourceId | null>(null);
  const [preset, setPreset] = useState<MapPresetId>("natural");
  const [layers, setLayers] = useState<Record<MapLayerId, boolean>>(() => ({
    ...DEFAULT_MAP_LAYERS,
    "planned-route": true,
  }));
  const [momentKindFilter, setMomentKindFilter] = useState<MomentKind | "all">("all");
  const [camera, setCamera] = useState<RendererProps["camera"]>(null);
  const [failure, setFailure] = useState<string | null>(null);
  const [isFullscreen, setIsFullscreen] = useState(false);
  const [isZenMode, setIsZenMode] = useState(false);
  const [isMobileControlsOpen, setIsMobileControlsOpen] = useState(false);
  const [isFallbackStreetOpen, setIsFallbackStreetOpen] = useState(false);
  const [calibratingFlight, setCalibratingFlight] = useState(false);
  const [calibrationBanner, setCalibrationBanner] = useState<string | null>(null);
  const [mapChromeStyle, setMapChromeStyle] = useState<"classic" | "hallstatt">(() => {
    try {
      return window.localStorage.getItem("safari_map_chrome_style") === "hallstatt"
        ? "hallstatt"
        : "classic";
    } catch {
      return "classic";
    }
  });

  const toggleMapChrome = useCallback(() => {
    setMapChromeStyle((prev) => {
      const next = prev === "classic" ? "hallstatt" : "classic";
      try {
        window.localStorage.setItem("safari_map_chrome_style", next);
        window.dispatchEvent(new CustomEvent("safari-map-chrome-change", { detail: next }));
      } catch {
        // ignore storage errors
      }
      return next;
    });
  }, []);

  useEffect(() => {
    const syncChrome = (event: Event) => {
      const detail = (event as CustomEvent<"classic" | "hallstatt">).detail;
      if (detail === "classic" || detail === "hallstatt") {
        setMapChromeStyle(detail);
        return;
      }
      try {
        const stored = window.localStorage.getItem("safari_map_chrome_style");
        if (stored === "classic" || stored === "hallstatt") setMapChromeStyle(stored);
      } catch {
        // ignore
      }
    };
    window.addEventListener("safari-map-chrome-change", syncChrome);
    window.addEventListener("storage", syncChrome);
    return () => {
      window.removeEventListener("safari-map-chrome-change", syncChrome);
      window.removeEventListener("storage", syncChrome);
    };
  }, []);

  // In-map live trail & beat editing state (Airbnb DLS)
  const [isEditMode, setIsEditMode] = useState(false);
  const [isSaving, setIsSaving] = useState(false);
  const [localStoryItems, setLocalStoryItems] = useState<JourneyStoryItem[]>(storyItems);
  const [customTrailCoords, setCustomTrailCoords] = useState<Array<[number, number]> | null>(null);
  const [historyStack, setHistoryStack] = useState<JourneyStoryItem[][]>([]);
  const [redoStack, setRedoStack] = useState<JourneyStoryItem[][]>([]);

  useEffect(() => {
    setLocalStoryItems(storyItems);
  }, [storyItems]);

  const handleUpdateTrail = useCallback(
    async (coords: Array<[number, number]>) => {
      setCustomTrailCoords(coords);
      if (caseId && coords.length >= 2) {
        setIsSaving(true);
        try {
          const proposalToken = new URLSearchParams(window.location.search).get("t");
          await mutateRouteWaypoints(
            caseId,
            { action: "update_trail_geometry", trail_coordinates: coords },
            proposalToken
          );
        } catch (err) {
          console.warn("Failed to persist custom trail rope:", err);
        } finally {
          setIsSaving(false);
        }
      }
    },
    [caseId]
  );

  const handleResetSnap = useCallback(async () => {
    setCustomTrailCoords(null);
    const located = localStoryItems.filter((s) => s.location != null);
    if (located.length >= 2) {
      const raw = located.map((s) => [s.location!.lat, s.location!.lng] as [number, number]);
      if (caseId && raw.length >= 2) {
        setIsSaving(true);
        try {
          const proposalToken = new URLSearchParams(window.location.search).get("t");
          await mutateRouteWaypoints(
            caseId,
            { action: "update_trail_geometry", trail_coordinates: raw },
            proposalToken
          );
        } catch (err) {
          console.warn("Failed to reset trail bends:", err);
        } finally {
          setIsSaving(false);
        }
      }
    }
  }, [caseId, localStoryItems]);

  const handleMoveStop = useCallback(
    async (stopId: string, lat: number, lng: number) => {
      setHistoryStack((prev) => [...prev.slice(-20), localStoryItems]);
      setRedoStack([]);
      setCustomTrailCoords(null);
      setLocalStoryItems((prev) =>
        prev.map((item) =>
          item.id === stopId
            ? {
                ...item,
                location: item.location
                  ? { ...item.location, lat, lng }
                  : { lat, lng, precision: "exact", source: "client_gps" },
              }
            : item
        )
      );

      if (caseId) {
        setIsSaving(true);
        try {
          const proposalToken = new URLSearchParams(window.location.search).get("t");
          await mutateRouteWaypoints(
            caseId,
            { action: "update_stop", stop_id: stopId, lat, lng },
            proposalToken
          );
        } catch (err) {
          console.warn("Failed to persist stop move:", err);
        } finally {
          setIsSaving(false);
        }
      }
    },
    [caseId, localStoryItems]
  );

  const handleAddStop = useCallback(
    async (lat: number, lng: number) => {
      setHistoryStack((prev) => [...prev.slice(-20), localStoryItems]);
      setRedoStack([]);
      setCustomTrailCoords(null);
      const newId = `sighting:stop_${Date.now()}`;
      const newDay = localStoryItems.length + 1;
      const newStop: JourneyStoryItem = {
        id: newId,
        kind: "sighting",
        occurred_at: new Date().toISOString(),
        day_number: newDay,
        title: `Stop ${newDay} · New Expedition Waypoint`,
        description: "Custom waypoint added live on expedition map.",
        location_label: "Custom Trail Waypoint",
        location: { lat, lng, precision: "exact", source: "client_gps" },
        media: [],
      };
      setLocalStoryItems((prev) => [...prev, newStop]);

      if (caseId) {
        setIsSaving(true);
        try {
          const proposalToken = new URLSearchParams(window.location.search).get("t");
          await mutateRouteWaypoints(
            caseId,
            {
              action: "add_stop",
              lat,
              lng,
              title: newStop.title,
              note: newStop.description || "",
              day: newDay,
            },
            proposalToken
          );
        } catch (err) {
          console.warn("Failed to persist new stop:", err);
        } finally {
          setIsSaving(false);
        }
      }
    },
    [caseId, localStoryItems]
  );

  const handleSaveBeat = useCallback(
    async (payload: {
      id: string;
      title: string;
      note: string;
      day: number;
      photo_url?: string | null;
      video_url?: string | null;
      clip_in_sec?: number | null;
      clip_out_sec?: number | null;
    }) => {
      setHistoryStack((prev) => [...prev.slice(-20), localStoryItems]);
      setRedoStack([]);
      setLocalStoryItems((prev) =>
        prev.map((item) => {
          if (item.id === payload.id) {
            const nextMedia = [...item.media];
            if (payload.photo_url) {
              nextMedia[0] = {
                id: `photo_${Date.now()}`,
                kind: "image",
                url: payload.photo_url,
              };
            }
            return {
              ...item,
              title: payload.title,
              description: payload.note,
              day_number: payload.day,
              media: nextMedia,
            };
          }
          return item;
        })
      );

      if (caseId) {
        setIsSaving(true);
        try {
          const proposalToken = new URLSearchParams(window.location.search).get("t");
          await mutateRouteWaypoints(
            caseId,
            {
              action: "update_stop",
              stop_id: payload.id,
              title: payload.title,
              note: payload.note,
              day: payload.day,
              photo_url: payload.photo_url,
              video_url: payload.video_url,
              clip_in_sec: payload.clip_in_sec,
              clip_out_sec: payload.clip_out_sec,
            },
            proposalToken
          );
        } catch (err) {
          console.warn("Failed to persist beat update:", err);
        } finally {
          setIsSaving(false);
        }
      }
    },
    [caseId, localStoryItems]
  );

  const handleUndo = useCallback(() => {
    if (historyStack.length === 0) return;
    const previous = historyStack[historyStack.length - 1];
    setRedoStack((prev) => [...prev, localStoryItems]);
    setHistoryStack((prev) => prev.slice(0, prev.length - 1));
    setLocalStoryItems(previous);
  }, [historyStack, localStoryItems]);

  const handleRedo = useCallback(() => {
    if (redoStack.length === 0) return;
    const next = redoStack[redoStack.length - 1];
    setHistoryStack((prev) => [...prev, localStoryItems]);
    setRedoStack((prev) => prev.slice(0, prev.length - 1));
    setLocalStoryItems(next);
  }, [redoStack, localStoryItems]);

  const provider = useMemo(() => effectiveProvider(config, requestedSource), [config, requestedSource]);
  const definition = provider ? PROVIDER_CATALOG[provider.sourceId] : null;
  const chooseSource = (sourceId: MapSourceId) => { setFailure(null); setRequestedSource(sourceId); };
  const cameraIntent = (mode: MapCameraMode) => setCamera((current) => applyCameraIntent(current, mode, target(selectedStop)));
  const handleCameraChange = useCallback((next: NonNullable<RendererProps["camera"]>) => setCamera(next), []);
  const handleError = useCallback((message: string) => setFailure(message), []);

  useEffect(() => {
    if (isFullscreen) {
      const prevOverflow = document.body.style.overflow;
      document.body.style.overflow = "hidden";
      const handleKeyDown = (e: KeyboardEvent) => {
        if (e.key === "Escape") setIsFullscreen(false);
      };
      window.addEventListener("keydown", handleKeyDown);
      return () => {
        document.body.style.overflow = prevOverflow;
        window.removeEventListener("keydown", handleKeyDown);
      };
    }
  }, [isFullscreen]);

  // Dynamic trail segments: during live editing, recompute instantly from modified stops.
  // When raw segments are empty (e.g., PRE_DEPARTURE or before GPS breadcrumbs),
  // synthesize a smooth planned corridor from located itinerary/story stops so the 3D trail always renders.
  const dynamicTrailSegments = useMemo(() => {
    if (customTrailCoords && customTrailCoords.length >= 2) {
      return [
        {
          id: "edited_trail_custom_rope",
          kind: "recorded" as const,
          estimated: false,
          label: "Custom Bent Route",
          evidence: "gps" as const,
          startedAt: null,
          endedAt: null,
          points: customTrailCoords.map(([lat, lng]) => ({
            longitude: lng,
            latitude: lat,
            at: null,
            accuracyM: 3.0,
            consentOn: true,
          })),
        },
      ];
    }
    if (!isEditMode && trailSegments.length > 0) return trailSegments;
    const located = localStoryItems.filter((s) => s.location != null);
    if (located.length < 2) return trailSegments;
    const rawCoords = located.map((s) => [s.location!.lng, s.location!.lat] as [number, number]);
    const spline = generateCurvedTrail(rawCoords, 10);
    if (spline.length < 2) return trailSegments;
    const isSyntheticPlanned = !isEditMode && trailSegments.length === 0;
    return [
      {
        id: isSyntheticPlanned ? "planned_itinerary_corridor" : "edited_trail_active",
        kind: isSyntheticPlanned ? ("planned" as const) : ("recorded" as const),
        estimated: isSyntheticPlanned,
        label: isSyntheticPlanned ? "Planned Safari Route" : "Live Edited Route",
        evidence: isSyntheticPlanned ? ("itinerary" as const) : ("gps" as const),
        startedAt: null,
        endedAt: null,
        points: spline.map(([lng, lat]) => ({
          longitude: lng,
          latitude: lat,
          at: null,
          accuracyM: 3.5,
          consentOn: true,
        })),
      },
    ];
  }, [customTrailCoords, isEditMode, trailSegments, localStoryItems]);

  // Layer-gated, renderer-neutral data. Entities always fall back to 2D icons;
  // trails keep recorded/estimated/planned provenance.
  const visibleEntities = useMemo(() => (layers.entities ? entities : []), [layers.entities, entities]);
  const visibleTrailSegments = useMemo(
    () => dynamicTrailSegments.filter((segment) => layers[segment.kind === "planned" ? "planned-route" : segment.kind === "estimated" ? "estimated-route" : "recorded-route"]),
    [layers, dynamicTrailSegments],
  );
  const visibleStoryItems = useMemo(() => {
    return localStoryItems.filter((item) => {
      if (item.kind !== "sighting") return true;
      if (!layers.sightings) return false;
      if (momentKindFilter === "all") return true;
      return ((item.moment_kind as MomentKind | undefined) ?? "fauna") === momentKindFilter;
    });
  }, [localStoryItems, layers.sightings, momentKindFilter]);
  const rendererProps = provider ? {
    caseId,
    provider,
    camera,
    preset,
    entities: visibleEntities,
    trailSegments: visibleTrailSegments,
    replayShots,
    storyItems: visibleStoryItems,
    terrainProfile,
    selectedStop,
    onSelectStop,
    onSelectPreset: setPreset,
    onCameraChange: handleCameraChange,
    onError: handleError,
    isZenMode,
    onToggleZenMode: () => setIsZenMode((z) => !z),
    isEditMode,
    isSnappingEnabled: false,
    onMoveStop: handleMoveStop,
    onAddStop: handleAddStop,
    onSaveBeat: handleSaveBeat,
    onUpdateTrail: handleUpdateTrail,
    onResetSnap: handleResetSnap,
    onLogEncounter,
  } : null;

  const renderer = !definition || !rendererProps ? null
    : definition.renderer === "cesium" ? <CesiumRenderer {...rendererProps} />
      : definition.renderer === "mapbox" ? <MapboxRenderer {...rendererProps} />
        : definition.renderer === "leaflet" ? <LeafletRenderer {...rendererProps} /> : null;

  return (
    <section
      className={`map-experience map-chrome-${mapChromeStyle}${isFullscreen ? " is-fullscreen" : ""}${isZenMode ? " is-zen" : ""}`}
      aria-label="Immersive journey map"
      data-component-id="immersive-map"
    >
      <header className="map-experience-header">
        <div style={{ display: "flex", alignItems: "center", gap: "14px", flexWrap: "wrap" }}>
          <div>
            <p className="journey-eyebrow">Interactive 3D Explorer</p>
            <h2 style={{ margin: 0, fontSize: "19px" }}>Journey map</h2>
          </div>
          <div className="map-journey-switcher">
            <select
              aria-label="Switch signature safari journey"
              style={{
                padding: "5px 12px",
                borderRadius: "999px",
                border: "1px solid var(--line, rgba(0,0,0,0.15))",
                background: "#fff",
                color: "var(--ink, #1c1917)",
                fontSize: "11.5px",
                fontWeight: "600",
                cursor: "pointer",
                boxShadow: "0 2px 6px rgba(0,0,0,0.04)",
              }}
              value={(() => {
                if (typeof window === "undefined") return "a69ca2b5583943ad8591446b23c439bf";
                return new URLSearchParams(window.location.search).get("case_id") || "a69ca2b5583943ad8591446b23c439bf";
              })()}
              onChange={(e) => {
                const targetCase = e.target.value;
                void getShowcaseClientLink(targetCase)
                  .then((res) => {
                    window.location.search = `?case_id=${encodeURIComponent(res.case_id)}&t=${encodeURIComponent(res.token)}`;
                  })
                  .catch(() => {
                    window.location.search = `?case_id=${encodeURIComponent(targetCase)}`;
                  });
              }}
            >
              <option value="a69ca2b5583943ad8591446b23c439bf">Uganda Gorilla &amp; Savannah (7 Days)</option>
              <option value="case_tz_migration_2026">Tanzania Great Migration (9 Days)</option>
              <option value="case_jinja_nile_rafting_extreme">Nile River Explorers: Grade 5 Rafting &amp; Falls</option>
              <option value="case_rwenzori_margherita_summit">Rwenzori Mountains: Alistair &amp; Elena Summit (8 Days)</option>
              <option value="case_rwenzori_clara_botanical">Rwenzori Mountains: Clara&apos;s Botanical Trek (8 Days)</option>
              <option value="case_studio_ea6f090d">Mount Elgon Caldera &amp; Sipi Falls Trek (5 Days)</option>
            </select>
          </div>
        </div>
        <div className="map-experience-header-actions">
          {onCalibrateFlight && (
            <button
              type="button"
              className="map-header-btn"
              data-component-id="btn-ai-calibrate-flight"
              disabled={calibratingFlight}
              title={
                terrainProfile?.flight_director?.director_summary ||
                "Calibrate 3D trail hover elevation and pacing via Gemini AI + DEM physics"
              }
              onClick={() => {
                if (calibratingFlight) return;
                setCalibratingFlight(true);
                setCalibrationBanner(null);
                void onCalibrateFlight()
                  .then((plan) => {
                    const label =
                      plan?.source === "gemini_director"
                        ? "Flight calibrated via Gemini AI"
                        : "Flight calibrated via Terrain Physics";
                    setCalibrationBanner(label);
                    window.setTimeout(() => setCalibrationBanner(null), 4500);
                  })
                  .catch(() => {
                    setCalibrationBanner("Calibration unavailable right now");
                    window.setTimeout(() => setCalibrationBanner(null), 4500);
                  })
                  .finally(() => setCalibratingFlight(false));
              }}
            >
              {calibratingFlight
                ? "Calibrating..."
                : calibrationBanner ?? (terrainProfile?.flight_director?.source === "gemini_director" ? "AI Flight Ready" : "AI Calibrate Flight")}
            </button>
          )}
          <button
            type="button"
            className={`map-header-btn ${isEditMode ? "active is-editing" : ""}`}
            onClick={() => setIsEditMode(!isEditMode)}
            title={isEditMode ? "Exit live edit mode" : "Edit trails and story beats live on map"}
            aria-label={isEditMode ? "Exit Edit Mode" : "Edit Trail & Beats"}
            style={isEditMode ? { background: "#ff385c", borderColor: "#ff385c", color: "#fff" } : undefined}
          >
            <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" style={{ verticalAlign: "-2px", marginRight: "5px" }}>
              <path d="M12 20h9" />
              <path d="M16.5 3.5a2.121 2.121 0 0 1 3 3L7 19l-4 1 1-4L16.5 3.5z" />
            </svg>
            {isEditMode ? "Exit Edit" : "Edit Trail & Beats"}
          </button>
          <button
            type="button"
            className={`map-header-btn ${mapChromeStyle === "hallstatt" ? "active" : ""}`}
            onClick={toggleMapChrome}
            data-component-id="btn-toggle-map-chrome-3d"
            title="Switch between Classic and Hallstatt minimalist map chrome"
          >
            {mapChromeStyle === "hallstatt" ? "Style: Hallstatt" : "Style: Classic"}
          </button>
          <button
            type="button"
            className={`map-header-btn ${isZenMode ? "active" : ""}`}
            onClick={() => setIsZenMode((z) => !z)}
            title={isZenMode ? "Show HUD overlays" : "Serene Mode (Hide HUD overlays)"}
            aria-label={isZenMode ? "Exit Serene Mode" : "Serene Mode"}
          >
            <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" style={{ verticalAlign: "-2px", marginRight: "5px" }}>
              <path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z" />
              <circle cx="12" cy="12" r="3" />
            </svg>
            {isZenMode ? "Exit Serene" : "Serene"}
          </button>
          <button
            type="button"
            className={`map-header-btn map-header-btn--controls ${isMobileControlsOpen ? "active" : ""}`}
            onClick={() => setIsMobileControlsOpen((o) => !o)}
            aria-expanded={isMobileControlsOpen}
            title="Open map controls, sources and layers"
            aria-label="Map Controls"
          >
            <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" style={{ verticalAlign: "-2px", marginRight: "5px" }}>
              <polygon points="12 2 2 7 12 12 22 7 12 2" />
              <polyline points="2 17 12 22 22 17" />
              <polyline points="2 12 12 17 22 12" />
            </svg>
            Layers
          </button>
          <button
            type="button"
            className={`map-header-btn ${isFullscreen ? "active" : ""}`}
            onClick={() => setIsFullscreen((f) => !f)}
            title={isFullscreen ? "Exit Fullscreen" : "Fullscreen Map"}
            aria-label={isFullscreen ? "Exit Fullscreen" : "Fullscreen"}
          >
            <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" style={{ verticalAlign: "-2px", marginRight: "5px" }}>
              {isFullscreen ? (
                <>
                  <path d="M8 3v3a2 2 0 0 1-2 2H3m18 0h-3a2 2 0 0 1-2-2V3m0 18v-3a2 2 0 0 1 2-2h3M3 16h3a2 2 0 0 1 2 2v3" />
                </>
              ) : (
                <>
                  <path d="M15 3h6v6M9 21H3v-6M21 3l-7 7M3 21l7-7" />
                </>
              )}
            </svg>
            {isFullscreen ? "Exit Fullscreen" : "Fullscreen"}
          </button>
          <button type="button" className="map-header-btn map-header-btn--return" onClick={onClose}>
            ← Trail
          </button>
        </div>
      </header>
      {!isFullscreen && (
        <p className="map-experience-disclosure">This view may use extra data and graphics. It never starts location sharing or live-person subscriptions.</p>
      )}

      {isMobileControlsOpen && (
        <div
          className="map-controls-backdrop"
          onClick={() => setIsMobileControlsOpen(false)}
          aria-hidden="true"
        />
      )}

      {/* Airbnb-Luxury floating popover card for Map Sources, Atmosphere, Layers & Camera */}
      <div
        className={`map-experience-controls${isMobileControlsOpen ? " is-mobile-open" : ""}`}
        aria-label="Map sources and visual controls"
      >
        <div className="map-mobile-controls-head">
          <div>
            <span className="eyebrow">MAP STUDIO</span>
            <span className="title">Layers &amp; Atmosphere</span>
          </div>
          <button type="button" className="close-btn" onClick={() => setIsMobileControlsOpen(false)}>Done ✕</button>
        </div>
        <div className="map-controls-select-grid">
          <label className="map-controls-field">
            <span className="field-label">Imagery Source</span>
            <select value={provider?.sourceId ?? ""} onChange={(event) => chooseSource(event.target.value as MapSourceId)}>
              {config.sources.map((source) => (
                <option key={source.sourceId} value={source.sourceId} disabled={!source.enabled || source.health !== "ready"}>
                  {PROVIDER_CATALOG[source.sourceId].label}{source.health === "ready" ? "" : ` — ${source.reason ?? source.health}`}
                </option>
              ))}
            </select>
          </label>
          <label className="map-controls-field">
            <span className="field-label">Visual Atmosphere</span>
            <select value={preset} onChange={(event) => setPreset(event.target.value as MapPresetId)}>
              <option value="natural">Natural Daylight</option>
              <option value="calm">Soft Savannah</option>
              <option value="contrast">Golden Hour</option>
              <option value="noir">Classic Monochrome</option>
              <option value="nvg">Night Starlight</option>
              <option value="flir">Heat Horizon</option>
              <option value="crt">Archival Film</option>
              <option value="snow">Misty Highland</option>
            </select>
          </label>
        </div>
        <fieldset className="map-layer-controls">
          <legend>Visible Map Overlays</legend>
          <div className="map-layer-pills">
            {(Object.keys(layers) as MapLayerId[]).map((layer) => (
              <label key={layer} className={`map-layer-pill${layers[layer] ? " is-on" : ""}`}>
                <input
                  type="checkbox"
                  checked={layers[layer]}
                  onChange={() => setLayers((current) => ({ ...current, [layer]: !current[layer] }))}
                />
                <span className="pill-dot" />
                <span className="pill-text">{layer.replace("-", " ")}</span>
              </label>
            ))}
          </div>
          <div className="map-layer-pills" style={{ marginTop: "8px" }} role="radiogroup" aria-label="Filter 3D moments by category">
            <button
              type="button"
              className={`map-layer-pill${momentKindFilter === "all" ? " is-on" : ""}`}
              onClick={() => setMomentKindFilter("all")}
            >
              All Moments
            </button>
            {MOMENT_KIND_ORDER.map((kind) => {
              const meta = MOMENT_KIND_META[kind];
              const active = momentKindFilter === kind;
              return (
                <button
                  key={kind}
                  type="button"
                  className={`map-layer-pill${active ? " is-on" : ""}`}
                  style={active ? { borderColor: meta.color, color: meta.color } : undefined}
                  onClick={() => setMomentKindFilter(kind)}
                >
                  {meta.shortLabel}
                </button>
              );
            })}
          </div>
        </fieldset>
        <div className="map-camera-controls-section">
          <span className="section-label">Camera Perspective</span>
          <div className="map-camera-controls" aria-label="Camera controls">
            <button type="button" onClick={() => cameraIntent("follow")} disabled={!selectedStop?.location}>Follow memory</button>
            <button type="button" onClick={() => cameraIntent("top-down")}>Top-down</button>
            <button type="button" onClick={() => cameraIntent("tilt")} disabled={definition?.renderer !== "cesium"}>3D Tilt</button>
            <button type="button" onClick={() => cameraIntent("north")}>North Up</button>
            <button type="button" onClick={() => cameraIntent("reset")}>Reset View</button>
            <button type="button" onClick={() => cameraIntent("global")}>Global</button>
          </div>
        </div>
      </div>

      <div className={`map-experience-stage map-experience-stage--${preset}`}>
        {isEditMode && (
          <MapEditToolbar
            isEditMode={isEditMode}
            onToggleEditMode={() => setIsEditMode(false)}
            canUndo={historyStack.length > 0}
            canRedo={redoStack.length > 0}
            onUndo={handleUndo}
            onRedo={handleRedo}
            isSaving={isSaving}
            activeStopsCount={localStoryItems.length}
            onResetSnap={handleResetSnap}
          />
        )}
        {isZenMode && (
          <button
            type="button"
            className="map-zen-floating-pill"
            onClick={() => setIsZenMode(false)}
            aria-label="Exit Zen mode"
          >
            Exit Zen Mode
          </button>
        )}
        {failure ? (
          <div className="map-experience-fallback" role="status">
            <strong>Returning to a permitted map option</strong>
            <p>{failure}</p>
            <button type="button" onClick={() => { setFailure(null); setRequestedSource(null); }}>Use available fallback</button>
          </div>
        ) : null}
        {!provider ? (
          <div className="map-experience-fallback" role="status">
            <strong>Immersive maps are not configured for this journey.</strong>
            <p>Your complete 2D chronology remains available.</p>
          </div>
        ) : null}
        {renderer && !failure ? (
          <MapErrorBoundary onFallback={() => chooseSource("osm-standard")}>
            <Suspense fallback={<div className="map-experience-loading" role="status">Starting the selected map…</div>}>
              {renderer}
            </Suspense>
          </MapErrorBoundary>
        ) : null}
        {renderer && !failure && definition?.renderer !== "cesium" && !isZenMode ? (
          <>
            <ContactsDrawer
              entities={visibleEntities}
              centerPosition={
                camera
                  ? { latitude: camera.latitude, longitude: camera.longitude }
                  : selectedStop?.location
                    ? { latitude: selectedStop.location.lat, longitude: selectedStop.location.lng }
                    : null
              }
              activeCockpitEntityId={null}
              onSelectCockpit={(ent) =>
                setCamera({
                  longitude: ent.position.longitude,
                  latitude: ent.position.latitude,
                  height: 450,
                  heading: ent.headingDeg ?? 0,
                  pitch: -35,
                })
              }
              onFlyTo={(ent) =>
                setCamera({
                  longitude: ent.position.longitude,
                  latitude: ent.position.latitude,
                  height: 1500,
                  heading: ent.headingDeg ?? 0,
                  pitch: -55,
                })
              }
              onLogEncounter={onLogEncounter}
            />
            <button
              type="button"
              className="hud-action-pill map-fallback-street-btn"
              onClick={() => setIsFallbackStreetOpen((prev) => !prev)}
            >
              {isFallbackStreetOpen ? "Hide Scenic Trail" : "Scenic Trail & 3D Lodge"}
            </button>
            <StreetLevelPanel
              currentLat={camera?.latitude ?? selectedStop?.location?.lat ?? -1.033}
              currentLng={camera?.longitude ?? selectedStop?.location?.lng ?? 29.68}
              isOpen={isFallbackStreetOpen}
              initialTab="auto"
              onClose={() => setIsFallbackStreetOpen(false)}
              onJumpCockpitAtLocation={(lat, lng, heading) =>
                setCamera({ longitude: lng, latitude: lat, height: 450, heading, pitch: -25 })
              }
              caseId={caseId}
              activeBeatTitle={selectedStop?.title ?? null}
            />
          </>
        ) : null}
      </div>
      {!isFullscreen && (
        <footer className="map-attribution" aria-label="Map attribution">
          {definition?.attribution ?? "No map imagery is active."} {provider?.reason ? `· ${provider.reason}` : ""}
        </footer>
      )}
    </section>
  );
}
