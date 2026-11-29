/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * MomentPlayer (plan §Phase C Task 36) — a cinematic "story reel" slideshow
 * for post-trip sightings. Renders a large hero card for the current moment, a
 * scrollable filmstrip of gradient thumbnails, prev/next + play/pause controls,
 * a "N / M" position indicator with a thin progress bar, and a full-screen
 * modal overlay with a dark backdrop, centered hero, and filmstrip at the bottom.
 *
 * Renders strictly from `sightings` (the authoritative `SafariCase` payload).
 * The schema carries no `species` field, so a moment's serif heading is derived
 * honestly: a species keyword found in the sighting's own `note` (the user
 * wrote it) surfaces its name; otherwise a time-of-day title grounded in
 * `captured_at` ("A moment at dusk"). The hero background shows the sighting's
 * own uploaded photo (`photo.url`) when present, matching InstagramExport.tsx's
 * gradient-then-photo-override pattern; falls back to the gradient placeholder
 * when the sighting has no photo.
 *
 * Dark cinematic palette uses Wanderlust tokens only: deep purple
 * (`--brand-purple`) into charcoal (`--brand-dark-indigo`), gold
 * (`--brand-gold`) filmstrip accents, Georgia display headings.
 */

import { useCallback, useEffect, useRef, useState } from "react";
import type { ReactElement } from "react";

import type { SightingRecord } from "../types";
import { sightingSurfaceUrl } from "../sightingMedia";
import { extractYouTubeId, getYouTubeThumbnail, parseNoteMedia } from "../lib/youtube";
import { YouTubeModalPlayer } from "./YouTubeModalPlayer";

interface MomentPlayerProps {
  sightings: SightingRecord[];
}

/** Auto-advance cadence for the play toggle. */
const AUTOPLAY_MS = 5000;
/** Max characters of a sighting's `note` shown in the hero body. */
const NOTE_MAX_CHARS = 150;

// ---------------------------------------------------------------------------
// Derivation helpers — turn the sighting payload into cinematic copy without
// ever inventing facts. No `species` field exists, so a species heading only
// appears when the client's own `note` names the animal.
// ---------------------------------------------------------------------------

/** Modest map of iconic safari animals → emoji + display name. Used to surface
 *  a species heading when the sighting's own `note` mentions the animal — the
 *  only honest source for species, since the schema carries no `species` field. */
const SPECIES_MAP: { re: RegExp; name: string; emoji: string }[] = [
  { re: /\blion(e?ss|s)?\b/i, name: "Lion", emoji: "🦁" },
  { re: /\bleopard(s)?\b/i, name: "Leopard", emoji: "🐆" },
  { re: /\bcheetah(s)?\b/i, name: "Cheetah", emoji: "🐆" },
  { re: /\belephant(s)?\b/i, name: "Elephant", emoji: "🐘" },
  { re: /\brhino(ceros)?(s)?\b/i, name: "Rhino", emoji: "🦏" },
  { re: /\bbuffalo(es|s)?\b/i, name: "Buffalo", emoji: "🐃" },
  { re: /\bgiraffe(s)?\b/i, name: "Giraffe", emoji: "🦒" },
  { re: /\bzebra(s)?\b/i, name: "Zebra", emoji: "🦓" },
  { re: /\bhippo(potamus)?(s)?\b/i, name: "Hippo", emoji: "🦛" },
  { re: /\bcrocodile|croc\b/i, name: "Crocodile", emoji: "🐊" },
  { re: /\bhyena(s)?\b/i, name: "Hyena", emoji: "🐺" },
  { re: /\bwild ?dog(s)?\b/i, name: "Wild dog", emoji: "🐕" },
  { re: /\bgorilla(s)?\b/i, name: "Gorilla", emoji: "🦍" },
  { re: /\bwarthog(s)?\b/i, name: "Warthog", emoji: "🐗" },
  { re: /\bflamingo(s)?\b/i, name: "Flamingo", emoji: "🦩" },
  { re: /\beagle(s)?\b/i, name: "Eagle", emoji: "🦅" },
  { re: /\bvulture(s)?\b/i, name: "Vulture", emoji: "🦅" },
  { re: /\bsnake(s)?\b/i, name: "Snake", emoji: "🐍" },
  { re: /\b(monkey|baboon|chimp|chimpanzee)s?\b/i, name: "Primate", emoji: "🐒" },
  { re: /\b(gazelle|impala|wildebeest|kudu|eland|topi|hartebeest|antelope)s?\b/i, name: "Antelope", emoji: "🦌" },
  { re: /\b(ostrich|heron|stork|crane|pelican|bird)s?\b/i, name: "Bird", emoji: "🐦" },
];

