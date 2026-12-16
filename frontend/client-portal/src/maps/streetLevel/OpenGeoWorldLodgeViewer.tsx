/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * OpenGeoWorld Interactive 3D Lodge Walk & Drone Viewer.
 *
 * Built directly with installed `three` + `GLTFLoader` (zero new npm dependencies):
 * - Renders OpenGeoWorld `.glb` lodge/site exports via `scene.glbUrl` or local file drop.
 * - Falls back cleanly offline to procedural terrain relief, footpath corridors,
 *   lodge footprints, and animated lake/channel water grouped into four toggleable
 *   provenance layers: Measured Terrain, Mapped Trails, Estimated Buildings, and
 *   Generated Canopy & Water.
 * - Supports Drone <-> Walk perspective switching, keyboard WASD, and touch controls.
 */

import { useEffect, useMemo, useRef, useState } from "react";
import type { ChangeEvent, ReactElement } from "react";
import * as THREE from "three";
import { GLTFLoader } from "three/examples/jsm/loaders/GLTFLoader.js";
import {
  OPENGEOWORLD_LODGE_SCENES,
  OPENGEOWORLD_PROVENANCE_META,
  findNearestOpenGeoWorldScene,
  type OpenGeoWorldLodgeScene,
  type OpenGeoWorldProvenanceKey,
} from "./openGeoWorldRegistry";
import "./openGeoWorld.css";

export type LodgeCameraMode = "drone" | "walk";

type Props = {
  currentLat: number;
  currentLng: number;
  locationHint?: string | null;
  onJumpCockpitAtLocation?: (lat: number, lng: number, heading: number) => void;
};

type ProvenanceVisibility = Record<OpenGeoWorldProvenanceKey, boolean>;

const DEFAULT_VISIBILITY: ProvenanceVisibility = {
  measured_terrain: true,
  mapped_paths: true,
  estimated_buildings: true,
  generated_canopy_water: true,
};

function canAttemptWebGL(): boolean {
  if (typeof window === "undefined" || typeof document === "undefined") {
    return false;
  }
  try {
    const canvas = document.createElement("canvas");
    return Boolean(
      window.WebGLRenderingContext &&
        (canvas.getContext("webgl2") || canvas.getContext("webgl")),
    );
  } catch {
    return false;
  }
}

function terrainHeightAt(x: number, z: number, scene: OpenGeoWorldLodgeScene): number {
  if (scene.biome === "cloud_forest") {
    return (
      Math.sin(x * 0.08) * 2.2 +
      Math.cos(z * 0.07) * 2.0 +
      (x * x + z * z) * 0.0025
    );
  }
  if (scene.biome === "crater_lake" || scene.biome === "lakeside_hotel") {
    const slope = z < 6 ? (-z + 6) * 0.16 : -(z - 6) * 0.25;
    return slope + Math.sin(x * 0.09) * 0.7;
  }
  return Math.sin(x * 0.06) * 1.1 + Math.cos(z * 0.05) * 0.9 - Math.max(0, z - 8) * 0.22;
}

