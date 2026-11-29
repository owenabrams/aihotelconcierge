/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Honest ground clamping for Google 3D Tiles and terrain.
 *
 * Ensures entities sit on the real ground/terrain surface instead of floating
 * or clipping into mountains, kopjes, or photorealistic trees.
 */

import { getTopographicBaseline } from "../camera/cockpitController";

type CesiumType = typeof import("cesium");

/**
 * Clamp a world Cartesian3 coordinate to the real ground surface.
 * Prioritizes 3D Tiles geometry (`scene.clampToHeight`) when present,
 * falling back to the globe ellipsoid height.
 */
export function clampCartesianToGround(
  scene: import("cesium").Scene,
  position: import("cesium").Cartesian3,
  Cesium: CesiumType,
  heightOffsetM: number = 0,
): import("cesium").Cartesian3 {
  const carto = Cesium.Cartographic.fromCartesian(position);
  const latDeg = Cesium.Math.toDegrees(carto.latitude);
  const lngDeg = Cesium.Math.toDegrees(carto.longitude);
  const baseline = getTopographicBaseline(latDeg, lngDeg);

  // 1. Try scene.clampToHeight (clamps to 3D tilesets, buildings, and bathymetry)
  if (scene.clampToHeightSupported) {
    const clamped = scene.clampToHeight(position);
    if (clamped) {
      const clampedCarto = Cesium.Cartographic.fromCartesian(clamped);
      if (clampedCarto.height && clampedCarto.height > baseline * 0.6) {
        if (heightOffsetM !== 0) {
          return Cesium.Cartesian3.fromRadians(
            carto.longitude,
            carto.latitude,
            clampedCarto.height + heightOffsetM,
          );
        }
        return clamped;
      }
    }
  }

  // 2. Fallback to globe elevation with regional topographic minimum
  const rawGlobeHeight = scene.globe?.getHeight(carto);
  const safeHeight = rawGlobeHeight && rawGlobeHeight > baseline * 0.7 ? rawGlobeHeight : baseline;
  return Cesium.Cartesian3.fromRadians(
    carto.longitude,
    carto.latitude,
    safeHeight + heightOffsetM,
  );
}

/**
 * Clamp longitude/latitude degrees to real ground Cartesian3 with an optional offset.
 */
export function clampCoordinatesToGround(
  scene: import("cesium").Scene,
  Cesium: CesiumType,
  longitudeDeg: number,
  latitudeDeg: number,
  heightOffsetM: number = 0,
): import("cesium").Cartesian3 {
  const initial = Cesium.Cartesian3.fromDegrees(longitudeDeg, latitudeDeg, 0);
  return clampCartesianToGround(scene, initial, Cesium, heightOffsetM);
}
