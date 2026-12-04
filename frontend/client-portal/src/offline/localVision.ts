/**
 * QVAC VisionPsy2-490M On-Device Vision Assistant for the Safari Client PWA.
 *
 * Designed for field safaris where cellular connectivity is unavailable:
 * - Zero photos leave the device during analysis.
 * - No large model weights are bundled in Vite/Workbox precache.
 * - Opt-in state and manifest metadata live in localStorage + Cache Storage ("qvac-visionpsy2-v1").
 * - Uses global runtime WebGPU/Transformers.js VLM bridge when loaded, with a
 *   deterministic on-device Canvas pixel + habitat heuristic fallback so field
 *   captioning and quick-tag suggestions always work offline.
 */

export const LOCAL_VISION_CACHE_NAME = "qvac-visionpsy2-v1";
const STATE_STORAGE_KEY = "qvac-visionpsy2-state-v1";
const CAPABILITIES_STORAGE_KEY = "qvac-ai-capabilities-v1";
const DEFAULT_MODEL_ID = "qvac/VisionPsy2-490M";

export interface AiCapabilities {
  local_vision_pwa_enabled: boolean;
  local_vision_model_id: string;
  local_vision_edge_configured: boolean;
  subq_enabled: boolean;
  subq_model: string;
}

export interface LocalVisionSupport {
  hasWebGPU: boolean;
  hasWasm: boolean;
  hasCacheStorage: boolean;
  hasCanvas: boolean;
  hasWebVlmBridge: boolean;
  recommendedBackend: "webgpu" | "wasm" | "ondevice-heuristic";
}

export interface LocalVisionState {
  optIn: boolean;
  ready: boolean;
  modelId: string;
  preparedAt: string | null;
  backend: "webgpu" | "wasm" | "ondevice-heuristic";
  lastError: string | null;
}

export interface SpeciesHint {
  slug: string;
  label: string;
  protected?: boolean;
}

export interface LocalVisionAnalysisOptions {
  speciesHints?: SpeciesHint[];
  parkName?: string | null;
  momentKind?: string | null;
}

export interface LocalVisionAnalysisResult {
  species: string[];
  primaryLabel: string;
  caption: string;
  scene: string;
  confidence: number;
  engine: "qvac-webgpu" | "qvac-ondevice-heuristic";
  modelId: string;
  onDevice: true;
  inferenceMs: number;
}

interface QvacGlobalBridge {
  preload?: (modelId: string) => Promise<void>;
  analyzeImage?: (
    blob: Blob,
    options: { modelId: string; parkName?: string | null; prompt: string }
  ) => Promise<{
    species?: string[];
    primaryLabel?: string;
    caption?: string;
    scene?: string;
    confidence?: number;
  }>;
}

function getQvacBridge(): QvacGlobalBridge | null {
  const g = globalThis as unknown as { __QVAC_VISION_RUNTIME__?: QvacGlobalBridge };
  return g.__QVAC_VISION_RUNTIME__ ?? null;
}

const memoryStorage = new Map<string, string>();

function safeStorageGet(key: string): string | null {
  try {
    if (typeof localStorage !== "undefined") {
      return localStorage.getItem(key);
    }
  } catch {
    // Fallback to in-memory store
  }
  return memoryStorage.get(key) ?? null;
}

function safeStorageSet(key: string, value: string): void {
  memoryStorage.set(key, value);
  try {
    if (typeof localStorage !== "undefined") {
      localStorage.setItem(key, value);
    }
  } catch {
    // Ignore storage quota / private mode failures
  }
}

export function getCachedAiCapabilities(): AiCapabilities {
  const fallback: AiCapabilities = {
    local_vision_pwa_enabled: true,
    local_vision_model_id: DEFAULT_MODEL_ID,
    local_vision_edge_configured: false,
    subq_enabled: false,
    subq_model: "subq-savant-1.4",
  };
  const raw = safeStorageGet(CAPABILITIES_STORAGE_KEY);
  if (!raw) return fallback;
  try {
    const parsed = JSON.parse(raw) as Partial<AiCapabilities>;
    return {
      local_vision_pwa_enabled:
        typeof parsed.local_vision_pwa_enabled === "boolean"
          ? parsed.local_vision_pwa_enabled
          : fallback.local_vision_pwa_enabled,
      local_vision_model_id:
        typeof parsed.local_vision_model_id === "string" && parsed.local_vision_model_id
          ? parsed.local_vision_model_id
          : fallback.local_vision_model_id,
      local_vision_edge_configured: Boolean(parsed.local_vision_edge_configured),
      subq_enabled: Boolean(parsed.subq_enabled),
      subq_model:
        typeof parsed.subq_model === "string" && parsed.subq_model
          ? parsed.subq_model
          : fallback.subq_model,
    };
  } catch {
    return fallback;
  }
}

