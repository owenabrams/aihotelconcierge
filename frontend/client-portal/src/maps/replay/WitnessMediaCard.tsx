/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * World-Pinned Witness & Sighting Media Callout Card.
 *
 * Ported 1:1 from Bilawal Sidhu's gods-eye-view:
 * - src/data/bhoteKoshiEmbeddedMedia.js (worldToWindowCoordinates screen projection,
 *   behind-camera dot-product culling, lane-aware card placement, SVG leader line
 *   with terrain anchor ring, and trimmed YouTube/video playback).
 * - src/data/bhoteKoshiEvent.js (deferEvidenceUntilCameraSettled & beat navigation).
 */

import { useEffect, useRef, useState } from "react";
import type { ReactElement } from "react";
import { getStoredToken } from "../../api";
import type { JourneyStoryItem } from "../../types";
import { resolveAuthorizedMediaUrl, resolveClientPortalUrl } from "../../lib/assetUrl";

type CesiumModule = typeof import("cesium");

type Props = {
  stop: JourneyStoryItem | null;
  viewer?: import("cesium").Viewer;
  Cesium?: CesiumModule;
  beatNumber?: number;
  totalBeats?: number;
  isSettled?: boolean;
  forceCollapsed?: boolean;
  onClose?: () => void;
  onResumeTour?: () => void;
  onStepBeat?: (delta: number) => void;
  onUserInteract?: () => void;
  /** In-map editing capability */
  isEditMode?: boolean;
  onSaveBeat?: (payload: {
    id: string;
    title: string;
    note: string;
    day: number;
    photo_url?: string | null;
    video_url?: string | null;
    clip_in_sec?: number | null;
    clip_out_sec?: number | null;
  }) => Promise<void> | void;
};

type ScreenLayout = {
  visible: boolean;
  anchorX: number;
  anchorY: number;
  cardLeft: number;
  cardTop: number;
  cardWidth: number;
  leaderPath: string;
};

function clamp(val: number, min: number, max: number): number {
  return Math.max(min, Math.min(max, val));
}

export function extractEmbedUrl(
  url: string | null | undefined,
  clipInSec?: number,
  clipOutSec?: number,
): {
  type: "youtube" | "vimeo" | "video" | null;
  embedUrl: string | null;
  sourceUrl: string | null;
  clipRangeLabel: string | null;
} {
  if (!url) return { type: null, embedUrl: null, sourceUrl: null, clipRangeLabel: null };
  const trimmed = url.trim();

  // Parse optional start/end query params from URL if not explicitly provided
  let startSec = clipInSec;
  let endSec = clipOutSec;
  try {
    const parsed = new URL(trimmed);
    const sParam = parsed.searchParams.get("start") || parsed.searchParams.get("t");
    const eParam = parsed.searchParams.get("end");
    if (startSec == null && sParam) {
      const n = parseInt(sParam.replace(/s$/i, ""), 10);
      if (Number.isFinite(n) && n >= 0) startSec = n;
    }
    if (endSec == null && eParam) {
      const n = parseInt(eParam.replace(/s$/i, ""), 10);
      if (Number.isFinite(n) && n > 0) endSec = n;
    }
  } catch {
    // ignore URL parse failure
  }

  const ytMatch = trimmed.match(
    /(?:youtube\.com\/(?:watch\?v=|embed\/|shorts\/)|youtu\.be\/)([a-zA-Z0-9_-]{11})/,
  );
  if (ytMatch) {
    const videoId = ytMatch[1];
    const params = new URLSearchParams({
      playsinline: "1",
      rel: "0",
      modestbranding: "1",
      autoplay: "1",
      mute: "1",
    });
    if (typeof startSec === "number" && startSec > 0) {
      params.set("start", String(Math.floor(startSec)));
    }
    if (typeof endSec === "number" && endSec > (startSec ?? 0)) {
      params.set("end", String(Math.ceil(endSec)));
    }
    const formatSec = (s: number) =>
      `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
    const clipRangeLabel =
      typeof startSec === "number" && typeof endSec === "number"
        ? `Clip ${formatSec(startSec)}–${formatSec(endSec)}`
        : typeof startSec === "number" && startSec > 0
        ? `From ${formatSec(startSec)}`
        : null;
    return {
      type: "youtube",
      embedUrl: `https://www.youtube-nocookie.com/embed/${videoId}?${params.toString()}`,
      sourceUrl: `https://www.youtube.com/watch?v=${videoId}${startSec ? `&t=${Math.floor(startSec)}s` : ""}`,
      clipRangeLabel,
    };
  }

  const vimeoMatch = trimmed.match(/vimeo\.com\/(?:video\/)?([0-9]+)/);
  if (vimeoMatch) {
    return {
      type: "vimeo",
      embedUrl: `https://player.vimeo.com/video/${vimeoMatch[1]}?autoplay=1&muted=1`,
      sourceUrl: trimmed,
      clipRangeLabel: null,
    };
  }

  if (/\.(mp4|webm|mov)(\?.*)?$/i.test(trimmed)) {
    return { type: "video", embedUrl: trimmed, sourceUrl: trimmed, clipRangeLabel: null };
  }

  return { type: null, embedUrl: null, sourceUrl: null, clipRangeLabel: null };
}

