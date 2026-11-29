/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Mirrors `app/live_safari.py::LiveSafariManager.case_payload` and
 * `app/state_schema.py`. These are the only shapes the ops portal renders —
 * per the honest-UI contract, `current_step` (and everything else here)
 * always comes straight from a server response, never optimistic local
 * state.
 */

export const JOURNEY_STEPS = [
  "INQUIRY_RECEIVED",
  "QUALIFYING",
  "PROPOSAL_SENT",
  "NEGOTIATING",
  "DEPOSIT_PAID",
  "PRE_DEPARTURE",
  "IN_TRIP",
  "POST_TRIP",
] as const;

export type JourneyStep = (typeof JOURNEY_STEPS)[number];

// Phase C: all eight journey steps are now real, reachable states — mirrors
// `PHASE_C_ACTIVE_STEPS` in `app/state_schema.py` (POST_TRIP was the last
// inert placeholder; it activates when a trip ends and the case advances out
// of IN_TRIP). IN_TRIP itself became reachable in Phase B (server gate opens
// when the travel date is reached, or via ops manual override before it).
export const ACTIVE_STEPS: JourneyStep[] = [
  "INQUIRY_RECEIVED",
  "QUALIFYING",
  "PROPOSAL_SENT",
  "NEGOTIATING",
  "DEPOSIT_PAID",
  "PRE_DEPARTURE",
  "IN_TRIP",
  "POST_TRIP",
];

// Steps that are still gated off / not yet built in the UI. Empty as of
// Phase C — POST_TRIP was the final entry and is now active above.
export const COMING_SOON_STEPS: JourneyStep[] = [];

// The single source of truth for legal transitions, mirroring
// `app/state_schema.py::ALLOWED_TRANSITIONS`. Kept in sync manually — the
// override control uses this only to populate the dropdown; the server is
// still the enforcement point (`SafariResumeHandler.transition`).
export const ALLOWED_TRANSITIONS: Record<JourneyStep, JourneyStep[]> = {
  INQUIRY_RECEIVED: ["QUALIFYING"],
  QUALIFYING: ["PROPOSAL_SENT"],
  PROPOSAL_SENT: ["NEGOTIATING"],
  NEGOTIATING: ["DEPOSIT_PAID"],
  DEPOSIT_PAID: ["PRE_DEPARTURE"],
  PRE_DEPARTURE: ["IN_TRIP"],
  IN_TRIP: ["POST_TRIP"],
  POST_TRIP: [],
};

export interface ClientProfile {
  name: string | null;
  email: string | null;
  phone: string | null;
  country: string | null;
}

export interface TripPreferences {
  party_size: number | null;
  budget_usd: number | null;
  travel_month: string | null;
  interests: string[];
  duration_days: number | null;
}

export interface ProposalRecord {
  version: number;
  package_id: string;
  price_usd: number;
  html_artifact_id: string;
  premium_pdf_artifact_id?: string | null;
  token: string;
  created_at: string;
  booking_snapshot?: {
    package_name?: string | null;
    duration_days?: number | null;
  } | null;
}

export interface OpsPackageOption {
  id: string;
  name: string;
  country?: string | null;
  tier?: string;
  duration_days?: number;
  price_usd: number;
  itinerary_status?: string | null;
  best_months?: string[];
}

export interface EscalationRecord {
  id: string;
  reason: string;
  thread_blocked: boolean;
  status: "open" | "resolved";
  created_by: string;
  resolved_by: string | null;
  notes: string | null;
  created_at: string;
  resolved_at: string | null;
}

export type PaymentKind = "deposit" | "balance" | "extra_settlement" | "refund";

export type ExtraChargeCategory =
  | "upgrade"
  | "permit"
  | "activity"
  | "lodge_incidentals"
  | "transport"
  | "gear_porter"
  | "other";

export type ExtraChargeStatus = "open" | "settled" | "voided";

export type SafariFolioStatus =
  | "unpaid"
  | "deposit_paid"
  | "partially_paid"
  | "paid_in_full"
  | "balance_due_extras";

export interface PaymentRecord {
  id?: string;
  checkout_session_id: string;
  amount: number;
  currency: string;
  paid_at: string;
  event_id: string;
  provider?: string;
  status?: string;
  kind?: PaymentKind;
  payment_method?: string | null;
  reference?: string | null;
  notes?: string | null;
}

export interface ExtraChargeRecord {
  id: string;
  category: ExtraChargeCategory;
  title: string;
  description?: string | null;
  amount_cents: number;
  currency: string;
  incurred_at: string;
  stage: string;
  added_by: string;
  status: ExtraChargeStatus;
  settled_by_payment_id?: string | null;
  void_reason?: string | null;
  voided_by?: string | null;
  voided_at?: string | null;
}

export interface SafariFolioSummary {
  currency: string;
  package_total_cents: number;
  deposit_expected_cents: number;
  extras_total_cents: number;
  extras_open_cents: number;
  extras_settled_cents: number;
  grand_total_cents: number;
  paid_total_cents: number;
  balance_due_cents: number;
  overpaid_credit_cents: number;
  balance_due_date: string | null;
  status: SafariFolioStatus;
  installment_count: number;
  payments: PaymentRecord[];
  extra_charges: ExtraChargeRecord[];
}

