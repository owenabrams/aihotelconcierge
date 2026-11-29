/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Thin fetch wrapper around the staff API surface (`app/fast_api_app.py`).
 * Every mutating call returns the authoritative case payload straight from
 * the response body — callers must re-render from that, never assume the
 * mutation succeeded client-side (honest-UI contract, plan §2.9).
 */

import { ApiError, type CaseEvent, type CasePayload, type ConversionMetrics, type OpsPackageOption } from "./types";

const TOKEN_KEY = "safari_ops_token";
const EMAIL_KEY = "safari_ops_email";
const COMPANY_KEY = "safari_ops_selected_company_id";

/** Whether a Firebase Identity Platform API key is configured at build time.
 *  When true, the Login screen authenticates with a real email + password
 *  (industry-standard Identity Platform sign-in) instead of the old
 *  AUTH_DISABLED-only dev-token fallback, mirroring the admin-portal login. */
export function isFirebaseConfigured(): boolean {
  return Boolean(import.meta.env.VITE_FIREBASE_API_KEY);
}

export function getToken(): string | null {
  return localStorage.getItem(TOKEN_KEY);
}

export function getStaffEmail(): string | null {
  return localStorage.getItem(EMAIL_KEY);
}

export function setSession(token: string, email: string | null): void {
  localStorage.setItem(TOKEN_KEY, token);
  if (email) localStorage.setItem(EMAIL_KEY, email);
}

export function clearSession(): void {
  localStorage.removeItem(TOKEN_KEY);
  localStorage.removeItem(EMAIL_KEY);
}

// Super-admin company selection is persisted across reloads so the chosen
// scope survives a page refresh (Task 19). Normal staff never write this.
export function getSelectedCompanyId(): string | null {
  return localStorage.getItem(COMPANY_KEY);
}

export function setSelectedCompanyId(companyId: string | null): void {
  if (companyId) localStorage.setItem(COMPANY_KEY, companyId);
  else localStorage.removeItem(COMPANY_KEY);
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const token = getToken();
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    ...((init?.headers as Record<string, string>) ?? {}),
  };
  if (token) headers["Authorization"] = `Bearer ${token}`;

  const response = await fetch(path, { ...init, headers });
  if (!response.ok) {
    let detail = response.statusText;
    try {
      const body = await response.json();
      detail = body.detail ?? detail;
    } catch {
      // ignore — non-JSON error body
    }
    throw new ApiError(response.status, detail);
  }
  return response.json() as Promise<T>;
}

// -- auth ---------------------------------------------------------------

export async function devAuthSession(devToken: string): Promise<{ email: string | null }> {
  const body = await request<{ status: string; principal: { uid: string; email: string | null } }>(
    "/api/auth/session",
    { method: "POST", body: JSON.stringify({ dev_token: devToken }) },
  );
  return { email: body.principal.email };
}

export async function idTokenAuthSession(idToken: string): Promise<{ email: string | null }> {
  const body = await request<{ status: string; principal: { uid: string; email: string | null } }>(
    "/api/auth/session",
    { method: "POST", body: JSON.stringify({ id_token: idToken }) },
  );
  return { email: body.principal.email };
}

// Firebase Identity Platform error messages -> friendly text (mirrors the
// admin-portal's mapping so both portals show the same wording).
const FIREBASE_ERROR_MESSAGES: Record<string, string> = {
  EMAIL_NOT_FOUND: "No account found for that email.",
  INVALID_PASSWORD: "Incorrect password.",
  USER_DISABLED: "This account has been disabled.",
  EMAIL_EXISTS: "An account already exists for that email.",
  TOO_MANY_ATTEMPTS_TRY_LATER: "Too many attempts. Try again later.",
  INVALID_EMAIL: "That email address is not valid.",
};

/** Sign in with email + password via the Firebase Identity Platform REST API
 *  (`accounts:signInWithPassword`) — the one-click, industry-standard login
 *  path that replaces the old "paste a dev token / paste an ID token"
 *  two-form screen. Returns the fresh ID token to store and send as the
 *  Bearer header. Requires `VITE_FIREBASE_API_KEY` (baked in at build time,
 *  same as the admin portal). */