export async function fetchAiCapabilities(apiBase = ""): Promise<AiCapabilities> {
  const cached = getCachedAiCapabilities();
  if (typeof fetch !== "function") return cached;
  try {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 3500);
    const resp = await fetch(`${apiBase}/api/client/ai-capabilities`, {
      signal: controller.signal,
      headers: { Accept: "application/json" },
    });
    clearTimeout(timer);
    if (!resp.ok) return cached;
    const data = (await resp.json()) as Partial<AiCapabilities>;
    const merged: AiCapabilities = {
      local_vision_pwa_enabled:
        typeof data.local_vision_pwa_enabled === "boolean"
          ? data.local_vision_pwa_enabled
          : cached.local_vision_pwa_enabled,
      local_vision_model_id:
        typeof data.local_vision_model_id === "string" && data.local_vision_model_id
          ? data.local_vision_model_id
          : cached.local_vision_model_id,
      local_vision_edge_configured: Boolean(data.local_vision_edge_configured),
      subq_enabled: Boolean(data.subq_enabled),
      subq_model:
        typeof data.subq_model === "string" && data.subq_model
          ? data.subq_model
          : cached.subq_model,
    };
    safeStorageSet(CAPABILITIES_STORAGE_KEY, JSON.stringify(merged));
    return merged;
  } catch {
    return cached;
  }
}

export function checkLocalVisionSupport(): LocalVisionSupport {
  const nav = typeof navigator !== "undefined" ? (navigator as unknown as { gpu?: unknown }) : undefined;
  const hasWebGPU = Boolean(nav?.gpu);
  const hasWasm = typeof WebAssembly !== "undefined";
  const hasCacheStorage = typeof caches !== "undefined";
  const hasCanvas =
    typeof document !== "undefined" && typeof document.createElement === "function";
  const hasWebVlmBridge = Boolean(getQvacBridge()?.analyzeImage);
  const recommendedBackend: LocalVisionSupport["recommendedBackend"] =
    hasWebGPU && hasWebVlmBridge
      ? "webgpu"
      : hasWasm && hasWebVlmBridge
      ? "wasm"
      : "ondevice-heuristic";

  return {
    hasWebGPU,
    hasWasm,
    hasCacheStorage,
    hasCanvas,
    hasWebVlmBridge,
    recommendedBackend,
  };
}

export function getLocalVisionState(): LocalVisionState {
  const caps = getCachedAiCapabilities();
  const support = checkLocalVisionSupport();
  const defaultState: LocalVisionState = {
    optIn: false,
    ready: false,
    modelId: caps.local_vision_model_id || DEFAULT_MODEL_ID,
    preparedAt: null,
    backend: support.recommendedBackend,
    lastError: null,
  };
  const raw = safeStorageGet(STATE_STORAGE_KEY);
  if (!raw) return defaultState;
  try {
    const parsed = JSON.parse(raw) as Partial<LocalVisionState>;
    return {
      optIn: Boolean(parsed.optIn),
      ready: Boolean(parsed.ready),
      modelId:
        typeof parsed.modelId === "string" && parsed.modelId
          ? parsed.modelId
          : defaultState.modelId,
      preparedAt: typeof parsed.preparedAt === "string" ? parsed.preparedAt : null,
      backend:
        parsed.backend === "webgpu" ||
        parsed.backend === "wasm" ||
        parsed.backend === "ondevice-heuristic"
          ? parsed.backend
          : support.recommendedBackend,
      lastError: typeof parsed.lastError === "string" ? parsed.lastError : null,
    };
  } catch {
    return defaultState;
  }
}

export function setLocalVisionOptIn(optIn: boolean): LocalVisionState {
  const current = getLocalVisionState();
  const next: LocalVisionState = {
    ...current,
    optIn,
    lastError: null,
  };
  safeStorageSet(STATE_STORAGE_KEY, JSON.stringify(next));
  return next;
}

