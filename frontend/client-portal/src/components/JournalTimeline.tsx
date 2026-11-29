/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Journal timeline (plan §8 Task 11) — the merged, newest-first feed shown on
 * the IN_TRIP view. Three sources are merged and sorted by capture time:
 *
 *   1. Server sightings (`case.sightings`) — authoritative, rendered from the
 *      payload. Photo thumbnails load from `sighting.photo.url`; a
 *      `location_source` chip distinguishes client-GPS vs EXIF-derived fixes.
 *   2. Pending outbox entries (`outbox.pending(caseId)`) — the one sanctioned
 *      honest-UI exception to "render only from the server payload": each
 *      renders with an explicit "pending sync" badge and a local photo preview
 *      via `URL.createObjectURL(entry.photo)`. A 4xx-quarantined entry shows
 *      its failure reason and a manual "Discard" action (the only sanctioned
 *      removal for a failed entry — successful entries are removed by `flush`).
 *   3. Reconstructed trail events (`case_events` of kind `trail_reconstructed`)
 *      — muted "reconstructed from itinerary" cards. These are inferences, not
 *      sightings, so they never carry a photo or a location chip.
 *
 * Real sightings always render above reconstructions for the same moment
 * (server/pending entries sort ahead on equal timestamps).
 */

import { useEffect, useMemo, useState } from "react";
import type { ReactElement } from "react";

import type { CaseEventRecord, SightingRecord } from "../types";
import type { OutboxEntry } from "../offline/outbox";
import {
  formatPersonRole,
  MOMENT_KIND_META,
  MOMENT_KIND_ORDER,
  type MomentKind,
} from "../lib/momentCatalog";
import { friendlySightingUploadError } from "../lib/sightingUploadError";
import { formatTimeOfDay } from "../utils";
import { getYouTubeThumbnail, parseNoteMedia } from "../lib/youtube";
import { YouTubeModalPlayer } from "./YouTubeModalPlayer";

type JournalTimelineProps = {
  sightings: SightingRecord[];
  pendingEntries: OutboxEntry[];
  events: CaseEventRecord[];
  travelDate?: string | null;
  /** Discard a 4xx-quarantined outbox entry by id (manual removal). */
  onDiscardFailed: (id: string) => void;
  selectedSightingId?: string | null;
  onSelectSighting?: (id: string) => void;
  /** Read-only context (e.g. POST_TRIP): swaps the empty-state copy so it never
   *  references the “Add sighting” capture controls that only exist in-trip. */
  readOnly?: boolean;
};

/** One unified row in the merged timeline. `order` breaks ties so real
 *  sightings sort above reconstructions at the same instant. */
type TimelineItem =
  | { kind: "synced"; sortKey: string; order: number; record: SightingRecord }
  | { kind: "pending"; sortKey: string; order: number; entry: OutboxEntry; blobUrl: string | null }
  | { kind: "reconstructed"; sortKey: string; order: number; event: CaseEventRecord };

const ORDER_SYNCED = 0;
const ORDER_PENDING = 1;
const ORDER_RECON = 2;

/** "S 1.02° E 29.59°" — hemisphere + 2-decimal degrees, matching the mockup. */
function formatCoord(lat: number, lng: number): string {
  const latH = lat >= 0 ? "N" : "S";
  const lngH = lng >= 0 ? "E" : "W";
  return `${latH} ${Math.abs(lat).toFixed(2)}\u00b0 ${lngH} ${Math.abs(lng).toFixed(2)}\u00b0`;
}

/** "Fri 25 Jul" — short weekday + day + month for a reconstructed day card. */
function formatDay(ts: string): string {
  try {
    return new Date(ts).toLocaleDateString(undefined, {
      weekday: "short",
      day: "numeric",
      month: "short",
    });
  } catch {
    return ts;
  }
}

const ClockIcon = (): ReactElement => (
  <svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="#9A8B72" strokeWidth="2.2" strokeLinecap="round">
    <circle cx="12" cy="12" r="9" />
    <path d="M12 7v5l3 2" />
  </svg>
);

const PinIcon = (): ReactElement => (
  <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="#9A8B72" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
    <path d="M12 2a8 8 0 0 0-8 8c0 5 8 12 8 12s8-7 8-12a8 8 0 0 0-8-8Z" />
    <circle cx="12" cy="10" r="2.5" />
  </svg>
);