export function OpenGeoWorldLodgeViewer({
  currentLat,
  currentLng,
  locationHint,
  onJumpCockpitAtLocation,
}: Props): ReactElement {
  const matchedDefault = useMemo(
    () => findNearestOpenGeoWorldScene(currentLat, currentLng, locationHint),
    [currentLat, currentLng, locationHint],
  );
  const [selectedId, setSelectedId] = useState<string>(matchedDefault.id);
  const [cameraMode, setCameraMode] = useState<LodgeCameraMode>("drone");
  const [visibility, setVisibility] = useState<ProvenanceVisibility>(DEFAULT_VISIBILITY);
  const [activeProvKey, setActiveProvKey] = useState<OpenGeoWorldProvenanceKey>("measured_terrain");
  const [customGlbUrl, setCustomGlbUrl] = useState<string | null>(null);
  const [customGlbName, setCustomGlbName] = useState<string | null>(null);
  const [webglReady, setWebglReady] = useState<boolean>(() => canAttemptWebGL());
  const [statusLabel, setStatusLabel] = useState<string>("Procedural 3D terrain active");

  const activeScene = useMemo(
    () => OPENGEOWORLD_LODGE_SCENES.find((s) => s.id === selectedId) ?? matchedDefault,
    [selectedId, matchedDefault],
  );

  const containerRef = useRef<HTMLDivElement | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const groupsRef = useRef<Record<OpenGeoWorldProvenanceKey, THREE.Group> | null>(null);
  const modeRef = useRef<LodgeCameraMode>(cameraMode);
  const moveDeltaRef = useRef<{ forward: number; right: number; yawDelta: number }>({
    forward: 0,
    right: 0,
    yawDelta: 0,
  });

  useEffect(() => {
    setSelectedId(matchedDefault.id);
  }, [matchedDefault.id]);

  useEffect(() => {
    modeRef.current = cameraMode;
  }, [cameraMode]);

  useEffect(() => {
    const groups = groupsRef.current;
    if (!groups) return;
    groups.measured_terrain.visible = visibility.measured_terrain;
    groups.mapped_paths.visible = visibility.mapped_paths;
    groups.estimated_buildings.visible = visibility.estimated_buildings;
    groups.generated_canopy_water.visible = visibility.generated_canopy_water;
  }, [visibility]);

  useEffect(() => {
    const host = containerRef.current;
    if (!host || !canAttemptWebGL()) {
      setWebglReady(false);
      return;
    }

    let disposed = false;
    let rafId = 0;
    let renderer: THREE.WebGLRenderer | null = null;

    try {
      const width = Math.max(280, host.clientWidth || 356);
      const height = Math.max(180, host.clientHeight || 228);

      const threeScene = new THREE.Scene();
      threeScene.background = new THREE.Color(
        activeScene.biome === "cloud_forest" ? 0x16211c : 0x151c24,
      );
      threeScene.fog = new THREE.FogExp2(0x181b1f, 0.0085);

      const camera = new THREE.PerspectiveCamera(56, width / height, 0.2, 400);
      renderer = new THREE.WebGLRenderer({ antialias: true, powerPreference: "low-power" });
      renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
      renderer.setSize(width, height);
      host.innerHTML = "";
      host.appendChild(renderer.domElement);
      setWebglReady(true);

      // Lighting suited to bright equatorial sun & ambient sky
      threeScene.add(new THREE.HemisphereLight(0xfff4e0, 0x2c3329, 0.95));
      const sun = new THREE.DirectionalLight(0xffe7c2, 1.35);
      sun.position.set(28, 42, 20);
      threeScene.add(sun);

      const groups: Record<OpenGeoWorldProvenanceKey, THREE.Group> = {
        measured_terrain: new THREE.Group(),
        mapped_paths: new THREE.Group(),
        estimated_buildings: new THREE.Group(),
        generated_canopy_water: new THREE.Group(),
      };
      groups.measured_terrain.visible = visibility.measured_terrain;
      groups.mapped_paths.visible = visibility.mapped_paths;
      groups.estimated_buildings.visible = visibility.estimated_buildings;
      groups.generated_canopy_water.visible = visibility.generated_canopy_water;
      Object.values(groups).forEach((g) => threeScene.add(g));
      groupsRef.current = groups;

      // 1. Measured Terrain mesh
      const terrainGeo = new THREE.PlaneGeometry(92, 92, 36, 36);
      terrainGeo.rotateX(-Math.PI / 2);
      const posAttr = terrainGeo.attributes.position;
      for (let i = 0; i < posAttr.count; i += 1) {
        const vx = posAttr.getX(i);
        const vz = posAttr.getZ(i);
        posAttr.setY(i, terrainHeightAt(vx, vz, activeScene));
      }
      terrainGeo.computeVertexNormals();
      const terrainMat = new THREE.MeshStandardMaterial({
        color:
          activeScene.biome === "cloud_forest"
            ? 0x2d4a34
            : activeScene.biome === "lakeside_hotel"
              ? 0x455a3b
              : 0x5c5338,
        roughness: 0.9,
        flatShading: true,
      });
      groups.measured_terrain.add(new THREE.Mesh(terrainGeo, terrainMat));

      // 2. Mapped Paths & Boardwalk
      const pathMat = new THREE.MeshStandardMaterial({ color: 0xc2a177, roughness: 0.95 });
      const walkway = new THREE.Mesh(new THREE.BoxGeometry(2.2, 0.16, 26), pathMat);
      walkway.position.set(0, terrainHeightAt(0, 0, activeScene) + 0.18, -1);
      groups.mapped_paths.add(walkway);

      // 3. Estimated Structures (lodge cottages, veranda decks, piers)
      for (const st of activeScene.structures) {
        const yGround = terrainHeightAt(st.x, st.z, activeScene);
        const wallColor =
          st.kind === "main_lodge"
            ? 0xd4a373
            : st.kind === "deck" || st.kind === "jetties"
              ? 0x8b6745
              : 0xc6b092;
        const body = new THREE.Mesh(
          new THREE.BoxGeometry(st.width, st.height, st.depth),
          new THREE.MeshStandardMaterial({ color: wallColor, roughness: 0.78 }),
        );
        body.position.set(st.x, yGround + st.height / 2, st.z);
        if (st.rotationY) body.rotation.y = st.rotationY;
        groups.estimated_buildings.add(body);

        if (st.kind === "main_lodge" || st.kind === "cottage") {
          const roof = new THREE.Mesh(
            new THREE.ConeGeometry(Math.max(st.width, st.depth) * 0.74, st.height * 0.48, 4),
            new THREE.MeshStandardMaterial({ color: 0x4b382a, roughness: 0.9 }),
          );
          roof.position.set(st.x, yGround + st.height + st.height * 0.22, st.z);
          roof.rotation.y = Math.PI / 4 + (st.rotationY || 0);
          groups.estimated_buildings.add(roof);
        }
      }

      // 4. Generated Canopy & Animated Water
      let waterGeo: THREE.PlaneGeometry | null = null;
      let waterBaseY: Float32Array | null = null;
      if (typeof activeScene.waterLevelY === "number") {
        waterGeo = new THREE.PlaneGeometry(92, 46, 28, 16);
        waterGeo.rotateX(-Math.PI / 2);
        const wAttr = waterGeo.attributes.position;
        waterBaseY = new Float32Array(wAttr.count);
        for (let i = 0; i < wAttr.count; i += 1) {
          waterBaseY[i] = wAttr.getY(i);
        }
        const waterMesh = new THREE.Mesh(
          waterGeo,
          new THREE.MeshStandardMaterial({
            color: 0x1e6078,
            roughness: 0.22,
            metalness: 0.35,
            transparent: true,
            opacity: 0.88,
          }),
        );
        waterMesh.position.set(0, activeScene.waterLevelY, 22);
        groups.generated_canopy_water.add(waterMesh);
      }

      // Stylized canopy clusters
      const trunkMat = new THREE.MeshStandardMaterial({ color: 0x4b3626, roughness: 0.9 });
      const leafMat = new THREE.MeshStandardMaterial({
        color: activeScene.biome === "cloud_forest" ? 0x1f5c35 : 0x486e39,
        roughness: 0.85,
      });
      for (let i = 0; i < 16; i += 1) {
        const angle = (i / 16) * Math.PI * 2;
        const radius = 23 + (i % 3) * 5;
        const tx = Math.cos(angle) * radius;
        const tz = Math.sin(angle) * radius - 4;
        const ty = terrainHeightAt(tx, tz, activeScene);
        if (typeof activeScene.waterLevelY === "number" && ty < activeScene.waterLevelY + 0.5) {
          continue;
        }
        const tree = new THREE.Group();
        const trunk = new THREE.Mesh(new THREE.CylinderGeometry(0.28, 0.4, 2.8, 6), trunkMat);
        trunk.position.y = 1.4;
        const crown = new THREE.Mesh(new THREE.DodecahedronGeometry(2.1, 0), leafMat);
        crown.position.y = 3.6;
        crown.scale.y = 0.72;
        tree.add(trunk, crown);
        tree.position.set(tx, ty, tz);
        groups.generated_canopy_water.add(tree);
      }

      // Optional GLTF (.glb) load from remote URL or dropped local file
      const glbSource = customGlbUrl || activeScene.glbUrl;
      if (glbSource) {
        setStatusLabel(`Loading OpenGeoWorld model${customGlbName ? ` (${customGlbName})` : ""}...`);
        const loader = new GLTFLoader();
        loader.load(
          glbSource,
          (gltf) => {
            if (disposed) return;
            groups.estimated_buildings.clear();
            const modelRoot = gltf.scene;
            const box = new THREE.Box3().setFromObject(modelRoot);
            const size = new THREE.Vector3();
            box.getSize(size);
            const maxDim = Math.max(size.x, size.y, size.z, 1);
            const scale = 32 / maxDim;
            modelRoot.scale.setScalar(scale);
            modelRoot.position.set(0, terrainHeightAt(0, 0, activeScene), 0);
            groups.estimated_buildings.add(modelRoot);
            setStatusLabel(
              customGlbName
                ? `Loaded .glb asset: ${customGlbName}`
                : "Loaded OpenGeoWorld .glb asset",
            );
          },
          undefined,
          () => {
            if (!disposed) {
              setStatusLabel("GLB unavailable offline; using procedural 3D terrain");
            }
          },
        );
      } else {
        setStatusLabel(`Procedural 3D site (${activeScene.elevationM}m MSL)`);
      }

      // Camera orbit + walk state
      let yaw = 0.35;
      let droneRadius = 38;
      let walkX = 0;
      let walkZ = 14;
      let dragging = false;
      let lastPointerX = 0;

      const onPointerDown = (e: PointerEvent) => {
        dragging = true;
        lastPointerX = e.clientX;
      };
      const onPointerMove = (e: PointerEvent) => {
        if (!dragging) return;
        const dx = e.clientX - lastPointerX;
        lastPointerX = e.clientX;
        yaw -= dx * 0.008;
      };
      const onPointerUp = () => {
        dragging = false;
      };
      const domEl = renderer.domElement;
      domEl.addEventListener("pointerdown", onPointerDown);
      window.addEventListener("pointermove", onPointerMove);
      window.addEventListener("pointerup", onPointerUp);

      const keysDown = new Set<string>();
      const onKeyDown = (e: KeyboardEvent) => {
        keysDown.add(e.key.toLowerCase());
      };
      const onKeyUp = (e: KeyboardEvent) => {
        keysDown.delete(e.key.toLowerCase());
      };
      window.addEventListener("keydown", onKeyDown);
      window.addEventListener("keyup", onKeyUp);

      const startMs = performance.now();
      const tick = () => {
        if (disposed || !renderer) return;
        const t = (performance.now() - startMs) * 0.001;

        // Animate water waves
        if (waterGeo && waterBaseY) {
          const wPos = waterGeo.attributes.position;
          for (let i = 0; i < wPos.count; i += 1) {
            const x = wPos.getX(i);
            const z = wPos.getZ(i);
            wPos.setY(i, waterBaseY[i] + Math.sin(x * 0.3 + t * 1.9) * 0.14 + Math.cos(z * 0.35 + t * 1.4) * 0.11);
          }
          wPos.needsUpdate = true;
        }

        const forwardInput =
          (keysDown.has("w") || keysDown.has("arrowup") ? 1 : 0) -
          (keysDown.has("s") || keysDown.has("arrowdown") ? 1 : 0) +
          moveDeltaRef.current.forward;
        const turnInput =
          (keysDown.has("a") || keysDown.has("arrowleft") ? 1 : 0) -
          (keysDown.has("d") || keysDown.has("arrowright") ? 1 : 0) +
          moveDeltaRef.current.yawDelta;
        yaw += turnInput * 0.03;

        if (modeRef.current === "drone") {
          if (!dragging) yaw += 0.0022;
          droneRadius = Math.min(58, Math.max(16, droneRadius - forwardInput * 0.45));
          camera.position.set(
            Math.sin(yaw) * droneRadius,
            19,
            Math.cos(yaw) * droneRadius,
          );
          camera.lookAt(0, terrainHeightAt(0, 0, activeScene) + 1.5, -2);
        } else {
          walkX = Math.max(-28, Math.min(28, walkX - Math.sin(yaw) * forwardInput * 0.35));
          walkZ = Math.max(-26, Math.min(26, walkZ - Math.cos(yaw) * forwardInput * 0.35));
          const eyeY = terrainHeightAt(walkX, walkZ, activeScene) + 2.0;
          camera.position.set(walkX, eyeY, walkZ);
          camera.lookAt(
            walkX - Math.sin(yaw) * 8,
            eyeY - 0.15,
            walkZ - Math.cos(yaw) * 8,
          );
        }

        renderer.render(threeScene, camera);
        rafId = window.requestAnimationFrame(tick);
      };
      rafId = window.requestAnimationFrame(tick);

      return () => {
        disposed = true;
        window.cancelAnimationFrame(rafId);
        domEl.removeEventListener("pointerdown", onPointerDown);
        window.removeEventListener("pointermove", onPointerMove);
        window.removeEventListener("pointerup", onPointerUp);
        window.removeEventListener("keydown", onKeyDown);
        window.removeEventListener("keyup", onKeyUp);
        renderer?.dispose();
        groupsRef.current = null;
      };
    } catch {
      setWebglReady(false);
    }
    return undefined;
  }, [activeScene, customGlbUrl, customGlbName]);

  useEffect(() => {
    return () => {
      if (customGlbUrl && customGlbUrl.startsWith("blob:")) {
        URL.revokeObjectURL(customGlbUrl);
      }
    };
  }, [customGlbUrl]);

  function handleGlbFileChange(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    if (!file) return;
    if (customGlbUrl && customGlbUrl.startsWith("blob:")) {
      URL.revokeObjectURL(customGlbUrl);
    }
    const objUrl = URL.createObjectURL(file);
    setCustomGlbUrl(objUrl);
    setCustomGlbName(file.name);
  }

  function toggleLayer(key: OpenGeoWorldProvenanceKey) {
    setVisibility((prev) => ({ ...prev, [key]: !prev[key] }));
    setActiveProvKey(key);
  }

  function setTouchMove(forward: number, yawDelta: number) {
    moveDeltaRef.current = { forward, right: 0, yawDelta };
  }

  return (
    <div className="ogw-viewer-shell" aria-label="OpenGeoWorld 3D Lodge Viewer">
      <div className="ogw-toolbar">
        <select
          className="ogw-select"
          aria-label="Select 3D Lodge Site"
          value={activeScene.id}
          onChange={(e) => {
            setCustomGlbUrl(null);
            setCustomGlbName(null);
            setSelectedId(e.target.value);
          }}
        >
          {OPENGEOWORLD_LODGE_SCENES.map((s) => (
            <option key={s.id} value={s.id}>
              {s.lodgeName} ({s.elevationM}m)
            </option>
          ))}
        </select>

        <div className="ogw-mode-toggle" role="group" aria-label="Perspective mode">
          <button
            type="button"
            className={`ogw-mode-btn ${cameraMode === "drone" ? "is-active" : ""}`}
            onClick={() => setCameraMode("drone")}
          >
            Drone
          </button>
          <button
            type="button"
            className={`ogw-mode-btn ${cameraMode === "walk" ? "is-active" : ""}`}
            onClick={() => setCameraMode("walk")}
          >
            Walk
          </button>
        </div>
      </div>

      <div className="ogw-canvas-stage">
        <div ref={containerRef} className="ogw-canvas-host">
          {!webglReady && (
            <div className="ogw-fallback-card">
              <strong>{activeScene.lodgeName}</strong>
              <span>{activeScene.parkName} · {activeScene.elevationM}m MSL</span>
              <span>{activeScene.description}</span>
              <span>Mode: {cameraMode === "drone" ? "Aerial Drone Orbit" : "1.7m Lodge Walk"}</span>
            </div>
          )}
        </div>

        <div className="ogw-hud-badge">{statusLabel}</div>

        <button
          type="button"
          className="ogw-upload-pill"
          onClick={() => fileInputRef.current?.click()}
          title="Preview an exported OpenGeoWorld .glb file"
        >
          Load .glb
        </button>
        <input
          ref={fileInputRef}
          type="file"
          accept=".glb,.gltf"
          hidden
          onChange={handleGlbFileChange}
        />

        <div className="ogw-touch-pad" aria-label="3D movement controls">
          <span />
          <button
            type="button"
            className="ogw-pad-btn"
            aria-label="Move forward"
            onPointerDown={() => setTouchMove(1, 0)}
            onPointerUp={() => setTouchMove(0, 0)}
            onPointerLeave={() => setTouchMove(0, 0)}
          >
            W
          </button>
          <span />
          <button
            type="button"
            className="ogw-pad-btn"
            aria-label="Turn left"
            onPointerDown={() => setTouchMove(0, 1)}
            onPointerUp={() => setTouchMove(0, 0)}
            onPointerLeave={() => setTouchMove(0, 0)}
          >
            A
          </button>
          <button
            type="button"
            className="ogw-pad-btn"
            aria-label="Move back"
            onPointerDown={() => setTouchMove(-1, 0)}
            onPointerUp={() => setTouchMove(0, 0)}
            onPointerLeave={() => setTouchMove(0, 0)}
          >
            S
          </button>
          <button
            type="button"
            className="ogw-pad-btn"
            aria-label="Turn right"
            onPointerDown={() => setTouchMove(0, -1)}
            onPointerUp={() => setTouchMove(0, 0)}
            onPointerLeave={() => setTouchMove(0, 0)}
          >
            D
          </button>
        </div>
      </div>

      <div className="ogw-provenance-bar" aria-label="OpenGeoWorld provenance layers">
        {OPENGEOWORLD_PROVENANCE_META.map((layer) => (
          <label key={layer.key} className="ogw-prov-chip">
            <input
              type="checkbox"
              checked={visibility[layer.key]}
              onChange={() => toggleLayer(layer.key)}
            />
            <span>{layer.label}</span>
          </label>
        ))}
      </div>

      <div className="ogw-prov-note">
        <strong>Provenance ({OPENGEOWORLD_PROVENANCE_META.find((m) => m.key === activeProvKey)?.badge}):</strong>{" "}
        {activeScene.provenance[activeProvKey]}
        {onJumpCockpitAtLocation && (
          <>
            {" "}
            <button
              type="button"
              className="street-mode-tab"
              style={{ marginLeft: 6 }}
              onClick={() =>
                onJumpCockpitAtLocation(activeScene.latitude, activeScene.longitude, 0)
              }
            >
              Fly 3D Globe Here
            </button>
          </>
        )}
      </div>
    </div>
  );
}

export default OpenGeoWorldLodgeViewer;
