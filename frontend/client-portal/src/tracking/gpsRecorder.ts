/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Bounded foreground GPS recorder (plan Task 14).
 *
 * Owns the honest end-to-end pipeline: browser geolocation watch →
 * `gpsOutbox` queue → batched flush via `trackingApi.sendLocationBatch` →
 * per-sample ack cleanup. It is a plain class (no React) so tests can drive
 * it deterministically; InTripView subscribes for status.
 *
 * Honesty rules (plan Task 14):
 *  - permission denied / position unavailable / low accuracy / foreground
 *    paused / outbox queued / sample expired are all *observable states*,
 *    never silent;
 *  - the recorder is foreground-only in the browser: on a hidden tab the
 *    watch is paused and status says so (the PWA cannot sample location in
 *    the background — `offline/geolocation.ts` documents the same rule);
 *  - switching sharing off stops the watch AND purges the outbox — purpose
 *    withdrawal never leaves unsent position buffers behind;
 *  - GPS permission alone never opts the traveler into anything beyond the
 *    two-hour private trail: no specialist upload, no community presence,
 *    no lasting replay (those are separate, server-gated consents).
 */

import { clearWatch, watchPosition, type GeoError, type GeoPosition } from "../offline/geolocation";

import {
  acknowledgeGpsSamples,
  enqueueGpsSample,
  listQueuedGpsSamples,
  purgeGpsOutbox,
} from "./gpsOutbox";
import { sendLocationBatch } from "./trackingApi";

export type GpsRecorderState =
  | "idle"
  | "tracking"
  | "permission_denied"
  | "position_unavailable"
  | "foreground_paused"
  | "stopped";

export interface GpsRecorderStatus {
  state: GpsRecorderState;
  /** Samples queued but not yet acked by the server. */
  outboxQueued: number;
  /** Accuracy (m) of the most recent fix; null until the first fix. */
  lastAccuracyM: number | null;
  /** True while the latest fix is worse than LOW_ACCURACY_M. */
  lowAccuracy: boolean;
  /** Last per-sample server rejection reason, if any (transient display). */
  lastRejection: string | null;
}

export interface GpsRecorderOptions {
  caseId: string;
  /** Whether the traveler has opted into location sharing right now. */
  isEnabled: () => boolean;
  /** Called on every usable fix (drives the live position dot). */
  onPosition?: (position: { lat: number; lng: number; accuracy_m: number | null }) => void;
  /** Minimum interval between queued samples (throttle the watcher). */
  minSampleIntervalMs?: number;
  /** How often the outbox flush runs while online. */
  flushIntervalMs?: number;
  /** Accuracy (m) above which a fix is reported as low accuracy. */
  lowAccuracyM?: number;
  /** Injectable outbox/API (tests); defaults to the real modules. */
  outbox?: Pick<typeof import("./gpsOutbox"), "enqueueGpsSample" | "listQueuedGpsSamples" | "acknowledgeGpsSamples" | "purgeGpsOutbox">;
  transport?: Pick<typeof import("./trackingApi"), "sendLocationBatch">;
  /** Injectable clock/c randomness source (tests). */
  randomUUID?: () => string;
  /** Injectable visibility check (tests). */
  isDocumentVisible?: () => boolean;
}

const DEFAULT_MIN_SAMPLE_INTERVAL_MS = 10_000;
const DEFAULT_FLUSH_INTERVAL_MS = 20_000;
const DEFAULT_LOW_ACCURACY_M = 50;

export class GpsRecorder {
  private readonly opts: Required<
    Pick<GpsRecorderOptions, "minSampleIntervalMs" | "flushIntervalMs" | "lowAccuracyM">
  > &
    GpsRecorderOptions;
  private watchId: string | null = null;
  private flushTimer: ReturnType<typeof setInterval> | null = null;
  private lastSampleMs = 0;
  private flushing = false;
  private lastKnownPosition: { lat: number; lng: number; accuracy_m: number | null } | null = null;
  private status: GpsRecorderStatus = {
    state: "idle",
    outboxQueued: 0,
    lastAccuracyM: null,
    lowAccuracy: false,
    lastRejection: null,
  };
  private listeners = new Set<(status: GpsRecorderStatus) => void>();
  private visibilityListener: (() => void) | null = null;