export async function signInWithPassword(email: string, password: string): Promise<string> {
  const apiKey = import.meta.env.VITE_FIREBASE_API_KEY;
  if (!apiKey) {
    throw new Error("Firebase API key not configured — set VITE_FIREBASE_API_KEY.");
  }
  const response = await fetch(
    `https://identitytoolkit.googleapis.com/v1/accounts:signInWithPassword?key=${encodeURIComponent(apiKey)}`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email, password, returnSecureToken: true }),
    },
  );
  if (!response.ok) {
    let detail = "Sign-in failed. Please check your credentials.";
    try {
      const body = await response.json();
      const code: string | undefined = body?.error?.message;
      if (code) {
        const base = code.split(":")[0];
        detail = FIREBASE_ERROR_MESSAGES[base] ?? code;
      }
    } catch {
      // ignore — non-JSON error body
    }
    throw new Error(detail);
  }
  const data = (await response.json()) as { idToken: string };
  return data.idToken;
}

// -- staff identity (Task 19) -------------------------------------------

export interface StaffMe {
  uid: string;
  email: string | null;
  company_id: string | null;
  is_staff: boolean;
  is_super_admin: boolean;
}

// `GET /api/auth/me` — the staff "whoami". A 200 doubles as the ops-portal
// access gate (the route is `require_staff`-gated); the returned `company_id`
// drives sidebar branding for normal staff, and `is_super_admin` toggles the
// company selector. `"*"` is the backend super-admin sentinel.
export function fetchMe(): Promise<StaffMe> {
  return request("/api/auth/me");
}

// -- companies (Task 13 public endpoints) --------------------------------

// Lightweight branding fields exposed by `GET /api/companies` (public). Enough
// to render the sidebar brand mark/name and populate the super-admin selector.
export interface CompanyInfo {
  id: string;
  name: string;
  slug: string;
  brand_color: string | null;
  support_email: string | null;
}

// Full branding info from `GET /api/companies/{slug}` (public), incl. logo +
// booking URL for richer surfaces.
export interface CompanyDetail {
  id: string;
  name: string;
  slug: string;
  brand_color: string | null;
  logo_artifact_id: string | null;
  support_email: string | null;
  booking_url: string | null;
}

export function listCompanies(): Promise<{ companies: CompanyInfo[] }> {
  return request("/api/companies");
}

export function fetchCompany(slug: string): Promise<CompanyDetail> {
  return request(`/api/companies/${encodeURIComponent(slug)}`);
}

// -- cases ----------------------------------------------------------------

export function listCases(step?: string): Promise<{ cases: CasePayload[] }> {
  const qs = step ? `?step=${encodeURIComponent(step)}` : "";
  return request(`/api/cases${qs}`);
}

export function getCase(caseId: string): Promise<{ case: CasePayload }> {
  return request(`/api/cases/${encodeURIComponent(caseId)}`);
}

export function getCaseEvents(caseId: string): Promise<{ events: CaseEvent[] }> {
  return request(`/api/cases/${encodeURIComponent(caseId)}/events`);
}

export function resolveEscalation(
  caseId: string,
  escalationId: string,
  resolution: string,
  overrideStep?: string,
): Promise<{ case: CasePayload }> {
  return request(`/api/cases/${encodeURIComponent(caseId)}/escalations/${encodeURIComponent(escalationId)}/resolve`, {
    method: "POST",
    body: JSON.stringify({ resolution, override_step: overrideStep || null }),
  });
}

export function listActivePackages(): Promise<{ packages: OpsPackageOption[] }> {
  return request("/api/admin/packages?active_only=true");
}

