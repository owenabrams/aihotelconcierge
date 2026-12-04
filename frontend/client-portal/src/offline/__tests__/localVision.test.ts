import { afterEach, describe, expect, it, vi } from "vitest";
import {
  analyzeSafariPhotoOnDevice,
  checkLocalVisionSupport,
  clearLocalVisionCache,
  fetchAiCapabilities,
  getCachedAiCapabilities,
  getLocalVisionState,
  prepareLocalVisionCache,
  setLocalVisionOptIn,
} from "../localVision";

describe("localVision (QVAC VisionPsy2-490M PWA module)", () => {
  afterEach(() => {
    vi.restoreAllMocks();
    const g = globalThis as unknown as { __QVAC_VISION_RUNTIME__?: unknown };
    delete g.__QVAC_VISION_RUNTIME__;
    if (typeof localStorage !== "undefined") {
      localStorage.clear();
    }
  });

  it("persists opt-in state and prepares/clears offline cache cleanly", async () => {
    const initial = getLocalVisionState();
    expect(initial.optIn).toBe(false);
    expect(initial.ready).toBe(false);
    expect(initial.modelId).toBe("qvac/VisionPsy2-490M");

    const opted = setLocalVisionOptIn(true);
    expect(opted.optIn).toBe(true);

    const prepared = await prepareLocalVisionCache("qvac/VisionPsy2-490M");
    expect(prepared.optIn).toBe(true);
    expect(prepared.ready).toBe(true);
    expect(prepared.preparedAt).not.toBeNull();

    const cleared = await clearLocalVisionCache();
    expect(cleared.optIn).toBe(false);
    expect(cleared.ready).toBe(false);
    expect(cleared.preparedAt).toBeNull();
  });

  it("analyzes photos strictly on-device with park/biome species hints", async () => {
    const blob = new Blob([new Uint8Array([10, 20, 30, 40])], { type: "image/jpeg" });
    const res = await analyzeSafariPhotoOnDevice(blob, {
      parkName: "Bwindi Impenetrable National Park",
      momentKind: "wildlife",
      speciesHints: [
        { slug: "mountain-gorilla", label: "Mountain Gorilla", protected: true },
        { slug: "african-lion", label: "African Lion" },
      ],
    });
    expect(res.onDevice).toBe(true);
    expect(res.engine).toBe("qvac-ondevice-heuristic");
    expect(res.species).toContain("mountain-gorilla");
    expect(res.caption.length).toBeGreaterThan(10);
  });

  it("uses WebGPU/QVAC global runtime bridge when present", async () => {
    const g = globalThis as unknown as {
      __QVAC_VISION_RUNTIME__?: {
        analyzeImage: (blob: Blob, opts: unknown) => Promise<unknown>;
      };
    };
    g.__QVAC_VISION_RUNTIME__ = {
      analyzeImage: async () => ({
        species: ["african-leopard"],
        primaryLabel: "African Leopard",
        caption: "Leopard resting on acacia limb at dusk.",
        scene: "acacia-savanna",
        confidence: 0.93,
      }),
    };

    const support = checkLocalVisionSupport();
    expect(support.hasWebVlmBridge).toBe(true);

    const blob = new Blob(["test"], { type: "image/jpeg" });
    const res = await analyzeSafariPhotoOnDevice(blob, { parkName: "Serengeti" });
    expect(res.engine).toBe("qvac-webgpu");
    expect(res.species).toEqual(["african-leopard"]);
    expect(res.confidence).toBe(0.93);
  });

  it("caches AI capabilities from /api/client/ai-capabilities", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => ({
        ok: true,
        json: async () => ({
          local_vision_pwa_enabled: false,
          local_vision_model_id: "qvac/VisionPsy2-850M",
          local_vision_edge_configured: true,
          subq_enabled: true,
          subq_model: "subq-savant-1.4",
        }),
      }))
    );

    const caps = await fetchAiCapabilities("");
    expect(caps.local_vision_pwa_enabled).toBe(false);
    expect(caps.local_vision_model_id).toBe("qvac/VisionPsy2-850M");
    expect(caps.subq_enabled).toBe(true);
    expect(getCachedAiCapabilities().local_vision_pwa_enabled).toBe(false);
  });
});
