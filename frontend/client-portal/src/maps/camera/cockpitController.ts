/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Tourist 1.8m AGL "Cockpit" / Human Eye-Level View Controller.
 *
 * Rides a contact (tourist, safari vehicle, ranger patrol) with real Google 3D
 * Tiles / terrain holding underneath all the way down. Heading vector locks to
 * course over ground with pitch held slightly down toward the trail.
 * Preserves active NVG / FLIR / CRT shaders.
 */

import type { EntityType } from "../entities/entityModel";
import {
  computeFirstPersonCockpitPose,
  computeThirdPersonChasePose,
  degToRad,
  easeAltitudeLift,
  easeLookAngles,
  normalizeRadians,
  shortestAngleDeltaRad,
  slewAngleRad,
} from "./journeyCameraMath";

type CesiumType = typeof import("cesium");

const COCKPIT_GROUND_PROBE_MS = 350;
const COCKPIT_HEADING_SLEW_DPS = 45;

export type CockpitOptions = {
  viewer: import("cesium").Viewer;
  Cesium: CesiumType;
  entity: import("cesium").Entity;
  entityType?: EntityType;
  headingDeg?: number | null;
  pitchDeg?: number;
  perspective?: "cockpit" | "chase";
  onExit?: () => void;
};

/**
 * Height above ground offset:
 * - 1.8m for human on foot (walk / scout)
 * - 2.4m for open-roof Land Cruiser hatch (safari vehicle)
 * - 1.6m for bicycle
 * - 1.5m for river raft / boat
 * - 50m for hot-air balloon aerial basket perspective
 */
export function getEyeLevelOffsetM(type?: EntityType): number {
  switch (type) {
    case "person":
      return 1.8;
    case "safari_vehicle":
      return 2.4; // Standing in open safari roof hatch
    case "bicycle":
      return 1.6;
    case "boat":
      return 1.8;
    case "balloon":
      return 50.0; // Aerial observation basket / patrol aircraft
    default:
      return 1.8;
  }
}

/**
 * Topographic baseline altitudes for authentic terrain holding when tiles are streaming.
 * Prevents camera from dipping into mountain bedrock or sea-level voids.
 */
