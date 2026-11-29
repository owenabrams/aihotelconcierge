/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Live Floating Sage2 Chip Inspector (for Zuri & Zaabu).
 *
 * Implements the real-time AI perception drawer modelled after the Hotel Sage2
 * stay preferences inspector. Displays extracted trip dimensions, wildlife wishes,
 * and post-trip memoir reflection parameters in sub-150ms speeds with direct
 * outfitter authority and SLA turnaround indicators.
 *
 * Governance:
 *   - Strictly zero raw Unicode emojis (FontAwesome 6 vector glyphs only).
 *   - Airbnb DLS quiet luxury styling: rounded-2xl glassmorphism cards,
 *     high-contrast typography, fluid slide-overs, and WCAG AA contrast.
 */

import { useState } from "react";
import type { ReactElement } from "react";
import type { SafariCase, Sage2ExtractionFrame } from "../types";

export type Sage2ChipInspectorProps = {
  safariCase: SafariCase;
  extraction: Sage2ExtractionFrame | null;
  persona: "zuri" | "zaabu";
  streaming?: boolean;
  defaultExpanded?: boolean;
};

/**
 * Derives the active key-value slots displayed in the inspector,
 * prioritizing real-time streamed Sage2 extractions and falling back
 * gracefully to authoritative case data.
 */
export function deriveSage2Slots(
  safariCase: SafariCase,
  extraction: Sage2ExtractionFrame | null,
  persona: "zuri" | "zaabu",
): Record<string, string> {
  const isZaabu = persona === "zaabu" || safariCase.current_step === "POST_TRIP";
  const slots: Record<string, string> = { ...(extraction?.slots ?? {}) };

  // Fallback initial slots from authoritative SafariCase when chat turn hasn't streamed yet
  if (Object.keys(slots).length === 0) {
    if (isZaabu) {
      if (safariCase.sightings && safariCase.sightings.length > 0) {
        slots["Field Sightings"] = `${safariCase.sightings.length} Logged`;
        const notes = safariCase.sightings.map((s) => s.note).filter(Boolean) as string[];
        if (notes.length > 0) {
          slots["Latest Sighting"] = notes[0].slice(0, 30);
        }
      }
      if (safariCase.memoir_version) {
        slots["Memoir Edition"] = `v${safariCase.memoir_version} Published`;
      }
      if (safariCase.campfire_prompts && safariCase.campfire_prompts.length > 0) {
        slots["Memory Prompts"] = `${safariCase.campfire_prompts.length} Chapters Active`;
      }
    } else {
      const prefs = safariCase.preferences;
      if (prefs?.party_size) {
        slots["Party Size"] = `${prefs.party_size} traveler${prefs.party_size > 1 ? "s" : ""}`;
      }
      if (prefs?.travel_month) {
        slots["Target Month"] = prefs.travel_month.toUpperCase();
      }
      if (prefs?.budget_usd) {
        slots["Est. Budget"] = `$${prefs.budget_usd.toLocaleString()} USD`;
      }
      if (prefs?.duration_days) {
        slots["Duration"] = `${prefs.duration_days} Days`;
      }
      if (prefs?.interests && prefs.interests.length > 0) {
        slots["Interests"] = prefs.interests.slice(0, 3).join(", ");
      }
      if (safariCase.wishlist && safariCase.wishlist.length > 0) {
        slots["Wishlist Dreams"] = safariCase.wishlist.slice(0, 2).join(", ");
      }
      if (safariCase.booking?.package_name) {
        slots["Reserved Safari"] = safariCase.booking.package_name;
      } else if (safariCase.latest_matches && safariCase.latest_matches.length > 0) {
        slots["Top Match"] = safariCase.latest_matches[0].name;
      }
    }
  }

  return slots;
}

/**
 * Resolves the governance and SLA authority banner text for the inspector footer.
 */
export function deriveSage2AuthorityLabel(
  extraction: Sage2ExtractionFrame | null,
  isZaabu: boolean,
  requiresApproval: boolean,
): string {
  if (extraction?.authority_label) return extraction.authority_label;
  if (isZaabu) return "Keepsake Story Engine: Instant Sync";
  if (requiresApproval) return "Bespoke VIP Charter: Specialist Review Required";
  return "Direct Outfitter Match: Instant Confirmation";
}

