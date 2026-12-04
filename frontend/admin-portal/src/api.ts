/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Thin fetch wrapper for the Wanderlust admin portal. Mirrors the ops-portal
 * auth pattern: a Firebase Identity Platform ID token kept in localStorage
 * under `firebase_token`, attached as `Authorization: Bearer <token>` on every
 * call to the staff-gated `/api/admin/*` and `/api/companies` routes.
 *
 * Authentication uses Firebase Identity Platform email/password (the
 * `signInWithPassword` REST endpoint). When no `VITE_FIREBASE_API_KEY` is
 * configured — local dev with `AUTH_DISABLED=true` — the Login screen falls
 * back to the same dev-token session exchange the ops portal uses
 * (`POST /api/auth/session` with a `dev_token`), so the portal is exercisable
 * end-to-end without a live Identity Platform project.
 */

import type { LandingContent } from "@wanderlust/landing/schema";

// localStorage key for the Firebase ID token (real) or dev token (dev mode).
const TOKEN_KEY = "firebase_token";
// Super-admin's chosen outfitter slug, persisted across reloads so a refresh
// keeps the selected company context. Normal staff never write this.
const COMPANY_SLUG_KEY = "wanderlust_admin_company_slug";

export class ApiError extends Error {
  readonly status: number;
  /** Raw parsed error body (e.g. `{"detail": ...}` or a 412 conflict payload). */
  readonly data: unknown;

  constructor(status: number, message: string, data?: unknown) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.data = data;
  }
}

export function getToken(): string | null {
  return localStorage.getItem(TOKEN_KEY);
}

export function setToken(token: string): void {
  localStorage.setItem(TOKEN_KEY, token);
}

export function clearToken(): void {
  localStorage.removeItem(TOKEN_KEY);
}

export function getStoredCompanySlug(): string | null {
  return localStorage.getItem(COMPANY_SLUG_KEY);
}

export function setStoredCompanySlug(slug: string | null): void {
  if (slug) localStorage.setItem(COMPANY_SLUG_KEY, slug);
  else localStorage.removeItem(COMPANY_SLUG_KEY);
}

/** Whether a Firebase Identity Platform API key is configured. When false the
 *  portal is in dev mode and the Login uses the dev-token fallback. */
export function isFirebaseConfigured(): boolean {
  return Boolean(import.meta.env.VITE_FIREBASE_API_KEY);
}

/** Response shape from {@link requestFull}: the parsed JSON body plus the raw
 *  status + headers so callers can read `ETag` and detect 409/412 conflicts. */
export interface ApiResponse<T> {
  status: number;
  headers: Headers;
  body: T;
}

/** Status + headers + parsed body variant of {@link request}. Returns
 *  `body: undefined` for empty/204 responses. */
async function requestFull<T>(path: string, init?: RequestInit): Promise<ApiResponse<T>> {
  const token = getToken();
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    ...((init?.headers as Record<string, string>) ?? {}),
  };
  if (token) headers["Authorization"] = `Bearer ${token}`;

  const response = await fetch(path, { ...init, headers });

  let body: unknown;
  try {
    body = await response.json();
  } catch {
    // ignore — empty or non-JSON body (e.g. 204)
  }

  if (!response.ok) {
    const detail = (body as { detail?: unknown } | undefined)?.detail ?? response.statusText;
    const message = typeof detail === "string" ? detail : JSON.stringify(detail);
    throw new ApiError(response.status, message, body);
  }

  return { status: response.status, headers: response.headers, body: body as T };
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  return (await requestFull<T>(path, init)).body;
}

// -- auth ----------------------------------------------------------------

/** `GET /api/auth/me` — the staff "whoami". `require_staff`-gated, so a 200
 *  doubles as the admin-portal access gate; `company_id === "*"` marks a
 *  super-admin (drives the company selector). */
export interface StaffMe {
  uid: string;
  email: string | null;
  company_id: string | null;
  is_staff: boolean;
  is_super_admin: boolean;
  /** Website CMS permission grants (e.g. `website:edit`). Mirrors the Firebase
   *  custom claims `permissions[]` the backend returns on `/api/auth/me`. */
  permissions: string[];
  /** Optional website role label (`Administrator|Editor|Contributor|Viewer`). */
  role?: string | null;
}

export function fetchMe(): Promise<StaffMe> {
  return request("/api/auth/me");
}

/** Exchange an Identity Platform ID token (or dev token) for a session
 *  confirmation via `POST /api/auth/session`. Mirrors the ops-portal flow so
 *  the same login works once real Identity Platform auth is on. */
export async function createAuthSession(
  input: { id_token?: string; dev_token?: string },
): Promise<{ email: string | null }> {
  const body = await request<{
    status: string;
    principal: { uid: string; email: string | null };
  }>("/api/auth/session", { method: "POST", body: JSON.stringify(input) });
  return { email: body.principal.email };
}

// Firebase Identity Platform error messages -> friendly text.
const FIREBASE_ERROR_MESSAGES: Record<string, string> = {
  EMAIL_NOT_FOUND: "No account found for that email.",
  INVALID_PASSWORD: "Incorrect password.",
  USER_DISABLED: "This account has been disabled.",
  EMAIL_EXISTS: "An account already exists for that email.",
  TOO_MANY_ATTEMPTS_TRY_LATER: "Too many attempts. Try again later.",
  INVALID_EMAIL: "That email address is not valid.",
};

/** Sign in with email + password via the Firebase Identity Platform REST API
 *  (`accounts:signInWithPassword`). Returns the fresh ID token to store and
 *  send as the Bearer header. Throws an `ApiError`-free `Error` with a friendly
 *  message on failure. Requires `VITE_FIREBASE_API_KEY`. */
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
        // Firebase returns codes like "INVALID_PASSWORD" sometimes suffixed.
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

// -- companies (public branding endpoints) -------------------------------

/** Company branding record. `GET /api/companies` returns the lightweight list
 *  (name, slug, brand_color, support_email, id); `GET /api/companies/{slug}`
 *  returns the full set (adds logo_artifact_id + booking_url). `is_active` is
 *  part of the canonical company shape but not exposed by either public
 *  endpoint today, so it stays optional. */
export interface Company {
  id?: string;
  name: string;
  slug: string;
  brand_color: string | null;
  logo_artifact_id?: string | null;
  support_email: string | null;
  booking_url?: string | null;
  is_active?: boolean;
}

/** `GET /api/companies` — public list of active outfitters (lightweight
 *  branding). Used to populate the super-admin company selector and to resolve
 *  a normal staff member's own company for sidebar branding. */
export async function fetchCompanies(): Promise<Company[]> {
  const body = await request<{ companies: Company[] }>("/api/companies");
  return body.companies;
}

/** `GET /api/companies/{slug}` — full company branding (logo + booking URL)
 *  used to restyle the admin shell for the selected outfitter. */
export function fetchCompany(slug: string): Promise<Company> {
  return request<Company>(`/api/companies/${encodeURIComponent(slug)}`);
}

// -- packages ------------------------------------------------------------

/** A lodge attached to a package in a detail response. The list/detail
 *  endpoints return `{id, name, park, nights, hero_image_url}` (no
 *  sort_order); `sort_order` is optional so the same shape doubles as the
 *  assignment body the editor builds (where sort_order is the array index). */
export interface PackageLodge {
  id: string;
  name: string;
  park: string;
  nights: number;
  sort_order?: number;
  /** First active "hero" media asset uploaded for this lodge, or `null` when
   *  none has been uploaded yet — cards fall back to a gradient placeholder. */
  hero_image_url?: string | null;
}

/** Lightweight package row for the catalogue grid. `lodges_count` is derived
 *  from the `lodges` array the list endpoint actually returns (the API has no
 *  `lodges_count` field of its own). */
