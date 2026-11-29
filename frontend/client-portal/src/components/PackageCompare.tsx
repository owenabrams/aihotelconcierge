/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Feature 3 — visual multi-option comparison. Renders either a responsive
 * grid (JourneyView) or a compact horizontal rail above the ChatDrawer stage
 * banner (`variant="compact-rail"`). Every card guarantees real East African
 * photography via `resolveCardImageUrl`, displays "Details & Quote" + "Build
 * Proposal", and upgrades the already-proposed card to a glowing "View
 * Proposal" CTA so guests are never confused about what to click next.
 */

import type { ReactElement } from "react";

import { resolveCardImageUrl } from "../lib/safariGraphics";
import type { PackageMatchSummary } from "../types";

type PackageCompareProps = {
  matches: PackageMatchSummary[];
  onPick: (packageName: string) => void;
  onRequestProposal?: (match: PackageMatchSummary) => void;
  onViewProposal?: () => void;
  disabled?: boolean;
  selectedPackageId?: string | null;
  proposedPackageId?: string | null;
  variant?: "grid" | "compact-rail";
  compactCollapsed?: boolean;
  onToggleCompact?: () => void;
};

const TIER_LABEL: Record<string, string> = {
  budget: "Wildcard",
  classic: "Classic",
  luxury: "Luxury",
};

function tierLabel(tier: string): string {
  return TIER_LABEL[tier?.toLowerCase()] ?? tier;
}

export function PackageCompare({
  matches,
  onPick,
  onRequestProposal,
  onViewProposal,
  disabled = false,
  selectedPackageId = null,
  proposedPackageId = null,
  variant = "grid",
  compactCollapsed = false,
  onToggleCompact,
}: PackageCompareProps): ReactElement {
  const isCompact = variant === "compact-rail";

  return (
    <section
      id="pkgcompare-section"
      className={`pkgcompare${isCompact ? " is-compact-rail" : ""}`}
      aria-label="Compare matched safari packages"
      data-component-id="section-package-compare"
    >
      <div className="pkgcompare-head">
        <span className="hintlbl">Tailored catalogue matches ({matches.length})</span>
        <div className="pkgcompare-head-right">
          {disabled && <span className="pkgcompare-busy">Zuri is replying…</span>}
          {isCompact && onToggleCompact && (
            <button
              type="button"
              className="pkgcompare-toggle-btn"
              onClick={onToggleCompact}
              aria-expanded={!compactCollapsed}
              data-component-id="btn-toggle-matches-rail"
            >
              {compactCollapsed ? "Show" : "Hide"}
            </button>
          )}
        </div>
      </div>

      {!compactCollapsed && (
        <div className={isCompact ? "pkgcompare-rail" : "pkgcompare-grid"}>
          {matches.map((match) => {
            const name = match.name ?? match.package_id;
            const isPreliminary = match.discovery_status === "preliminary";
            const isSelected = selectedPackageId === match.package_id;
            const isProposed = !!proposedPackageId && proposedPackageId === match.package_id;
            const thumbUrl = resolveCardImageUrl(match.hero_image_url, match);
            const tierSlug = (match.tier ?? "classic").toLowerCase();

            return (
              <article
                className={`pkgcard tier-${tierSlug}${isSelected ? " is-selected" : ""}${isProposed ? " is-proposed" : ""}`}
                key={match.package_id}
                data-component-id={`card-package-compare-${match.package_id}`}
              >
                <div className={`pkgcard-thumb tier-${tierSlug}`}>
                  <img src={thumbUrl} alt={name} className="pkgcard-thumb-img" loading="lazy" />
                  <div className="pkgcard-thumb-badges">
                    <span className={`pkgcard-tier tier-${tierSlug}`}>
                      {tierLabel(match.tier ?? "")}
                    </span>
                    {isProposed ? (
                      <span className="pkgcard-ready-badge">Proposal Ready</span>
                    ) : (
                      match.country && <span className="pkgcard-country">{match.country}</span>
                    )}
                  </div>
                </div>

                <h4 className="serif">{name}</h4>

                {typeof match.price_usd === "number" && (
                  <p className="pkgcard-price">
                    <strong>${match.price_usd.toLocaleString()} USD</strong>{" "}
                    <span>{match.price_basis === "per_person_sharing" ? "pp" : (match.price_basis ?? "per person")}</span>
                  </p>
                )}

                <p className="pkgcard-meta">
                  {match.duration_days ? `${match.duration_days} days` : "Flexible"}
                  {" · "}
                  {match.lodges_count} {match.lodges_count === 1 ? "lodge" : "lodges"}
                  {!isCompact && match.best_months && match.best_months.length > 0
                    ? ` · Best ${match.best_months.slice(0, 3).map((m) => m.toUpperCase()).join(", ")}`
                    : ""}
                </p>

                {!isCompact && (
                  <>
                    <p className="pkgcard-best">
                      <span className="pkgcard-bestlbl">Best for</span>
                      {match.best_for}
                    </p>
                    {match.includes && match.includes.length > 0 && (
                      <p className="pkgcard-includes">
                        Includes: {match.includes.slice(0, 3).join(", ")}
                      </p>
                    )}
                    {match.reasons && match.reasons.length > 0 && (
                      <p className="pkgcard-reason">{match.reasons[0]}</p>
                    )}
                    {isPreliminary && (
                      <p className="pkgcard-preliminary">
                        {match.preliminary_message ?? "Preliminary itinerary — custom quote & lodge hold available."}
                      </p>
                    )}
                  </>
                )}

                <div className="pkgcard-actions">
                  <button
                    type="button"
                    className="btn-pkg-secondary"
                    data-component-id={`btn-package-compare-${match.package_id}`}
                    aria-label={`Tell me more about ${name}`}
                    disabled={disabled}
                    onClick={() => onPick(name)}
                  >
                    Details &amp; Quote
                  </button>
                  {isProposed && onViewProposal ? (
                    <button
                      type="button"
                      className="btn-pkg-primary btn-proposal-ready-glow"
                      data-component-id={`btn-package-view-proposal-${match.package_id}`}
                      aria-label={`View proposal for ${name}`}
                      onClick={onViewProposal}
                    >
                      View Proposal
                    </button>
                  ) : (
                    <button
                      type="button"
                      className="btn-pkg-primary"
                      data-component-id={`btn-package-propose-${match.package_id}`}
                      aria-label={`Build proposal for ${name}`}
                      disabled={disabled}
                      onClick={() =>
                        onRequestProposal
                          ? onRequestProposal(match)
                          : onPick(`${name} (please generate a formal proposal with exact total price)`)
                      }
                    >
                      {isSelected && disabled ? "Building…" : "Build Proposal"}
                    </button>
                  )}
                </div>
              </article>
            );
          })}
        </div>
      )}
    </section>
  );
}
