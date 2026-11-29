/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Guided 3D Journey & Real-Time Animal Tracker Companion Bar for IN_TRIP.
 * Uses native HTML <dialog>.showModal() for the 3-step sharing setup flow,
 * 44px touch targets, high-contrast typography, and zero raw Unicode emojis.
 */

import { useCallback, useEffect, useRef, useState } from "react";
import type { ReactElement } from "react";

import { getTrackerSightings } from "../api";
import { getCurrentPosition } from "../offline/geolocation";
import type {
  LocationSharingScope,
  SafariCase,
  TrackerSightingItem,
} from "../types";

export const SENSITIVE_SPECIES_SLUGS = new Set([
  "rhino",
  "black_rhino",
  "white_rhino",
  "pangolin",
  "mountain_gorilla",
  "gorilla",
]);

export function isSensitiveSpeciesSelection(
  speciesSlugs: string[],
  note?: string | null,
): boolean {
  for (const slug of speciesSlugs) {
    if (SENSITIVE_SPECIES_SLUGS.has(slug.trim().toLowerCase())) {
      return true;
    }
  }
  const lowered = (note ?? "").toLowerCase();
  return /\b(rhino|black rhino|white rhino|pangolin|gorilla|mountain gorilla)\b/.test(
    lowered,
  );
}

export function describeSharingMode(
  enabled: boolean,
  scope?: LocationSharingScope,
): {
  badge: string;
  headline: string;
  detail: string;
  effectiveScope: LocationSharingScope;
} {
  if (!enabled || scope === "private") {
    return {
      badge: "Private",
      headline: "Private Journal & Personal 3D Map",
      detail:
        "Sightings stay in your private journal, personal 3D Safari Map, and post-trip memoir.",
      effectiveScope: "private",
    };
  }
  if (scope === "trackers") {
    return {
      badge: "Live Trackers",
      headline: "Live 3D Journey + Animal Tracker Network",
      detail:
        "Real-time trail shared with your guide, plus anonymized wildlife pins for animal trackers.",
      effectiveScope: "trackers",
    };
  }
  return {
    badge: "Guide Live",
    headline: "Live 3D Journey + Assigned Guide",
    detail:
      "Real-time location & sightings shared directly with your specialist while in the field.",
    effectiveScope: "guide",
  };
}

export function formatRelativeTrackerTime(isoTs: string, nowMs = Date.now()): string {
  const parsed = Date.parse(isoTs);
  if (!Number.isFinite(parsed)) return "Recently";
  const diffSec = Math.max(0, Math.floor((nowMs - parsed) / 1000));
  if (diffSec < 60) return "Just now";
  const mins = Math.floor(diffSec / 60);
  if (mins < 60) return `${mins}m ago`;
  const hrs = Math.floor(mins / 60);
  if (hrs < 24) return `${hrs}h ago`;
  const days = Math.floor(hrs / 24);
  return `${days}d ago`;
}

type LiveJourneyCompanionBarProps = {
  safariCase: SafariCase;
  gpsActive: boolean;
  gpsSampleCount: number;
  gpsStatusText?: string | null;
  externalWizardNonce?: number;
  onUpdateSharing: (enabled: boolean, scope: LocationSharingScope) => Promise<void>;
  onOpen3DMap: () => void;
  onFocusSightingForm: () => void;
  onFocusTrackerPoint?: (item: TrackerSightingItem) => void;
  sharingBusy?: boolean;
};

type WizardStep = 1 | 2 | 3 | "done";