export interface PackageItem {
  id: string;
  name: string;
  tier: string;
  duration_days: number;
  parks: string[];
  /** Admin-editable country label for this package's destination(s). Falls
   *  back to `null` for legacy rows created before the country column was
   *  added; the backend backfills it from `parks` via `app/tools/geo.py`
   *  where it can, but does not overwrite an explicit admin-set value. */
  country: string | null;
  price_usd: number;
  is_active: boolean;
  itinerary_status: "needs_review" | "draft" | "published";
  itinerary_revision: number | null;
  lodges_count: number;
  created_at: string;
  updated_at: string;
  /** First active "hero" media asset uploaded for this package, or `null`
   *  when none has been uploaded yet — cards fall back to a gradient
   *  placeholder. */
  hero_image_url?: string | null;
}

/** Full package record — `GET /api/admin/packages/{id}` and the create/update
 *  returns. `PackageDetail extends PackageItem`, adding the editable fields
 *  and the assigned-lodges array. */
export interface PackageItineraryDay {
  id?: number;
  day_number: number;
  sort_order?: number;
  headline: string | null;
  location: string | null;
  description: string | null;
  lodge_id: string | null;
  lodge_name?: string | null;
  meals: string[];
}

export interface PackageItinerary {
  package_id: string;
  duration_days: number;
  itinerary_status: "needs_review" | "draft" | "published";
  itinerary_revision: number | null;
  published_at?: string | null;
  days: PackageItineraryDay[];
}

export interface PackageDetail extends PackageItem {
  itinerary_status: "needs_review" | "draft" | "published";
  itinerary_revision: number | null;
  published_at?: string | null;
  price_basis: string;
  includes: string[];
  excludes: string[];
  best_months: string[];
  seasonal_multipliers: Record<string, number>;
  maps_places: Record<string, string> | null;
  pre_departure_checklist_extras: { key: string; label: string; required: boolean }[];
  default_slots_per_month: number;
  lodges: PackageLodge[];
}

/** Stamp `lodges_count` onto a raw package dict (the API returns the `lodges`
 *  array but never a count), so `PackageDetail` always carries a real number. */
function withLodgesCount(detail: PackageDetail): PackageDetail {
  const lodges = detail.lodges ?? [];
  return { ...detail, lodges, lodges_count: lodges.length };
}

/** `GET /api/admin/packages?active_only=` — catalogue list. `activeOnly`
 *  defaults to false so archived packages still appear (with an archived status
 *  dot), matching the mockup; pass true to hide them. */
export async function fetchPackages(activeOnly = false): Promise<PackageItem[]> {
  const body = await request<{ packages: PackageDetail[] }>(
    `/api/admin/packages?active_only=${activeOnly}`,
  );
  return body.packages.map((p) => ({
    id: p.id,
    name: p.name,
    tier: p.tier,
    duration_days: p.duration_days,
    parks: p.parks,
    country: p.country,
    price_usd: p.price_usd,
    is_active: p.is_active,
    itinerary_status: p.itinerary_status,
    itinerary_revision: p.itinerary_revision,
    lodges_count: p.lodges?.length ?? 0,
    created_at: p.created_at,
    updated_at: p.updated_at,
    hero_image_url: p.hero_image_url,
  }));
}

/** `GET /api/admin/packages/{id}` — full package with its lodges array. */
export async function fetchPackage(id: string): Promise<PackageDetail> {
  return withLodgesCount(
    await request<PackageDetail>(`/api/admin/packages/${encodeURIComponent(id)}`),
  );
}

/** `POST /api/admin/packages` — create a package (with optional lodge
 *  assignments in `lodge_assignments`). */
export async function createPackage(
  data: Record<string, unknown>,
): Promise<PackageDetail> {
  return withLodgesCount(
    await request<PackageDetail>("/api/admin/packages", {
      method: "POST",
      body: JSON.stringify(data),
    }),
  );
}

/** `PUT /api/admin/packages/{id}` — partial update; only sent fields apply. */
export async function updatePackage(
  id: string,
  data: Record<string, unknown>,
): Promise<PackageDetail> {
  return withLodgesCount(
    await request<PackageDetail>(`/api/admin/packages/${encodeURIComponent(id)}`, {
      method: "PUT",
      body: JSON.stringify(data),
    }),
  );
}

/** Read, save, and publish the exact operator-authored day list. */
export function fetchPackageItinerary(id: string): Promise<PackageItinerary> {
  return request(`/api/admin/packages/${encodeURIComponent(id)}/itinerary`);
}

export function replacePackageItinerary(
  id: string,
  days: Omit<PackageItineraryDay, "id" | "sort_order" | "lodge_name">[],
): Promise<PackageItinerary> {
  return request(`/api/admin/packages/${encodeURIComponent(id)}/itinerary`, {
    method: "PUT",
    body: JSON.stringify({ days }),
  });
}

export function publishPackage(id: string): Promise<PackageItinerary> {
  return request(`/api/admin/packages/${encodeURIComponent(id)}/publish`, { method: "POST" });
}

export function unpublishPackage(id: string): Promise<PackageItinerary> {
  return request(`/api/admin/packages/${encodeURIComponent(id)}/unpublish`, { method: "POST" });
}

/** `DELETE /api/admin/packages/{id}` — soft-delete (is_active=false). The route
 *  returns `{id, is_active}` (200); we discard it for a void result. */
export async function deletePackage(id: string): Promise<void> {
  await request<{ id: string; is_active: boolean }>(
    `/api/admin/packages/${encodeURIComponent(id)}`,
    { method: "DELETE" },
  );
}

// -- lodges --------------------------------------------------------------

/** Lightweight lodge row for the grid. */
export interface LodgeItem {
  id: string;
  name: string;
  park: string;
  country: string | null;
  nightly_rate_usd: number;
  capacity: number;
  is_active: boolean;
  /** First active "hero" media asset uploaded for this lodge, or `null`
   *  when none has been uploaded yet — cards fall back to a gradient
   *  placeholder. */
  hero_image_url?: string | null;
}

/** Full lodge record — `GET /api/admin/lodges/{id}` and create/update returns.
 *  `description`, `location_lat`, `location_lng` are nullable columns. */
export interface LodgeDetail extends LodgeItem {
  description: string | null;
  location_lat: number | null;
  location_lng: number | null;
  created_at: string;
  updated_at: string;
}

/** Monthly slot availability, reshaped for easy month-by-month editing. The API
 *  returns `{availability: [{month, available_slots, ...}]}`; this flattens it
 *  to `{months: {"jan": n, ...}}`. */
export interface LodgeAvailability {
  months: Record<string, number>;
}

/** `GET /api/admin/lodges?active_only=` — lodge list. Defaults to all lodges so
 *  inactive ones show with an inactive dot. */
export async function fetchLodges(activeOnly = false): Promise<LodgeItem[]> {
  const body = await request<{ lodges: LodgeDetail[] }>(
    `/api/admin/lodges?active_only=${activeOnly}`,
  );
  return body.lodges.map((l) => ({
    id: l.id,
    name: l.name,
    park: l.park,
    country: l.country,
    nightly_rate_usd: l.nightly_rate_usd,
    capacity: l.capacity,
    is_active: l.is_active,
    hero_image_url: l.hero_image_url,
  }));
}

/** `GET /api/admin/lodges/{id}` — full lodge record. */
export function fetchLodge(id: string): Promise<LodgeDetail> {
  return request<LodgeDetail>(`/api/admin/lodges/${encodeURIComponent(id)}`);
}

