import { afterEach, describe, expect, it, vi } from "vitest";
import { SafariEdgeAIProvider, getEdgeAIProvider } from "../edgeAiProvider";

describe("Safari EdgeAIProvider (unified QVAC capability interface)", () => {
  afterEach(() => {
    vi.restoreAllMocks();
    const g = globalThis as unknown as {
      __QVAC_FABRIC__?: unknown;
      __QVAC_VISION_RUNTIME__?: unknown;
      fetch?: unknown;
    };
    delete g.__QVAC_FABRIC__;
    delete g.__QVAC_VISION_RUNTIME__;
    if (typeof localStorage !== "undefined") {
      localStorage.clear();
    }
    getEdgeAIProvider().configureLanEndpoint(null);
  });

  it("negotiates tiers cleanly and returns deterministic offline synthesis by default", async () => {
    const provider = new SafariEdgeAIProvider();
    expect(provider.getActiveTier()).toBe("deterministic-offline");

    const reply = await provider.chat({
      prompt: "Check my gorilla permit and checklist",
      offlineFactSummary: "UWA Bwindi Permit confirmed for Day 5.",
    });

    expect(reply.tier).toBe("deterministic-offline");
    expect(reply.onDevice).toBe(true);
    expect(reply.grounded).toBe(true);
    expect(reply.text).toContain("UWA Bwindi Permit");
  });

  it("routes through __QVAC_FABRIC__ when the native bridge is present", async () => {
    const chatMock = vi.fn().mockResolvedValue({
      text: "Bring waterproof gaiters for Buhoma ridges.",
      modelId: "qvac/gemma-3-1b-it",
    });
    (globalThis as unknown as { __QVAC_FABRIC__?: unknown }).__QVAC_FABRIC__ = {
      modelId: "qvac/gemma-3-1b-it",
      chat: chatMock,
    };

    const provider = new SafariEdgeAIProvider();
    expect(provider.getActiveTier()).toBe("qvac-native");

    const reply = await provider.chat({
      prompt: "What should I pack tomorrow?",
      language: "en",
    });

    expect(chatMock).toHaveBeenCalledTimes(1);
    expect(reply.tier).toBe("qvac-native");
    expect(reply.text).toContain("waterproof gaiters");
    expect(reply.onDevice).toBe(true);
  });

  it("supports lodge LAN @qvac/cli OpenAI endpoint and falls back safely on error", async () => {
    const provider = new SafariEdgeAIProvider();
    const caps = provider.configureLanEndpoint("http://192.168.8.10:8080/");
    expect(caps.qvacLanEndpoint).toBe("http://192.168.8.10:8080");
    expect(caps.activeTier).toBe("qvac-lan");

    const fetchSpy = vi.fn().mockResolvedValue({
      ok: true,
      json: async () => ({
        model: "qvac-local-llama",
        choices: [{ message: { content: "Kazinga boat cruise departs at 14:00." } }],
      }),
    });
    vi.stubGlobal("fetch", fetchSpy);

    const lanReply = await provider.chat({ prompt: "When is Kazinga boat cruise?" });
    expect(lanReply.tier).toBe("qvac-lan");
    expect(lanReply.text).toContain("14:00");
    expect(fetchSpy).toHaveBeenCalledWith(
      "http://192.168.8.10:8080/v1/chat/completions",
      expect.objectContaining({ method: "POST" }),
    );

    // Simulate unreachable LAN hub -> falls back cleanly to deterministic offline
    fetchSpy.mockRejectedValueOnce(new Error("ECONNREFUSED"));
    const fallbackReply = await provider.chat({ prompt: "What about Bwindi?" });
    expect(fallbackReply.tier).toBe("deterministic-offline");
    expect(fallbackReply.onDevice).toBe(true);
  });

  it("delegates visionOcr without duplicating localVision heuristics", async () => {
    const provider = new SafariEdgeAIProvider();
    const blob = new Blob([new Uint8Array([1, 2, 3, 4])], { type: "image/jpeg" });
    const res = await provider.visionOcr({
      blob,
      options: {
        parkName: "Bwindi Impenetrable Forest",
        speciesHints: [{ slug: "mountain-gorilla", label: "Mountain Gorilla" }],
      },
    });
    expect(res.onDevice).toBe(true);
    expect(res.species).toContain("mountain-gorilla");
    expect(res.tier).toBe("deterministic-offline");
  });
});
