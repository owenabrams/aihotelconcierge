/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * InstagramExport (plan §Phase C Task 37) — an Instagram Story-style card grid
 * the client uses to share safari moments after they return home. Each sighting
 * becomes a 9:16 story card with one of three cycling gradient treatments, a
 * serif headline, date, a short note quote, and a "Safari by …"
 * watermark. A per-card "Share" button reveals screenshot-to-Instagram
 * instructions.
 *
 * Data note (honest-UI): `SightingRecord` carries no structured `species` /
 * park-name / `photo_ids` fields — the closest honest "what they saw" proxy is
 * the free-text `note` (the same field the trip journal and the ops post-trip
 * panel render from). The serif headline is derived from the note's first line;
 * Exact GPS coordinates are never exported; the single `photo` becomes the card
 * background. Nothing is fabricated — a sighting with no note shows a neutral
 * "A moment on safari" headline and no quote, and a sighting with no GPS fix
 * omits the location chip rather than inventing a place name.
 *
 * Visual ref: Wanderlust tokens — purple primary, terracotta + gold accents,
 * Georgia display headings, 12px-radius cards. Colours come from the shared
 * `@wanderlust-tokens` CSS (`--brand-*`, `--font-display`, `--radius-card` …).
 */

import { useState } from "react";
import type { ReactElement } from "react";

import { isPhotoFavorited, readPhotoFavorites, sortSightingsWithFavorites } from "../lib/photoFavorites";
import type { SafariCase, SightingRecord } from "../types";
import { sightingSurfaceUrl } from "../sightingMedia";

interface InstagramExportProps {
  sightings: SightingRecord[];
  caseData: SafariCase;
  favoriteIds?: string[];
}

/** The three cycling card background treatments, in order. */
type GradientVariant = "terracotta" | "purpleGold" | "minimal";

const GRADIENT_VARIANTS: GradientVariant[] = ["terracotta", "purpleGold", "minimal"];

/** Headline is trimmed so the serif title stays a tidy one-or-two-line title. */
const HEADLINE_MAX = 60;
/** Note quote is capped at 100 chars (per Task 37 spec), ellipsis beyond. */
const QUOTE_MAX = 100;

/** Truncate to `max` chars with a single ellipsis character when exceeded. */
function truncate(text: string, max: number): string {
  return text.length > max ? `${text.slice(0, max).trimEnd()}\u2026` : text;
}

/** "Fri 25 Jul 2025" — short weekday + day + month + year for a story date. */
function formatStoryDate(iso: string): string {
  try {
    return new Date(iso).toLocaleDateString(undefined, {
      weekday: "short",
      day: "numeric",
      month: "short",
      year: "numeric",
    });
  } catch {
    return iso;
  }
}

/** Split a sighting note into a serif headline (first line) and an optional
 *  quote (the full note, capped at 100 chars). The quote is omitted when it
 *  would simply repeat the headline (a single short line) so a card never
 *  shows the same text twice. */
function noteParts(note: string | null): { headline: string; quote: string | null } {
  const trimmed = note?.trim();
  if (!trimmed) return { headline: "A moment on safari", quote: null };
  const firstLine = trimmed.split(/\n/)[0].trim();
  const headline = firstLine ? truncate(firstLine, HEADLINE_MAX) : "A moment on safari";
  const quote = truncate(trimmed, QUOTE_MAX);
  // Skip a redundant quote that would just echo the headline.
  const showQuote = quote !== headline && quote !== firstLine;
  return { headline, quote: showQuote ? quote : null };
}

export function InstagramExport({ sightings, caseData, favoriteIds }: InstagramExportProps): ReactElement {
  // Watermark brand: the traveller's name when present, else the Wanderlust
  // house brand — the payload carries no operator/company display name.
  const brand = caseData.client.name?.trim() || "Wanderlust";
  const resolvedFavs = favoriteIds ?? readPhotoFavorites(caseData.id);
  const orderedSightings = sortSightingsWithFavorites(sightings, resolvedFavs);

  if (orderedSightings.length === 0) {
    return (
      <div className="igx-empty" data-component-id="instagram-empty">
        Captured moments will appear here after your safari
      </div>
    );
  }

  return (
    <div className="igx" data-component-id="instagram-export">
      <div className="igx-head">
        <h2 className="igx-title serif">Share your safari</h2>
        <p className="igx-sub">Your story, ready for Instagram</p>
      </div>
      <div className="igx-grid">
        {orderedSightings.map((sighting, i) => (
          <StoryCard
            key={sighting.id}
            sighting={sighting}
            brand={brand}
            variant={GRADIENT_VARIANTS[i % GRADIENT_VARIANTS.length]}
            isFavorite={isPhotoFavorited(resolvedFavs, sighting.id)}
          />
        ))}
      </div>
    </div>
  );
}

function StoryCard({
  sighting,
  brand,
  variant,
  isFavorite = false,
}: {
  sighting: SightingRecord;
  brand: string;
  variant: GradientVariant;
  isFavorite?: boolean;
}): ReactElement {
  const [showHint, setShowHint] = useState(false);
  const [confirmed, setConfirmed] = useState(false);
  const { headline, quote } = noteParts(sighting.note);
  const photoUrl = sightingSurfaceUrl(sighting, "instagram_export");
  const variantClass =
    variant === "terracotta"
      ? "igx-card--terracotta"
      : variant === "purpleGold"
        ? "igx-card--purplegold"
        : "igx-card--minimal";

  return (
    <div className="igx-cell">
      <article
        className={`igx-card ${variantClass}`}
        data-component-id={`igx-card-${sighting.id}`}
        aria-label={`Instagram story card: ${headline}`}
      >
        {photoUrl && (
          <div
            className="igx-photo"
            role="img"
            aria-label="Safari moment photo"
            style={{ backgroundImage: `url(${photoUrl})` }}
          />
        )}
        <div className="igx-scrim" aria-hidden="true" />
        <div className="igx-inner">
          {isFavorite && <span className="igx-fav-badge">Favorite</span>}
          <h3 className="igx-species serif">{headline}</h3>
          <div className="igx-meta">
            <span className="igx-date">{formatStoryDate(sighting.captured_at)}</span>
          </div>
          {quote && <p className="igx-note">&ldquo;{quote}&rdquo;</p>}
          <span className="igx-watermark">Safari by {brand}</span>
        </div>
      </article>
      <div className="igx-actions">
        <button
          type="button"
          className="igx-share-btn"
          data-component-id={`igx-share-${sighting.id}`}
          aria-expanded={showHint}
          onClick={() => {
            if (!confirmed) { setConfirmed(true); setShowHint(true); return; }
            setShowHint((v) => !v);
          }}
        >
          {showHint ? "Hide tip" : confirmed ? "Share" : "Review before sharing"}
        </button>
        {showHint && (
          <p className="igx-hint" data-component-id={`igx-hint-${sighting.id}`}>
            This card excludes your exact location. Screenshot it and share to Instagram Stories
          </p>
        )}
      </div>
    </div>
  );
}
