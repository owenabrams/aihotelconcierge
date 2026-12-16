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
      className="trail-cruise-hud-card trail-cruise-hud-compact"
      role="region"
      aria-label="Continuous Trail Cruise Flight Control Deck"
    >
      {/* Compact Header Row: status + live telemetry + Pause / Restart / Exit */}
      <div className="cruise-hud-header">
        <div className="cruise-flight-status">
          <span className={`cruise-radar-dot ${isPaused ? "is-paused" : "is-active"}`} aria-hidden="true" />
          <span className="cruise-title">
            {isPaused ? "PAUSED" : "TRAIL CRUISE"}
          </span>
          <span className="cruise-progress-pill">{progressPercent}%</span>
          {telemetry && (
            <span className="cruise-inline-telemetry">
              {telemetry.altAglM}m AGL · {headingFormatted}° · {telemetry.speedKmh} km/h
            </span>
          )}
        </div>

        <div className="cruise-flight-actions">
          <button
            type="button"
            className={`cruise-btn-pause ${isPaused ? "is-paused" : ""}`}
            onClick={onTogglePause}
            title={isPaused ? "Resume flight along trail" : "Pause camera in place"}
          >
            {isPaused ? "Resume" : "Pause"}
          </button>
          <button
            type="button"
            className="cruise-btn-restart"
            onClick={onRestartCruise}
            title="Restart cruise from beginning of route"
          >
            Restart
          </button>
          <button
            type="button"
            className="cruise-btn-exit"
            onClick={onExitCruise}
            title="Exit Trail Cruise flight and return to replay controls"
          >
            Exit
          </button>
        </div>
      </div>

      {/* Compact Control Row: Chase / Cockpit toggle + Speed governor */}
      <div className="cruise-compact-controls-row">
        {onPerspectiveChange && (
          <div className="cruise-perspective-group" role="group" aria-label="Flight camera perspective">
            <button
              type="button"
              className={`cruise-perspective-btn ${perspective === "chase" ? "active" : ""}`}
              aria-pressed={perspective === "chase"}
              onClick={() => onPerspectiveChange("chase")}
            >
              3rd-Person Chase
            </button>
            <button
              type="button"
              className={`cruise-perspective-btn ${perspective === "cockpit" ? "active" : ""}`}
              aria-pressed={perspective === "cockpit"}
              onClick={() => onPerspectiveChange("cockpit")}
            >
              Cockpit View
            </button>
          </div>
        )}

        <div className="cruise-compact-speed-wrap">
          <span className="speed-number">{playbackSpeed.toFixed(2)}x</span>
          <input
            id={speedSliderId}
            aria-label="Adjust flight speed"
            type="range"
            min="0.1"
            max="2.0"
            step="0.05"
            value={playbackSpeed}
            onChange={(e) => onSpeedChange(Number.parseFloat(e.target.value))}
            className="cruise-speed-range-input"
          />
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
                  {preset.label.split(" ")[0]}
                </button>
              );
            })}
          </div>
        </div>
      </div>
      {perspective === "cockpit" && (
        <div className="cruise-cockpit-hint" style={{ fontSize: "10px", textAlign: "center" }}>
          Arrow keys: look around · R: center
        </div>
      )}
    </div>
  );
}
