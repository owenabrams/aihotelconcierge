/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Top-level ops-portal shell: staff auth gate (dev-token or Identity
 * Platform ID token via /api/auth/session), sidebar navigation, and the
 * three views (pipeline board, case detail, escalation inbox). Every view
 * fetches its own state from the server and refetches after mutations —
 * no optimistic client state, per the honest-UI contract.
 */

import { useEffect, useMemo, useState } from "react";

import {
  ApiError,
  clearSession,
  fetchMe,
  getSelectedCompanyId,
  getStaffEmail,
  getToken,
  listCases,
  listCompanies,
  setSelectedCompanyId,
  type CompanyInfo,
  type StaffMe,
} from "./api";
import { CaseDetail } from "./components/CaseDetail";
import { EscalationInbox } from "./components/EscalationInbox";
import { Forbidden } from "./components/Forbidden";
import { Login } from "./components/Login";
import { PipelineBoard } from "./components/PipelineBoard";
import { SettingsView } from "./components/SettingsView";
import { Sidebar } from "./components/Sidebar";
import type { View } from "./components/Sidebar";

type AuthState = "checking" | "signed-out" | "forbidden" | "signed-in";

export default function App() {
  const [authState, setAuthState] = useState<AuthState>("checking");
  const [view, setView] = useState<View>("pipeline");
  const [selectedCaseId, setSelectedCaseId] = useState<string | null>(null);
  const [openEscalationCount, setOpenEscalationCount] = useState(0);
  const [staffEmail, setStaffEmail] = useState<string | null>(getStaffEmail());

  // Staff identity + company context (Task 19). `me` drives sidebar branding
  // and the super-admin selector; `companies` populates that selector.
  const [me, setMe] = useState<StaffMe | null>(null);
  const [companies, setCompanies] = useState<CompanyInfo[]>([]);
  // Super-admin's chosen outfitter scope (`null` = "All companies"). Persisted
  // in localStorage so a refresh keeps the scope. Normal staff never set this.
  const [selectedCompanyId, setSelectedCompanyIdState] = useState<string | null>(null);

  // Resolve the company whose branding the sidebar should show. Super-admins
  // use their selection (null falls back to a platform-wide label); normal
  // staff are pinned to their principal's `company_id` (the server already
  // scopes their cases, Task 15). Legacy staff (no company_id) get defaults.
  const activeCompany = useMemo<CompanyInfo | null>(() => {
    if (me?.is_super_admin) {
      return selectedCompanyId ? companies.find((c) => c.id === selectedCompanyId) ?? null : null;
    }
    if (me?.company_id) return companies.find((c) => c.id === me.company_id) ?? null;
    return null;
  }, [me, selectedCompanyId, companies]);

  const companyName = activeCompany?.name ?? (me?.is_super_admin ? "All Outfitters" : "Safari Ops");
  const brandColor = activeCompany?.brand_color ?? null;
  const subtitle = me?.is_super_admin && !activeCompany ? "Super Admin" : "Sales & Ops Portal";

  // Browser tab title (Task 19 follow-up): the sidebar brand mark/name are
  // already scoped to the active outfitter, but the static `index.html`
  // <title> was left hardcoded to "Kambe Safaris" from before multi-tenancy
  // existed. Keep the tab title in sync with whatever outfitter is active
  // (or the super-admin default) instead of showing a stale brand.
  useEffect(() => {
    document.title = `${companyName} — ${subtitle}`;
  }, [companyName, subtitle]);

  // Super-admin only: the client-side company filter handed to PipelineBoard.
  // Normal staff pass `null` (the server already filters by their company_id).
  const pipelineCompanyId = me?.is_super_admin ? selectedCompanyId : null;
  const pipelineCompanyName = activeCompany?.name ?? null;

  async function loadCompanyContext(meResp: StaffMe) {
    let companyList: CompanyInfo[] = [];
    try {
      companyList = (await listCompanies()).companies;
      setCompanies(companyList);
    } catch {
      // Public companies endpoint unavailable — branding falls back to the
      // default labels above; the selector (super-admin) stays empty.
    }

    if (meResp.is_super_admin) {
      // Restore a persisted selection only if the company still exists.
      const persisted = getSelectedCompanyId();
      setSelectedCompanyIdState(persisted && companyList.some((c) => c.id === persisted) ? persisted : null);
    } else {
      setSelectedCompanyIdState(null);
    }
  }

  async function verifyStaffAccess() {
    if (!getToken()) {
      setAuthState("signed-out");
      return;
    }
    try {
      // `GET /api/auth/me` is `require_staff`-gated, so a 200 is our staff
      // access check and yields the principal's company scope in one call.
      // We also prime the escalation badge from the case list in parallel.
      const [meResp, casesResp] = await Promise.all([fetchMe(), listCases()]);
      setMe(meResp);
      setOpenEscalationCount(casesResp.cases.filter((c) => c.escalation_blocked).length);
      await loadCompanyContext(meResp);
      setAuthState("signed-in");
    } catch (err) {
      if (err instanceof ApiError && err.status === 403) {
        setAuthState("forbidden");
      } else if (err instanceof ApiError && err.status === 401) {
        clearSession();
        setAuthState("signed-out");
      } else {
        // Network or 5xx — still show signed-in with an inline error inside
        // the view rather than bouncing to login on a transient failure.
        setAuthState("signed-in");
      }
    }
  }

  useEffect(() => {
    verifyStaffAccess();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (authState !== "signed-in") return;
    const interval = setInterval(async () => {
      try {
        const resp = await listCases();
        setOpenEscalationCount(resp.cases.filter((c) => c.escalation_blocked).length);
      } catch {
        // best-effort badge refresh only
      }
    }, 30_000);
    return () => clearInterval(interval);
  }, [authState]);

  function handleLogout() {
    clearSession();
    setStaffEmail(null);
    setMe(null);
    setCompanies([]);
    setSelectedCompanyIdState(null);
    setAuthState("signed-out");
  }

  function handleSelectCompany(companyId: string | null) {
    setSelectedCompanyIdState(companyId);
    setSelectedCompanyId(companyId);
  }

  function handleNavigate(nextView: View) {
    setSelectedCaseId(null);
    setView(nextView);
  }

  function handleOpenCase(caseId: string) {
    setSelectedCaseId(caseId);
    setView("case");
  }

  if (authState === "checking") {
    return <div className="loading">Checking staff session…</div>;
  }

  if (authState === "signed-out") {
    return (
      <Login
        authDisabledHint
        onLoggedIn={() => {
          setStaffEmail(getStaffEmail());
          verifyStaffAccess();
        }}
      />
    );
  }

  if (authState === "forbidden") {
    return <Forbidden onSignOut={handleLogout} />;
  }

  return (
    <div className="app">
      <Sidebar
        view={view}
        onNavigate={handleNavigate}
        openEscalationCount={openEscalationCount}
        staffEmail={staffEmail}
        onLogout={handleLogout}
        companyName={companyName}
        brandColor={brandColor}
        subtitle={subtitle}
        isSuperAdmin={me?.is_super_admin ?? false}
        companies={companies}
        selectedCompanyId={selectedCompanyId}
        onSelectCompany={handleSelectCompany}
      />
      {view === "pipeline" && (
        <div className="main">
          <PipelineBoard
            onOpenCase={handleOpenCase}
            companyId={pipelineCompanyId}
            companyName={pipelineCompanyName}
          />
        </div>
      )}
      {view === "escalations" && <EscalationInbox onOpenCase={handleOpenCase} />}
      {view === "settings" && (
        <div className="main">
          <SettingsView onBack={() => handleNavigate("pipeline")} />
        </div>
      )}
      {view === "case" && selectedCaseId && (
        <div className="main">
          <CaseDetail caseId={selectedCaseId} onBack={() => handleNavigate("pipeline")} />
        </div>
      )}
    </div>
  );
}
