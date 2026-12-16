/**
 * Unified EdgeAIProvider for the Safari Client PWA.
 *
 * Implements clean capability negotiation across QVAC SDK / native Fabric bridges,
 * local lodge LAN `@qvac/cli` OpenAI-compatible inference servers, optional cloud
 * endpoints, and deterministic Tier-0 offline synthesis + `localVision.ts`.
 *
 * Never duplicates `localVision.ts`: vision requests delegate to the QVAC native
 * Fabric bridge when mounted, then seamlessly fall through to
 * `analyzeSafariPhotoOnDevice` (which already orchestrates WebGPU/QVAC + heuristic
 * Canvas analysis strictly on-device).
 */

import {
  analyzeSafariPhotoOnDevice,
  checkLocalVisionSupport,
  getCachedAiCapabilities,
  type LocalVisionAnalysisOptions,
  type LocalVisionAnalysisResult,
} from "./localVision";

export type EdgeAiTier =
  | "qvac-native"
  | "qvac-lan"
  | "cloud"
  | "deterministic-offline";

export interface EdgeAiCapabilities {
  online: boolean;
  hasQvacNative: boolean;
  qvacLanEndpoint: string | null;
  hasWebGPU: boolean;
  hasWasm: boolean;
  activeTier: EdgeAiTier;
  modelId: string;
}

export interface EdgeAiChatRequest {
  prompt: string;
  context?: string;
  language?: string;
  offlineFactSummary?: string;
  signal?: AbortSignal;
}

export interface EdgeAiChatResponse {
  text: string;
  tier: EdgeAiTier;
  modelId: string;
  latencyMs: number;
  onDevice: boolean;
  grounded: boolean;
}

export interface EdgeAiVisionRequest {
  blob: Blob;
  options?: LocalVisionAnalysisOptions;
}

export interface EdgeAiVisionResponse extends LocalVisionAnalysisResult {
  tier: EdgeAiTier;
}

export interface EdgeAiTranscribeResult {
  text: string;
  language: string;
  tier: EdgeAiTier;
  supported: boolean;
}

export interface EdgeAiSpeakResult {
  spoken: boolean;
  tier: EdgeAiTier;
}

export interface EdgeAIProvider {
  getCapabilities(): EdgeAiCapabilities;
  getActiveTier(): EdgeAiTier;
  configureLanEndpoint(url: string | null): EdgeAiCapabilities;
  chat(req: EdgeAiChatRequest): Promise<EdgeAiChatResponse>;
  visionOcr(req: EdgeAiVisionRequest): Promise<EdgeAiVisionResponse>;
  transcribe(
    audioBlob: Blob,
    lang?: string,
  ): Promise<EdgeAiTranscribeResult>;
  speak(text: string, lang?: string): Promise<EdgeAiSpeakResult>;
}

export interface QvacFabricBridge {
  modelId?: string;
  chat?: (req: {
    prompt: string;
    context?: string;
    language?: string;
    offlineFactSummary?: string;
  }) => Promise<{ text: string; modelId?: string }>;
  analyzeImage?: (
    blob: Blob,
    options?: LocalVisionAnalysisOptions,
  ) => Promise<Partial<LocalVisionAnalysisResult>>;
  transcribe?: (
    audioBlob: Blob,
    options?: { language?: string },
  ) => Promise<{ text: string; language?: string }>;
  speak?: (
    text: string,
    options?: { language?: string },
  ) => Promise<{ spoken: boolean }>;
}

const LAN_ENDPOINT_KEY = "qvac-lan-endpoint-v1";
const LAN_TIMEOUT_MS = 8000;
const memoryStore = new Map<string, string>();

function readStore(key: string): string | null {
  try {
    if (typeof localStorage !== "undefined") {
      return localStorage.getItem(key);
    }
  } catch {
    // Private mode / restricted storage fallback
  }
  return memoryStore.get(key) ?? null;
}

function writeStore(key: string, value: string | null): void {
  if (value === null) {
    memoryStore.delete(key);
  } else {
    memoryStore.set(key, value);
  }
  try {
    if (typeof localStorage !== "undefined") {
      if (value === null) {
        localStorage.removeItem(key);
      } else {
        localStorage.setItem(key, value);
      }
    }
  } catch {
    // Ignore storage quota errors
  }
}

