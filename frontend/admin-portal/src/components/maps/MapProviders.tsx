/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * MapProviders — per-provider precedence, enablement, Secret Manager
 * *references* (never values), entitlement readiness, budgets and probes.
 * Every unavailability shows its reason: a configured key alone is not health.
 */

import { useCallback, useEffect, useState } from "react";

import {
  MapProviderConfig,
  MapProvidersResponse,
  getMapProviders,
  mapProviderAction,
  putMapProviders,
} from "../../api";
import "./maps.css";

const PROVIDER_LABELS: Record<string, string> = {
  "google-photoreal-direct": "Google Photorealistic (direct)",
  "google-photoreal-ion": "Google Photorealistic (Cesium ion)",
  "ion-bing-aerial": "Bing Aerial (ion)",
  "ion-bing-labels": "Bing Aerial with Labels (ion)",
  "esri-satellite": "Esri Satellite",
  "mapbox-globe": "Mapbox Globe",
  "mapbox-satellite": "Mapbox Satellite",
  "osm-standard": "OpenStreetMap",
  "offline-raster": "Offline raster package",
  "offline-story": "Offline story fallback",
};

type Draft = { secret: string; precedence: string };

export function MapProviders({ companyId }: { companyId: string | null }) {
  const [data, setData] = useState<MapProvidersResponse | null>(null);
  const [drafts, setDrafts] = useState<Record<string, Draft>>({});
  const [error, setError] = useState<string | null>(null);
  const [status, setStatus] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    setError(null);
    try {
      const response = await getMapProviders(companyId);
      setData(response);
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : "Could not load map providers.");
    }
  }, [companyId]);

  useEffect(() => {
    void load();
  }, [load]);

  function draftFor(row: MapProviderConfig): Draft {
    return drafts[row.provider_id] ?? { secret: "", precedence: String(row.precedence) };
  }

  async function saveRow(row: MapProviderConfig, enabled: boolean) {
    if (!data) return;
    setBusy(true);
    setError(null);
    setStatus(null);
    const draft = draftFor(row);
    try {
      const saved = await putMapProviders(companyId, [
        {
          provider_id: row.provider_id,
          enabled,
          precedence: Number(draft.precedence) || row.precedence,
          secret_reference: draft.secret ? draft.secret : row.secret_reference,
          approved_endpoints: row.approved_endpoints,
          entitlement_status: row.entitlement_status,
          budget_config: row.budget_config,
          expected_revision: row.config_revision,
        },
      ]);
      setData({ ...data, providers: mergeProviders(data.providers, saved.providers) });
      setStatus(`${PROVIDER_LABELS[row.provider_id] ?? row.provider_id} saved.`);
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : "Save failed.");
    } finally {
      setBusy(false);
    }
  }

  async function runAction(row: MapProviderConfig, action: "probe" | "rotate-reference") {
    setBusy(true);
    setError(null);
    setStatus(null);
    const draft = draftFor(row);
    try {
      const body =
        action === "rotate-reference"
          ? { secret_reference: draft.secret || row.secret_reference, expected_revision: row.config_revision }
          : { expected_revision: row.config_revision };
      const saved = await mapProviderAction(row.provider_id, action, companyId, body);
      if (data) {
        setData({
          ...data,
          providers: data.providers.map((entry) => (entry.provider_id === saved.provider_id ? saved : entry)),
        });
      }
      setStatus(`${PROVIDER_LABELS[row.provider_id] ?? row.provider_id}: probe ${saved.last_probe_status ?? "run"}.`);
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : "Action failed.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="settings-card map-admin" data-component-id="settings-map-providers">
      <div className="settings-card-head">
        <div className="settings-card-ic" aria-hidden="true">
          map
        </div>
        <div>
          <h3>Immersive map providers</h3>
          <p className="settings-card-sub">
            Precedence, credentials via Secret Manager references, entitlement readiness and health.
            Provider responses and probes never display credential values.
          </p>
        </div>
        <span className="settings-card-tag">Platform</span>
      </div>
      <div className="settings-card-body">
        {error && (
          <div className="map-error" role="alert" data-component-id="map-providers-error">
            {error}
          </div>
        )}
        {status && (
          <p className="map-ok" data-component-id="map-providers-status">
            {status}
          </p>
        )}
        {!data ? (
          <p className="map-hint">Loading providers…</p>
        ) : (
          <table className="map-table">
            <thead>
              <tr>
                <th>Source</th>
                <th>Status</th>
                <th>Precedence</th>
                <th>Secret reference</th>
                <th>Actions</th>
              </tr>
            </thead>
            <tbody>
              {data.providers.map((row) => {
                const draft = draftFor(row);
                const unavailable = row.effective_health !== "ready";
                return (
                  <tr key={row.provider_id} data-component-id={`map-provider-${row.provider_id}`}>
                    <td>
                      <strong>{PROVIDER_LABELS[row.provider_id] ?? row.provider_id}</strong>
                      <span className="map-reason">entitlement: {row.entitlement_status}</span>
                    </td>
                    <td>
                      <span className={`map-badge ${row.effective_health === "ready" ? "ready" : "unavailable"}`}>
                        {row.effective_health ?? "unknown"}
                      </span>
                      {unavailable && row.effective_reason && (
                        <span className="map-reason">{row.effective_reason}</span>
                      )}
                    </td>
                    <td>
                      <input
                        className="admin-form-input"
                        style={{ width: 70 }}
                        type="number"
                        min={0}
                        value={draft.precedence}
                        onChange={(e) =>
                          setDrafts((f) => ({
                            ...f,
                            [row.provider_id]: { ...draft, precedence: e.target.value },
                          }))
                        }
                        aria-label={`Precedence for ${PROVIDER_LABELS[row.provider_id] ?? row.provider_id}`}
                        data-component-id={`map-provider-precedence-${row.provider_id}`}
                      />
                    </td>
                    <td>
                      <input
                        className="admin-form-input map-secret-input"
                        type="password"
                        autoComplete="new-password"
                        placeholder={row.secret_reference ?? "Not configured"}
                        value={draft.secret}
                        onChange={(e) =>
                          setDrafts((f) => ({
                            ...f,
                            [row.provider_id]: { ...draft, secret: e.target.value },
                          }))
                        }
                        aria-label={`Secret Manager reference for ${PROVIDER_LABELS[row.provider_id] ?? row.provider_id}`}
                        data-component-id={`map-provider-secret-${row.provider_id}`}
                      />
                      <span className="map-reason">
                        Reference only — values stay in Secret Manager and are never shown.
                      </span>
                    </td>
                    <td>
                      <div className="map-actions">
                        <button
                          type="button"
                          className="toggle-switch on"
                          style={{ display: "inline-block" }}
                          aria-pressed={row.enabled}
                          disabled={busy}
                          onClick={() => void saveRow(row, !row.enabled)}
                          aria-label={`Toggle ${PROVIDER_LABELS[row.provider_id] ?? row.provider_id}`}
                          data-component-id={`map-provider-toggle-${row.provider_id}`}
                        />
                        <button
                          type="button"
                          className="admin-btn-ghost"
                          disabled={busy}
                          onClick={() => void runAction(row, "probe")}
                          data-component-id={`map-provider-probe-${row.provider_id}`}
                        >
                          Probe
                        </button>
                        <button
                          type="button"
                          className="admin-btn-ghost"
                          disabled={busy}
                          onClick={() => void runAction(row, "rotate-reference")}
                          data-component-id={`map-provider-rotate-${row.provider_id}`}
                        >
                          Rotate reference
                        </button>
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
      </div>
    </section>
  );
}

function mergeProviders(
  current: MapProviderConfig[],
  saved: MapProviderConfig[],
): MapProviderConfig[] {
  const savedById = new Map(saved.map((row) => [row.provider_id, row]));
  return current.map((row) => savedById.get(row.provider_id) ?? row);
}