/** `POST /api/admin/lodges` — create a lodge. */
export function createLodge(data: Record<string, unknown>): Promise<LodgeDetail> {
  return request<LodgeDetail>("/api/admin/lodges", {
    method: "POST",
    body: JSON.stringify(data),
  });
}

/** `PUT /api/admin/lodges/{id}` — partial update. */
export function updateLodge(id: string, data: Record<string, unknown>): Promise<LodgeDetail> {
  return request<LodgeDetail>(`/api/admin/lodges/${encodeURIComponent(id)}`, {
    method: "PUT",
    body: JSON.stringify(data),
  });
}

/** `DELETE /api/admin/lodges/{id}` — soft-delete (is_active=false). */
export async function deleteLodge(id: string): Promise<void> {
  await request<{ id: string; is_active: boolean }>(
    `/api/admin/lodges/${encodeURIComponent(id)}`,
    { method: "DELETE" },
  );
}

/** `GET /api/admin/lodges/{id}/availability?year=` — monthly slot counts,
 *  reshaped into `{months: {code: slots}}` for the editor table. */
export async function fetchLodgeAvailability(
  lodgeId: string,
  year?: number,
): Promise<LodgeAvailability> {
  const qs = year ? `?year=${year}` : "";
  const body = await request<{
    availability: { month: string; available_slots: number }[];
  }>(`/api/admin/lodges/${encodeURIComponent(lodgeId)}/availability${qs}`);
  const months: Record<string, number> = {};
  for (const row of body.availability ?? []) {
    months[row.month] = row.available_slots;
  }
  return { months };
}

/** `PUT /api/admin/lodges/{id}/availability/{month}` — upsert a month's slot
 *  count. `year` defaults server-side to the current year when omitted. */
export async function setLodgeAvailability(
  lodgeId: string,
  month: string,
  available_slots: number,
): Promise<void> {
  await request(
    `/api/admin/lodges/${encodeURIComponent(lodgeId)}/availability/${encodeURIComponent(month)}`,
    { method: "PUT", body: JSON.stringify({ available_slots }) },
  );
}

// -- points of interest ----------------------------------------------------

/** Lightweight point-of-interest row for the grid. */
export interface PointOfInterestItem {
  id: string;
  name: string;
  category: string;
  park: string;
  is_active: boolean;
  starts_at: string | null;
  ends_at: string | null;
  /** First active "hero" media asset uploaded for this POI, or `null` when
   *  none has been uploaded yet — cards fall back to a gradient placeholder. */
  hero_image_url?: string | null;
}

/** Full POI record — `GET /api/admin/points-of-interest/{id}` and
 *  create/update returns. `description`, `location_lat`, `location_lng`,
 *  `starts_at`, `ends_at` are nullable columns (mirrors `LodgeDetail`). */
export interface PointOfInterestDetail extends PointOfInterestItem {
  description: string | null;
  location_lat: number | null;
  location_lng: number | null;
  thing_kind: "place" | "wildlife" | "event" | "observation" | null;
  category_slug: string | null;
  species_slugs: string[];
  tags: string[];
  provenance: "operator" | "guide" | "client" | "imported" | "inferred" | null;
  observed_at: string | null;
  location_precision: "exact" | "approximate" | "area" | "withheld" | null;
  safety_radius_m: number | null;
  moderation_status: "draft" | "pending" | "approved" | "rejected" | "archived" | null;
  vocabulary_version: string | null;
  created_at: string;
  updated_at: string;
}

/** `GET /api/admin/points-of-interest?active_only=` — POI list. Defaults to
 *  all POIs so inactive ones show with an inactive dot (mirrors `fetchLodges`). */
export async function fetchPointsOfInterest(
  activeOnly = false,
): Promise<PointOfInterestItem[]> {
  const body = await request<{ points_of_interest: PointOfInterestDetail[] }>(
    `/api/admin/points-of-interest?active_only=${activeOnly}`,
  );
  return body.points_of_interest.map((p) => ({
    id: p.id,
    name: p.name,
    category: p.category,
    park: p.park,
    is_active: p.is_active,
    starts_at: p.starts_at,
    ends_at: p.ends_at,
    hero_image_url: p.hero_image_url,
  }));
}

/** `GET /api/admin/points-of-interest/{id}` — full POI record. */
export function fetchPointOfInterest(id: string): Promise<PointOfInterestDetail> {
  return request<PointOfInterestDetail>(
    `/api/admin/points-of-interest/${encodeURIComponent(id)}`,
  );
}

/** `POST /api/admin/points-of-interest` — create a POI. */
export function createPointOfInterest(
  data: Record<string, unknown>,
): Promise<PointOfInterestDetail> {
  return request<PointOfInterestDetail>("/api/admin/points-of-interest", {
    method: "POST",
    body: JSON.stringify(data),
  });
}

/** `PUT /api/admin/points-of-interest/{id}` — partial update. */
export function updatePointOfInterest(
  id: string,
  data: Record<string, unknown>,
): Promise<PointOfInterestDetail> {
  return request<PointOfInterestDetail>(
    `/api/admin/points-of-interest/${encodeURIComponent(id)}`,
    { method: "PUT", body: JSON.stringify(data) },
  );
}

/** `DELETE /api/admin/points-of-interest/{id}` — soft-delete (is_active=false). */
export async function deletePointOfInterest(id: string): Promise<void> {
  await request<{ id: string; is_active: boolean }>(
    `/api/admin/points-of-interest/${encodeURIComponent(id)}`,
    { method: "DELETE" },
  );
}

// -- transports (kept simple) --------------------------------------------

/** `GET /api/admin/packages/{id}/transports` — the package's transport legs
 *  (full leg objects, in sort order). Kept loosely typed (`unknown[]`). */
export function fetchPackageTransports(
  packageId: string,
): Promise<{ package_id: string; transports: unknown[] }> {
  return request<{ package_id: string; transports: unknown[] }>(
    `/api/admin/packages/${encodeURIComponent(packageId)}/transports`,
  );
}

/** `PUT /api/admin/packages/{id}/transports` — atomically replace the package's
 *  transport leg assignments. */
export async function setPackageTransports(
  packageId: string,
  legIds: { transport_leg_id: string; sort_order: number }[],
): Promise<void> {
  await request(
    `/api/admin/packages/${encodeURIComponent(packageId)}/transports`,
    { method: "PUT", body: JSON.stringify({ transport_legs: legIds }) },
  );
}

// -- media assets --------------------------------------------------------

/** The entity a media asset attaches to (the path segment in the media routes). */
export type MediaType = "package" | "lodge" | "point_of_interest" | "company";

/** Closed image bases that operators may configure. */
export type MediaUsage =
  | "package_hero"
  | "package_cover"
  | "proposal_hero"
  | "trip_brief_hero"
  | "lodge_hero"
  | "company_hero"
  | "poi_primary"
  | "poi_gallery";

/** How an asset is used. `hero` is the catalogue/package hero image; `gallery`
 *  thumbnails appear in the Photos grid; `thumbnail` is a small card image;
 *  `logo` is a company logo (CompanySettings). */
export type MediaAssetKind = "hero" | "gallery" | "thumbnail" | "logo";

/** A media asset row — `GET /api/admin/{entity_type}/{entity_id}/media` returns
 *  `{media: MediaAsset[]}`; create/update return a single `MediaAsset`.
 *  `company_id` is nullable (a company-logo row is scoped to that company;
 *  package/lodge media carries the owning tenant). */
export interface MediaAsset {
  id: string;
  company_id: string | null;
  case_id: string | null;
  entity_type: MediaType;
  entity_id: string;
  asset_kind: MediaAssetKind;
  usage: MediaUsage | null;
  storage_url: string;
  alt_text: string | null;
  sort_order: number;
  is_active: boolean;
  created_at: string;
  updated_at: string;
}

