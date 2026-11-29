/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Dual-Layer Imagery Split Slider (Optical Satellite vs. Topographic Relief).
 *
 * Ported 1:1 from Bilawal Sidhu's gods-eye-view:
 * - src/ui/imagerySplit.js (Cesium SplitDirection.LEFT / SplitDirection.RIGHT
 *   and scene.splitPosition draggable vertical divider).
 */

import { useEffect, useRef, useState } from "react";
import type { ReactElement } from "react";
import { ARCGIS_WORLD_TOPO_URL } from "../providers/keylessTerrain";

type CesiumType = typeof import("cesium");

type Props = {
  viewer?: import("cesium").Viewer;
  Cesium?: CesiumType;
  isActive: boolean;
  onClose?: () => void;
};

export function SeasonalSplitSlider({
  viewer,
  Cesium,
  isActive,
}: Props): ReactElement | null {
  const [splitRatio, setSplitRatio] = useState(0.5);
  const isDraggingRef = useRef(false);
  const containerRef = useRef<HTMLDivElement>(null);
  const secondaryLayerRef = useRef<import("cesium").ImageryLayer | null>(null);

  useEffect(() => {
    if (!viewer || !Cesium || !isActive || viewer.isDestroyed()) {
      if (viewer && !viewer.isDestroyed() && secondaryLayerRef.current) {
        viewer.imageryLayers.remove(secondaryLayerRef.current);
        secondaryLayerRef.current = null;
        if (viewer.imageryLayers.length > 0 && Cesium) {
          viewer.imageryLayers.get(0).splitDirection = Cesium.SplitDirection.NONE;
        }
        (viewer.scene as unknown as { splitPosition: number }).splitPosition = 0.5;
      }
      return;
    }

    let cancelled = false;

    const attachSplitLayers = async () => {
      try {
        if (viewer.isDestroyed()) return;
        if (viewer.imageryLayers.length > 0) {
          const baseLayer = viewer.imageryLayers.get(0);
          baseLayer.splitDirection = Cesium.SplitDirection.LEFT;
        }

        let topoProvider: import("cesium").ImageryProvider;
        try {
          topoProvider = await Cesium.ArcGisMapServerImageryProvider.fromUrl(
            ARCGIS_WORLD_TOPO_URL,
            { enablePickFeatures: false },
          );
        } catch {
          topoProvider = new Cesium.UrlTemplateImageryProvider({
            url: "https://services.arcgisonline.com/ArcGIS/rest/services/World_Topo_Map/MapServer/tile/{z}/{y}/{x}",
            maximumLevel: 18,
          });
        }

        if (cancelled || viewer.isDestroyed()) return;
        const secondaryLayer = viewer.imageryLayers.addImageryProvider(topoProvider);
        secondaryLayer.splitDirection = Cesium.SplitDirection.RIGHT;
        secondaryLayer.alpha = 0.96;
        secondaryLayerRef.current = secondaryLayer;

        (viewer.scene as unknown as { splitPosition: number }).splitPosition = splitRatio;
      } catch (err) {
        console.warn("Could not attach imagery split layer:", err);
      }
    };

    void attachSplitLayers();

    return () => {
      cancelled = true;
      if (viewer && !viewer.isDestroyed()) {
        if (secondaryLayerRef.current) {
          viewer.imageryLayers.remove(secondaryLayerRef.current);
          secondaryLayerRef.current = null;
        }
        if (viewer.imageryLayers.length > 0 && Cesium) {
          const baseLayer = viewer.imageryLayers.get(0);
          baseLayer.splitDirection = Cesium.SplitDirection.NONE;
        }
      }
    };
  }, [viewer, Cesium, isActive]);

  useEffect(() => {
    if (viewer && !viewer.isDestroyed() && isActive) {
      (viewer.scene as unknown as { splitPosition: number }).splitPosition = splitRatio;
    }
  }, [viewer, splitRatio, isActive]);

  function handlePointerDown(e: React.PointerEvent) {
    isDraggingRef.current = true;
    (e.target as HTMLElement).setPointerCapture(e.pointerId);
  }

  function handlePointerMove(e: React.PointerEvent) {
    if (!isDraggingRef.current || !containerRef.current) return;
    const rect = containerRef.current.getBoundingClientRect();
    const ratio = Math.max(0.05, Math.min(0.95, (e.clientX - rect.left) / rect.width));
    setSplitRatio(ratio);
  }

  function handlePointerUp(e: React.PointerEvent) {
    isDraggingRef.current = false;
    try {
      (e.target as HTMLElement).releasePointerCapture(e.pointerId);
    } catch {
      // Ignore if capture was already released
    }
  }

  if (!isActive) return null;

  return (
    <div
      className="seasonal-split-overlay"
      ref={containerRef}
      onPointerMove={handlePointerMove}
      onPointerUp={handlePointerUp}
      aria-label="Imagery comparison split slider"
    >
      <div className="split-label split-label-left">
        <strong>OPTICAL SATELLITE</strong>
        <span>High-resolution aerial imagery</span>
      </div>
      <div className="split-label split-label-right">
        <strong>TOPOGRAPHIC RELIEF</strong>
        <span>Elevation contours &amp; hydrography</span>
      </div>

      <div
        className="split-divider-line"
        style={{ left: `${splitRatio * 100}%` }}
        onPointerDown={handlePointerDown}
      >
        <div className="split-handle-knob" title="Drag to compare Optical vs. Topographic Relief">
          <span>↔</span>
        </div>
      </div>
    </div>
  );
}
