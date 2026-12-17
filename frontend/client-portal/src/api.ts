/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Thin fetch wrapper for the Safari client portal, mirroring the shape of
 * `frontend/live-onboarding/src/api.ts` in the new-hire-onboarding reference
 * app. All calls attach `Authorization: Bearer <token>` when a token is
 * present in `localStorage` (magic-link session or `?t=` proposal token is
 * passed as a query param instead, per `app/auth.py::require_case_access`).
 */

import type {
  AuthSessionResponse,
  CaseEnvelope,
  CaseEventsEnvelope,
  ChatContext,
  ChatFrame,
  CampfireMessagesPage,
  CampfireThreadMessage,
  DestinationWeather,
  FindCaseResponse,
  LocationSharingScope,
  MagicLinkResponse,
  JourneyStoryPage,
  ImmersiveMapConfig,
  ReplayShotsResponse,
  MemoirPreview,
  MemoirStatus,
  SafariCase,
  SightingPostInput,
  StoryProgress,
  TrackerSightingsResponse,
  TrailCompanionsResponse,
  TrailEncounterRequest,
  TravelDocumentType,
} from "./types";

export type { CaseEnvelope };
import { loadSnapshot, saveSnapshot } from "./offline/caseCache";
import {
  loadOfflineGuide,
  saveOfflineGuide,
  type OfflineGuidePayload,
} from "./offline/offlineGuideCache";
import { resolveClientPortalUrl } from "./lib/assetUrl";

const TOKEN_STORAGE_KEY = "safari_client_token";
let memoryToken: string | null = null;

export function getStoredToken(): string | null {
  try {
    const stored = localStorage.getItem(TOKEN_STORAGE_KEY);
    if (stored) {
      memoryToken = stored;
      return stored;
    }
  } catch {
    // localStorage unavailable (private mode / in-app WebView etc.) — fallback to in-memory token.
  }
  return memoryToken;
}

export function setStoredToken(token: string | null): void {
  memoryToken = token;
  try {
    if (token) {
      localStorage.setItem(TOKEN_STORAGE_KEY, token);
    } else {
      localStorage.removeItem(TOKEN_STORAGE_KEY);
    }
  } catch {
    // localStorage unavailable (private mode etc.) — memoryToken still retains session auth.
  }
}

function authHeaders(): Record<string, string> {
  const token = getStoredToken();
  return token ? { Authorization: `Bearer ${token}` } : {};
}

/**
 * POST/GET JSON with the stored bearer credential (exported for the Task 14
 * telemetry transport, which needs the same auth/base handling without
 * duplicating it).
 */
export async function requestJson<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await fetch(url, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...authHeaders(),
      ...(init?.headers ?? {}),
    },
  });

  if (!response.ok) {
    let detail = "";
    try {
      const body = await response.json();
      detail = body?.detail ? ` — ${body.detail}` : "";
    } catch {
      // response body was not JSON; ignore.
    }
    throw new Error(`${response.status} ${response.statusText}${detail}`);
  }

  return response.json() as Promise<T>;
}

/**
 * Mirror a successful case envelope into the offline snapshot cache. Best
 * effort only — IndexedDB may be unavailable (private mode, quota) and that
 * must never break an otherwise-successful fetch, so the error is swallowed.
 */
async function persistSnapshot(envelope: CaseEnvelope): Promise<void> {
  try {
    await saveSnapshot(envelope);
  } catch {
    // IndexedDB unavailable — best effort only; the online fetch still wins.
  }
}

/**
 * Attach the snapshot piggyback to a case-envelope promise: on success the
 * envelope is cached for offline render before it is handed back; on failure
 * the rejection propagates untouched (no snapshot is written). Used by every
 * `getCase` / mutation so offline data stays fresh without callers remembering.
 */
function cacheEnvelope<T extends CaseEnvelope>(envelope: Promise<T>): Promise<T> {
  return envelope.then(async (env) => {
    await persistSnapshot(env);
    return env;
  });
}

/**
 * Error carrying the HTTP status so the outbox flush can classify a failure
 * without parsing a message string. `status === 0` means a network failure
 * (no response reached the client). Thrown by `postSighting`'s multipart path.
 */
export class HttpError extends Error {
  readonly status: number;

  constructor(status: number, message: string) {
    super(message);
    this.name = "HttpError";
    this.status = status;
  }
}

/**
 * POST a `FormData` body (multipart) and parse JSON on success. Unlike
 * `requestJson`, no `Content-Type` is set — the browser must set the
 * multipart boundary itself. A network failure throws `HttpError(0, …)`; a
 * non-2xx throws `HttpError(status, …)` with the server `detail` appended.
 */
async function sendMultipart<T>(url: string, form: FormData): Promise<T> {
  let response: Response;
  try {
    response = await fetch(url, {
      method: "POST",
      headers: { ...authHeaders() },
      body: form,
    });
  } catch (err) {
    throw new HttpError(0, err instanceof Error ? err.message : "network error");
  }

  if (!response.ok) {
    let detail = "";
    try {
      const body = await response.json();
      if (body?.detail) {
        detail =
          typeof body.detail === "string"
            ? ` — ${body.detail}`
            : ` — ${JSON.stringify(body.detail)}`;
      }
    } catch {
      // non-JSON body — ignore
    }
    throw new HttpError(response.status, `${response.status} ${response.statusText}${detail}`);
  }

  return (await response.json()) as T;
}

// ---------------------------------------------------------------------------
// Cases
// ---------------------------------------------------------------------------

export type CreateCaseInput = {
  name?: string;
  email?: string;
  phone?: string;
  country?: string;
  source?: string;
};

export function createCase(input: CreateCaseInput): Promise<CaseEnvelope> {
  return cacheEnvelope(
    requestJson<CaseEnvelope>("/api/cases", {
      method: "POST",
      body: JSON.stringify(input),
    }),
  );
}

/**
 * Fetch the authoritative case payload. `proposalToken`, when supplied, is
 * appended as `?t=` so a proposal-link visitor without a login session can
 * still resolve the case per `require_case_access`'s proposal-token grant.
 */
export function getCase(caseId: string, proposalToken?: string | null): Promise<CaseEnvelope> {
  const query = proposalToken ? `?t=${encodeURIComponent(proposalToken)}` : "";
  return cacheEnvelope(
    requestJson<CaseEnvelope>(`/api/cases/${encodeURIComponent(caseId)}${query}`),
  );
}

export function getCaseEvents(caseId: string): Promise<CaseEventsEnvelope> {
  return requestJson<CaseEventsEnvelope>(`/api/cases/${encodeURIComponent(caseId)}/events`);
}

const journeyStoryCache = new Map<string, { etag: string; page: JourneyStoryPage }>();

export async function getJourneyStory(
  caseId: string,
  options: {
    cursor?: string;
    limit?: number;
    proposalToken?: string | null;
    signal?: AbortSignal;
  } = {},
): Promise<JourneyStoryPage> {
  const params = new URLSearchParams();
  if (options.cursor) params.set("cursor", options.cursor);
  if (options.limit != null) params.set("limit", String(options.limit));
  if (options.proposalToken) params.set("t", options.proposalToken);
  const query = params.size ? `?${params.toString()}` : "";
  const cacheKey = `${caseId}:${options.cursor ?? "first"}:${options.limit ?? 50}`;
  const cached = journeyStoryCache.get(cacheKey);
  const response = await fetch(
    `/api/cases/${encodeURIComponent(caseId)}/story${query}`,
    {
      headers: {
        ...authHeaders(),
        ...(cached ? { "If-None-Match": cached.etag } : {}),
      },
      signal: options.signal,
    },
  );
  if (response.status === 304 && cached) return cached.page;
  if (!response.ok) {
    let detail = "";
    try {
      const body = await response.json();
      detail = body?.detail ? ` — ${body.detail}` : "";
    } catch {
      // Non-JSON response; preserve the HTTP status.
    }
    throw new Error(`${response.status} ${response.statusText}${detail}`);
  }
  const page = (await response.json()) as JourneyStoryPage;
  const etag = response.headers.get("ETag");
  if (etag) journeyStoryCache.set(cacheKey, { etag, page });
  return page;
}