function findVideoSource(stop: JourneyStoryItem): {
  type: "youtube" | "vimeo" | "video" | null;
  embedUrl: string | null;
  sourceUrl: string | null;
  clipRangeLabel: string | null;
  cleanDescription: string;
} {
  const rawDesc = stop.description || "Field observation recorded on trail.";
  const urlRegex =
    /https?:\/\/(?:www\.)?(?:youtube\.com\/(?:watch\?[^\s]+|shorts\/[^\s]+|embed\/[^\s]+)|youtu\.be\/[^\s]+|vimeo\.com\/[^\s]+)/i;
  const cleanDescription = rawDesc.replace(urlRegex, "").replace(/\s{2,}/g, " ").trim();

  if ((stop as unknown as { video_url?: string }).video_url) {
    const res = extractEmbedUrl((stop as unknown as { video_url?: string }).video_url);
    if (res.embedUrl) return { ...res, cleanDescription };
  }

  if (stop.media) {
    for (const m of stop.media) {
      const res = extractEmbedUrl(m.url);
      if (res.embedUrl) return { ...res, cleanDescription };
    }
  }

  if (stop.description) {
    const match = stop.description.match(urlRegex);
    if (match) {
      const res = extractEmbedUrl(match[0]);
      if (res.embedUrl) return { ...res, cleanDescription };
    }
  }

  return {
    type: null,
    embedUrl: null,
    sourceUrl: null,
    clipRangeLabel: null,
    cleanDescription,
  };
}

const PHOTO_PRESETS = [
  { label: "Nile Camp", url: "/client/landing/nile-explorers-camp-morning.webp" },
  { label: "Safety Launch", url: "/client/landing/nile-safety-briefing-launch.webp" },
  { label: "Overtime Rapid", url: "/client/landing/nile-overtime-drop-grade5.webp" },
  { label: "Retrospect Wave", url: "/client/landing/nile-retrospect-wave-grade4.webp" },
  { label: "Bubugo Island", url: "/client/landing/nile-bubugo-island-rapids.webp" },
  { label: "Pineapple Feast", url: "/client/landing/nile-midway-pineapple-feast.webp" },
  { label: "The Bad Place", url: "/client/landing/nile-the-bad-place-itanda.webp" },
  { label: "Vengeance Rapid", url: "/client/landing/nile-vengeance-rapid-grade5.webp" },
  { label: "Takeout Wraps", url: "/client/landing/nile-takeout-wraps-beer.webp" },
  { label: "Sunset Nile", url: "/client/landing/nile-explorers-sunset-finish.webp" },
  { label: "Sunlit Mountain", url: "/client/landing/rwenzori-trail-sun.webp" },
  { label: "Crater Lake", url: "/client/landing/crater-lake.webp" },
  { label: "Migration", url: "/client/landing/migration-crossing.webp" },
];

