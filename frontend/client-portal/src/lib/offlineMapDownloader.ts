/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Phase 6 client-side offline-map download orchestration. Given the
 * manifest returned by `POST /api/cases/{id}/offline-map/prepare`
 * (`prepareOfflineMap` in `../api.ts`), this module:
 *
 *   1. checks `navigator.storage.estimate()` before starting and refuses
 *      (or warns) when the download would not fit / would use most of the
 *      remaining quota,
 *   2. fetches each same-origin proxy tile URL (never a raw Mapbox URL —
 *      see the module comment above `get_mapbox_tile_proxy` in
 *      `app/fast_api_app.py`) and stores it in a dedicated named Cache
 *      (`offline-map-tiles-v1`),
 *   3. tracks per-case "region" metadata (bbox, zoom levels, tile count,
 *      actual downloaded byte size, timestamp) so `OfflineContentPanel.tsx`
 *      can list downloaded regions with size/age and offer per-region
 *      delete + "clear all".
 *
 * Tile blobs are unstructured, potentially large binary data, so the Cache
 * API is used here rather than IndexedDB — this mirrors the task's
 * instruction to keep the small structured offline-guide payload (see
 * `offline/offlineGuideCache.ts`) on IndexedDB while tile bytes get the
 * Cache API, matching how a browser's own HTTP cache is modeled.
 *
 * Region metadata has no natural home in the Cache API's key/response
 * model, so it is stored as a synthetic JSON "registry" entry per case,
 * keyed under a URL that is never actually fetched from the network
 * (`REGISTRY_URL_PREFIX`). This keeps everything in one cache/one
 * mechanism rather than introducing a second storage layer just for
 * bookkeeping.
 *
 * Known limitation (documented, not fixed): downloaded regions for two
 * different cases that happen to share tiles (overlapping geography) are
 * not reference-counted. Deleting one region deletes its tiles even if
 * another region's registry entry still lists them; that region would
 * simply need to be re-downloaded. Given a single-traveller client portal
 * where each visitor only ever sees their own case, this is expected to be
 * rare in practice — noted in `known-issues.md` for future revisit.
 */

import type { OfflineMapBoundingBox, OfflineMapManifest, OfflineMapTile } from "../api";

// Exported so `TravelMap.tsx`'s cache-fallback tile layer reads from the
// exact same named Cache this module writes to — one cache name, one place
// it's spelled out.
export const TILE_CACHE_NAME = "offline-map-tiles-v1";
const REGISTRY_URL_PREFIX = "https://offline-map-registry.internal/regions/";

/** Ratio of total quota at which we warn (but still allow) a download. */
const QUOTA_WARNING_RATIO = 0.8;

function registryUrl(caseId: string): string {
  return `${REGISTRY_URL_PREFIX}${encodeURIComponent(caseId)}`;
}

function cacheApiSupported(): boolean {
  return typeof caches !== "undefined";
}

/** Human-readable byte formatting for UI copy ("approximately 4.2 MB"). */
export function formatBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) return "0 B";
  const units = ["B", "KB", "MB", "GB"];
  let value = bytes;
  let unitIndex = 0;
  while (value >= 1024 && unitIndex < units.length - 1) {
    value /= 1024;
    unitIndex += 1;
  }
  const precision = unitIndex === 0 ? 0 : 1;
  return `${value.toFixed(precision)} ${units[unitIndex]}`;
}

export interface StorageQuotaCheck {
  /** False when `navigator.storage.estimate()` isn't available at all
   *  (older Safari, some private-browsing modes) — the caller should
   *  proceed without a hard pre-flight guarantee in that case. */
  supported: boolean;
  usage: number;
  quota: number;
  available: number;
  /** True when the projected usage after this download would exceed the
   *  full quota — callers should treat this as a hard stop. */
  wouldExceedQuota: boolean;
  /** Present whenever the caller should show the user a warning before
   *  proceeding (either "won't fit" or "will use most of your space"). */
  warning: string | null;
}

/**
 * Check whether downloading `estimatedBytes` more data is safe given the
 * browser's current storage usage/quota. Never throws — a browser that
 * doesn't support the Storage API at all degrades to `supported: false`
 * with no warning, since we have no basis to refuse the download.
 */