/** Requested only after explicit opt-in; absent server configuration fails closed. */
export function getImmersiveMapConfig(caseId: string, proposalToken?: string | null): Promise<ImmersiveMapConfig> {
  const query = proposalToken ? `?t=${encodeURIComponent(proposalToken)}` : "";
  return requestJson<ImmersiveMapConfig>(`/api/cases/${encodeURIComponent(caseId)}/story/replay-config${query}`);
}

/** Authorized, coordinate-free authored replay shots. Empty when disabled or unpublished. */
export function getReplayShots(caseId: string, proposalToken?: string | null): Promise<ReplayShotsResponse> {
  const query = proposalToken ? `?t=${encodeURIComponent(proposalToken)}` : "";
  return requestJson<ReplayShotsResponse>(`/api/cases/${encodeURIComponent(caseId)}/replay-shots${query}`);
}

export type ClientAction = "proposal_viewed" | "proposal_accepted" | "revision_requested";

export function postClientAction(
  caseId: string,
  action: ClientAction,
  detail: Record<string, unknown> = {},
): Promise<CaseEnvelope> {
  return cacheEnvelope(
    requestJson<CaseEnvelope>("/api/webhooks/client-action", {
      method: "POST",
      body: JSON.stringify({ case_id: caseId, action, detail }),
    }),
  );
}

// ---------------------------------------------------------------------------
// Payment link — GET /api/cases/{id}/payment-link (Task 9 addition, see
// app/fast_api_app.py) — client-facing equivalent of the internal
// generate_payment_link tool, gated the same way as every other
// client-facing case route (bearer token or proposal ?t= token).
// ---------------------------------------------------------------------------

export type PaymentLinkResponse = {
  checkout_url: string;
  checkout_session_id: string;
  amount_usd: number;
  kind?: "deposit" | "balance" | "extra_settlement";
};

export function getPaymentLink(
  caseId: string,
  proposalToken?: string | null,
  opts?: { kind?: "deposit" | "balance" | "extra_settlement"; amountUsd?: number },
): Promise<PaymentLinkResponse> {
  const params = new URLSearchParams();
  if (proposalToken) params.set("t", proposalToken);
  if (opts?.kind) params.set("kind", opts.kind);
  if (opts?.amountUsd != null && opts.amountUsd > 0) {
    params.set("amount_usd", String(Math.round(opts.amountUsd)));
  }
  const query = params.size ? `?${params.toString()}` : "";
  return requestJson<PaymentLinkResponse>(`/api/cases/${encodeURIComponent(caseId)}/payment-link${query}`);
}

export function folioStatementUrl(
  caseId: string,
  format: "html" | "pdf",
  proposalToken?: string | null,
): string {
  const suffix = format === "pdf" ? "/statement/pdf" : "/statement";
  const query = proposalToken ? `?t=${encodeURIComponent(proposalToken)}` : "";
  return `/api/cases/${encodeURIComponent(caseId)}/folio${suffix}${query}`;
}

export type PaymentSubmissionMethod = "mobile_money" | "bank_transfer" | "cash";

export type PaymentSubmissionRequest = {
  method: PaymentSubmissionMethod;
  kind?: "deposit" | "balance" | "extra_settlement";
  amount_usd?: number;
  provider_label: string;
  phone_number?: string;
  reference?: string;
  preferred_date?: string;
  notes?: string;
};

export type PaymentSubmissionResponse = {
  status: string;
  submission: {
    method: PaymentSubmissionMethod;
    kind?: "deposit" | "balance" | "extra_settlement";
    provider_label: string;
    deposit_usd: number;
    amount_usd?: number;
    phone_number?: string | null;
    reference?: string | null;
    preferred_date?: string | null;
    notes?: string | null;
    verified: boolean;
    submitted_at: string;
  };
  case: SafariCase;
};

export async function submitPaymentNotice(
  caseId: string,
  payload: PaymentSubmissionRequest,
  proposalToken?: string | null,
): Promise<PaymentSubmissionResponse> {
  const query = proposalToken ? `?t=${encodeURIComponent(proposalToken)}` : "";
  const resp = await requestJson<PaymentSubmissionResponse>(
    `/api/cases/${encodeURIComponent(caseId)}/payment-submission${query}`,
    {
      method: "POST",
      body: JSON.stringify(payload),
    },
  );
  await persistSnapshot({ case: resp.case });
  return resp;
}

// ---------------------------------------------------------------------------
// Companies (plan §Phase C Task 18) — public outfitter picker + branding.
// `GET /api/companies` exposes only lightweight branding fields (name, slug,
// brand_color, support_email); the picker also renders the richer card fields
// from the approved mockup (tagline, region chips, star rating) when the
// endpoint returns them — they stay optional so the picker degrades honestly
// and is never fabricated client-side. `GET /api/companies/{slug}` returns the
// full branding set (logo artifact, booking url) used to restyle the app shell.
// ---------------------------------------------------------------------------

export type Company = {
  id: string;
  name: string;
  slug: string;
  brand_color: string | null;
  support_email: string | null;
  tagline?: string | null;
  regions?: string[];
  rating?: number;
  review_count?: number;
  /** Uploaded logo image URL (MediaAssetORM-backed), or null when the
   *  outfitter has not uploaded a logo yet -- CompanyPicker falls back to
   *  its initial-letter/gradient mark in that case. */
  logo_url?: string | null;
};

export type CompanyBranding = {
  id: string;
  name: string;
  slug: string;
  brand_color: string | null;
  logo_artifact_id: string | null;
  /** Uploaded logo image URL, sourced from MediaAssetORM via
   *  `_fetch_hero_images_by_entity("company", ...)`. `logo_artifact_id`
   *  above is legacy/unpopulated (see `_company_dict` in fast_api_app.py);
   *  this field is the one that actually resolves to a real image. */
  logo_url?: string | null;
  support_email: string | null;
  booking_url: string | null;
  /** True once the backend ships per-company landing opt-in. Replaces the
   *  hardcoded `LANDING_OUTFITTER_SLUGS` list (which remains the fallback
   *  until this flag is populated). */
  landing_enabled?: boolean;
};

export function listCompanies(): Promise<{ companies: Company[] }> {
  return requestJson<{ companies: Company[] }>("/api/companies");
}

export function getCompanyBySlug(slug: string): Promise<CompanyBranding> {
  return requestJson<CompanyBranding>(`/api/companies/${encodeURIComponent(slug)}`);
}

/** Staff token written by the admin portal on the shared origin. Used only
 *  for CMS preview requests (`?preview=<revision>` / `?revision=<…>`); never
 *  attached to normal visitor fetches. */
function getFirebaseStaffToken(): string | null {
  try {
    return localStorage.getItem("firebase_token");
  } catch {
    return null;
  }
}

export type LandingContentFetch = {
  content: unknown;
};

/**
 * Fetch a company's landing content. By default this returns the published
 * revision; pass `revision` ("draft" or a numeric version) to preview, which
 * also attaches the admin portal's `firebase_token` as a Bearer header when
 * present (same-origin staff preview). Throws on any non-2xx (incl. 404) so
 * the caller can fall back to the static compiled content.
 */
export async function getLandingContent(
  slug: string,
  opts: { revision?: string | null } = {},
): Promise<LandingContentFetch> {
  const query = opts.revision ? `?revision=${encodeURIComponent(opts.revision)}` : "";
  const staffToken = opts.revision ? getFirebaseStaffToken() : null;
  const response = await fetch(`/api/companies/${encodeURIComponent(slug)}/landing${query}`, {
    headers: {
      "Content-Type": "application/json",
      ...(staffToken ? { Authorization: `Bearer ${staffToken}` } : {}),
    },
  });

  if (!response.ok) {
    let detail = "";
    try {
      const body = await response.json();
      detail = body?.detail ? ` — ${body.detail}` : "";
    } catch {
      // non-JSON body — ignore
    }
    throw new Error(`${response.status} ${response.statusText}${detail}`);
  }

  const body = await response.json();
  // The endpoint wraps the payload as { schema_version, version, status, content };
  // the landing loader/normaliser wants the nested content document itself.
  const content =
    body && typeof body === "object" && "content" in body ? body.content : body;
  return { content };
}

