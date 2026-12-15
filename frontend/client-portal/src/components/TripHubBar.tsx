/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Floating 4-tile Trip Hub Switcher + Hero Glass Share Button + Dynamic-Island
 * style micro-toast (inspired by @heyyashd's Santorini Escape motion UX).
 * Zero runtime animation libraries; purely GPU-composited CSS + clean SVGs.
 */

import { useEffect, useState } from "react";
import type { ReactElement } from "react";

export type TripHubTabId = "readiness" | "itinerary" | "journal" | "photos" | "map";

export type TripHubTabItem = {
  id: TripHubTabId;
  label: string;
  badge?: number | null;
  dot?: boolean;
};

type TripHubBarProps = {
  tabs: TripHubTabItem[];
  activeTab: TripHubTabId;
  onSelect: (tabId: TripHubTabId) => void;
  ariaLabel?: string;
};

function TabIcon({ id }: { id: TripHubTabId }): ReactElement {
  if (id === "readiness") {
    return (
      <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.1" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z" />
        <path d="m9 12 2 2 4-4" />
      </svg>
    );
  }
  if (id === "itinerary") {
    return (
      <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.1" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <rect x="3" y="4" width="18" height="18" rx="3" />
        <line x1="16" y1="2" x2="16" y2="6" />
        <line x1="8" y1="2" x2="8" y2="6" />
        <line x1="3" y1="10" x2="21" y2="10" />
      </svg>
    );
  }
  if (id === "journal") {
    return (
      <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.1" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20" />
        <path d="M6.5 2H20v20H6.5A2.5 2.5 0 0 1 4 19.5v-15A2.5 2.5 0 0 1 6.5 2z" />
      </svg>
    );
  }
  if (id === "photos") {
    return (
      <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.1" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <rect x="3" y="3" width="18" height="18" rx="3" />
        <circle cx="8.5" cy="8.5" r="1.5" />
        <path d="m21 15-5-5L5 21" />
      </svg>
    );
  }
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.1" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <polygon points="1 6 1 22 8 18 16 22 23 18 23 2 16 6 8 2 1 6" />
      <line x1="8" y1="2" x2="8" y2="18" />
      <line x1="16" y1="6" x2="16" y2="22" />
    </svg>
  );
}

export function TripHubBar({
  tabs,
  activeTab,
  onSelect,
  ariaLabel = "Safari trip sections",
}: TripHubBarProps): ReactElement {
  return (
    <nav className="trip-hub-bar" role="tablist" aria-label={ariaLabel} data-component-id="trip-hub-bar">
      {tabs.map((tab) => {
        const isActive = tab.id === activeTab;
        return (
          <button
            key={tab.id}
            type="button"
            role="tab"
            aria-selected={isActive}
            data-component-id={`trip-hub-tab-${tab.id}`}
            className={`trip-hub-tab ${isActive ? "active" : ""}`}
            onClick={() => onSelect(tab.id)}
          >
            <TabIcon id={tab.id} />
            <span>{tab.label}</span>
            {typeof tab.badge === "number" && tab.badge > 0 && (
              <span className="trip-hub-badge" aria-label={`${tab.badge} items`}>
                {tab.badge}
              </span>
            )}
            {tab.dot && !(typeof tab.badge === "number" && tab.badge > 0) && (
              <span className="trip-hub-dot" aria-hidden="true" />
            )}
          </button>
        );
      })}
    </nav>
  );
}

type HeroShareButtonProps = {
  shareTitle?: string;
  onCopied: (message: string) => void;
};

export function HeroShareButton({
  shareTitle = "My Big Ten Safaris Trip",
  onCopied,
}: HeroShareButtonProps): ReactElement {
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    if (!copied) return;
    const t = window.setTimeout(() => setCopied(false), 2200);
    return () => window.clearTimeout(t);
  }, [copied]);

  async function handleShare(): Promise<void> {
    if (typeof window === "undefined") return;
    const url = window.location.href;
    let didShareOrCopy = false;
    try {
      if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
        await navigator.clipboard.writeText(url);
        didShareOrCopy = true;
      } else if (typeof navigator.share === "function") {
        await navigator.share({ title: shareTitle, url });
        didShareOrCopy = true;
      }
    } catch {
      // Fall back to prompt-less copy confirmation if clipboard blocked
    }
    setCopied(true);
    onCopied(didShareOrCopy ? "Trip link copied" : "Link ready to share");
  }

  return (
    <div className="trip-hero-actions">
      <button
        type="button"
        className={`trip-hero-icon-btn ${copied ? "copied" : ""}`}
        aria-label={copied ? "Trip link copied" : "Copy shareable trip link"}
        title={copied ? "Trip link copied" : "Share trip link"}
        data-component-id="btn-hero-share-trip"
        onClick={() => void handleShare()}
      >
        {copied ? (
          <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
            <polyline points="20 6 9 17 4 12" />
          </svg>
        ) : (
          <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.1" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
            <path d="M4 12v8a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-8" />
            <polyline points="16 6 12 2 8 6" />
            <line x1="12" y1="2" x2="12" y2="15" />
          </svg>
        )}
      </button>
    </div>
  );
}

export function DynamicIslandToast({ message }: { message: string | null }): ReactElement | null {
  if (!message) return null;
  return (
    <div className="dynamic-island-toast-wrap" role="status" aria-live="polite">
      <div className="dynamic-island-toast" data-component-id="dynamic-island-toast">
        <span className="dynamic-island-check" aria-hidden="true">
          <svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="3.2" strokeLinecap="round" strokeLinejoin="round">
            <polyline points="20 6 9 17 4 12" />
          </svg>
        </span>
        <span>{message}</span>
      </div>
    </div>
  );
}
