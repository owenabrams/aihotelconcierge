/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Cesium 3D Tiles 1.1 (`tileset.json`) mount helper for OpenGeoWorld exports.
 *
 * Supports optional EGM96 vertical datum correction via surface-normal matrix
 * translation so exported OpenGeoWorld 3D Tiles sit cleanly on ellipsoid or
 * terrain surfaces inside `CesiumRenderer.tsx`.
 */

import type { OpenGeoWorldLodgeScene } from "./openGeoWorldRegistry";

export interface CesiumViewerLike {
  scene: {
    primitives: {
      add: (primitive: unknown) => unknown;
      remove: (primitive: unknown) => boolean;
      contains?: (primitive: unknown) => boolean;
    };
  };
}

export interface CesiumModuleLike {
  Cartesian3: {
    fromDegrees: (lng: number, lat: number, height?: number) => unknown;
    normalize: (cartesian: unknown, result: unknown) => unknown;
    multiplyByScalar: (cartesian: unknown, scalar: number, result: unknown) => unknown;
  };
  Matrix4: {
    fromTranslation: (translation: unknown) => unknown;
  };
  Cesium3DTileset: {
    fromUrl: (
      url: string,
      options?: Record<string, unknown>,
    ) => Promise<{
      modelMatrix: unknown;
      readyPromise?: Promise<unknown>;
      isDestroyed?: () => boolean;
    }>;
  };
}

export interface MountedOpenGeoWorldTileset {
  sceneId: string;
  tileset: unknown;
  appliedOffsetM: number;
  unmount: () => void;
}

export async function mountOpenGeoWorldTileset(
  cesium: CesiumModuleLike | null | undefined,
  viewer: CesiumViewerLike | null | undefined,
  lodgeScene: OpenGeoWorldLodgeScene,
  options?: { overrideTilesetUrl?: string; heightOffsetM?: number },
): Promise<MountedOpenGeoWorldTileset | null> {
  const url = (options?.overrideTilesetUrl || lodgeScene.tilesetUrl || "").trim();
  if (!url || !cesium?.Cesium3DTileset || !viewer?.scene?.primitives) {
    return null;
  }

  const tileset = await cesium.Cesium3DTileset.fromUrl(url, {
    maximumScreenSpaceError: 8,
    skipLevelOfDetail: true,
  });

  const heightOffsetM =
    typeof options?.heightOffsetM === "number"
      ? options.heightOffsetM
      : lodgeScene.geoidOffsetM ?? 0;

  if (heightOffsetM !== 0 && cesium.Cartesian3 && cesium.Matrix4) {
    const surfaceOrigin = cesium.Cartesian3.fromDegrees(
      lodgeScene.longitude,
      lodgeScene.latitude,
      0,
    );
    const upNormal = cesium.Cartesian3.normalize(surfaceOrigin, {});
    const offsetVec = cesium.Cartesian3.multiplyByScalar(upNormal, heightOffsetM, {});
    tileset.modelMatrix = cesium.Matrix4.fromTranslation(offsetVec);
  }

  viewer.scene.primitives.add(tileset);

  return {
    sceneId: lodgeScene.id,
    tileset,
    appliedOffsetM: heightOffsetM,
    unmount: () => {
      try {
        viewer.scene.primitives.remove(tileset);
      } catch {
        // Ignore teardown races if viewer is already destroyed
      }
    },
  };
}