function normalizeLanUrl(url: string | null | undefined): string | null {
  const trimmed = (url || "").trim().replace(/\/+$/, "");
  if (!trimmed) return null;
  if (!/^https?:\/\//i.test(trimmed)) return null;
  return trimmed;
}

function getQvacFabric(): QvacFabricBridge | null {
  const g = globalThis as unknown as { __QVAC_FABRIC__?: QvacFabricBridge };
  return g.__QVAC_FABRIC__ ?? null;
}

function isNavigatorOnline(): boolean {
  if (typeof navigator !== "undefined" && typeof navigator.onLine === "boolean") {
    return navigator.onLine;
  }
  return false;
}

function synthesizeOfflineSafariReply(req: EdgeAiChatRequest): string {
  const prompt = (req.prompt || "").trim();
  const q = prompt.toLowerCase();
  const facts = (req.offlineFactSummary || req.context || "").trim();

  if (facts && (q.includes("schedule") || q.includes("itinerary") || q.includes("checklist") || q.includes("permit") || q.includes("lodge"))) {
    const snippet = facts.replace(/\s+/g, " ").slice(0, 260);
    return `Offline Safari Concierge summary from your cached dossier: ${snippet}`;
  }

  if (q.includes("checklist") || q.includes("pack") || q.includes("visa") || q.includes("yellow fever")) {
    return "Offline guidance: Keep your passport, Uganda e-visa confirmation, Yellow Fever certificate, waterproof trekking boots, and insect repellent accessible before bush flights. Changes made offline sync automatically when signal returns.";
  }

  if (q.includes("gorilla") || q.includes("bwindi") || q.includes("trek")) {
    return "Offline field note: Bwindi briefing starts early morning at the park gate; pack 2 liters of water, gaiters, and keep camera flash disabled around mountain gorillas.";
  }

  if (facts) {
    return `Offline Concierge is active with your cached trip dossier: ${facts.replace(/\s+/g, " ").slice(0, 220)}`;
  }

  return "Offline Concierge is active on this device. Your sightings, checklist updates, and GPS waypoints are saved locally and will sync automatically once connectivity returns.";
}

export class SafariEdgeAIProvider implements EdgeAIProvider {
  private readonly cloudEndpoint?: string | null;

  constructor(options?: { cloudEndpoint?: string | null }) {
    this.cloudEndpoint = normalizeLanUrl(options?.cloudEndpoint);
  }

  getCapabilities(): EdgeAiCapabilities {
    const bridge = getQvacFabric();
    const support = checkLocalVisionSupport();
    const cachedCaps = getCachedAiCapabilities();
    const lanEndpoint = normalizeLanUrl(readStore(LAN_ENDPOINT_KEY));
    const online = isNavigatorOnline();

    let activeTier: EdgeAiTier = "deterministic-offline";
    if (bridge?.chat || bridge?.analyzeImage) {
      activeTier = "qvac-native";
    } else if (lanEndpoint) {
      activeTier = "qvac-lan";
    } else if (online && this.cloudEndpoint) {
      activeTier = "cloud";
    }

    return {
      online,
      hasQvacNative: Boolean(bridge?.chat || bridge?.analyzeImage),
      qvacLanEndpoint: lanEndpoint,
      hasWebGPU: support.hasWebGPU,
      hasWasm: support.hasWasm,
      activeTier,
      modelId: bridge?.modelId || cachedCaps.local_vision_model_id || "qvac/VisionPsy2-490M",
    };
  }

  getActiveTier(): EdgeAiTier {
    return this.getCapabilities().activeTier;
  }

  configureLanEndpoint(url: string | null): EdgeAiCapabilities {
    const normalized = normalizeLanUrl(url);
    writeStore(LAN_ENDPOINT_KEY, normalized);
    return this.getCapabilities();
  }

  async chat(req: EdgeAiChatRequest): Promise<EdgeAiChatResponse> {
    const started = typeof performance !== "undefined" ? performance.now() : Date.now();
    const caps = this.getCapabilities();
    const bridge = getQvacFabric();

    // Tier 1A: Native QVAC Fabric bridge (on-device)
    if (bridge?.chat) {
      try {
        const res = await bridge.chat({
          prompt: req.prompt,
          context: req.context,
          language: req.language,
          offlineFactSummary: req.offlineFactSummary,
        });
        const elapsed = (typeof performance !== "undefined" ? performance.now() : Date.now()) - started;
        return {
          text: res.text,
          tier: "qvac-native",
          modelId: res.modelId || caps.modelId,
          latencyMs: Math.max(1, Math.round(elapsed)),
          onDevice: true,
          grounded: Boolean(req.offlineFactSummary),
        };
      } catch {
        // Fall through cleanly to next tier
      }
    }

    // Tier 1B: Local lodge LAN @qvac/cli OpenAI-compatible HTTP server
    const endpoint = caps.qvacLanEndpoint || (caps.online ? this.cloudEndpoint : null);
    const tierForHttp: EdgeAiTier = caps.qvacLanEndpoint ? "qvac-lan" : "cloud";
    if (endpoint && typeof fetch === "function") {
      const controller = new AbortController();
      const timeoutId = setTimeout(() => controller.abort(), LAN_TIMEOUT_MS);
      const signal = req.signal || controller.signal;
      try {
        const sysLines = [
          "You are a concise safari field concierge.",
          req.language ? `Preferred language: ${req.language}.` : "",
          req.offlineFactSummary ? `Verified Dossier Facts:\n${req.offlineFactSummary}` : "",
          req.context ? `Context:\n${req.context.slice(0, 500)}` : "",
        ]
          .filter(Boolean)
          .join("\n");

        const resp = await fetch(`${endpoint}/v1/chat/completions`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          signal,
          body: JSON.stringify({
            model: caps.modelId,
            messages: [
              { role: "system", content: sysLines },
              { role: "user", content: req.prompt },
            ],
            temperature: 0.2,
            max_tokens: 280,
          }),
        });
        if (resp.ok) {
          const data = (await resp.json()) as {
            model?: string;
            choices?: Array<{ message?: { content?: string } }>;
          };
          const content = data?.choices?.[0]?.message?.content?.trim();
          if (content) {
            const elapsed = (typeof performance !== "undefined" ? performance.now() : Date.now()) - started;
            return {
              text: content,
              tier: tierForHttp,
              modelId: data.model || caps.modelId,
              latencyMs: Math.max(1, Math.round(elapsed)),
              onDevice: tierForHttp === "qvac-lan",
              grounded: Boolean(req.offlineFactSummary),
            };
          }
        }
      } catch {
        // Graceful fallback to Tier 0 deterministic offline synthesis
      } finally {
        clearTimeout(timeoutId);
      }
    }

    // Tier 0: Deterministic offline synthesis
    const elapsed = (typeof performance !== "undefined" ? performance.now() : Date.now()) - started;
    return {
      text: synthesizeOfflineSafariReply(req),
      tier: "deterministic-offline",
      modelId: "deterministic-concierge-v1",
      latencyMs: Math.max(1, Math.round(elapsed)),
      onDevice: true,
      grounded: Boolean(req.offlineFactSummary || req.context),
    };
  }

  async visionOcr(req: EdgeAiVisionRequest): Promise<EdgeAiVisionResponse> {
    const bridge = getQvacFabric();
    if (bridge?.analyzeImage) {
      try {
        const started = typeof performance !== "undefined" ? performance.now() : Date.now();
        const res = await bridge.analyzeImage(req.blob, req.options);
        const elapsed = (typeof performance !== "undefined" ? performance.now() : Date.now()) - started;
        return {
          species: Array.isArray(res.species) ? res.species : [],
          primaryLabel: res.primaryLabel || "Field observation",
          caption: res.caption || "On-device QVAC Fabric observation captured.",
          scene: res.scene || "wildlife",
          confidence: typeof res.confidence === "number" ? res.confidence : 0.86,
          engine: "qvac-webgpu",
          modelId: bridge.modelId || "qvac/VisionPsy2-490M",
          onDevice: true,
          inferenceMs: Math.max(1, Math.round(elapsed)),
          tier: "qvac-native",
        };
      } catch {
        // Fall through to localVision
      }
    }

    const visionResult = await analyzeSafariPhotoOnDevice(req.blob, req.options);
    return {
      ...visionResult,
      tier: visionResult.engine === "qvac-webgpu" ? "qvac-native" : "deterministic-offline",
    };
  }

  async transcribe(
    audioBlob: Blob,
    lang = "en",
  ): Promise<EdgeAiTranscribeResult> {
    const bridge = getQvacFabric();
    if (bridge?.transcribe) {
      try {
        const out = await bridge.transcribe(audioBlob, { language: lang });
        return {
          text: out.text || "",
          language: out.language || lang,
          tier: "qvac-native",
          supported: true,
        };
      } catch {
        // Fall through
      }
    }
    return {
      text: "",
      language: lang,
      tier: "deterministic-offline",
      supported: false,
    };
  }

  async speak(text: string, lang = "en"): Promise<EdgeAiSpeakResult> {
    const cleanText = (text || "").trim();
    if (!cleanText) {
      return { spoken: false, tier: "deterministic-offline" };
    }
    const bridge = getQvacFabric();
    if (bridge?.speak) {
      try {
        const out = await bridge.speak(cleanText, { language: lang });
        return { spoken: Boolean(out.spoken), tier: "qvac-native" };
      } catch {
        // Fall through to Web Speech API
      }
    }
    try {
      if (
        typeof window !== "undefined" &&
        "speechSynthesis" in window &&
        typeof SpeechSynthesisUtterance !== "undefined"
      ) {
        const utter = new SpeechSynthesisUtterance(cleanText);
        utter.lang = lang;
        window.speechSynthesis.speak(utter);
        return { spoken: true, tier: "deterministic-offline" };
      }
    } catch {
      // Ignore speech synthesis errors in restricted contexts
    }
    return { spoken: false, tier: "deterministic-offline" };
  }
}

let singletonProvider: SafariEdgeAIProvider | null = null;

export function getEdgeAIProvider(): EdgeAIProvider {
  if (!singletonProvider) {
    singletonProvider = new SafariEdgeAIProvider();
  }
  return singletonProvider;
}