export function JournalTimeline({
  sightings,
  pendingEntries,
  events,
  travelDate,
  onDiscardFailed,
  selectedSightingId = null,
  onSelectSighting,
  readOnly = false,
}: JournalTimelineProps): ReactElement {
  // Create object URLs for pending photos once per entry set and revoke them
  // when the set changes / component unmounts so we never leak blob URLs.
  const blobUrls = useMemo(() => {
    const map = new Map<string, string>();
    for (const entry of pendingEntries) {
      if (entry.photo) {
        try {
          map.set(entry.id, URL.createObjectURL(entry.photo));
        } catch {
          // createObjectURL can throw in rare environments — a missing preview
          // is cosmetic only; the entry still saves and syncs.
        }
      }
    }
    return map;
  }, [pendingEntries]);

  useEffect(() => {
    return () => {
      for (const url of blobUrls.values()) {
        URL.revokeObjectURL(url);
      }
    };
  }, [blobUrls]);

  const items: TimelineItem[] = useMemo(() => {
    const synced: TimelineItem[] = sightings.map((record) => ({
      kind: "synced",
      sortKey: record.captured_at,
      order: ORDER_SYNCED,
      record,
    }));
    const pending: TimelineItem[] = pendingEntries.map((entry) => ({
      kind: "pending",
      sortKey: entry.captured_at,
      order: ORDER_PENDING,
      entry,
      blobUrl: blobUrls.get(entry.id) ?? null,
    }));
    const recon: TimelineItem[] = events
      .filter((e) => e.kind === "trail_reconstructed")
      .map((event) => ({
        kind: "reconstructed",
        sortKey: event.ts,
        order: ORDER_RECON,
        event,
      }));
    return [...synced, ...pending, ...recon].sort((a, b) => {
      // newest first; on a tie, real sightings above reconstructions.
      if (a.sortKey !== b.sortKey) return a.sortKey < b.sortKey ? 1 : -1;
      return a.order - b.order;
    });
  }, [sightings, pendingEntries, events, blobUrls]);

  const [activeVideo, setActiveVideo] = useState<{ id?: string; url?: string; title: string } | null>(null);
  const [kindFilter, setKindFilter] = useState<MomentKind | "all">("all");

  const distinctKinds = useMemo(() => {
    const found = new Set<MomentKind>();
    for (const item of items) {
      if (item.kind === "synced") {
        found.add((item.record.moment_kind as MomentKind | undefined) ?? "fauna");
      } else if (item.kind === "pending") {
        found.add((item.entry.moment_kind as MomentKind | undefined) ?? "fauna");
      }
    }
    return MOMENT_KIND_ORDER.filter((k) => found.has(k));
  }, [items]);

  const filteredItems = useMemo(() => {
    if (kindFilter === "all") return items;
    return items.filter((item) => {
      if (item.kind === "synced") {
        return ((item.record.moment_kind as MomentKind | undefined) ?? "fauna") === kindFilter;
      }
      if (item.kind === "pending") {
        return ((item.entry.moment_kind as MomentKind | undefined) ?? "fauna") === kindFilter;
      }
      return false;
    });
  }, [items, kindFilter]);

  if (items.length === 0) {
    return (
      <div className="empty-tip" data-component-id="journal-empty-tip">
        {readOnly
          ? "Your journal doesn’t have any entries yet — your safari moments will appear here once they’re added."
          : 'Your journal is empty — tap “Add sighting” to log your first moment. Entries save to this device and sync the moment you’re back online.'}
      </div>
    );
  }

  return (
    <>
      {distinctKinds.length > 1 && (
        <div className="tl-moment-filter-row" role="tablist" aria-label="Filter journal by moment type">
          <button
            type="button"
            role="tab"
            aria-selected={kindFilter === "all"}
            className={`tl-filter-pill${kindFilter === "all" ? " active" : ""}`}
            data-component-id="tl-filter-all"
            onClick={() => setKindFilter("all")}
          >
            All ({items.length})
          </button>
          {distinctKinds.map((kind) => {
            const meta = MOMENT_KIND_META[kind];
            const active = kindFilter === kind;
            return (
              <button
                key={kind}
                type="button"
                role="tab"
                aria-selected={active}
                className={`tl-filter-pill${active ? " active" : ""}`}
                data-component-id={`tl-filter-${kind}`}
                style={active ? { backgroundColor: meta.color, borderColor: meta.color, color: "#fff" } : undefined}
                onClick={() => setKindFilter(kind)}
              >
                {meta.label}
              </button>
            );
          })}
        </div>
      )}
      <div className="tl" aria-label="Sighting journal timeline">
        {filteredItems.map((item) => {
          if (item.kind === "synced") {
            return (
              <SyncedCard
                key={`s-${item.record.id}`}
                record={item.record}
                travelDate={travelDate}
                selected={selectedSightingId === item.record.id}
                onSelect={onSelectSighting}
                onPlayVideo={(video) => setActiveVideo(video)}
              />
            );
          }
          if (item.kind === "pending") {
            return (
              <PendingCard
                key={`p-${item.entry.id}`}
                entry={item.entry}
                blobUrl={item.blobUrl}
                onDiscardFailed={onDiscardFailed}
                selected={selectedSightingId === item.entry.id}
                onSelect={onSelectSighting}
                onPlayVideo={(video) => setActiveVideo(video)}
              />
            );
          }
          return <ReconCard key={`r-${item.event.id}`} event={item.event} />;
        })}
      </div>
      <YouTubeModalPlayer
        videoId={activeVideo?.id ?? null}
        videoUrl={activeVideo?.url ?? null}
        title={activeVideo?.title ?? null}
        onClose={() => setActiveVideo(null)}
      />
    </>
  );
}