export function overrideTransition(
  caseId: string,
  toStep: string,
  reason: string,
  options?: { package_id?: string; party_size?: number; month?: string },
): Promise<{ case: CasePayload }> {
  const payload: Record<string, unknown> = { to_step: toStep, reason };
  if (options?.package_id) payload.package_id = options.package_id;
  if (options?.party_size && Number.isFinite(options.party_size)) {
    payload.party_size = options.party_size;
  }
  if (options?.month && options.month.trim()) {
    payload.month = options.month.trim().toLowerCase();
  }
  return request(`/api/cases/${encodeURIComponent(caseId)}/transition`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

// Staff manual deposit marking (bypass Stripe). Used when a client pays
// out-of-band via bank transfer / cash / mobile money — common for African
// banks receiving international payments. The admin enters the actual amount
// paid (USD) plus a method + optional reference/notes; the server records a
// `provider="manual"` payment and advances the case via the same
// `payment_confirmed_callback` the Stripe webhook uses. Returns the fresh
// authoritative case payload (honest-UI contract).
export function markManualPayment(
  caseId: string,
  amountPaidUsd: number,
  paymentMethod: string,
  reference?: string,
  notes?: string,
  paymentKind?: "deposit" | "balance" | "extra_settlement" | "refund",
): Promise<{ case: CasePayload }> {
  return request("/api/admin/manual-payment", {
    method: "POST",
    body: JSON.stringify({
      case_id: caseId,
      amount_paid_usd: amountPaidUsd,
      payment_method: paymentMethod,
      payment_kind: paymentKind ?? null,
      reference: reference || null,
      notes: notes || null,
    }),
  });
}

export function addFolioCharge(
  caseId: string,
  body: {
    category: string;
    title: string;
    description?: string;
    amount_usd: number;
  },
): Promise<{
  charge: Record<string, unknown>;
  folio: Record<string, unknown>;
  case: CasePayload;
}> {
  return request(`/api/cases/${encodeURIComponent(caseId)}/folio/charges`, {
    method: "POST",
    body: JSON.stringify({
      category: body.category,
      title: body.title,
      description: body.description?.trim() ? body.description.trim() : null,
      amount_usd: body.amount_usd,
    }),
  });
}

export function voidFolioCharge(
  caseId: string,
  chargeId: string,
  reason: string,
): Promise<{
  charge: Record<string, unknown>;
  folio: Record<string, unknown>;
  case: CasePayload;
}> {
  return request(
    `/api/cases/${encodeURIComponent(caseId)}/folio/charges/${encodeURIComponent(chargeId)}/void`,
    {
      method: "POST",
      body: JSON.stringify({ reason }),
    },
  );
}

/** Append staff `?token=` (when signed in) and optional query params for new-tab/download URLs. */
export function caseFileUrl(path: string, extraParams?: Record<string, string>): string {
  const token = getToken();
  const [base, existingQuery = ""] = path.split("?", 2);
  const params = new URLSearchParams(existingQuery);
  if (extraParams) {
    for (const [k, v] of Object.entries(extraParams)) {
      params.set(k, v);
    }
  }
  if (token && !params.has("token") && !params.has("t")) {
    params.set("token", token);
  }
  const qs = params.toString();
  return qs ? `${base}?${qs}` : base;
}

export function folioStatementUrl(caseId: string, format: "html" | "pdf"): string {
  const suffix = format === "pdf" ? "/statement/pdf" : "/statement";
  return caseFileUrl(`/api/cases/${encodeURIComponent(caseId)}/folio${suffix}`);
}

export function getConversionMetrics(): Promise<ConversionMetrics> {
  return request("/api/metrics/conversion");
}

/** `DELETE /api/cases/{case_id}` — permanently delete a case ("pipeline"),
 *  used by the pipeline board's "Delete pipeline" action to clean up
 *  test/demo cases that would otherwise skew the finance-facing conversion
 *  metrics. Returns 204 No Content, so this bypasses `request<T>()` (which
 *  always parses a JSON body) exactly like `deleteEscalationAgent` in
 *  admin-portal's api.ts. No undo -- callers must confirm with the user
 *  first. */
export async function deleteCase(caseId: string): Promise<void> {
  const token = getToken();
  const headers: Record<string, string> = {};
  if (token) headers["Authorization"] = `Bearer ${token}`;
  const response = await fetch(`/api/cases/${encodeURIComponent(caseId)}`, {
    method: "DELETE",
    headers,
  });
  if (!response.ok) {
    let detail = response.statusText;
    try {
      const body = await response.json();
      detail = body.detail ?? detail;
    } catch {
      // ignore — non-JSON error body
    }
    throw new ApiError(response.status, detail);
  }
}

// Staff-gated trail reconstruction (Phase B §9). The ops portal talks only to
// `/api/*` staff routes (never the internal bearer); this thin wrapper hits
// `POST /api/cases/{id}/reconstruct-trail`, which runs §6's runner
// synchronously and returns `{reconstructed: [...], skipped_existing: n}`.
export function reconstructTrail(
  caseId: string,
): Promise<{ reconstructed: Array<Record<string, unknown>>; skipped_existing: number }> {
  return request(`/api/cases/${encodeURIComponent(caseId)}/reconstruct-trail`, { method: "POST" });
}

// Phase C: POST_TRIP memoir PDF. The download is a bearer-gated binary served
// at `GET /api/cases/{id}/memoir`; a new browser tab cannot carry the
// Authorization header, so the staff token is passed as a `?token=` query
// param (same limitation as the trip-brief link — only resolves without a login
// prompt while `AUTH_DISABLED=true` in dev/demo, but the URL is correct for any
// future query-param-auth middleware).
export function memoirDownloadUrl(caseId: string): string {
  return caseFileUrl(`/api/cases/${encodeURIComponent(caseId)}/memoir`);
}

// `POST /api/cases/{id}/memoir/generate` — staff-only memoir generation. Runs
// server-side and returns the new artifact id + monotonic version; callers must
// refetch the case payload (honest-UI contract) rather than assume success.
export function generateMemoir(
  caseId: string,
): Promise<{ artifact_id: string; version: number }> {
  return request(`/api/cases/${encodeURIComponent(caseId)}/memoir/generate`, {
    method: "POST",
  });
}

// Fetches a bearer-gated binary as a Blob. `<img src>` cannot carry the
// Authorization header, so the journal thumbnail fetches sighting-photo bytes
// here and renders via an object URL (revoked on unmount by the caller).
export async function fetchBlob(path: string): Promise<Blob> {
  const token = getToken();
  const headers: Record<string, string> = {};
  if (token) headers["Authorization"] = `Bearer ${token}`;
  const response = await fetch(path, { headers });
  if (!response.ok) {
    throw new ApiError(response.status, response.statusText);
  }
  return response.blob();
}

// ---------------------------------------------------------------------------
// Live client location trail (ops portal live map)
// ---------------------------------------------------------------------------

export interface LocationTrailEntry {
  lat: number;
  lng: number;
  accuracy_m?: number | null;
  heading_deg?: number | null;
  speed_mps?: number | null;
  ts: string;
}

export interface LocationTrailResponse {
  case_id: string;
  sharing_enabled: boolean;
  latest: LocationTrailEntry | null;
  trail: LocationTrailEntry[];
}

/** Fetch the client's 2-hour GPS trail for the live map in the ops portal.
 *  Staff-gated — returns 403 if the caller is not authenticated as staff. */
export function fetchClientLocation(
  caseId: string,
): Promise<LocationTrailResponse> {
  return request(`/api/cases/${encodeURIComponent(caseId)}/location-trail`);
}

// ---------------------------------------------------------------------------
// Centralized System Integrations & API Keys
// ---------------------------------------------------------------------------

export interface IntegrationDetails {
  key?: string | null;
  token?: string | null;
  api_key?: string | null;
  configured: boolean;
  status: string;
  provider: string;
  webhook_configured?: boolean;
}

export interface AdminIntegrationsResponse {
  google_maps: IntegrationDetails;
  mapbox: IntegrationDetails;
  cesium_ion: IntegrationDetails;
  stripe: IntegrationDetails;
  resend: IntegrationDetails & {
    from_email?: string | null;
    salesperson_email?: string | null;
  };
  email_delivery: {
    provider: string;
    resend_from_email?: string | null;
    salesperson_email?: string | null;
    active_adapter: string;
  };
  sendgrid: IntegrationDetails;
  jev_classifier: IntegrationDetails;
  sage2_classifier?: IntegrationDetails;
  ota_email_ingestion?: {
    imap_host: string;
    imap_port: number;
    imap_user: string;
    imap_password?: string | null;
    imap_use_ssl: boolean;
    imap_folder: string;
    imap_search_criteria: string;
    webhook_secret?: string | null;
    webhook_secret_configured: boolean;
    configured: boolean;
    status: string;
    provider: string;
  };
  ai_models: {
    agent_model_fast: string;
    agent_model_reasoning: string;
    vertex_ai: boolean;
  };
}

export interface IntegrationsUpdatePayload {
  google_maps_api_key?: string;
  mapbox_access_token?: string;
  cesium_ion_access_token?: string;
  stripe_api_key?: string;
  stripe_webhook_secret?: string;
  resend_api_key?: string;
  resend_from_email?: string;
  salesperson_email?: string;
  email_provider?: string;
  sendgrid_api_key?: string;
  jev_api_key?: string;
  sage2_api_key?: string;
  ota_imap_host?: string;
  ota_imap_port?: number | string;
  ota_imap_user?: string;
  ota_imap_password?: string;
  ota_imap_use_ssl?: boolean;
  ota_imap_folder?: string;
  ota_imap_search_criteria?: string;
  ota_inbound_webhook_secret?: string;
  agent_model_fast?: string;
  agent_model_reasoning?: string;
}

export function fetchAdminIntegrations(): Promise<AdminIntegrationsResponse> {
  return request("/api/admin/integrations");
}

export function updateAdminIntegrations(
  payload: IntegrationsUpdatePayload,
): Promise<{ success: boolean; updated_keys: string[]; message: string }> {
  return request("/api/admin/integrations", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export { ApiError };