type Species = { name: string; emoji: string };

function detectSpecies(note: string | null): Species | null {
  if (!note) return null;
  for (const s of SPECIES_MAP) {
    if (s.re.test(note)) return { name: s.name, emoji: s.emoji };
  }
  return null;
}

type Phase = { label: string; emoji: string; title: string };

/** Time-of-day label + evocative title, grounded in the real `captured_at`
 *  hour. The fallback heading when no species is named in the note. */
function timeOfDay(capturedAt: string): Phase {
  let hour = 12;
  try {
    hour = new Date(capturedAt).getHours();
  } catch {
    hour = 12;
  }
  if (hour >= 5 && hour < 8) return { label: "Dawn", emoji: "🌅", title: "A moment at dawn" };
  if (hour >= 8 && hour < 11) return { label: "Morning", emoji: "☀️", title: "A moment in the morning" };
  if (hour >= 11 && hour < 14) return { label: "Midday", emoji: "☀️", title: "A moment at midday" };
  if (hour >= 14 && hour < 17) return { label: "Afternoon", emoji: "🌤️", title: "A moment in the afternoon" };
  if (hour >= 17 && hour < 20) return { label: "Dusk", emoji: "🌄", title: "A moment at dusk" };
  return { label: "Night", emoji: "🌙", title: "A moment at night" };
}

type Heading = { title: string; emoji: string; eyebrow: string };

/** Serif heading + emoji + eyebrow for a sighting. Species name wins when the
 *  note names an animal; otherwise a time-of-day title. Never fabricates. */
function momentHeading(record: SightingRecord): Heading {
  const species = detectSpecies(record.note);
  const phase = timeOfDay(record.captured_at);
  if (species) return { title: species.name, emoji: species.emoji, eyebrow: phase.label };
  return { title: phase.title, emoji: phase.emoji, eyebrow: "Moment" };
}

/** "Fri 25 Jul 2025 · 06:42" — full weekday, day, month, year + HH:MM. */
function formatMomentDate(iso: string): string {
  try {
    const d = new Date(iso);
    const day = d.toLocaleDateString(undefined, {
      weekday: "short",
      day: "numeric",
      month: "short",
      year: "numeric",
    });
    const time = d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
    return `${day} · ${time}`;
  } catch {
    return iso;
  }
}

/** "25 Jul" — short day + month for the filmstrip thumbnails. */
function formatMomentDay(iso: string): string {
  try {
    return new Date(iso).toLocaleDateString(undefined, { day: "numeric", month: "short" });
  } catch {
    return iso;
  }
}

/** "S 1.02° E 29.59°" — hemisphere + 2-decimal degrees (matches JournalTimeline). */
function formatCoord(lat: number, lng: number): string {
  const latH = lat >= 0 ? "N" : "S";
  const lngH = lng >= 0 ? "E" : "W";
  return `${latH} ${Math.abs(lat).toFixed(2)}\u00b0 ${lngH} ${Math.abs(lng).toFixed(2)}\u00b0`;
}

function truncate(text: string, n: number): string {
  return text.length > n ? `${text.slice(0, n).trimEnd()}…` : text;
}

// ---------------------------------------------------------------------------
// Icons (inline SVG, consistent with the rest of the portal)
// ---------------------------------------------------------------------------

const ChevronLeft = (): ReactElement => (
  <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <path d="M15 18l-6-6 6-6" />
  </svg>
);

const ChevronRight = (): ReactElement => (
  <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <path d="M9 18l6-6-6-6" />
  </svg>
);

const PlayIcon = (): ReactElement => (
  <svg width="18" height="18" viewBox="0 0 24 24" fill="currentColor" stroke="none" aria-hidden="true">
    <path d="M8 5.5v13a1 1 0 0 0 1.52.85l10-6.5a1 1 0 0 0 0-1.7l-10-6.5A1 1 0 0 0 8 5.5Z" />
  </svg>
);