function SyncedCard({
  record,
  travelDate,
  selected,
  onSelect,
  onPlayVideo,
}: {
  record: SightingRecord;
  travelDate?: string | null;
  selected: boolean;
  onSelect?: (id: string) => void;
  onPlayVideo?: (video: { id?: string; url?: string; title: string }) => void;
}): ReactElement {
  const hasLoc = record.lat != null && record.lng != null;
  const { cleanNote, youtubeId } = parseNoteMedia(record.note);
  const isVideo = Boolean(record.photo.is_video && record.photo.url);

  let dayNum: number | null = null;
  if (travelDate && record.captured_at) {
    try {
      const t0 = new Date(travelDate).getTime();
      const t1 = new Date(record.captured_at).getTime();
      if (!Number.isNaN(t0) && !Number.isNaN(t1)) {
        dayNum = Math.max(1, Math.floor((t1 - t0) / 86400000) + 1);
      }
    } catch {
      // ignore
    }
  }
  if (dayNum == null && (record as unknown as { provenance?: string }).provenance?.includes("Day ")) {
    const m = (record as unknown as { provenance: string }).provenance.match(/Day\s+(\d+)/);
    if (m) dayNum = parseInt(m[1], 10);
  }

  return (
    <article
      className={`entry synced${selected ? " selected" : ""}`}
      data-component-id={`sighting-card-${record.id}`}
      aria-label={`Sighting at ${formatTimeOfDay(record.captured_at)}`}
      aria-current={selected ? "true" : undefined}
      tabIndex={onSelect ? 0 : undefined}
      onClick={() => onSelect?.(record.id)}
      onKeyDown={(event) => {
        if (onSelect && (event.key === "Enter" || event.key === " ")) {
          event.preventDefault();
          onSelect(record.id);
        }
      }}
    >
      <PhotoThumb
        url={record.photo.has_photo ? record.photo.url : null}
        alt="Sighting media"
        youtubeId={youtubeId}
        isVideo={isVideo}
        onPlayVideo={
          isVideo
            ? () => onPlayVideo?.({ url: record.photo.url!, title: cleanNote || "Sighting Video" })
            : (youtubeId ? () => onPlayVideo?.({ id: youtubeId, title: cleanNote || "Sighting Video" }) : undefined)
        }
      />
      <div className="body">
        {(() => {
          const mKind: MomentKind = (record.moment_kind as MomentKind | undefined) ?? "fauna";
          const meta = MOMENT_KIND_META[mKind] ?? MOMENT_KIND_META.fauna;
          return (
            <div className="tl-moment-badge-row">
              <span
                className="tl-moment-badge"
                data-component-id={`badge-moment-${record.id}`}
                style={{ backgroundColor: meta.tintBg, color: meta.color, border: `1px solid ${meta.borderColor}` }}
              >
                {meta.label}
              </span>
              {mKind === "person_met" && record.person_name && (
                <span className="tl-person-banner">
                  Met {record.person_name} · {formatPersonRole(record.person_role)}
                </span>
              )}
              {record.elevation_m != null && (
                <span className="tl-elev-pill">{Math.round(record.elevation_m).toLocaleString()} m</span>
              )}
              {record.visibility_scope && record.visibility_scope !== "private" && (
                <span className="tl-vis-pill">
                  {record.visibility_scope === "trail_pulse" ? "Trail Pulse" : "Guide Team"}
                </span>
              )}
            </div>
          );
        })()}
        <p className="note serif">{cleanNote || "No note"}</p>
        {(isVideo || youtubeId) && (
          <button
            type="button"
            className="yt-watch-btn"
            data-component-id={`yt-watch-${record.id}`}
            onClick={(e) => {
              e.stopPropagation();
              if (isVideo) {
                onPlayVideo?.({ url: record.photo.url!, title: cleanNote || "Sighting Video" });
              } else if (youtubeId) {
                onPlayVideo?.({ id: youtubeId, title: cleanNote || "Sighting Video" });
              }
            }}
            style={{
              display: "inline-flex",
              alignItems: "center",
              gap: "6px",
              marginTop: "8px",
              padding: "4px 10px",
              background: "#fee2e2",
              border: "1px solid #ef4444",
              borderRadius: "999px",
              color: "#b91c1c",
              fontSize: "12px",
              fontWeight: 600,
              cursor: "pointer",
            }}
          >
            <svg width="10" height="10" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><polygon points="6 4 20 12 6 20 6 4" /></svg> {isVideo ? "Watch Device Video" : "Watch Video Clip"}
          </button>
        )}
        <div className="meta">
          {dayNum != null && (
            <span
              className="daychip"
              style={{
                background: "var(--brand-gold, #c08a2d)",
                color: "#fff",
                fontWeight: 700,
                padding: "2px 7px",
                borderRadius: "6px",
                fontSize: "10.5px",
                letterSpacing: "0.04em",
              }}
            >
              Day {dayNum}
            </span>
          )}
          <span className="time">
            <ClockIcon /> {formatTimeOfDay(record.captured_at)}
          </span>
          {hasLoc && (
            <span className="locchip" data-component-id={`chip-loc-${record.id}`}>
              <PinIcon /> {formatCoord(record.lat as number, record.lng as number)}
            </span>
          )}
          {record.location_source === "client_gps" && <span className="srcchip gps">Client GPS</span>}
          {record.location_source === "exif" && <span className="srcchip exif">From photo</span>}
          {record.recorded_by === "agent" && <span className="who">via Zaabu</span>}
        </div>
      </div>
    </article>
  );
}