/** `GET /api/admin/{entity_type}/{entity_id}/media` — active media for an
 *  entity, in `sort_order`. */
export async function fetchMedia(
  entityType: MediaType,
  entityId: string,
): Promise<MediaAsset[]> {
  const body = await request<{ media: MediaAsset[] }>(
    `/api/admin/${encodeURIComponent(entityType)}/${encodeURIComponent(entityId)}/media`,
  );
  return body.media ?? [];
}

/** `POST /api/admin/{entity_type}/{entity_id}/media` — attach a media asset
 *  by pasting a URL to an entity. For a real file upload from the operator's
 *  device, use `uploadMediaAsset` instead. */
export function createMediaAsset(
  entityType: MediaType,
  entityId: string,
  data: { asset_kind: MediaAssetKind; usage: MediaUsage; storage_url: string; alt_text?: string; sort_order?: number },
): Promise<MediaAsset> {
  return request<MediaAsset>(
    `/api/admin/${encodeURIComponent(entityType)}/${encodeURIComponent(entityId)}/media`,
    { method: "POST", body: JSON.stringify(data) },
  );
}

/** `POST /api/admin/{entity_type}/{entity_id}/media/upload` — upload an image
 *  file from the operator's device. Multipart `FormData`, so this bypasses
 *  the generic `request<T>()` helper (which force-sets a JSON
 *  `Content-Type`) and builds the fetch call directly; the browser sets the
 *  multipart boundary itself when `Content-Type` is left unset. The server
 *  stores the bytes via the media adapter and returns a `MediaAsset` whose
 *  `storage_url` is a same-origin `/api/admin/media/{id}/file` link the
 *  gallery can render directly in an `<img src>`. */
export async function uploadMediaAsset(
  entityType: MediaType,
  entityId: string,
  file: File,
  data: { asset_kind: MediaAssetKind; usage: MediaUsage; alt_text?: string; sort_order?: number },
): Promise<MediaAsset> {
  const form = new FormData();
  form.append("file", file);
  form.append("asset_kind", data.asset_kind);
  form.append("usage", data.usage);
  if (data.alt_text) form.append("alt_text", data.alt_text);
  if (data.sort_order !== undefined) form.append("sort_order", String(data.sort_order));

  const token = getToken();
  const headers: Record<string, string> = {};
  if (token) headers["Authorization"] = `Bearer ${token}`;

  const response = await fetch(
    `/api/admin/${encodeURIComponent(entityType)}/${encodeURIComponent(entityId)}/media/upload`,
    { method: "POST", headers, body: form },
  );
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
  return response.json() as Promise<MediaAsset>;
}

/** `PUT /api/admin/media/{media_id}` — partial update (asset_kind, storage_url,
 *  alt_text, sort_order, is_active). */
export function updateMediaAsset(
  mediaId: string,
  data: Record<string, unknown>,
): Promise<MediaAsset> {
  return request<MediaAsset>(`/api/admin/media/${encodeURIComponent(mediaId)}`, {
    method: "PUT",
    body: JSON.stringify(data),
  });
}

/** `DELETE /api/admin/media/{media_id}` — soft delete (is_active=false, 200). */
export async function deleteMediaAsset(mediaId: string): Promise<void> {
  await request<{ id: string; is_active: boolean }>(
    `/api/admin/media/${encodeURIComponent(mediaId)}`,
    { method: "DELETE" },
  );
}

// -- checklist definitions -----------------------------------------------

/** A PRE_DEPARTURE checklist definition row. `applies_to_package_ids` is
 *  `null` (or empty) when the item applies to every package; a non-empty list
 *  scopes it to those package ids only. The six baseline items in
 *  `app.checklist.DEFAULT_CHECKLIST_ITEMS` are not rows here — a definition
 *  whose `key` matches a baseline key overrides that item's label/required. */
export interface ChecklistDef {
  id: string;
  key: string;
  label: string;
  required: boolean;
  sort_order: number;
  applies_to_package_ids: string[] | null;
  is_active: boolean;
}

/** `GET /api/admin/checklist-definitions?active_only=false` — every definition
 *  for the caller's company (active and inactive), ordered by sort_order. */
export async function fetchChecklistDefinitions(): Promise<ChecklistDef[]> {
  const body = await request<{ checklist_definitions: ChecklistDef[] }>(
    "/api/admin/checklist-definitions?active_only=false",
  );
  return body.checklist_definitions ?? [];
}

/** `POST /api/admin/checklist-definitions` — create a definition. Body shape:
 *  `{ key, label, required, sort_order, applies_to_package_ids }`. */
export function createChecklistDef(data: Record<string, unknown>): Promise<ChecklistDef> {
  return request<ChecklistDef>("/api/admin/checklist-definitions", {
    method: "POST",
    body: JSON.stringify(data),
  });
}

/** `PUT /api/admin/checklist-definitions/{id}` — partial update. */
export function updateChecklistDef(
  id: string,
  data: Record<string, unknown>,
): Promise<ChecklistDef> {
  return request<ChecklistDef>(`/api/admin/checklist-definitions/${encodeURIComponent(id)}`, {
    method: "PUT",
    body: JSON.stringify(data),
  });
}

/** `DELETE /api/admin/checklist-definitions/{id}` — hard delete (200). The row
 *  is small and not referenced by cases, so it is removed outright. */
export async function deleteChecklistDef(id: string): Promise<void> {
  await request<{ id: string; deleted: boolean }>(
    `/api/admin/checklist-definitions/${encodeURIComponent(id)}`,
    { method: "DELETE" },
  );
}

// -- campfire prompt definitions -------------------------------------------

/** A POST_TRIP reflection-prompt definition row. `schedule_kind` is a
 *  free-form display label only — `delay_hours` (time after trip end) and
 *  `sort_order` (chaining order) are what actually drive scheduling, so an
 *  admin can add/remove/reorder prompts freely instead of being limited to
 *  the original fixed 2h/24h/3d/7d/30d set. */
export interface CampfirePromptDef {
  id: string;
  company_id: string;
  schedule_kind: string;
  delay_hours: number;
  prompt_text: string;
  sort_order: number;
  is_active: boolean;
}

/** `GET /api/admin/campfire-prompts?active_only=false` — every prompt
 *  definition for the caller's company (active and inactive), ordered by
 *  sort_order. */
export async function fetchCampfirePromptDefinitions(): Promise<CampfirePromptDef[]> {
  const body = await request<{ campfire_prompt_definitions: CampfirePromptDef[] }>(
    "/api/admin/campfire-prompts?active_only=false",
  );
  return body.campfire_prompt_definitions ?? [];
}

/** `POST /api/admin/campfire-prompts` — create a definition. Body shape:
 *  `{ schedule_kind, delay_hours, prompt_text, sort_order }`. */
export function createCampfirePromptDef(
  data: Record<string, unknown>,
): Promise<CampfirePromptDef> {
  return request<CampfirePromptDef>("/api/admin/campfire-prompts", {
    method: "POST",
    body: JSON.stringify(data),
  });
}

/** `PUT /api/admin/campfire-prompts/{id}` — partial update. */
export function updateCampfirePromptDef(
  id: string,
  data: Record<string, unknown>,
): Promise<CampfirePromptDef> {
  return request<CampfirePromptDef>(`/api/admin/campfire-prompts/${encodeURIComponent(id)}`, {
    method: "PUT",
    body: JSON.stringify(data),
  });
}

/** `DELETE /api/admin/campfire-prompts/{id}` — hard delete (200). */
export async function deleteCampfirePromptDef(id: string): Promise<void> {
  await request<{ id: string; deleted: boolean }>(
    `/api/admin/campfire-prompts/${encodeURIComponent(id)}`,
    { method: "DELETE" },
  );
}

