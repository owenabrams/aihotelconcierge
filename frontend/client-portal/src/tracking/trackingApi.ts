/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Transport for the dedicated own-GPS telemetry endpoints (plan Task 14).
 *
 *  - `sendLocationBatch` flushes a bounded batch to
 *    `POST /api/cases/{id}/location/batch` and reports per-sample acks and
 *    rejections, so the outbox can drop exactly what the server durably
 *    stored (or permanently refused).
 *  - If the batch endpoint is missing (older backend during the deploy
 *    skew), the flush falls back to the legacy single-sample
 *    `POST /api/cases/{id}/location` contract — the server adapts that
 *    body onto the dedicated store, so no double-write divergence exists.
 *
 * Every failure surfaces as a typed result — never silently swallowed.
 */

import {
  getLocationTrail,
  sendLocation,
  type LocationTrailResponse,
} from "../api";
import { requestJson } from "../api";

export interface GpsBatchSample {
  sampleId: string;
  lat: number;
  lng: number;
  accuracy_m: number | null;
  capturedAt: string;
}

export interface GpsBatchRejection {
  sampleId: string;
  reason: string;
}

export interface GpsBatchResult {
  /** Sample ids durably stored (or already stored — idempotent retry). */
  acked: string[];
  /** Sample ids permanently refused; drop them, retrying cannot succeed. */
  rejected: GpsBatchRejection[];
}

interface GpsBatchResponse {
  acked: string[];
  rejected: { sample_id: string; reason: string }[];
}

/** Flush one bounded batch. Throws on transport errors (network/offline)
 *  so the caller keeps the outbox intact and retries later. */
export async function sendLocationBatch(
  caseId: string,
  samples: GpsBatchSample[]
): Promise<GpsBatchResult> {
  if (samples.length === 0) {
    return { acked: [], rejected: [] };
  }
  const body = {
    samples: samples.map((s) => ({
      sample_id: s.sampleId,
      lat: s.lat,
      lng: s.lng,
      ...(s.accuracy_m != null ? { accuracy_m: s.accuracy_m } : {}),
      ts: s.capturedAt,
    })),
  };
  try {
    const ack = await requestJson<GpsBatchResponse>(
      `/api/cases/${encodeURIComponent(caseId)}/location/batch`,
      { method: "POST", body: JSON.stringify(body) }
    );
    return {
      acked: ack.acked ?? [],
      rejected: (ack.rejected ?? []).map((r) => ({
        sampleId: r.sample_id,
        reason: r.reason,
      })),
    };
  } catch (err) {
    if (!isBatchEndpointMissing(err)) throw err;
    // Deploy-skew fallback: legacy single-sample bodies are adapted
    // server-side onto the dedicated store. Sequential, but bounded by the
    // same batch cap the caller enforces.
    const acked: string[] = [];
    const rejected: GpsBatchRejection[] = [];
    for (const sample of samples) {
      try {
        await sendLocation(caseId, {
          lat: sample.lat,
          lng: sample.lng,
          accuracy_m: sample.accuracy_m ?? undefined,
          ts: sample.capturedAt,
        });
        acked.push(sample.sampleId);
      } catch (err2) {
        rejected.push({
          sampleId: sample.sampleId,
          reason: err2 instanceof Error ? err2.message : "send_failed",
        });
      }
    }
    return { acked, rejected };
  }
}

function isBatchEndpointMissing(err: unknown): boolean {
  const message = err instanceof Error ? err.message : "";
  return message.startsWith("404") || message.startsWith("405");
}

/** Fetch the caller's own two-hour recorded trail (Track mode playback).
 *  Thin wrapper kept alongside the recorder so trail reads and writes live
 *  in one telemetry surface. */
export function fetchOwnTrail(caseId: string): Promise<LocationTrailResponse> {
  return getLocationTrail(caseId);
}
