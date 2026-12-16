/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Luxury Safari & Himalayan God's Eye Explorer HUD.
 *
 * Renders a refined frosted-glass compass pill across the top, elevation &
 * dynamic region badge (Nepal Himalayas vs. Albertine Rift vs. Serengeti),
 * and quick triggers for Curated Expeditions and Scenic Bush/Gorge Trail views.
 */

import { useEffect, useState } from "react";
import type { ReactElement } from "react";
import type { MapCamera, MapPresetId } from "../mapTypes";
import { getCompassDirection } from "./spatialDistance";
import { findNearbyOpenGeoWorldScene } from "../streetLevel/openGeoWorldRegistry";
import { VoiceMicButton } from "../voice/VoiceMicButton";

type Props = {
  camera: MapCamera | null;
  preset: MapPresetId;
  isCockpitMode: boolean;
  activeEntityLabel?: string | null;
  onExecuteVoiceTool?: (toolName: string, args: Record<string, unknown>) => void;
  onOpenMissions?: () => void;
  onOpenStreetLevel?: () => void;
  onOpenLodgeWalk?: () => void;
  onResetNorth?: () => void;
};

function formatLatLng(lat: number, lng: number): string {
  return `${Math.abs(lat).toFixed(1)}°${lat >= 0 ? "N" : "S"}, ${Math.abs(lng).toFixed(1)}°${lng >= 0 ? "E" : "W"}`;
}

/**
 * Coordinate-derived region label. Known safari corridors get a friendly name;
 * anywhere else on Earth falls back to clean coordinates plus a solar-time zone,
 * so any new tourist journey reads correctly without manual configuration.
 */
function resolveRegionInfo(lat: number, lng: number): { region: string; tzOffsetMinutes: number; tzLabel: string } {
  const inBox = (minLat: number, maxLat: number, minLng: number, maxLng: number) =>
    lat >= minLat && lat <= maxLat && lng >= minLng && lng <= maxLng;
  const eat = { tzOffsetMinutes: 180, tzLabel: "EAT" };

  if (inBox(26.3, 30.5, 80, 88.3)) return { region: "Nepal Himalayas", tzOffsetMinutes: 345, tzLabel: "NPT" };
  if (inBox(-2.85, -1.06, 28.85, 30.9)) return { region: "Rwanda", tzOffsetMinutes: 120, tzLabel: "CAT" };
  if (inBox(0.95, 1.55, 34.05, 34.85)) return { region: "Mount Elgon · Uganda", ...eat };
  if (inBox(-1.5, 1.3, 29.5, 31.0)) return { region: "Albertine Rift · Uganda", ...eat };
  if (inBox(-1.5, 4.3, 31.0, 34.85)) return { region: "Uganda", ...eat };
  if (inBox(-3.6, -1.8, 33.8, 35.85)) return { region: "Serengeti & Ngorongoro · Tanzania", ...eat };
  if (inBox(-1.8, -1.35, 34.5, 35.5)) return { region: "Northern Serengeti · Tanzania", ...eat };
  if (inBox(-11.8, -2.5, 29.3, 40.5)) return { region: "Tanzania", ...eat };
  if (inBox(-2.5, 5.0, 34.85, 41.9)) return { region: "Kenya", ...eat };
  if (inBox(-11.8, -1.0, 29.3, 40.5)) return { region: "Tanzania", ...eat };

  const solarHours = Math.max(-12, Math.min(14, Math.round(lng / 15)));
  const sign = solarHours >= 0 ? "+" : "-";
  return {
    region: formatLatLng(lat, lng),
    tzOffsetMinutes: solarHours * 60,
    tzLabel: `UTC${sign}${Math.abs(solarHours)}`,
  };
}