export function Sage2ChipInspector({
  safariCase,
  extraction,
  persona,
  streaming = false,
  defaultExpanded = false,
}: Sage2ChipInspectorProps): ReactElement {
  const [expanded, setExpanded] = useState(defaultExpanded);

  const isZaabu = persona === "zaabu" || safariCase.current_step === "POST_TRIP";
  const latencyMs = extraction?.latency_ms ?? 120;
  const requiresApproval = extraction?.requires_approval ?? false;

  const slots = deriveSage2Slots(safariCase, extraction, persona);
  const slotKeys = Object.keys(slots);
  const slotCount = slotKeys.length;
  const missingFields = extraction?.missing_fields ?? [];
  const jevIntentLabel = extraction?.jev_intent
    ? extraction.jev_intent.replace(/_/g, " ").replace(/\b\w/g, (ch) => ch.toUpperCase())
    : null;
  const policyLabel =
    extraction?.policy_envelope && extraction.policy_envelope !== "within_ai_envelope"
      ? extraction.policy_envelope.replace(/_/g, " ")
      : null;

  const authorityLabel = deriveSage2AuthorityLabel(extraction, isZaabu, requiresApproval);

  return (
    <aside
      className="sage2-inspector"
      aria-label="Live Sage2 Preferences Inspector"
      data-component-id="panel-sage2-inspector"
    >
      {/* Collapsed Pill Button */}
      <div className="sage2-pill-row">
        <button
          type="button"
          className="sage2-pill-btn"
          onClick={() => setExpanded((v) => !v)}
          aria-expanded={expanded}
          aria-controls="sage2-inspector-body"
          data-component-id="btn-sage2-toggle"
        >
          <span className="sage2-pill-icon" aria-hidden="true">
            {isZaabu ? (
              <i className="fa-solid fa-fire-flame-curved" style={{ color: "#E07A5F" }} />
            ) : (
              <i className="fa-solid fa-compass" style={{ color: "#C08A2D" }} />
            )}
          </span>
          <span className="sage2-pill-title">
            {isZaabu ? "Campfire Reflection" : "Safari Preferences"}
          </span>
          <span className={`sage2-badge-count ${slotCount > 0 ? "has-slots" : "empty"}`}>
            {slotCount}
          </span>
          <span className="sage2-latency-tag">
            <i className="fa-solid fa-bolt" aria-hidden="true" />
            <span>{latencyMs}ms</span>
          </span>
          <i
            className={`fa-solid fa-chevron-${expanded ? "up" : "down"} sage2-chevron`}
            aria-hidden="true"
          />
        </button>
      </div>

      {/* Expanded Floating Perception Card */}
      {expanded && (
        <div id="sage2-inspector-body" className="sage2-card">
          <div className="sage2-card-header">
            <div className="sage2-header-meta">
              <span className="sage2-eyebrow">
                {isZaabu ? "Zaabu Sage2 + Jev Memory Engine" : "Zuri Sage2 + Jev Coprocessor"}
              </span>
              <h4 className="sage2-heading">
                {isZaabu ? "Live Reflection Insights" : "Extracted Trip Blueprint"}
              </h4>
            </div>
            <div className="sage2-header-badges">
              {jevIntentLabel && (
                <span className="sage2-jev-intent-pill" data-component-id="badge-jev-intent">
                  {jevIntentLabel}
                </span>
              )}
              {streaming && (
                <span className="sage2-live-pulse" title="Streaming real-time AI perception">
                  <span className="sage2-pulse-dot" />
                  <span className="sage2-pulse-text">Syncing</span>
                </span>
              )}
            </div>
          </div>

          <div className="sage2-chips-grid">
            {slotCount === 0 ? (
              <div className="sage2-empty-state">
                <i
                  className={isZaabu ? "fa-solid fa-fire text-amber-500" : "fa-solid fa-compass text-amber-600"}
                  aria-hidden="true"
                />
                <p className="sage2-empty-title">
                  {isZaabu ? "Ready for Campfire Memories" : "Ready to Tailor Your Expedition"}
                </p>
                <p className="sage2-empty-sub">
                  {isZaabu
                    ? "Share your favorite animal sightings, guide highlights, or reflections. Zaabu notes your memories in real time."
                    : "Mention dates, traveler count, budget, or dream wildlife. Zuri extracts your parameters in sub-150ms."}
                </p>
              </div>
            ) : (
              slotKeys.map((key) => (
                <div key={key} className="sage2-chip">
                  <span className="sage2-chip-label">{key}</span>
                  <strong className="sage2-chip-val" title={slots[key]}>
                    {slots[key]}
                  </strong>
                </div>
              ))
            )}
          </div>

          {missingFields.length > 0 && !isZaabu && (
            <div className="sage2-missing-row" data-component-id="sage2-missing-fields">
              <span className="sage2-missing-label">Still helpful for exact proposal:</span>
              {missingFields.map((field) => (
                <span key={field} className="sage2-missing-chip">
                  {field.replace(/_/g, " ")}
                </span>
              ))}
            </div>
          )}

          {/* Authority & Governance SLA Footer */}
          <div className="sage2-footer">
            <div className="sage2-authority">
              <i
                className={
                  requiresApproval
                    ? "fa-solid fa-clock text-amber-600"
                    : "fa-solid fa-shield-halved text-emerald-600"
                }
                aria-hidden="true"
              />
              <span className="sage2-policy-text">
                {authorityLabel}
                {policyLabel ? ` (${policyLabel})` : ""}
              </span>
            </div>
            <div className="sage2-sla">
              {requiresApproval ? (
                <span className="sage2-sla-badge alert">
                  <i className="fa-solid fa-triangle-exclamation mr-1" aria-hidden="true" />
                  15m Turnaround SLA
                </span>
              ) : (
                <span className="sage2-sla-badge instant">
                  <i className="fa-solid fa-check mr-1" aria-hidden="true" />
                  Instant Triage
                </span>
              )}
            </div>
          </div>
        </div>
      )}
    </aside>
  );
}
