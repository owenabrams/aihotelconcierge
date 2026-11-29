/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Responsive onboarding hub for INQUIRY_RECEIVED / QUALIFYING. Renders a
 * balanced 2-column desktop workspace (matched safari cards + trip blueprint &
 * wishlist) alongside quick access to Zuri chat, so guests are never trapped in
 * an empty box behind the drawer.
 */

import type { ReactElement } from "react";

import type { CaseEventRecord, PackageMatchSummary, SafariCase } from "../types";
import { NotificationBell } from "./NotificationBell";
import { PackageCompare } from "./PackageCompare";
import { Stepper } from "./Stepper";
import { WishListPanel } from "./WishListPanel";

type JourneyViewProps = {
  safariCase: SafariCase;
  events?: CaseEventRecord[];
  companyName?: string;
  streaming?: boolean;
  onOpenChat?: () => void;
  onOpenProposal?: () => void;
  onPickPackage?: (packageName: string) => void;
  onRequestProposal?: (match: PackageMatchSummary) => void;
};

const QUICK_IDEAS = [
  "Mountain gorilla trekking in Bwindi for 2 in July",
  "Serengeti & Ngorongoro wildlife safari in August",
  "Kenya Masai Mara big cats & luxury tented camps",
];

export function JourneyView({
  safariCase,
  events = [],
  companyName = "Big Ten Safaris",
  streaming = false,
  onOpenChat,
  onOpenProposal,
  onPickPackage,
  onRequestProposal,
}: JourneyViewProps): ReactElement {
  const matches = safariCase.latest_matches ?? [];
  const prefs = safariCase.preferences;
  const wishlist = safariCase.wishlist ?? [];

  return (
    <div className="phone journeypage">
      <header className="appbar">
        <div className="logo" aria-hidden="true">
          <svg width="20" height="20" viewBox="0 0 24 24" fill="none">
            <path d="M4 18c2-6 6-9 8-9s6 3 8 9" stroke="#2E4229" strokeWidth="2" strokeLinecap="round" />
            <circle cx="12" cy="6.5" r="2.5" fill="#2E4229" />
          </svg>
        </div>
        <div>
          <h1 className="serif">{companyName}</h1>
          <div className="sub">Your safari concierge</div>
        </div>
        <span className="status">
          <span className="dot-live" /> Concierge online
        </span>
        <NotificationBell events={events} />
      </header>

      <Stepper currentStep={safariCase.current_step} />

      <main className="journey-main" aria-label="Your safari journey">
        <div className="journey-grid">
          <div className="journey-col-primary">
            <section className="welcome">
              <div className="journey-welcome-head">
                <div>
                  <h2 className="serif">
                    Welcome{safariCase.client.name ? `, ${safariCase.client.name}` : ""}!
                  </h2>
                  <p>
                    I&apos;m Zuri, your safari concierge. Share your travel month, budget, or must-see wildlife and
                    pick any matched itinerary below to request your custom proposal.
                  </p>
                </div>
                {onOpenChat && (
                  <button
                    type="button"
                    className="btn-journey-chat"
                    onClick={onOpenChat}
                    data-component-id="btn-journey-open-zuri"
                  >
                    {matches.length > 0 ? "Continue Chat with Zuri" : "Chat with Zuri"}
                  </button>
                )}
              </div>
              <svg className="acacia" width="110" height="80" viewBox="0 0 110 80" fill="none" aria-hidden="true">
                <ellipse cx="60" cy="22" rx="45" ry="14" fill="#F6EFDF" />
                <path d="M60 34 L55 78 M60 34 L72 76 M60 34 L44 70" stroke="#F6EFDF" strokeWidth="3" />
              </svg>
            </section>

            {matches.length > 0 ? (
              <section className="journey-matches-card" aria-label="Recommended itineraries">
                <PackageCompare
                  matches={matches}
                  disabled={streaming}
                  proposedPackageId={safariCase.latest_proposal?.package_id ?? null}
                  onViewProposal={onOpenProposal}
                  onPick={(name) => onPickPackage?.(name)}
                  onRequestProposal={(match) => onRequestProposal?.(match)}
                />
              </section>
            ) : (
              <section className="journey-ideas-card" aria-label="Quick safari inspirations">
                <h3 className="serif">Need a starting point?</h3>
                <p>Tap an idea to ask Zuri for live availability and transparent USD pricing:</p>
                <div className="journey-idea-chips">
                  {QUICK_IDEAS.map((idea) => (
                    <button
                      key={idea}
                      type="button"
                      className="journey-idea-chip"
                      disabled={streaming}
                      onClick={() => onPickPackage?.(idea)}
                      data-component-id="btn-journey-idea"
                    >
                      {idea}
                    </button>
                  ))}
                </div>
              </section>
            )}
          </div>

          <aside className="journey-col-secondary" aria-label="Captured safari blueprint">
            <section className="journey-blueprint-card">
              <div className="journey-blueprint-head">
                <span className="journey-blueprint-kicker">Your Trip Blueprint</span>
                <span className="journey-stage-pill">
                  {safariCase.current_step === "QUALIFYING" ? "Qualifying" : "Inquiry Started"}
                </span>
              </div>
              <dl className="journey-blueprint-grid">
                <div>
                  <dt>Travelers</dt>
                  <dd>{prefs?.party_size ? `${prefs.party_size} guests` : "Not set yet"}</dd>
                </div>
                <div>
                  <dt>Target Month</dt>
                  <dd>{prefs?.travel_month ? prefs.travel_month.toUpperCase() : "Flexible"}</dd>
                </div>
                <div>
                  <dt>Budget</dt>
                  <dd>{prefs?.budget_usd ? `$${prefs.budget_usd.toLocaleString()} USD` : "Open to options"}</dd>
                </div>
                <div>
                  <dt>Duration</dt>
                  <dd>{prefs?.duration_days ? `${prefs.duration_days} days` : "Flexible"}</dd>
                </div>
              </dl>
              {prefs?.interests && prefs.interests.length > 0 && (
                <div className="journey-interests">
                  {prefs.interests.map((tag) => (
                    <span key={tag} className="journey-interest-tag">
                      {tag}
                    </span>
                  ))}
                </div>
              )}
            </section>

            {wishlist.length > 0 && (
              <div className="journey-wishlist-wrap">
                <WishListPanel items={wishlist} defaultExpanded={true} />
              </div>
            )}
          </aside>
        </div>
      </main>
    </div>
  );
}
