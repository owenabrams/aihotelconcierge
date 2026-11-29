/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * MapAssets — the licensed GLB/model registry: creator, license evidence,
 * rights, hashes and approval state. Assets with license omissions stay
 * draft until approved; registration never implies approval.
 */

import { useCallback, useEffect, useState } from "react";

import { MapModelAsset, createMapModel, getMapModels, mapModelAction } from "../../api";
import "./maps.css";

export function MapAssets() {
  const [assets, setAssets] = useState<MapModelAsset[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [status, setStatus] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [storageRef, setStorageRef] = useState("");
  const [licenseUrl, setLicenseUrl] = useState("");

  const load = useCallback(async () => {
    setError(null);
    try {
      const response = await getMapModels();
      setAssets(response.assets);
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : "Could not load model assets.");
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  async function register() {
    setBusy(true);
    setError(null);
    setStatus(null);
    try {
      await createMapModel({
        asset_type: "safari_vehicle",
        storage_ref: storageRef.trim(),
        sha256: "0".repeat(64),
        license_url: licenseUrl.trim(),
        rights: {},
        asset_metadata: {},
      });
      setStorageRef("");
      setLicenseUrl("");
      await load();
      setStatus("Asset registered as draft. Approve after rights verification.");
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : "Registration failed.");
    } finally {
      setBusy(false);
    }
  }

  async function act(asset: MapModelAsset, action: "approve" | "revoke") {
    setBusy(true);
    setError(null);
    try {
      await mapModelAction(asset.id, action);
      await load();
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : "Action failed.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="settings-card map-admin" data-component-id="settings-map-assets">
      <div className="settings-card-head">
        <div className="settings-card-ic" aria-hidden="true">
          glb
        </div>
        <div>
          <h3>Map model assets</h3>
          <p className="settings-card-sub">
            Licensed person, vehicle, bicycle, boat and balloon models with rights evidence, hashes
            and attribution. License omissions block approval.
          </p>
        </div>
        <span className="settings-card-tag">Assets</span>
      </div>
      <div className="settings-card-body">
        {error && (
          <div className="map-error" role="alert" data-component-id="map-assets-error">
            {error}
          </div>
        )}
        {status && (
          <p className="map-ok" data-component-id="map-assets-status">
            {status}
          </p>
        )}
        <div className="map-actions" style={{ marginBottom: 10 }}>
          <input
            className="admin-form-input"
            style={{ maxWidth: 280 }}
            type="text"
            placeholder="Storage reference (gs://…)"
            value={storageRef}
            onChange={(e) => setStorageRef(e.target.value)}
            aria-label="Model storage reference"
            data-component-id="map-assets-storage-ref"
          />
          <input
            className="admin-form-input"
            style={{ maxWidth: 280 }}
            type="url"
            placeholder="https:// license URL"
            value={licenseUrl}
            onChange={(e) => setLicenseUrl(e.target.value)}
            aria-label="Model license URL"
            data-component-id="map-assets-license-url"
          />
          <button
            type="button"
            className="admin-btn-ghost"
            disabled={busy || !storageRef.trim() || !licenseUrl.trim()}
            onClick={() => void register()}
            data-component-id="map-assets-register"
          >
            Register draft
          </button>
        </div>
        {!assets ? (
          <p className="map-hint">Loading assets…</p>
        ) : assets.length === 0 ? (
          <p className="map-hint">No models registered yet.</p>
        ) : (
          <table className="map-table">
            <thead>
              <tr>
                <th>Type</th>
                <th>Storage</th>
                <th>License</th>
                <th>Status</th>
                <th>Actions</th>
              </tr>
            </thead>
            <tbody>
              {assets.map((asset) => (
                <tr key={asset.id} data-component-id={`map-asset-${asset.id}`}>
                  <td>{asset.asset_type}</td>
                  <td style={{ maxWidth: 220, overflowWrap: "anywhere" }}>{asset.storage_ref}</td>
                  <td style={{ maxWidth: 200, overflowWrap: "anywhere" }}>{asset.license_url}</td>
                  <td>
                    <span className={`map-badge ${asset.status === "approved" ? "ready" : "info"}`}>
                      {asset.status}
                    </span>
                  </td>
                  <td>
                    <div className="map-actions">
                      {asset.status !== "approved" && (
                        <button
                          type="button"
                          className="admin-btn-ghost"
                          disabled={busy}
                          onClick={() => void act(asset, "approve")}
                          data-component-id={`map-asset-approve-${asset.id}`}
                        >
                          Approve
                        </button>
                      )}
                      {asset.status !== "revoked" && (
                        <button
                          type="button"
                          className="admin-btn-ghost"
                          disabled={busy}
                          onClick={() => void act(asset, "revoke")}
                          data-component-id={`map-asset-revoke-${asset.id}`}
                        >
                          Revoke
                        </button>
                      )}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </section>
  );
}
