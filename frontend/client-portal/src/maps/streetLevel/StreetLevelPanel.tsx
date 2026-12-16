/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Street-Level & Trail Photogrammetry Panel.
 *
 * Provides a 360°/panoramic trail viewer for ground-level inspection,
 * with compass bearing sync and one-click jump into 3D cockpit mode.
 */

import { Suspense, lazy, useState, useEffect } from "react";
import type { ReactElement } from "react";
import type { TrailImageNode } from "./registry";
import { fetchTrailNodes } from "./registry";
import { findNearbyOpenGeoWorldScene } from "./openGeoWorldRegistry";
import "./openGeoWorld.css";

const OpenGeoWorldLodgeViewer = lazy(() => import("./OpenGeoWorldLodgeViewer"));

export type StreetLevelInitialTab = "auto" | "photos" | "lodge3d";

export function resolveInitialStreetTab(
  initialTab: StreetLevelInitialTab = "auto",
  latitude: number,
  longitude: number,
  activeBeatTitle?: string | null,
): "photos" | "lodge3d" {
  if (initialTab === "lodge3d") return "lodge3d";
  if (initialTab === "photos") return "photos";
  return findNearbyOpenGeoWorldScene(latitude, longitude, 35, activeBeatTitle)
    ? "lodge3d"
    : "photos";
}

type Props = {
  currentLat: number;
  currentLng: number;
  isOpen: boolean;
  initialTab?: StreetLevelInitialTab;
  onClose: () => void;
  onSyncBearing?: (compassAngle: number) => void;
  onJumpCockpitAtLocation?: (lat: number, lng: number, heading: number) => void;
  caseId?: string | null;
  expeditionId?: string | null;
  activeBeatTitle?: string | null;
};

