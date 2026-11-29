/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Dedicated Flight Control Deck & Speed Governor for Continuous Trail Cruise.
 *
 * Provides tourists with a luxury floating cockpit HUD to:
 * - Dynamically adjust cruise speed from ultra-gentle drift (0.1× - 0.25×) to swift flight (2.0×)
 * - Quick-preset speed pills (0.25× Gentle, 0.5× Relaxed, 1.0× Cruise, 1.5× Swift)
 * - Pause and resume flight seamlessly at any curve without losing trail position
 * - Monitor route completion progress percentage
 */

import { useId } from "react";
import type { ReactElement } from "react";

type Props = {
  isTrailCruising: boolean;
  isPaused: boolean;
  playbackSpeed: number;
  progressPercent: number;
  perspective?: "chase" | "cockpit";
  onPerspectiveChange?: (mode: "chase" | "cockpit") => void;
  telemetry?: { altAglM: number; headingDeg: number; speedKmh: number } | null;
  onTogglePause: () => void;
  onSpeedChange: (speed: number) => void;
  onRestartCruise: () => void;
  onExitCruise: () => void;
};

export function TrailCruiseHud({
  isTrailCruising,
  isPaused,
  playbackSpeed,
  progressPercent,
  perspective = "chase",
  onPerspectiveChange,
  telemetry = null,
  onTogglePause,
  onSpeedChange,
  onRestartCruise,
  onExitCruise,
}: Props): ReactElement | null {
  const speedSliderId = useId();
  if (!isTrailCruising) return null;

  // Compute friendly pace description
  let paceDescription = "Standard Cruise Pace";
  let paceClass = "pace-standard";
  if (playbackSpeed <= 0.35) {
    paceDescription = "Gentle Scenic Drift (Slow Motion)";
    paceClass = "pace-gentle";
  } else if (playbackSpeed <= 0.65) {
    paceDescription = "Relaxed Panoramic Glide";
    paceClass = "pace-relaxed";
  } else if (playbackSpeed <= 1.25) {
    paceDescription = "Standard Cruise Flight";
    paceClass = "pace-standard";
  } else {
    paceDescription = "Swift Expedition Overview";
    paceClass = "pace-swift";
  }

  const speedPresets = [
    { value: 0.25, label: "0.25× Gentle" },
    { value: 0.5, label: "0.5× Relaxed" },
    { value: 1.0, label: "1.0× Cruise" },
    { value: 1.5, label: "1.5× Swift" },
  ];

  const headingFormatted = telemetry
    ? String(((Math.round(telemetry.headingDeg) % 360) + 360) % 360).padStart(3, "0")
    : "000";

  return (
    <div
      className="trail-cruise-hud-card"
      role="region"
      aria-label="Continuous Trail Cruise Flight Control Deck"
    >
      {/* Header bar: flight status + live completion badge + exit button */}
      <div className="cruise-hud-header">
        <div className="cruise-flight-status">
          <span className={`cruise-radar-dot ${isPaused ? "is-paused" : "is-active"}`} aria-hidden="true" />
          <span className="cruise-title">
            {isPaused ? "TRAIL CRUISE PAUSED" : "TRAIL CRUISE FLIGHT ACTIVE"}
          </span>
          <span className="cruise-progress-pill">
            {progressPercent}% Along Route
          </span>
        </div>

        <button
          type="button"
          className="cruise-btn-exit"
          onClick={onExitCruise}
          title="Exit Trail Cruise flight and return to free camera"
        >
          Exit Flight
        </button>
      </div>

      {/* Camera Perspective Toggle: 3rd-Person Chase <-> Stabilized Cockpit View */}
      {onPerspectiveChange && (
        <div className="cruise-perspective-row">
          <span className="cruise-perspective-label">Perspective:</span>
          <div className="cruise-perspective-group" role="group" aria-label="Flight camera perspective">
            <button
              type="button"
              className={`cruise-perspective-btn ${perspective === "chase" ? "active" : ""}`}
              aria-pressed={perspective === "chase"}
              onClick={() => onPerspectiveChange("chase")}
            >
              <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
                <path d="M21 16v-2l-8-5V3.5a1.5 1.5 0 0 0-3 0V9l-8 5v2l8-2.5V19l-2 1.5V22l3.5-1 3.5 1v-1.5L13 19v-5.5l8 2.5z" />
              </svg>
              3rd-Person Chase
            </button>
            <button
              type="button"
              className={`cruise-perspective-btn ${perspective === "cockpit" ? "active" : ""}`}
              aria-pressed={perspective === "cockpit"}
              onClick={() => onPerspectiveChange("cockpit")}
            >
              <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
                <path d="M12 3L4 9v10a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9l-8-6z" />
                <circle cx="12" cy="14" r="3" />
              </svg>
              Cockpit View
            </button>
          </div>
        </div>
      )}

      {/* Live Flight Telemetry Readout */}
      {telemetry && (
        <div className="cruise-telemetry-bar" aria-label="Live flight telemetry">
          <span className="cruise-telemetry-chip">ALT {telemetry.altAglM}m AGL</span>
          <span className="cruise-telemetry-chip">HDG {headingFormatted} deg</span>
          <span className="cruise-telemetry-chip">SPD {telemetry.speedKmh} km/h</span>
          {perspective === "cockpit" && (
            <span className="cruise-cockpit-hint">Arrow keys: look around · R: center</span>
          )}
        </div>
      )}

      {/* Speed Readout and Descriptive Pace Banner */}
      <div className="cruise-speed-status-row">
        <div className="cruise-speed-readout">
          <span className="speed-number">{playbackSpeed.toFixed(2)}×</span>
          <span className={`speed-desc-badge ${paceClass}`}>{paceDescription}</span>
        </div>
        <div className="cruise-flight-actions">
          <button
            type="button"
            className={`cruise-btn-pause ${isPaused ? "is-paused" : ""}`}
            onClick={onTogglePause}
            title={isPaused ? "Resume flight along trail" : "Pause camera in place"}
          >
            {isPaused ? "Resume Flight" : "Pause"}
          </button>
          <button
            type="button"
            className="cruise-btn-restart"
            onClick={onRestartCruise}
            title="Restart cruise from beginning of route"
          >
            Restart
          </button>
        </div>
      </div>

      {/* Interactive Speed Governor Slider */}
      <div className="cruise-slider-section">
        <div className="slider-labels-row">
          <span className="slider-min-label">
            <svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
              <circle cx="12" cy="12" r="9" />
              <polyline points="12 7 12 12 15 14" />
            </svg>
            0.1× Slow & Gentle
          </span>
          <label htmlFor={speedSliderId} className="slider-center-label">
            Adjust Flight Speed
          </label>
          <span className="slider-max-label">
            2.0× Swift
            <svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
              <polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2" />
            </svg>
          </span>
        </div>
        <input
          id={speedSliderId}
          type="range"
          min="0.1"
          max="2.0"
          step="0.05"
          value={playbackSpeed}
          onChange={(e) => onSpeedChange(Number.parseFloat(e.target.value))}
          className="cruise-speed-range-input"
        />
      </div>

      {/* Quick Speed Preset Pills */}
      <div className="cruise-preset-pills-row">
        <span className="presets-label">Speed Presets:</span>
        <div className="presets-group" role="group" aria-label="Speed presets">
          {speedPresets.map((preset) => {
            const isActive = Math.abs(playbackSpeed - preset.value) < 0.08;
            return (
              <button
                key={preset.value}
                type="button"
                className={`cruise-preset-btn ${isActive ? "active" : ""}`}
                aria-pressed={isActive}
                onClick={() => onSpeedChange(preset.value)}
              >
                {preset.label}
              </button>
            );
          })}
        </div>
      </div>
    </div>
  );
}