export function LiveJourneyCompanionBar({
  safariCase,
  gpsActive,
  gpsSampleCount,
  gpsStatusText = null,
  externalWizardNonce = 0,
  onUpdateSharing,
  onOpen3DMap,
  onFocusSightingForm,
  onFocusTrackerPoint,
  sharingBusy = false,
}: LiveJourneyCompanionBarProps): ReactElement {
  const sharingEnabled = Boolean(safariCase.location_sharing_enabled);
  const currentScope = safariCase.location_sharing_scope ?? (sharingEnabled ? "guide" : "private");
  const modeSummary = describeSharingMode(sharingEnabled, currentScope);
  const specialistName = safariCase.latest_proposal?.assigned_specialist ?? "your safari team";
  const sightingCount = safariCase.sightings?.length ?? 0;

  const dialogRef = useRef<HTMLDialogElement | null>(null);
  const [wizardOpen, setWizardOpen] = useState(false);
  const [wizardStep, setWizardStep] = useState<WizardStep>(1);
  const [draftScope, setDraftScope] = useState<LocationSharingScope>(
    currentScope === "private" ? "trackers" : currentScope,
  );
  const [gpsCheckState, setGpsCheckState] = useState<
    "idle" | "checking" | "ready" | "unavailable"
  >("idle");
  const [gpsCheckText, setGpsCheckText] = useState<string>(
    "Tap to verify device GPS signal before heading out.",
  );
  const [savingWizard, setSavingWizard] = useState(false);

  const [trackerOpen, setTrackerOpen] = useState(
    () => sharingEnabled && currentScope === "trackers",
  );
  const [trackerItems, setTrackerItems] = useState<TrackerSightingItem[]>([]);
  const [trackerLoading, setTrackerLoading] = useState(false);

  const refreshTrackerFeed = useCallback(async () => {
    setTrackerLoading(true);
    try {
      const resp = await getTrackerSightings(safariCase.id, 72);
      setTrackerItems(resp.sightings ?? []);
    } catch {
      // Offline / network unavailable — preserve last cached tracker list.
    } finally {
      setTrackerLoading(false);
    }
  }, [safariCase.id]);

  useEffect(() => {
    void refreshTrackerFeed();
  }, [refreshTrackerFeed, sightingCount]);

  useEffect(() => {
    const dlg = dialogRef.current;
    if (!dlg) return;
    if (wizardOpen) {
      if (!dlg.open) dlg.showModal();
    } else if (dlg.open) {
      dlg.close();
    }
  }, [wizardOpen]);

  useEffect(() => {
    if (externalWizardNonce > 0) {
      openSetupWizard();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [externalWizardNonce]);

  function openSetupWizard(): void {
    setDraftScope(currentScope === "private" ? "trackers" : currentScope);
    setWizardStep(1);
    setGpsCheckState("idle");
    setGpsCheckText("Optional: verify GPS signal now, or confirm right away.");
    setWizardOpen(true);
  }

  function closeSetupWizard(): void {
    setWizardOpen(false);
  }

  async function handleTestGps(): Promise<void> {
    setGpsCheckState("checking");
    setGpsCheckText("Acquiring satellite fix...");
    try {
      const pos = await getCurrentPosition({ enableHighAccuracy: true, timeout: 6000 });
      const acc = Number.isFinite(pos.accuracy)
        ? `~${Math.round(pos.accuracy)}m accuracy`
        : "signal locked";
      setGpsCheckState("ready");
      setGpsCheckText(`GPS ready (${acc}).`);
    } catch {
      setGpsCheckState("unavailable");
      setGpsCheckText(
        "Browser GPS unavailable or declined — you can still pin sightings from photo EXIF or save private notes.",
      );
    }
  }

  async function handleConfirmWizard(): Promise<void> {
    setSavingWizard(true);
    try {
      await onUpdateSharing(draftScope !== "private", draftScope);
      setWizardStep("done");
      if (draftScope === "trackers") {
        setTrackerOpen(true);
        void refreshTrackerFeed();
      }
    } finally {
      setSavingWizard(false);
    }
  }

  return (
    <section
      className="journey-companion-bar"
      aria-label="3D Safari Map & Animal Tracker Companion"
      data-component-id="live-journey-companion-bar"
    >
      <div className="journey-companion-main">
        <div className="journey-companion-status">
          <div className="journey-companion-badges">
            <span
              className={`journey-scope-pill scope-${modeSummary.effectiveScope}`}
              data-component-id="badge-sharing-scope"
            >
              <span className={`scope-dot ${gpsActive ? "pulse" : ""}`} aria-hidden="true" />
              {modeSummary.badge}
            </span>
            <span className="journey-stat-chip">
              {sightingCount} {sightingCount === 1 ? "sighting" : "sightings"} pinned to 3D Map &amp; Memoir
            </span>
            {gpsSampleCount > 0 && (
              <span className="journey-stat-chip">
                {gpsSampleCount} live GPS points
              </span>
            )}
            {gpsStatusText && (
              <span className="gps-inline-chip" role="status">
                {gpsStatusText}
              </span>
            )}
          </div>
          <h3 className="journey-companion-title">{modeSummary.headline}</h3>
          <p className="journey-companion-sub">
            {modeSummary.detail}
          </p>
        </div>

        <div className="journey-companion-actions">
          <button
            type="button"
            className="btn-companion-primary"
            data-component-id="btn-open-sharing-wizard"
            disabled={sharingBusy}
            onClick={openSetupWizard}
          >
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.1" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
              <path d="M4.9 19.1C1 15.2 1 8.8 4.9 4.9" />
              <path d="M7.8 16.2c-2.3-2.3-2.3-6.1 0-8.5" />
              <circle cx="12" cy="12" r="2" />
              <path d="M16.2 7.8c2.3 2.3 2.3 6.1 0 8.5" />
              <path d="M19.1 4.9C23 8.8 23 15.2 19.1 19.1" />
            </svg>
            {sharingEnabled ? "Sharing Settings" : "Share 3D Trip"}
          </button>
          {sharingEnabled && (
            <button
              type="button"
              className="btn-companion-ghost"
              data-component-id="btn-pause-sharing-private"
              disabled={sharingBusy}
              onClick={() => void onUpdateSharing(false, "private")}
            >
              Switch to Private
            </button>
          )}

          <button
            type="button"
            className="btn-companion-secondary"
            data-component-id="btn-companion-log-sighting"
            onClick={onFocusSightingForm}
          >
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.1" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
              <path d="M12 2a8 8 0 0 0-8 8c0 5 8 12 8 12s8-7 8-12a8 8 0 0 0-8-8Z" />
              <circle cx="12" cy="10" r="2.5" />
            </svg>
            Pin Sighting
          </button>

          <button
            type="button"
            className="btn-companion-secondary"
            data-component-id="btn-companion-open-3d"
            onClick={onOpen3DMap}
          >
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.1" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
              <circle cx="12" cy="12" r="10" />
              <path d="M12 2a14.5 14.5 0 0 0 0 20 14.5 14.5 0 0 0 0-20" />
              <path d="M2 12h20" />
            </svg>
            3D Map &amp; Memoir
          </button>

          <button
            type="button"
            className={`btn-companion-ghost ${trackerOpen ? "open" : ""}`}
            data-component-id="btn-toggle-tracker-feed"
            aria-expanded={trackerOpen}
            onClick={() => {
              const next = !trackerOpen;
              setTrackerOpen(next);
              if (next) void refreshTrackerFeed();
            }}
          >
            Tracker Feed ({trackerItems.length})
          </button>
        </div>
      </div>

      {trackerOpen && (
        <div className="tracker-feed-panel" data-component-id="panel-tracker-sightings">
          <div className="tracker-feed-head">
            <div>
              <strong>Live Animal Tracker Network (Last 72h)</strong>
              <p className="tracker-feed-sub">
                Guest identities remain hidden. Rhino, pangolin, and mountain gorilla coordinates are coarsened to ~11 km conservation sectors.
              </p>
            </div>
            <button
              type="button"
              className="btn-tracker-refresh"
              onClick={() => void refreshTrackerFeed()}
              disabled={trackerLoading}
            >
              {trackerLoading ? "Refreshing..." : "Refresh"}
            </button>
          </div>

          {trackerItems.length === 0 ? (
            <div className="tracker-feed-empty">
              No sightings shared with the tracker network yet. Toggle "Share with Animal Trackers" when pinning a sighting to help conservation teams and fellow scouts.
            </div>
          ) : (
            <div className="tracker-feed-grid">
              {trackerItems.map((item) => (
                <article key={item.id} className="tracker-feed-card">
                  <div className="tracker-card-top">
                    <span className="tracker-species-pill">{item.species_label}</span>
                    <span className="tracker-meta">
                      {item.tracker_handle} &middot; {formatRelativeTrackerTime(item.captured_at)}
                    </span>
                  </div>
                  {item.note && <p className="tracker-card-note">{item.note}</p>}
                  <div className="tracker-card-foot">
                    <span
                      className={`tracker-precision-badge ${
                        item.sensitive_protected ? "protected" : ""
                      }`}
                    >
                      {item.sensitive_protected
                        ? "Protected Conservation Sector"
                        : "Field GPS"}
                    </span>
                    {onFocusTrackerPoint && (
                      <button
                        type="button"
                        className="btn-tracker-focus"
                        onClick={() => onFocusTrackerPoint(item)}
                      >
                        Focus 3D Map
                      </button>
                    )}
                  </div>
                </article>
              ))}
            </div>
          )}
        </div>
      )}

      <dialog
        ref={dialogRef}
        className="journey-setup-dialog"
        aria-labelledby="journey-setup-title"
        {...({ closedby: "any" } as Record<string, string>)}
        onClick={(e) => {
          if (e.target === dialogRef.current) closeSetupWizard();
        }}
        onCancel={(e) => {
          e.preventDefault();
          closeSetupWizard();
        }}
      >
        <div className="journey-setup-head">
          <div>
            <span className="journey-setup-eyebrow">
              {wizardStep === "done" ? "Ready on your 3D Map" : `Step ${wizardStep} of 3`}
            </span>
            <h2 id="journey-setup-title" className="serif">
              Share your live safari journey
            </h2>
          </div>
          <button
            type="button"
            className="btn-dialog-close"
            aria-label="Close setup dialog"
            onClick={closeSetupWizard}
          >
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round">
              <line x1="6" y1="6" x2="18" y2="18" />
              <line x1="18" y1="6" x2="6" y2="18" />
            </svg>
          </button>
        </div>

        {wizardStep === 1 && (
          <div className="journey-setup-body">
            <p className="journey-setup-lead">
              Choose who sees your real-time route and wildlife sightings during this safari. You can switch or turn off sharing any time.
            </p>
            <div className="scope-options-grid" role="radiogroup" aria-label="Sharing visibility level">
              <button
                type="button"
                role="radio"
                aria-checked={draftScope === "private"}
                className={`scope-option-card ${draftScope === "private" ? "selected" : ""}`}
                onClick={() => setDraftScope("private")}
                data-component-id="option-scope-private"
              >
                <span className="scope-card-title">Private 3D Journal &amp; Memoir</span>
                <span className="scope-card-desc">
                  Builds your interactive 3D Safari Map and post-trip Memoir for you alone. Real-time GPS broadcast stays off.
                </span>
              </button>

              <button
                type="button"
                role="radio"
                aria-checked={draftScope === "guide"}
                className={`scope-option-card ${draftScope === "guide" ? "selected" : ""}`}
                onClick={() => setDraftScope("guide")}
                data-component-id="option-scope-guide"
              >
                <span className="scope-card-title">3D Map + {specialistName}</span>
                <span className="scope-card-desc">
                  Shares your live 2-hour rolling trail with your assigned safari team for safety check-ins and seamless lodge handoffs.
                </span>
              </button>

              <button
                type="button"
                role="radio"
                aria-checked={draftScope === "trackers"}
                className={`scope-option-card ${draftScope === "trackers" ? "selected" : ""}`}
                onClick={() => setDraftScope("trackers")}
                data-component-id="option-scope-trackers"
              >
                <span className="scope-card-title">3D Map + Animal Trackers</span>
                <span className="scope-card-desc">
                  Includes your guide team plus anonymized wildlife sighting pins for field trackers (endangered species sector-protected).
                </span>
              </button>
            </div>
            <div className="journey-setup-foot">
              <button type="button" className="btn-companion-ghost" onClick={closeSetupWizard}>
                Cancel
              </button>
              <button
                type="button"
                className="btn-companion-primary"
                onClick={() => setWizardStep(2)}
                data-component-id="btn-wizard-step-1-next"
              >
                Next: GPS &amp; Wildlife Protection
              </button>
            </div>
          </div>
        )}

        {wizardStep === 2 && (
          <div className="journey-setup-body">
            <ul className="journey-privacy-list">
              <li>
                <strong>Foreground 2-hour rolling trail</strong>
                <span>Live GPS checkpoints automatically expire after 2 hours and purge immediately if you switch to Private.</span>
              </li>
              <li>
                <strong>Zero guest identity leakage</strong>
                <span>Tracker pins show only the species, timestamp, and an anonymous scout badge — never your name or email.</span>
              </li>
              <li>
                <strong>Conservation protection built in</strong>
                <span>Rhino, pangolin, and mountain gorilla coordinates are automatically coarsened to an ~11 km sector.</span>
              </li>
            </ul>

            <div className={`gps-verify-box state-${gpsCheckState}`}>
              <span>{gpsCheckText}</span>
              <button
                type="button"
                className="btn-companion-secondary"
                disabled={gpsCheckState === "checking"}
                onClick={() => void handleTestGps()}
              >
                {gpsCheckState === "checking" ? "Checking..." : "Check GPS Signal"}
              </button>
            </div>

            <div className="journey-setup-foot">
              <button
                type="button"
                className="btn-companion-ghost"
                onClick={() => setWizardStep(1)}
              >
                Back
              </button>
              <button
                type="button"
                className="btn-companion-primary"
                onClick={() => setWizardStep(3)}
                data-component-id="btn-wizard-step-2-next"
              >
                Review &amp; Activate
              </button>
            </div>
          </div>
        )}

        {wizardStep === 3 && (
          <div className="journey-setup-body">
            <div className="journey-confirm-summary">
              <div className="confirm-row">
                <span>Selected Mode</span>
                <strong>{describeSharingMode(draftScope !== "private", draftScope).headline}</strong>
              </div>
              <div className="confirm-row">
                <span>3D Map &amp; Memoir Sync</span>
                <strong>Enabled automatically on every sighting you pin</strong>
              </div>
              <div className="confirm-row">
                <span>Tracker Wildlife Broadcast</span>
                <strong>{draftScope === "trackers" ? "On (anonymized + sector-protected)" : "Off"}</strong>
              </div>
            </div>

            <div className="journey-setup-foot">
              <button
                type="button"
                className="btn-companion-ghost"
                onClick={() => setWizardStep(2)}
                disabled={savingWizard}
              >
                Back
              </button>
              <button
                type="button"
                className="btn-companion-primary"
                disabled={savingWizard}
                onClick={() => void handleConfirmWizard()}
                data-component-id="btn-wizard-confirm"
              >
                {savingWizard ? "Saving preference..." : "Confirm & Activate"}
              </button>
            </div>
          </div>
        )}

        {wizardStep === "done" && (
          <div className="journey-setup-body">
            <p className="journey-setup-lead">
              All set. Every photo or note you capture now pins straight to your 3D Safari Map and flows into your post-trip Memoir automatically.
            </p>
            <div className="journey-setup-foot">
              <button
                type="button"
                className="btn-companion-secondary"
                onClick={() => {
                  closeSetupWizard();
                  onOpen3DMap();
                }}
              >
                Preview 3D Map
              </button>
              <button
                type="button"
                className="btn-companion-primary"
                onClick={() => {
                  closeSetupWizard();
                  onFocusSightingForm();
                }}
                data-component-id="btn-wizard-pin-first"
              >
                Pin Your First Sighting
              </button>
            </div>
          </div>
        )}
      </dialog>
    </section>
  );
}
