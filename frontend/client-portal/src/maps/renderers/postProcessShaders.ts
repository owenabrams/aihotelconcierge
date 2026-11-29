/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * GLSL Post-Processing Shaders for Cesium 3D Globe.
 *
 * "Reskin Reality": WebGL fragment shader stages for tactical sensor looks:
 *  - NVG (Night Vision Goggles): Green phosphor, grain noise, vignette.
 *  - FLIR (Thermal Infrared): Ironbow color ramp mapping radiance.
 *  - CRT: Tactical surveillance monitor scanlines and chromatic aberration.
 *  - Noir: High-contrast monochrome with film grain.
 *  - Snow: Cold temperature albedo shift.
 */

import type { MapPresetId } from "../mapTypes";

type CesiumType = typeof import("cesium");

const NVG_FRAGMENT_SHADER = `
  uniform sampler2D colorTexture;
  in vec2 v_textureCoordinates;
  out vec4 fragColor;
  void main() {
    vec4 color = texture(colorTexture, v_textureCoordinates);
    // Standard luminance weights (Rec. 709)
    float lum = dot(color.rgb, vec3(0.2126, 0.7152, 0.0722));
    
    // Procedural pseudo-random grain
    float noise = fract(sin(dot(v_textureCoordinates, vec2(12.9898, 78.233))) * 43758.5453);
    
    // Green phosphor curve
    vec3 nvg = vec3(lum * 0.12, lum * 1.30 + (noise * 0.07), lum * 0.12);
    
    // Circular vignette mask
    float dist = distance(v_textureCoordinates, vec2(0.5, 0.5));
    float vignette = smoothstep(0.70, 0.35, dist);
    
    fragColor = vec4(nvg * vignette, 1.0);
  }
`;

const FLIR_FRAGMENT_SHADER = `
  uniform sampler2D colorTexture;
  in vec2 v_textureCoordinates;
  out vec4 fragColor;

  // Thermal Ironbow color ramp
  vec3 ironbow(float t) {
    t = clamp(t, 0.0, 1.0);
    if (t < 0.2) {
      return mix(vec3(0.0, 0.0, 0.2), vec3(0.2, 0.0, 0.6), t / 0.2);
    } else if (t < 0.4) {
      return mix(vec3(0.2, 0.0, 0.6), vec3(0.8, 0.15, 0.25), (t - 0.2) / 0.2);
    } else if (t < 0.7) {
      return mix(vec3(0.8, 0.15, 0.25), vec3(1.0, 0.65, 0.0), (t - 0.4) / 0.3);
    } else if (t < 0.9) {
      return mix(vec3(1.0, 0.65, 0.0), vec3(1.0, 1.0, 0.3), (t - 0.7) / 0.2);
    } else {
      return mix(vec3(1.0, 1.0, 0.3), vec3(1.0, 1.0, 1.0), (t - 0.9) / 0.1);
    }
  }

  void main() {
    vec4 color = texture(colorTexture, v_textureCoordinates);
    float lum = dot(color.rgb, vec3(0.299, 0.587, 0.114));
    fragColor = vec4(ironbow(lum), 1.0);
  }
`;

const CRT_FRAGMENT_SHADER = `
  uniform sampler2D colorTexture;
  in vec2 v_textureCoordinates;
  out vec4 fragColor;
  void main() {
    vec2 uv = v_textureCoordinates;
    
    // Horizontal scanlines
    float scanline = sin(uv.y * 900.0) * 0.10;
    
    // Chromatic aberration
    float r = texture(colorTexture, uv + vec2(0.0012, 0.0)).r;
    float g = texture(colorTexture, uv).g;
    float b = texture(colorTexture, uv - vec2(0.0012, 0.0)).b;
    vec3 col = vec3(r, g, b) - scanline;
    
    // Military CRT tactical green-cyan phosphor cast
    col = mix(col, vec3(col.r * 0.75, col.g * 1.15, col.b * 0.85), 0.20);
    fragColor = vec4(col, 1.0);
  }
`;

const NOIR_FRAGMENT_SHADER = `
  uniform sampler2D colorTexture;
  in vec2 v_textureCoordinates;
  out vec4 fragColor;
  void main() {
    vec4 color = texture(colorTexture, v_textureCoordinates);
    float lum = dot(color.rgb, vec3(0.299, 0.587, 0.114));
    
    // S-curve contrast
    lum = smoothstep(0.12, 0.88, lum);
    float noise = fract(sin(dot(v_textureCoordinates, vec2(12.9898, 78.233))) * 43758.5453);
    fragColor = vec4(vec3(lum + (noise * 0.04)), 1.0);
  }
`;

const SNOW_FRAGMENT_SHADER = `
  uniform sampler2D colorTexture;
  in vec2 v_textureCoordinates;
  out vec4 fragColor;
  void main() {
    vec4 color = texture(colorTexture, v_textureCoordinates);
    float lum = dot(color.rgb, vec3(0.299, 0.587, 0.114));
    vec3 coldTint = mix(color.rgb, vec3(0.92, 0.95, 1.0) * (lum * 1.15), 0.55);
    fragColor = vec4(coldTint, 1.0);
  }
`;

// Track active stage per scene to prevent duplicates or resource leaks
const activeStages = new WeakMap<import("cesium").Scene, import("cesium").PostProcessStage>();

/**
 * Remove any active custom sensor post-process stage from the scene.
 */
export function clearActiveSensorStage(scene: import("cesium").Scene): void {
  const current = activeStages.get(scene);
  if (current) {
    scene.postProcessStages.remove(current);
    activeStages.delete(scene);
  }
}

/**
 * Apply a visual preset to the Cesium scene.
 * If the preset is a standard look ("calm", "natural", "contrast"), removes shaders.
 * If it is a sensor look ("nvg", "flir", "crt", "noir", "snow"), compiles and attaches the WebGL stage.
 */
export function applyVisualPreset(
  scene: import("cesium").Scene,
  Cesium: CesiumType,
  presetId: MapPresetId,
): void {
  clearActiveSensorStage(scene);

  let fragmentShader: string | null = null;
  switch (presetId) {
    case "nvg":
      fragmentShader = NVG_FRAGMENT_SHADER;
      break;
    case "flir":
      fragmentShader = FLIR_FRAGMENT_SHADER;
      break;
    case "crt":
      fragmentShader = CRT_FRAGMENT_SHADER;
      break;
    case "noir":
      fragmentShader = NOIR_FRAGMENT_SHADER;
      break;
    case "snow":
      fragmentShader = SNOW_FRAGMENT_SHADER;
      break;
    default:
      // Standard presets handled by CSS / lighting
      return;
  }

  try {
    const stage = new Cesium.PostProcessStage({
      name: `sensor-preset-${presetId}`,
      fragmentShader,
    });
    scene.postProcessStages.add(stage);
    activeStages.set(scene, stage);
  } catch (error) {
    console.warn(`Could not activate visual preset ${presetId}:`, error);
  }
}
