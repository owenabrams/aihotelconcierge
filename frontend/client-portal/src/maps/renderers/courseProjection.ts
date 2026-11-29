/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * World-stable course projection for map contacts.
 *
 * Contacts (tourists, safari vehicles, collared wildlife) point along their
 * true real-world heading at every camera angle — tracked or not, looking
 * straight down (nadir) or across the horizon — via per-frame screen-space
 * course projection. Prevents spinning and viewport-locking.
 */

type CesiumType = typeof import("cesium");

/**
 * Compute the screen-space rotation angle (in radians) for a billboard such
 * that it points in its true East-North-Up compass course over ground.
 *
 * @param position - The Cartesian3 position of the entity in world space.
 * @param headingDeg - The true course over ground in degrees (0 = North, 90 = East).
 * @param scene - The active Cesium.Scene.
 * @param Cesium - The Cesium module instance.
 * @returns Screen-space rotation angle in radians, or null if off-screen/behind camera.
 */
export function computeWorldStableScreenAngle(
  position: import("cesium").Cartesian3,
  headingDeg: number,
  scene: import("cesium").Scene,
  Cesium: CesiumType,
): number | null {
  // 1. Build local East-North-Up coordinate matrix at entity position
  const enuTransform = Cesium.Transforms.eastNorthUpToFixedFrame(position);

  // 2. Rotate around the local Up axis by heading (Cesium is counter-clockwise, compass is clockwise)
  const headingRad = Cesium.Math.toRadians(headingDeg);
  const rotationZ = Cesium.Matrix3.fromRotationZ(-headingRad);
  const modelMatrix = Cesium.Matrix4.multiplyByMatrix3(
    enuTransform,
    rotationZ,
    new Cesium.Matrix4(),
  );

  // 3. Take base point and a forward point (30 meters along heading in world space)
  const forwardLocal = new Cesium.Cartesian3(0, 30, 0);
  const forwardWorld = Cesium.Matrix4.multiplyByPoint(
    modelMatrix,
    forwardLocal,
    new Cesium.Cartesian3(),
  );

  // 4. Project both positions to screen coordinates
  const p1 = Cesium.SceneTransforms.worldToWindowCoordinates(scene, position);
  const p2 = Cesium.SceneTransforms.worldToWindowCoordinates(scene, forwardWorld);

  if (!p1 || !p2) {
    return null;
  }

  // 5. Calculate screen-space angle relative to screen up (-Y direction)
  const dx = p2.x - p1.x;
  const dy = p2.y - p1.y;

  // If projection collapsed to a point (e.g. view directly along normal), keep neutral
  if (Math.abs(dx) < 1e-4 && Math.abs(dy) < 1e-4) {
    return 0;
  }

  // Angle from screen up vector (0, -1)
  const screenAngle = Math.atan2(dy, dx) - Math.PI / 2;
  return -screenAngle;
}

/**
 * Apply world-stable course projection to an entity billboard.
 */
export function updateEntityWorldStableHeading(
  entity: import("cesium").Entity,
  headingDeg: number | null | undefined,
  scene: import("cesium").Scene,
  Cesium: CesiumType,
): void {
  if (headingDeg == null || !entity.billboard) return;

  const now = Cesium.JulianDate.now();
  const position = entity.position?.getValue(now);
  if (!position) return;

  const angle = computeWorldStableScreenAngle(position, headingDeg, scene, Cesium);
  if (angle !== null) {
    entity.billboard.rotation = new Cesium.ConstantProperty(angle);
  }
}
