/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Top-level admin-portal shell: staff auth gate (Firebase Identity Platform
 * token in localStorage), company context + super-admin selector, sidebar
 * navigation, and the five admin sections. This task lands the scaffold (auth,
 * layout, branding, navigation); the per-section CRUD views are wired in later
 * tasks against the live `/api/admin/*` routes.
 */

import { useEffect, useMemo, useState } from "react";

import {
  ApiError,
  clearToken,
  fetchCompanies,
  fetchCompany,
  fetchMe,
  getStoredCompanySlug,
  getToken,
  setStoredCompanySlug,
  type AdminCompany,
  type Company,
  type StaffMe,
} from "./api";
import { CampfirePrompts } from "./components/CampfirePrompts";
import { ChecklistView } from "./components/ChecklistView";
import { CompanyFaqView } from "./components/CompanyFaq";
import { CompanySettings } from "./components/CompanySettings";
import { DiscountsView } from "./components/DiscountsView";
import { EscalationAgentList } from "./components/EscalationAgentList";
import { Login } from "./components/Login";
import { LodgeList } from "./components/LodgeList";
import { OutfitterList } from "./components/OutfitterList";
import { PackageList } from "./components/PackageList";
import { PointOfInterestList } from "./components/PointOfInterestList";
import { Sidebar, type View } from "./components/Sidebar";
import { StaffList } from "./components/StaffList";
import { Website } from "./components/website/Website";
import { hasPermission } from "@wanderlust/landing/roleCapabilities";

type AuthState = "checking" | "signed-out" | "forbidden" | "signed-in";

// Per-section copy for the scaffold placeholders. The real views replace these.
const SECTION_COPY: Record<View, { title: string; sub: string; blurb: string }> = {
  packages: {
    title: "Packages",
    sub: "Build and curate the safari catalogue your coordinators sell from",
    blurb: "The packages catalogue editor lands here — list, create, edit and archive safari packages against /api/admin/packages.",
  },
  lodges: {
    title: "Lodges",
    sub: "Manage your lodge network and monthly availability windows",
    blurb: "Lodge management and per-month availability editing lands here against /api/admin/lodges and /api/admin/lodges/{id}/availability.",
  },
  "points-of-interest": {
    title: "Points of Interest",
    sub: "Curate map landmarks and dated events travellers see on their trip map",
    blurb: "Point-of-interest management lands here against /api/admin/points-of-interest.",
  },
  checklist: {
    title: "Checklist",
    sub: "Define the pre-departure readiness checklists travellers tick off",
    blurb: "Checklist-definition CRUD lands here against /api/admin/checklist-definitions.",
  },
  campfire: {
    title: "Campfire Prompts",
    sub: "Schedule the post-trip reflection prompts guests receive after their journey",
    blurb: "Campfire prompt-definition CRUD lands here against /api/admin/campfire-prompts.",
  },
  faq: {
    title: "FAQ",
    sub: "Maintain the knowledge base Zuri and the concierge team use to answer client questions",
    blurb: "Per-outfitter FAQ knowledge-base CRUD lands here against /api/admin/faq.",
  },
  discounts: {
    title: "Discounts",
    sub: "Store promo-code and seasonal discount definitions for your packages",
    blurb: "Codes are not yet read or applied by Zuri; proposal discounts follow the company policy and staff approvals.",
  },
  team: {
    title: "Team",
    sub: "Manage who gets notified when a case is escalated",
    blurb: "Escalation recipient management is available here.",
  },
  staff: {
    title: "Staff Accounts",
    sub: "Invite the people who can log into this portal",
    blurb: "Self-serve staff account creation lands here against /api/admin/staff.",
  },
  outfitters: {
    title: "Outfitters",
    sub: "Onboard and manage every outfitter on the platform",
    blurb: "Cross-tenant outfitter management lands here against /api/admin/companies.",
  },
  settings: {
    title: "Settings",
    sub: "Company branding, support contact and booking link",
    blurb: "Company settings editing lands here against /api/admin/company/settings.",
  },
  website: {
    title: "Website",
    sub: "Edit every word and image on your public landing page",
    blurb: "Draft, autosave, preview and publish the Big Ten landing page content.",
  },
};

