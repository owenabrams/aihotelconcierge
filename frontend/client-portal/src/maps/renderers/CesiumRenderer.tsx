import { useEffect, useMemo, useRef, useState } from "react";
import type { ReactElement } from "react";
import type { RendererProps } from "./rendererTypes";
import { cesiumEntityOptions, cesiumTrailOptions, entityDrawOptions, trailLineDescriptor } from "./entityTrailAdapters";
import { generateCurvedTrail } from "../trails/trailGeometry";
import {
  createCraftMarkerSvg,
  createGliderChevronSvg,
  createTrailHeadPuckSvg,
  sliceTrailByDistance,
} from "../trails/progressiveTrail";
import { computeWorldStableScreenAngle, updateEntityWorldStableHeading } from "./courseProjection";
import { clampCoordinatesToGround } from "./groundClamping";
import { applyVisualPreset, clearActiveSensorStage } from "./postProcessShaders";
import { applyKeylessBaseImagery, applyTerrainWithFallback } from "../providers/keylessTerrain";
import { startCockpitRide, getTopographicBaseline } from "../camera/cockpitController";
import {
  buildArcLengthPath,
  computeAutoBeatPose,
  computeAdaptiveLookAheadM,
  computeBeatFlightDurationSec,
  computeCorridorAutoFraming,
  computeCruiseFlightEnvelope,
  computeCruiseSpeedMps,
  computeFirstPersonCockpitPose,
  computeMilestoneSpeedFactor,
  computeStoryCorridorCameraPose,
  computeThirdPersonChasePose,
  degToRad,
  easeAltitudeLift,
  easeInOutCubic,
  easeLookAngles,
  findNearestArcDistanceM,
  normalizeRadians,
  radToDeg,
  sampleArcLengthPath,
  sampleLookAheadBearingRad,
  shortestAngleDeltaRad,
  slewAngleRad,
  smoothExp,
  smootherstep,
  type ArcLengthPath,
  type CameraPoseRad,
  type LngLat,
} from "../camera/journeyCameraMath";
import { TacticalHud } from "../hud/TacticalHud";
import { DetectionOverlay } from "../hud/DetectionOverlay";
import { ContactsDrawer } from "../hud/ContactsDrawer";
import { ReplayTimelineBar } from "../replay/ReplayTimelineBar";
import { TrailCruiseHud } from "../replay/TrailCruiseHud";
import { SeasonalSplitSlider } from "../replay/SeasonalSplitSlider";
import { WitnessMediaCard } from "../replay/WitnessMediaCard";
import { StreetLevelPanel } from "../streetLevel/StreetLevelPanel";
import { OPENGEOWORLD_LODGE_SCENES } from "../streetLevel/openGeoWorldRegistry";
import {
  mountOpenGeoWorldTileset,
  type CesiumModuleLike,
  type MountedOpenGeoWorldTileset,
} from "../streetLevel/openGeoWorldTileset";
import { FieldMissionsModal } from "../missions/FieldMissionsModal";
import { SAFARI_FIELD_MISSIONS, type FieldMission } from "../missions/fieldMissionsCatalog";
import type { MapEntity } from "../entities/entityModel";
import type { JourneyStoryItem } from "../../types";
import { MOMENT_KIND_META, type MomentKind } from "../../lib/momentCatalog";
import { resolveClientPortalUrl } from "../../lib/assetUrl";
import "../hud/hud.css";
import "../replay/replay.css";
import "../streetLevel/streetLevel.css";
import "../missions/missions.css";
import "cesium/Build/Cesium/Widgets/widgets.css";

