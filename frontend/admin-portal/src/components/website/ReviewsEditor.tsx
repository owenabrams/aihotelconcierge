/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Curated reviews editor (name, trip, rating 1–5, quote). The Google sync
 * panel arrives in Phase 3 — this Phase 1 screen only edits the staff-curated
 * `reviews` list; the live `google` snapshot stays read-only (not editable).
 */

import type { LandingReview } from "@wanderlust/landing/schema";

import { LIMITS, emptyReview } from "./websiteForm";

interface ReviewsEditorProps {
  reviews: LandingReview[];
  onChange: (reviews: LandingReview[]) => void;
  readOnly: boolean;
}

export function ReviewsEditor({ reviews, onChange, readOnly }: ReviewsEditorProps) {
  function update(index: number, patch: Partial<LandingReview>) {
    onChange(reviews.map((r, i) => (i === index ? { ...r, ...patch } : r)));
  }

  function remove(index: number) {
    onChange(reviews.filter((_, i) => i !== index));
  }

  function add() {
    onChange([...reviews, emptyReview()]);
  }

  return (
    <section className="ws-editor">
      <div className="ws-editor-head">
        <h3>Reviews</h3>
        <p className="admin-form-hint">
          Staff-curated guest reviews. Google review sync arrives in a later phase.
        </p>
      </div>

      {reviews.length === 0 && (
        <p className="admin-form-hint">No curated reviews yet — add one below.</p>
      )}

      <div className="ws-review-list">
        {reviews.map((review, i) => (
          <div className="ws-review-card" key={review.id}>
            <div className="ws-review-card-head">
              <span className="ws-review-number">Review {i + 1}</span>
              <button
                className="icon-btn-danger"
                type="button"
                onClick={() => remove(i)}
                disabled={readOnly}
                aria-label={`Remove review ${i + 1}`}
                data-component-id={`btn-website-review-remove-${i}`}
              >
                ✕
              </button>
            </div>

            <div className="admin-form-row">
              <div className="admin-form-group">
                <label>Name</label>
                <input
                  className="admin-form-input"
                  value={review.name}
                  maxLength={LIMITS.reviewNameMax}
                  disabled={readOnly}
                  onChange={(e) => update(i, { name: e.target.value })}
                  placeholder="Sarah & James"
                  data-component-id={`inp-website-review-name-${i}`}
                />
              </div>
              <div className="admin-form-group">
                <label>Trip</label>
                <input
                  className="admin-form-input"
                  value={review.trip}
                  maxLength={LIMITS.reviewTripMax}
                  disabled={readOnly}
                  onChange={(e) => update(i, { trip: e.target.value })}
                  placeholder="Uganda — Beyond the Game Drive"
                  data-component-id={`inp-website-review-trip-${i}`}
                />
              </div>
              <div className="admin-form-group">
                <label>
                  Rating <span className="ws-count">{review.rating}/{LIMITS.reviewRatingMax}</span>
                </label>
                <input
                  className="admin-form-input"
                  type="number"
                  min={LIMITS.reviewRatingMin}
                  max={LIMITS.reviewRatingMax}
                  value={review.rating}
                  disabled={readOnly}
                  onChange={(e) =>
                    update(i, { rating: Math.round(Number(e.target.value) || LIMITS.reviewRatingMin) })
                  }
                  data-component-id={`inp-website-review-rating-${i}`}
                />
              </div>
            </div>

            <div className="admin-form-group">
              <label>
                Quote <span className="ws-count">{review.quote.length}/{LIMITS.reviewQuoteMax}</span>
              </label>
              <textarea
                className="admin-form-textarea"
                value={review.quote}
                maxLength={LIMITS.reviewQuoteMax}
                disabled={readOnly}
                rows={2}
                onChange={(e) => update(i, { quote: e.target.value })}
                data-component-id={`inp-website-review-quote-${i}`}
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
        data-component-id="btn-website-review-add"
      >
        + Add review
      </button>
    </section>
  );
}