// -- company FAQ / knowledge base -------------------------------------------

/** A per-outfitter FAQ knowledge-base row. `source` distinguishes an
 *  admin-authored answer (`"admin"`, the seed default) from other future
 *  provenance (e.g. `"client_testimonial"` for testimonial-sourced entries);
 *  it is display-only today. `sort_order` drives both the admin-portal list
 *  order and the order `get_outfitter_faq` returns rows in to the agent. */
export interface CompanyFaq {
  id: string;
  company_id: string;
  question: string;
  answer: string;
  sort_order: number;
  is_active: boolean;
  source: string | null;
}

/** `GET /api/admin/faq?active_only=false` — every FAQ row for the caller's
 *  company (active and inactive), ordered by sort_order. */
export async function fetchCompanyFaqs(): Promise<CompanyFaq[]> {
  const body = await request<{ faqs: CompanyFaq[] }>("/api/admin/faq?active_only=false");
  return body.faqs ?? [];
}

/** `POST /api/admin/faq` — create a row. Body shape:
 *  `{ question, answer, sort_order, source }`. */
export function createCompanyFaq(data: Record<string, unknown>): Promise<CompanyFaq> {
  return request<CompanyFaq>("/api/admin/faq", {
    method: "POST",
    body: JSON.stringify(data),
  });
}

/** `PUT /api/admin/faq/{id}` — partial update. */
export function updateCompanyFaq(
  id: string,
  data: Record<string, unknown>,
): Promise<CompanyFaq> {
  return request<CompanyFaq>(`/api/admin/faq/${encodeURIComponent(id)}`, {
    method: "PUT",
    body: JSON.stringify(data),
  });
}

/** `DELETE /api/admin/faq/{id}` — hard delete (200). */
export async function deleteCompanyFaq(id: string): Promise<void> {
  await request<{ id: string; deleted: boolean }>(`/api/admin/faq/${encodeURIComponent(id)}`, {
    method: "DELETE",
  });
}

// -- discounts -----------------------------------------------------------

/** A promo-code / discount row. `description` is nullable server-side. */
export interface Discount {
  id: string;
  code: string;
  description: string | null;
  pct: number;
  is_active: boolean;
}

/** `GET /api/admin/discounts` — promo codes for the caller's company (active
 *  and inactive). */
export async function fetchDiscounts(): Promise<Discount[]> {
  const body = await request<{ discounts: Discount[] }>("/api/admin/discounts");
  return body.discounts ?? [];
}

/** `POST /api/admin/discounts` — create a promo code (unique per company).
 *  Body shape: `{ code, description, pct }`. */
export function createDiscount(data: Record<string, unknown>): Promise<Discount> {
  return request<Discount>("/api/admin/discounts", {
    method: "POST",
    body: JSON.stringify(data),
  });
}

/** `PUT /api/admin/discounts/{id}` — partial update. */
export function updateDiscount(id: string, data: Record<string, unknown>): Promise<Discount> {
  return request<Discount>(`/api/admin/discounts/${encodeURIComponent(id)}`, {
    method: "PUT",
    body: JSON.stringify(data),
  });
}

/** `DELETE /api/admin/discounts/{id}` — soft delete (is_active=false, 200). */
export async function deleteDiscount(id: string): Promise<void> {
  await request<{ id: string; is_active: boolean }>(
    `/api/admin/discounts/${encodeURIComponent(id)}`,
    { method: "DELETE" },
  );
}

// -- company settings (admin) --------------------------------------------

/** Full company record from `GET /api/admin/company/settings` — the caller's
 *  own outfitter branding. `brand_color`, `logo_artifact_id`, `support_email`
 *  and `booking_url` are nullable columns. Jitsi Meet video-call settings are
 *  editable here so operators can point at a self-hosted or cloud instance
 *  without touching code. */
export interface AdminCompany {
  id: string;
  name: string;
  slug: string;
  brand_color: string | null;
  logo_artifact_id: string | null;
  support_email: string | null;
  sender_email: string | null;
  booking_url: string | null;
  is_active: boolean;
  jitsi_enabled: boolean;
  jitsi_domain: string | null;
  jitsi_room_prefix: string | null;
  /** First active "logo" media asset uploaded for this outfitter (via the
   *  polymorphic media pipeline), or `null` when none has been uploaded yet
   *  — the picker/sidebar falls back to a tinted initial/mark. */
  logo_url?: string | null;
}

/** Runtime infrastructure toggles per company — lets an operator switch between
 *  economy mode (in-process agents, flash model, free Neon) and scale mode
 *  (Agent Engine, reasoning model, Cloud SQL) from the admin portal. */
export interface RuntimeSettings {
  company_id: string;
  agent_engine_enabled: boolean;
  agent_model_reasoning: string | null;
  /** Write-only: GET returns null; use configured state rather than a secret value. */
  google_maps_api_key: string | null;
  google_maps_api_key_configured: boolean;
  database_url: string | null;
  public_base_url: string | null;
  deposit_pct: number | null;
  max_discount_pct: number | null;
  agent_model_fast: string | null;
  subq_enabled: boolean | null;
  subq_effective_enabled: boolean;
  /** Write-only: GET returns null; use configured & source flags instead. */
  subq_api_key: string | null;
  subq_api_key_configured: boolean;
  subq_api_key_source: "admin_override" | "env" | "unset";
  subq_base_url: string | null;
  subq_model: string | null;
  local_vision_pwa_enabled: boolean | null;
  local_vision_effective_pwa_enabled: boolean;
  local_vision_model_id: string | null;
  local_vision_endpoint: string | null;
  /** Write-only: GET returns null; use configured & source flags instead. */
  local_vision_api_key: string | null;
  local_vision_api_key_configured: boolean;
  local_vision_api_key_source: "admin_override" | "env" | "unset";
  updated_at: string | null;
}

export interface TenantControls {
  company_id: string;
  proposal_mode: "automatic_zuri" | "operator_review";
  spatial_map_reads_enabled: boolean;
  community_map_enabled: boolean;
  map_3d_enabled: boolean;
  zaabu_post_trip_enabled: boolean;
  story_experience_enabled: boolean;
  memoir_jobs_enabled: boolean;
  live_community_enabled: boolean;
  scene_publishing_enabled: boolean;
  video_processing_enabled: boolean;
  effective_capabilities: {
    story_experience: boolean;
    memoir_jobs: boolean;
    immersive_map: boolean;
    terrain: boolean;
    zaabu_post_trip: boolean;
    community_map: boolean;
  };
  updated_by: string | null;
  updated_at: string | null;
}

/** `GET /api/admin/company/settings` — the caller's company branding/settings. */
export function fetchAdminCompanySettings(): Promise<AdminCompany> {
  return request<AdminCompany>("/api/admin/company/settings");
}

/** `PUT /api/admin/company/settings` — partial update (name, slug, brand_color,
 *  support_email, booking_url). Returns the updated full company record. */
export function updateAdminCompanySettings(
  data: Record<string, unknown>,
): Promise<AdminCompany> {
  return request<AdminCompany>("/api/admin/company/settings", {
    method: "PUT",
    body: JSON.stringify(data),
  });
}

/** `GET /api/admin/runtime-settings` — global deployment configuration pinned
 *  to the platform default company. */
export function getRuntimeSettings(): Promise<RuntimeSettings> {
  return request<RuntimeSettings>("/api/admin/runtime-settings");
}