function PendingCard({
  entry,
  blobUrl,
  onDiscardFailed,
  selected,
  onSelect,
  onPlayVideo,
}: {
  entry: OutboxEntry;
  blobUrl: string | null;
  onDiscardFailed: (id: string) => void;
  selected: boolean;
  onSelect?: (id: string) => void;
  onPlayVideo?: (video: { id?: string; url?: string; title: string }) => void;
}): ReactElement {
  const hasLoc = entry.lat != null && entry.lng != null;
  const isVideo = Boolean(
    blobUrl &&
    (entry.media_type?.startsWith("video/") || entry.photo?.type?.startsWith("video/"))
  );

  return (
    <article
      className={`entry pending${entry.failed ? " failed" : ""}${selected ? " selected" : ""}`}
      data-component-id={`sighting-pending-${entry.id}`}
      aria-label={entry.failed ? "Failed sighting awaiting discard" : "Pending sighting, awaiting sync"}
      aria-current={selected ? "true" : undefined}
      tabIndex={onSelect ? 0 : undefined}
      onClick={() => onSelect?.(entry.id)}
      onKeyDown={(event) => {
        if (onSelect && (event.key === "Enter" || event.key === " ")) {
          event.preventDefault();
          onSelect(entry.id);
        }
      }}
    >
      <PhotoThumb
        url={blobUrl}
        alt="Local media preview"
        local
        isVideo={isVideo}
        onPlayVideo={
          isVideo && blobUrl
            ? () => onPlayVideo?.({ url: blobUrl, title: entry.note || "Pending Local Video" })
            : undefined
        }
      />
      <div className="body">
        {(() => {
          const mKind: MomentKind = (entry.moment_kind as MomentKind | undefined) ?? "fauna";
          const meta = MOMENT_KIND_META[mKind] ?? MOMENT_KIND_META.fauna;
          return (
            <div className="tl-moment-badge-row">
              <span
                className="tl-moment-badge"
                style={{ backgroundColor: meta.tintBg, color: meta.color, border: `1px solid ${meta.borderColor}` }}
              >
                {meta.label}
              </span>
              {mKind === "person_met" && entry.person_name && (
                <span className="tl-person-banner">
                  Met {entry.person_name} · {formatPersonRole(entry.person_role)}
                </span>
              )}
              {entry.elevation_m != null && (
                <span className="tl-elev-pill">{Math.round(entry.elevation_m).toLocaleString()} m</span>
              )}
            </div>
          );
        })()}
        <p className="note serif">{entry.note || "No note"}</p>
        {isVideo && blobUrl && (
          <button
            type="button"
            className="yt-watch-btn"
            onClick={(e) => {
              e.stopPropagation();
              onPlayVideo?.({ url: blobUrl, title: entry.note || "Pending Local Video" });
            }}
            style={{
              display: "inline-flex",
              alignItems: "center",
              gap: "6px",
              marginTop: "8px",
              padding: "4px 10px",
              background: "#fee2e2",
              border: "1px solid #ef4444",
              borderRadius: "999px",
              color: "#b91c1c",
              fontSize: "12px",
              fontWeight: 600,
              cursor: "pointer",
            }}
          >
            <svg width="10" height="10" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><polygon points="6 4 20 12 6 20 6 4" /></svg> Preview Local Video
          </button>
        )}
        <div className="meta">
          <span className="time">
            <ClockIcon /> {formatTimeOfDay(entry.captured_at)}
          </span>
          {hasLoc && (
            <span className="locchip">
              <PinIcon /> {formatCoord(entry.lat as number, entry.lng as number)}
            </span>
          )}
          {entry.failed ? (
            <span className="pendbadge failed" data-component-id={`badge-failed-${entry.id}`}>
              Couldn’t sync
            </span>
          ) : (
            <span className="pendbadge">
              <span className="spin" aria-hidden="true" /> Pending sync
            </span>
          )}
        </div>
        {entry.failed && entry.failReason && (
          <div className="pendfail">
            {/* `entry.failReason` is the raw technical detail (e.g. an
                HttpError message like "415 Unsupported Media Type — photo
                is not a decodable image") — never shown to the traveller
                verbatim. Map it to a plain-language explanation instead. */}
            <span className="pendfail-reason">{friendlySightingUploadError(entry.failReason)}</span>
            <button
              className="btn-discard"
              data-component-id={`btn-discard-${entry.id}`}
              onClick={(event) => { event.stopPropagation(); onDiscardFailed(entry.id); }}
            >
              Discard
            </button>
          </div>
        )}
      </div>
    </article>
  );
}

