/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * TripPhotosGallery (Phase 2) — Dedicated masonry photo gallery with:
 *  - Dynamic place count header ("12 photos from 3 stops" -> "4 photos in Bwindi")
 *  - Horizontal photo-thumbnail filter chips (All, Favorites, and per-stop chips)
 *  - Instant keyword search
 *  - Spatial-preserving filter dimming (non-matching cards smoothly fade to
 *    low opacity in place instead of jumping/reflowing the grid)
 *  - Persistent Favorite hearts synced to localStorage + shared with Memoir/Story export
 *  - Honest Pre-Departure "Destination Preview" fallback when no personal field photos exist yet
 */

import { useEffect, useMemo, useState } from "react";
import type { ReactElement } from "react";

import type { LodgePOI } from "../api";
import { resolveCardImageUrl } from "../lib/safariGraphics";
import { isPhotoFavorited, readPhotoFavorites, togglePhotoFavorite } from "../lib/photoFavorites";
import type { OutboxEntry } from "../offline/outbox";
import { sightingSurfaceUrl } from "../sightingMedia";
import type { JourneyStoryPage, SafariCase } from "../types";

function dayNumberForCapture(
  travelDate: string | null | undefined,
  capturedAt: string | null | undefined,
): number | null {
  if (!travelDate || !capturedAt) return null;
  try {
    const start = new Date(travelDate);
    const cap = new Date(capturedAt);
    const utcStart = Date.UTC(start.getUTCFullYear(), start.getUTCMonth(), start.getUTCDate());
    const utcCap = Date.UTC(cap.getUTCFullYear(), cap.getUTCMonth(), cap.getUTCDate());
    const diffMs = utcCap - utcStart;
    if (!Number.isFinite(diffMs) || diffMs < 0) return null;
    return Math.floor(diffMs / 86_400_000) + 1;
  } catch {
    return null;
  }
}

export type TripPhotoItem = {
  id: string;
  url: string;
  caption: string;
  placeLabel: string;
  capturedAt: string | null;
  tags: string[];
  pendingSync: boolean;
  isPreviewOnly: boolean;
};

function inferPlaceLabel(
  note: string | null | undefined,
  tags: readonly string[] | undefined,
  capturedAt: string | null | undefined,
  safariCase: SafariCase,
  lodges: readonly LodgePOI[],
  story: JourneyStoryPage | null | undefined,
): string {
  // 1. Explicit story stop location matching sighting day or note
  const dayNum = dayNumberForCapture(safariCase.travel_date, capturedAt);
  if (story?.items && dayNum != null) {
    const dayStop = story.items.find((it) => (it.kind === "day" || it.kind === "lodge") && it.day_number === dayNum);
    if (dayStop?.location_label?.trim()) return dayStop.location_label.trim();
  }
  // 2. Match any known lodge/park name mentioned in note or tags
  const hay = `${note ?? ""} ${(tags ?? []).join(" ")}`.toLowerCase();
  for (const lodge of lodges) {
    const park = (lodge.park || "").trim();
    const name = (lodge.name || "").trim();
    if (park && hay.includes(park.toLowerCase())) return park;
    if (name && hay.includes(name.toLowerCase())) return park || name;
  }
  // 3. First non-empty tag starting with stop: or human-readable tag
  const explicitStopTag = (tags ?? []).find((t) => t.toLowerCase().startsWith("stop:"));
  if (explicitStopTag) return explicitStopTag.slice(5).trim() || "Safari Trail";
  if (lodges.length > 0 && dayNum != null) {
    let rem = dayNum;
    for (const l of lodges) {
      rem -= Math.max(1, l.nights || 1);
      if (rem <= 0) return l.park?.trim() || l.name;
    }
  }
  if (dayNum != null) return `Day ${dayNum}`;
  return (
    lodges[0]?.park?.trim() ||
    safariCase.booking?.package_name?.split(" ")[0] ||
    "Safari Trail"
  );
}

