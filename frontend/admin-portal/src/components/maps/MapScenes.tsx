/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * MapScenes — authored journey scenes: case-scoped list with the review /
 * publish / revoke lifecycle. Publishing requires content permission and the
 * staged publishing capability; revocation is immediate for new reads.
 */

import { useCallback, useEffect, useState } from "react";

import { MapScene, createSceneDraft, getMapSafety, listCaseScenes, sceneAction } from "../../api";
import "./maps.css";

export function MapScenes({ companyId }: { companyId: string | null }) {
  const [caseId, setCaseId] = useState("");
  const [scenes, setScenes] = useState<MapScene[] | null>(null);
  const [selectedSceneId, setSelectedSceneId] = useState<string | null>(null);
  const [publishingAllowed, setPublishingAllowed] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [status, setStatus] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!companyId) {
      setPublishingAllowed(false);
      return;
    }
    getMapSafety(companyId)
      .then((snapshot) => setPublishingAllowed(snapshot.effective_capabilities.scene_publishing))
      .catch(() => setPublishingAllowed(false));
  }, [companyId]);

  const load = useCallback(async (target: string) => {
    if (!target.trim()) return;
    setBusy(true);
    setError(null);
    try {
      const response = await listCaseScenes(target.trim());
      setScenes(response.scenes);
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : "Could not load scenes.");
    } finally {
      setBusy(false);
    }
  }, []);

  async function act(scene: MapScene, action: "review" | "publish" | "revoke") {
    setBusy(true);
    setError(null);
    setStatus(null);
    try {
      await sceneAction(scene.scene_id, action, scene.revision);
      await load(caseId);
      setStatus(`Scene ${action === "review" ? "moved to review" : action + "ed"}.`);
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : "Action failed.");
    } finally {
      setBusy(false);
    }
  }

  async function handleAutoDirect() {
    if (!caseId.trim()) return;
    setBusy(true);
    setError(null);
    setStatus(null);
    try {
      const timestamp = new Date().toISOString().substring(11, 19).replace(/:/g, "");
      const draftPayload = {
        scene_key: `nepal-style-replay-${timestamp}`,
        title: `Authored Safari Replay (Case ${caseId.slice(0, 8)})`,
        version: 1,
        source_revision: "git-main",
        audience: "client",
        shots: [
          {
            ordinal: 1,
            kind: "overview",
            title: "Plains Overview & Ecosystem Staging",
            caption: "Macroscopic wide view over Mara-Serengeti migration corridor.",
            duration_ms: 4000,
            camera_intent: { height: 18000, heading: 195, pitch: -45 },
            layer_intent: { "ecosystem-boundaries": true },
          },
          {
            ordinal: 2,
            kind: "travel",
            title: "Traverse Trail & River Embankment Approach",
            caption: "Camera glides downward along the verified vehicle track.",
            duration_ms: 3600,
            camera_intent: { height: 1200, heading: 215, pitch: -30 },
            layer_intent: { "recorded-route": true },
          },
          {
            ordinal: 3,
            kind: "settle",
            title: "Eyewitness Sighting & Hippo Pools Ford",
            caption: "Locked close-up onto witness sighting node and EXIF coordinates.",
            duration_ms: 4500,
            camera_intent: { height: 250, heading: 220, pitch: -25 },
            layer_intent: { "witness-sightings": true },
          },
          {
            ordinal: 4,
            kind: "hold",
            title: "Campfire Memoir Reflection & Memory Recall",
            caption: "Cinematic orbit holding position over the evening lodge campsite.",
            duration_ms: 5000,
            camera_intent: { height: 600, heading: 90, pitch: -20 },
            layer_intent: { "all": true },
          },
        ],
      };
      await createSceneDraft(caseId.trim(), draftPayload);
      setStatus("Auto-directed scene draft generated successfully.");
      await load(caseId);
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : "Auto-direct scene generation failed.");
    } finally {
      setBusy(false);
    }
  }

  const selectedScene = scenes?.find((s) => s.scene_id === selectedSceneId) ?? null;

  return (
    <section className="settings-card map-admin" data-component-id="settings-map-scenes">
      <div className="settings-card-head">
        <div className="settings-card-ic" aria-hidden="true">
          film
        </div>
        <div>
          <h3>Journey scenes & director</h3>
          <p className="settings-card-sub">
            Authored, versioned Nepal-style trip scenes with camera director shots (overview,
            travel, settle, hold). Drafts are private; only reviewed scenes publish.
          </p>
        </div>
        <span className="settings-card-tag">Scenes</span>
      </div>
      <div className="settings-card-body">
        {error && (
          <div className="map-error" role="alert" data-component-id="map-scenes-error">
            {error}
          </div>
        )}
        {status && (
          <p className="map-ok" data-component-id="map-scenes-status">
            {status}
          </p>
        )}
        <div className="map-actions" style={{ marginBottom: 10 }}>
          <input
            className="admin-form-input"
            style={{ maxWidth: 320 }}
            type="text"
            placeholder="Case ID"
            value={caseId}
            onChange={(e) => setCaseId(e.target.value)}
            aria-label="Case ID"
            data-component-id="map-scenes-case-id"
          />
          <button
            type="button"
            className="admin-btn-ghost"
            disabled={busy || !caseId.trim()}
            onClick={() => void load(caseId)}
            data-component-id="map-scenes-load"
          >
            Load scenes
          </button>
          <button
            type="button"
            className="admin-btn-primary"
            disabled={busy || !caseId.trim()}
            onClick={() => void handleAutoDirect()}
            data-component-id="map-scenes-auto-direct"
            title="Auto-direct a complete Nepal-style 4-shot cinematic sequence"
          >
            🎬 Auto-Direct Scene from Case
          </button>
        </div>
        {!publishingAllowed && (
          <p className="map-hint" data-component-id="map-scenes-publishing-blocked">
            Scene publishing is currently disabled by release controls — drafts and reviews still
            work, publishing stays blocked.
          </p>
        )}
        {!scenes ? (
          <p className="map-hint">Enter a case ID to list its authored scenes.</p>
        ) : scenes.length === 0 ? (
          <p className="map-hint">No scenes for this case. Click 'Auto-Direct Scene from Case' to create one.</p>
        ) : (
          <>
            <table className="map-table">
              <thead>
                <tr>
                  <th>Title</th>
                  <th>Key</th>
                  <th>Status</th>
                  <th>Shots</th>
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody>
                {scenes.map((scene) => (
                  <tr key={scene.scene_id} data-component-id={`map-scene-${scene.scene_id}`}>
                    <td>
                      <strong
                        style={{ cursor: "pointer", color: "#4a235a", textDecoration: "underline" }}
                        onClick={() =>
                          setSelectedSceneId(
                            selectedSceneId === scene.scene_id ? null : scene.scene_id,
                          )
                        }
                      >
                        {scene.title}
                      </strong>
                    </td>
                    <td>{scene.scene_key}</td>
                    <td>
                      <span className={`map-badge ${scene.status === "published" ? "ready" : "info"}`}>
                        {scene.status}
                      </span>
                    </td>
                    <td>
                      <button
                        type="button"
                        className="admin-btn-ghost"
                        style={{ fontSize: 11, padding: "2px 6px" }}
                        onClick={() =>
                          setSelectedSceneId(
                            selectedSceneId === scene.scene_id ? null : scene.scene_id,
                          )
                        }
                      >
                        {scene.shots.length} shots {selectedSceneId === scene.scene_id ? "▲" : "▼"}
                      </button>
                    </td>
                    <td>
                      <div className="map-actions">
                        {scene.status === "draft" && (
                          <button
                            type="button"
                            className="admin-btn-ghost"
                            disabled={busy}
                            onClick={() => void act(scene, "review")}
                            data-component-id={`map-scene-review-${scene.scene_id}`}
                          >
                            Submit for review
                          </button>
                        )}
                        {scene.status === "in_review" && (
                          <button
                            type="button"
                            className="admin-btn-primary"
                            disabled={busy || !publishingAllowed}
                            onClick={() => void act(scene, "publish")}
                            data-component-id={`map-scene-publish-${scene.scene_id}`}
                          >
                            Publish
                          </button>
                        )}
                        {scene.status !== "revoked" && (
                          <button
                            type="button"
                            className="admin-btn-ghost"
                            disabled={busy}
                            onClick={() => void act(scene, "revoke")}
                            data-component-id={`map-scene-revoke-${scene.scene_id}`}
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

            {/* Selected Scene Shots Inspector */}
            {selectedScene && (
              <div
                style={{
                  marginTop: 16,
                  padding: 14,
                  background: "rgba(74, 35, 90, 0.04)",
                  border: "1px solid rgba(74, 35, 90, 0.15)",
                  borderRadius: 6,
                }}
              >
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                  <h4 style={{ margin: 0, color: "#4a235a" }}>
                    Scene Director Shots: {selectedScene.title}
                  </h4>
                  <span style={{ fontSize: 12, color: "#7a5c86" }}>
                    {selectedScene.shots.length} shot milestones
                  </span>
                </div>
                <table className="map-table" style={{ marginTop: 8 }}>
                  <thead>
                    <tr>
                      <th>#</th>
                      <th>Kind</th>
                      <th>Title & Caption</th>
                      <th>Duration</th>
                      <th>Camera Intent</th>
                    </tr>
                  </thead>
                  <tbody>
                    {selectedScene.shots.map((shot) => (
                      <tr key={shot.shot_id}>
                        <td><strong>{shot.ordinal}</strong></td>
                        <td>
                          <span className="map-badge ready" style={{ textTransform: "uppercase" }}>
                            {shot.kind}
                          </span>
                        </td>
                        <td>
                          <strong>{shot.title ?? "Untitled Shot"}</strong>
                          <span className="map-reason">{shot.caption}</span>
                        </td>
                        <td>{shot.duration_ms / 1000}s</td>
                        <td style={{ fontSize: 11, fontFamily: "monospace" }}>
                          {JSON.stringify(shot.camera_intent)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </>
        )}
      </div>
    </section>
  );
}
