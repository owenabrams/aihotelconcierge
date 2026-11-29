/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Wanderlust outfitter picker (plan §Phase C Task 18). Shown by `App` when
 * there is no case context AND no stored company slug — i.e. a fresh visitor
 * landing on the client portal. Renders the "Welcome to Wanderlust" hero,
 * a gold tribal-pattern divider, and an Airbnb-style card list of the active
 * companies returned by `GET /api/companies`. Selecting a card highlights it
 * with a purple accent ring; the sticky "Continue" CTA calls `onSelect` with
 * the chosen company (App persists the slug to localStorage and fetches full
 * branding via `GET /api/companies/{slug}`).
 *
 * Styling uses the shared Wanderlust CSS tokens (`--brand-purple`,
 * `--brand-gold`, `--brand-cream`, …) imported globally in main.tsx (Task 17),
 * scoped under `cp-` prefixed classes so it never collides with the portal's
 * existing layout CSS. The richer card fields (tagline, region chips, star
 * rating) come straight from the API and render only when present — they are
 * never fabricated, per the codebase's honest-UI contract.
 */

import { useEffect, useState } from "react";
import type { CSSProperties, ReactElement } from "react";

import { listCompanies } from "../api";
import type { Company } from "../api";

type CompanyPickerProps = {
  /** Called with the chosen company when the visitor clicks "Continue". App
   *  owns persistence (slug → localStorage) and the branding fetch. */
  onSelect: (company: Company) => void;
  /** Set when the visitor followed a shareable per-outfitter link
   *  (`?outfitter=<slug>`) that failed to resolve (invalid/inactive slug or
   *  a transient fetch error) — shown as a banner above the outfitter list
   *  so the visitor understands why they landed on the generic picker
   *  instead of straight on the linked outfitter. */
  linkError?: string | null;
};

/** A 5-star row tinted gold: `floor(rating)` full stars, a half-opacity star
 *  for the fractional part (≥ .25), and faint stars for the remainder. */
function Stars({ rating }: { rating: number }): ReactElement {
  const full = Math.floor(rating);
  const hasPartial = rating - full >= 0.25;
  return (
    <span className="cp-stars" aria-hidden="true">
      {[0, 1, 2, 3, 4].map((i) => {
        const opacity = i < full ? 1 : i === full && hasPartial ? 0.5 : 0.3;
        return (
          <svg key={i} viewBox="0 0 24 24" style={{ opacity }}>
            <path d="M12 2.4 14.6 8.8 21.6 9.4 16.3 14 18 20.9 12 17.1 6 20.9 7.7 14 2.4 9.4 9.4 8.8Z" fill="currentColor" />
          </svg>
        );
      })}
    </span>
  );
}

/** Angular African-motif logo mark — a layered triangle "peak/horn" shape,
 *  tinted by the company's brand color. A deterministic fallback mark so every
 *  outfitter has a logo even before a real `logo_artifact_id` is wired in. */
function OutfitterMark(): ReactElement {
  return (
    <svg viewBox="0 0 24 24" aria-hidden="true">
      <path d="M3 20 12 3 21 20Z" fill="var(--brand-cream)" />
      <path d="M8.4 20 12 9.6 15.6 20Z" fill="var(--brand-gold)" />
    </svg>
  );
}

type OutfitterCardProps = {
  company: Company;
  selected: boolean;
  onSelect: () => void;
};

function OutfitterCard({ company, selected, onSelect }: OutfitterCardProps): ReactElement {
  const brandColor = company.brand_color ?? "var(--brand-purple)";
  // Logo background: a gradient from the brand color toward a darker shade so
  // the angular mark reads on any brand color the admin sets.
  const logoStyle: CSSProperties = {
    background: `linear-gradient(150deg, ${brandColor}, var(--brand-purple))`,
  };
  const regions = company.regions ?? [];
  const ariaRegions = regions.length ? `, regions ${regions.join(" ")}` : "";
  const ariaRating = company.rating != null ? `, ${company.rating} stars${company.review_count ? ` from ${company.review_count} reviews` : ""}` : "";
  return (
    <button
      type="button"
      className={`cp-outfitter${selected ? " selected" : ""}`}
      onClick={onSelect}
      aria-pressed={selected}
      aria-label={`${company.name}${ariaRating}${ariaRegions}${selected ? " — selected" : ""}`}
      data-component-id={`outfitter-${company.slug}`}
      style={{ "--cp-brand": brandColor } as CSSProperties}
    >
      <span className="cp-check" aria-hidden="true">
        <svg width="13" height="13" viewBox="0 0 24 24" fill="none">
          <path d="m5 12.5 4.5 4.5L19 7.5" stroke="#fff" strokeWidth="3.2" strokeLinecap="round" strokeLinejoin="round" />
        </svg>
      </span>
      <div className="cp-otop">
        <span className="cp-logo" role="img" aria-label={`${company.name} logo`} style={logoStyle}>
          {company.logo_url ? (
            <img className="cp-logo-img" src={company.logo_url} alt="" />
          ) : (
            <OutfitterMark />
          )}
        </span>
        <div className="cp-oinfo">
          <div className="cp-oname">{company.name}</div>
          {company.tagline && <div className="cp-otag">{company.tagline}</div>}
          {company.rating != null && (
            <div className="cp-rating">
              <Stars rating={company.rating} />
              <span className="cp-num">{company.rating.toFixed(1)}</span>
              {company.review_count != null && <span className="cp-rev">({company.review_count} reviews)</span>}
            </div>
          )}
        </div>
      </div>
      {regions.length > 0 && (
        <div className="cp-chips">
          {regions.map((r) => (
            <span key={r} className="cp-chip">
              <i className="cp-d" aria-hidden="true" />
              {r}
            </span>
          ))}
        </div>
      )}
    </button>
  );
}

