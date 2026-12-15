/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * POST_TRIP view (plan §Phase C Task 35) — the welcome-home hub shown when
 * `safariCase.current_step === "POST_TRIP"`. Renders strictly from the
 * authoritative `safariCase` payload: a warm "Welcome home" hero with trip
 * stats, the memoir download card, a read-only journal timeline, an inline
 * campfire chat with Zaabu (Task 34's CampfireChat widget), a star-rating
 * prompt, and an Instagram Story share grid (Task 37's InstagramExport
 * component).
 *
 * Everything renders from the server payload; the star rating persists via
 * `POST /api/cases/{id}/rating` (Task 35) — the form posts the rating, then
 * renders a read-only "thank you" state, and stays disabled once a
 * `rating_submitted` event is present in the case's event feed.
 *
 * Design ref: Wanderlust tokens — purple primary, terracotta accents, gold
 * highlights, cream surface, Georgia display headings, 12px-radius cards.
 */

import { useRef, useState } from "react";
import type { MouseEvent, ReactElement } from "react";
import { ThinkingOrb } from "thinking-orbs";

import { memoirDownloadUrl, submitRating } from "../api";
import { readPhotoFavorites } from "../lib/photoFavorites";
import type { CaseEnvelope, CaseEventRecord, SafariCase } from "../types";
import { CampfireChat } from "./CampfireChat";
import { InstagramExport } from "./InstagramExport";
import { JournalTimeline } from "./JournalTimeline";
import { MomentPlayer } from "./MomentPlayer";
import { SafariFolioCard } from "./SafariFolioCard";
import { SafariPassCard } from "./SafariPassCard";
import { SofiaPortraitHero } from "./SofiaPortraitHero";
import { Stepper } from "./Stepper";
import { DynamicIslandToast } from "./TripHubBar";
import { TripPhotosGallery } from "./TripPhotosGallery";
import { MemoirPreview } from "../story/MemoirPreview";
import { nextPostTripAction, PostTripNextAction } from "../story/PostTripNextAction";

type PostTripViewProps = {
  case: SafariCase;
  proposalToken?: string | null;
  /** The case's audit-log events (used to detect an already-submitted rating). */
  events: CaseEventRecord[];
  /** Refresh the authoritative case payload + events (called after the rating
   *  is submitted and after the memoir download is initiated so server state
   *  stays fresh). */
  onRefresh: () => void;
  onCaseUpdated?: (envelope: CaseEnvelope) => void;
  /** Switch to the universal 3D globe / God's Eye View replay. */
  onOpenGlobe?: () => void;
  onOpenChat?: () => void;
};

/** "Sat 12 Jul" — UTC-safe for a `YYYY-MM-DD` travel date. */
function formatTravelDate(iso: string): string {
  try {
    const [year, month, day] = iso.split("-").map(Number);
    return new Date(Date.UTC(year, month - 1, day)).toLocaleDateString(undefined, {
      weekday: "short",
      day: "numeric",
      month: "short",
      timeZone: "UTC",
    });
  } catch {
    return iso;
  }
}

/** "12 Jul" — short day + month for an ISO datetime (e.g. `trip_ended_at`). */
function formatIsoDateShort(iso: string): string {
  try {
    return new Date(iso).toLocaleDateString(undefined, { day: "numeric", month: "short" });
  } catch {
    return iso;
  }
}

/** One-line trip-date summary from the start (`travel_date`) and end
 *  (`trip_ended_at`), falling back to the preferred travel month, then to a
 *  neutral default when neither is present. */
function tripDateSummary(safariCase: SafariCase): string {
  const start = safariCase.travel_date;
  const end = safariCase.trip_ended_at ?? null;
  if (start && end) return `${formatTravelDate(start)} – ${formatIsoDateShort(end)}`;
  if (start) return `From ${formatTravelDate(start)}`;
  if (end) return `Until ${formatIsoDateShort(end)}`;
  if (safariCase.preferences?.travel_month) return safariCase.preferences.travel_month;
  return "Your safari";
}

/** Distinct logged locations, rounded to ~1 km so a herd tracked across one
 *  waterhole counts as one place, not a dozen. Honest proxy for "places
 *  visited" — the payload carries no park names, so this never overstates. */
function placesVisited(safariCase: SafariCase): number {
  const seen = new Set<string>();
  for (const s of safariCase.sightings) {
    if (s.lat == null || s.lng == null) continue;
    seen.add(`${s.lat.toFixed(2)},${s.lng.toFixed(2)}`);
  }
  return seen.size;
}

export function PostTripView({
  case: safariCase,
  proposalToken,
  events,
  onRefresh,
  onCaseUpdated,
  onOpenGlobe,
  onOpenChat,
}: PostTripViewProps): ReactElement {
  const name = safariCase.client.name ?? null;
  const sightingCount = safariCase.sightings.length;
  const placeCount = placesVisited(safariCase);
  const dates = tripDateSummary(safariCase);
  const passDialogRef = useRef<HTMLDialogElement | null>(null);

  const memoirArtifactId = safariCase.memoir_artifact_id ?? null;
  const memoirReady = memoirArtifactId != null;
  const [replayCompleted, setReplayCompleted] = useState(false);
  const [memoirRead, setMemoirRead] = useState(false);
  const [favoriteIds, setFavoriteIds] = useState<string[]>(() => readPhotoFavorites(safariCase.id));
  const [islandToast, setIslandToast] = useState<string | null>(null);
  const islandTimerRef = useRef<number | null>(null);

  function showIslandToast(msg: string): void {
    setIslandToast(msg);
    if (typeof window !== "undefined") {
      if (islandTimerRef.current) window.clearTimeout(islandTimerRef.current);
      islandTimerRef.current = window.setTimeout(() => setIslandToast(null), 2400);
    }
  }
  const action = nextPostTripAction({
    hasMemories: sightingCount > 0, replayCompleted, reflectionOpen: false,
    memoirReady, memoirRead, rated: events.some((event) => event.kind === "rating_submitted"),
  });
  const takeNextAction = () => {
    const id = action === "relive" ? "moment-reel" : action === "reflect" ? "campfire" : action === "memoir" ? "memoir-preview" : action === "feedback" ? "rating" : "instagram-export";
    document.getElementById(id)?.scrollIntoView({ behavior: "smooth", block: "start" });
    if (action === "relive") setReplayCompleted(true);
    if (action === "memoir") setMemoirRead(true);
  };

  const photoSightings = (safariCase.sightings ?? []).filter((s) => s.photo.has_photo && s.photo.url);
  const posttripHeroUrl = photoSightings[0]?.photo.url ?? null;
  const packageTitle = safariCase.booking?.package_name || null;
  const activePrompt = safariCase.campfire_prompts?.[0]?.prompt_text ?? "Share your quietest moment from the savannah or forest with Zaabu.";

  function jumpSection(id: string): void {
    document.getElementById(id)?.scrollIntoView({ behavior: "smooth", block: "start" });
  }

  function onPassBackdropClick(e: MouseEvent<HTMLDialogElement>): void {
    if (e.target === e.currentTarget) {
      passDialogRef.current?.close?.();
    }
  }

  return (
    <div className="phone posttrippage sofia-posttrip">
      <Stepper currentStep={safariCase.current_step} />

      {/* Sofia Lane Editorial Showcase Shell */}
      <div className="sofia-posttrip-stage" data-component-id="sofia-posttrip-stage">
        <div className="sofia-posttrip-main">
          <SofiaPortraitHero
            safariCase={safariCase}
            proposalToken={proposalToken}
            onCaseUpdated={onCaseUpdated}
            variant="editorial"
            heading={name ? `Welcome home, ${name}` : "Welcome home"}
            badgeLabel={packageTitle || "Safari Memoir"}
            subtitle={`${dates} · ${placeCount} ${placeCount === 1 ? "Place" : "Places"} · ${sightingCount} ${sightingCount === 1 ? "Sighting" : "Sightings"}`}
            tagline={
              packageTitle
                ? `Your ${packageTitle} memories, field journal, and 3D diorama memoir ready to relive and share.`
                : "Sharing your wildlife moments, trails, and fireside reflections with Zaabu."
            }
            actions={
              <div className="sofia-cta-cluster">
                {memoirReady ? (
                  <a
                    className="sofia-pill-primary"
                    href={memoirDownloadUrl(safariCase.id)}
                    download
                    onClick={() => onRefresh()}
                  >
                    Download Memoir PDF
                  </a>
                ) : (
                  <button
                    type="button"
                    className="sofia-pill-primary"
                    onClick={() => jumpSection("memoir-preview")}
                  >
                    View Memoir Preview
                  </button>
                )}
                <button
                  type="button"
                  className="sofia-pill-secondary"
                  onClick={() => (onOpenGlobe ? onOpenGlobe() : jumpSection("journey-map-replay"))}
                >
                  Replay 3D Journey
                </button>
                <div className="sofia-inline-stats" aria-label="Trip summary">
                  <span className="sofia-stat-pill" data-component-id="stat-places-visited">
                    <strong className="n">{placeCount}</strong>
                    <span className="l">{placeCount === 1 ? "Place visited" : "Places visited"}</span>
                  </span>
                  <span className="sofia-stat-pill" data-component-id="stat-sightings">
                    <strong className="n">{sightingCount}</strong>
                    <span className="l">{sightingCount === 1 ? "Sighting" : "Sightings"}</span>
                  </span>
                </div>
              </div>
            }
          />

          {/* Sofia Lane "My Travel Diaries" Bento + 3 Stacked Cards */}
          <div className="sofia-bento-row">
            <button
              type="button"
              className="sofia-featured-diary"
              onClick={() => jumpSection("journal-timeline")}
              style={
                posttripHeroUrl
                  ? {
                      backgroundImage: `linear-gradient(180deg, rgba(16, 26, 20, 0.14) 22%, rgba(16, 26, 20, 0.84) 100%), url('${posttripHeroUrl}')`,
                    }
                  : undefined
              }
              data-component-id="card-sofia-diaries"
            >
              <span className="sofia-featured-tag">
                <svg width="11" height="11" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
                  <path d="M12 2L14.8 9.2L22 12L14.8 14.8L12 22L9.2 14.8L2 12L9.2 9.2Z" />
                </svg>
                Featured
              </span>
              <div className="sofia-featured-copy">
                <h3 className="serif">My Safari Diaries</h3>
                <p>
                  {sightingCount > 0
                    ? `Relive ${sightingCount} logged wildlife moments across your route.`
                    : "Your field journal and highlights curated in chronological order."}
                </p>
              </div>
              <span className="sofia-coral-circle" aria-hidden="true">
                <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4">
                  <path d="M5 12h14M13 5l7 7-7 7" strokeLinecap="round" strokeLinejoin="round" />
                </svg>
              </span>
            </button>

            <div className="sofia-link-stack">
              <button
                type="button"
                className="sofia-stack-row"
                onClick={() => passDialogRef.current?.showModal?.()}
                data-component-id="btn-posttrip-open-pass"
              >
                <span className="sofia-stack-icon coral" aria-hidden="true">
                  <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                    <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z" />
                  </svg>
                </span>
                <span className="sofia-stack-copy">
                  <strong>Safari Pass &amp; Permits</strong>
                  <small>{(safariCase.travel_documents?.length ?? 0) > 0 ? `${safariCase.travel_documents?.length} saved documents` : "Add stamps, visas & passes"}</small>
                </span>
                <span className="sofia-stack-chev" aria-hidden="true">&gt;</span>
              </button>

              <button
                type="button"
                className="sofia-stack-row"
                onClick={() => jumpSection("journey-map-replay")}
              >
                <span className="sofia-stack-icon forest" aria-hidden="true">
                  <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                    <polygon points="1 6 1 22 8 18 16 22 23 18 23 2 16 6 8 2 1 6" />
                    <line x1="8" y1="2" x2="8" y2="18" />
                    <line x1="16" y1="6" x2="16" y2="22" />
                  </svg>
                </span>
                <span className="sofia-stack-copy">
                  <strong>Trail &amp; Memoir Map</strong>
                  <small>Explore your path in 2D or 3D terrain</small>
                </span>
                <span className="sofia-stack-chev" aria-hidden="true">&gt;</span>
              </button>

              <button
                type="button"
                className="sofia-stack-row"
                onClick={() => jumpSection("instagram-export")}
              >
                <span className="sofia-stack-icon ivory" aria-hidden="true">
                  <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                    <rect x="3" y="3" width="18" height="18" rx="4" />
                    <circle cx="12" cy="12" r="4" />
                    <circle cx="17.5" cy="6.5" r="1" />
                  </svg>
                </span>
                <span className="sofia-stack-copy">
                  <strong>Story Export &amp; Gallery</strong>
                  <small>Shareable highlights and guest rating</small>
                </span>
                <span className="sofia-stack-chev" aria-hidden="true">&gt;</span>
              </button>
            </div>
          </div>

          {/* Sofia Lane "Now Playing" inspired Zaabu Campfire Dark Studio Bar */}
          <div className="sofia-zaabu-bar" data-component-id="bar-sofia-zaabu-studio">
            <div className="sofia-zaabu-orb-wrap" aria-hidden="true">
              <ThinkingOrb state="breathing" size={20} theme="dark" />
            </div>
            <div className="sofia-zaabu-copy">
              <span className="sofia-zaabu-eyebrow">Campfire Companion</span>
              <strong>{activePrompt}</strong>
              <small>Zaabu · Safari Reflection Studio</small>
            </div>
            <div className="sofia-waveform" aria-hidden="true">
              <span />
              <span />
              <span />
              <span />
              <span />
              <span />
              <span />
            </div>
            <button
              type="button"
              className="sofia-zaabu-jump"
              onClick={() => (onOpenChat ? onOpenChat() : jumpSection("campfire"))}
              aria-label="Open Zaabu campfire studio"
              data-component-id="btn-sofia-zaabu-jump"
            >
              <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4" aria-hidden="true">
                <path d="M5 12h14M13 5l7 7-7 7" strokeLinecap="round" strokeLinejoin="round" />
              </svg>
            </button>
          </div>

          {/* 4-Up Square Photo Memories Filmstrip */}
          <div className="sofia-photo-strip" aria-label="Safari memory snapshots">
            {[0, 1, 2, 3].map((slot) => {
              const s = photoSightings[slot];
              return (
                <button
                  key={`strip-${slot}`}
                  type="button"
                  className="sofia-photo-tile"
                  onClick={() => jumpSection(s ? "moment-reel" : "journal-timeline")}
                >
                  {s?.photo.url ? (
                    <img src={s.photo.url} alt={s.note || "Safari memory"} />
                  ) : (
                    <span className="sofia-tile-note">
                      <strong className="serif">Day {slot + 1}</strong>
                      <small>{packageTitle || "Safari Archive"}</small>
                    </span>
                  )}
                </button>
              );
            })}
          </div>
        </div>

        {/* Floating Dark Capsule Side Rail matching Sofia Lane */}
        <aside className="sofia-side-rail" aria-label="Post-trip quick navigation">
          <button type="button" className="sofia-rail-dot active" onClick={() => jumpSection("journal-timeline")} title="My Diaries" aria-label="My Diaries">
            <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
              <path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20" />
              <path d="M6.5 2H20v20H6.5A2.5 2.5 0 0 1 4 19.5v-15A2.5 2.5 0 0 1 6.5 2z" />
            </svg>
          </button>
          <button type="button" className="sofia-rail-dot" onClick={() => jumpSection("journey-map-replay")} title="3D Replay" aria-label="3D Replay">
            <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
              <circle cx="12" cy="12" r="10" />
              <path d="M2 12h20" />
            </svg>
          </button>
          <button type="button" className="sofia-rail-dot" onClick={() => jumpSection("campfire")} title="Zaabu Campfire" aria-label="Zaabu Campfire">
            <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
              <path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z" />
            </svg>
          </button>
          <button type="button" className="sofia-rail-dot" onClick={() => jumpSection("memoir-preview")} title="Memoir PDF" aria-label="Memoir PDF">
            <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
              <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
              <path d="M14 2v6h6" />
            </svg>
          </button>
          <button type="button" className="sofia-rail-dot" onClick={() => passDialogRef.current?.showModal?.()} title="Safari Pass & Permits" aria-label="Safari Pass and Permits">
            <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
              <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z" />
            </svg>
          </button>
          <button type="button" className="sofia-rail-dot" onClick={() => jumpSection("instagram-export")} title="Share Highlights" aria-label="Share Highlights">
            <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
              <rect x="3" y="3" width="18" height="18" rx="4" />
              <circle cx="12" cy="12" r="4" />
            </svg>
          </button>
        </aside>
      </div>

      {/* Modal for Safari Pass & uploaded permits inside Post-Trip */}
      <dialog
        ref={passDialogRef}
        className="safari-doc-dialog safari-pass-modal"
        closedby="any"
        aria-label="Safari Pass and Permits Vault"
        onClick={onPassBackdropClick}
      >
        <div className="safari-doc-dialog-head">
          <h3 className="serif">Your Safari Pass &amp; Keepsakes</h3>
          <button
            type="button"
            className="safari-doc-close-btn"
            onClick={() => passDialogRef.current?.close?.()}
            aria-label="Close Safari Pass modal"
          >
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" aria-hidden="true">
              <path d="M6 6l12 12M18 6 6 18" strokeLinecap="round" />
            </svg>
          </button>
        </div>
        <SafariPassCard
          safariCase={safariCase}
          proposalToken={proposalToken}
          onCaseUpdated={onCaseUpdated}
        />
      </dialog>

      <PostTripNextAction action={action} onChoose={takeNextAction} />

      <section id="moment-reel">
        <h2 className="sec serif">
          Your moment reel <small>relive every sighting</small>
        </h2>
        <MomentPlayer sightings={safariCase.sightings || []} />
      </section>

      <section id="journey-map-replay">
        <h2 className="sec serif">
          Your journey in 3D <small>Safari Globe &amp; trail replay</small>
        </h2>
        <div className="posttrip-card" style={{ padding: "18px", background: "#fdfbf7", border: "1px solid #e8dec8", borderRadius: "12px", display: "flex", flexDirection: "column", gap: "12px" }}>
          <p style={{ margin: 0, color: "#4a3b2c", fontSize: "14px", lineHeight: "1.5" }}>
            Replay your complete {packageTitle ? `${packageTitle} expedition` : "safari expedition"}: track wildlife sightings, witness videos, and lodges across your journey in photorealistic 3D terrain.
          </p>
          <div style={{ display: "flex", gap: "10px", flexWrap: "wrap" }}>
            <button
              type="button"
              className="btn-primary"
              style={{
                display: "inline-flex",
                alignItems: "center",
                gap: "8px",
                padding: "10px 18px",
                background: "#15803d",
                color: "#fff",
                borderRadius: "8px",
                fontWeight: 600,
                fontSize: "14px",
                border: "none",
                cursor: "pointer",
                boxShadow: "0 2px 6px rgba(0,0,0,0.08)",
              }}
              onClick={() => onOpenGlobe?.()}
            >
              <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
                <circle cx="12" cy="12" r="10" />
                <path d="M12 2a14.5 14.5 0 0 0 0 20 14.5 14.5 0 0 0 0-20" />
                <path d="M2 12h20" />
              </svg>
              Explore Journey in 3D
            </button>
            <button
              type="button"
              style={{
                display: "inline-flex",
                alignItems: "center",
                gap: "8px",
                padding: "10px 18px",
                background: "#fff",
                color: "#2c2417",
                border: "1px solid #d8cfc0",
                borderRadius: "8px",
                fontWeight: 600,
                fontSize: "14px",
                cursor: "pointer",
              }}
              onClick={() => {
                const url = new URL(window.location.href);
                url.searchParams.set("view", "map");
                url.searchParams.set("mode", "post_trip");
                window.location.assign(url.toString());
              }}
            >
              <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" style={{ marginRight: "6px", verticalAlign: "-2px" }} aria-hidden="true">
                <polygon points="1 6 1 22 8 18 16 22 23 18 23 2 16 6 8 2 1 6" />
                <line x1="8" y1="2" x2="8" y2="18" />
                <line x1="16" y1="6" x2="16" y2="22" />
              </svg>
              Open 2D Trail Explorer
            </button>
          </div>
        </div>
      </section>

      <section>
        <h2 className="sec serif">Your safari memoir</h2>
        <div id="memoir-preview"><MemoirPreview caseId={safariCase.id} /></div>
        {memoirReady ? (
          <MemoirCard safariCase={safariCase} onRefresh={onRefresh} />
        ) : (
          <MemoirPendingCard />
        )}
      </section>

      {(safariCase.folio || safariCase.payment) && (
        <section id="trip-folio">
          <h2 className="sec serif">Trip Folio &amp; Receipts</h2>
          <SafariFolioCard
            safariCase={safariCase}
            proposalToken={proposalToken}
            onRefresh={onRefresh}
            onCaseUpdated={onCaseUpdated}
          />
        </section>
      )}

      <section id="journal-timeline">
        <h2 className="sec serif">
          Your journal <small>every moment you logged</small>
        </h2>
        <JournalTimeline
          sightings={safariCase.sightings}
          pendingEntries={[]}
          events={[]}
          onDiscardFailed={() => undefined}
          readOnly
        />
      </section>

      <section id="campfire">
        <h2 className="sec serif">Reflect on your journey</h2>
        <CampfireChat caseData={safariCase} />
      </section>

      <section id="rating">
        <h2 className="sec serif">How was your safari?</h2>
        <StarRating safariCase={safariCase} events={events} onRefresh={onRefresh} />
      </section>

      <section id="instagram-export">
        <DynamicIslandToast message={islandToast} />
        <div style={{ marginBottom: "18px" }}>
          <TripPhotosGallery
            safariCase={safariCase}
            readOnly
            onFavoriteChange={setFavoriteIds}
            onNotify={showIslandToast}
          />
        </div>
        <InstagramExport sightings={safariCase.sightings || []} caseData={safariCase} favoriteIds={favoriteIds} />
      </section>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Memoir download card
// ---------------------------------------------------------------------------

function MemoirCard({
  safariCase,
  onRefresh,
}: {
  safariCase: SafariCase;
  onRefresh: () => void;
}): ReactElement {
  const version = safariCase.memoir_version ?? 1;
  const generatedAt = safariCase.memoir_generated_at ?? null;
  return (
    <div className="posttrip-card memoir-card" data-component-id="memoir-download-card">
      <div className="memoir-icon" aria-hidden="true">
        <svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="#fff" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
          <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
          <path d="M14 2v6h6" />
          <path d="M9 13h6M9 17h4" />
        </svg>
      </div>
      <div className="memoir-body">
        <div className="memoir-title serif">Your Safari Memoir</div>
        <div className="memoir-meta">
          A beautifully bound PDF of your journey
          {generatedAt ? ` · generated ${formatIsoDateShort(generatedAt)}` : ""}
          {version > 1 ? ` · v${version}` : ""}
        </div>
      </div>
      <a
        className="btn-primary memoir-download"
        data-component-id="btn-download-memoir"
        href={memoirDownloadUrl(safariCase.id)}
        download
        onClick={() => onRefresh()}
      >
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="#fff" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <path d="M12 3v12M7 10l5 5 5-5" />
          <path d="M5 21h14" />
        </svg>
        Download
      </a>
    </div>
  );
}

function MemoirPendingCard(): ReactElement {
  return (
    <div className="posttrip-card memoir-pending" data-component-id="memoir-pending-card">
      <div className="memoir-icon crafting" aria-hidden="true">
        <span className="memoir-spin" />
        <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="#fff" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
          <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
          <path d="M14 2v6h6" />
        </svg>
      </div>
      <div className="memoir-body">
        <div className="memoir-title serif">Your memoir is being crafted…</div>
        <div className="memoir-meta">
          Zaabu is weaving your sightings, photos and notes into a keepsake PDF. We'll let you know the
          moment it's ready to download.
        </div>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Star rating — persisted via `POST /api/cases/{id}/rating` (Task 35). The
// form posts the rating and flips to a read-only "thank you" state; once a
// `rating_submitted` event is present in the event feed (e.g. on reload) the
// form stays in that submitted state and is never shown again.
// ---------------------------------------------------------------------------

function StarIcon({ filled }: { filled: boolean }): ReactElement {
  return (
    <svg
      width="22"
      height="22"
      viewBox="0 0 24 24"
      fill="currentColor"
      aria-hidden="true"
      className={filled ? "star on" : "star"}
    >
      <path d="M12 2.5l2.9 6.1 6.6.9-4.8 4.6 1.2 6.6L12 18.6 6.1 21.3l1.2-6.6L2.5 9.5l6.6-.9z" />
    </svg>
  );
}

function StarRating({
  safariCase,
  events,
  onRefresh,
}: {
  safariCase: SafariCase;
  events: CaseEventRecord[];
  onRefresh: () => void;
}): ReactElement {
  const [rating, setRating] = useState(0);
  const [hover, setHover] = useState(0);
  const [comment, setComment] = useState("");
  const [shareTrailConsent, setShareTrailConsent] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);
  // Set only after a successful POST this session — the client-redacted event
  // feed carries no stars, so on reload we know "already submitted" but not
  // the value; this preserves the just-submitted stars for the thank-you view.
  const [submittedStars, setSubmittedStars] = useState(0);

  const name = safariCase.client.name ?? null;
  const alreadySubmitted = events.some((e) => e.kind === "rating_submitted");
  const done = submittedStars > 0 || alreadySubmitted;
  const active = hover || rating;

  async function handleSubmit() {
    if (rating === 0 || submitting) return;
    setSubmitting(true);
    setSubmitError(null);
    try {
      await submitRating(safariCase.id, rating, comment.trim() || null, shareTrailConsent);
      setSubmittedStars(rating);
      // Sync the authoritative case + event feed so the `rating_submitted`
      // event lands (and `alreadySubmitted` takes over on the next render).
      onRefresh();
    } catch (err) {
      setSubmitError(err instanceof Error ? err.message : "Failed to submit rating");
    } finally {
      setSubmitting(false);
    }
  }

  if (done) {
    return (
      <div className="posttrip-card rating-thanks" data-component-id="rating-thanks-card">
        <div className="thanks-check" aria-hidden="true">
          <svg width="20" height="20" viewBox="0 0 24 24" fill="none">
            <path d="m5 12.5 4.5 4.5L19 7.5" stroke="#fff" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round" />
          </svg>
        </div>
        <div>
          <div className="thanks-title serif">Asante{name ? `, ${name}` : ""}!</div>
          <p className="thanks-sub">Your feedback means the world to us — it shapes every safari we craft.</p>
          {submittedStars > 0 && (
            <div className="rating-stars readonly" aria-label={`Your rating: ${submittedStars} out of 5`}>
              {[1, 2, 3, 4, 5].map((n) => (
                <StarIcon key={n} filled={n <= submittedStars} />
              ))}
            </div>
          )}
        </div>
      </div>
    );
  }

  return (
    <div className="posttrip-card rating-card" data-component-id="rating-card">
      <div className="rating-stars" role="radiogroup" aria-label="Rate your safari from 1 to 5 stars">
        {[1, 2, 3, 4, 5].map((n) => (
          <button
            key={n}
            type="button"
            className={`star${n <= active ? " on" : ""}`}
            data-component-id={`star-${n}`}
            aria-label={`${n} star${n === 1 ? "" : "s"}`}
            aria-checked={rating === n}
            role="radio"
            disabled={submitting}
            onMouseEnter={() => setHover(n)}
            onMouseLeave={() => setHover(0)}
            onClick={() => setRating(n)}
          >
            <svg width="28" height="28" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
              <path d="M12 2.5l2.9 6.1 6.6.9-4.8 4.6 1.2 6.6L12 18.6 6.1 21.3l1.2-6.6L2.5 9.5l6.6-.9z" />
            </svg>
          </button>
        ))}
      </div>
      <textarea
        className="rating-comment"
        data-component-id="input-rating-comment"
        placeholder="Tell us about your favourite moment (optional)…"
        rows={3}
        value={comment}
        disabled={submitting}
        onChange={(e) => setComment(e.target.value)}
      />
      <label className="rating-consent" data-component-id="checkbox-share-trail-consent">
        <input
          type="checkbox"
          checked={shareTrailConsent}
          disabled={submitting}
          onChange={(e) => setShareTrailConsent(e.target.checked)}
        />
        <span>
          Share my anonymized route with future travellers on this package. No name, email, or
          trip details are ever included — just the path on the map.
        </span>
      </label>
      <button
        type="button"
        className="btn-primary rating-submit"
        data-component-id="btn-submit-rating"
        disabled={rating === 0 || submitting}
        onClick={() => void handleSubmit()}
      >
        {submitting ? "Submitting…" : "Submit feedback"}
      </button>
      {submitError && <div className="rating-error">{submitError}</div>}
      {rating > 0 && !submitError && (
        <div className="honest">
          Your rating helps your outfitter and future travellers. Thank you for sharing.
        </div>
      )}
    </div>
  );
}
