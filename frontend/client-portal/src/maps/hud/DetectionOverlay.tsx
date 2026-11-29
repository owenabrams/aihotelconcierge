/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Screen-Space 2D Detection Overlay.
 *
 * Projects 3D world entities into screen space coordinates on every animation
 * frame, rendering military-style targeting brackets and telemetry tags
 * over safari vehicles, wildlife, and ranger units in view.
 */

import { useEffect, useRef, useState } from "react";
import type { ReactElement } from "react";
import type { MapEntity } from "../entities/entityModel";
import { ENTITY_TYPE_LABELS } from "../entities/entityModel";

type CesiumType = typeof import("cesium");

type ProjectedTarget = {
  id: string;
  label: string;
  type: string;
  x: number;
  y: number;
  rangeM: number;
  headingDeg: number | null;
};

type Props = {
  viewer?: import("cesium").Viewer;
  Cesium?: CesiumType;
  entities: MapEntity[];
  enabled?: boolean;
};

export function DetectionOverlay({
  viewer,
  Cesium,
  entities,
  enabled = true,
}: Props): ReactElement | null {
  const [targets, setTargets] = useState<ProjectedTarget[]>([]);
  const entitiesRef = useRef(entities);
  entitiesRef.current = entities;

  useEffect(() => {
    if (!viewer || !Cesium || !enabled) {
      setTargets([]);
      return;
    }

    const scene = viewer.scene;
    const camera = viewer.camera;

    const removeListener = scene.postRender.addEventListener(() => {
      const currentEntities = entitiesRef.current;
      if (currentEntities.length === 0) {
        setTargets([]);
        return;
      }

      const canvasWidth = scene.canvas.clientWidth;
      const canvasHeight = scene.canvas.clientHeight;
      const projected: ProjectedTarget[] = [];

      for (const entity of currentEntities) {
        const worldPos = Cesium.Cartesian3.fromDegrees(
          entity.position.longitude,
          entity.position.latitude,
          entity.position.altitudeM ?? 0,
        );

        // Check if entity is in front of camera plane
        const cameraToPos = Cesium.Cartesian3.subtract(
          worldPos,
          camera.position,
          new Cesium.Cartesian3(),
        );
        const dot = Cesium.Cartesian3.dot(cameraToPos, camera.direction);
        if (dot <= 0) continue; // Behind camera

        const windowCoord = Cesium.SceneTransforms.worldToWindowCoordinates(scene, worldPos);
        if (!windowCoord) continue;

        const x = windowCoord.x;
        const y = windowCoord.y;

        // Viewport bounds with slight margin
        if (x >= -40 && x <= canvasWidth + 40 && y >= -40 && y <= canvasHeight + 40) {
          const rangeM = Math.round(Cesium.Cartesian3.distance(camera.position, worldPos));
          const label = entity.context.label || ENTITY_TYPE_LABELS[entity.type] || entity.id;

          projected.push({
            id: entity.id,
            label,
            type: entity.type.replace("_", " ").toUpperCase(),
            x,
            y,
            rangeM,
            headingDeg: entity.headingDeg,
          });
        }
      }

      setTargets(projected);
    });

    return () => {
      removeListener();
    };
  }, [viewer, Cesium, enabled]);

  if (!enabled || targets.length === 0) return null;

  return (
    <div className="detection-overlay-canvas" aria-hidden="true">
      {targets.map((tgt) => (
        <div
          key={tgt.id}
          className="safari-target-pin"
          style={{
            position: "absolute",
            left: tgt.x,
            top: tgt.y,
            transform: "translate(-50%, -100%)",
            pointerEvents: "none",
            display: "flex",
            flexDirection: "column",
            alignItems: "center",
            gap: "2px",
          }}
        >
          <div
            style={{
              background: "rgba(24, 20, 16, 0.88)",
              backdropFilter: "blur(8px)",
              WebkitBackdropFilter: "blur(8px)",
              border: "1px solid rgba(192, 138, 45, 0.45)",
              borderRadius: "999px",
              padding: "2px 8px",
              color: "#f5e6c8",
              fontSize: "10.5px",
              fontWeight: 600,
              whiteSpace: "nowrap",
              boxShadow: "0 2px 8px rgba(0,0,0,0.3)",
            }}
          >
            {tgt.label}
          </div>
          <div
            style={{
              width: "7px",
              height: "7px",
              borderRadius: "50%",
              background: "#c08a2d",
              border: "2px solid #fff",
              boxShadow: "0 0 6px rgba(192, 138, 45, 0.8)",
            }}
          />
        </div>
      ))}
    </div>
  );
}
