/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Zuri prompts editor — the "Ask Zuri about…" chip list. Each chip is
 * `{ label, message }` (label is the visible pill, message is what the chat
 * sheet is pre-filled with). Text-only list editor with shared `LIMITS`.
 */

import type { LandingChip } from "@wanderlust/landing/schema";

import { LIMITS, emptyChip } from "./websiteForm";

interface ZuriPromptsEditorProps {
  chips: LandingChip[];
  onChange: (chips: LandingChip[]) => void;
  readOnly: boolean;
}

export function ZuriPromptsEditor({ chips, onChange, readOnly }: ZuriPromptsEditorProps) {
  function update(index: number, patch: Partial<LandingChip>) {
    onChange(chips.map((c, i) => (i === index ? { ...c, ...patch } : c)));
  }

  function remove(index: number) {
    onChange(chips.filter((_, i) => i !== index));
  }

  function add() {
    onChange([...chips, emptyChip()]);
  }

  return (
    <section className="ws-editor">
      <div className="ws-editor-head">
        <h3>Zuri prompts</h3>
        <p className="admin-form-hint">
          The suggested questions guests can tap to start a conversation with Zuri.
        </p>
      </div>

      <div className="ws-chip-list">
        {chips.map((chip, i) => (
          <div className="ws-chip-row" key={i}>
            <div className="admin-form-group">
              <label>
                Prompt label <span className="ws-count">{chip.label.length}/{LIMITS.chipLabelMax}</span>
              </label>
              <input
                className="admin-form-input"
                value={chip.label}
                maxLength={LIMITS.chipLabelMax}
                disabled={readOnly}
                onChange={(e) => update(i, { label: e.target.value })}
                placeholder="The best time to see gorillas?"
                data-component-id={`inp-website-zuri-label-${i}`}
              />
            </div>
            <div className="admin-form-group">
              <label>
                Message <span className="ws-count">{chip.message.length}/{LIMITS.chipMessageMax}</span>
              </label>
              <textarea
                className="admin-form-textarea"
                value={chip.message}
                maxLength={LIMITS.chipMessageMax}
                disabled={readOnly}
                rows={2}
                onChange={(e) => update(i, { message: e.target.value })}
                placeholder="What Zuri receives when the guest taps this prompt."
                data-component-id={`inp-website-zuri-message-${i}`}
              />
            </div>
            <button
              className="icon-btn-danger"
              type="button"
              onClick={() => remove(i)}
              disabled={readOnly}
              aria-label={`Remove prompt ${i + 1}`}
              data-component-id={`btn-website-zuri-remove-${i}`}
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
        data-component-id="btn-website-zuri-add"
      >
        + Add prompt
      </button>
    </section>
  );
}