export function CompanyPicker({ onSelect, linkError }: CompanyPickerProps): ReactElement {
  const [companies, setCompanies] = useState<Company[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [selectedSlug, setSelectedSlug] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    listCompanies()
      .then(({ companies }) => {
        if (!cancelled) setCompanies(companies);
      })
      .catch((err: unknown) => {
        if (!cancelled) setError(err instanceof Error ? err.message : "Could not load outfitters.");
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const selected = companies.find((c) => c.slug === selectedSlug) ?? null;
  const countLabel = `${companies.length} vetted outfitter${companies.length === 1 ? "" : "s"}`;

  function handleContinue(): void {
    if (selected) onSelect(selected);
  }

  return (
    <div className="phone cp-phone">
      {/* brand bar */}
      <div className="cp-brandbar">
        <div className="cp-brand">
          <span className="cp-mark" aria-hidden="true">
            <svg width="26" height="26" viewBox="0 0 24 24" fill="none">
              <path d="M12 2 L14.4 9.6 L22 12 L14.4 14.4 L12 22 L9.6 14.4 L2 12 L9.6 9.6 Z" fill="currentColor" />
            </svg>
          </span>
          <span className="cp-brandname">Wanderlust</span>
        </div>
      </div>

      {/* hero */}
      <section className="cp-hero">
        <div className="cp-kicker">African safaris, crafted</div>
        <h1 className="serif cp-herotitle">Welcome to Wanderlust</h1>
        <p className="cp-herolede">
          Choose the outfitter who&apos;ll shape your journey. Each is vetted and locally owned — and paired with your
          personal safari concierge.
        </p>
      </section>

      {/* tribal divider */}
      <div className="cp-tribal" aria-hidden="true">
        <svg preserveAspectRatio="none">
          <defs>
            <pattern id="cp-tribal-pattern" width="44" height="22" patternUnits="userSpaceOnUse">
              <path d="M0 16 L11 6 L22 16 L33 6 L44 16" fill="none" stroke="var(--brand-gold)" strokeWidth="1.1" />
              <path
                d="M11 6 l2.6 3.4 l-2.6 3.4 l-2.6-3.4 z M33 6 l2.6 3.4 l-2.6 3.4 l-2.6-3.4 z"
                fill="var(--brand-gold)"
              />
              <circle cx="22" cy="16" r="1.5" fill="var(--brand-purple)" />
            </pattern>
          </defs>
          <rect width="100%" height="22" fill="url(#cp-tribal-pattern)" />
        </svg>
      </div>

      {/* section label */}
      <div className="cp-seclabel">
        <h2 className="serif">Choose your outfitter</h2>
        <span>{countLabel}</span>
      </div>

      {linkError && (
        <div className="cp-link-error" role="alert" data-component-id="notice-outfitter-link-error">
          {linkError}
        </div>
      )}

      {/* outfitter list */}
      <div className="cp-list">
        {loading && <div className="cp-empty">Loading outfitters…</div>}
        {error && <div className="cp-empty cp-error">{error}</div>}
        {!loading && !error && companies.length === 0 && (
          <div className="cp-empty">No outfitters available right now. Please check back soon.</div>
        )}
        {companies.map((c) => (
          <OutfitterCard
            key={c.slug}
            company={c}
            selected={c.slug === selectedSlug}
            onSelect={() => setSelectedSlug(c.slug)}
          />
        ))}
      </div>

      {/* sticky continue CTA */}
      <div className="cp-ctabar">
        <span className="cp-ctahint">Nothing is booked yet</span>
        <button
          type="button"
          className="cp-cta"
          onClick={handleContinue}
          disabled={!selected}
          data-component-id="btn-continue-outfitter"
          aria-label={selected ? `Continue to ${selected.name}` : "Choose an outfitter"}
        >
          {selected ? `Continue to ${selected.name}` : "Choose an outfitter"}
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round">
            <path d="m9 5 7 7-7 7" />
          </svg>
        </button>
      </div>
    </div>
  );
}