/** Resolve an outfitter's branding by company id (rather than slug). Used
 *  when a case is loaded directly from a shared/proposal/magic link
 *  (`?case_id=...`) with no prior CompanyPicker selection — the only
 *  branding source available at that point is the loaded case's own
 *  `company_id`. */
export function getCompanyById(companyId: string): Promise<CompanyBranding> {
  return requestJson<CompanyBranding>(`/api/companies/by-id/${encodeURIComponent(companyId)}`);
}

// ---------------------------------------------------------------------------
// Chat (SSE) — per app/chat_service.py's documented frame contract
// ---------------------------------------------------------------------------

/**
 * POST one chat turn and stream back SSE frames via `onFrame`, calling
 * `onDone` once the stream closes. Per the honest-UI contract, callers must
 * only trust the terminal `case_update` frame (or a fresh `getCase` call) —
 * never intermediate `agent_event` frames — for `current_step`.
 *
 * `context`, when supplied, reflects what is actually on screen (plan §5/§7)
 * and is sent as-is in the POST body; the server sanitizes/whitelists it
 * (see `app/chat_service.py::ChatContext`) — this client never needs to.
 *
 * Returns a promise that resolves once the stream ends (normally or via a
 * network error) so callers can `await` a full turn if desired.
 */
export type PersistedChatMessage = {
  id: string;
  role: "user" | "assistant";
  text: string;
  timestamp?: number | null;
};

export function getChatHistory(
  caseId: string,
  proposalToken?: string | null,
): Promise<{ messages: PersistedChatMessage[] }> {
  const query = proposalToken ? `?t=${encodeURIComponent(proposalToken)}` : "";
  return requestJson<{ messages: PersistedChatMessage[] }>(
    `/api/cases/${encodeURIComponent(caseId)}/chat/messages${query}`,
  );
}

export async function streamChatTurn(
  caseId: string,
  message: string,
  onFrame: (frame: ChatFrame) => void,
  context?: ChatContext | null,
): Promise<void> {
  const response = await fetch(`/api/cases/${encodeURIComponent(caseId)}/chat`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      ...authHeaders(),
    },
    body: JSON.stringify(context ? { message, context } : { message }),
  });

  if (!response.ok || !response.body) {
    let detail = "";
    try {
      const body = await response.json();
      detail = body?.detail ? ` — ${body.detail}` : "";
    } catch {
      // ignore
    }
    throw new Error(`${response.status} ${response.statusText}${detail}`);
  }

  await readSseFrames(response.body, onFrame);
}

export function getCampfireMessages(
  caseId: string,
  cursor?: string | null,
): Promise<CampfireMessagesPage> {
  const search = cursor ? `?cursor=${encodeURIComponent(cursor)}` : "";
  return requestJson<CampfireMessagesPage>(
    `/api/cases/${encodeURIComponent(caseId)}/campfire/messages${search}`,
  );
}

export async function streamCampfireMessage(
  caseId: string,
  input: {
    client_turn_id: string;
    message: string;
    mode?: "send" | "save_only";
    prompt_id?: string;
    stop_id?: string;
    attachment_ids?: string[];
  },
  onFrame: (frame: ChatFrame) => void,
): Promise<void> {
  const response = await fetch(`/api/cases/${encodeURIComponent(caseId)}/campfire/messages`, {
    method: "POST",
    headers: { "Content-Type": "application/json", ...authHeaders() },
    body: JSON.stringify(input),
  });
  if (!response.ok || !response.body) {
    let detail = "";
    try {
      detail = ` — ${(await response.json()).detail ?? ""}`;
    } catch {
      // Keep the HTTP status useful when a proxy returned a non-JSON error.
    }
    throw new Error(`${response.status} ${response.statusText}${detail}`);
  }
  await readSseFrames(response.body, onFrame);
}

export function updateCampfireMessage(
  caseId: string,
  messageId: string,
  input: {
    expected_revision: number;
    reviewed_text?: string | null;
    include_in_memoir?: boolean;
    card_hidden?: boolean;
  },
): Promise<{ message: CampfireThreadMessage; case: SafariCase }> {
  return requestJson(`/api/cases/${encodeURIComponent(caseId)}/campfire/messages/${encodeURIComponent(messageId)}`, {
    method: "PATCH",
    body: JSON.stringify(input),
  });
}

/** Parse fragmented and multiline SSE events. Unknown event types remain
 * forward-compatible ChatFrames and are intentionally delivered to callers. */
async function readSseFrames(
  body: ReadableStream<Uint8Array>,
  onFrame: (frame: ChatFrame) => void,
): Promise<void> {
  const reader = body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  const consume = (rawEvent: string): void => {
    const data = rawEvent
      .split(/\r?\n/)
      .filter((line) => line.startsWith("data:"))
      .map((line) => line.slice(5).trimStart())
      .join("\n");
    if (!data) return;
    try { onFrame(JSON.parse(data) as ChatFrame); } catch { /* malformed frame */ }
  };
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let boundary = buffer.search(/\r?\n\r?\n/);
    while (boundary >= 0) {
      const event = buffer.slice(0, boundary);
      const separator = buffer.match(/^.{0,}[\s\S]*?(\r?\n\r?\n)/)?.[1].length ?? 2;
      buffer = buffer.slice(boundary + separator);
      consume(event);
      boundary = buffer.search(/\r?\n\r?\n/);
    }
  }
  if (buffer.trim()) consume(buffer);
}

// ---------------------------------------------------------------------------
// Auth (magic link)
// ---------------------------------------------------------------------------

export function sendMagicLink(email: string): Promise<MagicLinkResponse> {
  return requestJson<MagicLinkResponse>("/api/auth/magic-link", {
    method: "POST",
    body: JSON.stringify({ email }),
  });
}

/** "I don't have my case ID or email link" recovery (Item E). Always resolves
 *  to the same generic `{status: "sent"}` shape regardless of whether a case
 *  was found for `email` — see `app/fast_api_app.py::find_case_by_email`'s
 *  docstring for why this is intentionally non-committal. */
export function findCaseByEmail(email: string): Promise<FindCaseResponse> {
  return requestJson<FindCaseResponse>("/api/auth/find-case", {
    method: "POST",
    body: JSON.stringify({ email }),
  });
}

export function createAuthSession(
  input: { id_token?: string; dev_token?: string },
): Promise<AuthSessionResponse> {
  return requestJson<AuthSessionResponse>("/api/auth/session", {
    method: "POST",
    body: JSON.stringify(input),
  });
}

// ---------------------------------------------------------------------------
// Pre-departure — checklist item PATCH, travel-date PUT (Task 8 additions,
// see app/fast_api_app.py). Both return the fresh authoritative case
// payload; per the honest-UI contract, PreDepartureView renders only from
// that returned payload, never optimistically.
// ---------------------------------------------------------------------------

/**
 * Tick (or untick) one PRE_DEPARTURE readiness checklist item. Returns the
 * fresh authoritative case payload — 404 for an unknown `itemKey`, 409 if
 * the checklist hasn't been seeded yet or on a lost-update race.
 */
export function updateChecklistItem(
  caseId: string,
  itemKey: string,
  status: "done" | "pending",
  note?: string,
): Promise<CaseEnvelope> {
  return cacheEnvelope(
    requestJson<CaseEnvelope>(
      `/api/cases/${encodeURIComponent(caseId)}/checklist/${encodeURIComponent(itemKey)}`,
      {
        method: "PATCH",
        body: JSON.stringify({ status, ...(note !== undefined ? { note } : {}) }),
      },
    ),
  );
}