export function TacticalHud({
  camera,
  preset,
  isCockpitMode,
  activeEntityLabel,
  onExecuteVoiceTool,
  onOpenMissions,
  onOpenStreetLevel,
  onOpenLodgeWalk,
  onResetNorth,
}: Props): ReactElement {
  const lat = camera?.latitude ?? -1.48;
  const lng = camera?.longitude ?? 35.12;
  const { region, tzOffsetMinutes, tzLabel } = resolveRegionInfo(lat, lng);
  const nearbyLodge = findNearbyOpenGeoWorldScene(lat, lng, 35);

  const [localClock, setLocalClock] = useState("");

  useEffect(() => {
    function updateClock() {
      const now = new Date();
      const totalUtcMinutes = now.getUTCHours() * 60 + now.getUTCMinutes() + tzOffsetMinutes;
      const localHour = Math.floor(((totalUtcMinutes % 1440) + 1440) % 1440 / 60);
      const localMin = ((totalUtcMinutes % 60) + 60) % 60;
      const localSec = now.getUTCSeconds();
      setLocalClock(
        `${String(localHour).padStart(2, "0")}:${String(localMin).padStart(2, "0")}:${String(
          localSec,
        ).padStart(2, "0")} ${tzLabel}`,
      );
    }
    updateClock();
    const interval = setInterval(updateClock, 1000);
    return () => clearInterval(interval);
  }, [tzOffsetMinutes, tzLabel]);

  const heading = Math.round(((camera?.heading ?? 0) % 360 + 360) % 360);
  const heightM = Math.round(camera?.height ?? 1600);
  const cardinal = getCompassDirection(heading);

  return (
    <div className="tactical-hud-overlay" role="region" aria-label="3D globe telemetry and quick actions">
      {/* Top Center: Frosted Compass Pill & Voice Concierge */}
      <div className="tactical-hud-center-top">
        <button
          type="button"
          className="tactical-compass-tape"
          onClick={onResetNorth}
          title="Click to align camera North-Up (0°)"
          style={{
            cursor: onResetNorth ? "pointer" : "default",
            border: "none",
            background: "none",
            padding: 0,
            color: "inherit",
          }}
        >
          <div className="compass-numeric-heading">
            HDG <strong>{String(heading).padStart(3, "0")}°</strong> {cardinal}
          </div>
        </button>
        <VoiceMicButton
          camera={camera}
          preset={preset}
          focusedEntityLabel={activeEntityLabel}
          onExecuteTool={onExecuteVoiceTool}
        />
      </div>

      {/* Top Left: Local Time & Curated Expeditions */}
      <div className="tactical-telemetry-badge tactical-top-left">
        <div className="hud-metric">
          <span className="hud-metric-label">LOCAL TIME</span>
          <span className="hud-metric-val">{localClock}</span>
        </div>
        {isCockpitMode && (
          <div className="hud-metric">
            <span className="hud-metric-label">PERSPECTIVE</span>
            <span className="hud-cockpit-tag">{activeEntityLabel ?? "EYE-LEVEL VIEW"}</span>
          </div>
        )}
        <div className="hud-quick-actions">
          {onOpenMissions && (
            <button
              type="button"
              className="hud-action-pill"
              onClick={onOpenMissions}
              title="Explore Curated Safari & Himalayan Expeditions"
            >
              Expeditions
            </button>
          )}
          {onOpenStreetLevel && (
            <button
              type="button"
              className="hud-action-pill"
              onClick={onOpenStreetLevel}
              title="Open Ground-Level Trail View"
            >
              Scenic Trail
            </button>
          )}
          {onOpenLodgeWalk && (
            <button
              type="button"
              className={`hud-action-pill hud-action-pill--lodge3d${nearbyLodge ? " is-nearby" : ""}`}
              onClick={onOpenLodgeWalk}
              data-component-id="hud-open-3d-lodge-walk"
              title={
                nearbyLodge
                  ? `Walk ${nearbyLodge.lodgeName} in 3D (OpenGeoWorld)`
                  : "Explore Safari Lodges in 3D (OpenGeoWorld)"
              }
            >
              3D Lodge Walk
            </button>
          )}
        </div>
      </div>

      {/* Top Right: Altitude & Region */}
      <div className="tactical-telemetry-badge tactical-top-right">
        <div className="hud-metric">
          <span className="hud-metric-label">ALTITUDE</span>
          <span className="hud-metric-val">{heightM.toLocaleString()} m</span>
        </div>
        <div className="hud-metric">
          <span className="hud-metric-label">REGION</span>
          <span className="hud-metric-val">{region}</span>
        </div>
      </div>
    </div>
  );
}