// Mirrors `app/state_schema.py::ChecklistItem` — one readiness-checklist
// entry tracked during PRE_DEPARTURE. Self-attested ticks only.
export interface ChecklistItem {
  key: string;
  label: string;
  status: "pending" | "done";
  required: boolean;
  note: string | null;
  updated_at: string | null;
  updated_by: string | null;
}

// Mirrors the `trip_brief` block in `app/live_safari.py::case_payload`.
export interface TripBriefInfo {
  version: number;
  summary: string;
  generated_at: string;
  url: string;
}

// Mirrors the `{has_photo, url}` photo block rendered by
// `app/live_safari.py::_sighting_payload`. The raw bytes live in the media
// store; the payload holds only this reference, so the journal thumbnail
// loads the image through the gated `GET .../photo` route (with the staff
// bearer token — see `fetchBlob` in `api.ts`).
export interface SightingPhotoInfo {
  has_photo: boolean;
  url: string | null;
}

// Mirrors one `SightingRecord` as rendered by `case_payload` (photo replaced
// by `SightingPhotoInfo`). `location_source` / `location_discrepancy` are
// server-derived from EXIF reconciliation; `recorded_by` is "client" | "agent".
export interface SightingRecord {
  id: string;
  captured_at: string;
  note: string | null;
  lat: number | null;
  lng: number | null;
  accuracy_m: number | null;
  heading_deg: number | null;
  photo: SightingPhotoInfo;
  location_source: "client_gps" | "exif" | "none";
  location_discrepancy: boolean;
  recorded_by: string;
  synced_at: string;
}

export interface CasePayload {
  id: string;
  session_id: string | null;
  user_id: string;
  // Tenant id (Task 11/19). Surfaced by `case_payload` so super-admins can
  // filter the pipeline client-side by the selected company; `null` for
  // pre-migration cases (visible to all staff). Stripped from client-redacted
  // payloads, so it is staff-only context.
  company_id: string | null;
  current_step: JourneyStep;
  client: ClientProfile;
  preferences: TripPreferences | null;
  wishlist?: string[];
  latest_matches?: Array<{
    package_id?: string;
    name?: string;
    country?: string;
    tier?: string;
    duration_days?: number;
    price_usd?: number;
    score?: number;
    discovery_status?: string;
  }>;
  booking?: {
    package_id?: string;
    package_name?: string | null;
    price_usd?: number;
    duration_days?: number | null;
  } | null;
  proposals: ProposalRecord[];
  latest_proposal: ProposalRecord | null;
  latest_proposal_url: string | null;
  escalations: EscalationRecord[];
  open_escalations: EscalationRecord[];
  escalation_blocked: boolean;
  payment: PaymentRecord | null;
  payments?: PaymentRecord[];
  extra_charges?: ExtraChargeRecord[];
  folio?: SafariFolioSummary;
  checklist: ChecklistItem[];
  travel_documents?: Array<{
    id: string;
    doc_type: string;
    title: string;
    checklist_key?: string | null;
    filename?: string | null;
    content_type: string;
    size_bytes: number;
    uploaded_at: string;
    url: string;
  }>;
  trip_brief: TripBriefInfo | null;
  travel_date: string | null;
  // Phase B: the client's append-only sighting journal (IN_TRIP), rendered
  // with photo -> {has_photo, url}. Not stripped by `redact_for_client`.
  sightings: SightingRecord[];
  // `trip_started_at` mirrors the `trip_started` event timestamp (derived
  // lazily from `step_entered_at` while IN_TRIP).
  trip_started_at: string | null;
  // Phase C: POST_TRIP memoir + trip-end metadata. Surfaced by `case_payload`
  // once a case reaches POST_TRIP; optional because earlier-step cases (and
  // payloads predating the Phase C fields) omit them, so the UI renders honest
  // fallbacks ("Memoir pending", "Not recorded") when absent. Mirror of
  // `SafariCase.memoir_*` / `trip_ended_at` in `app/state_schema.py`.
  memoir_artifact_id?: string | null;
  memoir_generated_at?: string | null;
  memoir_version?: number | null;
  trip_ended_at?: string | null;
  // The next three are surfaced by the internal status route, not by
  // `case_payload` itself; the ops portal computes them client-side from
  // `sightings` / `travel_date` (mirroring the backend formulas in
  // `utils.ts`) when the server omits them.
  sighting_count?: number;
  last_sighting_at?: string | null;
  trip_day?: number | null;
  pending_signals: string[];
  step_entered_at: string;
  time_in_state_seconds: number;
  created_at: string;
  updated_at: string;
  redacted_for_client: boolean;
}

export interface CaseEvent {
  id: string;
  ts: string;
  actor: "agent" | "client" | "ops" | "webhook" | "system";
  kind: string;
  detail: string | null;
  payload: Record<string, unknown>;
}

export interface ConversionMetrics {
  counts_by_step: Record<string, number>;
  median_time_in_state_seconds: Record<string, number>;
  total_cases: number;
  deposit_conversion_rate: number;
}

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}