export function getTopographicBaseline(latDeg: number, lngDeg: number): number {
  // Nepal Himalayas (Rasuwagadhi / Timure / Syafrubesi / Trishuli)
  if (latDeg > 20 && lngDeg > 75) {
    if (latDeg > 28.2) return 2650; // Kerung border gorge
    if (latDeg > 28.1) return 1950; // Timure & Syafrubesi
    return 1450; // Trishuli lower canyon
  }
  // East Africa (Uganda & Tanzania)
  if (lngDeg > 28 && lngDeg < 38 && Math.abs(latDeg) < 5) {
    // Rwenzori Mountains of the Moon (Mount Stanley, Margherita Peak, Bujuku, Elena)
    if (latDeg >= 0.30 && latDeg <= 0.45 && lngDeg >= 29.80 && lngDeg <= 30.10) {
      if (lngDeg < 29.875) return 4900; // Mount Stanley & Margherita Peak summit ridge (5,109m)
      if (lngDeg < 29.882) return 4450; // Elena Glacier & high camp (4,541m)
      if (lngDeg < 29.900) return 3920; // Lake Bujuku & Bujuku Hut (3,962m)
      if (lngDeg < 29.930) return 3480; // John Matte Hut & Lower Bigo Bog (3,505m)
      if (lngDeg < 29.970) return 2620; // Nyabitaba Hut & bamboo ridge (2,651m)
      if (lngDeg < 29.995) return 2020; // Kurt Shafer Bridge & montane forest (2,050m)
      return 1620; // Nyakalengija RMS Base (1,615m)
    }
    // Mount Elgon & Sipi Falls (Mbale 1,140m -> Sipi 1,775m -> Wagagai 4,321m)
    if (latDeg >= 0.95 && latDeg <= 1.50 && lngDeg >= 34.10 && lngDeg <= 34.70) {
      if (lngDeg >= 34.52 && latDeg >= 1.08 && latDeg <= 1.20) return 4280;
      if (lngDeg >= 34.47) return 3520;
      if (lngDeg >= 34.39) return 2100;
      if (latDeg >= 1.28) return 1775;
      return 1200;
    }
    // Upper Victoria Nile / Jinja Gorge
    if (latDeg >= 0.35 && latDeg <= 0.85 && lngDeg >= 32.85 && lngDeg <= 33.40) {
      return 1135;
    }
    // Uganda Bwindi Impenetrable Ridge
    if (latDeg < -0.85 && latDeg > -1.3 && lngDeg < 29.8) {
      return 2180; // Bwindi montane rainforest
    }
    // Lake Bunyonyi
    if (latDeg < -1.2 && latDeg > -1.4 && lngDeg > 29.8 && lngDeg < 30.1) {
      return 1960;
    }
    // Queen Elizabeth / Kazinga Channel
    if (latDeg > -0.35 && latDeg < 0.05 && lngDeg > 29.8 && lngDeg < 30.1) {
      return 940;
    }
    // Queen Elizabeth Ishasha Sector
    if (latDeg > -0.75 && latDeg < -0.4 && lngDeg > 29.6 && lngDeg < 29.9) {
      return 1020;
    }
    // Lake Mburo
    if (latDeg > -0.8 && latDeg < -0.4 && lngDeg > 30.7 && lngDeg < 31.2) {
      return 1280;
    }
    // Ngorongoro Crater floor
    if (latDeg < -3.0 && latDeg > -3.35 && lngDeg > 35.3 && lngDeg < 35.7) {
      return 1720;
    }
    // Central Serengeti (Seronera)
    if (latDeg < -2.1 && latDeg > -2.6 && lngDeg > 34.6 && lngDeg < 35.1) {
      return 1520;
    }
    // Northern Serengeti (Mara River / Kogatende)
    if (latDeg < -1.4 && latDeg > -1.75 && lngDeg > 34.8 && lngDeg < 35.2) {
      return 1430;
    }
    // Arusha / Meru foothills
    if (latDeg < -3.2 && latDeg > -3.5 && lngDeg > 36.5 && lngDeg < 37.0) {
      return 1400;
    }
    return 1200;
  }
  return 0;
}

/**
 * Resolve safe ground elevation with throttled 3D-Tiles probing so the render loop
 * never stalls performing synchronous height raycasts every frame.
 */
function sampleFastGroundHeight(
  scene: import("cesium").Scene,
  Cesium: CesiumType,
  carto: import("cesium").Cartographic,
): { groundM: number; baselineM: number } {
  const latDeg = Cesium.Math.toDegrees(carto.latitude);
  const lngDeg = Cesium.Math.toDegrees(carto.longitude);
  const baselineM = getTopographicBaseline(latDeg, lngDeg);
  const globeHeight = scene.globe?.getHeight(carto);
  const groundM =
    globeHeight != null && Number.isFinite(globeHeight) && globeHeight >= baselineM * 0.8
      ? globeHeight
      : baselineM;
  return { groundM, baselineM };
}

function probeMeshFloorM(
  scene: import("cesium").Scene,
  Cesium: CesiumType,
  pos: import("cesium").Cartesian3,
  baselineM: number,
): number | null {
  if (!scene.clampToHeightSupported) return null;
  try {
    const clamped = scene.clampToHeight(pos);
    if (clamped) {
      const clampedCarto = Cesium.Cartographic.fromCartesian(clamped);
      if (Number.isFinite(clampedCarto.height) && clampedCarto.height > baselineM * 0.5) {
        return clampedCarto.height;
      }
    }
  } catch {
    // Clamp failure fallback to globe/baseline floor
  }
  return null;
}

/**
 * Start riding an entity at stabilized human eye level (or 3rd-person chase perspective).
 * Runs in lockstep with `viewer.scene.preRender`, uses rate-limited heading slew,
 * hard-floor rate-limited vertical lift easing, and smooth relative look-around.
 */