export function buildTripPhotoItems(
  safariCase: SafariCase,
  pendingEntries: readonly OutboxEntry[] = [],
  lodges: readonly LodgePOI[] = [],
  story: JourneyStoryPage | null = null,
  pendingBlobUrls: ReadonlyMap<string, string> = new Map(),
): { items: TripPhotoItem[]; isDestinationPreview: boolean } {
  const items: TripPhotoItem[] = [];

  for (const entry of pendingEntries) {
    if (!entry.photo) continue;
    const blobUrl = pendingBlobUrls.get(entry.id);
    if (!blobUrl) continue;
    items.push({
      id: entry.id,
      url: blobUrl,
      caption: entry.note?.trim() || "Field memory (pending sync)",
      placeLabel: inferPlaceLabel(entry.note, entry.tags, entry.captured_at, safariCase, lodges, story),
      capturedAt: entry.captured_at,
      tags: entry.tags ?? [],
      pendingSync: true,
      isPreviewOnly: false,
    });
  }

  for (const sighting of safariCase.sightings ?? []) {
    const url = sightingSurfaceUrl(sighting, "sighting_gallery");
    if (!url) continue;
    items.push({
      id: sighting.id,
      url,
      caption:
        sighting.note?.trim() ||
        (sighting.species_slugs?.[0] ? sighting.species_slugs[0].replace(/-/g, " ") : "Safari moment"),
      placeLabel: inferPlaceLabel(sighting.note, sighting.tags, sighting.captured_at, safariCase, lodges, story),
      capturedAt: sighting.captured_at,
      tags: [...(sighting.tags ?? []), ...(sighting.species_slugs ?? [])],
      pendingSync: false,
      isPreviewOnly: false,
    });
  }

  if (items.length > 0) {
    return { items, isDestinationPreview: false };
  }

  // Honest Destination Preview when the traveler has not uploaded personal field shots yet
  const previews: TripPhotoItem[] = [];
  const seen = new Set<string>();

  if (story?.items) {
    for (const stop of story.items) {
      const img = stop.media?.find((m) => m.kind === "image")?.url;
      if (!img || seen.has(img)) continue;
      seen.add(img);
      previews.push({
        id: `preview-${stop.id}`,
        url: img,
        caption: stop.title,
        placeLabel: stop.location_label?.trim() || stop.title,
        capturedAt: null,
        tags: stop.tags ?? [],
        pendingSync: false,
        isPreviewOnly: true,
      });
    }
  }

  for (const lodge of lodges) {
    const place = lodge.park?.trim() || lodge.name;
    const url = resolveCardImageUrl(undefined, {
      package_id: safariCase.booking?.package_id ?? safariCase.latest_proposal?.package_id,
      name: `${lodge.name} ${place}`,
    });
    if (seen.has(url) && previews.length >= 2) continue;
    seen.add(url);
    previews.push({
      id: `preview-lodge-${lodge.id}`,
      url,
      caption: `${lodge.name} · ${place}`,
      placeLabel: place,
      capturedAt: null,
      tags: [place, lodge.name],
      pendingSync: false,
      isPreviewOnly: true,
    });
  }

  if (previews.length === 0) {
    const pkgTitle =
      safariCase.booking?.package_name ||
      safariCase.latest_proposal?.booking_snapshot?.package_name ||
      "Uganda Safari";
    const heroUrl = resolveCardImageUrl(safariCase.latest_proposal?.hero_image_url, {
      package_id: safariCase.booking?.package_id ?? safariCase.latest_proposal?.package_id,
      name: pkgTitle,
    });
    previews.push({
      id: "preview-hero",
      url: heroUrl,
      caption: pkgTitle,
      placeLabel: safariCase.preferences?.interests?.[0] || pkgTitle,
      capturedAt: null,
      tags: safariCase.preferences?.interests ?? [],
      pendingSync: false,
      isPreviewOnly: true,
    });
  }

  return { items: previews, isDestinationPreview: true };
}