export default function App() {
  const [authState, setAuthState] = useState<AuthState>("checking");
  const [view, setView] = useState<View>("packages");
  const [me, setMe] = useState<StaffMe | null>(null);
  const [companies, setCompanies] = useState<Company[]>([]);
  // The outfitter whose branding + context the portal is scoped to. Super-admins
  // choose via the selector (slug persisted in localStorage); normal staff are
  // pinned to their token's `company_id`.
  const [selectedSlug, setSelectedSlug] = useState<string | null>(null);
  // Full branding for the selected company (enriched from /api/companies/{slug}).
  const [activeCompany, setActiveCompany] = useState<Company | null>(null);
  const [staffEmail, setStaffEmail] = useState<string | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);

  async function bootstrap() {
    if (!getToken()) {
      setAuthState("signed-out");
      return;
    }
    try {
      // `GET /api/auth/me` is `require_staff`-gated, so a 200 is the access
      // check and yields the principal's company scope in one call. Fetch the
      // company list in parallel to populate branding + the super-admin selector.
      const [meResp, companyList] = await Promise.all([fetchMe(), fetchCompanies()]);
      setMe(meResp);
      setCompanies(companyList);
      setStaffEmail(meResp.email);

      if (meResp.is_super_admin) {
        // Restore a persisted selection only if the company still exists.
        const persisted = getStoredCompanySlug();
        const slug =
          persisted && companyList.some((c) => c.slug === persisted)
            ? persisted
            : companyList[0]?.slug ?? null;
        setSelectedSlug(slug);
      } else {
        // Normal staff: resolve their own company from the list by id.
        const own = meResp.company_id
          ? companyList.find((c) => c.id === meResp.company_id) ?? null
          : null;
        setSelectedSlug(own?.slug ?? null);
      }
      setAuthState("signed-in");
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        clearToken();
        setAuthState("signed-out");
      } else if (err instanceof ApiError && err.status === 403) {
        setAuthState("forbidden");
      } else {
        // Network or 5xx — surface the error inline rather than bouncing to
        // login on a transient failure.
        setLoadError(err instanceof Error ? err.message : "Failed to load admin context");
        setAuthState("signed-in");
      }
    }
  }

  useEffect(() => {
    bootstrap();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Enrich the active company with full branding (logo + booking URL) whenever
  // the selection changes. Falls back to the matching list entry on error so
  // the sidebar always has name + brand color.
  useEffect(() => {
    if (authState !== "signed-in" || !selectedSlug) {
      setActiveCompany(null);
      return;
    }
    let cancelled = false;
    const listEntry = companies.find((c) => c.slug === selectedSlug) ?? null;
    setActiveCompany(listEntry);
    fetchCompany(selectedSlug)
      .then((detail) => {
        if (!cancelled) setActiveCompany(detail);
      })
      .catch(() => {
        // keep the list entry as the branding source of truth
      });
    return () => {
      cancelled = true;
    };
  }, [authState, selectedSlug, companies]);

  const companyName = activeCompany?.name ?? (me?.is_super_admin ? "Wanderlust" : "Wanderlust");
  const brandColor = activeCompany?.brand_color ?? null;
  const subtitle =
    me?.is_super_admin && !selectedSlug ? "Super Admin" : "Admin Console";

  // Browser tab title (Task 19 follow-up): the sidebar brand mark/name are
  // already scoped to the active outfitter, but the static `index.html`
  // <title> was left hardcoded to "Wanderlust — Admin Portal" from before
  // multi-tenancy existed. Keep the tab title in sync with the active
  // outfitter (falling back to the platform name when none is selected).
  useEffect(() => {
    document.title = `${companyName} — ${subtitle}`;
  }, [companyName, subtitle]);

  // Default navigation re-roots the user to the packages list.
  const isSuperAdmin = useMemo(() => me?.is_super_admin ?? false, [me]);
  // The Website module is only shown to staff holding `website:view`.
  const showWebsite = useMemo(
    () => hasPermission(me?.permissions ?? [], "website:view"),
    [me],
  );

  function handleLogout() {
    clearToken();
    setMe(null);
    setCompanies([]);
    setSelectedSlug(null);
    setActiveCompany(null);
    setStaffEmail(null);
    setAuthState("signed-out");
  }

  function handleSelectCompany(slug: string | null) {
    setSelectedSlug(slug);
    setStoredCompanySlug(slug);
  }

  // After CompanySettings saves, refresh the active company so the sidebar
  // brand (name + colour) updates immediately.
  function handleCompanyUpdated(updated: AdminCompany) {
    setActiveCompany(updated);
  }

  if (authState === "checking") {
    return <div className="loading">Checking admin session…</div>;
  }

  if (authState === "signed-out") {
    return <Login onLoggedIn={bootstrap} />;
  }

  if (authState === "forbidden") {
    return (
      <div className="forbidden">
        <h2>Admin access required</h2>
        <p>
          Your account doesn't have the staff role needed for the admin portal.
          Contact a platform administrator if you believe this is an error.
        </p>
        <button className="btn primary" onClick={handleLogout} data-component-id="btn-forbidden-signout">
          Sign out
        </button>
      </div>
    );
  }

  const section = SECTION_COPY[view];

  return (
    <div className="app">
      <Sidebar
        view={view}
        onNavigate={setView}
        companyName={companyName}
        brandColor={brandColor}
        subtitle={subtitle}
        staffEmail={staffEmail}
        onLogout={handleLogout}
        isSuperAdmin={isSuperAdmin}
        companies={companies}
        selectedSlug={selectedSlug}
        onSelectCompany={handleSelectCompany}
        showWebsite={showWebsite}
      />
      <div className="main">
        <header className="topbar">
          <div>
            <h2>{section.title}</h2>
            <div className="sub">{section.sub}</div>
          </div>
          <span className="spacer" />
        </header>
        <div className="content">
          {loadError && <div className="error-banner">{loadError}</div>}
          {view === "packages" && <PackageList />}
          {view === "lodges" && <LodgeList />}
          {view === "points-of-interest" && <PointOfInterestList />}
          {view === "checklist" && <ChecklistView />}
          {view === "campfire" && <CampfirePrompts />}
          {view === "faq" && <CompanyFaqView />}
          {view === "discounts" && <DiscountsView />}
          {view === "team" && <EscalationAgentList companyId={isSuperAdmin ? activeCompany?.id ?? null : null} />}
          {view === "staff" && <StaffList isSuperAdmin={isSuperAdmin} />}
          {view === "outfitters" && <OutfitterList />}
          {view === "website" && me && <Website permissions={me.permissions} />}
          {view === "settings" && (
            <CompanySettings
              activeCompany={activeCompany}
              onCompanyUpdated={handleCompanyUpdated}
              isSuperAdmin={isSuperAdmin}
              runtimeCompanyId={isSuperAdmin ? activeCompany?.id ?? null : null}
            />
          )}
        </div>
      </div>
    </div>
  );
}