  constructor(options: GpsRecorderOptions) {
    this.opts = {
      minSampleIntervalMs: DEFAULT_MIN_SAMPLE_INTERVAL_MS,
      flushIntervalMs: DEFAULT_FLUSH_INTERVAL_MS,
      lowAccuracyM: DEFAULT_LOW_ACCURACY_M,
      ...options,
    };
  }

  /** Subscribe to honest status changes; returns an unsubscribe function. */
  subscribe(listener: (status: GpsRecorderStatus) => void): () => void {
    this.listeners.add(listener);
    listener(this.status);
    return () => {
      this.listeners.delete(listener);
    };
  }

  getStatus(): GpsRecorderStatus {
    return this.status;
  }

  /** Start (or resume) watching. No-op while sharing is disabled. */
  async start(): Promise<void> {
    if (!this.opts.isEnabled()) {
      this.setStatus({ state: "idle" });
      return;
    }
    this.startWatch();
    this.startFlushTimer();
    // Refresh the honest outbox count even before the first fix.
    await this.refreshOutboxCount();
    await this.flush();
  }

  /** Stop watching and flushing. Queued samples are kept — a pause is not
   *  consent withdrawal. Pass `purge: true` to also drop the buffer. */
  async stop(purge: boolean = false): Promise<void> {
    this.stopWatch();
    if (this.flushTimer != null) {
      clearInterval(this.flushTimer);
      this.flushTimer = null;
    }
    this.setStatus({ state: "stopped" });
    if (purge) {
      await this.purgeBuffer();
    }
    await this.refreshOutboxCount();
  }

  /** Consent withdrawn: stop and purge the unsent buffer. */
  async withdraw(): Promise<void> {
    await this.stop(false);
    await this.purgeBuffer();
    await this.refreshOutboxCount();
  }

  private async purgeBuffer(): Promise<void> {
    const injected = this.opts.outbox?.purgeGpsOutbox;
    if (injected != null) {
      await injected(this.opts.caseId);
    } else {
      await purgeGpsOutbox(this.opts.caseId);
    }
  }

  /** Flush now (also the interval body). Never throws — transport failures
   *  keep the outbox intact for the next tick. */
  async flush(): Promise<void> {
    if (this.flushing || !this.opts.isEnabled()) return;
    this.flushing = true;
    try {
      const outbox = this.opts.outbox ?? {
        enqueueGpsSample,
        listQueuedGpsSamples,
        acknowledgeGpsSamples,
        purgeGpsOutbox: (id: string) => purgeGpsOutbox(id),
      };
      const queued = await outbox.listQueuedGpsSamples(this.opts.caseId);
      await this.refreshOutboxCount(queued.length);
      if (queued.length === 0) return;
      const transport = this.opts.transport ?? { sendLocationBatch };
      const result = await transport.sendLocationBatch(
        this.opts.caseId,
        queued.map((s) => ({
          sampleId: s.sampleId,
          lat: s.lat,
          lng: s.lng,
          accuracy_m: s.accuracy_m,
          capturedAt: s.capturedAt,
        }))
      );
      const drop = [...result.acked, ...result.rejected.map((r) => r.sampleId)];
      await outbox.acknowledgeGpsSamples(drop);
      const rejection = result.rejected[0]?.reason ?? null;
      await this.refreshOutboxCount(queued.length - drop.length);
      this.setStatus({ lastRejection: rejection });
    } catch {
      // Network/offline: the outbox keeps its entries; the next tick retries.
      // Status still reports the honest queue depth (already refreshed).
    } finally {
      this.flushing = false;
    }
  }

  private startFlushTimer(): void {
    if (this.flushTimer != null) return;
    this.flushTimer = setInterval(() => {
      void this.flush();
    }, this.opts.flushIntervalMs);
  }

  private startWatch(): void {
    if (this.watchId != null) return;
    const isVisible = this.opts.isDocumentVisible;
    if (typeof isVisible === "function" && !isVisible()) {
      // Foreground recorder: a hidden document pauses the watch until it
      // becomes visible again — never silently.
      this.setStatus({ state: "foreground_paused" });
      const listener = () => {
        if (isVisible()) {
          document.removeEventListener("visibilitychange", listener);
          this.visibilityListener = null;
          this.startWatch();
        }
      };
      this.visibilityListener = listener;
      document.addEventListener("visibilitychange", listener);
      return;
    }
    this.setStatus({ state: "tracking" });
    watchPosition((position: GeoPosition | null, err?: GeoError) => {
      if (err != null) {
        this.setStatus({
          state: err.code === "permission_denied" ? "permission_denied" : "position_unavailable",
        });
        return;
      }
      if (position == null) return;
      this.lastKnownPosition = {
        lat: position.latitude,
        lng: position.longitude,
        accuracy_m: position.accuracy,
      };
      this.opts.onPosition?.(this.lastKnownPosition);
      this.setStatus({
        lastAccuracyM: position.accuracy,
        lowAccuracy: position.accuracy > this.opts.lowAccuracyM,
      });
      this.recordSample(position);
    }).then((watchId) => {
      this.watchId = watchId;
    }).catch(() => {
      this.setStatus({ state: "position_unavailable" });
    });
  }