/** Loaded only after user opt-in and a server-authorized Cesium provider selection. */
export default function CesiumRenderer({
  caseId,
  provider,
  camera,
  preset,
  onCameraChange,
  onError,
  entities = [],
  trailSegments = [],
  replayShots = [],
  storyItems = [],
  terrainProfile = null,
  selectedStop = null,
  onSelectStop,
  onSelectPreset,
  isZenMode = false,
  isEditMode = false,
  isSnappingEnabled = true,
  onMoveStop,
  onAddStop,
  onSaveBeat,
  onUpdateTrail,
  onLogEncounter,
}: RendererProps): ReactElement {
  const host = useRef<HTMLDivElement>(null);
  const viewerRef = useRef<import("cesium").Viewer | undefined>(undefined);
  const cesiumRef = useRef<typeof import("cesium") | undefined>(undefined);
  const dataRef = useRef<{
    entities: NonNullable<RendererProps["entities"]>;
    trailSegments: NonNullable<RendererProps["trailSegments"]>;
    storyItems: NonNullable<RendererProps["storyItems"]>;
    terrainProfile: NonNullable<RendererProps["terrainProfile"]> | null;
  }>({ entities, trailSegments, storyItems, terrainProfile });
  dataRef.current = { entities, trailSegments, storyItems, terrainProfile };

  const isEditModeRef = useRef(isEditMode);
  isEditModeRef.current = isEditMode;
  const isSnappingEnabledRef = useRef(isSnappingEnabled);
  isSnappingEnabledRef.current = isSnappingEnabled;
  const onMoveStopRef = useRef(onMoveStop);
  onMoveStopRef.current = onMoveStop;
  const onAddStopRef = useRef(onAddStop);
  onAddStopRef.current = onAddStop;
  const onUpdateTrailRef = useRef(onUpdateTrail);
  onUpdateTrailRef.current = onUpdateTrail;

  const trackedEntitiesRef = useRef<Array<import("cesium").Entity>>([]);
  const entityHeadingPairsRef = useRef<Array<{ cesiumEntity: import("cesium").Entity; headingDeg: number | null }>>([]);
  const allTrailVerticesRef = useRef<Array<[number, number]>>([]);
  const surgeEntityRef = useRef<import("cesium").Entity | undefined>(undefined);
  const surgeCoordRef = useRef<[number, number] | null>(null);
  const arcLengthPathRef = useRef<ArcLengthPath | null>(null);
  const trailRevealDistMRef = useRef<number>(0);
  const craftPositionRef = useRef<{
    lng: number;
    lat: number;
    altM: number;
    groundM: number;
    headingRad: number;
    visible: boolean;
  } | null>(null);

  const [activeCockpitEntityId, setActiveCockpitEntityId] = useState<string | null>(null);
  const cockpitUnbindRef = useRef<(() => void) | null>(null);

  // Nepal "God's Eye View" authored replay, camera-settled witness gating & split state
  const [currentShotIndex, setCurrentShotIndex] = useState(0);
  const [isPlayingReplay, setIsPlayingReplay] = useState(false);
  const [playbackSpeed, setPlaybackSpeed] = useState(1);
  const [isSplitViewActive, setIsSplitViewActive] = useState(false);
  const [activeWitnessStop, setActiveWitnessStop] = useState<JourneyStoryItem | null>(null);
  const [isCameraSettled, setIsCameraSettled] = useState(true);
  const [activeBeatTitle, setActiveBeatTitle] = useState<string | null>(null);
  const [isStreetLevelOpen, setIsStreetLevelOpen] = useState(false);
  const [streetPanelInitialTab, setStreetPanelInitialTab] = useState<"auto" | "photos" | "lodge3d">("auto");
  const [isMissionsOpen, setIsMissionsOpen] = useState(false);
  const [activeMission, setActiveMission] = useState<FieldMission | null>(null);
  const [isTrailCruising, setIsTrailCruising] = useState(false);
  const [isTrailCruisePaused, setIsTrailCruisePaused] = useState(false);
  const [cruiseProgressPercent, setCruiseProgressPercent] = useState(0);
  const [cruisePerspective, setCruisePerspective] = useState<"chase" | "cockpit">("chase");
  const [cruiseTelemetry, setCruiseTelemetry] = useState<{
    altAglM: number;
    headingDeg: number;
    speedKmh: number;
  } | null>(null);
  const [liveHudCamera, setLiveHudCamera] = useState<RendererProps["camera"]>(camera);

  const playbackSpeedRef = useRef(playbackSpeed);
  playbackSpeedRef.current = playbackSpeed;
  const isPlayingReplayRef = useRef(isPlayingReplay);
  isPlayingReplayRef.current = isPlayingReplay;
  const isTrailCruisingRef = useRef(isTrailCruising);
  isTrailCruisingRef.current = isTrailCruising;
  const isTrailCruisePausedRef = useRef(isTrailCruisePaused);
  isTrailCruisePausedRef.current = isTrailCruisePaused;
  const cruisePerspectiveRef = useRef<"chase" | "cockpit">(cruisePerspective);
  cruisePerspectiveRef.current = cruisePerspective;

  const trailCruiseProgressRef = useRef(0);
  const activeFlightControllerRef = useRef<((nowMs: number, dtSec: number) => void) | null>(null);
  const activeFlightOwnerRef = useRef<"story" | "cruise" | null>(null);
  const lastCameraHudSyncMsRef = useRef(0);
  const lastEmittedCameraRef = useRef<RendererProps["camera"]>(null);
  const lastSurgeVariantRef = useRef<"puck" | "chevron">("puck");
  const restartCruiseSignalRef = useRef(false);
  const lookTargetRef = useRef({ yawDeg: 0, pitchDeg: 0 });
  const lookViewRef = useRef({ yawDeg: 0, pitchDeg: 0 });

  const settleTimerRef = useRef<number | null>(null);

  const surface = {
    rendererSupportsGroundClamp: true,
    waterLevelM: null,
    photorealProvider:
      provider.sourceId === "google-photoreal-direct" ||
      provider.sourceId === "google-photoreal-ion",
  };

  function resolveDemProfileHeight(lng: number, lat: number): number | null {
    const samples = dataRef.current.terrainProfile?.sample_points;
    if (!samples || samples.length === 0) return null;
    let bestSq = Infinity;
    let bestElev: number | null = null;
    for (const pt of samples) {
      const dLat = pt.lat - lat;
      const dLng = pt.lng - lng;
      const dSq = dLat * dLat + dLng * dLng;
      if (dSq < bestSq) {
        bestSq = dSq;
        bestElev = pt.elev_m;
      }
    }
    // Use DEM sample height if within ~3.5 km of the point
    return bestSq <= 0.0012 ? bestElev : null;
  }

  function resolveGroundHeightFast(lng: number, lat: number): number {
    const baseline = getTopographicBaseline(lat, lng);
    const demSample = resolveDemProfileHeight(lng, lat);
    const floorM = demSample != null ? Math.max(baseline, demSample * 0.85) : baseline;
    const viewer = viewerRef.current;
    const Cesium = cesiumRef.current;
    if (!viewer || !Cesium || viewer.isDestroyed()) return demSample ?? baseline;
    const carto = Cesium.Cartographic.fromDegrees(lng, lat);
    const rawGround = viewer.scene.globe?.getHeight(carto);
    if (rawGround != null && Number.isFinite(rawGround) && rawGround >= floorM * 0.75) {
      return demSample != null ? Math.max(rawGround, demSample * 0.9) : rawGround;
    }
    return demSample ?? baseline;
  }

  function updateProgressiveTrail(
    revealDistM: number,
    craftAglM = 18,
    groundMOverride?: number,
    _forceRebuild = false,
  ) {
    const path = arcLengthPathRef.current;
    const viewer = viewerRef.current;
    if (!path || path.coords.length === 0) {
      craftPositionRef.current = null;
      return;
    }

    const clampedReveal = Math.max(0, Math.min(path.totalLengthM, revealDistM));
    trailRevealDistMRef.current = clampedReveal;
    const slice = sliceTrailByDistance(path, clampedReveal);

    const [headLng, headLat] = slice.headCoord;
    const groundM =
      groundMOverride != null && Number.isFinite(groundMOverride)
        ? groundMOverride
        : resolveGroundHeightFast(headLng, headLat);
    const hideCraftForCockpit =
      isTrailCruisingRef.current && cruisePerspectiveRef.current === "cockpit";

    craftPositionRef.current = {
      lng: headLng,
      lat: headLat,
      altM: groundM + Math.max(2, craftAglM),
      groundM,
      headingRad: slice.headHeadingRad,
      visible: Boolean(viewer && !viewer.isDestroyed() && !hideCraftForCockpit),
    };
    surgeCoordRef.current = slice.headCoord;
  }

  function drawOverlays() {
    const viewer = viewerRef.current;
    const Cesium = cesiumRef.current;
    if (!viewer || !Cesium || viewer.isDestroyed()) return;

    for (const tracked of trackedEntitiesRef.current) {
      viewer.entities.remove(tracked);
    }
    trackedEntitiesRef.current = [];
    entityHeadingPairsRef.current = [];
    surgeEntityRef.current = undefined;

    const {
      entities: currentEntities,
      trailSegments: currentSegments,
      storyItems: currentStoryItems,
    } = dataRef.current;

    // 1. Entities render as upright Google Maps / Apple Luxury teardrop medallion pins + pill labels
    for (const entity of currentEntities) {
      const draw = entityMarkerAndLabel(entity, surface);
      const position = clampCoordinatesToGround(
        viewer.scene,
        Cesium,
        entity.position.longitude,
        entity.position.latitude,
        draw.heightM ?? 14,
      );
      const added = viewer.entities.add({
        id: `entity-${entity.id}`,
        position,
        billboard: {
          image: draw.image,
          width: 30,
          height: 36,
          verticalOrigin: Cesium.VerticalOrigin.BOTTOM,
          disableDepthTestDistance: Number.POSITIVE_INFINITY,
          distanceDisplayCondition: new Cesium.DistanceDisplayCondition(0, 3000000),
        },
        label: {
          text: (entity.context.label || entity.id).slice(0, 22),
          font: '600 10px -apple-system, BlinkMacSystemFont, "SF Pro Text", sans-serif',
          fillColor: Cesium.Color.fromCssColorString("#f5d0a1"),
          outlineColor: Cesium.Color.fromCssColorString("#120f0c"),
          outlineWidth: 2,
          style: Cesium.LabelStyle.FILL_AND_OUTLINE,
          showBackground: true,
          backgroundColor: Cesium.Color.fromCssColorString("#120f0c").withAlpha(0.84),
          backgroundPadding: new Cesium.Cartesian2(6, 3),
          verticalOrigin: Cesium.VerticalOrigin.BOTTOM,
          pixelOffset: new Cesium.Cartesian2(0, -38),
          disableDepthTestDistance: Number.POSITIVE_INFINITY,
          distanceDisplayCondition: new Cesium.DistanceDisplayCondition(0, 1500000),
        },
      });
      trackedEntitiesRef.current.push(added);
    }

    // 2. Single terrain-hugging brown dotted trail (skip overlapping planned segments when recorded exists)
    const recordedSegment = currentSegments.find((s) => s.kind === "recorded" && s.points.length >= 2);
    let primaryNavTrail: [number, number][] = [];
    if (recordedSegment) {
      const descriptor = trailLineDescriptor(recordedSegment);
      primaryNavTrail = descriptor.coordinates as [number, number][];
    }

    const segmentsToDraw = recordedSegment
      ? [recordedSegment]
      : currentSegments.filter((s) => s.points.length >= 2);

    const fallbackPlannedCoords: [number, number][] = [];

    for (const segment of segmentsToDraw) {
      const descriptor = trailLineDescriptor(segment);
      if (descriptor.coordinates.length < 2) continue;
      const options = cesiumTrailOptions(descriptor);
      const curvedCoords =
        descriptor.coordinates.length >= 20
          ? (descriptor.coordinates as [number, number][])
          : generateCurvedTrail(descriptor.coordinates as [number, number][], 12);

      // If no recorded segment exists, collect planned segments in sequence
      if (!recordedSegment) {
        for (const pt of curvedCoords) {
          fallbackPlannedCoords.push(pt);
        }
      }

      const haloPositions = curvedCoords.map(([lng, lat]) => Cesium.Cartesian3.fromDegrees(lng, lat, 0));
      const corePositions = curvedCoords.map(([lng, lat]) => Cesium.Cartesian3.fromDegrees(lng, lat, 0));

      const haloColor = Cesium.Color.fromCssColorString("#120f0c").withAlpha(0.42);
      const coreColor = Cesium.Color.fromCssColorString("#e8b47c").withAlpha(0.72);

      // Layer A: Subtle obsidian casing underlay for planned itinerary route
      trackedEntitiesRef.current.push(
        viewer.entities.add({
          id: `trail-halo-${descriptor.id}`,
          polyline: {
            positions: haloPositions,
            width: Math.max(8, options.width * 2.1),
            clampToGround: true,
            arcType: Cesium.ArcType.GEODESIC,
            material: haloColor,
          },
        }),
      );

      // Layer B: Crisp dashed planned route guide underneath the active transit trail
      trackedEntitiesRef.current.push(
        viewer.entities.add({
          id: `trail-${descriptor.id}`,
          polyline: {
            positions: corePositions,
            width: Math.max(4.5, options.width + 0.5),
            clampToGround: true,
            arcType: Cesium.ArcType.GEODESIC,
            material: new Cesium.PolylineDashMaterialProperty({
              color: coreColor,
              gapColor: Cesium.Color.TRANSPARENT,
              dashPattern: options.dashPattern ?? 0x0f0f,
            }),
          },
        }),
      );

      // Render 3D rope bend knots in Edit Mode for segment descriptor
      if (isEditModeRef.current && descriptor.coordinates.length >= 4) {
        const step = Math.max(4, Math.floor(descriptor.coordinates.length / 16));
        for (let k = step; k < descriptor.coordinates.length - 2; k += step) {
          const [lng, lat] = descriptor.coordinates[k];
          trackedEntitiesRef.current.push(
            viewer.entities.add({
              id: `story-rope-knot-${k}`,
              position: clampCoordinatesToGround(viewer.scene, Cesium, lng, lat, 8),
              point: {
                pixelSize: 13,
                color: Cesium.Color.fromCssColorString("#ffd700"),
                outlineColor: Cesium.Color.fromCssColorString("#18140f"),
                outlineWidth: 2.5,
                disableDepthTestDistance: Number.POSITIVE_INFINITY,
              },
            }),
          );
        }
      }
    }

    // Fallback: if no trailSegments were passed yet, synthesize a smooth spline across located storyItems
    const locatedStory = currentStoryItems.filter((item) => item.location != null);
    let synthesizedCurved: [number, number][] = [];
    if (!recordedSegment && fallbackPlannedCoords.length === 0 && locatedStory.length >= 2) {
      const raw = locatedStory.map((s) => [s.location!.lng, s.location!.lat] as [number, number]);
      synthesizedCurved = generateCurvedTrail(raw, 12);
      const haloPositions = synthesizedCurved.map(([lng, lat]) => Cesium.Cartesian3.fromDegrees(lng, lat, 0));
      const corePositions = synthesizedCurved.map(([lng, lat]) => Cesium.Cartesian3.fromDegrees(lng, lat, 0));
      const haloColor = Cesium.Color.fromCssColorString("#120f0c").withAlpha(0.42);
      const coreColor = Cesium.Color.fromCssColorString("#e8b47c").withAlpha(0.72);

      trackedEntitiesRef.current.push(
        viewer.entities.add({
          id: "trail-halo-synthesized",
          polyline: {
            positions: haloPositions,
            width: 8,
            clampToGround: true,
            arcType: Cesium.ArcType.GEODESIC,
            material: haloColor,
          },
        }),
      );
      trackedEntitiesRef.current.push(
        viewer.entities.add({
          id: "trail-core-synthesized",
          polyline: {
            positions: corePositions,
            width: 4,
            clampToGround: true,
            arcType: Cesium.ArcType.GEODESIC,
            material: new Cesium.PolylineDashMaterialProperty({
              color: coreColor,
              gapColor: Cesium.Color.TRANSPARENT,
              dashPattern: 0x0f0f,
            }),
          },
        }),
      );

      // Render 3D rope bend knots in Edit Mode for synthesized trail
      if (isEditModeRef.current && synthesizedCurved.length >= 4) {
        const step = Math.max(6, Math.floor(synthesizedCurved.length / 16));
        for (let k = step; k < synthesizedCurved.length - 2; k += step) {
          const [lng, lat] = synthesizedCurved[k];
          trackedEntitiesRef.current.push(
            viewer.entities.add({
              id: `story-rope-knot-${k}`,
              position: clampCoordinatesToGround(viewer.scene, Cesium, lng, lat, 8),
              point: {
                pixelSize: 11,
                color: Cesium.Color.fromCssColorString("#ffd700"),
                outlineColor: Cesium.Color.fromCssColorString("#18140f"),
                outlineWidth: 2.5,
                disableDepthTestDistance: Number.POSITIVE_INFINITY,
              },
            }),
          );
        }
      }
    }

    // Set the single, clean, strictly monotonic forward path for camera flight and trail cruise
    if (primaryNavTrail.length > 0) {
      allTrailVerticesRef.current = primaryNavTrail;
    } else if (fallbackPlannedCoords.length > 0) {
      allTrailVerticesRef.current = fallbackPlannedCoords;
    } else {
      allTrailVerticesRef.current = synthesizedCurved;
    }

    // 3. Moving Directional Craft Marker along the terrain-hugging trail
    const activeRouteCoords = allTrailVerticesRef.current;
    const arcPath = buildArcLengthPath(activeRouteCoords);
    arcLengthPathRef.current = arcPath;

    const currentRevealM = Math.max(
      0,
      Math.min(arcPath.totalLengthM, trailRevealDistMRef.current),
    );
    const currentCraftAgl = craftPositionRef.current
      ? Math.max(2, craftPositionRef.current.altM - craftPositionRef.current.groundM)
      : 18;
    updateProgressiveTrail(currentRevealM, currentCraftAgl, undefined, true);

    if (activeRouteCoords.length >= 2) {
      const firstCoord = surgeCoordRef.current ?? activeRouteCoords[0];
      surgeCoordRef.current = firstCoord;
      lastSurgeVariantRef.current = "puck";
      const surgeEntity = viewer.entities.add({
        id: "trail-surge-head",
        position: new Cesium.CallbackProperty(() => {
          const cp = craftPositionRef.current;
          if (cp) {
            return Cesium.Cartesian3.fromDegrees(cp.lng, cp.lat, cp.groundM + 42);
          }
          const [lng, lat] = surgeCoordRef.current ?? firstCoord;
          return Cesium.Cartesian3.fromDegrees(lng, lat, resolveGroundHeightFast(lng, lat) + 42);
        }, false) as unknown as import("cesium").PositionProperty,
        billboard: {
          show: new Cesium.CallbackProperty(
            () => Boolean(craftPositionRef.current?.visible),
            false,
          ) as unknown as import("cesium").Property,
          image: createCraftMarkerSvg("vehicle"),
          width: 22,
          height: 22,
          verticalOrigin: Cesium.VerticalOrigin.CENTER,
          horizontalOrigin: Cesium.HorizontalOrigin.CENTER,
          disableDepthTestDistance: Number.POSITIVE_INFINITY,
        },
      });
      surgeEntityRef.current = surgeEntity;
      trackedEntitiesRef.current.push(surgeEntity);
    }

    // 4. Color-coded Bioluminescent Story Beat Pins along the spine
    const locatedSightingStops = currentStoryItems.filter((item) => item.kind === "sighting" && item.location != null);
    const beatStops = locatedSightingStops.length > 0 ? locatedSightingStops : locatedStory;
    beatStops.forEach((item, idx) => {
      const { lat, lng } = item.location!;
      const rawTitle = (item.title || "Waypoint").replace(/^\d{2}\s*·\s*/, "").replace(/_/g, " ").trim();
      const mKind: MomentKind = (item.moment_kind as MomentKind | undefined) ?? "fauna";
      const kindMeta = MOMENT_KIND_META[mKind] ?? MOMENT_KIND_META.fauna;
      const prefix = item.kind === "sighting" && mKind !== "fauna" ? `${kindMeta.pinPrefix} · ` : "";
      const elevSuffix = item.elevation_m != null ? ` (${Math.round(item.elevation_m)}m)` : "";
      const beatLabel = `${prefix}${String(idx + 1).padStart(2, "0")} · ${rawTitle.slice(0, 24)}${elevSuffix}`;
      const pinEntity = viewer.entities.add({
        id: `story-beat-pin-${item.id}`,
        position: clampCoordinatesToGround(viewer.scene, Cesium, lng, lat, 12),
        point: {
          pixelSize: 10,
          color: Cesium.Color.fromCssColorString(kindMeta.color),
          outlineColor: Cesium.Color.WHITE,
          outlineWidth: 2,
          disableDepthTestDistance: Number.POSITIVE_INFINITY,
        },
        label: {
          text: beatLabel,
          font: '600 11px -apple-system, BlinkMacSystemFont, "SF Pro Text", sans-serif',
          fillColor: Cesium.Color.fromCssColorString("#f7f4ed"),
          outlineColor: Cesium.Color.fromCssColorString("#120f0c"),
          outlineWidth: 3,
          style: Cesium.LabelStyle.FILL_AND_OUTLINE,
          showBackground: true,
          backgroundColor: Cesium.Color.fromCssColorString(
            item.kind === "sighting" && mKind !== "fauna" ? kindMeta.color : "#120f0c",
          ).withAlpha(0.88),
          backgroundPadding: new Cesium.Cartesian2(8, 5),
          verticalOrigin: Cesium.VerticalOrigin.BOTTOM,
          pixelOffset: new Cesium.Cartesian2(0, -10),
          disableDepthTestDistance: Number.POSITIVE_INFINITY,
          distanceDisplayCondition: new Cesium.DistanceDisplayCondition(0, 95000),
        },
      });
      trackedEntitiesRef.current.push(pinEntity);
    });
  }

  function entityMarkerAndLabel(entity: MapEntity, surf: typeof surface) {
    const draw = entityDrawOptions(entity, surf);
    return cesiumEntityOptions(draw);
  }

  const initialCameraRef = useRef(camera);
  const lastCameraRef = useRef<RendererProps["camera"]>(null);
  const hasCenteredCorridorRef = useRef(false);

  function computePitchedCameraOffset(
    targetLat: number,
    targetLng: number,
    heightAboveGroundM: number,
    headingDeg: number,
    pitchDeg: number,
    standoffFactor = 0.72,
  ): { camLat: number; camLng: number } {
    const absPitchRad = Math.max(0.25, Math.min(1.35, (Math.abs(pitchDeg) * Math.PI) / 180));
    const headingRad = (headingDeg * Math.PI) / 180;
    const groundDistM = (heightAboveGroundM / Math.tan(absPitchRad)) * standoffFactor;
    const cosLat = Math.max(0.2, Math.cos((targetLat * Math.PI) / 180));
    const camLat = targetLat - (groundDistM * Math.cos(headingRad)) / 111320;
    const camLng = targetLng - (groundDistM * Math.sin(headingRad)) / (111320 * cosLat);
    return { camLat, camLng };
  }

  function centerOnCorridorIfNeeded() {
    const viewer = viewerRef.current;
    const Cesium = cesiumRef.current;
    if (!viewer || !Cesium || viewer.isDestroyed() || hasCenteredCorridorRef.current) return;

    const currentStory = dataRef.current.storyItems;
    const currentSegments = dataRef.current.trailSegments;
    const currentEntities = dataRef.current.entities;

    const locatedSightings = currentStory.filter((s) => s.kind === "sighting" && s.location != null);
    const locatedAny = currentStory.filter((s) => s.location != null);
    const recordedSegment = currentSegments.find((s) => s.kind === "recorded" && s.points.length >= 2);
    const segmentPoints = recordedSegment
      ? recordedSegment.points
      : currentSegments.flatMap((s) => s.points);

    const routeCoords: LngLat[] =
      segmentPoints.length >= 2
        ? segmentPoints.map((p) => [p.longitude, p.latitude] as LngLat)
        : locatedSightings.length > 0
          ? locatedSightings.map((s) => [s.location!.lng, s.location!.lat] as LngLat)
          : locatedAny.length > 0
            ? locatedAny.map((s) => [s.location!.lng, s.location!.lat] as LngLat)
            : currentEntities.map((e) => [e.position.longitude, e.position.latitude] as LngLat);

    if (routeCoords.length === 0) return;

    // Only lock `hasCenteredCorridorRef` once real story/segment data is present
    if (locatedSightings.length > 0 || segmentPoints.length > 0 || locatedAny.length > 0) {
      hasCenteredCorridorRef.current = true;
    }

    const framing = computeCorridorAutoFraming(routeCoords, dataRef.current.terrainProfile);
    const groundM = resolveGroundHeightFast(framing.centerLng, framing.centerLat);
    const height = groundM + framing.overviewHeightM;
    const heading = framing.headingDeg;
    const pitch = framing.pitchDeg;
    const { camLat, camLng } = computePitchedCameraOffset(
      framing.centerLat,
      framing.centerLng,
      framing.overviewHeightM,
      heading,
      pitch,
      1.08,
    );

    viewer.camera.setView({
      destination: Cesium.Cartesian3.fromDegrees(camLng, camLat, height),
      orientation: {
        heading: Cesium.Math.toRadians(heading),
        pitch: Cesium.Math.toRadians(pitch),
        roll: 0,
      },
    });
    const nextCam = {
      longitude: camLng,
      latitude: camLat,
      height,
      heading,
      pitch,
    };
    setLiveHudCamera(nextCam);
    lastEmittedCameraRef.current = nextCam;
    lastCameraRef.current = nextCam;
    onCameraChange(nextCam);
  }

  useEffect(() => {
    let disposed = false;
    let viewer: import("cesium").Viewer | undefined;
    let removePreRender: (() => void) | undefined;
    let removeWheelListener: (() => void) | undefined;
    let clickHandler: import("cesium").ScreenSpaceEventHandler | undefined;
    const mountedOgwTilesets: MountedOpenGeoWorldTileset[] = [];
    hasCenteredCorridorRef.current = false;

    (window as typeof window & { CESIUM_BASE_URL?: string }).CESIUM_BASE_URL =
      resolveClientPortalUrl("/client/cesium/");
    void import("cesium")
      .then(async (Cesium) => {
        if (!host.current || disposed) return;
        cesiumRef.current = Cesium;
        try {
          viewer = new Cesium.Viewer(host.current, {
            animation: false,
            baseLayerPicker: false,
            geocoder: false,
            homeButton: false,
            infoBox: false,
            sceneModePicker: false,
            timeline: false,
            navigationHelpButton: false,
            baseLayer: false,
          });

          viewer.scene.screenSpaceCameraController.enableCollisionDetection = true;
          viewer.scene.globe.depthTestAgainstTerrain = false;
          viewer.scene.globe.baseColor = Cesium.Color.fromCssColorString("#1c242b");
          viewer.scene.globe.maximumScreenSpaceError = 1.5;
          viewer.scene.globe.loadingDescendantLimit = 20;
          viewer.scene.globe.enableLighting = false;
          viewer.scene.globe.preloadAncestors = true;
          viewer.scene.globe.preloadSiblings = true;
          viewer.scene.globe.tileCacheSize = 350;
          viewer.scene.backgroundColor = Cesium.Color.fromCssColorString("#1a2b42");
          if (viewer.scene.skyBox) viewer.scene.skyBox.show = false;
          if (viewer.scene.skyAtmosphere) viewer.scene.skyAtmosphere.show = true;

          // 1. Mount instant bundled Earth base imagery (<50ms) + high-res Esri/OSM satellite overlay
          try {
            const naturalEarth = await Cesium.TileMapServiceImageryProvider.fromUrl(
              resolveClientPortalUrl("/client/cesium/Assets/Textures/NaturalEarthII"),
            );
            if (!disposed && !viewer.isDestroyed()) {
              viewer.imageryLayers.addImageryProvider(naturalEarth);
            }
          } catch {
            // Non-fatal: continue directly to tile server layer
          }

          await applyKeylessBaseImagery(viewer, Cesium, provider.sourceId);

          if (provider.browserCredential && provider.sourceId !== "google-photoreal-direct") {
            Cesium.Ion.defaultAccessToken = provider.browserCredential;
          }

          // 2. Register viewerRef, camera listeners, initial framing & overlays IMMEDIATELY
          viewerRef.current = viewer;
          (window as unknown as { __CESIUM_VIEWER__?: unknown }).__CESIUM_VIEWER__ = viewer;

          viewer.camera.moveEnd.addEventListener(() => {
            if (!viewer || viewer.isDestroyed()) return;
            const cartographic = Cesium.Cartographic.fromCartesian(viewer.camera.position);
            const nextCam = {
              longitude: Cesium.Math.toDegrees(cartographic.longitude),
              latitude: Cesium.Math.toDegrees(cartographic.latitude),
              height: cartographic.height,
              heading: Cesium.Math.toDegrees(viewer.camera.heading),
              pitch: Cesium.Math.toDegrees(viewer.camera.pitch),
            };
            setLiveHudCamera(nextCam);
            // While a scripted flight owns the camera, only update the HUD; syncing the
            // parent mid-flight round-trips a stale pose back into flyTo (the beat spin).
            if (activeFlightControllerRef.current !== null) return;
            lastEmittedCameraRef.current = nextCam;
            lastCameraRef.current = nextCam;
            onCameraChange(nextCam);
          });

          clickHandler = new Cesium.ScreenSpaceEventHandler(viewer.scene.canvas);

          let activeDragStopId: string | null = null;
          let activeDragKnotIdx: number | null = null;
          let activeDragEntity: import("cesium").Entity | null = null;
          let didDragMove = false;

          clickHandler.setInputAction((movement: { position: import("cesium").Cartesian2 }) => {
            if (!viewer || viewer.isDestroyed()) return;
            if (!isEditModeRef.current) {
              if (isPlayingReplayRef.current) {
                activeFlightControllerRef.current = null;
                activeFlightOwnerRef.current = null;
                setIsPlayingReplay(false);
                setIsCameraSettled(true);
              }
              return;
            }
            const picked = viewer.scene.pick(movement.position);
            const entityId: string | undefined = picked?.id?.id;
            if (entityId && entityId.startsWith("story-beat-pin-")) {
              activeDragStopId = entityId.replace("story-beat-pin-", "");
              activeDragEntity = picked.id;
              didDragMove = false;
              viewer.scene.screenSpaceCameraController.enableInputs = false;
            } else if (entityId && entityId.startsWith("story-rope-knot-")) {
              activeDragKnotIdx = parseInt(entityId.replace("story-rope-knot-", ""), 10);
              activeDragEntity = picked.id;
              didDragMove = false;
              viewer.scene.screenSpaceCameraController.enableInputs = false;
            }
          }, Cesium.ScreenSpaceEventType.LEFT_DOWN);

          clickHandler.setInputAction((movement: { startPosition: import("cesium").Cartesian2; endPosition: import("cesium").Cartesian2 }) => {
            if (!viewer || viewer.isDestroyed() || (!activeDragStopId && activeDragKnotIdx === null) || !activeDragEntity) return;
            didDragMove = true;
            const ray = viewer.camera.getPickRay(movement.endPosition);
            if (!ray) return;
            const cartesian = viewer.scene.globe.pick(ray, viewer.scene);
            if (cartesian) {
              const carto = Cesium.Cartographic.fromCartesian(cartesian);
              const lat = Cesium.Math.toDegrees(carto.latitude);
              const lng = Cesium.Math.toDegrees(carto.longitude);

              const groundH = viewer.scene.globe?.getHeight(Cesium.Cartographic.fromDegrees(lng, lat)) ?? 0;
              activeDragEntity.position = new Cesium.ConstantPositionProperty(
                Cesium.Cartesian3.fromDegrees(lng, lat, groundH + 20)
              );
            }
          }, Cesium.ScreenSpaceEventType.MOUSE_MOVE);

          clickHandler.setInputAction((movement: { position: import("cesium").Cartesian2 }) => {
            if (!viewer || viewer.isDestroyed()) return;
            viewer.scene.screenSpaceCameraController.enableInputs = true;

            if (activeDragStopId && didDragMove) {
              const ray = viewer.camera.getPickRay(movement.position);
              if (ray) {
                const cartesian = viewer.scene.globe.pick(ray, viewer.scene);
                if (cartesian) {
                  const carto = Cesium.Cartographic.fromCartesian(cartesian);
                  const lat = Cesium.Math.toDegrees(carto.latitude);
                  const lng = Cesium.Math.toDegrees(carto.longitude);

                  if (onMoveStopRef.current) {
                    void onMoveStopRef.current(activeDragStopId, lat, lng);
                  }
                }
              }
            } else if (activeDragKnotIdx !== null && didDragMove) {
              const ray = viewer.camera.getPickRay(movement.position);
              if (ray) {
                const cartesian = viewer.scene.globe.pick(ray, viewer.scene);
                if (cartesian) {
                  const carto = Cesium.Cartographic.fromCartesian(cartesian);
                  const lat = Cesium.Math.toDegrees(carto.latitude);
                  const lng = Cesium.Math.toDegrees(carto.longitude);
                  const currentSegment = dataRef.current.trailSegments[0];
                  if (currentSegment && onUpdateTrailRef.current) {
                    const updated = currentSegment.points.map((pt) => [pt.latitude, pt.longitude] as [number, number]);
                    if (activeDragKnotIdx < updated.length) {
                      const radius = Math.max(3, Math.floor(updated.length / 14));
                      const origLat = updated[activeDragKnotIdx][0];
                      const origLng = updated[activeDragKnotIdx][1];
                      const dLat = lat - origLat;
                      const dLng = lng - origLng;
                      for (let i = -radius; i <= radius; i++) {
                        const targetIdx = activeDragKnotIdx + i;
                        if (targetIdx >= 0 && targetIdx < updated.length) {
                          const weight = Math.cos((Math.PI / 2) * (Math.abs(i) / (radius + 1)));
                          updated[targetIdx] = [
                            updated[targetIdx][0] + dLat * weight,
                            updated[targetIdx][1] + dLng * weight,
                          ];
                        }
                      }
                      void onUpdateTrailRef.current(updated);
                    }
                  }
                }
              }
            } else {
              // Regular click: focus picked story beat or contact entity cleanly
              const picked = viewer.scene.pick(movement.position);
              const pickedEntityId: string | undefined = picked?.id?.id;
              if (pickedEntityId && pickedEntityId.startsWith("story-beat-pin-")) {
                const stopId = pickedEntityId.replace("story-beat-pin-", "");
                const found = dataRef.current.storyItems.find((s) => s.id === stopId);
                if (found) {
                  setIsCameraSettled(true);
                  setActiveWitnessStop(found);
                  setActiveBeatTitle(found.title);
                  if (onSelectStop) onSelectStop(found.id);
                }
              } else if (pickedEntityId && pickedEntityId.startsWith("entity-")) {
                const entId = pickedEntityId.replace("entity-", "");
                const foundEnt = dataRef.current.entities.find((e) => e.id === entId);
                if (foundEnt) {
                  handleFlyTo(foundEnt);
                }
              }
            }

            activeDragStopId = null;
            activeDragKnotIdx = null;
            activeDragEntity = null;
            didDragMove = false;
          }, Cesium.ScreenSpaceEventType.LEFT_UP);

          const onCanvasWheel = () => {
            if (isPlayingReplayRef.current) {
              activeFlightControllerRef.current = null;
              activeFlightOwnerRef.current = null;
              setIsPlayingReplay(false);
              setIsCameraSettled(true);
            }
          };
          const canvasEl = viewer.scene.canvas;
          canvasEl.addEventListener("wheel", onCanvasWheel, { passive: true });
          removeWheelListener = () => {
            canvasEl.removeEventListener("wheel", onCanvasWheel);
          };

          let lastPreRenderMs = performance.now();
          removePreRender = viewer.scene.preRender.addEventListener(() => {
            const currentViewer = viewerRef.current;
            const currentCesium = cesiumRef.current;
            if (!currentViewer || !currentCesium || currentViewer.isDestroyed()) return;

            const nowMs = performance.now();
            const dtSec = Math.min(0.05, Math.max(0.001, (nowMs - lastPreRenderMs) / 1000));
            lastPreRenderMs = nowMs;

            activeFlightControllerRef.current?.(nowMs, dtSec);

            const cp = craftPositionRef.current;
            if (surgeEntityRef.current?.billboard) {
              const wantVariant: "puck" | "chevron" =
                isTrailCruisingRef.current && cruisePerspectiveRef.current === "chase"
                  ? "chevron"
                  : "puck";
              if (wantVariant !== lastSurgeVariantRef.current) {
                lastSurgeVariantRef.current = wantVariant;
                const bb = surgeEntityRef.current.billboard;
                bb.image = new currentCesium.ConstantProperty(
                  wantVariant === "chevron" ? createGliderChevronSvg() : createTrailHeadPuckSvg(),
                );
                const size = wantVariant === "chevron" ? 30 : 22;
                bb.width = new currentCesium.ConstantProperty(size);
                bb.height = new currentCesium.ConstantProperty(size);
                if (wantVariant === "puck") {
                  bb.rotation = new currentCesium.ConstantProperty(0);
                }
              }
            }
            if (
              cp?.visible &&
              surgeEntityRef.current?.billboard &&
              lastSurgeVariantRef.current === "chevron"
            ) {
              const craftCart = currentCesium.Cartesian3.fromDegrees(cp.lng, cp.lat, cp.altM);
              const craftAngle = computeWorldStableScreenAngle(
                craftCart,
                radToDeg(cp.headingRad),
                currentViewer.scene,
                currentCesium,
              );
              if (craftAngle !== null) {
                surgeEntityRef.current.billboard.rotation = new currentCesium.ConstantProperty(craftAngle);
              }
            }

            for (const pair of entityHeadingPairsRef.current) {
              updateEntityWorldStableHeading(
                pair.cesiumEntity,
                pair.headingDeg,
                currentViewer.scene,
                currentCesium,
              );
            }
          });

          const initialCam = initialCameraRef.current;
          if (initialCam) {
            hasCenteredCorridorRef.current = true;
            viewer.camera.setView({
              destination: Cesium.Cartesian3.fromDegrees(
                initialCam.longitude,
                initialCam.latitude,
                initialCam.height,
              ),
              orientation: {
                heading: Cesium.Math.toRadians(initialCam.heading),
                pitch: Cesium.Math.toRadians(initialCam.pitch),
                roll: 0,
              },
            });
          } else {
            centerOnCorridorIfNeeded();
          }

          const urlMissionId = new URLSearchParams(window.location.search).get("mission_id");
          if (urlMissionId) {
            const missionObj = SAFARI_FIELD_MISSIONS.find((m) => m.id === urlMissionId);
            if (missionObj) {
              handleLaunchMission(missionObj);
            }
          }

          applyVisualPreset(viewer.scene, Cesium, preset);
          drawOverlays();

          // 3. Upgrade 3D Quantized-Mesh Terrain & optional 3D Tileset asynchronously without blocking UI/camera
          void (async () => {
            const isIonProvider =
              provider.sourceId.startsWith("ion-") || provider.sourceId === "google-photoreal-ion";
            await applyTerrainWithFallback(viewer!, Cesium, {
              preferIonTerrain: isIonProvider,
              hasIonToken: isIonProvider && Boolean(provider.browserCredential),
            });
            if (disposed || !viewer || viewer.isDestroyed()) return;
            drawOverlays();

            if (provider.sourceId === "google-photoreal-direct" && provider.browserCredential) {
              try {
                const resource = new Cesium.Resource({
                  url: `https://tile.googleapis.com/v1/3dtiles/root.json?key=${encodeURIComponent(
                    provider.browserCredential,
                  )}`,
                });
                const tileset = await Cesium.Cesium3DTileset.fromUrl(resource, {
                  skipLevelOfDetail: false,
                  loadSiblings: true,
                  foveatedScreenSpaceError: true,
                  foveatedConeSize: 0.25,
                  dynamicScreenSpaceError: true,
                  cullRequestsWhileMoving: false,
                  maximumScreenSpaceError: 8,
                });
                if (!disposed && !viewer.isDestroyed()) {
                  viewer.scene.primitives.add(tileset);
                }
              } catch {
                // Keyless Esri satellite base layer + 3D terrain already active
              }
            }

            // Optional OpenGeoWorld 3D Tiles 1.1 lodge overlays when tilesetUrl is configured
            for (const ogwScene of OPENGEOWORLD_LODGE_SCENES) {
              if (!ogwScene.tilesetUrl || disposed || viewer.isDestroyed()) continue;
              try {
                const mounted = await mountOpenGeoWorldTileset(
                  Cesium as unknown as CesiumModuleLike,
                  viewer,
                  ogwScene,
                );
                if (mounted) {
                  if (disposed || viewer.isDestroyed()) {
                    mounted.unmount();
                  } else {
                    mountedOgwTilesets.push(mounted);
                  }
                }
              } catch {
                // Non-fatal: individual lodge 3D tiles are optional overlays
              }
            }
          })();
        } catch (error) {
          onError(error instanceof Error ? error.message : "The 3D map could not start.");
        }
      })
      .catch(() => onError("The 3D map could not load."));

    return () => {
      disposed = true;
      if (settleTimerRef.current != null) {
        window.clearTimeout(settleTimerRef.current);
      }
      clickHandler?.destroy();
      cockpitUnbindRef.current?.();
      cockpitUnbindRef.current = null;
      activeFlightControllerRef.current = null;
      activeFlightOwnerRef.current = null;
      if (viewer && !viewer.isDestroyed()) {
        clearActiveSensorStage(viewer.scene);
      }
      if (removeWheelListener) {
        removeWheelListener();
      }
      if (removePreRender) {
        removePreRender();
      }
      for (const ogw of mountedOgwTilesets) {
        ogw.unmount();
      }
      (window as unknown as { __CESIUM_VIEWER__?: unknown }).__CESIUM_VIEWER__ = undefined;
      viewerRef.current = undefined;
      cesiumRef.current = undefined;
      trackedEntitiesRef.current = [];
      entityHeadingPairsRef.current = [];
      viewer?.destroy();
    };
  }, [onCameraChange, onError, provider]);

  function cancelActiveFlights(options?: { keepCruise?: boolean; keepReplay?: boolean }) {
    activeFlightControllerRef.current = null;
    activeFlightOwnerRef.current = null;
    cockpitUnbindRef.current?.();
    cockpitUnbindRef.current = null;
    setActiveCockpitEntityId(null);
    if (!options?.keepReplay && isPlayingReplayRef.current) {
      setIsPlayingReplay(false);
    }
    if (!options?.keepCruise && isTrailCruisingRef.current) {
      setIsTrailCruising(false);
      setIsTrailCruisePaused(false);
    }
    const viewer = viewerRef.current;
    if (viewer && !viewer.isDestroyed()) {
      viewer.camera.cancelFlight();
    }
  }

  function flySmoothToPose(
    targetPose: CameraPoseRad,
    durationSec = 1.4,
    onDone?: () => void,
  ) {
    const viewer = viewerRef.current;
    const Cesium = cesiumRef.current;
    if (!viewer || !Cesium || viewer.isDestroyed()) {
      onDone?.();
      return;
    }
    cancelActiveFlights();
    const fromPose = readCurrentCameraPoseRad() ?? targetPose;
    const sanitizedFromAlt = Math.max(80, Math.min(45_000, fromPose.altM));
    const sanitizedFromPitch = Math.max(degToRad(-85), Math.min(degToRad(-12), fromPose.pitchRad));
    const dur = Math.max(0.35, durationSec);
    let elapsedSec = 0;

    activeFlightOwnerRef.current = "story";
    activeFlightControllerRef.current = (_nowMs, dtSec) => {
      elapsedSec += dtSec;
      const rawT = Math.min(1, elapsedSec / dur);
      const w = smootherstep(rawT);
      const hDelta = shortestAngleDeltaRad(fromPose.headingRad, targetPose.headingRad);
      applyCameraPoseRad({
        lng: fromPose.lng + (targetPose.lng - fromPose.lng) * w,
        lat: fromPose.lat + (targetPose.lat - fromPose.lat) * w,
        altM: sanitizedFromAlt + (targetPose.altM - sanitizedFromAlt) * w,
        headingRad: normalizeRadians(fromPose.headingRad + hDelta * w),
        pitchRad: sanitizedFromPitch + (targetPose.pitchRad - sanitizedFromPitch) * w,
        rollRad: (fromPose.rollRad ?? 0) * (1 - w),
      });
      if (rawT >= 1) {
        activeFlightControllerRef.current = null;
        activeFlightOwnerRef.current = null;
        applyCameraPoseRad(targetPose, true);
        onDone?.();
      }
    };
  }

  // Smoothly apply external camera intents (e.g. North, Top-down, Reset) with zero-spin shortest-arc math
  useEffect(() => {
    const viewer = viewerRef.current;
    const Cesium = cesiumRef.current;
    if (!viewer || !Cesium || !camera || viewer.isDestroyed()) return;
    if (camera === lastEmittedCameraRef.current) return;
    if (activeFlightControllerRef.current !== null) return;
    if (
      lastCameraRef.current &&
      Math.abs(lastCameraRef.current.longitude - camera.longitude) < 0.0001 &&
      Math.abs(lastCameraRef.current.latitude - camera.latitude) < 0.0001 &&
      Math.abs((lastCameraRef.current.height ?? 0) - camera.height) < 5 &&
      Math.abs(
        shortestAngleDeltaRad(
          degToRad(lastCameraRef.current.heading),
          degToRad(camera.heading),
        ),
      ) < degToRad(0.5) &&
      Math.abs(lastCameraRef.current.pitch - camera.pitch) < 0.3
    ) {
      return;
    }
    lastCameraRef.current = camera;
    flySmoothToPose(
      {
        lng: camera.longitude,
        lat: camera.latitude,
        altM: camera.height,
        headingRad: normalizeRadians(degToRad(camera.heading)),
        pitchRad: degToRad(camera.pitch),
        rollRad: 0,
      },
      1.0,
    );
  }, [camera]);

  useEffect(() => {
    const viewer = viewerRef.current;
    const Cesium = cesiumRef.current;
    if (!viewer || !Cesium || viewer.isDestroyed()) return;
    applyVisualPreset(viewer.scene, Cesium, preset);
  }, [preset]);

  const overlayKey = useMemo(() => {
    const entKey = entities
      .map((e) => `${e.id}:${e.position.latitude.toFixed(5)},${e.position.longitude.toFixed(5)}`)
      .join(";");
    const trailKey = trailSegments
      .map(
        (s) =>
          `${s.id}:${s.points.length}:${s.points
            .slice(0, 40)
            .map((p) => `${p.latitude.toFixed(4)},${p.longitude.toFixed(4)}`)
            .join(",")}`,
      )
      .join("|");
    const storyKey = storyItems
      .map((i) => `${i.id}:${i.location?.lat.toFixed(5)},${i.location?.lng.toFixed(5)}:${i.title}:${i.moment_kind ?? "fauna"}`)
      .join(";");
    return `${isEditMode ? "edit" : "view"}|${entKey}|${trailKey}|${storyKey}`;
  }, [entities, trailSegments, storyItems, isEditMode]);

  useEffect(() => {
    if (!viewerRef.current) return;
    centerOnCorridorIfNeeded();
    drawOverlays();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [overlayKey]);

  function handleSelectCockpit(entity: MapEntity) {
    const viewer = viewerRef.current;
    const Cesium = cesiumRef.current;
    if (!viewer || !Cesium || viewer.isDestroyed()) return;

    if (activeCockpitEntityId === entity.id) {
      cancelActiveFlights();
      return;
    }

    cancelActiveFlights();

    const cesiumEntity = viewer.entities.getById(`entity-${entity.id}`);
    if (!cesiumEntity) return;

    setActiveCockpitEntityId(entity.id);
    cockpitUnbindRef.current = startCockpitRide({
      viewer,
      Cesium,
      entity: cesiumEntity,
      entityType: entity.type,
      headingDeg: entity.headingDeg,
      onExit: () => setActiveCockpitEntityId(null),
    });
  }

  function handleFlyTo(entity: MapEntity) {
    const viewer = viewerRef.current;
    const Cesium = cesiumRef.current;
    if (!viewer || !Cesium || viewer.isDestroyed()) return;

    const latDeg = entity.position.latitude;
    const lngDeg = entity.position.longitude;
    if (!Number.isFinite(latDeg) || !Number.isFinite(lngDeg) || (Math.abs(latDeg) < 0.0001 && Math.abs(lngDeg) < 0.0001)) {
      return;
    }

    const groundHeight = resolveGroundHeightFast(lngDeg, latDeg);
    const aglM = entity.type === "balloon" ? 380 : 620;
    const headingDeg = entity.headingDeg ?? radToDeg(viewer.camera.heading);
    const pitchDeg = -28;
    const { camLat, camLng } = computePitchedCameraOffset(latDeg, lngDeg, aglM, headingDeg, pitchDeg, 1.0);

    flySmoothToPose(
      {
        lng: camLng,
        lat: camLat,
        altM: groundHeight + aglM,
        headingRad: normalizeRadians(degToRad(headingDeg)),
        pitchRad: degToRad(pitchDeg),
        rollRad: 0,
      },
      1.35,
    );
  }

  useEffect(() => {
    if (selectedStop) {
      setActiveWitnessStop(selectedStop);
      if (activeFlightControllerRef.current === null) {
        setIsCameraSettled(true);
      }
      setActiveBeatTitle(selectedStop.title);
    } else if (replayShots.length > 0) {
      const firstShot = replayShots[0];
      const match = firstShot.stop_id
        ? storyItems.find((s) => s.id === firstShot.stop_id)
        : null;
      if (match) {
        setActiveWitnessStop(match);
        setActiveBeatTitle(match.title);
      }
    }
  }, [selectedStop, replayShots, storyItems]);

  function readCurrentCameraPoseRad(): CameraPoseRad | null {
    const viewer = viewerRef.current;
    const Cesium = cesiumRef.current;
    if (!viewer || !Cesium || viewer.isDestroyed()) return null;
    const carto = viewer.camera.positionCartographic;
    if (!carto) return null;
    return {
      lng: Cesium.Math.toDegrees(carto.longitude),
      lat: Cesium.Math.toDegrees(carto.latitude),
      altM: carto.height,
      headingRad: normalizeRadians(viewer.camera.heading),
      pitchRad: viewer.camera.pitch,
      rollRad: viewer.camera.roll,
    };
  }

  function applyCameraPoseRad(pose: CameraPoseRad, forceHudSync = false) {
    const viewer = viewerRef.current;
    const Cesium = cesiumRef.current;
    if (!viewer || !Cesium || viewer.isDestroyed()) return;
    if (!Number.isFinite(pose.lng) || !Number.isFinite(pose.lat) || !Number.isFinite(pose.altM)) {
      return;
    }
    const safeAltM = Math.max(50, Math.min(45_000, pose.altM));
    const safeHeadingRad = normalizeRadians(pose.headingRad);
    const safePitchRad = Math.max(-Math.PI / 2 + 0.02, Math.min(-0.18, pose.pitchRad));
    viewer.camera.setView({
      destination: Cesium.Cartesian3.fromDegrees(pose.lng, pose.lat, safeAltM),
      orientation: {
        heading: safeHeadingRad,
        pitch: safePitchRad,
        roll: pose.rollRad ?? 0,
      },
    });

    const nowMs = performance.now();
    if (forceHudSync || nowMs - lastCameraHudSyncMsRef.current >= 200) {
      lastCameraHudSyncMsRef.current = nowMs;
      const nextCam = {
        longitude: pose.lng,
        latitude: pose.lat,
        height: safeAltM,
        heading: radToDeg(safeHeadingRad),
        pitch: radToDeg(safePitchRad),
      };
      setLiveHudCamera(nextCam);
      lastCameraRef.current = nextCam;
      if (forceHudSync) {
        lastEmittedCameraRef.current = nextCam;
        onCameraChange(nextCam);
      }
    }
  }

  function updateSurgeProgress(progressRatio: number, explicitTarget?: [number, number]) {
    const path = arcLengthPathRef.current;
    if (explicitTarget) {
      surgeCoordRef.current = explicitTarget;
      if (path && path.totalLengthM > 0) {
        const nearestM = findNearestArcDistanceM(path, explicitTarget, 0);
        updateProgressiveTrail(nearestM, 18, undefined, true);
      }
      return;
    }
    if (path && path.totalLengthM > 0) {
      updateProgressiveTrail(progressRatio * path.totalLengthM, 18, undefined, true);
      return;
    }
    const verts = allTrailVerticesRef.current;
    if (verts.length > 0) {
      const idx = Math.min(
        verts.length - 1,
        Math.max(0, Math.round(progressRatio * (verts.length - 1))),
      );
      surgeCoordRef.current = verts[idx];
    }
  }

  function flyAlongTrailCorridor(params: {
    startDistM: number;
    endDistM: number;
    targetRevealM: number;
    finalCamPose: CameraPoseRad;
    legDistanceM: number;
    beatPlan?: import("../camera/journeyCameraMath").BeatDirectorDirective | null;
    onComplete: () => void;
  }) {
    const {
      startDistM,
      endDistM,
      targetRevealM,
      finalCamPose,
      legDistanceM,
      beatPlan = null,
      onComplete,
    } = params;
    const viewer = viewerRef.current;
    const Cesium = cesiumRef.current;
    const path = arcLengthPathRef.current;
    if (!viewer || !Cesium || viewer.isDestroyed()) {
      onComplete();
      return;
    }

    const fromPose = readCurrentCameraPoseRad() ?? finalCamPose;
    const signedSpanM = endDistM - startDistM;
    const isTrailCorridor =
      Boolean(path && path.coords.length >= 2 && Math.abs(signedSpanM) >= 120);

    viewer.camera.cancelFlight();
    activeFlightOwnerRef.current = "story";

    if (!isTrailCorridor || !path) {
      const directDist = Math.max(legDistanceM, Math.abs(signedSpanM));
      const baseDurationSec = Math.max(1.5, Math.min(4.2, computeBeatFlightDurationSec(directDist, 1.0) * 0.65));
      let elapsedSec = 0;
      const sanitizedFromAlt = Math.max(180, Math.min(42_000, fromPose.altM));
      const sanitizedFromPitch = Math.max(degToRad(-85), Math.min(degToRad(-14), fromPose.pitchRad));

      activeFlightControllerRef.current = (_nowMs, dtSec) => {
        elapsedSec += dtSec * Math.max(0.25, playbackSpeedRef.current);
        const rawT = Math.min(1, elapsedSec / baseDurationSec);
        const w = easeInOutCubic(rawT);
        const hDelta = shortestAngleDeltaRad(fromPose.headingRad, finalCamPose.headingRad);
        applyCameraPoseRad({
          lng: fromPose.lng + (finalCamPose.lng - fromPose.lng) * w,
          lat: fromPose.lat + (finalCamPose.lat - fromPose.lat) * w,
          altM: sanitizedFromAlt + (finalCamPose.altM - sanitizedFromAlt) * w,
          headingRad: normalizeRadians(fromPose.headingRad + hDelta * w),
          pitchRad: sanitizedFromPitch + (finalCamPose.pitchRad - sanitizedFromPitch) * w,
          rollRad: (fromPose.rollRad ?? 0) * (1 - w),
        });

        const curRevealM = startDistM + (targetRevealM - startDistM) * w;
        updateProgressiveTrail(curRevealM, 24);

        if (rawT >= 1) {
          activeFlightControllerRef.current = null;
          activeFlightOwnerRef.current = null;
          applyCameraPoseRad(finalCamPose, true);
          updateProgressiveTrail(targetRevealM, 24, undefined, true);
          onComplete();
        }
      };
      return;
    }

    const activeTerrainProfile = dataRef.current.terrainProfile;
    const legAbsM = Math.abs(signedSpanM);
    const paceMult =
      typeof beatPlan?.pace_multiplier === "number" && Number.isFinite(beatPlan.pace_multiplier)
        ? Math.max(0.65, Math.min(1.45, beatPlan.pace_multiplier))
        : 1.0;
    const durationAt1xSec = computeBeatFlightDurationSec(legAbsM, 1.0) / paceMult;
    const lookAheadM = computeAdaptiveLookAheadM(activeTerrainProfile, legAbsM, beatPlan);
    let rawT = 0;
    const startSample = sampleArcLengthPath(path, startDistM);
    let smoothedGroundM = resolveGroundHeightFast(startSample.coord[0], startSample.coord[1]);
    let sampledGroundM = smoothedGroundM;
    let lastGroundProbeMs = performance.now();
    const initBearing = sampleLookAheadBearingRad(path, startDistM, lookAheadM);
    let currentHeadingRad = normalizeRadians(
      initBearing != null
        ? (signedSpanM < 0 ? initBearing + Math.PI : initBearing)
        : fromPose.headingRad,
    );

    activeFlightControllerRef.current = (nowMs, dtSec) => {
      rawT = Math.min(1, rawT + (dtSec / durationAt1xSec) * Math.max(0.25, playbackSpeedRef.current));
      const wMotion = smootherstep(rawT);
      const craftDistM = startDistM + signedSpanM * wMotion;
      const craftSample = sampleArcLengthPath(path, craftDistM);

      if (nowMs - lastGroundProbeMs >= 200) {
        lastGroundProbeMs = nowMs;
        sampledGroundM = resolveGroundHeightFast(craftSample.coord[0], craftSample.coord[1]);
      }
      smoothedGroundM = easeAltitudeLift(
        smoothedGroundM,
        sampledGroundM,
        0,
        0,
        950,
        dtSec,
      );

      const forwardBearing = sampleLookAheadBearingRad(path, craftDistM, lookAheadM);
      if (forwardBearing != null) {
        const travelBearing = signedSpanM < 0 ? normalizeRadians(forwardBearing + Math.PI) : forwardBearing;
        currentHeadingRad = slewAngleRad(currentHeadingRad, travelBearing, degToRad(42) * dtSec);
      }

      const craftAglM = Math.max(60, Math.min(260, legAbsM * 0.012));
      updateProgressiveTrail(craftDistM, craftAglM, smoothedGroundM);

      const camPose = computeStoryCorridorCameraPose({
        fromPose,
        toPose: finalCamPose,
        craftGroundM: smoothedGroundM,
        rawT,
        legDistanceM: legAbsM,
        craftLng: craftSample.coord[0],
        craftLat: craftSample.coord[1],
        craftHeadingRad: currentHeadingRad,
        terrainProfile: activeTerrainProfile,
        beatPlan,
      });
      applyCameraPoseRad(camPose);

      if (rawT >= 1) {
        activeFlightControllerRef.current = null;
        activeFlightOwnerRef.current = null;
        applyCameraPoseRad(finalCamPose, true);
        updateProgressiveTrail(targetRevealM, 24, undefined, true);
        onComplete();
      }
    };
  }

  function handleSeekShot(index: number, options?: { resetTrailToStart?: boolean }) {
    if (!replayShots || replayShots.length === 0) return;
    cancelActiveFlights({ keepReplay: true });
    setIsTrailCruising(false);
    const bounded = Math.max(0, Math.min(replayShots.length - 1, index));
    setCurrentShotIndex(bounded);
    const shot = replayShots[bounded];

    if (settleTimerRef.current != null) {
      window.clearTimeout(settleTimerRef.current);
      settleTimerRef.current = null;
    }

    if (options?.resetTrailToStart) {
      trailRevealDistMRef.current = 0;
      updateProgressiveTrail(0, 18, undefined, true);
    }

    const locatedItems = storyItems.filter((s) => s.location != null);
    let stop: JourneyStoryItem | null = shot?.stop_id
      ? storyItems.find((s) => s.id === shot.stop_id) ||
        (selectedStop && selectedStop.id === shot.stop_id ? selectedStop : null)
      : null;

    // If a non-overview shot has no direct stop match, pair it with the corresponding located story item
    if (!stop && shot?.kind !== "overview" && locatedItems.length > 0) {
      stop = locatedItems[bounded % locatedItems.length] ?? null;
    }

    const shotTitle =
      (shot as unknown as { title?: string })?.title ||
      stop?.title ||
      (shot?.kind === "overview" ? "Himalayan & Savannah Corridor Overview" : `Story Beat ${bounded + 1}`);
    setActiveBeatTitle(shotTitle);

    if (stop) {
      // Defer Witness Card reveal until camera settles (1:1 with deferEvidenceUntilCameraSettled: true)
      setIsCameraSettled(false);
      setActiveWitnessStop(stop);
      if (onSelectStop) onSelectStop(stop.id);
    } else if (shot?.kind === "overview") {
      setActiveWitnessStop(null);
      setIsCameraSettled(true);
    }

    const viewer = viewerRef.current;
    const Cesium = cesiumRef.current;
    if (viewer && Cesium && !viewer.isDestroyed() && shot) {
      let lat: number | undefined;
      let lng: number | undefined;
      const intent = (shot.camera_intent as Record<string, unknown>) || {};
      const intentHeight = typeof intent.height === "number" ? intent.height : null;
      const intentPitch = typeof intent.pitch === "number" ? intent.pitch : null;
      const intentHeading = typeof intent.heading === "number" ? intent.heading : null;
      const path = arcLengthPathRef.current;

      if (shot.kind === "overview") {
        const routeCoords: LngLat[] =
          path && path.coords.length >= 2
            ? path.coords
            : locatedItems.length > 0
              ? locatedItems.map((s) => [s.location!.lng, s.location!.lat] as LngLat)
              : trailSegments.flatMap((s) => s.points.map((p) => [p.longitude, p.latitude] as LngLat));
        if (routeCoords.length > 0) {
          const framing = computeCorridorAutoFraming(routeCoords);
          lat = framing.centerLat;
          lng = framing.centerLng;
        } else if (camera) {
          lat = camera.latitude;
          lng = camera.longitude;
        } else if (entities.length > 0) {
          lat = entities[0].position.latitude;
          lng = entities[0].position.longitude;
        }
      } else if (stop) {
        let targetLocation = stop.location;
        if (!targetLocation && locatedItems.length > 0) {
          const sameDayLocated = locatedItems.find(
            (item) => item.day_number === stop.day_number && item.location != null,
          );
          targetLocation = sameDayLocated?.location || locatedItems[0]?.location || null;
        }
        if (targetLocation) {
          lat = targetLocation.lat;
          lng = targetLocation.lng;
        }
      } else if (shot.stop_id) {
        const matchingEntity = entities.find(
          (e) => e.id === shot.stop_id || e.id.includes(shot.stop_id!),
        );
        if (matchingEntity) {
          lat = matchingEntity.position.latitude;
          lng = matchingEntity.position.longitude;
        } else if (shot.stop_id.startsWith("recorded:") && trailSegments.length > 0) {
          const segmentIndex = parseInt(shot.stop_id.split(":")[1] || "1", 10) - 1;
          const seg = trailSegments[segmentIndex] || trailSegments[0];
          if (seg && seg.points.length > 0) {
            const mid = seg.points[Math.floor(seg.points.length / 2)];
            lat = mid.latitude;
            lng = mid.longitude;
          }
        }
      }

      if (lat != null && lng != null) {
        const groundHeight = resolveGroundHeightFast(lng, lat);
        const startDistM = options?.resetTrailToStart ? 0 : trailRevealDistMRef.current;
        const hasPath = Boolean(path && path.totalLengthM > 0);
        const endDistM =
          shot.kind === "overview" || !path || !hasPath
            ? 0
            : findNearestArcDistanceM(
                path,
                [lng, lat],
                options?.resetTrailToStart ? 0 : Math.max(0, startDistM - 600),
              );

        // Universal framing: derived purely from route geometry, never from region presets.
        let finalCamPose: CameraPoseRad;
        if (shot.kind === "overview") {
          const routeCoords: LngLat[] = path && path.coords.length >= 2 ? path.coords : [[lng, lat]];
          const framing = computeCorridorAutoFraming(routeCoords, dataRef.current.terrainProfile);
          const heading = intentHeading ?? framing.headingDeg;
          const pitch = intentPitch ?? framing.pitchDeg;
          const rawIntentAgl =
            intentHeight != null
              ? Math.max(550, intentHeight < 2800 ? intentHeight : intentHeight - groundHeight)
              : framing.overviewHeightM;
          const aglM = Math.min(rawIntentAgl, framing.overviewHeightM * 1.15);
          const { camLat, camLng } = computePitchedCameraOffset(lat, lng, aglM, heading, pitch, 1.0);
          finalCamPose = {
            lat: camLat,
            lng: camLng,
            altM: groundHeight + aglM,
            headingRad: degToRad(heading),
            pitchRad: degToRad(pitch),
            rollRad: 0,
          };
        } else {
          // Distance to the next located beat sets how much corridor we keep in frame.
          const nextShot = replayShots[bounded + 1];
          const nextShotStop = nextShot?.stop_id
            ? storyItems.find((s) => s.id === nextShot.stop_id && s.location != null)
            : null;
          const locatedSightings = locatedItems.filter((s) => s.kind === "sighting");
          const sightingFallbackPool = locatedSightings.length > 0 ? locatedSightings : locatedItems;
          const stopIdx = stop ? sightingFallbackPool.findIndex((s) => s.id === stop!.id) : -1;
          const nextLoc =
            nextShotStop?.location ??
            (stopIdx >= 0 ? sightingFallbackPool[stopIdx + 1]?.location : null) ??
            null;
          let nextLegDistM = Math.abs(endDistM - startDistM);
          if (path && hasPath) {
            if (nextLoc) {
              const nextDistM = findNearestArcDistanceM(path, [nextLoc.lng, nextLoc.lat], endDistM);
              nextLegDistM = Math.max(nextLegDistM * 0.5, Math.abs(nextDistM - endDistM));
            } else {
              nextLegDistM = Math.max(nextLegDistM * 0.5, path.totalLengthM - endDistM);
            }
          }
          const currentHeadingDeg = liveHudCamera?.heading ?? camera?.heading ?? 0;
          const activeProfile = dataRef.current.terrainProfile;
          const beatPlan =
            activeProfile?.flight_director?.beats?.find((b) => b.stop_id === stop?.id) ?? null;
          finalCamPose = computeAutoBeatPose({
            path,
            stopDistM: endDistM,
            stopLng: lng,
            stopLat: lat,
            groundM: groundHeight,
            nextLegDistM,
            fallbackHeadingDeg: intentHeading != null ? intentHeading - 14 : currentHeadingDeg,
            pitchDeg: intentPitch ?? (shot.kind === "hold" || shot.kind === "settle" ? -28 : -30),
            terrainProfile: activeProfile,
            beatPlan,
          });
          if (!beatPlan && intentHeight != null && intentHeight < 12000) {
            const aglM = Math.max(420, Math.min(1500, intentHeight < 2800 ? intentHeight : intentHeight - groundHeight));
            const headingDeg = radToDeg(finalCamPose.headingRad);
            const pitchDeg = radToDeg(finalCamPose.pitchRad);
            const { camLat, camLng } = computePitchedCameraOffset(lat, lng, aglM, headingDeg, pitchDeg, 1.05);
            finalCamPose = { ...finalCamPose, lat: camLat, lng: camLng, altM: groundHeight + aglM };
          }
          const targetRevealM = path && path.totalLengthM > 0 ? endDistM : 0;
          const legDistM = Math.abs(endDistM - startDistM);
          const paceMult = beatPlan?.pace_multiplier ?? 1.0;
          const expectedDurationSec =
            computeBeatFlightDurationSec(legDistM, playbackSpeedRef.current) /
            Math.max(0.65, Math.min(1.45, paceMult));

          settleTimerRef.current = window.setTimeout(() => {
            setIsCameraSettled(true);
          }, Math.round(expectedDurationSec * 1000) + 180);

          flyAlongTrailCorridor({
            startDistM,
            endDistM,
            targetRevealM,
            finalCamPose,
            legDistanceM: legDistM,
            beatPlan,
            onComplete: () => {
              if (settleTimerRef.current != null) {
                window.clearTimeout(settleTimerRef.current);
                settleTimerRef.current = null;
              }
              setIsCameraSettled(true);
            },
          });
          return;
        }
        const targetRevealM =
          shot.kind === "overview"
            ? 0
            : path && path.totalLengthM > 0
              ? endDistM
              : 0;
        const legDistM = Math.abs(endDistM - startDistM);
        const expectedDurationSec = computeBeatFlightDurationSec(legDistM, playbackSpeedRef.current);

        settleTimerRef.current = window.setTimeout(() => {
          setIsCameraSettled(true);
        }, Math.round(expectedDurationSec * 1000) + 180);

        flyAlongTrailCorridor({
          startDistM,
          endDistM,
          targetRevealM,
          finalCamPose,
          legDistanceM: legDistM,
          onComplete: () => {
            if (settleTimerRef.current != null) {
              window.clearTimeout(settleTimerRef.current);
              settleTimerRef.current = null;
            }
            setIsCameraSettled(true);
          },
        });
      } else {
        setIsCameraSettled(true);
      }
    } else {
      setIsCameraSettled(true);
    }
  }

  function handleSelectStoryItem(item: JourneyStoryItem, _beatIdx: number) {
    cancelActiveFlights();
    setIsTrailCruising(false);
    setActiveWitnessStop(item);
    setActiveBeatTitle(item.title);
    setIsCameraSettled(false);
    if (onSelectStop) onSelectStop(item.id);
    const viewer = viewerRef.current;
    const Cesium = cesiumRef.current;
    if (viewer && Cesium && !viewer.isDestroyed() && item.location) {
      const { lat, lng } = item.location;
      const groundH = resolveGroundHeightFast(lng, lat);
      const path = arcLengthPathRef.current;
      const startDistM = trailRevealDistMRef.current;
      const endDistM = path && path.totalLengthM > 0 ? findNearestArcDistanceM(path, [lng, lat], 0) : 0;

      const locatedItems = storyItems.filter((s) => s.location != null);
      const itemIdx = locatedItems.findIndex((s) => s.id === item.id);
      const nextLoc = itemIdx >= 0 ? locatedItems[itemIdx + 1]?.location : null;
      let nextLegDistM = Math.abs(endDistM - startDistM);
      if (path && path.totalLengthM > 0) {
        nextLegDistM = nextLoc
          ? Math.max(nextLegDistM * 0.5, Math.abs(findNearestArcDistanceM(path, [nextLoc.lng, nextLoc.lat], endDistM) - endDistM))
          : Math.max(nextLegDistM * 0.5, path.totalLengthM - endDistM);
      }
      const finalCamPose = computeAutoBeatPose({
        path,
        stopDistM: endDistM,
        stopLng: lng,
        stopLat: lat,
        groundM: groundH,
        nextLegDistM,
        fallbackHeadingDeg: liveHudCamera?.heading ?? camera?.heading ?? 0,
        pitchDeg: -28,
        terrainProfile: dataRef.current.terrainProfile,
      });

      flyAlongTrailCorridor({
        startDistM,
        endDistM,
        targetRevealM: endDistM,
        finalCamPose,
        legDistanceM: Math.abs(endDistM - startDistM),
        onComplete: () => setIsCameraSettled(true),
      });
    } else {
      setIsCameraSettled(true);
    }
  }

  // Automated replay timeline playback timer: waits for camera to settle + holds for witness dwell
  useEffect(() => {
    if (!isPlayingReplay || replayShots.length === 0 || !isCameraSettled) return;
    const shot = replayShots[currentShotIndex];
    const hasVideo =
      activeWitnessStop != null &&
      (Boolean((activeWitnessStop as unknown as { video_url?: string }).video_url) ||
        Boolean(
          activeWitnessStop.description &&
            /youtube\.com|youtu\.be|vimeo\.com/i.test(activeWitnessStop.description),
        ));

    // When video media is present, provide a comfortable viewing dwell before smoothly gliding forward
    const beatPlan =
      dataRef.current.terrainProfile?.flight_director?.beats?.find(
        (b) => b.stop_id === activeWitnessStop?.id,
      ) ?? null;
    const baseHoldMs = hasVideo
      ? Math.max(6500, beatPlan?.dwell_ms ?? shot?.duration_ms ?? 5000)
      : (beatPlan?.dwell_ms ?? shot?.duration_ms ?? 4500);
    const duration = Math.max(2500, Math.round(baseHoldMs / playbackSpeed));

    const timer = window.setTimeout(() => {
      if (currentShotIndex < replayShots.length - 1) {
        handleSeekShot(currentShotIndex + 1);
      } else {
        setIsPlayingReplay(false);
      }
    }, duration);

    return () => window.clearTimeout(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isPlayingReplay, currentShotIndex, replayShots, playbackSpeed, isCameraSettled, activeWitnessStop]);

  // Continuous 3rd-Person Chase <-> Cockpit Trail Cruise synced to viewer.scene.preRender
  // Reads playbackSpeed, paused flag, and perspective from refs so live toggles NEVER restart the effect.
  useEffect(() => {
    const viewer = viewerRef.current;
    const Cesium = cesiumRef.current;
    if (!viewer || !Cesium || viewer.isDestroyed() || !isTrailCruising) {
      if (!isTrailCruising && activeFlightOwnerRef.current === "cruise") {
        activeFlightControllerRef.current = null;
        activeFlightOwnerRef.current = null;
      }
      setCruiseTelemetry(null);
      return;
    }

    const path = arcLengthPathRef.current;
    if (!path || path.coords.length < 2 || path.totalLengthM <= 0) {
      setIsTrailCruising(false);
      return;
    }

    // Stop conflicting replay or static contact cockpit
    cockpitUnbindRef.current?.();
    cockpitUnbindRef.current = null;
    setActiveCockpitEntityId(null);
    setIsPlayingReplay(false);
    viewer.camera.cancelFlight();
    activeFlightOwnerRef.current = "cruise";

    const sscc = viewer.scene.screenSpaceCameraController;
    const prevInertiaZoom = sscc.inertiaZoom;
    sscc.inertiaZoom = 0;

    // Keyboard look-around in Cockpit View (Arrow keys steer view, R centers)
    lookTargetRef.current = { yawDeg: 0, pitchDeg: 0 };
    lookViewRef.current = { yawDeg: 0, pitchDeg: 0 };
    const onCruiseKeyDown = (event: KeyboardEvent) => {
      if (cruisePerspectiveRef.current !== "cockpit") return;
      const activeEl = document.activeElement;
      if (
        activeEl instanceof HTMLInputElement ||
        activeEl instanceof HTMLTextAreaElement ||
        activeEl instanceof HTMLSelectElement ||
        (activeEl instanceof HTMLElement && activeEl.isContentEditable)
      ) {
        return;
      }
      if (event.key === "ArrowLeft") {
        event.preventDefault();
        lookTargetRef.current.yawDeg = Math.max(-85, lookTargetRef.current.yawDeg - 8);
      } else if (event.key === "ArrowRight") {
        event.preventDefault();
        lookTargetRef.current.yawDeg = Math.min(85, lookTargetRef.current.yawDeg + 8);
      } else if (event.key === "ArrowUp") {
        event.preventDefault();
        lookTargetRef.current.pitchDeg = Math.min(20, lookTargetRef.current.pitchDeg + 5);
      } else if (event.key === "ArrowDown") {
        event.preventDefault();
        lookTargetRef.current.pitchDeg = Math.max(-28, lookTargetRef.current.pitchDeg - 5);
      } else if (event.code === "KeyR") {
        lookTargetRef.current = { yawDeg: 0, pitchDeg: 0 };
      }
    };
    window.addEventListener("keydown", onCruiseKeyDown);

    // Map distinct geolocated story milestones onto arc-length distance
    const rawStops = (dataRef.current.storyItems || []).filter(
      (it) => it.location != null && (it.kind === "sighting" || !dataRef.current.storyItems.some((s) => s.kind === "sighting")),
    );
    const distinctStops: JourneyStoryItem[] = [];
    for (const item of rawStops) {
      const isDup = distinctStops.some(
        (prev) =>
          prev.location &&
          item.location &&
          Math.hypot(item.location.lng - prev.location.lng, item.location.lat - prev.location.lat) < 0.025,
      );
      if (!isDup) distinctStops.push(item);
    }

    const milestones = distinctStops
      .map((item, bIdx) => ({
        item,
        bIdx,
        distM: findNearestArcDistanceM(path, [item.location!.lng, item.location!.lat], 0),
      }))
      .sort((a, b) => a.distM - b.distM);

    const visitedMilestones = new Set<string>();
    let currentDistM =
      trailCruiseProgressRef.current >= 0.99 ? 0 : trailCruiseProgressRef.current * path.totalLengthM;
    // Skip milestone dwell if we start right on top of the origin beat so cruise moves at t=0
    for (const m of milestones) {
      if (Math.abs(m.distM - currentDistM) <= 250) {
        visitedMilestones.add(m.item.id);
      }
    }
    let entryFromPose = readCurrentCameraPoseRad() ?? {
      lng: path.coords[0][0],
      lat: path.coords[0][1],
      altM: 2200,
      headingRad: viewer.camera.heading,
      pitchRad: viewer.camera.pitch,
      rollRad: 0,
    };
    let entryElapsedSec = 0;
    const ENTRY_BLEND_SEC = 1.1;

    let prevPerspective: "chase" | "cockpit" = cruisePerspectiveRef.current;
    let perspectiveFromPose: CameraPoseRad | null = null;
    let perspectiveElapsedSec = 1;
    const PERSPECTIVE_BLEND_SEC = 0.65;

    let dwellRemainingSec = 0;
    let postDwellElapsedSec = 2.0;

    const initSample = sampleArcLengthPath(path, currentDistM);
    const activeTerrainProfile = dataRef.current.terrainProfile;
    const initSpeedMps = computeCruiseSpeedMps(
      path.totalLengthM,
      playbackSpeedRef.current,
      activeTerrainProfile,
    );
    const initEnv = computeCruiseFlightEnvelope(
      initSpeedMps,
      cruisePerspectiveRef.current,
      activeTerrainProfile,
    );
    let cachedGroundM = resolveGroundHeightFast(initSample.coord[0], initSample.coord[1]);
    let smoothedGroundM = cachedGroundM;
    let smoothedCraftAltM: number | null = cachedGroundM + initEnv.craftAglM;
    let smoothedHeadingRad =
      sampleLookAheadBearingRad(path, currentDistM, 550) ?? viewer.camera.heading;
    let smoothedRollRad = 0;
    let lastProbeDistM = currentDistM;
    let lastGroundProbeMs = performance.now();
    let lastHudEmitMs = 0;
    let lastEmittedPct = -1;

    activeFlightControllerRef.current = (nowMs, dtSec) => {
      if (restartCruiseSignalRef.current) {
        restartCruiseSignalRef.current = false;
        currentDistM = 0;
        visitedMilestones.clear();
        for (const m of milestones) {
          if (m.distM <= 250) visitedMilestones.add(m.item.id);
        }
        dwellRemainingSec = 0;
        postDwellElapsedSec = 2.0;
        entryElapsedSec = 0;
        entryFromPose = readCurrentCameraPoseRad() ?? entryFromPose;
        smoothedHeadingRad =
          sampleLookAheadBearingRad(path, 0, 550) ?? smoothedHeadingRad;
        smoothedRollRad = 0;
      }

      const activePerspective = cruisePerspectiveRef.current;
      if (activePerspective !== prevPerspective) {
        prevPerspective = activePerspective;
        perspectiveFromPose = readCurrentCameraPoseRad() ?? entryFromPose;
        perspectiveElapsedSec = 0;
      }

      if (isTrailCruisePausedRef.current) {
        if (activePerspective === "cockpit") {
          lookViewRef.current = easeLookAngles(lookViewRef.current, lookTargetRef.current, dtSec * 1000, 60);
        }
        return;
      }

      const speedMult = playbackSpeedRef.current;
      const cruiseProfile = dataRef.current.terrainProfile;
      const baseSpeedMps = computeCruiseSpeedMps(path.totalLengthM, speedMult, cruiseProfile);
      const env = computeCruiseFlightEnvelope(baseSpeedMps, activePerspective, cruiseProfile);

      let nextMilestoneDistM: number | null = null;
      for (const m of milestones) {
        if (!visitedMilestones.has(m.item.id) && m.distM >= currentDistM - 60) {
          nextMilestoneDistM = Math.max(0, m.distM - currentDistM);
          break;
        }
      }

      if (dwellRemainingSec > 0) {
        dwellRemainingSec = Math.max(0, dwellRemainingSec - dtSec);
        if (dwellRemainingSec <= 0) {
          postDwellElapsedSec = 0;
        }
      } else {
        postDwellElapsedSec += dtSec;
      }

      const speedFactor = computeMilestoneSpeedFactor(
        nextMilestoneDistM,
        dwellRemainingSec,
        postDwellElapsedSec,
      );
      const effectiveSpeedMps = baseSpeedMps * speedFactor;

      if (dwellRemainingSec <= 0) {
        currentDistM += effectiveSpeedMps * dtSec;
      }

      if (currentDistM >= path.totalLengthM) {
        currentDistM = path.totalLengthM;
        trailCruiseProgressRef.current = 1;
        setCruiseProgressPercent(100);
        updateProgressiveTrail(path.totalLengthM, 35, smoothedGroundM, true);
        setIsTrailCruising(false);
        visitedMilestones.clear();
        return;
      }

      for (const m of milestones) {
        if (!visitedMilestones.has(m.item.id) && currentDistM >= m.distM && currentDistM - m.distM <= 350) {
          visitedMilestones.add(m.item.id);
          setActiveWitnessStop(m.item);
          setActiveBeatTitle(m.item.title);
          setCurrentShotIndex(m.bIdx);
          setIsCameraSettled(true);
          dwellRemainingSec = Math.max(2.2, 4.2 / Math.max(0.25, speedMult));
          break;
        }
      }

      const sample = sampleArcLengthPath(path, currentDistM);
      trailCruiseProgressRef.current = sample.progress;

      if (nowMs - lastGroundProbeMs >= 250 || Math.abs(currentDistM - lastProbeDistM) > 120) {
        lastGroundProbeMs = nowMs;
        lastProbeDistM = currentDistM;
        cachedGroundM = resolveGroundHeightFast(sample.coord[0], sample.coord[1]);
      }
      smoothedGroundM = smoothExp(smoothedGroundM, cachedGroundM, 4.2, dtSec);

      const targetHeadingRad = sampleLookAheadBearingRad(path, currentDistM, 550);
      const prevHeadingRad = smoothedHeadingRad;
      if (dwellRemainingSec <= 0 && targetHeadingRad !== null) {
        smoothedHeadingRad = slewAngleRad(
          smoothedHeadingRad,
          targetHeadingRad,
          degToRad(42) * dtSec,
        );
      }

      const turnRateRadPerSec = shortestAngleDeltaRad(prevHeadingRad, smoothedHeadingRad) / dtSec;
      smoothedCraftAltM = easeAltitudeLift(
        smoothedCraftAltM,
        smoothedGroundM,
        env.craftAglM,
        env.minSafetyAglM,
        55,
        dtSec,
      );

      updateProgressiveTrail(
        currentDistM,
        Math.max(20, smoothedCraftAltM - smoothedGroundM),
        smoothedGroundM,
      );

      let targetPose: CameraPoseRad;
      if (activePerspective === "cockpit") {
        lookViewRef.current = easeLookAngles(lookViewRef.current, lookTargetRef.current, dtSec * 1000, 60);
        targetPose = computeFirstPersonCockpitPose({
          craftLng: sample.coord[0],
          craftLat: sample.coord[1],
          craftAltM: smoothedCraftAltM,
          headingRad: smoothedHeadingRad,
          lookYawDeg: lookViewRef.current.yawDeg,
          lookPitchDeg: lookViewRef.current.pitchDeg,
          forwardOffsetM: 10,
          basePitchDeg: env.pitchDeg,
        });
        smoothedRollRad = smoothExp(smoothedRollRad, 0, 5.0, dtSec);
      } else {
        const chasePose = computeThirdPersonChasePose({
          craftLng: sample.coord[0],
          craftLat: sample.coord[1],
          craftAltM: smoothedCraftAltM,
          headingRad: smoothedHeadingRad,
          turnRateRadPerSec,
          standoffDistM: env.standoffDistM,
          heightAboveCraftM: env.heightAboveCraftM,
          pitchDeg: env.pitchDeg,
        });
        smoothedRollRad = smoothExp(
          smoothedRollRad,
          dwellRemainingSec > 0 ? 0 : chasePose.rollRad ?? 0,
          4.5,
          dtSec,
        );
        targetPose = { ...chasePose, rollRad: smoothedRollRad };
      }

      let blendedPose = targetPose;

      if (perspectiveFromPose && perspectiveElapsedSec < PERSPECTIVE_BLEND_SEC) {
        perspectiveElapsedSec += dtSec;
        const wPersp = smootherstep(Math.min(1, perspectiveElapsedSec / PERSPECTIVE_BLEND_SEC));
        const hDelta = shortestAngleDeltaRad(perspectiveFromPose.headingRad, blendedPose.headingRad);
        blendedPose = {
          lng: perspectiveFromPose.lng + (blendedPose.lng - perspectiveFromPose.lng) * wPersp,
          lat: perspectiveFromPose.lat + (blendedPose.lat - perspectiveFromPose.lat) * wPersp,
          altM: perspectiveFromPose.altM + (blendedPose.altM - perspectiveFromPose.altM) * wPersp,
          headingRad: normalizeRadians(perspectiveFromPose.headingRad + hDelta * wPersp),
          pitchRad: perspectiveFromPose.pitchRad + (blendedPose.pitchRad - perspectiveFromPose.pitchRad) * wPersp,
          rollRad: (perspectiveFromPose.rollRad ?? 0) + ((blendedPose.rollRad ?? 0) - (perspectiveFromPose.rollRad ?? 0)) * wPersp,
        };
        if (wPersp >= 1) perspectiveFromPose = null;
      }

      if (entryElapsedSec < ENTRY_BLEND_SEC) {
        entryElapsedSec += dtSec;
        const wEntry = smootherstep(Math.min(1, entryElapsedSec / ENTRY_BLEND_SEC));
        const hDelta = shortestAngleDeltaRad(entryFromPose.headingRad, blendedPose.headingRad);
        blendedPose = {
          lng: entryFromPose.lng + (blendedPose.lng - entryFromPose.lng) * wEntry,
          lat: entryFromPose.lat + (blendedPose.lat - entryFromPose.lat) * wEntry,
          altM: entryFromPose.altM + (blendedPose.altM - entryFromPose.altM) * wEntry,
          headingRad: normalizeRadians(entryFromPose.headingRad + hDelta * wEntry),
          pitchRad: entryFromPose.pitchRad + (blendedPose.pitchRad - entryFromPose.pitchRad) * wEntry,
          rollRad: (entryFromPose.rollRad ?? 0) + ((blendedPose.rollRad ?? 0) - (entryFromPose.rollRad ?? 0)) * wEntry,
        };
      }

      applyCameraPoseRad(blendedPose);

      if (nowMs - lastHudEmitMs >= 150) {
        lastHudEmitMs = nowMs;
        const nextPct = Math.round(sample.progress * 100);
        if (nextPct !== lastEmittedPct) {
          lastEmittedPct = nextPct;
          setCruiseProgressPercent(nextPct);
        }
        setCruiseTelemetry({
          altAglM: Math.round(Math.max(10, smoothedCraftAltM - smoothedGroundM)),
          headingDeg: Math.round(radToDeg(smoothedHeadingRad)) % 360,
          speedKmh: Math.round(effectiveSpeedMps * 3.6),
        });
      }
    };

    return () => {
      window.removeEventListener("keydown", onCruiseKeyDown);
      if (activeFlightOwnerRef.current === "cruise") {
        activeFlightControllerRef.current = null;
        activeFlightOwnerRef.current = null;
      }
      if (!viewer.isDestroyed()) {
        viewer.scene.screenSpaceCameraController.inertiaZoom = prevInertiaZoom;
      }
      updateProgressiveTrail(trailRevealDistMRef.current, 24, undefined, true);
    };
  }, [isTrailCruising]);

  const activeCockpitEntity = activeCockpitEntityId
    ? entities.find((e) => e.id === activeCockpitEntityId)
    : null;

  function handleExecuteVoiceTool(toolName: string, args: Record<string, unknown>) {
    const viewer = viewerRef.current;
    const Cesium = cesiumRef.current;
    if (!viewer || !Cesium) return;

    if (toolName === "fly_to_location" && args.location_name) {
      const loc = String(args.location_name).toLowerCase();
      let targetLat: number | null = null;
      let targetLng: number | null = null;
      let alt = (args.altitude_m as number) || 1800;

      // Check dynamic story stops first
      const matchedStop = dataRef.current.storyItems.find(
        (it) =>
          it.location &&
          ((it.title || "").toLowerCase().includes(loc) ||
            (it.location_label || "").toLowerCase().includes(loc)),
      );
      if (matchedStop?.location) {
        targetLat = matchedStop.location.lat;
        targetLng = matchedStop.location.lng;
        alt = 1600;
      } else if (loc.includes("mara river") || loc.includes("mara")) {
        targetLat = -1.55;
        targetLng = 35.05;
        alt = 1800;
      } else if (loc.includes("seronera")) {
        targetLat = -2.35;
        targetLng = 34.88;
        alt = 1900;
      } else if (loc.includes("ngorongoro")) {
        targetLat = -3.216;
        targetLng = 35.534;
        alt = 2400;
      } else if (loc.includes("serengeti")) {
        targetLat = -2.333;
        targetLng = 34.833;
        alt = 2600;
      } else if (loc.includes("bwindi")) {
        targetLat = -1.033;
        targetLng = 29.667;
        alt = 2200;
      } else if (loc.includes("kazinga") || loc.includes("queen elizabeth")) {
        targetLat = -0.198;
        targetLng = 30.076;
        alt = 1900;
      } else if (loc.includes("entebbe")) {
        targetLat = 0.051;
        targetLng = 32.463;
        alt = 2000;
      } else if (loc.includes("mbarara")) {
        targetLat = -0.607;
        targetLng = 30.654;
        alt = 2000;
      } else if (loc.includes("ishasha")) {
        targetLat = -0.589;
        targetLng = 29.702;
        alt = 1800;
      } else if (loc.includes("jinja") || loc.includes("itanda") || loc.includes("nile") || loc.includes("rafting") || loc.includes("bujagali")) {
        targetLat = 0.5750;
        targetLng = 33.0645;
        alt = 1400;
      } else if (loc.includes("rwenzori") || loc.includes("margherita") || loc.includes("stanley") || loc.includes("bujuku")) {
        targetLat = 0.3855;
        targetLng = 29.8719;
        alt = 2200;
      } else if (loc.includes("elgon") || loc.includes("sipi") || loc.includes("wagagai")) {
        targetLat = 1.1210;
        targetLng = 34.5420;
        alt = 2200;
      }

      if (targetLat == null || targetLng == null) {
        return;
      }

      const groundM = resolveGroundHeightFast(targetLng, targetLat);
      const aglM = Math.max(450, Math.min(2600, alt > groundM ? alt - groundM : alt));
      const keepHeadingDeg = liveHudCamera?.heading ?? 0;
      const pitchDeg = -30;
      const { camLat, camLng } = computePitchedCameraOffset(
        targetLat,
        targetLng,
        aglM,
        keepHeadingDeg,
        pitchDeg,
        1.0,
      );
      flySmoothToPose(
        {
          lng: camLng,
          lat: camLat,
          altM: groundM + aglM,
          headingRad: normalizeRadians(degToRad(keepHeadingDeg)),
          pitchRad: degToRad(pitchDeg),
          rollRad: 0,
        },
        1.4,
      );
    } else if (toolName === "zoom_to_globe") {
      cancelActiveFlights();
      hasCenteredCorridorRef.current = false;
      centerOnCorridorIfNeeded();
    } else if (toolName === "enter_cockpit_view") {
      const targetEntity =
        (args.contact_id ? entities.find((e) => e.id === args.contact_id) : entities[0]) ?? null;
      if (targetEntity) {
        handleSelectCockpit(targetEntity);
      }
    } else if (toolName === "set_replay_speed" && typeof args.multiplier === "number") {
      setPlaybackSpeed(args.multiplier);
    } else if (toolName === "start_trail_cruise") {
      setIsTrailCruising(true);
      setIsTrailCruisePaused(false);
      setIsPlayingReplay(false);
    } else if (toolName === "stop_trail_cruise") {
      setIsTrailCruising(false);
      setIsTrailCruisePaused(false);
    } else if (toolName === "toggle_trail_cruise") {
      setIsTrailCruising((prev) => !prev);
    } else if (toolName === "pause_trail_cruise") {
      setIsTrailCruisePaused((prev) => !prev);
    } else if (toolName === "next_beat" && replayShots.length > 0) {
      setIsPlayingReplay(false);
      handleSeekShot(Math.min(replayShots.length - 1, currentShotIndex + 1));
    } else if (toolName === "prev_beat" && replayShots.length > 0) {
      setIsPlayingReplay(false);
      handleSeekShot(Math.max(0, currentShotIndex - 1));
    } else if (toolName === "play_replay" && replayShots.length > 0) {
      setIsTrailCruising(false);
      setIsPlayingReplay(true);
    } else if (toolName === "reset_north") {
      const pose = readCurrentCameraPoseRad();
      if (pose) {
        flySmoothToPose(
          {
            ...pose,
            headingRad: 0,
            pitchRad: degToRad(-42),
            rollRad: 0,
          },
          1.1,
        );
      }
    } else if (toolName === "open_missions") {
      setIsMissionsOpen(true);
    } else if (toolName === "open_street_level") {
      setStreetPanelInitialTab("auto");
      setIsStreetLevelOpen(true);
    } else if (toolName === "open_lodge_walk") {
      setStreetPanelInitialTab("lodge3d");
      setIsStreetLevelOpen(true);
    }
  }

  function handleLaunchMission(mission: FieldMission) {
    const viewer = viewerRef.current;
    const Cesium = cesiumRef.current;
    if (!viewer || !Cesium || viewer.isDestroyed()) return;

    setActiveMission(mission);
    const groundM = resolveGroundHeightFast(mission.camera.longitude, mission.camera.latitude);
    const aglM = Math.max(
      450,
      Math.min(
        2600,
        mission.camera.height > groundM ? mission.camera.height - groundM : mission.camera.height,
      ),
    );
    flySmoothToPose(
      {
        lng: mission.camera.longitude,
        lat: mission.camera.latitude,
        altM: groundM + aglM,
        headingRad: normalizeRadians(degToRad(mission.camera.heading)),
        pitchRad: degToRad(mission.camera.pitch),
        rollRad: 0,
      },
      1.6,
    );

    if (onSelectPreset) {
      onSelectPreset(mission.recommendedPreset);
    }

    // Connect to journey story: find nearest stop within ~60km and open its witness media
    const currentStory = dataRef.current.storyItems;
    let closestStop: JourneyStoryItem | null = null;
    let minD = Number.POSITIVE_INFINITY;
    for (const item of currentStory) {
      if (item.location) {
        const d = Math.hypot(
          item.location.lat - mission.camera.latitude,
          item.location.lng - mission.camera.longitude,
        );
        if (d < minD) {
          minD = d;
          closestStop = item;
        }
      }
    }
    if (closestStop && minD < 0.6) {
      setActiveWitnessStop(closestStop);
      setActiveBeatTitle(closestStop.title);
      onSelectStop?.(closestStop.id);
    }
  }

  function handleJumpCockpitAtLocation(lat: number, lng: number, heading: number) {
    const viewer = viewerRef.current;
    const Cesium = cesiumRef.current;
    if (!viewer || !Cesium || viewer.isDestroyed()) return;

    const groundHeight = resolveGroundHeightFast(lng, lat);
    const safeHeight = groundHeight + 25.0;
    flySmoothToPose(
      {
        lng,
        lat,
        altM: safeHeight,
        headingRad: normalizeRadians(degToRad(heading)),
        pitchRad: degToRad(-12),
        rollRad: 0,
      },
      1.2,
    );
  }

  function handleSyncBearing(compassAngle: number) {
    const viewer = viewerRef.current;
    const Cesium = cesiumRef.current;
    if (!viewer || !Cesium) return;

    viewer.camera.setView({
      orientation: {
        heading: Cesium.Math.toRadians(compassAngle),
        pitch: viewer.camera.pitch,
        roll: viewer.camera.roll,
      },
    });
  }

  return (
    <div
      className={`map-renderer-canvas${isZenMode ? " is-zen-mode" : ""}`}
      aria-label="Immersive 3D map"
      style={{ position: "relative", width: "100%", height: "100%", overflow: "hidden" }}
    >
      <div
        ref={host}
        className="cesium-viewport-container"
        style={{ position: "absolute", inset: 0, width: "100%", height: "100%", zIndex: 0 }}
      />
      {!isZenMode && (
        <>
          <TacticalHud
            camera={liveHudCamera ?? camera}
            preset={preset}
            isCockpitMode={activeCockpitEntityId !== null}
            activeEntityLabel={activeCockpitEntity?.context.label ?? activeCockpitEntity?.id ?? null}
            onExecuteVoiceTool={handleExecuteVoiceTool}
            onOpenMissions={() => setIsMissionsOpen(true)}
            onOpenStreetLevel={() => {
              setStreetPanelInitialTab("auto");
              setIsStreetLevelOpen(true);
            }}
            onOpenLodgeWalk={() => {
              setStreetPanelInitialTab("lodge3d");
              setIsStreetLevelOpen(true);
            }}
            onResetNorth={() => {
              const pose = readCurrentCameraPoseRad();
              if (!pose) return;
              flySmoothToPose(
                {
                  ...pose,
                  headingRad: 0,
                  pitchRad: degToRad(-42),
                  rollRad: 0,
                },
                1.1,
              );
            }}
          />
          <DetectionOverlay
            viewer={viewerRef.current}
            Cesium={cesiumRef.current}
            entities={activeCockpitEntity ? [activeCockpitEntity] : []}
            enabled={activeCockpitEntity !== null}
          />
          <ContactsDrawer
            entities={entities}
            centerPosition={
              (liveHudCamera ?? camera)
                ? { latitude: (liveHudCamera ?? camera)!.latitude, longitude: (liveHudCamera ?? camera)!.longitude }
                : null
            }
            forceClosed={isTrailCruising}
            activeCockpitEntityId={activeCockpitEntityId}
            onSelectCockpit={handleSelectCockpit}
            onFlyTo={handleFlyTo}
            onLogEncounter={onLogEncounter}
          />
          <SeasonalSplitSlider
            viewer={viewerRef.current}
            Cesium={cesiumRef.current}
            isActive={isSplitViewActive}
          />
          <WitnessMediaCard
            stop={activeWitnessStop}
            viewer={viewerRef.current}
            Cesium={cesiumRef.current}
            beatNumber={replayShots.length > 0 ? currentShotIndex + 1 : undefined}
            totalBeats={replayShots.length > 0 ? replayShots.length : undefined}
            isSettled={isCameraSettled}
            forceCollapsed={isTrailCruising}
            isEditMode={isEditMode}
            onSaveBeat={onSaveBeat}
            onClose={() => setActiveWitnessStop(null)}
            onResumeTour={() => {
              setIsPlayingReplay(true);
              if (currentShotIndex < replayShots.length - 1) {
                handleSeekShot(currentShotIndex + 1);
              }
            }}
            onStepBeat={
              replayShots.length > 1
                ? (delta) => {
                    setIsPlayingReplay(false);
                    handleSeekShot(
                      Math.max(0, Math.min(replayShots.length - 1, currentShotIndex + delta)),
                    );
                  }
                : undefined
            }
            onUserInteract={() => {
              // Pause auto-advance when user interacts with the embedded media card
              if (isPlayingReplay) {
                setIsPlayingReplay(false);
              }
            }}
          />
          <StreetLevelPanel
            currentLat={(liveHudCamera ?? camera)?.latitude ?? -1.58}
            currentLng={(liveHudCamera ?? camera)?.longitude ?? 35.03}
            isOpen={isStreetLevelOpen}
            initialTab={streetPanelInitialTab}
            onClose={() => setIsStreetLevelOpen(false)}
            onSyncBearing={handleSyncBearing}
            onJumpCockpitAtLocation={handleJumpCockpitAtLocation}
            caseId={caseId}
            expeditionId={activeMission?.id}
            activeBeatTitle={activeBeatTitle}
          />
          <FieldMissionsModal
            isOpen={isMissionsOpen}
            onClose={() => setIsMissionsOpen(false)}
            onLaunchMission={handleLaunchMission}
            currentLat={(liveHudCamera ?? camera)?.latitude}
            currentLng={(liveHudCamera ?? camera)?.longitude}
          />
          <TrailCruiseHud
            isTrailCruising={isTrailCruising}
            isPaused={isTrailCruisePaused}
            playbackSpeed={playbackSpeed}
            progressPercent={cruiseProgressPercent}
            perspective={cruisePerspective}
            telemetry={cruiseTelemetry}
            onPerspectiveChange={(mode) => setCruisePerspective(mode)}
            onTogglePause={() => setIsTrailCruisePaused((p) => !p)}
            onSpeedChange={(spd) => setPlaybackSpeed(spd)}
            onRestartCruise={() => {
              trailCruiseProgressRef.current = 0;
              restartCruiseSignalRef.current = true;
              lookTargetRef.current = { yawDeg: 0, pitchDeg: 0 };
              lookViewRef.current = { yawDeg: 0, pitchDeg: 0 };
              setCruiseProgressPercent(0);
              setIsTrailCruisePaused(false);
              updateProgressiveTrail(0, 180, undefined, true);
            }}
            onExitCruise={() => {
              setIsTrailCruising(false);
              setIsTrailCruisePaused(false);
            }}
          />
          {replayShots.length > 0 && !isTrailCruising && (
            <ReplayTimelineBar
              shots={replayShots}
              storyItems={storyItems}
              currentShotIndex={currentShotIndex}
              isPlaying={isPlayingReplay}
              playbackSpeed={playbackSpeed}
              isSplitViewActive={isSplitViewActive}
              activeBeatTitle={activeBeatTitle}
              isTrailCruising={isTrailCruising}
              onToggleTrailCruise={() => {
                setIsTrailCruising((prev) => {
                  const next = !prev;
                  if (next) {
                    setIsPlayingReplay(false);
                    setIsTrailCruisePaused(false);
                  }
                  return next;
                });
              }}
              onPlayPauseToggle={() => {
                if (isTrailCruising) {
                  setIsTrailCruising(false);
                  setIsTrailCruisePaused(false);
                }
                const next = !isPlayingReplay;
                setIsPlayingReplay(next);
                if (next) {
                  const startingFromBookend =
                    currentShotIndex === 0 || currentShotIndex >= replayShots.length - 1;
                  const startIdx =
                    currentShotIndex === 0 && replayShots.length > 1 && replayShots[0]?.kind === "overview"
                      ? 1
                      : currentShotIndex >= replayShots.length - 1
                      ? replayShots.length > 1 && replayShots[0]?.kind === "overview"
                        ? 1
                        : 0
                      : currentShotIndex;
                  handleSeekShot(startIdx, { resetTrailToStart: startingFromBookend });
                } else if (activeFlightOwnerRef.current === "story") {
                  activeFlightControllerRef.current = null;
                  activeFlightOwnerRef.current = null;
                  setIsCameraSettled(true);
                }
              }}
              onSeekShot={(idx) => {
                handleSeekShot(idx);
              }}
              onRestartFullStory={() => {
                setIsPlayingReplay(true);
                handleSeekShot(0, { resetTrailToStart: true });
              }}
              onSpeedChange={(spd) => setPlaybackSpeed(spd)}
              onToggleSplitView={() => setIsSplitViewActive((prev) => !prev)}
              onSelectStoryItem={handleSelectStoryItem}
            />
          )}
        </>
      )}
    </div>
  );
}
