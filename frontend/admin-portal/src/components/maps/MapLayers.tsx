/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * MapLayers — control-plane manager for 3D map data and overlay layers:
 * GPS recorded trails, dead reckoning tracks, RainViewer Doppler radar,
 * FIRMS active thermal anomalies, wildlife migration corridors, and park geofences.
 */

import { useCallback, useEffect, useState } from "react";
import type { ReactElement } from "react";
import { getMapLayers, putMapLayers } from "../../api";
import type { MapLayerConfig } from "../../api";
import "./maps.css";

const KNOWN_SAFARI_LAYERS: Array<{
  layer_id: string;
  name: string;
  description: string;
  category: "telemetry" | "weather" | "wildlife" | "geography";
}> = [
  {
    layer_id: "recorded-route",
    name: "GPS Recorded Route",
    description: "Verified historical tourist and vehicle breadcrumb tracks",
    category: "telemetry",
  },
  {
    layer_id: "estimated-route",
    name: "Dead Reckoning Track",
    description: "Extrapolated position fill using speed decay between fixes",
    category: "telemetry",
  },
  {
    layer_id: "planned-route",
    name: "Planned Itinerary Corridor",
    description: "Authorised tour package route and lodge waypoints",
    category: "telemetry",
  },
  {
    layer_id: "weather-radar",
    name: "RainViewer Doppler Radar",
    description: "Global live precipitation reflectivity and cloud animation",
    category: "weather",
  },
  {
    layer_id: "firms-thermal",
    name: "NASA FIRMS Fire Hotspots",
    description: "Satellite thermal anomaly detections for wildfire monitoring",
    category: "weather",
  },
  {
    layer_id: "migration-corridors",
    name: "Great Migration Paths",
    description: "Historical wildebeest and zebra movement corridors",
    category: "wildlife",
  },
  {
    layer_id: "park-boundaries",
    name: "National Reserve Boundaries",
    description: "Official geofenced boundaries for Maasai Mara & Serengeti",
    category: "geography",
  },
  {
    layer_id: "trail-cams",
    name: "Trail Photogrammetry Nodes",
    description: "Mapillary street-level and bush trail panoramic nodes",
    category: "geography",
  },
];

export function MapLayers({ companyId }: { companyId: string | null }): ReactElement {
  const [layers, setLayers] = useState<MapLayerConfig[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [status, setStatus] = useState<string | null>(null);

  const load = useCallback(async () => {
    if (!companyId) return;
    setBusy(true);
    setError(null);
    try {
      const res = await getMapLayers(companyId);
      // Merge with default layer catalog if not present
      const loadedMap = new Map(res.layers.map((l) => [l.layer_id, l]));
      const merged: MapLayerConfig[] = KNOWN_SAFARI_LAYERS.map((def) => {
        const existing = loadedMap.get(def.layer_id);
        if (existing) return existing;
        return {
          layer_id: def.layer_id,
          enabled: true,
          config: { opacity: 0.85, refresh_sec: 60 },
          revision: 1,
        };
      });
      setLayers(merged);
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : "Could not load map layers.");
    } finally {
      setBusy(false);
    }
  }, [companyId]);

  useEffect(() => {
    load();
  }, [load]);

  function handleToggle(layerId: string) {
    setLayers((prev) =>
      prev.map((l) => (l.layer_id === layerId ? { ...l, enabled: !l.enabled } : l)),
    );
  }

  function handleOpacityChange(layerId: string, val: number) {
    setLayers((prev) =>
      prev.map((l) =>
        l.layer_id === layerId
          ? { ...l, config: { ...l.config, opacity: val } }
          : l,
      ),
    );
  }

  async function handleSave() {
    if (!companyId) return;
    setBusy(true);
    setError(null);
    setStatus(null);
    try {
      const payload = layers.map((l) => ({
        layer_id: l.layer_id,
        enabled: l.enabled,
        config: l.config,
        expected_revision: l.revision,
      }));
      await putMapLayers(companyId, payload);
      setStatus("Map layers saved successfully.");
      await load();
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : "Failed to save layers.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="settings-card map-admin" data-component-id="settings-map-layers">
      <div className="settings-card-head">
        <div className="settings-card-ic" aria-hidden="true">
          layers
        </div>
        <div>
          <h3>Map overlay layers</h3>
          <p className="settings-card-sub">
            Configure data feeds, weather radar, wildlife corridors, and ground trail layers
            projected over the 3D globe.
          </p>
        </div>
        <span className="settings-card-tag">Layers</span>
      </div>

      <div className="settings-card-body">
        {error && (
          <div className="map-error" role="alert" data-component-id="map-layers-error">
            {error}
          </div>
        )}
        {status && (
          <p className="map-ok" data-component-id="map-layers-status">
            {status}
          </p>
        )}

        <table className="map-table">
          <thead>
            <tr>
              <th>Layer</th>
              <th>Category</th>
              <th>Status</th>
              <th>Opacity</th>
              <th>Revision</th>
            </tr>
          </thead>
          <tbody>
            {layers.map((l) => {
              const meta = KNOWN_SAFARI_LAYERS.find((k) => k.layer_id === l.layer_id);
              const opacity = (l.config.opacity as number) ?? 0.85;
              return (
                <tr key={l.layer_id}>
                  <td>
                    <strong>{meta?.name ?? l.layer_id}</strong>
                    <span className="map-reason">{meta?.description}</span>
                  </td>
                  <td>
                    <span className="map-badge info">
                      {meta?.category ?? "general"}
                    </span>
                  </td>
                  <td>
                    <button
                      type="button"
                      className={`map-badge ${l.enabled ? "ready" : "unavailable"}`}
                      style={{ cursor: "pointer", border: "none" }}
                      onClick={() => handleToggle(l.layer_id)}
                      title="Click to toggle layer visibility"
                    >
                      {l.enabled ? "ACTIVE" : "DISABLED"}
                    </button>
                  </td>
                  <td>
                    <input
                      type="range"
                      min="0.1"
                      max="1.0"
                      step="0.05"
                      value={opacity}
                      onChange={(e) =>
                        handleOpacityChange(l.layer_id, parseFloat(e.target.value))
                      }
                      style={{ width: 80 }}
                    />
                    <span style={{ fontSize: 11, marginLeft: 6 }}>
                      {Math.round(opacity * 100)}%
                    </span>
                  </td>
                  <td>r{l.revision}</td>
                </tr>
              );
            })}
          </tbody>
        </table>

        <div className="map-actions" style={{ marginTop: 14 }}>
          <button
            type="button"
            className="admin-btn-primary"
            disabled={busy || !companyId}
            onClick={() => void handleSave()}
            data-component-id="btn-save-map-layers"
          >
            {busy ? "Saving…" : "Save Layer Settings"}
          </button>
          <button
            type="button"
            className="admin-btn-ghost"
            disabled={busy}
            onClick={() => void load()}
          >
            Reload
          </button>
        </div>
      </div>
    </section>
  );
}