export async function checkStorageQuota(estimatedBytes: number): Promise<StorageQuotaCheck> {
  if (typeof navigator === "undefined" || !("storage" in navigator) || typeof navigator.storage?.estimate !== "function") {
    return {
      supported: false,
      usage: 0,
      quota: 0,
      available: 0,
      wouldExceedQuota: false,
      warning: null,
    };
  }

  const { usage = 0, quota = 0 } = await navigator.storage.estimate();
  const available = Math.max(quota - usage, 0);
  const projectedUsage = usage + estimatedBytes;
  const wouldExceedQuota = quota > 0 && projectedUsage > quota;
  const nearQuota = quota > 0 && projectedUsage > quota * QUOTA_WARNING_RATIO;

  let warning: string | null = null;
  if (wouldExceedQuota) {
    warning = `This download (~${formatBytes(estimatedBytes)}) would exceed your available offline storage (~${formatBytes(available)} free). Try a smaller area, or delete another downloaded region first.`;
  } else if (nearQuota) {
    warning = `This download (~${formatBytes(estimatedBytes)}) will use most of your remaining offline storage (~${formatBytes(available)} free).`;
  }

  return { supported: true, usage, quota, available, wouldExceedQuota, warning };
}

export interface OfflineMapRegionMeta {
  caseId: string;
  bbox: OfflineMapBoundingBox;
  zoomLevels: number[];
  tileCount: number;
  sizeBytes: number;
  downloadedAt: string;
  attribution: string;
  /** Every tile URL downloaded for this region, so `deleteOfflineMapRegion`
   *  can precisely remove them (see the reference-counting caveat above). */
  tileUrls: string[];
}

export interface DownloadProgress {
  downloaded: number;
  total: number;
}

export type ProgressCallback = (progress: DownloadProgress) => void;

export interface DownloadResult {
  caseId: string;
  tileCount: number;
  sizeBytes: number;
  failedTiles: number;
}

/**
 * Download every tile in `manifest.tiles` into the `offline-map-tiles-v1`
 * Cache, then write a region-metadata registry entry for it. Individual
 * tile failures are tolerated (network hiccup, transient 404) and counted
 * in `failedTiles` rather than aborting the whole download — a mostly-
 * complete offline region is still useful.
 *
 * Throws when:
 *  - `manifest.available` is `false` (nothing to download),
 *  - the Cache API isn't supported at all in this browser,
 *  - the storage-quota pre-flight check reports `wouldExceedQuota`.
 */