const PauseIcon = (): ReactElement => (
  <svg width="18" height="18" viewBox="0 0 24 24" fill="currentColor" stroke="none" aria-hidden="true">
    <rect x="6" y="5" width="4" height="14" rx="1.2" />
    <rect x="14" y="5" width="4" height="14" rx="1.2" />
  </svg>
);

const ExpandIcon = (): ReactElement => (
  <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5" />
  </svg>
);

const CloseIcon = (): ReactElement => (
  <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <path d="M6 6l12 12M18 6L6 18" />
  </svg>
);

const PinIcon = (): ReactElement => (
  <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <path d="M12 2a8 8 0 0 0-8 8c0 5 8 12 8 12s8-7 8-12a8 8 0 0 0-8-8Z" />
    <circle cx="12" cy="10" r="2.5" />
  </svg>
);

const CameraIcon = (): ReactElement => (
  <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <path d="M4 8a2 2 0 0 1 2-2h2l1.5-2h5L16 6h2a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2Z" />
    <circle cx="12" cy="12.5" r="3.2" />
  </svg>
);

// ---------------------------------------------------------------------------
// Main component
// ---------------------------------------------------------------------------

export function MomentPlayer({ sightings }: MomentPlayerProps): ReactElement {
  const [index, setIndex] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [fullscreen, setFullscreen] = useState(false);
  const [activeVideo, setActiveVideo] = useState<{ id?: string; url?: string; title: string } | null>(null);

  const count = sightings.length;

  // Keep `index` in range if the list shrinks (e.g. a refresh drops entries).
  const safeIndex = count > 0 ? Math.min(index, count - 1) : 0;
  useEffect(() => {
    if (count > 0 && index > count - 1) setIndex(Math.max(0, count - 1));
  }, [count, index]);

  /** Raw, wrap-around step used by both the auto-play timer and user nav. */
  const step = useCallback(
    (dir: 1 | -1) => {
      if (count <= 1) return;
      setIndex((prev) => (prev + dir + count) % count);
    },
    [count],
  );

  /** User-initiated step — also pauses auto-play, as most carousels do. */
  const userStep = useCallback(
    (dir: 1 | -1) => {
      step(dir);
      setPlaying(false);
    },
    [step],
  );

  const userJump = useCallback((i: number) => {
    setIndex(i);
    setPlaying(false);
  }, []);

  // Auto-play: advance every AUTOPLAY_MS while playing and there is more than
  // one moment. Pausing, dropping to a single moment, or unmounting clears it.
  useEffect(() => {
    if (!playing || count <= 1) return;
    const id = window.setInterval(() => step(1), AUTOPLAY_MS);
    return () => window.clearInterval(id);
  }, [playing, count, step]);

  // Full-screen keyboard control: ←/→ to step, Esc to exit.
  useEffect(() => {
    if (!fullscreen) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setFullscreen(false);
      else if (e.key === "ArrowLeft") userStep(-1);
      else if (e.key === "ArrowRight") userStep(1);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [fullscreen, userStep]);

  // Empty state — no moments captured.
  if (count === 0) {
    return (
      <div className="moment-player moment-empty" data-component-id="moment-player-empty">
        <span className="moment-empty-glyph" aria-hidden="true">🌅</span>
        <p>No moments captured yet — your safari memories will appear here</p>
      </div>
    );
  }

  const current = sightings[safeIndex];
  const positionLabel = `${safeIndex + 1} / ${count}`;

  const hero = (
    record: SightingRecord,
    position: string,
    showExpand: boolean,
  ): ReactElement => {
    const heading = momentHeading(record);
    const hasLoc = record.lat != null && record.lng != null;
    const { cleanNote, youtubeId } = parseNoteMedia(record.note);
    const isDirectVideo = Boolean(record.photo.is_video && record.photo.url);
    const hasAnyVideo = Boolean(isDirectVideo || youtubeId);
    const rawPhotoUrl = sightingSurfaceUrl(record, "moment_player") || (record.photo.has_photo ? record.photo.url : null);
    const photoUrl = rawPhotoUrl || (youtubeId ? getYouTubeThumbnail(youtubeId) : null);
    return (
      <div className="moment-hero">
        <div
          className="moment-hero-bg"
          aria-hidden="true"
          style={photoUrl ? {
            backgroundImage: `linear-gradient(175deg, rgba(45, 20, 60, 0.35) 0%, rgba(24, 16, 40, 0.55) 46%, rgba(15, 12, 28, 0.85) 100%), url('${photoUrl}')`,
            backgroundSize: "cover",
            backgroundPosition: "center",
          } : undefined}
        />

        <div className="moment-controls">
          {hasAnyVideo && (
            <button
              type="button"
              className="moment-ctrl moment-ctrl-video"
              data-component-id="moment-play-video"
              aria-label={isDirectVideo ? "Play local video clip" : "Play YouTube video clip"}
              onClick={() => {
                setPlaying(false);
                if (isDirectVideo) {
                  setActiveVideo({ url: record.photo.url!, title: cleanNote || heading.title });
                } else if (youtubeId) {
                  setActiveVideo({ id: youtubeId, title: cleanNote || heading.title });
                }
              }}
              style={{
                display: "inline-flex",
                alignItems: "center",
                gap: "5px",
                background: "#e63946",
                color: "#fff",
                padding: "0 12px",
                width: "auto",
                borderRadius: "999px",
                fontSize: "12px",
                fontWeight: 600,
                border: "none",
                cursor: "pointer",
                boxShadow: "0 2px 8px rgba(230, 57, 70, 0.4)",
              }}
            >
              <span aria-hidden="true">▶</span> {isDirectVideo ? "Device Video" : "Video"}
            </button>
          )}
          <button
            type="button"
            className="moment-ctrl"
            data-component-id="moment-play"
            aria-label={playing ? "Pause slideshow" : "Play slideshow"}
            aria-pressed={playing}
            disabled={count <= 1}
            onClick={() => setPlaying((p) => !p)}
          >
            {playing ? <PauseIcon /> : <PlayIcon />}
          </button>
          {showExpand && (
            <button
              type="button"
              className="moment-ctrl"
              data-component-id="moment-expand"
              aria-label="Expand to full screen"
              onClick={() => setFullscreen(true)}
            >
              <ExpandIcon />
            </button>
          )}
        </div>

        <button
          type="button"
          className="moment-arrow moment-prev"
          data-component-id="moment-prev"
          aria-label="Previous moment"
          onClick={() => userStep(-1)}
          disabled={count <= 1}
        >
          <ChevronLeft />
        </button>
        <button
          type="button"
          className="moment-arrow moment-next"
          data-component-id="moment-next"
          aria-label="Next moment"
          onClick={() => userStep(1)}
          disabled={count <= 1}
        >
          <ChevronRight />
        </button>

        {/* `key` on the content remounts it per moment so the CSS opacity
            fade-in plays on every advance (smooth transition between moments). */}
        <div className="moment-hero-content" key={record.id}>
          <span className="moment-eyebrow">
            <span className="moment-eyebrow-emoji" aria-hidden="true">{heading.emoji}</span>
            {heading.eyebrow}
          </span>
          <h3 className="serif moment-title">{heading.title}</h3>
          <div className="moment-meta">
            <span className="moment-date">{formatMomentDate(record.captured_at)}</span>
            {hasLoc && (
              <span className="moment-loc">
                <PinIcon /> {formatCoord(record.lat as number, record.lng as number)}
              </span>
            )}
            {record.photo.has_photo && (
              <span className="moment-chip">
                <CameraIcon /> Photo
              </span>
            )}
            {hasAnyVideo && (
              <span
                className="moment-chip moment-chip--video"
                onClick={() => {
                  setPlaying(false);
                  if (isDirectVideo) {
                    setActiveVideo({ url: record.photo.url!, title: cleanNote || heading.title });
                  } else if (youtubeId) {
                    setActiveVideo({ id: youtubeId, title: cleanNote || heading.title });
                  }
                }}
                style={{
                  cursor: "pointer",
                  background: "rgba(230, 57, 70, 0.25)",
                  color: "#fca5a5",
                  border: "1px solid rgba(230, 57, 70, 0.4)",
                }}
              >
                ▶ {isDirectVideo ? "Watch Device Video" : "Watch Clip"}
              </span>
            )}
            {record.recorded_by === "agent" && <span className="moment-chip">via Zaabu</span>}
          </div>
          <p className="moment-note">
            {cleanNote ? truncate(cleanNote, NOTE_MAX_CHARS) : "No note recorded for this moment."}
          </p>
        </div>

        <div className="moment-position" aria-label={`Moment ${safeIndex + 1} of ${count}`}>
          <span className="moment-position-text">{position}</span>
          <span className="moment-progress" aria-hidden="true">
            <span
              className="moment-progress-fill"
              style={{ width: `${((safeIndex + 1) / count) * 100}%` }}
            />
          </span>
        </div>
      </div>
    );
  };

  return (
    <>
      <div className="moment-player" data-component-id="moment-player">
        <div className="moment-stage">
          {hero(current, positionLabel, true)}
          <Filmstrip
            sightings={sightings}
            activeIndex={safeIndex}
            fullscreen={false}
            onSelect={userJump}
          />
        </div>
      </div>

      {fullscreen && (
        <div
          className="moment-fullscreen"
          role="dialog"
          aria-modal="true"
          aria-label="Safari moment reel — full screen"
          data-component-id="moment-fullscreen"
        >
          <button
            type="button"
            className="moment-fs-close"
            data-component-id="moment-fullscreen-close"
            aria-label="Exit full screen"
            onClick={() => setFullscreen(false)}
          >
            <CloseIcon />
          </button>
          <div className="moment-fs-stage">
            {hero(sightings[safeIndex], positionLabel, false)}
            <Filmstrip
              sightings={sightings}
              activeIndex={safeIndex}
              fullscreen
              onSelect={userJump}
            />
          </div>
        </div>
      )}
      <YouTubeModalPlayer
        videoId={activeVideo?.id ?? null}
        videoUrl={activeVideo?.url ?? null}
        title={activeVideo?.title ?? null}
        onClose={() => setActiveVideo(null)}
      />
    </>
  );
}

// ---------------------------------------------------------------------------
// Filmstrip — horizontal scrollable gradient thumbnails
// ---------------------------------------------------------------------------

type FilmstripProps = {
  sightings: SightingRecord[];
  activeIndex: number;
  fullscreen: boolean;
  onSelect: (i: number) => void;
};

function Filmstrip({ sightings, activeIndex, fullscreen, onSelect }: FilmstripProps): ReactElement {
  const thumbRefs = useRef<(HTMLButtonElement | null)[]>([]);

  // Keep the active thumbnail centered in the strip as the moment changes.
  useEffect(() => {
    const el = thumbRefs.current[activeIndex];
    if (el) el.scrollIntoView({ behavior: "smooth", inline: "center", block: "nearest" });
  }, [activeIndex, fullscreen]);

  return (
    <div className="moment-filmstrip" role="tablist" aria-label="Moment filmstrip">
      {sightings.map((record, i) => {
        const heading = momentHeading(record);
        const active = i === activeIndex;
        const rawPhotoUrl = sightingSurfaceUrl(record, "moment_player") || (record.photo.has_photo ? record.photo.url : null);
        const ytId = extractYouTubeId(record.note);
        const photoUrl = rawPhotoUrl || (ytId ? getYouTubeThumbnail(ytId) : null);
        return (
          <button
            type="button"
            key={record.id}
            ref={(el) => {
              thumbRefs.current[i] = el;
            }}
            className={`moment-thumb${active ? " active" : ""}`}
            role="tab"
            aria-selected={active}
            aria-label={`Moment ${i + 1} of ${sightings.length}: ${heading.title}`}
            data-component-id={`moment-thumb-${record.id}`}
            onClick={() => onSelect(i)}
            style={photoUrl ? {
              backgroundImage: `linear-gradient(150deg, rgba(255,255,255,0.06) 0%, rgba(0,0,0,0.35) 100%), url('${photoUrl}')`,
              backgroundSize: "cover",
              backgroundPosition: "center",
            } : undefined}
          >
            <span className="moment-thumb-glyph" aria-hidden="true">{heading.emoji}</span>
            <span className="moment-thumb-name">{heading.title}</span>
            <span className="moment-thumb-date">{formatMomentDay(record.captured_at)}</span>
          </button>
        );
      })}
    </div>
  );
}