export function filterTripPhotoItems(
  items: readonly TripPhotoItem[],
  activeChip: string,
  query: string,
  favorites: readonly string[],
): { matchedIds: Set<string>; placeChips: Array<{ label: string; count: number; thumbUrl: string }> } {
  const chipMap = new Map<string, { label: string; count: number; thumbUrl: string }>();
  for (const item of items) {
    const existing = chipMap.get(item.placeLabel);
    if (existing) {
      existing.count += 1;
    } else {
      chipMap.set(item.placeLabel, { label: item.placeLabel, count: 1, thumbUrl: item.url });
    }
  }

  const q = query.trim().toLowerCase();
  const favSet = new Set(favorites);
  const matchedIds = new Set<string>();

  for (const item of items) {
    const chipOk =
      activeChip === "all" ||
      (activeChip === "favorites" && favSet.has(item.id)) ||
      item.placeLabel === activeChip;
    const queryOk =
      !q ||
      item.caption.toLowerCase().includes(q) ||
      item.placeLabel.toLowerCase().includes(q) ||
      item.tags.some((t) => t.toLowerCase().includes(q));
    if (chipOk && queryOk) {
      matchedIds.add(item.id);
    }
  }

  return {
    matchedIds,
    placeChips: Array.from(chipMap.values()),
  };
}

type TripPhotosGalleryProps = {
  safariCase: SafariCase;
  pendingEntries?: OutboxEntry[];
  lodges?: LodgePOI[];
  story?: JourneyStoryPage | null;
  readOnly?: boolean;
  onAddMemory?: () => void;
  onFavoriteChange?: (favorites: string[]) => void;
  onNotify?: (message: string) => void;
};

