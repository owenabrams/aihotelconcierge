/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Unit tests for `lib/offlineMapDownloader.ts` — the Phase 6 offline-map
 * tile download orchestration. No real browser Cache API or Storage API
 * exists under Vitest's `node` environment (see `vitest.config.ts`'s
 * module docstring), so this file installs minimal in-memory fakes for
 * `global.caches` (a `Map`-backed `CacheStorage`/`Cache`), `navigator`
 * (storage.estimate), and `global.fetch`, scoped to this file only via
 * `beforeEach`/`afterEach` so it never leaks into `offlineGuideCache`'s
 * IndexedDB-only tests in the same `vitest run`.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { OfflineMapManifest } from "../../api";
import {
  checkStorageQuota,
  clearAllOfflineMaps,
  deleteOfflineMapRegion,
  downloadOfflineMap,
  formatBytes,
  getDownloadedRegion,
  listDownloadedRegions,
} from "../offlineMapDownloader";

// ---------------------------------------------------------------------------
// Minimal in-memory fake of the Cache API (Map-backed, just enough surface
// for offlineMapDownloader.ts: match/put/delete/keys on named caches).
// ---------------------------------------------------------------------------

class FakeCache {
  private store = new Map<string, Response>();

  async match(request: string | Request): Promise<Response | undefined> {
    const url = typeof request === "string" ? request : request.url;
    const response = this.store.get(url);
    return response ? response.clone() : undefined;
  }

  async put(request: string | Request, response: Response): Promise<void> {
    const url = typeof request === "string" ? request : request.url;
    this.store.set(url, response.clone());
  }

  async delete(request: string | Request): Promise<boolean> {
    const url = typeof request === "string" ? request : request.url;
    return this.store.delete(url);
  }

  async keys(): Promise<Request[]> {
    // Production code (listDownloadedRegions) only ever reads `.url` off the
    // objects returned here. Node's native `Request` constructor requires an
    // absolute URL and throws on the relative tile-URL strings we store
    // (e.g. "/api/map-tile/mapbox/8/100/100"), unlike a real browser Cache
    // API which accepts relative URLs fine. Return lightweight `{ url }`
    // stand-ins instead of constructing real `Request` instances so the fake
    // matches real Cache API behavior for this test's purposes.
    return [...this.store.keys()].map((url) => ({ url }) as Request);
  }
}

class FakeCacheStorage {
  private caches = new Map<string, FakeCache>();

  async open(name: string): Promise<FakeCache> {
    if (!this.caches.has(name)) this.caches.set(name, new FakeCache());
    return this.caches.get(name)!;
  }

  async delete(name: string): Promise<boolean> {
    return this.caches.delete(name);
  }
}

let fakeCaches: FakeCacheStorage;
let storageEstimate: { usage: number; quota: number };

function tileUrl(z: number, x: number, y: number): string {
  return `/api/map-tile/mapbox/${z}/${x}/${y}`;
}

function fakeManifest(overrides: Partial<OfflineMapManifest & { available: true }> = {}): OfflineMapManifest {
  return {
    available: true,
    case_id: "case-1",
    bbox: { min_lat: -3, min_lng: 34, max_lat: -2, max_lng: 35 },
    zoom_levels: [8, 9, 10],
    capped: false,
    tile_count: 3,
    estimated_bytes: 3 * 25_000,
    attribution: "Mapbox / OpenStreetMap contributors",
    tiles: [
      { z: 8, x: 100, y: 100, url: tileUrl(8, 100, 100) },
      { z: 9, x: 200, y: 200, url: tileUrl(9, 200, 200) },
      { z: 10, x: 300, y: 300, url: tileUrl(10, 300, 300) },
    ],
    ...overrides,
  } as OfflineMapManifest;
}

beforeEach(() => {
  fakeCaches = new FakeCacheStorage();
  vi.stubGlobal("caches", fakeCaches);

  storageEstimate = { usage: 0, quota: 100_000_000 };
  vi.stubGlobal("navigator", {
    storage: {
      estimate: async () => ({ ...storageEstimate }),
    },
  });

  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: string | URL) => {
      const url = String(input);
      return new Response(new Blob([`tile-bytes-${url}`]), { status: 200 });
    }),
  );
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("formatBytes", () => {
  it("formats bytes, KB, MB, GB with sensible precision", () => {
    expect(formatBytes(0)).toBe("0 B");
    expect(formatBytes(512)).toBe("512 B");
    expect(formatBytes(2048)).toBe("2.0 KB");
    expect(formatBytes(5 * 1024 * 1024)).toBe("5.0 MB");
  });
});