/**
 * Set (or update) the case's departure date. Returns the fresh authoritative
 * case payload — 400 if `travelDate` is in the past, 409 on a lost-update
 * race. `travelDate` must be an ISO `YYYY-MM-DD` string.
 */
export function setTravelDate(caseId: string, travelDate: string): Promise<CaseEnvelope> {
  return cacheEnvelope(
    requestJson<CaseEnvelope>(`/api/cases/${encodeURIComponent(caseId)}/travel-date`, {
      method: "PUT",
      body: JSON.stringify({ travel_date: travelDate }),
    }),
  );
}

// ---------------------------------------------------------------------------
// In-trip (Phase B) — sighting sync (multipart) + start-trip + offline
// snapshot fallback (plan §4 / §8 Task 10). `postSighting` throws `HttpError`
// so the outbox flush can classify network vs 4xx vs 5xx failures. Every
// successful response is mirrored to the IndexedDB snapshot cache via
// `cacheEnvelope` so offline renders stay fresh.
// ---------------------------------------------------------------------------

/** Response from `POST /api/cases/{id}/sightings`: the fresh case payload,
 *  plus `deduplicated: true` when the `sighting_id` was already processed (a
 *  safe replay no-op the outbox treats as success). */
export type SightingSyncResponse = { case: SafariCase; deduplicated?: boolean };

/**
 * POST one queued sighting as multipart: a `payload` JSON-string field
 * (mirroring `SightingSyncRequest` in app/fast_api_app.py) plus an optional
 * `photo` file part. Returns the fresh authoritative case payload. Throws
 * `HttpError(0, …)` on a network failure and `HttpError(status, …)` on a
 * non-2xx (4xx validation / 5xx / 409 gate / 413 size / 415 type).
 */
export function postSighting(caseId: string, input: SightingPostInput): Promise<SightingSyncResponse> {
  const payload: Record<string, unknown> = {
    sighting_id: input.id,
    captured_at: input.captured_at,
  };
  if (input.note !== null) payload.note = input.note;
  if (input.lat !== null) payload.lat = input.lat;
  if (input.lng !== null) payload.lng = input.lng;
  if (input.accuracy_m !== null) payload.accuracy_m = input.accuracy_m;
  if (input.heading_deg !== null) payload.heading_deg = input.heading_deg;
  payload.location_consent = input.location_consent ?? false;
  payload.media_consent = input.media_consent ?? false;
  if (input.species_slugs && input.species_slugs.length > 0) {
    payload.species_slugs = input.species_slugs;
  }
  if (input.tags && input.tags.length > 0) {
    payload.tags = input.tags;
  }
  if (typeof input.share_with_trackers === "boolean") {
    payload.share_with_trackers = input.share_with_trackers;
  }
  if (input.moment_kind) {
    payload.moment_kind = input.moment_kind;
  }
  if (input.visibility_scope) {
    payload.visibility_scope = input.visibility_scope;
  }
  if (input.person_name) {
    payload.person_name = input.person_name;
  }
  if (input.person_role) {
    payload.person_role = input.person_role;
  }
  if (input.elevation_m != null) {
    payload.elevation_m = input.elevation_m;
  }
  if (typeof input.showcase_consent === "boolean") {
    payload.showcase_consent = input.showcase_consent;
  }
  if (input.showcase_attribution) {
    payload.showcase_attribution = input.showcase_attribution;
  }

  const form = new FormData();
  form.append("payload", JSON.stringify(payload));
  if (input.photo) {
    const isVideo = Boolean(input.media_type?.startsWith("video/") || input.photo.type?.startsWith("video/"));
    const filename = isVideo
      ? (input.photo.type === "video/webm" ? "sighting_video.webm" : "sighting_video.mp4")
      : "sighting_photo.jpg";
    form.append("photo", input.photo, filename);
  }

  return cacheEnvelope(
    sendMultipart<SightingSyncResponse>(`/api/cases/${encodeURIComponent(caseId)}/sightings`, form),
  );
}

export function updateSightingShowcaseConsent(
  caseId: string,
  sightingId: string,
  body: { showcase_consent: boolean; showcase_attribution?: string | null },
  proposalToken?: string | null,
): Promise<CaseEnvelope> {
  const query = proposalToken ? `?t=${encodeURIComponent(proposalToken)}` : "";
  return cacheEnvelope(
    requestJson<CaseEnvelope>(
      `/api/cases/${encodeURIComponent(caseId)}/sightings/${encodeURIComponent(sightingId)}/showcase-consent${query}`,
      {
        method: "PATCH",
        body: JSON.stringify(body),
      },
    ),
  );
}

/**
 * Client-triggered IN_TRIP entry — `POST /api/cases/{id}/start-trip`. The
 * server re-verifies (never trusting the client clock) that `travel_date` is
 * set and reached (400 otherwise); an illegal transition (e.g. already IN_TRIP)
 * surfaces as 409. Returns the fresh authoritative case payload.
 */
export function startTrip(caseId: string, proposalToken?: string | null): Promise<CaseEnvelope> {
  const query = proposalToken ? `?t=${encodeURIComponent(proposalToken)}` : "";
  return cacheEnvelope(
    requestJson<CaseEnvelope>(`/api/cases/${encodeURIComponent(caseId)}/start-trip${query}`, {
      method: "POST",
    }),
  );
}

/** Result of `getCaseWithFallback` — the envelope plus whether it came from
 *  the offline snapshot cache (so the UI can show the "Offline — showing data
 *  from {savedAt}" banner only when `fromSnapshot` is true). */
export type CaseFetchResult = {
  envelope: CaseEnvelope;
  fromSnapshot: boolean;
  savedAt?: string;
};

function _isDefinitiveAuthError(err: unknown): boolean {
  const msg = err instanceof Error ? err.message : "";
  return /^40[43]\b/.test(msg);
}

/**
 * Fetch the authoritative case, falling back to the IndexedDB snapshot when
 * the network fails. On success the snapshot is refreshed (via `getCase`'s
 * `cacheEnvelope` piggyback) and `fromSnapshot` is `false`; on a transient fetch
 * failure the last cached snapshot is returned with `fromSnapshot: true` and
 * its `savedAt`, or the original error is rethrown when no snapshot has ever
 * been saved. Definitive 404/403 responses are rethrown so the caller can
 * clear a dead/unauthorized case.
 */
export async function getCaseWithFallback(
  caseId: string,
  proposalToken?: string | null,
): Promise<CaseFetchResult> {
  try {
    const envelope = await getCase(caseId, proposalToken);
    return { envelope, fromSnapshot: false };
  } catch (err) {
    if (_isDefinitiveAuthError(err)) throw err;
    const snapshot = await loadSnapshot(caseId);
    if (snapshot) return { envelope: snapshot.payload, fromSnapshot: true, savedAt: snapshot.savedAt };
    throw err;
  }
}

// ---------------------------------------------------------------------------
// Post-trip (Phase C) — memoir download URL (plan §Phase C Task 35). The
// `GET /api/cases/{id}/memoir` route itself lands in a separate task; this is
// just the URL construction so the client portal can render the download link
// the moment the memoir artifact id appears on the case. The bearer token is
// also passed as a `?token=` query param so a logged-out tab (e.g. one opened
// from a proposal link) can still fetch the PDF without a session.
// ---------------------------------------------------------------------------

/** Build the memoir PDF download URL for a case. No fetch — just the URL,
 *  ready to drop onto an `<a href>`. The token is appended as `?token=` so the
 *  link works for a logged-out visitor mirroring `require_case_access`. */
export function memoirDownloadUrl(caseId: string, proposalToken?: string | null): string {
  const token = proposalToken || getStoredToken();
  const base = `/api/cases/${encodeURIComponent(caseId)}/memoir`;
  if (!token) return base;
  const param = token === getStoredToken() && token.includes(".") ? "token" : "t";
  return `${base}?${param}=${encodeURIComponent(token)}`;
}

export function getStoryProgress(caseId: string): Promise<StoryProgress> {
  return requestJson(`/api/cases/${encodeURIComponent(caseId)}/story/progress`);
}

