/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 */

import type { ReactNode } from "react";

import type { CompanyInfo } from "../api";

export type View = "pipeline" | "escalations" | "case" | "settings";

interface SidebarProps {
  view: View;
  onNavigate: (view: View) => void;
  openEscalationCount: number;
  staffEmail: string | null;
  onLogout: () => void;
  // Dynamic company branding (Task 19). Replaces the hardcoded "Kambe
  // Safaris" brand mark/name — the brand mark is the first letter of
  // `companyName`, the name/subtitle render from company data, and
  // `brandColor` tints the mark (falling back to a Wanderlust token).
  companyName: string;
  brandColor?: string | null;
  subtitle?: string;
  // Super-admin company selector (Task 19). When `isSuperAdmin` is true the
  // sidebar renders a company dropdown above the nav; switching it updates the
  // parent's selection (which re-scopes the pipeline). `selectedCompanyId` is
  // `null` for the "All companies" view.
  isSuperAdmin: boolean;
  companies?: CompanyInfo[];
  selectedCompanyId?: string | null;
  onSelectCompany?: (companyId: string | null) => void;
}

const DEFAULT_SUBTITLE = "Sales & Ops Portal";

export function Sidebar({
  view,
  onNavigate,
  openEscalationCount,
  staffEmail,
  onLogout,
  companyName,
  brandColor,
  subtitle,
  isSuperAdmin,
  companies,
  selectedCompanyId,
  onSelectCompany,
}: SidebarProps) {
  const initials = (staffEmail || "ST").slice(0, 2).toUpperCase();
  const brandMark = (companyName.trim()[0] || "S").toUpperCase();

  function handleCompanyChange(e: React.ChangeEvent<HTMLSelectElement>) {
    const value = e.target.value;
    onSelectCompany?.(value || null);
  }

  return (
    <aside className="sidebar">
      <div className="brand">
        <div className="brand-mark" aria-hidden="true" style={brandColor ? { background: brandColor } : undefined}>
          {brandMark}
        </div>
        <div>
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
            value={selectedCompanyId ?? ""}
            onChange={handleCompanyChange}
            data-component-id="select-company-scope"
          >
            <option value="">All companies</option>
            {(companies ?? []).map((c) => (
              <option key={c.id} value={c.id}>
                {c.name}
              </option>
            ))}
          </select>
        </div>
      )}
      <nav className="nav" aria-label="Main navigation">
        <div className="nav-group">Supervise</div>
        <button
          className={`navlink${view === "pipeline" ? " active" : ""}`}
          onClick={() => onNavigate("pipeline")}
          data-component-id="nav-pipeline"
        >
          Pipeline
        </button>
        <button
          className={`navlink${view === "escalations" ? " active" : ""}`}
          onClick={() => onNavigate("escalations")}
          data-component-id="nav-escalations"
        >
          Escalations
          {openEscalationCount > 0 && <span className="count">{openEscalationCount}</span>}
        </button>
        <button
          className={`navlink${view === "settings" ? " active" : ""}`}
          onClick={() => onNavigate("settings")}
          data-component-id="nav-settings"
        >
          ⚙ Settings & Keys
        </button>
      </nav>
      <div className="side-foot">
        <div className="avatar" aria-hidden="true">
          {initials}
        </div>
        <div>
          <div className="who">{staffEmail || "Staff"}</div>
          <button className="role" onClick={onLogout} data-component-id="btn-logout">
            Sign out
          </button>
        </div>
      </div>
    </aside>
  );
}

export function MainShell({ children }: { children: ReactNode }) {
  return <div className="main">{children}</div>;
}
