/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Nepal "God's Eye View" Story Beat Navigator, Scrubber & Field Reports Drawer.
 *
 * Ported 1:1 from Bilawal Sidhu's gods-eye-view:
 * - src/data/bhoteKoshiEvent.js (mountEventUI: beat indicator 01 / N, < / > beat
 *   stepping, ▶ PLAY, ↺ FULL STORY, collapsible FIELD REPORTS drawer, and
 *   continuous timeline scrubber).
 */

import { useState } from "react";
import type { ReactElement } from "react";
import type { AuthoredReplayShot, JourneyStoryItem } from "../../types";

export type ReplayTimelineBarProps = {
  shots: AuthoredReplayShot[];
  storyItems?: JourneyStoryItem[];
  currentShotIndex: number;
  isPlaying: boolean;
  playbackSpeed: number;
  isSplitViewActive: boolean;
  activeBeatTitle?: string | null;
  onPlayPauseToggle: () => void;
  onSeekShot: (index: number) => void;
  onRestartFullStory?: () => void;
  onSpeedChange: (speed: number) => void;
  onToggleSplitView: () => void;
  onSelectStoryItem?: (item: JourneyStoryItem, beatIdx: number) => void;
  onCloseReplay?: () => void;
  isTrailCruising?: boolean;
  onToggleTrailCruise?: () => void;
};

const SHOT_KIND_LABELS: Record<string, { label: string; badgeClass: string }> = {
  overview: { label: "ESTABLISHING OVERVIEW", badgeClass: "badge-overview" },
  travel: { label: "CORRIDOR FLIGHT", badgeClass: "badge-travel" },
  journey_segment: { label: "CORRIDOR FLIGHT", badgeClass: "badge-travel" },
  settle: { label: "APPROACH & SETTLE", badgeClass: "badge-settle" },
  sighting: { label: "WITNESS ANCHOR", badgeClass: "badge-hold" },
  hold: { label: "WITNESS DWELL", badgeClass: "badge-hold" },
  reflection: { label: "TWILIGHT ORBIT", badgeClass: "badge-settle" },
};

