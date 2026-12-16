/**
 * GSMA Comparative Edge AI Evidence Store for the Safari Client PWA.
 *
 * Tracks strictly zero-PII evaluation events across connectivity conditions
 * ("offline_zero_signal", "intermittent_2g", "lan_hub", "online"), approach arms,
 * and client outcome feedback so teams can verify what works in field safaris
 * and sync anonymized evidence to `/api/edge-ai/evidence`.
 */

import type { EdgeAiTier } from "./edgeAiProvider";

export type SafariApproachArm =
  | "deterministic_fact_card"
  | "qvac_on_device_slm"
  | "qvac_village_lan"
  | "cloud_llm";

export type SafariConnectivityCondition =
  | "offline_zero_signal"
  | "intermittent_2g"
  | "lan_hub"
  | "online";

export type SafariOutcomeSignal =
  | "action_completed"
  | "guidance_helpful"
  | "guidance_unclear"
  | "fallback_triggered";

export interface SafariEvidenceEvent {
  id: string;
  domain: "safari";
  property_or_group_id?: string | null;
  approach_arm: SafariApproachArm;
  modality: "text" | "vision_ocr" | "voice";
  connectivity_condition: SafariConnectivityCondition;
  stress_context: "in_trip_field" | "routine";
  language: string;
  gender_segment: string;
  income_segment: string;
  device_class: string;
  outcome_signal: SafariOutcomeSignal;
  action_completed: boolean;
  grounded_math: boolean;
  latency_ms: number;
  synced: boolean;
  created_at: string;
}

const STORAGE_KEY = "safari-gsma-edge-evidence-v1";
const MAX_EVENTS = 300;
const memoryStore = new Map<string, string>();

function readRaw(key: string): string | null {
  try {
    if (typeof localStorage !== "undefined") {
      return localStorage.getItem(key);
    }
  } catch {
    // Private mode / Node SSR fallback
  }
  return memoryStore.get(key) ?? null;
}

function writeRaw(key: string, val: string | null): void {
  if (val === null) {
    memoryStore.delete(key);
  } else {
    memoryStore.set(key, val);
  }
  try {
    if (typeof localStorage !== "undefined") {
      if (val === null) {
        localStorage.removeItem(key);
      } else {
        localStorage.setItem(key, val);
      }
    }
  } catch {
    // Ignore quota errors
  }
}

export function mapSafariTierToArm(tier: EdgeAiTier): SafariApproachArm {
  if (tier === "qvac-native") return "qvac_on_device_slm";
  if (tier === "qvac-lan") return "qvac_village_lan";
  if (tier === "cloud") return "cloud_llm";
  return "deterministic_fact_card";
}

export function inferSafariCondition(
  online: boolean,
  tier: EdgeAiTier,
): SafariConnectivityCondition {
  if (tier === "qvac-lan") return "lan_hub";
  if (!online) return "offline_zero_signal";
  return "online";
}

export function getSafariEvidenceEvents(): SafariEvidenceEvent[] {
  const raw = readRaw(STORAGE_KEY);
  if (!raw) return [];
  try {
    const parsed = JSON.parse(raw) as unknown;
    return Array.isArray(parsed) ? (parsed as SafariEvidenceEvent[]) : [];
  } catch {
    return [];
  }
}

export function clearSafariEvidenceEvents(): void {
  writeRaw(STORAGE_KEY, null);
}

export function recordSafariEvidenceEvent(
  partial: Partial<Omit<SafariEvidenceEvent, "id" | "domain" | "synced" | "created_at">>,
): SafariEvidenceEvent {
  const evt: SafariEvidenceEvent = {
    id: `fevi_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`,
    domain: "safari",
    property_or_group_id: partial.property_or_group_id ?? null,
    approach_arm: partial.approach_arm ?? "deterministic_fact_card",
    modality: partial.modality ?? "text",
    connectivity_condition: partial.connectivity_condition ?? "offline_zero_signal",
    stress_context: partial.stress_context ?? "in_trip_field",
    language: (partial.language || "en").toLowerCase(),
    gender_segment: partial.gender_segment || "unspecified",
    income_segment: partial.income_segment || "unspecified",
    device_class: partial.device_class || "pwa_mobile",
    outcome_signal: partial.outcome_signal ?? "guidance_helpful",
    action_completed: Boolean(partial.action_completed),
    grounded_math: partial.grounded_math ?? true,
    latency_ms: Math.max(0, Math.round(Number(partial.latency_ms ?? 0))),
    synced: false,
    created_at: new Date().toISOString(),
  };
  const next = [...getSafariEvidenceEvents(), evt].slice(-MAX_EVENTS);
  writeRaw(STORAGE_KEY, JSON.stringify(next));
  return evt;
}