export function WitnessMediaCard({
  stop,
  viewer,
  Cesium,
  beatNumber,
  totalBeats,
  isSettled = true,
  forceCollapsed = false,
  onClose,
  onResumeTour,
  onStepBeat,
  onUserInteract,
  isEditMode = false,
  onSaveBeat,
}: Props): ReactElement | null {
  const cardRef = useRef<HTMLElement>(null);
  const [layout, setLayout] = useState<ScreenLayout | null>(null);

  const [isEditing, setIsEditing] = useState(false);
  const [isCollapsed, setIsCollapsed] = useState(false);
  const [editTitle, setEditTitle] = useState(stop?.title || "");
  const [editNote, setEditNote] = useState("");
  const [editDay, setEditDay] = useState(stop?.day_number || 1);
  const [editPhotoUrl, setEditPhotoUrl] = useState("");
  const [editVideoUrl, setEditVideoUrl] = useState("");
  const [editStartSec, setEditStartSec] = useState<number | undefined>(undefined);
  const [editEndSec, setEditEndSec] = useState<number | undefined>(undefined);
  const [isSavingBeat, setIsSavingBeat] = useState(false);
  const [detectedFraming, setDetectedFraming] = useState<"portrait" | "landscape" | "square" | null>(
    null,
  );

  useEffect(() => {
    if (stop) {
      setEditTitle(stop.title || "");
      const vInfo = findVideoSource(stop);
      setEditNote(vInfo.cleanDescription || stop.description || "");
      setEditDay(stop.day_number || 1);
      setEditPhotoUrl(stop.media && stop.media.length > 0 ? stop.media[0].url : "");
      setEditVideoUrl(vInfo.sourceUrl || "");
      setIsEditing(false);
      setDetectedFraming(null);
      // On short embedded maps start minimized so the card never buries the route.
      const mapHeight = viewer && !viewer.isDestroyed() ? viewer.scene.canvas.clientHeight : 0;
      setIsCollapsed(forceCollapsed || (mapHeight > 0 && mapHeight < 460));
    }
  }, [stop?.id]);

  useEffect(() => {
    if (forceCollapsed) {
      setIsCollapsed(true);
    }
  }, [forceCollapsed]);

  useEffect(() => {
    if (!stop || !stop.location || !viewer || !Cesium || viewer.isDestroyed()) {
      setLayout(null);
      return;
    }

    let rafId = 0;
    const { lat, lng } = stop.location;

    const updatePosition = () => {
      if (!viewer || viewer.isDestroyed() || !Cesium) return;
      const canvas = viewer.scene.canvas;
      const vw = canvas.clientWidth || window.innerWidth;
      const vh = canvas.clientHeight || window.innerHeight;

      const carto = Cesium.Cartographic.fromDegrees(lng, lat);
      const groundH = viewer.scene.globe?.getHeight(carto) ?? 0;
      const worldPos = Cesium.Cartesian3.fromDegrees(lng, lat, groundH + 18);

      // Behind-camera dot-product culling (mirrors bhoteKoshiEmbeddedMedia.js::anchorOnScreen)
      const toPoint = Cesium.Cartesian3.subtract(
        worldPos,
        viewer.camera.positionWC,
        new Cesium.Cartesian3(),
      );
      if (Cesium.Cartesian3.dot(viewer.camera.directionWC, toPoint) <= 0) {
        setLayout((prev) => (prev?.visible === false ? prev : {
          visible: false,
          anchorX: 0,
          anchorY: 0,
          cardLeft: 24,
          cardTop: 78,
          cardWidth: 356,
          leaderPath: "",
        }));
        return;
      }

      const winCoord = Cesium.SceneTransforms.worldToWindowCoordinates(viewer.scene, worldPos);
      if (
        !winCoord ||
        !Number.isFinite(winCoord.x) ||
        !Number.isFinite(winCoord.y) ||
        winCoord.x < -80 ||
        winCoord.y < -80 ||
        winCoord.x > vw + 80 ||
        winCoord.y > vh + 80
      ) {
        setLayout(null);
        return;
      }

      // Dock compactly on the left edge so the 3D route keeps the open upper-center.
      const cardWidth = Math.round(Math.min(280, Math.max(236, vw * 0.25)));
      const cardHeight = cardRef.current?.offsetHeight || 320;
      const cardLeft = 14;
      const cardTop = 70;

      const attachX = cardLeft + cardWidth;
      const attachY = Math.round(clamp(winCoord.y, cardTop + 26, cardTop + cardHeight - 26));
      const anchorClear =
        winCoord.x > attachX + 16 &&
        winCoord.x < vw - 16 &&
        winCoord.y > 54 &&
        winCoord.y < vh - 90;
      const leaderPath = anchorClear
        ? `M ${attachX} ${attachY} L ${Math.round(winCoord.x)} ${Math.round(winCoord.y)}`
        : "";

      setLayout({
        visible: true,
        anchorX: Math.round(winCoord.x),
        anchorY: Math.round(winCoord.y),
        cardLeft,
        cardTop,
        cardWidth,
        leaderPath,
      });
    };

    updatePosition();
    const removePostRender = viewer.scene.postRender.addEventListener(() => {
      cancelAnimationFrame(rafId);
      rafId = requestAnimationFrame(updatePosition);
    });

    return () => {
      cancelAnimationFrame(rafId);
      removePostRender();
    };
  }, [stop, viewer, Cesium]);

  if (!stop || !isSettled) return null;

  const rawPhotoUrl = stop.media && stop.media.length > 0 ? stop.media[0].url : null;
  const serverFraming = stop.media && stop.media.length > 0 ? stop.media[0].framing_hint ?? null : null;
  const activeFraming = serverFraming || detectedFraming;
  const photoUrl = resolveAuthorizedMediaUrl(rawPhotoUrl, getStoredToken());
  const evidenceBadgeLabel =
    stop.evidence_summary ||
    (stop.evidence_tier === "discrepancy_review"
      ? "Location/Time Review Needed"
      : stop.evidence_tier === "verified_exif_gps"
        ? "Verified GPS & EXIF"
        : stop.evidence_tier === "device_gps"
          ? "Device GPS Fix"
          : stop.evidence_tier === "exif_only"
            ? "Photo EXIF GPS"
            : stop.evidence_tier === "route_inferred"
              ? "Time-Anchored Route Note"
              : stop.location
                ? stop.location.source === "booking"
                  ? "Planned Corridor Stop"
                  : "Location-Verified Photo"
                : "Field Photo");
  const isDiscrepancyTier = stop.evidence_tier === "discrepancy_review";
  const videoInfo = findVideoSource(stop);
  const resolvedVideoSrc =
    videoInfo.type === "video" && videoInfo.embedUrl
      ? resolveAuthorizedMediaUrl(videoInfo.embedUrl, getStoredToken()) ?? videoInfo.embedUrl
      : videoInfo.embedUrl;
  const rangerNote = videoInfo.cleanDescription || "Field observation recorded on trail.";

  const hasPinnedLayout = layout != null && layout.visible;

  return (
    <div
      className="witness-callout-layer"
    >
      {hasPinnedLayout && (
        <svg
          className="witness-callout-leader-svg"
          aria-hidden="true"
        >
          {layout.leaderPath && (
            <>
              <path className="witness-leader-path-glow" d={layout.leaderPath} />
              <path className="witness-leader-path" d={layout.leaderPath} />
            </>
          )}
          <circle
            className="witness-anchor-pulse"
            cx={layout.anchorX}
            cy={layout.anchorY}
            r={12}
          />
          <circle
            className="witness-anchor-dot"
            cx={layout.anchorX}
            cy={layout.anchorY}
            r={5}
          />
        </svg>
      )}

      <aside
        ref={cardRef}
        className={`witness-card-container ${hasPinnedLayout ? "is-world-pinned" : ""} ${isCollapsed ? "is-collapsed" : ""}`}
        aria-label="Witness sighting card"
        style={
          hasPinnedLayout
            ? {
                left: `${layout.cardLeft}px`,
                top: `${layout.cardTop}px`,
                width: `${layout.cardWidth}px`,
              }
            : undefined
        }
      >
        <div className="witness-card-header">
          <div className="witness-badge-group">
            {beatNumber != null && (
              <span className="witness-beat-index">
                {String(beatNumber).padStart(2, "0")}
                {totalBeats ? ` / ${String(totalBeats).padStart(2, "0")}` : ""}
              </span>
            )}
            <span className="witness-type-badge">
              {videoInfo.embedUrl
                ? "Eyewitness media"
                : stop.kind === "sighting"
                ? "Field observation"
                : "Waypoint"}
            </span>
            {stop.day_number != null && (
              <span className="witness-day-badge">Day {stop.day_number}</span>
            )}
            {stop.showcase_consent && (
              <span
                className="witness-showcase-pill"
                data-component-id="pill-witness-showcase"
                title={
                  stop.showcase_attribution
                    ? `Showcase credit: ${stop.showcase_attribution}`
                    : "Approved for showcase preview"
                }
              >
                Showcase OK
              </span>
            )}
          </div>
          <div style={{ display: "flex", alignItems: "center", gap: "6px" }}>
            <button
              type="button"
              className="witness-collapse-btn"
              onClick={() => {
                setIsCollapsed((c) => !c);
                if (onUserInteract) onUserInteract();
              }}
              aria-expanded={!isCollapsed}
              aria-label={isCollapsed ? "Expand card" : "Minimize card"}
              title={isCollapsed ? "Expand" : "Minimize"}
            >
              <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                {isCollapsed ? <path d="M6 15l6-6 6 6" /> : <path d="M6 9l6 6 6-6" />}
              </svg>
            </button>
            {onSaveBeat && (
              <button
                type="button"
                className={`witness-edit-trigger-btn ${isEditing ? "is-editing" : ""}`}
                onClick={() => {
                  setIsEditing(!isEditing);
                  if (onUserInteract) onUserInteract();
                }}
                title={isEditing ? "Close editor" : "Edit beat title, story, and photo/video"}
              >
                <svg width="10" height="10" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round" style={{ verticalAlign: "-1px" }}>
                  <path d="M12 20h9" />
                  <path d="M16.5 3.5a2.121 2.121 0 0 1 3 3L7 19l-4 1 1-4L16.5 3.5z" />
                </svg>
                {isEditing ? "Close" : "Edit"}
              </button>
            )}
            {onClose && (
              <button
                type="button"
                className="witness-close-btn"
                onClick={onClose}
                aria-label="Dismiss card"
              >
                <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" aria-hidden="true">
                  <path d="M6 6l12 12M18 6L6 18" />
                </svg>
              </button>
            )}
          </div>
        </div>

        {isEditing ? (
          <form
            className="witness-inline-editor"
            onSubmit={async (e) => {
              e.preventDefault();
              if (!onSaveBeat || !stop) return;
              setIsSavingBeat(true);
              try {
                await onSaveBeat({
                  id: stop.id,
                  title: editTitle,
                  note: editNote,
                  day: editDay,
                  photo_url: editPhotoUrl || null,
                  video_url: editVideoUrl || null,
                  clip_in_sec: editStartSec,
                  clip_out_sec: editEndSec,
                });
                setIsEditing(false);
              } finally {
                setIsSavingBeat(false);
              }
            }}
          >
            <div className="witness-editor-field-row">
              <div className="witness-editor-field" style={{ flex: 3 }}>
                <label className="witness-editor-label">Beat Title</label>
                <input
                  type="text"
                  className="witness-editor-input"
                  value={editTitle}
                  onChange={(e) => setEditTitle(e.target.value)}
                  placeholder="e.g. Overtime Drop (Grade 5)"
                  required
                />
              </div>
              <div className="witness-editor-field" style={{ flex: 1 }}>
                <label className="witness-editor-label">Day</label>
                <select
                  className="witness-editor-select"
                  value={editDay}
                  onChange={(e) => setEditDay(parseInt(e.target.value, 10))}
                >
                  {Array.from({ length: 14 }, (_, i) => i + 1).map((d) => (
                    <option key={d} value={d}>Day {d}</option>
                  ))}
                </select>
              </div>
            </div>

            <div className="witness-editor-field">
              <label className="witness-editor-label">Field Notes &amp; Story</label>
              <textarea
                className="witness-editor-textarea"
                value={editNote}
                onChange={(e) => setEditNote(e.target.value)}
                placeholder="Describe what happens at this rapid, trail stop, or mountain hut..."
              />
            </div>

            <div className="witness-editor-field">
              <label className="witness-editor-label">Photo Asset URL / Preset</label>
              <input
                type="text"
                className="witness-editor-input"
                value={editPhotoUrl}
                onChange={(e) => setEditPhotoUrl(e.target.value)}
                placeholder="/client/landing/... or https://..."
              />
              <div className="witness-media-picker-strip">
                {PHOTO_PRESETS.map((p) => {
                  const resolvedUrl = resolveClientPortalUrl(p.url);
                  return (
                    <img
                      key={p.url}
                      src={resolvedUrl}
                      alt={p.label}
                      title={p.label}
                      className={`witness-media-thumb ${editPhotoUrl === resolvedUrl || editPhotoUrl === p.url ? "is-selected" : ""}`}
                      onClick={() => setEditPhotoUrl(resolvedUrl)}
                    />
                  );
                })}
              </div>
            </div>

            <div className="witness-editor-field">
              <label className="witness-editor-label">Action Video URL (YouTube / Vimeo / MP4)</label>
              <input
                type="text"
                className="witness-editor-input"
                value={editVideoUrl}
                onChange={(e) => setEditVideoUrl(e.target.value)}
                placeholder="https://www.youtube.com/watch?v=..."
              />
            </div>

            <div className="witness-editor-field-row">
              <div className="witness-editor-field">
                <label className="witness-editor-label">Clip Start (sec)</label>
                <input
                  type="number"
                  className="witness-editor-input"
                  value={editStartSec ?? ""}
                  onChange={(e) => setEditStartSec(e.target.value ? parseInt(e.target.value, 10) : undefined)}
                  placeholder="0"
                  min="0"
                />
              </div>
              <div className="witness-editor-field">
                <label className="witness-editor-label">Clip End (sec)</label>
                <input
                  type="number"
                  className="witness-editor-input"
                  value={editEndSec ?? ""}
                  onChange={(e) => setEditEndSec(e.target.value ? parseInt(e.target.value, 10) : undefined)}
                  placeholder="60"
                  min="0"
                />
              </div>
            </div>

            <div className="witness-editor-actions">
              <button
                type="button"
                className="btn-witness-cancel"
                onClick={() => setIsEditing(false)}
                disabled={isSavingBeat}
              >
                Cancel
              </button>
              <button
                type="submit"
                className="btn-witness-save"
                disabled={isSavingBeat}
              >
                {isSavingBeat ? "Saving..." : "Save Beat"}
              </button>
            </div>
          </form>
        ) : (
          <>
            {videoInfo.embedUrl && (videoInfo.type === "youtube" || videoInfo.type === "vimeo") ? (
              <div className="witness-video-frame">
                <iframe
                  key={videoInfo.embedUrl}
                  src={videoInfo.embedUrl}
                  title={stop.title || "Eyewitness Video"}
                  allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture"
                  allowFullScreen
                  className="witness-video-iframe"
                />
                <span className="witness-verified-pill">
                  {videoInfo.clipRangeLabel || "Geolocated Witness Clip"}
                </span>
              </div>
            ) : resolvedVideoSrc && videoInfo.type === "video" ? (
              <div className="witness-video-frame">
                <video
                  key={resolvedVideoSrc}
                  src={resolvedVideoSrc}
                  controls
                  autoPlay
                  muted
                  playsInline
                  className="witness-video-player"
                />
                <span className="witness-verified-pill">Geolocated Field Footage</span>
              </div>
            ) : photoUrl ? (
              <div
                className={`witness-photo-frame${activeFraming ? ` is-${activeFraming}` : ""}`}
                data-framing={activeFraming ?? "unknown"}
              >
                <img
                  key={photoUrl}
                  src={photoUrl}
                  alt={stop.title || "Safari memory photo"}
                  className="witness-img"
                  loading="eager"
                  decoding="async"
                  onLoad={(e) => {
                    if (serverFraming) return;
                    const imgEl = e.currentTarget;
                    if (!imgEl.naturalWidth || !imgEl.naturalHeight) return;
                    const ratio = imgEl.naturalWidth / imgEl.naturalHeight;
                    const inferred =
                      ratio < 0.88 ? "portrait" : ratio > 1.15 ? "landscape" : "square";
                    setDetectedFraming((prev) => (prev === inferred ? prev : inferred));
                  }}
                />
                <span
                  className={`witness-verified-pill${isDiscrepancyTier ? " is-discrepancy" : ""}`}
                  data-component-id="pill-witness-evidence"
                  data-evidence-tier={stop.evidence_tier ?? "unclassified"}
                >
                  {evidenceBadgeLabel}
                </span>
              </div>
            ) : null}

            <div className="witness-body">
              <div className="witness-kicker-row">
                <span className="witness-kicker">
                  {stop.location_label || "Geolocated Corridor Anchor"}
                </span>
                {videoInfo.sourceUrl && (
                  <a
                    href={videoInfo.sourceUrl}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="witness-open-source-link"
                  >
                    Open original
                  </a>
                )}
              </div>
              <h3 className="witness-title">
                {(stop.title || "Field Observation").replace(/_/g, " ")}
              </h3>
              <p className="witness-note">{rangerNote}</p>

              {(stop.location || stop.route_chainage_m != null) && (
                <div className="witness-geo-meta">
                  <span>
                    {stop.route_chainage_m != null ? (
                      <span className="witness-chainage-pill" data-component-id="pill-witness-chainage">
                        KM {(stop.route_chainage_m / 1000).toFixed(1)}
                        {stop.route_progress_pct != null
                          ? ` · ${Math.round(stop.route_progress_pct)}%`
                          : ""}
                      </span>
                    ) : (
                      "Terrain-clamped pin"
                    )}
                  </span>
                  {stop.location && (
                    <span className="witness-coords">
                      {Math.abs(stop.location.lat).toFixed(4)}°{stop.location.lat >= 0 ? "N" : "S"},{" "}
                      {Math.abs(stop.location.lng).toFixed(4)}°{stop.location.lng >= 0 ? "E" : "W"}
                    </span>
                  )}
                </div>
              )}
            </div>

            <div className="witness-footer">
              {onStepBeat && (
                <button
                  type="button"
                  className="btn-witness-step"
                  onClick={() => onStepBeat(-1)}
                  title="Previous story beat"
                >
                  ‹ Prev
                </button>
              )}
              {onResumeTour && (
                <button
                  type="button"
                  className="btn-resume-tour"
                  onClick={onResumeTour}
                >
                  Continue story
                </button>
              )}
              {onStepBeat && (
                <button
                  type="button"
                  className="btn-witness-step"
                  onClick={() => onStepBeat(1)}
                  title="Next story beat"
                >
                  Next ›
                </button>
              )}
            </div>
          </>
        )}
      </aside>
    </div>
  );
}