/** `PUT /api/admin/runtime-settings` — update global deployment configuration. */
export function updateRuntimeSettings(data: Record<string, unknown>): Promise<RuntimeSettings> {
  return request<RuntimeSettings>("/api/admin/runtime-settings", {
    method: "PUT",
    body: JSON.stringify(data),
  });
}

/** Tenant proposal workflow and staged-feature flags are deliberately separate
 *  from platform deployment settings. */
export function getTenantControls(companyId: string): Promise<TenantControls> {
  return request<TenantControls>(
    `/api/admin/tenant-controls?company_id=${encodeURIComponent(companyId)}`,
  );
}

export function updateTenantControls(
  companyId: string,
  data: Record<string, unknown>,
): Promise<TenantControls> {
  return request<TenantControls>(
    `/api/admin/tenant-controls?company_id=${encodeURIComponent(companyId)}`,
    { method: "PUT", body: JSON.stringify(data) },
  );
}

// -- outfitters (super-admin company management) --------------------------
//
// Distinct from `fetchCompanies`/`fetchCompany` above (public, active-only,
// lightweight — used for the client-portal picker and the existing
// super-admin company-scope selector in Sidebar) and from
// `fetchAdminCompanySettings` (staff, own-company-only). These functions
// back the full Outfitters management screen: list every outfitter
// (including inactive), onboard a new one, and edit any of them. The
// backend 403s these routes for a non-super-admin caller.

/** `GET /api/admin/companies` — every outfitter (super-admin only).
 *  `activeOnly` defaults to false so the management list shows inactive
 *  outfitters too (with a status indicator), unlike the public picker. */
export async function fetchAllCompanies(
  activeOnly = false,
): Promise<AdminCompany[]> {
  const body = await request<{ companies: AdminCompany[] }>(
    `/api/admin/companies?active_only=${activeOnly}`,
  );
  return body.companies ?? [];
}

/** `POST /api/admin/companies` — onboard a brand-new outfitter (super-admin
 *  only). `name` and `slug` are required; everything else optional. */
export function createCompany(
  data: Record<string, unknown>,
): Promise<AdminCompany> {
  return request<AdminCompany>("/api/admin/companies", {
    method: "POST",
    body: JSON.stringify(data),
  });
}

/** `PUT /api/admin/companies/{company_id}` — partially update any outfitter,
 *  including deactivating it (super-admin only). */
export function updateCompany(
  companyId: string,
  data: Record<string, unknown>,
): Promise<AdminCompany> {
  return request<AdminCompany>(
    `/api/admin/companies/${encodeURIComponent(companyId)}`,
    { method: "PUT", body: JSON.stringify(data) },
  );
}

// -- team (escalation agents) ----------------------------------------------
//
// A human escalation recipient scoped to a company. When a case is
// escalated, every active agent for the case's company is notified. No edit
// route exists on the backend — agents are added or removed, not renamed.

export interface EscalationAgent {
  id: string;
  company_id: string;
  user_id: string;
  email: string;
  name: string;
  is_active: boolean;
  created_at: string;
}

/** `GET /api/admin/escalation-agents` — agents for the caller's company
 *  (company-scoped staff), or an explicit `companyId` (super-admin only —
 *  ignored for company-scoped staff, who are always pinned to their own
 *  company). */
export async function fetchEscalationAgents(
  companyId?: string,
): Promise<EscalationAgent[]> {
  const qs = companyId ? `?company_id=${encodeURIComponent(companyId)}` : "";
  const body = await request<{ agents: EscalationAgent[] }>(
    `/api/admin/escalation-agents${qs}`,
  );
  return body.agents ?? [];
}

/** `POST /api/admin/escalation-agents` — add a new escalation agent. */
export function createEscalationAgent(data: {
  user_id: string;
  email: string;
  name: string;
  company_id?: string;
}): Promise<EscalationAgent> {
  return request<EscalationAgent>("/api/admin/escalation-agents", {
    method: "POST",
    body: JSON.stringify(data),
  });
}

/** `DELETE /api/admin/escalation-agents/{agent_id}` — hard delete. Returns
 *  204 No Content, so this bypasses `request<T>()` (which always parses a
 *  JSON body) rather than reusing it like the other `delete*` helpers above,
 *  whose routes return a 200 JSON body. */