function ReconCard({ event }: { event: CaseEventRecord }): ReactElement {
  return (
    <article
      className="entry recon"
      data-component-id={`sighting-card-recon-${event.id}`}
      aria-label="Reconstructed trail entry"
    >
      <div className="thumb recon-thumb" role="img" aria-label="No photo — itinerary placeholder" />
      <div className="body">
        <div className="recon-row">
          <span className="recon-tag">Reconstructed from itinerary</span>
        </div>
        <p className="note serif">
          No entry was added this day — the trail between your sightings was inferred from your
          booked itinerary.
        </p>
        <div className="meta">
          <span className="time">
            <ClockIcon /> {formatDay(event.ts)}
          </span>
          <span className="srcchip itinerary">Itinerary</span>
        </div>
      </div>
    </article>
  );
}

/** Photo/video thumbnail. Server entries load from `url`; pending entries preview
 *  from a local blob URL. Videos display a video frame with play overlay. */
function PhotoThumb({
  url,
  alt,
  local = false,
  youtubeId = null,
  isVideo = false,
  onPlayVideo,
}: {
  url: string | null;
  alt: string;
  local?: boolean;
  youtubeId?: string | null;
  isVideo?: boolean;
  onPlayVideo?: () => void;
}): ReactElement {
  const [loadError, setLoadError] = useState(false);
  const effectiveUrl = !loadError ? (url || (youtubeId ? getYouTubeThumbnail(youtubeId) : null)) : null;
  if (effectiveUrl) {
    return (
      <div
        className={`thumb${local ? " local" : ""}${youtubeId && !url ? " yt-thumb" : ""}${isVideo ? " video-thumb" : ""}`}
        role="img"
        aria-label={alt}
        onClick={onPlayVideo ? (e) => { e.stopPropagation(); onPlayVideo(); } : undefined}
        style={{ position: "relative", cursor: onPlayVideo ? "pointer" : "default" }}
      >
        {isVideo ? (
          <video
            src={effectiveUrl}
            preload="metadata"
            muted
            playsInline
            style={{ width: "100%", height: "100%", objectFit: "cover" }}
            onError={() => setLoadError(true)}
          />
        ) : (
          <img
            src={effectiveUrl}
            alt={alt}
            loading="lazy"
            onError={() => setLoadError(true)}
          />
        )}
        {(isVideo || (youtubeId && !url)) && (
          <span
            style={{
              position: "absolute",
              inset: 0,
              display: "flex",
              alignItems: "center",
              justifyContent: "center",
              background: "rgba(0,0,0,0.38)",
              color: "#fff",
            }}
            aria-label="Play video"
          >
            <svg width="18" height="18" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
              <polygon points="7 4 20 12 7 20 7 4" />
            </svg>
          </span>
        )}
      </div>
    );
  }
  return <div className="thumb empty-thumb" role="img" aria-label="No photo" />;
}
