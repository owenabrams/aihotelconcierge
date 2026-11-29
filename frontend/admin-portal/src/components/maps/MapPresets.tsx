/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * MapPresets — control-plane manager for GLSL post-processing sensor looks:
 * NVG (Night Vision), FLIR (Thermal), CRT Monitor, Noir, and Snow filters.
 */

import { useCallback, useEffect, useState } from "react";
import type { ReactElement } from "react";
import { getMapPresets, putMapPresets } from "../../api";
import type { MapPresetConfig } from "../../api";
import "./maps.css";

const KNOWN_PRESETS: Array<{
  preset_id: string;
  name: string;
  description: string;
  defaultValues: Record<string, number | string>;
}> = [
  {
    preset_id: "natural",
    name: "Natural Photoreal",
    description: "Standard daytime lighting and atmospheric scattering",
    defaultValues: { saturation: 1.0, contrast: 1.0 },
  },
  {
    preset_id: "nvg",
    name: "NVG (Night Vision)",
    description: "Gen-3 green phosphor matrix with scintillation noise and radial vignette",
    defaultValues: { grain_intensity: 0.22, vignette_power: 2.2, phosphor_gain: 1.4 },
  },
  {
    preset_id: "flir",
    name: "FLIR (Thermal Radiance)",
    description: "Multi-tier Ironbow false-color gradient mapping surface temperature",
    defaultValues: { palette: "ironbow", contrast_curve: 1.35, black_clip: 0.1 },
  },
  {
    preset_id: "crt",
    name: "CRT Tactical Monitor",
    description: "Cathode-ray tube horizontal scanlines, phosphor persistence & RGB separation",
    defaultValues: { scanline_density: 480, aberration_px: 2.5, scanline_strength: 0.35 },
  },
  {
    preset_id: "noir",
    name: "Noir Silhouette",
    description: "Monochrome high-contrast edge isolation for predator tracking against savannah",
    defaultValues: { contrast: 1.8, grain: 0.15 },
  },
  {
    preset_id: "snow",
    name: "Alkaline Dust / Snow",
    description: "Cool high-albedo filter simulating Lake Natron / Magadi salt flats glare",
    defaultValues: { brightness_boost: 0.2, blue_tint: 0.15 },
  },
  {
    preset_id: "calm",
    name: "Calm Subdued",
    description: "Muted warm tones for relaxing evening travelogues",
    defaultValues: { saturation: 0.75, warm_tint: 0.1 },
  },
];

export function MapPresets({ companyId }: { companyId: string | null }): ReactElement {
  const [presets, setPresets] = useState<MapPresetConfig[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [status, setStatus] = useState<string | null>(null);

  const load = useCallback(async () => {
    if (!companyId) return;
    setBusy(true);
    setError(null);
    try {
      const res = await getMapPresets(companyId);
      const loadedMap = new Map(res.presets.map((p) => [p.preset_id, p]));
      const merged: MapPresetConfig[] = KNOWN_PRESETS.map((def) => {
        const existing = loadedMap.get(def.preset_id);
        if (existing) return existing;
        return {
          preset_id: def.preset_id,
          enabled: true,
          values: def.defaultValues,
          revision: 1,
        };
      });
      setPresets(merged);
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : "Could not load map presets.");
    } finally {
      setBusy(false);
    }
  }, [companyId]);

  useEffect(() => {
    load();
  }, [load]);

  function handleToggle(presetId: string) {
    setPresets((prev) =>
      prev.map((p) =>
        p.preset_id === presetId ? { ...p, enabled: !p.enabled } : p,
      ),
    );
  }

  async function handleSave() {
    if (!companyId) return;
    setBusy(true);
    setError(null);
    setStatus(null);
    try {
      const payload = presets.map((p) => ({
        preset_id: p.preset_id,
        enabled: p.enabled,
        values: p.values,
        expected_revision: p.revision,
      }));
      await putMapPresets(companyId, payload);
      setStatus("Sensor presets saved successfully.");
      await load();
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : "Failed to save presets.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="settings-card map-admin" data-component-id="settings-map-presets">
      <div className="settings-card-head">
        <div className="settings-card-ic" aria-hidden="true">
          eye
        </div>
        <div>
          <h3>Visual sensor presets</h3>
          <p className="settings-card-sub">
            Tune GLSL post-processing shaders: Night Vision (NVG), thermal radiance (FLIR),
            tactical CRT monitors, and monochrome predator silhouette modes.
          </p>
        </div>
        <span className="settings-card-tag">Sensors</span>
      </div>

      <div className="settings-card-body">
        {error && (
          <div className="map-error" role="alert" data-component-id="map-presets-error">
            {error}
          </div>
        )}
        {status && (
          <p className="map-ok" data-component-id="map-presets-status">
            {status}
          </p>
        )}

        <table className="map-table">
          <thead>
            <tr>
              <th>Preset</th>
              <th>Status</th>
              <th>Shader Configuration</th>
              <th>Revision</th>
            </tr>
          </thead>
          <tbody>
            {presets.map((p) => {
              const meta = KNOWN_PRESETS.find((k) => k.preset_id === p.preset_id);
              return (
                <tr key={p.preset_id}>
                  <td>
                    <strong>{meta?.name ?? p.preset_id}</strong>
                    <span className="map-reason">{meta?.description}</span>
                  </td>
                  <td>
                    <button
                      type="button"
                      className={`map-badge ${p.enabled ? "ready" : "unavailable"}`}
                      style={{ cursor: "pointer", border: "none" }}
                      onClick={() => handleToggle(p.preset_id)}
                      title="Click to toggle preset availability"
                    >
                      {p.enabled ? "ENABLED" : "DISABLED"}
                    </button>
                  </td>
                  <td>
                    <div style={{ fontSize: 11, fontFamily: "monospace", color: "#555" }}>
                      {Object.entries(p.values)
                        .map(([k, v]) => `${k}: ${v}`)
                        .join(" · ")}
                    </div>
                  </td>
                  <td>r{p.revision}</td>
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
            data-component-id="btn-save-map-presets"
          >
            {busy ? "Saving…" : "Save Sensor Presets"}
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