export async function deleteEscalationAgent(agentId: string): Promise<void> {
  const token = getToken();
  const headers: Record<string, string> = {};
  if (token) headers["Authorization"] = `Bearer ${token}`;
  const response = await fetch(
    `/api/admin/escalation-agents/${encodeURIComponent(agentId)}`,
    { method: "DELETE", headers },
  );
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

// -- staff accounts (self-serve admin/staff creation) -----------------------
//
// Replaces the CLI-only `deployment/set_staff_claim.py` workflow. Every
// staff member is one of three tiers (mirrors `StaffMe.is_super_admin` /
// `company_id` semantics): super-admin (`company_id: "*"`, full cross-company
// access), company-scoped (`company_id: "\u003cid\u003e"`, one outfitter), or legacy
// (`company_id: null`, created before this feature existed — treated as
// full access for backward compatibility, same as a super-admin for display
// purposes, but distinguished here so the UI can label it accurately).

export interface StaffMember {
  uid: string;
  email: string | null;
  display_name: string | null;
  company_id: string | null;
  is_super_admin: boolean;
  disabled: boolean;
  /** Website role label, when the backend returns one. */
  role?: string | null;
}

/** `GET /api/admin/staff` — every staff account visible to the caller.
 *  Super-admins see every outfitter's staff; company-scoped staff only see
 *  their own company's staff plus any legacy (no `company_id` claim) staff. */
export async function fetchStaff(): Promise<StaffMember[]> {
  const body = await request<{ staff: StaffMember[] }>("/api/admin/staff");
  return body.staff ?? [];
}

/** `POST /api/admin/staff` — create a new Identity Platform user and grant
 *  the `role=staff` claim. `companyId` is only honored for a super-admin
 *  caller onboarding staff into a *different* outfitter than their own — a
 *  company-scoped caller's invitees are always scoped to their own company
 *  regardless of this field. `isSuperAdmin` requires the caller to already
 *  be a super-admin (a 403 otherwise). */
export function createStaff(data: {
  email: string;
  password: string;
  display_name?: string;
  is_super_admin?: boolean;
  company_id?: string;
}): Promise<{ uid: string; email: string; company_id: string | null; is_super_admin: boolean }> {
  return request("/api/admin/staff", {
    method: "POST",
    body: JSON.stringify(data),
  });
}

// -- website CMS --------------------------------------------------------

/** Wrapper the backend returns for any single landing revision (draft,
 *  published, or a historical rollback target). */
export interface WebsiteRevision {
  content: LandingContent;
  version: number;
  status: string;
  created_by: string | null;
  created_at: string | null;
  published_at: string | null;
  published_by: string | null;
  change_note: string | null;
  publish_requested_by: string | null;
  publish_requested_at: string | null;
}

/** Summary row from `GET /api/admin/website/revisions` (no full content). */
export interface WebsiteRevisionSummary {
  version: number;
  status: string;
  created_by: string | null;
  created_at: string | null;
  published_at: string | null;
  published_by: string | null;
  change_note: string | null;
  publish_requested_by: string | null;
  publish_requested_at: string | null;
}

/** Draft returned by `GET /api/admin/website/draft` (content + ETag). */
export interface WebsiteDraft {
  content: LandingContent;
  etag: string | null;
  status: string;
}

/**
 * `GET /api/admin/website/draft` — the current un-published draft. Returns
 * `null` only when the company has no draft row yet (e.g. after a rollback),
 * so the editor falls back to published content as the edit base. The `ETag`
 * header carries the `If-Match` value for autosave.
 */
export async function fetchWebsiteDraft(): Promise<WebsiteDraft | null> {
  try {
    const res = await requestFull<{ content: LandingContent; status?: string }>(
      "/api/admin/website/draft",
    );
    return {
      content: res.body.content,
      status: res.body.status ?? "draft",
      etag: res.headers.get("ETag"),
    };
  } catch (err) {
    if (err instanceof ApiError && err.status === 404) return null;
    throw err;
  }
}

/** `PUT /api/admin/website/draft` — autosave the full `LandingContent`. Sends
 *  `If-Match: <etag>` when a draft ETag is known; a 412 (conflict) or 428
 *  (precondition required) surfaces as an `ApiError` for the caller to recover.
 *  Returns the new ETag. */
export async function autosaveWebsiteDraft(
  content: LandingContent,
  etag: string | null,
): Promise<{ etag: string | null }> {
  const res = await requestFull<{ content: LandingContent }>("/api/admin/website/draft", {
    method: "PUT",
    headers: etag ? { "If-Match": etag } : {},
    body: JSON.stringify(content),
  });
  return { etag: res.headers.get("ETag") };
}

/** `GET /api/admin/website/published` — the current published revision, or
 *  `null` if nothing has been published yet. The endpoint wraps the revision
 *  in a `{ published: … }` envelope. */
export async function fetchWebsitePublished(): Promise<WebsiteRevision | null> {
  try {
    const body = await request<{ published?: WebsiteRevision }>("/api/admin/website/published");
    return body?.published ?? null;
  } catch (err) {
    if (err instanceof ApiError && err.status === 404) return null;
    throw err;
  }
}

/** `POST /api/admin/website/publish` — publish the draft (optional change
 *  note). Returns the new published revision. */
export function publishWebsite(change_note?: string): Promise<WebsiteRevision> {
  return request("/api/admin/website/publish", {
    method: "POST",
    body: JSON.stringify(change_note ? { change_note } : {}),
  });
}

/** `POST /api/admin/website/rollback` — restore a historical revision as the
 *  new published content. */
export function rollbackWebsite(version: number): Promise<WebsiteRevision> {
  return request("/api/admin/website/rollback", {
    method: "POST",
    body: JSON.stringify({ version }),
  });
}

/** `GET /api/admin/website/revisions` — revision list (summary rows). */
export async function fetchWebsiteRevisions(): Promise<WebsiteRevisionSummary[]> {
  const body = await request<unknown>("/api/admin/website/revisions");
  if (body && typeof body === "object" && Array.isArray((body as { revisions?: unknown }).revisions)) {
    return (body as { revisions: WebsiteRevisionSummary[] }).revisions;
  }
  return [];
}

/** `GET /api/admin/website/revisions/{version}` — one full revision. */
export function fetchWebsiteRevision(version: number | string): Promise<WebsiteRevision> {
  return request(`/api/admin/website/revisions/${encodeURIComponent(String(version))}`);
}

/** `POST /api/admin/website/request-publish` — mark the draft as requesting
 *  publish review (used by Editor-tier staff without `website:publish`). */
export function requestWebsitePublish(): Promise<unknown> {
  return request("/api/admin/website/request-publish", { method: "POST" });
}

/** A row in the website media library (`/api/admin/website/media`). */
export interface WebsiteMedia {
  id: string;
  kind: "image" | "logo" | "poster" | "favicon";
  mime_type: string;
  byte_size: number;
  sha256: string;
  width: number | null;
  height: number | null;
  alt_text: string | null;
  created_at: string | null;
  created_by: string | null;
  /** Same-origin renditions consumed by the landing renderer/schema. */
  urls: { src800: string; src1600: string };
  in_use: boolean;
}

/** `GET /api/admin/website/media` — tenant media library, newest first. */
export function fetchWebsiteMedia(kind?: string): Promise<WebsiteMedia[]> {
  const qs = kind ? `?kind=${encodeURIComponent(kind)}` : "";
  return request<WebsiteMedia[]>(`/api/admin/website/media${qs}`);
}

/** `POST /api/admin/website/media` — upload an image into the website library
 *  (multipart; the server renders src800/src1600 WebP). */
export async function uploadWebsiteMedia(
  file: File,
  opts: { kind?: string; alt_text?: string } = {},
): Promise<WebsiteMedia> {
  const form = new FormData();
  form.append("file", file);
  form.append("kind", opts.kind ?? "image");
  if (opts.alt_text) form.append("alt_text", opts.alt_text);

  const token = getToken();
  const headers: Record<string, string> = {};
  if (token) headers["Authorization"] = `Bearer ${token}`;

  const response = await fetch("/api/admin/website/media", { method: "POST", headers, body: form });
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
  return response.json() as Promise<WebsiteMedia>;
}

/** `PUT /api/admin/website/media/{id}` — update metadata (alt text). */
export function updateWebsiteMedia(
  id: string,
  data: { alt_text?: string },
): Promise<WebsiteMedia> {
  return request<WebsiteMedia>(`/api/admin/website/media/${encodeURIComponent(id)}`, {
    method: "PUT",
    body: JSON.stringify(data),
  });
}

/** `DELETE /api/admin/website/media/{id}` — soft delete (409 if still used). */
export async function deleteWebsiteMedia(id: string): Promise<void> {
  await request<{ id: string; deleted: boolean }>(
    `/api/admin/website/media/${encodeURIComponent(id)}`,
    { method: "DELETE" },
  );
}

// -- immersive map provider control plane (Task 12) -------------------------
//
// Secret references are Secret Manager resource names only: no API ever
// returns credential values, and probe failures arrive pre-redacted.

export type MapProviderId =
  | "google-photoreal-direct"
  | "google-photoreal-ion"
  | "ion-bing-aerial"
  | "ion-bing-labels"
  | "esri-satellite"
  | "mapbox-globe"
  | "mapbox-satellite"
  | "osm-standard"
  | "offline-raster"
  | "offline-story";

export interface MapProviderConfig {
  provider_id: MapProviderId;
  scope: "tenant" | "global";
  tenant_id: string | null;
  enabled: boolean;
  precedence: number;
  secret_reference: string | null;
  approved_endpoints: string[];
  entitlement_status: string;
  budget_config: Record<string, unknown>;
  config_revision: number;
  last_probe_status: string | null;
  last_probe_detail: string | null;
  last_probe_at: string | null;
  updated_by: string | null;
  updated_at: string | null;
  effective_health?: string;
  effective_reason?: string | null;
}

export interface MapProvidersResponse {
  scope: "tenant" | "global";
  tenant_id: string | null;
  providers: MapProviderConfig[];
}

export interface MapLayerConfig {
  layer_id: string;
  enabled: boolean;
  config: Record<string, unknown>;
  revision: number;
}

export interface MapPresetConfig {
  preset_id: string;
  enabled: boolean;
  values: Record<string, unknown>;
  revision: number;
}

export interface MapSafetySnapshot {
  scope: string;
  tenant_id: string | null;
  flags: {
    live_community_enabled: boolean;
    scene_publishing_enabled: boolean;
    video_processing_enabled: boolean;
  };
  effective_capabilities: Record<string, boolean>;
  exclusion_policies: {
    id: string;
    name: string;
    version: number;
    status: string;
    buffer_m: number | null;
    geofence_version_ids: string[];
    zone_labels: string[];
    approved_by: string | null;
    created_at: string | null;
  }[];
  reports: {
    id: string;
    subject_ref: string;
    reason: string;
    status: string;
    reviewed_by: string | null;
    created_at: string | null;
  }[];
  recent_audit: {
    action: string;
    object_type: string;
    object_id: string;
    actor: string | null;
    created_at: string | null;
  }[];
}

export interface MapModelAsset {
  id: string;
  asset_type: string;
  storage_ref: string;
  sha256: string;
  license_url: string;
  rights: Record<string, unknown>;
  metadata: Record<string, unknown>;
  status: string;
  created_at: string | null;
}

export interface MapScene {
  scene_id: string;
  case_id: string;
  scene_key: string;
  version: number;
  source_revision: string;
  title: string;
  status: "draft" | "in_review" | "published" | "revoked";
  audience: string;
  reviewer: string | null;
  config: Record<string, unknown>;
  revision: number;
  published_at: string | null;
  shots: {
    shot_id: string;
    ordinal: number;
    kind: string;
    stop_id: string | null;
    title: string | null;
    camera_intent: Record<string, unknown>;
    layer_intent: Record<string, unknown>;
    media_asset_id: string | null;
    caption: string | null;
    duration_ms: number;
  }[];
}

function mapScopeQuery(companyId: string | null): string {
  // Omitting company_id requests platform-global scope (super-admin only).
  return companyId ? `?company_id=${encodeURIComponent(companyId)}` : "";
}

export function getMapProviders(companyId: string | null): Promise<MapProvidersResponse> {
  return request<MapProvidersResponse>(`/api/admin/map-providers${mapScopeQuery(companyId)}`);
}

export function putMapProviders(
  companyId: string | null,
  providers: Record<string, unknown>[],
): Promise<MapProvidersResponse> {
  return request<MapProvidersResponse>(`/api/admin/map-providers${mapScopeQuery(companyId)}`, {
    method: "PUT",
    body: JSON.stringify({ providers }),
  });
}

export function mapProviderAction(
  providerId: string,
  action: "probe" | "rotate-reference",
  companyId: string | null,
  body: Record<string, unknown>,
): Promise<MapProviderConfig> {
  return request<MapProviderConfig>(
    `/api/admin/map-providers/${encodeURIComponent(providerId)}/actions/${action}${mapScopeQuery(companyId)}`,
    { method: "POST", body: JSON.stringify(body) },
  );
}

export function getMapLayers(companyId: string): Promise<{ layers: MapLayerConfig[] }> {
  return request<{ layers: MapLayerConfig[] }>(`/api/admin/map-layers${mapScopeQuery(companyId)}`);
}

export function putMapLayers(
  companyId: string,
  layers: Record<string, unknown>[],
): Promise<{ layers: MapLayerConfig[] }> {
  return request<{ layers: MapLayerConfig[] }>(`/api/admin/map-layers${mapScopeQuery(companyId)}`, {
    method: "PUT",
    body: JSON.stringify({ layers }),
  });
}

export function getMapPresets(companyId: string): Promise<{ presets: MapPresetConfig[] }> {
  return request<{ presets: MapPresetConfig[] }>(`/api/admin/map-presets${mapScopeQuery(companyId)}`);
}

export function putMapPresets(
  companyId: string,
  presets: Record<string, unknown>[],
): Promise<{ presets: MapPresetConfig[] }> {
  return request<{ presets: MapPresetConfig[] }>(`/api/admin/map-presets${mapScopeQuery(companyId)}`, {
    method: "PUT",
    body: JSON.stringify({ presets }),
  });
}

export function getMapSafety(companyId: string): Promise<MapSafetySnapshot> {
  return request<MapSafetySnapshot>(`/api/admin/map-safety${mapScopeQuery(companyId)}`);
}

export function putMapSafety(
  companyId: string,
  body: Record<string, unknown>,
): Promise<MapSafetySnapshot["flags"]> {
  return request<MapSafetySnapshot["flags"]>(`/api/admin/map-safety${mapScopeQuery(companyId)}`, {
    method: "PUT",
    body: JSON.stringify(body),
  });
}

export function getMapModels(): Promise<{ assets: MapModelAsset[] }> {
  return request<{ assets: MapModelAsset[] }>("/api/admin/map-models");
}

export function createMapModel(body: Record<string, unknown>): Promise<MapModelAsset> {
  return request<MapModelAsset>("/api/admin/map-models", {
    method: "POST",
    body: JSON.stringify(body),
  });
}

export function mapModelAction(
  assetId: string,
  action: "approve" | "revoke",
): Promise<MapModelAsset> {
  return request<MapModelAsset>(`/api/admin/map-models/${encodeURIComponent(assetId)}/actions/${action}`, {
    method: "POST",
  });
}

export function listCaseScenes(caseId: string): Promise<{ scenes: MapScene[] }> {
  return request<{ scenes: MapScene[] }>(`/api/cases/${encodeURIComponent(caseId)}/scenes`);
}

export function createSceneDraft(caseId: string, body: Record<string, unknown>): Promise<MapScene> {
  return request<MapScene>(`/api/admin/cases/${encodeURIComponent(caseId)}/scenes/drafts`, {
    method: "POST",
    body: JSON.stringify(body),
  });
}

export function updateScene(sceneId: string, body: Record<string, unknown>): Promise<MapScene> {
  return request<MapScene>(`/api/admin/scenes/${encodeURIComponent(sceneId)}`, {
    method: "PUT",
    body: JSON.stringify(body),
  });
}

export function sceneAction(
  sceneId: string,
  action: "review" | "publish" | "revoke",
  expectedRevision: number,
): Promise<MapScene> {
  return request<MapScene>(`/api/admin/scenes/${encodeURIComponent(sceneId)}/actions/${action}`, {
    method: "POST",
    body: JSON.stringify({ expected_revision: expectedRevision }),
  });
}

// -- AI PDF Document Ingestion -------------------------------------------

export interface PdfKeyFact {
  label: string;
  value: string;
}

export interface PdfExtractionResult {
  filename: string;
  size_bytes: number;
  page_count: number;
  pages_extracted: number;
  text: string;
  char_count: number;
  truncated: boolean;
  is_scanned: boolean;
  is_encrypted: boolean;
  needs_ocr: boolean;
  engine: string;
  warnings: string[];
}

export interface PdfDocumentAnalysis {
  summary: string;
  document_category: string;
  key_facts: PdfKeyFact[];
  action_items: string[];
  dates: string[];
  amounts: string[];
  reference_codes: string[];
  confidence: number;
  evaluator: string;
}

export interface PdfIngestionResult {
  filename: string;
  doc_kind: string;
  title: string;
  size_bytes: number;
  status: "ok" | "scanned_needs_ocr" | "encrypted";
  extraction: PdfExtractionResult;
  analysis: PdfDocumentAnalysis;
}

export async function ingestAdminPdf(
  file: File,
  options?: { docKind?: string; title?: string; companyId?: string | null },
): Promise<PdfIngestionResult> {
  const token = getToken();
  const fd = new FormData();
  fd.append("file", file);
  fd.append("doc_kind", options?.docKind || "general");
  fd.append("title", options?.title || "");
  if (options?.companyId) {
    fd.append("company_id", options.companyId);
  }

  const headers: Record<string, string> = {};
  if (token) headers["Authorization"] = `Bearer ${token}`;

  const response = await fetch("/api/admin/documents/ingest-pdf", {
    method: "POST",
    headers,
    body: fd,
  });

  const rawText = await response.text();
  let body: unknown;
  try {
    body = rawText ? JSON.parse(rawText) : undefined;
  } catch {
    body = undefined;
  }

  if (!response.ok) {
    if (response.status === 413) {
      throw new ApiError(
        413,
        "PDF is too large for upload. Please compress under 4.5 MB and retry.",
        body,
      );
    }
    const detail = (body as { detail?: unknown } | undefined)?.detail ?? response.statusText;
    const message = typeof detail === "string" ? detail : JSON.stringify(detail);
    throw new ApiError(response.status, message, body);
  }

  return body as PdfIngestionResult;
}