export function recordSafariOutcomeFeedback(
  eventId: string,
  helpful: boolean,
): SafariEvidenceEvent | null {
  if (!eventId) return null;
  const list = getSafariEvidenceEvents();
  let updated: SafariEvidenceEvent | null = null;
  const next = list.map((item) => {
    if (item.id !== eventId) return item;
    updated = {
      ...item,
      outcome_signal: helpful ? "action_completed" : "guidance_unclear",
      action_completed: helpful,
      synced: false,
    };
    return updated;
  });
  writeRaw(STORAGE_KEY, JSON.stringify(next));
  return updated;
}

export interface SafariEvidenceSummary {
  totalEvents: number;
  offlineSharePct: number;
  helpfulActionRatePct: number;
  groundedPct: number;
  medianLatencyMs: number;
  byApproach: Record<string, { count: number; actionRatePct: number; medianLatencyMs: number }>;
  byCondition: Record<string, { count: number; actionRatePct: number }>;
}

export function computeSafariEvidenceSummary(
  input?: SafariEvidenceEvent[],
): SafariEvidenceSummary {
  const events = input ?? getSafariEvidenceEvents();
  const total = events.length;
  if (total === 0) {
    return {
      totalEvents: 0,
      offlineSharePct: 0,
      helpfulActionRatePct: 0,
      groundedPct: 0,
      medianLatencyMs: 0,
      byApproach: {},
      byCondition: {},
    };
  }
  const offlineCount = events.filter(
    (e) =>
      e.connectivity_condition === "offline_zero_signal" ||
      e.connectivity_condition === "intermittent_2g" ||
      e.connectivity_condition === "lan_hub",
  ).length;
  const actionCount = events.filter((e) => e.action_completed).length;
  const groundedCount = events.filter((e) => e.grounded_math).length;
  const sortedLat = events.map((e) => e.latency_ms).sort((a, b) => a - b);
  const medianLatencyMs = sortedLat[Math.floor(sortedLat.length / 2)] ?? 0;

  const byApproach: SafariEvidenceSummary["byApproach"] = {};
  const byCondition: SafariEvidenceSummary["byCondition"] = {};

  for (const evt of events) {
    const arm = evt.approach_arm;
    const armList = events.filter((x) => x.approach_arm === arm);
    if (!byApproach[arm]) {
      const lats = armList.map((x) => x.latency_ms).sort((a, b) => a - b);
      byApproach[arm] = {
        count: armList.length,
        actionRatePct: Number(
          ((armList.filter((x) => x.action_completed).length / armList.length) * 100).toFixed(1),
        ),
        medianLatencyMs: lats[Math.floor(lats.length / 2)] ?? 0,
      };
    }

    const cond = evt.connectivity_condition;
    if (!byCondition[cond]) {
      const cList = events.filter((x) => x.connectivity_condition === cond);
      byCondition[cond] = {
        count: cList.length,
        actionRatePct: Number(
          ((cList.filter((x) => x.action_completed).length / cList.length) * 100).toFixed(1),
        ),
      };
    }
  }

  return {
    totalEvents: total,
    offlineSharePct: Number(((offlineCount / total) * 100).toFixed(1)),
    helpfulActionRatePct: Number(((actionCount / total) * 100).toFixed(1)),
    groundedPct: Number(((groundedCount / total) * 100).toFixed(1)),
    medianLatencyMs,
    byApproach,
    byCondition,
  };
}

export async function flushSafariEvidenceQueue(): Promise<{ flushed: number; remaining: number }> {
  const all = getSafariEvidenceEvents();
  const unsynced = all.filter((e) => !e.synced);
  if (unsynced.length === 0) return { flushed: 0, remaining: 0 };
  if (
    typeof fetch !== "function" ||
    (typeof navigator !== "undefined" && navigator.onLine === false)
  ) {
    return { flushed: 0, remaining: unsynced.length };
  }
  try {
    const resp = await fetch("/api/edge-ai/evidence", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ events: unsynced }),
    });
    if (resp.ok) {
      const ids = new Set(unsynced.map((u) => u.id));
      const next = all.map((e) => (ids.has(e.id) ? { ...e, synced: true } : e));
      writeRaw(STORAGE_KEY, JSON.stringify(next));
      return { flushed: unsynced.length, remaining: 0 };
    }
  } catch {
    // Keep queued cleanly for next online window
  }
  return { flushed: 0, remaining: unsynced.length };
}