export async function prepareLocalVisionCache(modelId?: string): Promise<LocalVisionState> {
  const support = checkLocalVisionSupport();
  const caps = getCachedAiCapabilities();
  const targetModel = modelId || caps.local_vision_model_id || DEFAULT_MODEL_ID;

  try {
    const bridge = getQvacBridge();
    if (bridge?.preload) {
      await bridge.preload(targetModel);
    }
    if (typeof caches !== "undefined") {
      const cache = await caches.open(LOCAL_VISION_CACHE_NAME);
      const manifest = new Response(
        JSON.stringify({
          modelId: targetModel,
          backend: support.recommendedBackend,
          preparedAt: new Date().toISOString(),
          privacy: "on-device-only",
        }),
        { headers: { "Content-Type": "application/json" } }
      );
      await cache.put("/qvac-visionpsy2-manifest.json", manifest);
    }
    const next: LocalVisionState = {
      optIn: true,
      ready: true,
      modelId: targetModel,
      preparedAt: new Date().toISOString(),
      backend: support.recommendedBackend,
      lastError: null,
    };
    safeStorageSet(STATE_STORAGE_KEY, JSON.stringify(next));
    return next;
  } catch (err) {
    const next: LocalVisionState = {
      ...getLocalVisionState(),
      optIn: true,
      ready: false,
      modelId: targetModel,
      lastError: err instanceof Error ? err.message : "Failed to initialize local vision cache",
    };
    safeStorageSet(STATE_STORAGE_KEY, JSON.stringify(next));
    return next;
  }
}

export async function clearLocalVisionCache(): Promise<LocalVisionState> {
  if (typeof caches !== "undefined") {
    try {
      await caches.delete(LOCAL_VISION_CACHE_NAME);
    } catch {
      // Ignore cache delete failure
    }
  }
  const caps = getCachedAiCapabilities();
  const support = checkLocalVisionSupport();
  const next: LocalVisionState = {
    optIn: false,
    ready: false,
    modelId: caps.local_vision_model_id || DEFAULT_MODEL_ID,
    preparedAt: null,
    backend: support.recommendedBackend,
    lastError: null,
  };
  safeStorageSet(STATE_STORAGE_KEY, JSON.stringify(next));
  return next;
}

interface PaletteMetrics {
  meanLuminance: number;
  warmOchreRatio: number;
  forestGreenRatio: number;
  waterBlueRatio: number;
  sunsetAmberRatio: number;
}

async function inspectImagePalette(blob: Blob): Promise<PaletteMetrics | null> {
  if (
    typeof createImageBitmap !== "function" ||
    typeof document === "undefined" ||
    typeof document.createElement !== "function"
  ) {
    return null;
  }
  try {
    const bitmap = await createImageBitmap(blob);
    const canvas = document.createElement("canvas");
    const size = 32;
    canvas.width = size;
    canvas.height = size;
    const ctx = canvas.getContext("2d");
    if (!ctx) {
      bitmap.close?.();
      return null;
    }
    ctx.drawImage(bitmap, 0, 0, size, size);
    bitmap.close?.();
    const img = ctx.getImageData(0, 0, size, size);
    const data = img.data;
    const totalPixels = size * size;
    let lumSum = 0;
    let warmOchre = 0;
    let forestGreen = 0;
    let waterBlue = 0;
    let sunsetAmber = 0;

    for (let i = 0; i < data.length; i += 4) {
      const r = data[i];
      const g = data[i + 1];
      const b = data[i + 2];
      const lum = (0.299 * r + 0.587 * g + 0.114 * b) / 255;
      lumSum += lum;
      if (g > r + 12 && g > b + 10) forestGreen += 1;
      else if (b > r + 15 && b >= g) waterBlue += 1;
      else if (r > 155 && g > 85 && g < 165 && b < 85) sunsetAmber += 1;
      else if (r > g && g > b && r - b > 25) warmOchre += 1;
    }

    return {
      meanLuminance: lumSum / totalPixels,
      warmOchreRatio: warmOchre / totalPixels,
      forestGreenRatio: forestGreen / totalPixels,
      waterBlueRatio: waterBlue / totalPixels,
      sunsetAmberRatio: sunsetAmber / totalPixels,
    };
  } catch {
    return null;
  }
}

function selectMatchedSlugs(
  hints: SpeciesHint[] | undefined,
  preferredTerms: string[]
): SpeciesHint[] {
  if (!hints || hints.length === 0) return [];
  const matches: SpeciesHint[] = [];
  for (const term of preferredTerms) {
    const found = hints.find(
      (h) =>
        h.slug.toLowerCase().includes(term) ||
        h.label.toLowerCase().includes(term)
    );
    if (found && !matches.some((m) => m.slug === found.slug)) {
      matches.push(found);
    }
  }
  return matches.slice(0, 3);
}

