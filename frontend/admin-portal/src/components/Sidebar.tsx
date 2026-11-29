/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Admin sidebar — Wanderlust purple rail with the selected outfitter's brand
 * mark (first letter of the company name on its brand color), the
 * catalogue/operations nav items, and a super-admin company selector. Nav is
 * simple state-based routing (the active `view` is held by the parent); each
 * item is a button so it stays keyboard-accessible without pulling in a router.
 */

import type { Company } from "../api";

export type View =
  | "packages"
  | "lodges"
  | "points-of-interest"
  | "checklist"
  | "campfire"
  | "faq"
  | "discounts"
  | "outfitters"
  | "team"
  | "staff"
  | "settings"
  | "website";

interface NavItem {
  view: View;
  label: string;
  icon: string;
  // When true, the item only renders for a super-admin caller (the outfitter
  // roster is a cross-tenant screen — the backend 403s it for company-scoped
  // staff). Omitted/false items render for everyone.
  superAdminOnly?: boolean;
}

const NAV_ITEMS: NavItem[] = [
  { view: "packages", label: "Packages", icon: "📦" },
  { view: "lodges", label: "Lodges", icon: "🏕️" },
  { view: "points-of-interest", label: "Points of Interest", icon: "📍" },
  { view: "checklist", label: "Checklist", icon: "✅" },
  { view: "campfire", label: "Campfire Prompts", icon: "🔥" },
  { view: "faq", label: "FAQ", icon: "❓" },
  { view: "discounts", label: "Discounts", icon: "🏷️" },
  // Team (escalation agents) is visible to every staff member — it's scoped
  // to their own company by the backend, or to a chosen company for a
  // super-admin (mirrors the existing company-scope selector semantics).
  { view: "team", label: "Team", icon: "🧑‍🤝‍🧑" },
  // Staff Accounts is who can log into the portal at all (distinct from
  // "Team", which is just escalation email addresses with no login). Visible
  // to every staff member — company-scoped staff invite into their own
  // company only; the super-admin toggle below only renders for a caller
  // who is already a super-admin.
  { view: "staff", label: "Staff Accounts", icon: "🔑" },
  // Outfitters is the cross-tenant company roster — super-admin only.
  { view: "outfitters", label: "Outfitters", icon: "🏢", superAdminOnly: true },
  { view: "settings", label: "Settings", icon: "⚙️" },
];

interface SidebarProps {
  view: View;
  onNavigate: (view: View) => void;
  // Selected outfitter branding. `companyName` drives the header + brand mark;
  // `brandColor` tints the mark (falling back to the Wanderlust gold token).
  companyName: string;
  brandColor?: string | null;
  subtitle?: string;
  staffEmail: string | null;
  onLogout: () => void;
  // Super-admin company selector (slug-keyed). When `isSuperAdmin` is true the
  // sidebar renders a company dropdown above the nav; switching it updates the
  // parent's selection (which re-brands the shell). `selectedSlug` is `null`
  // for the "All companies" view.
  isSuperAdmin: boolean;
  companies: Company[];
  selectedSlug: string | null;
  onSelectCompany: (slug: string | null) => void;
  // Whether the caller holds `website:view` — reveals the Website nav entry.
  showWebsite: boolean;
}

const DEFAULT_SUBTITLE = "Admin Console";

export function Sidebar({
  view,
  onNavigate,
  companyName,
  brandColor,
  subtitle,
  staffEmail,
  onLogout,
  isSuperAdmin,
  companies,
  selectedSlug,
  onSelectCompany,
  showWebsite,
}: SidebarProps) {
  const initials = (staffEmail || "AD").slice(0, 2).toUpperCase();
  const brandMark = (companyName.trim()[0] || "W").toUpperCase();

  function handleCompanyChange(e: React.ChangeEvent<HTMLSelectElement>) {
    const value = e.target.value;
    onSelectCompany(value || null);
  }

  return (
    <aside className="sidebar" aria-label="Primary">
      <div className="brand">
        <div
          className="brand-mark"
          aria-hidden="true"
          style={brandColor ? { background: brandColor } : undefined}
        >
          {brandMark}
        </div>
        <div className="brand-text">
          <h1>{companyName}</h1>
          <span>{subtitle ?? DEFAULT_SUBTITLE}</span>
        </div>
      </div>

      {isSuperAdmin && (
        <div className="company-scope">
          <label className="company-scope-label" htmlFor="company-scope-select">
            Outfitter
          </label>
          <select
            id="company-scope-select"
            className="company-scope-select"
            value={selectedSlug ?? ""}
            onChange={handleCompanyChange}
            data-component-id="select-company-scope"
          >
            <option value="">All companies</option>
            {companies.map((c) => (
              <option key={c.slug} value={c.slug}>
                {c.name}
              </option>
            ))}
          </select>
        </div>
      )}

      <nav className="nav" aria-label="Main navigation">
        {showWebsite && (
          <>
            <div className="nav-group">Content</div>
            <button
              key="website"
              className={`navlink${view === "website" ? " active" : ""}`}
              onClick={() => onNavigate("website")}
              aria-current={view === "website" ? "page" : undefined}
              data-component-id="nav-website"
            >
              <span className="nav-icon" aria-hidden="true">🌐</span>
              Website
            </button>
          </>
        )}
        <div className="nav-group">Catalogue</div>
        {NAV_ITEMS.filter((item) => !item.superAdminOnly || isSuperAdmin).map((item) => (
          <button
            key={item.view}
            className={`navlink${view === item.view ? " active" : ""}`}
            onClick={() => onNavigate(item.view)}
            aria-current={view === item.view ? "page" : undefined}
            data-component-id={`nav-${item.view}`}
          >
            <span className="nav-icon" aria-hidden="true">{item.icon}</span>
            {item.label}
          </button>
        ))}
      </nav>

      <div className="side-foot">
        <div className="avatar" aria-hidden="true">{initials}</div>
        <div className="side-foot-meta">
          <div className="who">{staffEmail || "Admin"}</div>
          <button className="role" onClick={onLogout} data-component-id="btn-logout">
            Sign out
          </button>
        </div>
      </div>
    </aside>
  );
}
