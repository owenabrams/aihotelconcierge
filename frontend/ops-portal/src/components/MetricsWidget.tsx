/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Renders `GET /api/metrics/conversion` as plain bars/counts — no chart
 * library, per Task 10 scope.
 */

import type { ConversionMetrics } from "../types";
import { formatDuration, STEP_COLOR, STEP_LABELS } from "../utils";
import type { JourneyStep } from "../types";
import { ACTIVE_STEPS } from "../types";

export function MetricsWidget({ metrics }: { metrics: ConversionMetrics | null }) {
  if (!metrics) {
    return (
      <section className="panel" aria-label="Conversion metrics" style={{ marginBottom: 14 }}>
        <h3>Conversion metrics</h3>
        <div className="body loading">Loading metrics…</div>
      </section>
    );
  }

  const maxCount = Math.max(1, ...Object.values(metrics.counts_by_step));

  return (
    <section className="panel" aria-label="Conversion metrics" style={{ marginBottom: 14 }}>
      <h3>Conversion metrics · /api/metrics/conversion</h3>
      <div className="body">
        <div className="kv" style={{ marginBottom: 12 }}>
          <span className="k">Total cases</span>
          <span className="v">{metrics.total_cases}</span>
          <span className="k">Deposit conversion</span>
          <span className="v">{(metrics.deposit_conversion_rate * 100).toFixed(1)}%</span>
        </div>
        <div className="bars">
          {ACTIVE_STEPS.map((step) => {
            const count = metrics.counts_by_step[step] ?? 0;
            const medianSeconds = metrics.median_time_in_state_seconds[step];
            return (
              <div className="bar-row" key={step} data-component-id={`metric-bar-${step}`}>
                <span>{STEP_LABELS[step as JourneyStep]}</span>
                <div className="bar-track">
                  <div
                    className="bar-fill"
                    style={{
                      width: `${(count / maxCount) * 100}%`,
                      background: STEP_COLOR[step as JourneyStep],
                    }}
                  />
                </div>
                <span className="mono">
                  {count} · {medianSeconds !== undefined ? formatDuration(medianSeconds) : "—"}
                </span>
              </div>
            );
          })}
        </div>
      </div>
    </section>
  );
}