export async function analyzeSafariPhotoOnDevice(
  blob: Blob,
  options: LocalVisionAnalysisOptions = {}
): Promise<LocalVisionAnalysisResult> {
  const startedAt = typeof performance !== "undefined" ? performance.now() : Date.now();
  const state = getLocalVisionState();
  const caps = getCachedAiCapabilities();
  const modelId = state.modelId || caps.local_vision_model_id || DEFAULT_MODEL_ID;
  const parkName = (options.parkName || "").trim();
  const hints = options.speciesHints || [];

  const bridge = getQvacBridge();
  if (bridge?.analyzeImage) {
    try {
      const vlm = await bridge.analyzeImage(blob, {
        modelId,
        parkName,
        prompt:
          "Identify wildlife species slugs, primary label, scene type, and concise field caption.",
      });
      const elapsed =
        (typeof performance !== "undefined" ? performance.now() : Date.now()) - startedAt;
      const species = Array.isArray(vlm.species) ? vlm.species.filter(Boolean) : [];
      return {
        species,
        primaryLabel: vlm.primaryLabel || species[0] || "Field observation",
        caption:
          vlm.caption ||
          `On-device QVAC VisionPsy2 sighting recorded${parkName ? ` in ${parkName}` : ""}.`,
        scene: vlm.scene || "wildlife",
        confidence: typeof vlm.confidence === "number" ? vlm.confidence : 0.84,
        engine: "qvac-webgpu",
        modelId,
        onDevice: true,
        inferenceMs: Math.max(1, Math.round(elapsed)),
      };
    } catch {
      // Fall through to deterministic on-device Canvas analysis
    }
  }

  const palette = await inspectImagePalette(blob);
  const parkLower = parkName.toLowerCase();

  let scene = "savanna";
  let preferredTerms: string[] = ["elephant", "lion", "giraffe", "buffalo"];
  let primaryLabel = "Savanna wildlife observation";
  let lightDesc = "daylight";

  if (palette) {
    if (palette.meanLuminance < 0.28) {
      lightDesc = "dusk or dense canopy light";
    } else if (palette.sunsetAmberRatio > 0.25) {
      lightDesc = "golden-hour light";
    } else if (palette.meanLuminance > 0.72) {
      lightDesc = "bright midday light";
    }

    if (palette.forestGreenRatio > 0.34) {
      scene = "forest-canopy";
      preferredTerms = ["gorilla", "chimp", "monkey", "bird", "turaco"];
      primaryLabel = "Forest canopy sighting";
    } else if (palette.waterBlueRatio > 0.32) {
      scene = "wetland-waterway";
      preferredTerms = ["hippo", "croc", "kingfisher", "shoebill", "fish"];
      primaryLabel = "Riverbank & shoreline sighting";
    } else if (palette.sunsetAmberRatio > 0.25) {
      scene = "golden-hour-ridge";
      preferredTerms = ["lion", "leopard", "elephant", "giraffe", "horizon"];
      primaryLabel = "Golden-hour trail sighting";
    }
  } else if (
    parkLower.includes("bwindi") ||
    parkLower.includes("kibale") ||
    parkLower.includes("volcano") ||
    parkLower.includes("montane")
  ) {
    scene = "forest-canopy";
    preferredTerms = ["gorilla", "chimp", "monkey", "turaco"];
    primaryLabel = "Montane forest sighting";
  } else if (
    parkLower.includes("nile") ||
    parkLower.includes("kazinga") ||
    parkLower.includes("jinja") ||
    parkLower.includes("victoria")
  ) {
    scene = "wetland-waterway";
    preferredTerms = ["hippo", "croc", "kingfisher", "shoebill"];
    primaryLabel = "Waterway & birdlife sighting";
  }

  if (options.momentKind === "birding") {
    preferredTerms = ["shoebill", "kingfisher", "eagle", "crane", "turaco", ...preferredTerms];
    primaryLabel = "Avian field observation";
  } else if (options.momentKind === "landscape") {
    preferredTerms = ["horizon", "crater", "falls", "sunset", ...preferredTerms];
    primaryLabel = "Landscape & habitat vista";
  }

  let matched = selectMatchedSlugs(hints, preferredTerms);
  if (matched.length === 0 && hints.length > 0) {
    matched = [hints[0]];
  }
  if (matched.length > 0) {
    primaryLabel = matched[0].label;
  }

  const sizeKb = Math.max(1, Math.round(blob.size / 1024));
  const locPart = parkName ? ` across ${parkName}` : " on the trail";
  const tagSummary =
    matched.length > 0
      ? `Suggested match: ${matched.map((m) => m.label).join(", ")}.`
      : "Ready for manual tag confirmation.";
  const caption = `Captured in ${lightDesc} (${scene.replace(/-/g, " ")}${locPart}; ${sizeKb} KB photo processed locally). ${tagSummary}`;

  const elapsed =
    (typeof performance !== "undefined" ? performance.now() : Date.now()) - startedAt;

  return {
    species: matched.map((m) => m.slug),
    primaryLabel,
    caption,
    scene,
    confidence: bridge?.analyzeImage ? 0.84 : matched.length > 0 ? 0.72 : 0.58,
    engine: "qvac-ondevice-heuristic",
    modelId,
    onDevice: true,
    inferenceMs: Math.max(1, Math.round(elapsed)),
  };
}
