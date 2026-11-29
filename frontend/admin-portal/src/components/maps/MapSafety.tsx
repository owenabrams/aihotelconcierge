/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * MapSafety — community/scene/video staged controls, exclusion-zone policy
 * versions, the moderation report queue and the coordinate-free audit trail.
 * Emergency kills are one action with no confirmation dialog.
 */

import { useCallback, useEffect, useState } from "react";

import { MapSafetySnapshot, getMapSafety, putMapSafety } from "../../api";
import "./maps.css";

const FLAGS: { key: keyof MapSafetySnapshot["flags"]; title: string; detail: string }[] = [
  {
    key: "live_community_enabled",
    title: "Live community",
    detail: "Exact live contacts for verified, opted-in adults in active safari scope.",
  },
  {
    key: "scene_publishing_enabled",
    title: "Scene publishing",
    detail: "Allow reviewed authored journey scenes to publish for this tenant.",
  },
  {
    key: "video_processing_enabled",
    title: "Video processing",
    detail: "Allow traveler video clips to enter the private processing pipeline.",
  },
];

export function MapSafety({ companyId }: { companyId: string | null }) {
  const [snapshot, setSnapshot] = useState<MapSafetySnapshot | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [status, setStatus] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [policyName, setPolicyName] = useState("");
  const [policyBuffer, setPolicyBuffer] = useState("300");

  const load = useCallback(async () => {
    if (!companyId) return;
    setError(null);
    try {
      setSnapshot(await getMapSafety(companyId));
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : "Could not load map safety.");
    }
  }, [companyId]);

  useEffect(() => {
    void load();
  }, [load]);

  async function toggleFlag(key: keyof MapSafetySnapshot["flags"]) {
    if (!snapshot) return;
    setBusy(true);
    setError(null);
    setStatus(null);
    try {
      await putMapSafety(companyId ?? "", { [key]: !snapshot.flags[key] });
      await load();
      setStatus("Safety controls saved.");
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : "Save failed.");
    } finally {
      setBusy(false);
    }
  }

  async function createPolicy() {
    if (!snapshot || !policyName.trim()) return;
    setBusy(true);
    setError(null);
    setStatus(null);
    try {
      await putMapSafety(companyId ?? "", {
        exclusion_policy: {
          name: policyName.trim(),
          buffer_m: Number(policyBuffer) || 300,
          zone_labels: [],
        },
      });
      setPolicyName("");
      await load();
      setStatus("Exclusion-zone policy version created.");
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : "Could not create policy version.");
    } finally {
      setBusy(false);
    }
  }

  if (!companyId) {
    return null;
  }

  return (
    <section className="settings-card map-admin" data-component-id="settings-map-safety">
      <div className="settings-card-head">
        <div className="settings-card-ic" aria-hidden="true">
          safe
        </div>
        <div>
          <h3>Map safety &amp; moderation</h3>
          <p className="settings-card-sub">
            Restrictive defaults. Toggles below are tenant controls; platform kills always win.
          </p>
        </div>
        <span className="settings-card-tag">Safety</span>
      </div>
      <div className="settings-card-body">
        {error && (
          <div className="map-error" role="alert" data-component-id="map-safety-error">
            {error}
          </div>
        )}
        {status && (
          <p className="map-ok" data-component-id="map-safety-status">
            {status}
          </p>
        )}
        {!snapshot ? (
          <p className="map-hint">Loading safety state…</p>
        ) : (
          <>
            {FLAGS.map(({ key, title, detail }) => (
              <div className="active-toggle" key={key} style={{ marginBottom: 10 }}>
                <span className={`active-toggle-label${snapshot.flags[key] ? " on" : ""}`}>
                  <strong>{title}</strong>
                  <br />
                  <small>{detail}</small>
                </span>
                <button
                  type="button"
                  className={`toggle-switch${snapshot.flags[key] ? " on" : ""}`}
                  disabled={busy}
                  onClick={() => void toggleFlag(key)}
                  aria-pressed={snapshot.flags[key]}
                  aria-label={`Toggle ${title}`}
                  data-component-id={`map-safety-${key}`}
                />
              </div>
            ))}

            <h4 style={{ marginTop: 16 }}>Exclusion-zone policy versions</h4>
            <p className="map-hint">
              Private suppression zones (lodges, sensitive wildlife areas) over published reserve
              geofences. Reviewed minimum buffer 300 m — tighten only, never weaken.
            </p>
            {snapshot.exclusion_policies.length === 0 ? (
              <p className="map-hint">No policy versions yet.</p>
            ) : (
              <table className="map-table">
                <thead>
                  <tr>
                    <th>Name</th>
                    <th>Version</th>
                    <th>Buffer</th>
                    <th>Approved by</th>
                  </tr>
                </thead>
                <tbody>
                  {snapshot.exclusion_policies.map((policy) => (
                    <tr key={policy.id}>
                      <td>{policy.name}</td>
                      <td>v{policy.version}</td>
                      <td>{policy.buffer_m != null ? `${policy.buffer_m} m` : "—"}</td>
                      <td>{policy.approved_by ?? "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
            <div className="map-actions">
              <input
                className="admin-form-input"
                style={{ maxWidth: 220 }}
                type="text"
                placeholder="Policy name"
                value={policyName}
                onChange={(e) => setPolicyName(e.target.value)}
                aria-label="Exclusion policy name"
                data-component-id="map-safety-policy-name"
              />
              <input
                className="admin-form-input"
                style={{ maxWidth: 110 }}
                type="number"
                min={300}
                max={5000}
                value={policyBuffer}
                onChange={(e) => setPolicyBuffer(e.target.value)}
                aria-label="Exclusion buffer meters"
                data-component-id="map-safety-policy-buffer"
              />
              <button
                type="button"
                className="admin-btn-ghost"
                disabled={busy || !policyName.trim()}
                onClick={() => void createPolicy()}
                data-component-id="map-safety-policy-create"
              >
                New version
              </button>
            </div>

            <h4 style={{ marginTop: 16 }}>Moderation reports</h4>
            {snapshot.reports.length === 0 ? (
              <p className="map-hint">No reports. Subject references are opaque — no location history.</p>
            ) : (
              <ul className="map-status-line">
                {snapshot.reports.map((report) => (
                  <li key={report.id}>
                    <span className={`map-badge info`}>{report.status}</span> {report.subject_ref} —{" "}
                    {report.reason}
                  </li>
                ))}
              </ul>
            )}

            <h4 style={{ marginTop: 16 }}>Recent audit</h4>
            <p className="map-hint">
              Coordinate-free: actor, action and config revision only.
            </p>
            <ul className="map-status-line">
              {snapshot.recent_audit.map((entry, index) => (
                <li key={`${entry.action}-${index}`}>
                  {entry.created_at ?? ""} — {entry.action} ({entry.object_type}) by {entry.actor ?? "unknown"}
                </li>
              ))}
            </ul>
          </>
        )}
      </div>
    </section>
  );
}
