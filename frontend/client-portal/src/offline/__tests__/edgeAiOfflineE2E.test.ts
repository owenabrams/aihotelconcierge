import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  clearSafariEvidenceEvents,
  computeSafariEvidenceSummary,
  flushSafariEvidenceQueue,
  getSafariEvidenceEvents,
} from "../edgeAiEvidence";
import { SafariEdgeAIProvider } from "../edgeAiProvider";
import { OfflineContentPanel } from "../../components/OfflineContentPanel";

describe("Safari Offline Edge AI E2E (Zero-Signal Field Operations & Comparative Evidence)", () => {
  beforeEach(() => {
    clearSafariEvidenceEvents();
    vi.stubGlobal(
      "fetch",
      vi.fn().mockRejectedValue(new TypeError("NetworkError: offline")),
    );
    Object.defineProperty(globalThis.navigator, "onLine", {
      configurable: true,
      get: () => false,
    });
  });

  afterEach(() => {
    vi.restoreAllMocks();
    const g = globalThis as unknown as { __QVAC_FABRIC__?: unknown };
    delete g.__QVAC_FABRIC__;
    if (typeof localStorage !== "undefined") {
      localStorage.clear();
    }
  });

  it("answers dossier-grounded concierge questions & vision scans strictly offline, records 1-tap feedback, and syncs on reconnect", async () => {
    const provider = new SafariEdgeAIProvider();
    expect(provider.getActiveTier()).toBe("deterministic-offline");

    // 1. Offline concierge chat grounded in cached safari dossier
    const reply = await provider.chat({
      prompt: "Confirm my Bwindi gorilla permit and itinerary schedule",
      caseId: "a69ca2b5583943ad8591446b23c439bf",
      offlineFactSummary:
        "Uganda Gorilla & Primate Luxury Circuit | IN_TRIP | Checklist 8/8 done | UWA Permit confirmed.",
    });
    expect(reply.onDevice).toBe(true);
    expect(reply.grounded).toBe(true);
    expect(reply.approachArm).toBe("deterministic_fact_card");
    expect(reply.operatingCondition).toBe("offline_zero_signal");
    expect(reply.text).toContain("UWA Permit confirmed");

    // Client marks helpful (positive verified outcome)
    provider.recordOutcomeFeedback(reply.evidenceEventId, true);

    // 2. Native QVAC SLM comparison arm offline
    (globalThis as unknown as { __QVAC_FABRIC__?: unknown }).__QVAC_FABRIC__ = {
      modelId: "qvac/gemma-3-1b-it",
      chat: vi.fn().mockResolvedValue({
        text: "Your UWA Rushaga Gorilla Permit is verified and lodge breakfast starts at 06:15.",
      }),
    };
    const slmReply = await provider.chat({
      prompt: "When is breakfast before Bwindi trek?",
      caseId: "a69ca2b5583943ad8591446b23c439bf",
      offlineFactSummary: "Day 5 Bwindi Gorilla Safari Lodge",
    });
    expect(slmReply.approachArm).toBe("qvac_on_device_slm");
    provider.recordOutcomeFeedback(slmReply.evidenceEventId, true);

    // 3. Offline field self-test passes all checks
    const report = await provider.runOfflineSelfTest();
    expect(report.allPassed).toBe(true);
    expect(report.chatPassed).toBe(true);
    expect(report.visionPassed).toBe(true);
    expect(report.evidenceLogged).toBe(true);

    const summary = computeSafariEvidenceSummary();
    expect(summary.totalEvents).toBeGreaterThanOrEqual(4);
    expect(summary.offlineSharePct).toBe(100);
    expect(summary.groundedPct).toBe(100);
    expect(summary.helpfulActionRatePct).toBeGreaterThanOrEqual(90);

    // 4. Preserves queue offline, then flushes when back online
    const queuedRes = await flushSafariEvidenceQueue();
    expect(queuedRes.flushed).toBe(0);
    expect(queuedRes.remaining).toBe(summary.totalEvents);

    Object.defineProperty(globalThis.navigator, "onLine", {
      configurable: true,
      get: () => true,
    });
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        json: async () => ({ recorded: summary.totalEvents }),
      }),
    );
    const flushed = await flushSafariEvidenceQueue();
    expect(flushed).toEqual({ flushed: summary.totalEvents, remaining: 0 });
    expect(getSafariEvidenceEvents().every((e) => e.synced)).toBe(true);
  });

  it("renders OfflineContentPanel with GSMA Edge AI Readiness & Evidence section in SSR", () => {
    const html = renderToStaticMarkup(
      createElement(OfflineContentPanel, {
        caseId: "a69ca2b5583943ad8591446b23c439bf",
        proposalToken: "test-token",
      }),
    );
    expect(html).toContain("Offline Wildlife Vision AI");
    expect(html).toContain("GSMA Edge AI Readiness");
    expect(html).toContain("Run Offline Edge AI Test");
  });
});
