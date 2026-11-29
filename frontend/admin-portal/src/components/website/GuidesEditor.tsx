/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * "Our People" editor — guide stories (name, initials, role, years, quote).
 * Controlled list with inline text inputs, shared `LIMITS`, and add/remove.
 * Phase 1 is text-only (avatar photos arrive with the media library in
 * Phase 2).
 */

import type { LandingGuideStory } from "@wanderlust/landing/schema";

import { LIMITS, emptyGuide } from "./websiteForm";

interface GuidesEditorProps {
  guides: LandingGuideStory[];
  onChange: (guides: LandingGuideStory[]) => void;
  readOnly: boolean;
}

export function GuidesEditor({ guides, onChange, readOnly }: GuidesEditorProps) {
  function update(index: number, patch: Partial<LandingGuideStory>) {
    onChange(guides.map((g, i) => (i === index ? { ...g, ...patch } : g)));
  }

  function remove(index: number) {
    onChange(guides.filter((_, i) => i !== index));
  }

  function add() {
    onChange([...guides, emptyGuide()]);
  }

  return (
    <section className="ws-editor">
      <div className="ws-editor-head">
        <h3>Our People</h3>
        <p className="admin-form-hint">
          The guides featured on the landing page.
        </p>
      </div>

      {guides.length === 0 && (
        <p className="admin-form-hint">No guides yet — add one below.</p>
      )}

      <div className="ws-guide-list">
        {guides.map((guide, i) => (
          <div className="ws-guide-card" key={guide.id}>
            <div className="ws-guide-card-head">
              <span className="ws-guide-number">Guide {i + 1}</span>
              <button
                className="icon-btn-danger"
                type="button"
                onClick={() => remove(i)}
                disabled={readOnly}
                aria-label={`Remove guide ${i + 1}`}
                data-component-id={`btn-website-guide-remove-${i}`}
              >
                ✕
              </button>
            </div>

            <div className="admin-form-row">
              <div className="admin-form-group">
                <label>Name</label>
                <input
                  className="admin-form-input"
                  value={guide.name}
                  maxLength={LIMITS.guideNameMax}
                  disabled={readOnly}
                  onChange={(e) => update(i, { name: e.target.value })}
                  placeholder="Aisha Nakato"
                  data-component-id={`inp-website-guide-name-${i}`}
                />
              </div>
              <div className="admin-form-group">
                <label>Initials</label>
                <input
                  className="admin-form-input"
                  value={guide.initials}
                  disabled={readOnly}
                  onChange={(e) => update(i, { initials: e.target.value })}
                  placeholder="AN"
                  data-component-id={`inp-website-guide-initials-${i}`}
                />
              </div>
              <div className="admin-form-group">
                <label>Role</label>
                <input
                  className="admin-form-input"
                  value={guide.role}
                  maxLength={LIMITS.guideRoleMax}
                  disabled={readOnly}
                  onChange={(e) => update(i, { role: e.target.value })}
                  placeholder="Lead safari guide"
                  data-component-id={`inp-website-guide-role-${i}`}
                />
              </div>
              <div className="admin-form-group">
                <label>Years</label>
                <input
                  className="admin-form-input"
                  value={guide.years}
                  maxLength={LIMITS.guideYearsMax}
                  disabled={readOnly}
                  onChange={(e) => update(i, { years: e.target.value })}
                  placeholder="12 years guiding"
                  data-component-id={`inp-website-guide-years-${i}`}
                />
              </div>
            </div>

            <div className="admin-form-group">
              <label>
                Quote <span className="ws-count">{guide.quote.length}/{LIMITS.guideQuoteMax}</span>
              </label>
              <textarea
                className="admin-form-textarea"
                value={guide.quote}
                maxLength={LIMITS.guideQuoteMax}
                disabled={readOnly}
                rows={2}
                onChange={(e) => update(i, { quote: e.target.value })}
                data-component-id={`inp-website-guide-quote-${i}`}
              />
            </div>
          </div>
        ))}
      </div>

      <button
        className="admin-btn-ghost"
        type="button"
        onClick={add}
        disabled={readOnly}
        data-component-id="btn-website-guide-add"
      >
        + Add guide
      </button>
    </section>
  );
}