export function patchStoryProgress(caseId: string, body: Partial<StoryProgress> & { expected_revision: number }): Promise<StoryProgress> {
  return requestJson(`/api/cases/${encodeURIComponent(caseId)}/story/progress`, { method: "PATCH", body: JSON.stringify(body) });
}

export function getMemoirStatus(caseId: string): Promise<MemoirStatus> {
  return requestJson(`/api/cases/${encodeURIComponent(caseId)}/memoir/status`);
}

export function requestMemoir(caseId: string, sourceRevision: string, idempotencyKey: string): Promise<{ job_id: string; status: string }> {
  return requestJson(`/api/cases/${encodeURIComponent(caseId)}/memoir/requests`, {
    method: "POST", body: JSON.stringify({ source_revision: sourceRevision, idempotency_key: idempotencyKey }),
  });
}

export function getMemoirPreview(caseId: string, version: number): Promise<MemoirPreview> {
  return requestJson(`/api/cases/${encodeURIComponent(caseId)}/memoir/preview?version=${encodeURIComponent(version)}`);
}

export function getRating(caseId: string): Promise<{ submitted: boolean; stars?: number; comment?: string | null }> {
  return requestJson(`/api/cases/${encodeURIComponent(caseId)}/rating`);
}

// ---------------------------------------------------------------------------
// Post-trip campfire chat (plan §Phase C Task 34) — Zaabu, the campfire agent,
// reflects with the client from the POST_TRIP view. `sendCampfireMessage`
// posts one turn to the shared `POST /api/cases/{id}/chat` route with a
// `"campfire"` context so the server frames the conversation as a post-trip
// reflection (the dedicated campfire-agent backend logic lands separately; the
// client wiring is built ahead so the chat is ready the moment it ships).
// Returns `{ reply }` — the plain-text response — a simpler JSON contract than
// `streamChatTurn`'s SSE stream; the inline CampfireChat widget does not need
// the concierge's case-update / tool-call frames.
// ---------------------------------------------------------------------------

export function sendCampfireMessage(
  caseId: string,
  message: string,
): Promise<{ reply: string }> {
  return requestJson<{ reply: string }>(`/api/cases/${encodeURIComponent(caseId)}/chat`, {
    method: "POST",
    body: JSON.stringify({ message, context: "campfire" }),
  });
}

// ---------------------------------------------------------------------------
// Post-trip rating (plan §Phase C Task 35) — `POST /api/cases/{id}/rating`.
// The client submits a 1–5 star rating (plus an optional comment) once, after
// the trip; the server appends a `rating_submitted` CaseEvent and returns the
// fresh authoritative case payload (422 for invalid stars/comment, 400 if the
// case is not POST_TRIP, 409 if already rated). The bearer token is attached
// by `authHeaders` (logged-in client); the route also accepts a `?t=` proposal
// token server-side for a logged-out visitor, though that is rare at POST_TRIP.
// ---------------------------------------------------------------------------

/**
 * Submit the client's post-trip star rating. Returns the fresh authoritative
 * case payload (cached for offline render via `cacheEnvelope`). `comment` is
 * omitted from the body when empty/null so the server records "no comment".
 *
 * `shareTrailConsent` (Phase 5, map/memoir rollout) is an explicit opt-in,
 * off-by-default flag: when `true`, the server best-effort anonymizes and
 * aggregates this trip's GPS trail into the booked package's crowdsourced
 * trail overlay (see `TravelMap`'s crowdsourced layer). It carries no
 * identity — never the case id, client name, or email. Omitted from the
 * request body entirely when not explicitly set, matching the server's
 * `share_trail_consent: bool = Field(default=False)` default.
 */