describe("checkStorageQuota", () => {
  it("reports supported:false when navigator.storage.estimate is unavailable", async () => {
    vi.stubGlobal("navigator", {});
    const result = await checkStorageQuota(1000);
    expect(result.supported).toBe(false);
    expect(result.wouldExceedQuota).toBe(false);
    expect(result.warning).toBeNull();
  });

  it("returns no warning when the download comfortably fits", async () => {
    storageEstimate = { usage: 1000, quota: 100_000_000 };
    const result = await checkStorageQuota(1000);
    expect(result.supported).toBe(true);
    expect(result.wouldExceedQuota).toBe(false);
    expect(result.warning).toBeNull();
  });

  it("warns (but does not block) when the download would use most of the quota", async () => {
    storageEstimate = { usage: 0, quota: 1000 };
    const result = await checkStorageQuota(900); // 90% > 80% warning threshold
    expect(result.wouldExceedQuota).toBe(false);
    expect(result.warning).toContain("most of your remaining offline storage");
  });

  it("flags wouldExceedQuota when the download would not fit at all", async () => {
    storageEstimate = { usage: 900, quota: 1000 };
    const result = await checkStorageQuota(500);
    expect(result.wouldExceedQuota).toBe(true);
    expect(result.warning).toContain("exceed your available offline storage");
  });
});

describe("downloadOfflineMap", () => {
  it("throws when the manifest reports no route available", async () => {
    await expect(
      downloadOfflineMap({ available: false, reason: "No route available yet for this case." }),
    ).rejects.toThrow("No route available yet");
  });

  it("throws when the storage-quota pre-flight check would exceed quota", async () => {
    storageEstimate = { usage: 999_000, quota: 1_000_000 };
    const manifest = fakeManifest({ estimated_bytes: 500_000 });
    await expect(downloadOfflineMap(manifest)).rejects.toThrow(/offline storage/);
  });

  it("downloads every tile, stores them in the named cache, and reports progress", async () => {
    const manifest = fakeManifest();
    const progressUpdates: Array<{ downloaded: number; total: number }> = [];

    const result = await downloadOfflineMap(manifest, (p) => progressUpdates.push(p));

    expect(result.caseId).toBe("case-1");
    expect(result.tileCount).toBe(3);
    expect(result.failedTiles).toBe(0);
    expect(result.sizeBytes).toBeGreaterThan(0);
    expect(progressUpdates).toEqual([
      { downloaded: 1, total: 3 },
      { downloaded: 2, total: 3 },
      { downloaded: 3, total: 3 },
    ]);

    // The tiles are actually present in the named cache afterwards.
    const cache = await fakeCaches.open("offline-map-tiles-v1");
    for (const tile of manifest.available ? manifest.tiles : []) {
      expect(await cache.match(tile.url)).toBeDefined();
    }
  });

  it("counts a failed tile fetch without aborting the rest of the download", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: string | URL) => {
        const url = String(input);
        if (url.includes("/9/")) return new Response(null, { status: 404 });
        return new Response(new Blob([`tile-bytes-${url}`]), { status: 200 });
      }),
    );

    const manifest = fakeManifest();
    const result = await downloadOfflineMap(manifest);

    expect(result.failedTiles).toBe(1);
    expect(result.tileCount).toBe(2);
  });

  it("reuses an already-cached tile instead of re-fetching it", async () => {
    const manifest = fakeManifest({ tiles: [{ z: 8, x: 1, y: 1, url: tileUrl(8, 1, 1) }], tile_count: 1 });
    await downloadOfflineMap(manifest);
    const fetchSpy = vi.fn(async () => new Response(new Blob(["x"]), { status: 200 }));
    vi.stubGlobal("fetch", fetchSpy);

    await downloadOfflineMap(manifest);

    expect(fetchSpy).not.toHaveBeenCalled();
  });
});

describe("region registry (listDownloadedRegions / getDownloadedRegion / delete)", () => {
  it("lists no regions when nothing has been downloaded", async () => {
    expect(await listDownloadedRegions()).toEqual([]);
  });

  it("lists a region after downloading, most-recent first", async () => {
    await downloadOfflineMap(fakeManifest({ case_id: "case-1" }));
    await new Promise((resolve) => setTimeout(resolve, 5));
    await downloadOfflineMap(fakeManifest({ case_id: "case-2" }));

    const regions = await listDownloadedRegions();
    expect(regions.map((r) => r.caseId)).toEqual(["case-2", "case-1"]);
    expect(regions[0]!.tileCount).toBe(3);
    expect(regions[0]!.sizeBytes).toBeGreaterThan(0);
  });

  it("getDownloadedRegion returns null for a case with nothing downloaded", async () => {
    expect(await getDownloadedRegion("nope")).toBeNull();
  });

  it("deleteOfflineMapRegion removes both the region's tiles and its registry entry", async () => {
    await downloadOfflineMap(fakeManifest({ case_id: "case-1" }));
    const cache = await fakeCaches.open("offline-map-tiles-v1");
    expect(await cache.match(tileUrl(8, 100, 100))).toBeDefined();

    await deleteOfflineMapRegion("case-1");

    expect(await getDownloadedRegion("case-1")).toBeNull();
    expect(await cache.match(tileUrl(8, 100, 100))).toBeUndefined();
  });

  it("clearAllOfflineMaps removes every downloaded region", async () => {
    await downloadOfflineMap(fakeManifest({ case_id: "case-1" }));
    await downloadOfflineMap(fakeManifest({ case_id: "case-2" }));

    await clearAllOfflineMaps();

    expect(await listDownloadedRegions()).toEqual([]);
  });
});