export function startCockpitRide(options: CockpitOptions): () => void {
  const {
    viewer,
    Cesium,
    entity,
    entityType,
    pitchDeg = -2.0,
    perspective = "cockpit",
  } = options;
  const heightOffsetM = getEyeLevelOffsetM(entityType);
  const minSafetyClearanceM = Math.max(1.2, heightOffsetM * 0.65);
  const maxLiftRateMps = entityType === "balloon" ? 18 : 4.5;
  const scene = viewer.scene;

  const sscc = scene.screenSpaceCameraController;
  const prevInertiaZoom = sscc.inertiaZoom;
  sscc.inertiaZoom = 0;

  let targetHeadingRad = normalizeRadians(degToRad(options.headingDeg ?? 0));
  let smoothedHeadingRad = targetHeadingRad;
  let smoothedAltM: number | null = null;
  let cachedFloorM: number | null = null;
  let lastProbeMs = 0;
  let lastFrameMs = performance.now();
  let lastPosCartesian: import("cesium").Cartesian3 | null = null;
  let isFlyingIn = true;
  let disposed = false;

  const lookTarget = { yawDeg: 0, pitchDeg: 0 };
  let lookView = { yawDeg: 0, pitchDeg: 0 };

  const onKeyDown = (event: KeyboardEvent) => {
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
      lookTarget.yawDeg = Math.max(-85, lookTarget.yawDeg - 8);
    } else if (event.key === "ArrowRight") {
      event.preventDefault();
      lookTarget.yawDeg = Math.min(85, lookTarget.yawDeg + 8);
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      lookTarget.pitchDeg = Math.min(20, lookTarget.pitchDeg + 5);
    } else if (event.key === "ArrowDown") {
      event.preventDefault();
      lookTarget.pitchDeg = Math.max(-28, lookTarget.pitchDeg - 5);
    } else if (event.code === "KeyR") {
      lookTarget.yawDeg = 0;
      lookTarget.pitchDeg = 0;
    }
  };
  window.addEventListener("keydown", onKeyDown);

  const initialTime = viewer.clock.currentTime;
  const initialPos = entity.position?.getValue(initialTime);

  if (initialPos) {
    const carto = Cesium.Cartographic.fromCartesian(initialPos);
    const { groundM, baselineM } = sampleFastGroundHeight(scene, Cesium, carto);
    const probed = probeMeshFloorM(scene, Cesium, initialPos, baselineM);
    cachedFloorM = probed ?? groundM;
    lastProbeMs = performance.now();
    smoothedAltM = cachedFloorM + heightOffsetM;

    const lngDeg = Cesium.Math.toDegrees(carto.longitude);
    const latDeg = Cesium.Math.toDegrees(carto.latitude);
    const entryPose =
      perspective === "chase"
        ? computeThirdPersonChasePose({
            craftLng: lngDeg,
            craftLat: latDeg,
            craftAltM: smoothedAltM,
            headingRad: smoothedHeadingRad,
            turnRateRadPerSec: 0,
            standoffDistM: entityType === "balloon" ? 280 : 55,
            heightAboveCraftM: entityType === "balloon" ? 95 : 18,
            pitchDeg: -18,
          })
        : computeFirstPersonCockpitPose({
            craftLng: lngDeg,
            craftLat: latDeg,
            craftAltM: smoothedAltM,
            headingRad: smoothedHeadingRad,
            forwardOffsetM: 2.0,
            basePitchDeg: pitchDeg,
          });

    viewer.camera.flyTo({
      destination: Cesium.Cartesian3.fromDegrees(entryPose.lng, entryPose.lat, entryPose.altM),
      orientation: {
        heading: entryPose.headingRad,
        pitch: entryPose.pitchRad,
        roll: entryPose.rollRad ?? 0.0,
      },
      duration: 1.6,
      complete: () => {
        if (!disposed) {
          isFlyingIn = false;
          lastFrameMs = performance.now();
        }
      },
    });
  } else {
    isFlyingIn = false;
  }

  const removePreRenderListener = scene.preRender.addEventListener(() => {
    if (disposed || isFlyingIn || viewer.isDestroyed()) return;

    const nowMs = performance.now();
    const dtMs = Math.min(80, Math.max(1, nowMs - lastFrameMs));
    const dtSec = dtMs / 1000;
    lastFrameMs = nowMs;

    const time = viewer.clock.currentTime;
    const pos = entity.position?.getValue(time);
    if (!pos) return;

    // Derive target course heading from movement vector
    if (lastPosCartesian) {
      const p1 = Cesium.Cartographic.fromCartesian(lastPosCartesian);
      const p2 = Cesium.Cartographic.fromCartesian(pos);
      const dLng = (p2.longitude - p1.longitude) * Math.cos(p1.latitude);
      const dLat = p2.latitude - p1.latitude;
      if (Math.hypot(dLng, dLat) > 1e-7) {
        targetHeadingRad = normalizeRadians(Math.atan2(dLng, dLat));
      }
    }
    lastPosCartesian = Cesium.Cartesian3.clone(pos, lastPosCartesian ?? undefined);

    const prevHeadingRad = smoothedHeadingRad;
    smoothedHeadingRad = slewAngleRad(
      smoothedHeadingRad,
      targetHeadingRad,
      degToRad(COCKPIT_HEADING_SLEW_DPS) * dtSec,
    );
    const turnRateRadPerSec = shortestAngleDeltaRad(prevHeadingRad, smoothedHeadingRad) / dtSec;

    const carto = Cesium.Cartographic.fromCartesian(pos);
    const { groundM, baselineM } = sampleFastGroundHeight(scene, Cesium, carto);

    if (nowMs - lastProbeMs >= COCKPIT_GROUND_PROBE_MS || cachedFloorM === null) {
      lastProbeMs = nowMs;
      const probed = probeMeshFloorM(scene, Cesium, pos, baselineM);
      cachedFloorM = probed ?? groundM;
    }

    const effectiveFloorM = Math.max(groundM, cachedFloorM ?? groundM);
    smoothedAltM = easeAltitudeLift(
      smoothedAltM,
      effectiveFloorM,
      heightOffsetM,
      minSafetyClearanceM,
      maxLiftRateMps,
      dtSec,
    );

    lookView = easeLookAngles(lookView, lookTarget, dtMs, 60);

    const lngDeg = Cesium.Math.toDegrees(carto.longitude);
    const latDeg = Cesium.Math.toDegrees(carto.latitude);

    const pose =
      perspective === "chase"
        ? computeThirdPersonChasePose({
            craftLng: lngDeg,
            craftLat: latDeg,
            craftAltM: smoothedAltM,
            headingRad: smoothedHeadingRad,
            turnRateRadPerSec,
            standoffDistM: entityType === "balloon" ? 280 : 55,
            heightAboveCraftM: entityType === "balloon" ? 95 : 18,
            pitchDeg: -18,
          })
        : computeFirstPersonCockpitPose({
            craftLng: lngDeg,
            craftLat: latDeg,
            craftAltM: smoothedAltM,
            headingRad: smoothedHeadingRad,
            lookYawDeg: lookView.yawDeg,
            lookPitchDeg: lookView.pitchDeg,
            forwardOffsetM: 2.0,
            basePitchDeg: pitchDeg,
          });

    viewer.camera.setView({
      destination: Cesium.Cartesian3.fromDegrees(pose.lng, pose.lat, pose.altM),
      orientation: {
        heading: pose.headingRad,
        pitch: pose.pitchRad,
        roll: pose.rollRad ?? 0.0,
      },
    });
  });

  return () => {
    disposed = true;
    removePreRenderListener();
    window.removeEventListener("keydown", onKeyDown);
    if (!viewer.isDestroyed()) {
      scene.screenSpaceCameraController.inertiaZoom = prevInertiaZoom;
    }
    options.onExit?.();
  };
}