export function submitRating(
  caseId: string,
  stars: number,
  comment?: string | null,
  shareTrailConsent?: boolean,
): Promise<CaseEnvelope> {
  const body: Record<string, unknown> = { stars };
  if (comment) body.comment = comment;
  if (shareTrailConsent) body.share_trail_consent = true;
  return cacheEnvelope(
    requestJson<CaseEnvelope>(`/api/cases/${encodeURIComponent(caseId)}/rating`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  );
}

// ---------------------------------------------------------------------------
// Video calls (Jitsi Meet) — `POST /api/cases/{id}/video-call`. Returns the
// full Jitsi URL (domain + room + `#config` params) resolved from the
// company's admin settings, so operators can switch between self-hosted and
// cloud Jitsi without touching client code. The room name is deterministic
// (prefix + case_id prefix) so returning visitors always land in the same room.
// Requires case access (bearer token or `?t=` proposal token).
// ---------------------------------------------------------------------------

export interface VideoCallResponse {
  url: string;
  domain: string;
  room_name: string;
}

/** Create (or rejoin) a Jitsi Meet video call room for this case. Returns the
 *  full Jitsi URL plus domain/room metadata. The server records a
 *  `video_call_created` event on the case timeline. */
export function createVideoCall(caseId: string): Promise<VideoCallResponse> {
  return requestJson<VideoCallResponse>(
    `/api/cases/${encodeURIComponent(caseId)}/video-call`,
    { method: "POST" },
  );
}

/** Upload a photo or video to a campfire chat session.  Returns the stored
 *  media URL so the client can display it inline in the message bubble. */
export function uploadCampfireMedia(
  caseId: string,
  file: File,
): Promise<{ artifact_id: string; content_type: string; url: string }> {
  const formData = new FormData();
  formData.append("file", file);
  return requestJson<{ artifact_id: string; content_type: string; url: string }>(
    `/api/cases/${encodeURIComponent(caseId)}/campfire/media`,
    {
      method: "POST",
      body: formData,
      // Let the browser set the multipart Content-Type with boundary
    },
  );
}

// ---------------------------------------------------------------------------
// Real-time location sharing — POST /api/cases/{id}/location (GPS breadcrumb)
// and POST /api/cases/{id}/location-sharing (toggle opt-in). Both are
// IN_TRIP-gated (server returns 409 otherwise) and require case access.
// ---------------------------------------------------------------------------

export interface LocationBreadcrumb {
  lat: number;
  lng: number;
  accuracy_m?: number | null;
  heading_deg?: number | null;
  speed_mps?: number | null;
  ts: string;
}

/** POST a single GPS breadcrumb to the server. Gated: IN_TRIP + sharing
 *  enabled (403 if sharing is off, 409 if not IN_TRIP). Returns the fresh
 *  case payload so the toggle state is always authoritative. */
export function sendLocation(
  caseId: string,
  location: Omit<LocationBreadcrumb, "ts"> & { ts?: string },
): Promise<CaseEnvelope> {
  const body: Record<string, unknown> = {
    lat: location.lat,
    lng: location.lng,
    ts: location.ts ?? new Date().toISOString(),
  };
  if (location.accuracy_m != null) body.accuracy_m = location.accuracy_m;
  if (location.heading_deg != null) body.heading_deg = location.heading_deg;
  if (location.speed_mps != null) body.speed_mps = location.speed_mps;
  return cacheEnvelope(
    requestJson<CaseEnvelope>(
      `/api/cases/${encodeURIComponent(caseId)}/location`,
      { method: "POST", body: JSON.stringify(body) },
    ),
  );
}

/** Toggle real-time location sharing on or off (with optional scope:
 *  'private' | 'guide' | 'trackers'). Returns the fresh authoritative case payload. */
export function toggleLocationSharing(
  caseId: string,
  enabled: boolean,
  sharingScope?: LocationSharingScope,
): Promise<CaseEnvelope> {
  return cacheEnvelope(
    requestJson<CaseEnvelope>(
      `/api/cases/${encodeURIComponent(caseId)}/location-sharing`,
      {
        method: "POST",
        body: JSON.stringify({
          enabled,
          ...(sharingScope ? { sharing_scope: sharingScope } : {}),
        }),
      },
    ),
  );
}

/** Fetch pseudonymized, conservation-safe live sightings shared for animal trackers. */
export function getTrackerSightings(
  caseId: string,
  hours = 72,
): Promise<TrackerSightingsResponse> {
  return requestJson<TrackerSightingsResponse>(
    `/api/cases/${encodeURIComponent(caseId)}/tracker-sightings?hours=${encodeURIComponent(String(hours))}`,
  );
}

/** Fetch pseudonymized nearby IN_TRIP opted-in trail companions. */
export function getTrailCompanions(
  caseId: string,
  proposalToken?: string | null,
): Promise<TrailCompanionsResponse> {
  const query = proposalToken ? `?t=${encodeURIComponent(proposalToken)}` : "";
  return requestJson<TrailCompanionsResponse>(
    `/api/cases/${encodeURIComponent(caseId)}/trail-companions${query}`,
  );
}

/** Resolve a fresh signed client link for an allowlisted showcase/demo journey. */
export function calibrateJourneyFlight(
  caseId: string,
  proposalToken?: string | null,
  force = true,
): Promise<{
  story: import("./types").JourneyStoryPage;
  flight_director: import("./types").JourneyFlightDirectorPlan;
}> {
  const params = new URLSearchParams();
  if (force) params.set("force", "true");
  if (proposalToken) params.set("t", proposalToken);
  const query = params.toString();
  return requestJson(
    `/api/cases/${encodeURIComponent(caseId)}/story/calibrate-flight${query ? `?${query}` : ""}`,
    { method: "POST" },
  );
}

export function getShowcaseClientLink(
  caseId: string,
): Promise<{ case_id: string; token: string; path: string }> {
  return requestJson<{ case_id: string; token: string; path: string }>(
    `/api/public/showcase-client-link?case_id=${encodeURIComponent(caseId)}`,
  );
}

/** Log a mutual-consent 'We Met Here' durable trail encounter (person_met). */
export function postTrailEncounter(
  caseId: string,
  body: TrailEncounterRequest,
): Promise<CaseEnvelope & { encounter_id: string }> {
  return cacheEnvelope(
    requestJson<CaseEnvelope & { encounter_id: string }>(
      `/api/cases/${encodeURIComponent(caseId)}/encounters`,
      {
        method: "POST",
        body: JSON.stringify(body),
      },
    ),
  );
}

// ---------------------------------------------------------------------------
// Lodge POI data for the TravelMap — GET /api/cases/{id}/lodges
// ---------------------------------------------------------------------------

export interface LodgePOI {
  id: string;
  name: string;
  park: string;
  lat: number | null;
  lng: number | null;
  nights: number;
  /**
   * Uploaded hero image URL for the lodge, when available. Used by
   * trip-stage hero headers (e.g. InTripView's `.intrip-hero`) as a
   * best-effort image-backed replacement for the decorative gradient.
   * Null/absent when no hero photo has been uploaded for this lodge yet.
   */
  hero_image_url?: string | null;
}

/** Fetch the case's booked-package lodge list with lat/lng for the map. */
export function getLodges(caseId: string): Promise<{ lodges: LodgePOI[]; hero_image_url?: string | null }> {
  return requestJson<{ lodges: LodgePOI[]; hero_image_url?: string | null }>(
    `/api/cases/${encodeURIComponent(caseId)}/lodges`,
  );
}

// ---------------------------------------------------------------------------
// Points-of-interest data for the TravelMap — GET /api/cases/{id}/points-of-interest
// ---------------------------------------------------------------------------

/** A single retrievable size variant of a catalogue media object, as emitted by
 *  the backend's `safe_media_metadata()` (app/catalogue_service.py). The `url`
 *  is a same-origin `GET /api/catalogue/media/renditions/{rendition_id}`
 *  endpoint that serves only approved media. */
export interface CatalogueMediaRendition {
  id: string;
  kind: string;
  width?: number | null;
  height?: number | null;
  url: string;
}

/** Public projection of a catalogue media object attached to a POI/event. The
 *  backend (`_published_catalogue_pois` in app/fast_api_app.py) sends one of
 *  these for `hero` and a list for `gallery`; the image URL lives on a
 *  rendition (not a top-level field), so callers extract it via
 *  `pickRenditionUrl()` in `lib/catalogueMedia.ts`. Legacy POIs from the
 *  non-catalogue projection omit these entirely, hence the optional fields. */
export interface CatalogueMediaItem {
  id: string;
  alt_text?: string | null;
  caption?: string | null;
  is_primary?: boolean | null;
  renditions: CatalogueMediaRendition[];
}

export interface PointOfInterestMapPin {
  id: string;
  name: string;
  category: string;
  park: string;
  description: string | null;
  lat: number | null;
  lng: number | null;
  starts_at: string | null;
  ends_at: string | null;
  /** Primary hero image for the popup, when the catalogue has approved media. */
  hero?: CatalogueMediaItem | null;
  /** Ordered gallery of additional approved images for the POI/event. */
  gallery?: CatalogueMediaItem[];
}

/** Fetch the case's currently-relevant POI/event pins (permanent POIs plus
 *  any dated event whose window includes today) for the map layer.
 *
 *  `currentDay`, when provided, is sent as `?current_day=N` so the backend can
 *  scope the pins to the current trip day's package/itinerary stop (the
 *  backend filters server-side when it recognises the parameter; an endpoint
 *  that has not yet added the parameter simply ignores the extra query string,
 *  so this is safe to call ahead of the backend change). */
export function getPointsOfInterest(
  caseId: string,
  currentDay?: number,
  postTrip = false,
): Promise<{ points_of_interest: PointOfInterestMapPin[] }> {
  const params = new URLSearchParams();
  if (currentDay != null) params.set("current_day", String(currentDay));
  if (postTrip) params.set("post_trip", "true");
  const qs = params.size > 0 ? `?${params.toString()}` : "";
  return requestJson<{ points_of_interest: PointOfInterestMapPin[] }>(
    `/api/cases/${encodeURIComponent(caseId)}/points-of-interest${qs}`,
  );
}

// ---------------------------------------------------------------------------
// Own GPS trail playback (Phase 3, "Track" mode) —
// GET /api/cases/{id}/my-location-trail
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

/** Fetch the client's own recorded GPS trail for "Track" mode playback on
 *  the in-trip map. Client-scoped (see app/fast_api_app.py's
 *  `get_my_location_trail` docstring for the access-design rationale) —
 *  distinct from the staff-only ops `location-trail` endpoint. */
export function getLocationTrail(
  caseId: string,
  token?: string | null,
): Promise<LocationTrailResponse> {
  const query = token ? `?t=${encodeURIComponent(token)}` : "";
  return requestJson<LocationTrailResponse>(
    `/api/cases/${encodeURIComponent(caseId)}/my-location-trail${query}`,
  );
}

// ---------------------------------------------------------------------------
// Crowdsourced trail overlay (Phase 5, opt-in) —
// GET /api/cases/{id}/crowdsourced-trails
// ---------------------------------------------------------------------------

/** A single anonymized, aggregated trail point. Carries no identity — never
 *  a case id, client name, or email (see `app/trail_sharing.py`). */
export interface CrowdsourcedTrailPoint {
  lat: number;
  lng: number;
  recorded_at: string | null;
}

export interface CrowdsourcedTrailsResponse {
  points: CrowdsourcedTrailPoint[];
}

/** Fetch anonymized, opt-in-only trail points other travellers on the same
 *  booked package have shared (Phase 5, "crowdsourced trail" overlay).
 *  Returns `{ points: [] }` when the case has no booked package yet.
 *
 *  `currentDay`, when provided, is sent as `?current_day=N` so the backend can
 *  return only points from the current day's package (the backend filters
 *  server-side when it recognises the parameter; an endpoint that has not yet
 *  added the parameter simply ignores the extra query string). */
export function getCrowdsourcedTrails(
  caseId: string,
  currentDay?: number,
): Promise<CrowdsourcedTrailsResponse> {
  const qs = currentDay != null ? `?current_day=${encodeURIComponent(currentDay)}` : "";
  return requestJson<CrowdsourcedTrailsResponse>(
    `/api/cases/${encodeURIComponent(caseId)}/crowdsourced-trails${qs}`,
  );
}

// ---------------------------------------------------------------------------
// Route conditions (trip-day-scoped) —
// GET /api/cases/{id}/route-conditions?current_day=N
// ---------------------------------------------------------------------------

/** A single route-condition advisory for the current trip day (road surface,
 *  traffic, closure, weather-affected stretch). Mirrors the backend's
 *  `route-conditions` projection; fields stay optional/permissive so a leaner
 *  backend response degrades honestly. */
export interface RouteCondition {
  id: string;
  label: string;
  /** Surface/traffic condition: clear, caution, or closed. */
  status: "clear" | "caution" | "closed";
  description: string | null;
  /** Optional representative coordinate for map placement, when known. */
  lat: number | null;
  lng: number | null;
}

export interface RouteConditionsResponse {
  route_conditions: RouteCondition[];
}

/** Fetch the route-condition advisories for the case's current trip day.
 *  `currentDay`, when provided, is sent as `?current_day=N` so the backend
 *  scopes the advisories to the current day's planned route. Returns
 *  `{ route_conditions: [] }` when no route is resolvable yet. */
export function getRouteConditions(
  caseId: string,
  currentDay?: number,
): Promise<RouteConditionsResponse> {
  const qs = currentDay != null ? `?current_day=${encodeURIComponent(currentDay)}` : "";
  return requestJson<RouteConditionsResponse>(
    `/api/cases/${encodeURIComponent(caseId)}/route-conditions${qs}`,
  );
}

// ---------------------------------------------------------------------------
// Safety notices (trip-day-scoped) —
// GET /api/cases/{id}/notices?current_day=N
// ---------------------------------------------------------------------------

/** A safety notice pinned to a map location for the current trip day — a
 *  park-wide advisory, hazard, or info bulletin the outfitter wants the
 *  traveller to see. `urgency` drives the marker style (danger/warning/info).
 *  `expires_at` is null for notices without an expiry. */
export interface SafetyNotice {
  id: string;
  name: string;
  description: string;
  urgency: "info" | "warning" | "danger";
  lat: number;
  lng: number;
  park: string;
  expires_at: string | null;
}

export interface NoticesResponse {
  notices: SafetyNotice[];
}

/** Fetch the safety notices relevant to the case's current trip day.
 *  `currentDay`, when provided, is sent as `?current_day=N` so the backend
 *  scopes the notices to the current day's itinerary stop / park. Returns
 *  `{ notices: [] }` when none apply. */
export function getNotices(
  caseId: string,
  currentDay?: number,
): Promise<NoticesResponse> {
  const qs = currentDay != null ? `?current_day=${encodeURIComponent(currentDay)}` : "";
  return requestJson<NoticesResponse>(
    `/api/cases/${encodeURIComponent(caseId)}/notices${qs}`,
  );
}

// ---------------------------------------------------------------------------
// Web Push notifications (Phase 4) —
// GET /api/push/vapid-public-key
// POST/DELETE /api/cases/{id}/push-subscription
// POST /api/cases/{id}/poi-proximity-notify
// ---------------------------------------------------------------------------

/** Fetch the server's VAPID public key for `PushManager.subscribe()`. No
 *  auth required — safe to expose by design. */
export function getVapidPublicKey(): Promise<{ public_key: string }> {
  return requestJson<{ public_key: string }>("/api/push/vapid-public-key");
}

/** Register (or update) this browser's push subscription for the case.
 *  `sub` is the browser's `PushSubscription.toJSON()` output. */
export function registerPushSubscription(
  caseId: string,
  sub: { endpoint: string; keys: { p256dh: string; auth: string } },
  userAgent?: string,
): Promise<{ id: string; case_id: string }> {
  return requestJson<{ id: string; case_id: string }>(
    `/api/cases/${encodeURIComponent(caseId)}/push-subscription`,
    {
      method: "POST",
      body: JSON.stringify({
        endpoint: sub.endpoint,
        keys_p256dh: sub.keys.p256dh,
        keys_auth: sub.keys.auth,
        user_agent: userAgent ?? navigator.userAgent,
      }),
    },
  );
}

/** Remove a previously registered push subscription (client-initiated
 *  opt-out). */
export function unregisterPushSubscription(
  caseId: string,
  endpoint: string,
): Promise<{ removed: boolean }> {
  return requestJson<{ removed: boolean }>(
    `/api/cases/${encodeURIComponent(caseId)}/push-subscription`,
    {
      method: "DELETE",
      body: JSON.stringify({ endpoint }),
    },
  );
}

/** Ask the server to check the given position against the case's POI
 *  catalogue and push a notification if within range. The client calls this
 *  itself as it detects movement from Phase 3's live GPS watch — no staff
 *  privilege required. Returns `{ notified, poi }`. */
export function checkPoiProximityAndNotify(
  caseId: string,
  lat: number,
  lng: number,
): Promise<{ notified: boolean; poi: Record<string, unknown> | null }> {
  return requestJson<{ notified: boolean; poi: Record<string, unknown> | null }>(
    `/api/cases/${encodeURIComponent(caseId)}/poi-proximity-notify`,
    {
      method: "POST",
      body: JSON.stringify({ lat, lng }),
    },
  );
}

// ---------------------------------------------------------------------------
// Offline map tiles + downloadable offline guide (Phase 6) —
// POST /api/cases/{id}/offline-map/prepare, GET /api/cases/{id}/offline-guide
// ---------------------------------------------------------------------------

export interface OfflineMapTile {
  z: number;
  x: number;
  y: number;
  url: string;
}

export interface OfflineMapBoundingBox {
  min_lat: number;
  min_lng: number;
  max_lat: number;
  max_lng: number;
}

/** Response shape of `POST /api/cases/{id}/offline-map/prepare`. Mirrors
 *  `app/fast_api_app.py::prepare_offline_map`'s return dict exactly. When
 *  the case has no resolvable route yet, `available` is `false` and only
 *  `reason` is populated. */
export type OfflineMapManifest =
  | {
      available: true;
      case_id: string;
      bbox: OfflineMapBoundingBox;
      zoom_levels: number[];
      capped: boolean;
      tile_count: number;
      estimated_bytes: number;
      attribution: string;
      tiles: OfflineMapTile[];
    }
  | { available: false; reason: string };

/** Fetch the offline-map download manifest (tile URL list + size estimate)
 *  for a case's booked route. Used by `offlineMapDownloader.ts` before it
 *  starts fetching tile bytes into the Cache API. Client-scoped like the
 *  other case-map endpoints (own case-access token / proposal token). */
export function prepareOfflineMap(
  caseId: string,
  proposalToken?: string | null,
): Promise<OfflineMapManifest> {
  const qs = proposalToken ? `?t=${encodeURIComponent(proposalToken)}` : "";
  return requestJson<OfflineMapManifest>(
    `/api/cases/${encodeURIComponent(caseId)}/offline-map/prepare${qs}`,
    { method: "POST" },
  );
}

export type { OfflineGuidePayload };

/** Fetch the case's offline-guide payload (outfitter FAQs + itinerary) and
 *  best-effort mirror it into IndexedDB (via `offlineGuideCache.ts`) for
 *  later offline viewing, mirroring `cacheEnvelope`'s piggyback pattern for
 *  `getCase`. */
export function getOfflineGuide(
  caseId: string,
  proposalToken?: string | null,
): Promise<OfflineGuidePayload> {
  const qs = proposalToken ? `?t=${encodeURIComponent(proposalToken)}` : "";
  const promise = requestJson<OfflineGuidePayload>(
    `/api/cases/${encodeURIComponent(caseId)}/offline-guide${qs}`,
  );
  return promise.then(async (payload) => {
    try {
      await saveOfflineGuide(payload);
    } catch {
      // IndexedDB unavailable — best effort only; the online fetch still wins.
    }
    return payload;
  });
}

/** Result of `getOfflineGuideWithFallback` — the payload plus whether it
 *  came from the offline IndexedDB cache (mirrors `CaseFetchResult`). */
export type OfflineGuideFetchResult = {
  payload: OfflineGuidePayload;
  fromCache: boolean;
  savedAt?: string;
};

/**
 * Fetch the offline guide, falling back to the cached IndexedDB copy when
 * the network fails. Mirrors `getCaseWithFallback`'s contract exactly:
 * definitive 403/404 auth errors are rethrown rather than masked by a stale
 * cached copy of someone else's (or a deleted) case guide.
 */
export async function getOfflineGuideWithFallback(
  caseId: string,
  proposalToken?: string | null,
): Promise<OfflineGuideFetchResult> {
  try {
    const payload = await getOfflineGuide(caseId, proposalToken);
    return { payload, fromCache: false };
  } catch (err) {
    if (_isDefinitiveAuthError(err)) throw err;
    const cached = await loadOfflineGuide(caseId);
    if (cached) return { payload: cached.payload, fromCache: true, savedAt: cached.savedAt };
    throw err;
  }
}

export type RouteWaypointMutationInput = {
  action: "add_stop" | "update_stop" | "delete_stop" | "update_trail_geometry";
  stop_id?: string | null;
  kind?: "sighting" | "lodge";
  title?: string | null;
  note?: string | null;
  day?: number;
  lat?: number | null;
  lng?: number | null;
  photo_url?: string | null;
  video_url?: string | null;
  clip_in_sec?: number | null;
  clip_out_sec?: number | null;
  trail_coordinates?: Array<[number, number]> | null; // [[lat, lng], ...]
};

/** Add a missed waypoint, update/move an existing waypoint's coordinates/day, or remove a custom waypoint. */
export function mutateRouteWaypoints(
  caseId: string,
  input: RouteWaypointMutationInput,
  proposalToken?: string | null,
): Promise<CaseEnvelope> {
  const qs = proposalToken ? `?t=${encodeURIComponent(proposalToken)}` : "";
  return cacheEnvelope(
    requestJson<CaseEnvelope>(`/api/cases/${encodeURIComponent(caseId)}/route-waypoints${qs}`, {
      method: "PUT",
      body: JSON.stringify(input),
    }),
  );
}

export type StudioWaypointInput = {
  name: string;
  day: number;
  lat: number;
  lng: number;
  altitude_m?: number | null;
  note?: string | null;
  photo_url?: string | null;
  video_url?: string | null;
  mode?: string;
};

export type StudioExpeditionCreateRequest = {
  title: string;
  country: string;
  region: string;
  duration_days: number;
  tier: string;
  client_name?: string;
  waypoints: StudioWaypointInput[];
};

export type StudioExpeditionCreateResponse = {
  status: string;
  case_id: string;
  token: string;
  url: string;
  title: string;
  waypoints_count: number;
  trail_points_count: number;
  total_distance_km: number;
  reversals_eliminated: number;
  overview_heading: number;
  overview_height: number;
  clamped_region: string;
};

/** Build, engineer, and launch a complete 2D/3D expedition from the visual Expedition Studio. */
export async function createStudioExpedition(
  payload: StudioExpeditionCreateRequest,
): Promise<StudioExpeditionCreateResponse> {
  const resp = await fetch(resolveClientPortalUrl("/api/expeditions/studio-create"), {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify(payload),
  });
  if (!resp.ok) {
    let errText = "Failed to create expedition.";
    try {
      errText = await resp.text();
    } catch {
      // ignore read failure
    }
    throw new Error(errText || "Failed to create expedition.");
  }
  return resp.json();
}

/** Attach `?t=` / `&t=` credential (proposal token or case-access bearer) for browser `<img>`/`<iframe>` loads. */
export function caseMediaUrl(
  rawUrl: string | null | undefined,
  proposalToken?: string | null,
): string | null {
  if (!rawUrl) return null;
  const tok = proposalToken || getStoredToken();
  if (!tok || rawUrl.includes("t=")) return rawUrl;
  const sep = rawUrl.includes("?") ? "&" : "?";
  return `${rawUrl}${sep}t=${encodeURIComponent(tok)}`;
}

async function uploadMultipartEnvelope(url: string, body: FormData): Promise<CaseEnvelope> {
  const response = await fetch(url, {
    method: "POST",
    headers: {
      ...authHeaders(),
    },
    body,
  });
  if (!response.ok) {
    if (response.status === 413) {
      throw new Error(
        "File is too large for upload (413). Please compress the PDF or image under 4.5 MB and try again.",
      );
    }
    let detail = "";
    try {
      const json = await response.json();
      detail = json?.detail ? ` — ${json.detail}` : "";
    } catch {
      // ignore non-json error
    }
    throw new Error(`${response.status} ${response.statusText}${detail}`);
  }
  return cacheEnvelope(response.json() as Promise<CaseEnvelope>);
}

/** Upload the traveler's portrait for the Sofia Lane explorer header & Memoir cover. */
export function uploadClientAvatar(
  caseId: string,
  file: File,
  proposalToken?: string | null,
): Promise<CaseEnvelope> {
  const qs = proposalToken ? `?t=${encodeURIComponent(proposalToken)}` : "";
  const form = new FormData();
  form.append("file", file, file.name || "explorer_avatar.jpg");
  return uploadMultipartEnvelope(`/api/cases/${encodeURIComponent(caseId)}/avatar${qs}`, form);
}

/** Upload a permit, visa, vaccination certificate, passport, flight, or insurance doc onto Safari Pass and optionally auto-confirm a checklist item. */
export function uploadTravelDocument(
  caseId: string,
  file: File,
  docType: TravelDocumentType,
  title: string,
  proposalToken?: string | null,
  checklistKey?: string | null,
): Promise<CaseEnvelope> {
  const qs = proposalToken ? `?t=${encodeURIComponent(proposalToken)}` : "";
  const form = new FormData();
  form.append("file", file, file.name || "travel_document");
  form.append("doc_type", docType);
  form.append("title", title);
  if (checklistKey) {
    form.append("checklist_key", checklistKey);
  }
  return uploadMultipartEnvelope(`/api/cases/${encodeURIComponent(caseId)}/documents${qs}`, form);
}

/** Delete an uploaded permit or visa from the traveler's Safari Pass. */
export function deleteTravelDocument(
  caseId: string,
  docId: string,
  proposalToken?: string | null,
): Promise<CaseEnvelope> {
  const qs = proposalToken ? `?t=${encodeURIComponent(proposalToken)}` : "";
  return cacheEnvelope(
    requestJson<CaseEnvelope>(
      `/api/cases/${encodeURIComponent(caseId)}/documents/${encodeURIComponent(docId)}${qs}`,
      { method: "DELETE" },
    ),
  );
}

/** Build the HTML viewer URL for an uploaded travel document. */
export function travelDocumentViewUrl(
  caseId: string,
  docId: string,
  proposalToken?: string | null,
): string {
  const tok = proposalToken || getStoredToken();
  const base = `/api/cases/${encodeURIComponent(caseId)}/documents/${encodeURIComponent(docId)}/view`;
  return tok ? `${base}?t=${encodeURIComponent(tok)}` : base;
}

/** Build the attachment download URL for an uploaded travel document. */
export function travelDocumentDownloadUrl(
  caseId: string,
  docId: string,
  proposalToken?: string | null,
): string {
  const tok = proposalToken || getStoredToken();
  const base = `/api/cases/${encodeURIComponent(caseId)}/documents/${encodeURIComponent(docId)}`;
  return tok
    ? `${base}?download=1&t=${encodeURIComponent(tok)}`
    : `${base}?download=1`;
}

/** Fetch destination weather & best seasonal window tailored to the active case. */
export function getDestinationWeather(
  caseId: string,
  proposalToken?: string | null,
): Promise<DestinationWeather> {
  const qs = proposalToken ? `?t=${encodeURIComponent(proposalToken)}` : "";
  return requestJson<DestinationWeather>(
    `/api/cases/${encodeURIComponent(caseId)}/weather${qs}`,
  );
}
