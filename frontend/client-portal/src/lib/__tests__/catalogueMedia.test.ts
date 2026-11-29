/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Unit tests for the catalogue-media rendition URL selector
 * (`lib/catalogueMedia.ts`). Locks in the real backend contract produced by
 * `safe_media_metadata()` (app/catalogue_service.py): a media item carries its
 * image URL on a rendition (`renditions[].url`), NOT as a top-level field, so
 * the popup must extract it from there rather than reading `hero.url`.
 */
import { describe, expect, it } from "vitest";

import { pickRenditionUrl } from "../catalogueMedia";
import type { CatalogueMediaItem } from "../../api";

function media(renditions: Array<{ kind: string; url?: string }>): CatalogueMediaItem {
  return {
    id: "media-1",
    alt_text: "A wildebeest crossing",
    caption: "Mara River crossing",
    is_primary: true,
    renditions: renditions.map((r, i) => ({
      id: `rend-${i}`,
      kind: r.kind,
      width: null,
      height: null,
      url: r.url ?? `/api/catalogue/media/renditions/rend-${i}`,
    })),
  };
}

describe("pickRenditionUrl", () => {
  it("returns null when there is no media item (legacy non-catalogue POI)", () => {
    expect(pickRenditionUrl(null)).toBeNull();
    expect(pickRenditionUrl(undefined)).toBeNull();
  });

  it("returns null when the item has no renditions", () => {
    const item: CatalogueMediaItem = { id: "media-1", renditions: [] };
    expect(pickRenditionUrl(item)).toBeNull();
  });

  it("extracts the URL from a single 'original' rendition (current backend shape)", () => {
    const item = media([{ kind: "original" }]);
    expect(pickRenditionUrl(item)).toBe(
      "/api/catalogue/media/renditions/rend-0",
    );
  });

  it("prefers a smaller rendition over 'original' for the compact popup", () => {
    const item = media([
      { kind: "original", url: "/api/catalogue/media/renditions/original" },
      { kind: "thumbnail", url: "/api/catalogue/media/renditions/thumb" },
    ]);
    expect(pickRenditionUrl(item)).toBe(
      "/api/catalogue/media/renditions/thumb",
    );
  });

  it("prefers 'thumbnail' ahead of 'large'", () => {
    const item = media([
      { kind: "large", url: "/api/catalogue/media/renditions/large" },
      { kind: "thumbnail", url: "/api/catalogue/media/renditions/thumb" },
    ]);
    expect(pickRenditionUrl(item)).toBe(
      "/api/catalogue/media/renditions/thumb",
    );
  });

  it("skips renditions without a usable url and falls back to the next url-bearing one", () => {
    const item: CatalogueMediaItem = {
      id: "media-1",
      renditions: [
        { id: "r1", kind: "thumbnail", width: null, height: null, url: "" },
        { id: "r2", kind: "web", width: null, height: null, url: "/api/catalogue/media/renditions/web" },
      ],
    };
    expect(pickRenditionUrl(item)).toBe(
      "/api/catalogue/media/renditions/web",
    );
  });
});
