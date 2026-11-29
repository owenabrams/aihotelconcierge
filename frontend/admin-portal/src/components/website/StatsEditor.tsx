/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Stats editor (the "33 safaris / 6 countries" strip on the landing page).
 * Controlled list of `{ value, label }` rows following the LodgeEdit
 * list-editor pattern: add/remove, inline text inputs, character limits from
 * the shared `LIMITS`. Phase 1 is text-only (no image pickers here).
 */

import type { LandingStat } from "@wanderlust/landing/schema";

import { LIMITS, emptyStat } from "./websiteForm";

interface StatsEditorProps {
  stats: LandingStat[];
  onChange: (stats: LandingStat[]) => void;
  readOnly: boolean;
}

export function StatsEditor({ stats, onChange, readOnly }: StatsEditorProps) {
  function update(index: number, patch: Partial<LandingStat>) {
    onChange(stats.map((s, i) => (i === index ? { ...s, ...patch } : s)));
  }

  function remove(index: number) {
    onChange(stats.filter((_, i) => i !== index));
  }

  function add() {
    onChange([...stats, emptyStat()]);
  }

  return (
    <section className="ws-editor">
      <div className="ws-editor-head">
        <h3>Stats</h3>
        <p className="admin-form-hint">
          The quick numbers shown alongside Your People (guides, countries, safaris).
        </p>
      </div>

      <div className="ws-stat-list">
        {stats.map((stat, i) => (
          <div className="ws-stat-row" key={i}>
            <div className="admin-form-group">
              <label>Value</label>
              <input
                className="admin-form-input"
                value={stat.value}
                maxLength={LIMITS.statValueMax}
                disabled={readOnly}
                onChange={(e) => update(i, { value: e.target.value })}
                placeholder="33"
                data-component-id={`inp-website-stat-value-${i}`}
              />
            </div>
            <div className="admin-form-group">
              <label>Label</label>
              <input
                className="admin-form-input"
                value={stat.label}
                maxLength={LIMITS.statLabelMax}
                disabled={readOnly}
                onChange={(e) => update(i, { label: e.target.value })}
                placeholder="safaris designed"
                data-component-id={`inp-website-stat-label-${i}`}
              />
            </div>
            <button
              className="icon-btn-danger"
              type="button"
              onClick={() => remove(i)}
              disabled={readOnly || stats.length <= 1}
              aria-label={`Remove stat ${i + 1}`}
              data-component-id={`btn-website-stat-remove-${i}`}
            >
              ✕
            </button>
          </div>
        ))}
      </div>

      <button
        className="admin-btn-ghost"
        type="button"
        onClick={add}
        disabled={readOnly}
        data-component-id="btn-website-stat-add"
      >
        + Add stat
      </button>
    </section>
  );
}