export function TripPhotosGallery({
  safariCase,
  pendingEntries = [],
  lodges = [],
  story = null,
  readOnly = false,
  onAddMemory,
  onFavoriteChange,
  onNotify,
}: TripPhotosGalleryProps): ReactElement {
  const [activeChip, setActiveChip] = useState<string>("all");
  const [query, setQuery] = useState<string>("");
  const [dimMode, setDimMode] = useState<"dim" | "hide">("dim");
  const [favorites, setFavorites] = useState<string[]>(() => readPhotoFavorites(safariCase.id));
  const [lightboxItem, setLightboxItem] = useState<TripPhotoItem | null>(null);

  useEffect(() => {
    setFavorites(readPhotoFavorites(safariCase.id));
  }, [safariCase.id]);

  // Manage local object URLs cleanly without leaking blobs
  const pendingBlobUrls = useMemo(() => {
    const map = new Map<string, string>();
    if (typeof URL === "undefined" || typeof URL.createObjectURL !== "function") return map;
    for (const entry of pendingEntries) {
      if (!entry.photo) continue;
      try {
        map.set(entry.id, URL.createObjectURL(entry.photo));
      } catch {
        // Ignore blob URL failure in constrained environments
      }
    }
    return map;
  }, [pendingEntries]);

  useEffect(() => {
    return () => {
      if (typeof URL === "undefined" || typeof URL.revokeObjectURL !== "function") return;
      for (const u of pendingBlobUrls.values()) {
        try {
          URL.revokeObjectURL(u);
        } catch {
          // ignore
        }
      }
    };
  }, [pendingBlobUrls]);

  const { items, isDestinationPreview } = useMemo(
    () => buildTripPhotoItems(safariCase, pendingEntries, lodges, story, pendingBlobUrls),
    [safariCase, pendingEntries, lodges, story, pendingBlobUrls],
  );

  const { matchedIds, placeChips } = useMemo(
    () => filterTripPhotoItems(items, activeChip, query, favorites),
    [items, activeChip, query, favorites],
  );

  const hasFilterActive = activeChip !== "all" || query.trim().length > 0;
  const visibleItems = dimMode === "hide" && hasFilterActive
    ? items.filter((item) => matchedIds.has(item.id))
    : items;

  const favCountInItems = items.filter((it) => isPhotoFavorited(favorites, it.id)).length;
  const activeCount = matchedIds.size;

  const subtitleText =
    activeChip === "all" && !query.trim()
      ? `${items.length} ${items.length === 1 ? "photo" : "photos"} from ${placeChips.length} ${placeChips.length === 1 ? "place" : "places"}`
      : activeChip === "favorites"
        ? `${activeCount} favorite ${activeCount === 1 ? "photo" : "photos"}`
        : `${activeCount} matching ${activeCount === 1 ? "photo" : "photos"}${activeChip !== "all" ? ` in ${activeChip}` : ""}`;

  function handleToggleFav(id: string): void {
    const next = togglePhotoFavorite(safariCase.id, id);
    setFavorites(next);
    onFavoriteChange?.(next);
    const added = next.includes(id);
    onNotify?.(added ? "Added to favorites" : "Removed from favorites");
  }

  return (
    <section className="photos-gallery" aria-label="Trip Photos Gallery" data-component-id="trip-photos-gallery">
      <div className="photos-header">
        <div>
          <h2 className="serif">Trip Photos</h2>
          <p className="photos-subtitle" data-component-id="photos-live-subtitle">{subtitleText}</p>
        </div>
        {isDestinationPreview ? (
          <span className="photos-preview-pill">Destination Preview</span>
        ) : !readOnly && onAddMemory ? (
          <button
            type="button"
            className="itin-mini-btn primary"
            data-component-id="btn-photos-add-memory"
            onClick={onAddMemory}
          >
            + Add Photo
          </button>
        ) : null}
      </div>

      <div className="photos-search-row">
        <input
          type="search"
          className="photos-search-input"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Search wildlife, stops, notes..."
          aria-label="Search trip photos"
          data-component-id="input-photos-search"
        />
        {query && (
          <button
            type="button"
            className="photos-search-clear"
            onClick={() => setQuery("")}
            data-component-id="btn-photos-clear-search"
          >
            Clear
          </button>
        )}
        <button
          type="button"
          className="photos-mode-btn"
          onClick={() => setDimMode((m) => (m === "dim" ? "hide" : "dim"))}
          title="Switch between spatial highlight-in-place or filtered grid"
          data-component-id="btn-photos-dim-mode"
        >
          {dimMode === "dim" ? "Spotlight" : "Filter"}
        </button>
      </div>

      <div className="photos-chip-strip" role="tablist" aria-label="Filter photos by location">
        <button
          type="button"
          role="tab"
          aria-selected={activeChip === "all"}
          className={`photos-chip ${activeChip === "all" ? "active" : ""}`}
          data-component-id="photo-chip-all"
          onClick={() => setActiveChip("all")}
        >
          {items[0] && <img src={items[0].url} alt="" className="photos-chip-thumb" loading="lazy" />}
          <span>All {items.length}</span>
        </button>

        {favCountInItems > 0 && (
          <button
            type="button"
            role="tab"
            aria-selected={activeChip === "favorites"}
            className={`photos-chip ${activeChip === "favorites" ? "active" : ""}`}
            data-component-id="photo-chip-favorites"
            onClick={() => setActiveChip("favorites")}
          >
            <span>Favorites {favCountInItems}</span>
          </button>
        )}

        {placeChips.map((chip) => (
          <button
            key={chip.label}
            type="button"
            role="tab"
            aria-selected={activeChip === chip.label}
            className={`photos-chip ${activeChip === chip.label ? "active" : ""}`}
            data-component-id={`photo-chip-${chip.label.toLowerCase().replace(/[^a-z0-9]+/g, "-")}`}
            onClick={() => setActiveChip(chip.label)}
          >
            <img src={chip.thumbUrl} alt="" className="photos-chip-thumb" loading="lazy" />
            <span>{chip.label} {chip.count}</span>
          </button>
        ))}
      </div>

      {visibleItems.length === 0 ? (
        <div className="honest card">
          No photos match &ldquo;{query.trim() || activeChip}&rdquo;. Try clearing your filter.
        </div>
      ) : (
        <div className="photos-masonry">
          {visibleItems.map((item, idx) => {
            const isMatch = !hasFilterActive || matchedIds.has(item.id);
            const isFav = isPhotoFavorited(favorites, item.id);
            return (
              <article
                key={item.id}
                className={`photo-card ${idx % 3 === 0 ? "" : "wide"} ${!isMatch ? "dimmed" : ""}`}
                data-dimmed={!isMatch ? "true" : "false"}
                data-component-id={`photo-card-${item.id}`}
              >
                <button
                  type="button"
                  className="photo-card-open"
                  onClick={() => setLightboxItem(item)}
                  aria-label={`Open photo: ${item.caption}`}
                >
                  <img
                    src={item.url}
                    alt={item.caption}
                    loading="lazy"
                    decoding="async"
                  />
                  {item.pendingSync && <span className="photo-card-pending">Pending sync</span>}
                  <div className="photo-card-scrim">
                    <div className="photo-card-place">{item.placeLabel}</div>
                    <div className="photo-card-caption">{item.caption}</div>
                  </div>
                </button>

                <button
                  type="button"
                  className={`photo-heart-btn ${isFav ? "active" : ""}`}
                  aria-label={isFav ? "Remove photo from favorites" : "Add photo to favorites"}
                  aria-pressed={isFav}
                  data-component-id={`btn-photo-fav-${item.id}`}
                  onClick={(e) => {
                    e.stopPropagation();
                    handleToggleFav(item.id);
                  }}
                >
                  <svg
                    width="16"
                    height="16"
                    viewBox="0 0 24 24"
                    fill={isFav ? "currentColor" : "none"}
                    stroke="currentColor"
                    strokeWidth="2.2"
                    strokeLinecap="round"
                    strokeLinejoin="round"
                    aria-hidden="true"
                  >
                    <path d="M20.84 4.61a5.5 5.5 0 0 0-7.78 0L12 5.67l-1.06-1.06a5.5 5.5 0 0 0-7.78 7.78l1.06 1.06L12 21.23l7.78-7.78 1.06-1.06a5.5 5.5 0 0 0 0-7.78z" />
                  </svg>
                </button>
              </article>
            );
          })}
        </div>
      )}

      {lightboxItem && (
        <div
          className="photo-lightbox-backdrop"
          role="dialog"
          aria-modal="true"
          aria-label={lightboxItem.caption}
          onClick={() => setLightboxItem(null)}
        >
          <div className="photo-lightbox-card" onClick={(e) => e.stopPropagation()}>
            <img src={lightboxItem.url} alt={lightboxItem.caption} className="photo-lightbox-img" />
            <div className="photo-lightbox-body">
              <div>
                <div className="photo-card-place" style={{ color: "#6e5f49" }}>
                  {lightboxItem.placeLabel}
                  {lightboxItem.pendingSync ? " · Pending Wi-Fi sync" : ""}
                </div>
                <p style={{ margin: "4px 0 0", fontWeight: 700, fontSize: "14px", color: "#141916" }}>
                  {lightboxItem.caption}
                </p>
              </div>
              <div style={{ display: "flex", gap: "8px", flexShrink: 0 }}>
                <button
                  type="button"
                  className="itin-mini-btn"
                  onClick={() => handleToggleFav(lightboxItem.id)}
                >
                  {isPhotoFavorited(favorites, lightboxItem.id) ? "Favorited" : "Favorite"}
                </button>
                <button
                  type="button"
                  className="itin-mini-btn primary"
                  onClick={() => setLightboxItem(null)}
                >
                  Close
                </button>
              </div>
            </div>
          </div>
        </div>
      )}
    </section>
  );
}