export function StreetLevelPanel({
  currentLat,
  currentLng,
  isOpen,
  initialTab = "auto",
  onClose,
  onSyncBearing,
  onJumpCockpitAtLocation,
  caseId,
  expeditionId,
  activeBeatTitle,
}: Props): ReactElement | null {
  const [nodes, setNodes] = useState<TrailImageNode[]>([]);
  const [currentIndex, setCurrentIndex] = useState(0);
  const [syncBearingEnabled, setSyncBearingEnabled] = useState(true);
  const [loading, setLoading] = useState(false);
  const [panelTab, setPanelTab] = useState<"photos" | "lodge3d">(() =>
    resolveInitialStreetTab(initialTab, currentLat, currentLng, activeBeatTitle),
  );

  useEffect(() => {
    if (!isOpen) return;
    setPanelTab(resolveInitialStreetTab(initialTab, currentLat, currentLng, activeBeatTitle));
  }, [isOpen, initialTab, currentLat, currentLng, activeBeatTitle]);

  useEffect(() => {
    if (!isOpen) return;
    setLoading(true);
    fetchTrailNodes(currentLat, currentLng, null, {
      caseId: caseId ?? undefined,
      missionId: expeditionId ?? undefined,
      activeBeatTitle: activeBeatTitle ?? undefined,
    })
      .then((items) => {
        setNodes(items);
        setCurrentIndex(0);
      })
      .finally(() => setLoading(false));
  }, [isOpen, currentLat, currentLng, caseId, expeditionId, activeBeatTitle]);

  const activeNode = nodes[currentIndex] ?? null;

  useEffect(() => {
    if (panelTab === "photos" && activeNode && syncBearingEnabled && onSyncBearing) {
      onSyncBearing(activeNode.compassAngle);
    }
  }, [panelTab, activeNode, syncBearingEnabled, onSyncBearing]);

  if (!isOpen) return null;

  function handlePrev() {
    if (nodes.length === 0) return;
    setCurrentIndex((prev) => (prev > 0 ? prev - 1 : nodes.length - 1));
  }

  function handleNext() {
    if (nodes.length === 0) return;
    setCurrentIndex((prev) => (prev < nodes.length - 1 ? prev + 1 : 0));
  }

  return (
    <div className="street-level-panel" role="dialog" aria-label="Bush Trail Street Level Viewer">
      <div className="street-level-header">
        <div className="street-level-title">
          <span className="street-badge">
            {activeNode?.dayNum ? `DAY ${activeNode.dayNum} BEAT` : "TRAIL CAM"}
          </span>
          <strong>{activeNode ? activeNode.locationName : "Locating Trail Node..."}</strong>
          {activeNode?.beatTitle && (
            <div className="street-beat-link" style={{ fontSize: "11px", color: "#60a5fa", marginTop: "2px", fontWeight: 500 }}>
              ✦ Linked to Beat: {activeNode.beatTitle}
            </div>
          )}
        </div>
        <div className="street-mode-tabs" role="tablist" aria-label="Street view mode">
          <button
            type="button"
            role="tab"
            aria-selected={panelTab === "photos"}
            className={`street-mode-tab ${panelTab === "photos" ? "is-active" : ""}`}
            onClick={() => setPanelTab("photos")}
          >
            Trail Photos
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={panelTab === "lodge3d"}
            className={`street-mode-tab ${panelTab === "lodge3d" ? "is-active" : ""}`}
            onClick={() => setPanelTab("lodge3d")}
          >
            3D Lodge Walk
          </button>
        </div>
        <button
          type="button"
          className="street-close-btn"
          onClick={onClose}
          aria-label="Close street level view"
        >
          ✕
        </button>
      </div>

      {panelTab === "lodge3d" ? (
        <Suspense fallback={<div className="street-loading">Loading OpenGeoWorld 3D lodge viewer...</div>}>
          <OpenGeoWorldLodgeViewer
            currentLat={activeNode?.latitude ?? currentLat}
            currentLng={activeNode?.longitude ?? currentLng}
            locationHint={activeNode?.locationName ?? activeBeatTitle ?? null}
            onJumpCockpitAtLocation={onJumpCockpitAtLocation}
          />
        </Suspense>
      ) : (
        <>
          <div className="street-image-viewport">
        {loading && <div className="street-loading">Streaming photogrammetry frames...</div>}
        {activeNode && !loading && (
          <img
            src={activeNode.imageUrl}
            alt={activeNode.caption}
            className="street-frame-img"
          />
        )}
        {activeNode && (
          <div className="street-bearing-tag">
            HEADING: {activeNode.compassAngle}°
          </div>
        )}
      </div>

      {activeNode && (
        <div className="street-meta-body">
          <p className="street-caption">{activeNode.caption}</p>
          <div className="street-telemetry-row">
            <span>COORD: {activeNode.latitude.toFixed(4)}, {activeNode.longitude.toFixed(4)}</span>
            <span>TAGS: {activeNode.tags.join(" · ")}</span>
          </div>
        </div>
      )}

      <div className="street-controls-bar">
        <div className="street-nav-group">
          <button
            type="button"
            className="street-btn"
            onClick={handlePrev}
            title="Previous track node"
          >
            ◀ PREV
          </button>
          <span className="street-counter">
            {nodes.length > 0 ? `${currentIndex + 1} / ${nodes.length}` : "0 / 0"}
          </span>
          <button
            type="button"
            className="street-btn"
            onClick={handleNext}
            title="Next track node"
          >
            NEXT ▶
          </button>
        </div>

        <div className="street-action-group">
          <label className="street-sync-toggle">
            <input
              type="checkbox"
              checked={syncBearingEnabled}
              onChange={(e) => setSyncBearingEnabled(e.target.checked)}
            />
            SYNC HEADING
          </label>

          {activeNode && onJumpCockpitAtLocation && (
            <button
              type="button"
              className="street-jump-btn"
              onClick={() => {
                onJumpCockpitAtLocation(
                  activeNode.latitude,
                  activeNode.longitude,
                  activeNode.compassAngle,
                );
                onClose();
              }}
            >
              RIDE 1.8M COCKPIT
            </button>
          )}
        </div>
      </div>
        </>
      )}
    </div>
  );
}