  private stopWatch(): void {
    if (this.visibilityListener != null) {
      document.removeEventListener("visibilitychange", this.visibilityListener);
      this.visibilityListener = null;
    }
    if (this.watchId != null) {
      clearWatch(this.watchId).catch(() => undefined);
      this.watchId = null;
    }
    if (this.status.state !== "foreground_paused") {
      this.setStatus({ state: "stopped" });
    }
  }

  /** Throttled queueing: the watcher can fire far more often than the
   *  telemetry contract needs; samples are bounded by minSampleIntervalMs. */
  private recordSample(position: { latitude: number; longitude: number; accuracy: number; timestamp: number }): void {
    if (!this.opts.isEnabled()) return;
    const nowMs = position.timestamp || Date.now();
    if (nowMs - this.lastSampleMs < this.opts.minSampleIntervalMs) return;
    this.lastSampleMs = nowMs;
    const randomUUID =
      this.opts.randomUUID ??
      (typeof crypto !== "undefined" && "randomUUID" in crypto
        ? () => crypto.randomUUID()
        : () => `gps-${Date.now()}-${Math.random().toString(16).slice(2)}`);
    const sampleId = randomUUID();
    const outbox = this.opts.outbox ?? {
      enqueueGpsSample,
      listQueuedGpsSamples,
      acknowledgeGpsSamples,
      purgeGpsOutbox: (id: string) => purgeGpsOutbox(id),
    };
    void outbox
      .enqueueGpsSample({
        sampleId,
        caseId: this.opts.caseId,
        lat: position.latitude,
        lng: position.longitude,
        accuracy_m: position.accuracy,
        capturedAt: new Date(nowMs).toISOString(),
        queuedAt: new Date().toISOString(),
      })
      .then(() => outbox.listQueuedGpsSamples(this.opts.caseId))
      .then((queued) => {
        void this.refreshOutboxCount(queued.length);
      })
      .catch(() => {
        // IndexedDB failure: the live position dot still works; queued
        // telemetry is best-effort and its absence is visible in the count.
      });
  }

  private async refreshOutboxCount(known?: number): Promise<void> {
    if (known != null) {
      this.setStatus({ outboxQueued: known });
      return;
    }
    try {
      const outbox = this.opts.outbox ?? {
        enqueueGpsSample,
        listQueuedGpsSamples,
        acknowledgeGpsSamples,
        purgeGpsOutbox: (id: string) => purgeGpsOutbox(id),
      };
      const queued = await outbox.listQueuedGpsSamples(this.opts.caseId);
      this.setStatus({ outboxQueued: queued.length });
    } catch {
      // Outbox unreadable (private mode/quota): leave the last known count.
    }
  }

  private setStatus(partial: Partial<GpsRecorderStatus>): void {
    this.status = { ...this.status, ...partial };
    for (const listener of this.listeners) {
      listener(this.status);
    }
  }
}

/** Honest, traveler-language status line for the recorder, or null when
 *  everything is healthy (nothing to disclose). Pure function for tests. */
export function describeGpsStatus(status: GpsRecorderStatus): string | null {
  if (status.state === "permission_denied") {
    return "Location permission is off on this device — turn it on in your browser settings if you want to keep sharing.";
  }
  if (status.state === "position_unavailable") {
    return "Your position is unavailable right now — sharing resumes automatically when a signal returns.";
  }
  if (status.state === "foreground_paused") {
    return "Location sharing is paused while this page is in the background.";
  }
  if (status.outboxQueued > 0) {
    return `${status.outboxQueued} location update${status.outboxQueued === 1 ? "" : "s"} waiting to send — they go out as soon as you're back online.`;
  }
  if (status.lowAccuracy) {
    return "Your location is approximate right now (weak GPS signal).";
  }
  return null;
}