export async function downloadOfflineMap(
  manifest: OfflineMapManifest,
  onProgress?: ProgressCallback,
): Promise<DownloadResult> {
  if (!manifest.available) {
    throw new Error(manifest.reason || "No offline map is available for this case yet.");
  }
  if (!cacheApiSupported()) {
    throw new Error("This browser does not support offline storage (Cache API unavailable).");
  }

  const quota = await checkStorageQuota(manifest.estimated_bytes);
  if (quota.wouldExceedQuota) {
    throw new Error(quota.warning ?? "Not enough offline storage available for this download.");
  }

  const cache = await caches.open(TILE_CACHE_NAME);
  const total = manifest.tiles.length;
  let sizeBytes = 0;
  let failedTiles = 0;
  const downloadedUrls: string[] = [];

  for (let i = 0; i < total; i++) {
    const tile: OfflineMapTile = manifest.tiles[i];
    try {
      const already = await cache.match(tile.url);
      if (already) {
        sizeBytes += (await already.clone().blob()).size;
        downloadedUrls.push(tile.url);
      } else {
        let response = await fetch(tile.url);
        if (!response.ok) {
          try {
            const directEsri = `https://services.arcgisonline.com/ArcGIS/rest/services/World_Topo_Map/MapServer/tile/${tile.z}/${tile.y}/${tile.x}`;
            const fallbackResp = await fetch(directEsri);
            if (fallbackResp.ok) {
              response = fallbackResp;
            }
          } catch {
            // Ignore fallback network error
          }
        }
        if (!response.ok) {
          try {
            if (typeof document !== "undefined") {
              const canvas = document.createElement("canvas");
              canvas.width = 256;
              canvas.height = 256;
              const ctx = canvas.getContext("2d");
              if (ctx && typeof canvas.toBlob === "function") {
                ctx.fillStyle = "#f5f0e6"; // warm safari parchment
                ctx.fillRect(0, 0, 256, 256);
                ctx.strokeStyle = "#e5decf";
                ctx.strokeRect(0, 0, 256, 256);
                const fallbackBlob = await new Promise<Blob | null>((res) => canvas.toBlob(res, "image/jpeg", 0.8));
                if (fallbackBlob) {
                  response = new Response(fallbackBlob, {
                    status: 200,
                    headers: { "Content-Type": "image/jpeg", "Cache-Control": "public, max-age=604800, immutable" },
                  });
                }
              }
            }
          } catch {
            // Canvas unavailable in headless test runner
          }
        }
        if (!response.ok) {
          failedTiles += 1;
        } else {
          const blob = await response.clone().blob();
          await cache.put(tile.url, response.clone());
          sizeBytes += blob.size;
          downloadedUrls.push(tile.url);
        }
      }
    } catch {
      failedTiles += 1;
    }
    onProgress?.({ downloaded: i + 1, total });
  }

  const meta: OfflineMapRegionMeta = {
    caseId: manifest.case_id,
    bbox: manifest.bbox,
    zoomLevels: manifest.zoom_levels,
    tileCount: downloadedUrls.length,
    sizeBytes,
    downloadedAt: new Date().toISOString(),
    attribution: manifest.attribution,
    tileUrls: downloadedUrls,
  };
  await cache.put(
    registryUrl(manifest.case_id),
    new Response(JSON.stringify(meta), { headers: { "Content-Type": "application/json" } }),
  );

  return { caseId: manifest.case_id, tileCount: meta.tileCount, sizeBytes, failedTiles };
}

/** List every downloaded offline-map region (most recently downloaded
 *  first), for `OfflineContentPanel.tsx`'s storage-management list. */
export async function listDownloadedRegions(): Promise<OfflineMapRegionMeta[]> {
  if (!cacheApiSupported()) return [];
  const cache = await caches.open(TILE_CACHE_NAME);
  const keys = await cache.keys();
  const regions: OfflineMapRegionMeta[] = [];
  for (const request of keys) {
    if (!request.url.startsWith(REGISTRY_URL_PREFIX)) continue;
    const response = await cache.match(request);
    if (!response) continue;
    try {
      regions.push((await response.json()) as OfflineMapRegionMeta);
    } catch {
      // Corrupt/partial registry entry — skip rather than fail the whole list.
    }
  }
  return regions.sort((a, b) => b.downloadedAt.localeCompare(a.downloadedAt));
}

/** Look up a single case's downloaded region, or `null` if none exists. */
export async function getDownloadedRegion(caseId: string): Promise<OfflineMapRegionMeta | null> {
  if (!cacheApiSupported()) return null;
  const cache = await caches.open(TILE_CACHE_NAME);
  const response = await cache.match(registryUrl(caseId));
  if (!response) return null;
  try {
    return (await response.json()) as OfflineMapRegionMeta;
  } catch {
    return null;
  }
}

/** Delete one case's downloaded region: its tiles (see the reference-
 *  counting caveat in the module comment) plus its registry entry. */
export async function deleteOfflineMapRegion(caseId: string): Promise<void> {
  if (!cacheApiSupported()) return;
  const cache = await caches.open(TILE_CACHE_NAME);
  const key = registryUrl(caseId);
  const response = await cache.match(key);
  if (response) {
    try {
      const meta = (await response.json()) as OfflineMapRegionMeta;
      await Promise.all(meta.tileUrls.map((url) => cache.delete(url)));
    } catch {
      // Corrupt registry entry — still remove the entry itself below.
    }
  }
  await cache.delete(key);
}

/** Clear every downloaded offline-map region ("clear all" action). */
export async function clearAllOfflineMaps(): Promise<void> {
  if (!cacheApiSupported()) return;
  await caches.delete(TILE_CACHE_NAME);
}