export function ReplayTimelineBar({
  shots,
  storyItems = [],
  currentShotIndex,
  isPlaying,
  playbackSpeed,
  isSplitViewActive,
  activeBeatTitle,
  onPlayPauseToggle,
  onSeekShot,
  onRestartFullStory,
  onSpeedChange,
  onToggleSplitView,
  onSelectStoryItem,
  onCloseReplay,
  isTrailCruising = false,
  onToggleTrailCruise,
}: ReplayTimelineBarProps): ReactElement {
  const [reportsOpen, setReportsOpen] = useState(false);

  const currentShot = shots[currentShotIndex];
  const shotKind = currentShot?.kind ?? "overview";
  const shotMeta = SHOT_KIND_LABELS[shotKind] || {
    label: shotKind.toUpperCase(),
    badgeClass: "badge-generic",
  };

  const progressPercent =
    shots.length > 1 ? (currentShotIndex / (shots.length - 1)) * 100 : 0;

  const beatCounterText = `${String(shots.length > 0 ? currentShotIndex + 1 : 0).padStart(
    2,
    "0",
  )} / ${String(shots.length).padStart(2, "0")}`;

  const locatedSightings = storyItems.filter((item) => item.kind === "sighting" && item.location != null);
  const locatedReports = locatedSightings.length > 0 ? locatedSightings : storyItems.filter((item) => item.location != null);

  return (
    <div
      className="replay-timeline-container"
      role="region"
      aria-label="God's Eye Replay Director Controls"
    >
      {/* Collapsible Field Reports Drawer (1:1 with bhoteKoshiEvent.js #bhote-report-drawer) */}
      {reportsOpen && locatedReports.length > 0 && (
        <div className="replay-reports-drawer" role="region" aria-label="Geolocated Field Reports">
          <div className="replay-reports-header">
            <span className="replay-reports-kicker">
              GEOLOCATED EVIDENCE SPINE · {locatedReports.length} ANCHORS
            </span>
            <button
              type="button"
              className="replay-reports-close"
              onClick={() => setReportsOpen(false)}
            >
              Hide
            </button>
          </div>
          <div className="replay-reports-list">
            {locatedReports.map((item, idx) => {
              const hasVideo =
                Boolean((item as unknown as { video_url?: string }).video_url) ||
                Boolean(item.description && /youtube\.com|youtu\.be|vimeo\.com/i.test(item.description));
              const matchingShotIdx = shots.findIndex((s) => s.stop_id === item.id);
              const isCurrent =
                currentShot?.stop_id === item.id ||
                (matchingShotIdx >= 0 && matchingShotIdx === currentShotIndex);
              return (
                <button
                  key={item.id}
                  type="button"
                  className={`replay-report-card ${isCurrent ? "is-active" : ""}`}
                  onClick={() => {
                    if (matchingShotIdx >= 0) {
                      onSeekShot(matchingShotIdx);
                    } else if (onSelectStoryItem) {
                      onSelectStoryItem(item, idx);
                    }
                  }}
                >
                  <span className="report-card-index">
                    {String(idx + 1).padStart(2, "0")}
                  </span>
                  <div className="report-card-body">
                    <div className="report-card-title-row">
                      <strong>{item.title}</strong>
                      <span className={`report-media-tag ${hasVideo ? "is-video" : "is-photo"}`}>
                        {hasVideo ? "Video" : "Photo"}
                      </span>
                    </div>
                    <span className="report-card-coords">
                      {item.location_label || "Corridor Pin"} · {Math.abs(item.location!.lat).toFixed(4)}°{item.location!.lat >= 0 ? "N" : "S"},{" "}
                      {Math.abs(item.location!.lng).toFixed(4)}°{item.location!.lng >= 0 ? "E" : "W"}
                    </span>
                  </div>
                </button>
              );
            })}
          </div>
        </div>
      )}

      {/* Top Row: Story Beat Counter, Beat Title, Shot Kind Badge & Split / Reports Actions */}
      <div className="replay-top-metadata">
        <div className="replay-shot-indicator">
          <span className="replay-shot-counter" title="Current Story Beat">
            {beatCounterText}
          </span>
          <span className={`replay-shot-badge ${shotMeta.badgeClass}`}>
            {shotMeta.label}
          </span>
          <span className="replay-beat-title">
            {activeBeatTitle ||
              (currentShot as unknown as { title?: string })?.title ||
              (currentShot?.stop_id ? `Anchor: ${currentShot.stop_id}` : "Corridor Overview")}
          </span>
        </div>

        <div className="replay-top-actions">
          {locatedReports.length > 0 && (
            <button
              type="button"
              className={`btn-field-reports ${reportsOpen ? "is-active" : ""}`}
              onClick={() => setReportsOpen((prev) => !prev)}
              title="Open Geolocated Evidence & Field Reports Spine"
            >
              Field reports ({locatedReports.length})
            </button>
          )}
          <button
            type="button"
            className={`btn-split-toggle ${isSplitViewActive ? "is-active" : ""}`}
            onClick={onToggleSplitView}
            title="Toggle Satellite vs. Topographic Relief Split Comparison"
          >
            {isSplitViewActive ? "Hide split" : "Imagery split"}
          </button>
          {onCloseReplay && (
            <button
              type="button"
              className="btn-exit-replay"
              onClick={onCloseReplay}
              title="Exit replay"
              aria-label="Exit replay"
            >
              <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" aria-hidden="true">
                <path d="M6 6l12 12M18 6L6 18" />
              </svg>
            </button>
          )}
        </div>
      </div>

      {/* Scrubber Progress Slider with Beat Pins */}
      <div className="replay-progress-track">
        <input
          type="range"
          min={0}
          max={Math.max(0, shots.length - 1)}
          value={currentShotIndex}
          onChange={(e) => onSeekShot(Number(e.target.value))}
          className="replay-slider"
          aria-label="Timeline beat scrubber"
        />
        <div
          className="replay-progress-fill"
          style={{ width: `${progressPercent}%` }}
          aria-hidden="true"
        />

        <div className="replay-milestone-pins" aria-hidden="true">
          {shots.map((shot, idx) => (
            <div
              key={`${shot.ordinal}-${idx}`}
              className={`milestone-pin milestone-${shot.kind} ${
                idx === currentShotIndex ? "active" : idx < currentShotIndex ? "passed" : ""
              }`}
              style={{
                left: `${shots.length > 1 ? (idx / (shots.length - 1)) * 100 : 0}%`,
              }}
              title={`Beat ${idx + 1}: ${shot.kind}`}
            />
          ))}
        </div>
      </div>

      {/* Bottom Transport Controls */}
      <div className="replay-transport-controls">
        <div className="transport-btns">
          <button
            type="button"
            className="transport-btn"
            onClick={() => onSeekShot(Math.max(0, currentShotIndex - 1))}
            disabled={currentShotIndex <= 0}
            title="Previous story beat"
          >
            ‹ Beat
          </button>

          <button
            type="button"
            className="transport-btn btn-play-pause"
            onClick={onPlayPauseToggle}
            title={isPlaying ? "Pause directed camera" : "Play directed story"}
          >
            {isPlaying ? "Pause" : "Play"}
          </button>

          <button
            type="button"
            className="transport-btn"
            onClick={() => onSeekShot(Math.min(shots.length - 1, currentShotIndex + 1))}
            disabled={currentShotIndex >= shots.length - 1}
            title="Next story beat"
          >
            Beat ›
          </button>

          <button
            type="button"
            className="transport-btn btn-full-story"
            onClick={() => {
              if (onRestartFullStory) {
                onRestartFullStory();
              } else {
                onSeekShot(0);
              }
            }}
            title="Restart full story from Beat 01"
          >
            ↺ Full Story
          </button>

          {onToggleTrailCruise && (
            <button
              type="button"
              className={`transport-btn btn-trail-cruise ${isTrailCruising ? "active" : ""}`}
              onClick={onToggleTrailCruise}
              title={isTrailCruising ? "Pause trail cruise flight" : "Fly 3rd-person chase or cockpit view along the route"}
              style={{
                background: isTrailCruising ? "rgba(217, 164, 65, 0.25)" : undefined,
                borderColor: isTrailCruising ? "#d9a441" : undefined,
                color: isTrailCruising ? "#ffd700" : undefined,
                fontWeight: 700,
                display: "inline-flex",
                alignItems: "center",
                gap: "6px",
              }}
            >
              <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
                <path d="M21 16v-2l-8-5V3.5a1.5 1.5 0 0 0-3 0V9l-8 5v2l8-2.5V19l-2 1.5V22l3.5-1 3.5 1v-1.5L13 19v-5.5l8 2.5z" />
              </svg>
              {isTrailCruising ? "Pause Cruise" : "Fly Trail Cruise"}
            </button>
          )}
        </div>

        {/* Playback Speed Multiplier */}
        <div className="speed-selector" title="Flight cruise and story replay pace governor">
          <span className="speed-label">Pace</span>
          {[0.25, 0.5, 0.75, 1, 1.5, 2].map((spd) => {
            const isSpeedActive = Math.abs(playbackSpeed - spd) < 0.05;
            return (
              <button
                key={spd}
                type="button"
                className={`speed-pill ${isSpeedActive ? "active" : ""}`}
                aria-pressed={isSpeedActive}
                onClick={() => onSpeedChange(spd)}
                title={spd <= 0.25 ? "0.25×: Ultra-gentle slow scenic glide" : `${spd}× speed`}
              >
                {spd}×
              </button>
            );
          })}
        </div>
      </div>
    </div>
  );
}
