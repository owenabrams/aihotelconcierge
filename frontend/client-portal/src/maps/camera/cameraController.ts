import type { MapCamera, MapCameraMode } from "../mapTypes";

export const DEFAULT_CAMERA: MapCamera = { longitude: 35.0, latitude: -2.0, height: 180_000, heading: 0, pitch: -45 };

export function applyCameraIntent(camera: MapCamera | null, mode: MapCameraMode, target?: { longitude: number; latitude: number } | null): MapCamera {
  const current = camera ?? DEFAULT_CAMERA;
  if (mode === "north") return { ...current, heading: 0 };
  if (mode === "top-down") return { ...current, pitch: -89 };
  if (mode === "tilt") return { ...current, pitch: -35 };
  if (mode === "global" || mode === "reset") return { ...DEFAULT_CAMERA, ...(target ?? {}) };
  return { ...current, ...(target ?? {}) };
}
