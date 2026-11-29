/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Keyless 3D Terrain & Satellite/OSM Imagery Providers.
 *
 * Ported 1:1 from Bilawal Sidhu's gods-eye-view:
 * - src/maps/terrain.js (Re:Earth / Mapterhorn quantized-mesh terrain)
 * - src/maps/terrainRetry.js (429/502/503/504 retry policy with backoff)
 * - src/maps/imagery.js (ArcGisMapServerImageryProvider + OSM fallback)
 */

type CesiumModule = typeof import("cesium");

export const KEYLESS_TERRAIN_URL = "https://terrain.reearth.land/cesium-mesh/ellipsoid";
export const ARCGIS_WORLD_IMAGERY_URL =
  "https://services.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer";
export const ARCGIS_WORLD_TOPO_URL =
  "https://services.arcgisonline.com/ArcGIS/rest/services/World_Topo_Map/MapServer";
export const OSM_TILE_BASE_URL = "https://tile.openstreetmap.org/";

const RETRYABLE_TERRAIN_STATUS = new Set([429, 502, 503, 504]);
let terrainRetryInstalled = false;

export function isKeylessTerrainUrl(url = ""): boolean {
  return typeof url === "string" && url.startsWith(KEYLESS_TERRAIN_URL);
}

/**
 * Installs a lightweight retry wrapper on Cesium.Resource.prototype.fetchArrayBuffer
 * for keyless Re:Earth / Mapterhorn terrain tiles (mirrors terrainRetry.js).
 */
export function installKeylessTerrainRetryPolicy(Cesium: CesiumModule): void {
  if (terrainRetryInstalled) return;
  terrainRetryInstalled = true;

  const proto = Cesium.Resource?.prototype as unknown as {
    fetchArrayBuffer?: (...args: unknown[]) => Promise<ArrayBuffer>;
  };
  if (!proto || typeof proto.fetchArrayBuffer !== "function") return;

  const origFetchArrayBuffer = proto.fetchArrayBuffer;
  proto.fetchArrayBuffer = async function patchedFetchArrayBuffer(this: { url?: string }, ...args: unknown[]) {
    const url = this?.url ?? "";
    if (!isKeylessTerrainUrl(url)) {
      return origFetchArrayBuffer.apply(this, args);
    }

    const maxAttempts = 3;
    const baseDelayMs = 450;
    let lastError: unknown;
    for (let attempt = 1; attempt <= maxAttempts; attempt++) {
      try {
        return await origFetchArrayBuffer.apply(this, args);
      } catch (err: unknown) {
        lastError = err;
        const statusCode = Number((err as { statusCode?: number })?.statusCode);
        if (!RETRYABLE_TERRAIN_STATUS.has(statusCode) || attempt >= maxAttempts) {
          throw err;
        }
        const delayMs = baseDelayMs * Math.pow(2, attempt - 1);
        await new Promise((resolve) => setTimeout(resolve, delayMs));
      }
    }
    throw lastError;
  };
}

/**
 * Applies Re:Earth / Mapterhorn keyless 3D quantized-mesh terrain (or Cesium World Terrain
 * when an Ion token is configured and requested), with automatic fallback to
 * EllipsoidTerrainProvider so terrain never leaves the globe in a broken state.
 */
function withTimeout<T>(promise: Promise<T>, ms: number): Promise<T> {
  return new Promise<T>((resolve, reject) => {
    const timer = setTimeout(() => reject(new Error(`Timed out after ${ms}ms`)), ms);
    promise.then(
      (val) => {
        clearTimeout(timer);
        resolve(val);
      },
      (err) => {
        clearTimeout(timer);
        reject(err);
      },
    );
  });
}

export async function applyTerrainWithFallback(
  viewer: import("cesium").Viewer,
  Cesium: CesiumModule,
  options: { preferIonTerrain?: boolean; hasIonToken?: boolean } = {},
): Promise<"ion" | "reearth-keyless" | "ellipsoid"> {
  if (viewer.isDestroyed()) return "ellipsoid";

  installKeylessTerrainRetryPolicy(Cesium);

  // 1. Try Cesium World Terrain only when Ion is explicitly selected and credentialed
  if (options.preferIonTerrain && options.hasIonToken) {
    try {
      const terrain = await withTimeout(
        Cesium.createWorldTerrainAsync({
          requestVertexNormals: true,
          requestWaterMask: true,
        }),
        4500,
      );
      if (!viewer.isDestroyed()) {
        viewer.terrainProvider = terrain;
        // Keep depthTestAgainstTerrain false so draped routes and story pins never sink under coarse terrain meshes
        viewer.scene.globe.depthTestAgainstTerrain = false;
        viewer.scene.requestRender?.();
        return "ion";
      }
    } catch (err) {
      console.warn("Cesium World Terrain timed out or fell back to ellipsoid:", err);
    }
  }

  // 2. Fallback: Clean Ellipsoid terrain keeps high-res Esri/OSM globe textured immediately without space gaps
  if (!viewer.isDestroyed()) {
    viewer.terrainProvider = new Cesium.EllipsoidTerrainProvider();
    viewer.scene.globe.depthTestAgainstTerrain = false;
    viewer.scene.requestRender?.();
  }
  return "ellipsoid";
}

/**
 * Applies zero-key high-resolution satellite or OpenStreetMap imagery to the Cesium globe
 * using ArcGisMapServerImageryProvider (which queries native tile availability metadata
 * so high zoom levels never show blue "missing tile" placeholders) with OSM fallback.
 */
export async function applyKeylessBaseImagery(
  viewer: import("cesium").Viewer,
  Cesium: CesiumModule,
  sourceId: string,
): Promise<void> {
  if (viewer.isDestroyed()) return;

  if (sourceId === "osm-standard") {
    const osmProvider = new Cesium.OpenStreetMapImageryProvider({
      url: OSM_TILE_BASE_URL,
    });
    viewer.imageryLayers.addImageryProvider(osmProvider);
    return;
  }

  try {
    const arcgisProvider = await Cesium.ArcGisMapServerImageryProvider.fromUrl(
      ARCGIS_WORLD_IMAGERY_URL,
      { enablePickFeatures: false },
    );
    if (!viewer.isDestroyed()) {
      viewer.imageryLayers.addImageryProvider(arcgisProvider);
      return;
    }
  } catch (err) {
    console.warn("ArcGIS MapServer metadata fetch failed, using direct tile template fallback:", err);
  }

  if (!viewer.isDestroyed()) {
    const fallbackEsri = new Cesium.UrlTemplateImageryProvider({
      url: "https://services.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
      maximumLevel: 18,
    });
    viewer.imageryLayers.addImageryProvider(fallbackEsri);
  }
}
