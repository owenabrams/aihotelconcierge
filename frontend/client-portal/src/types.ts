/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Types mirror `LiveSafariManager.case_payload()` /
 * `LiveSafariManager.redact_for_client()` in `app/live_safari.py`, and the
 * SSE frame shapes documented in `app/chat_service.py`. Keep in sync with
 * the backend — this file has no runtime validation, it is a TS-only
 * contract mirror (same approach as the new-hire-onboarding reference app).
 */

export type SafariJourneyStep =
  | "INQUIRY_RECEIVED"
  | "QUALIFYING"
  | "PROPOSAL_SENT"
  | "NEGOTIATING"
  | "DEPOSIT_PAID"
  | "PRE_DEPARTURE"
  | "IN_TRIP"
  | "POST_TRIP";

/**
 * The 7 active steps rendered in the journey stepper, in order. PRE_DEPARTURE
 * joined in Phase A (readiness checklist, trip brief, countdown); IN_TRIP
 * ("On safari") joined in Phase B (offline field journal) — see
 * /code/.plans/v1-phase-b-offline-field-companion.md §8. POST_TRIP stays
 * inert (greyed "Welcome home") until a later phase.
 */
export const ACTIVE_STEPS: { step: SafariJourneyStep; label: string }[] = [
  { step: "INQUIRY_RECEIVED", label: "Inquiry received" },
  { step: "QUALIFYING", label: "Getting to know you" },
  { step: "PROPOSAL_SENT", label: "Proposal sent" },
  { step: "NEGOTIATING", label: "Fine-tuning" },
  { step: "DEPOSIT_PAID", label: "Deposit paid" },
  { step: "PRE_DEPARTURE", label: "Getting ready" },
  { step: "IN_TRIP", label: "On safari" },
  { step: "POST_TRIP", label: "Welcome home" },
];

/** The still-inert steps, rendered greyed-out at the end of the stepper (all 8 active now). */
export const FUTURE_STEPS: { step: SafariJourneyStep; label: string }[] = [];

export type ClientProfile = {
  name: string | null;
  email: string | null;
  phone: string | null;
  country: string | null;
  avatar_artifact_id?: string | null;
  avatar_url?: string | null;
};

export type TravelDocumentType = "permit" | "visa" | "passport" | "flight" | "insurance" | "vaccination" | "other";

export type TravelDocumentRecord = {
  id: string;
  doc_type: TravelDocumentType;
  title: string;
  checklist_key?: string | null;
  filename?: string | null;
  content_type: string;
  size_bytes: number;
  artifact_id: string;
  uploaded_at: string;
  url: string;
  page_count?: number | null;
  extracted_summary?: string | null;
  is_scanned?: boolean;
  is_encrypted?: boolean;
  extraction_engine?: string | null;
};

export type DestinationWeather = {
  location: string;
  country: string;
  temp_c: number;
  condition: string;
  best_season: string;
  best_season_note: string;
  hourly: { label: string; temp_c: number; icon: string }[];
};

export type TripPreferences = {
  party_size: number | null;
  budget_usd: number | null;
  travel_month: string | null;
  interests: string[];
  duration_days: number | null;
};

export type ProposalRecord = {
  version: number;
  package_id: string;
  price_usd: number;
  html_artifact_id: string;
  token: string;
  created_at: string;
  // Feature 1: display name of the human safari specialist assigned to this
  // case (e.g. "Sarah M."), surfaced alongside the proposal. Absent/None when
  // no specialist is configured for the operator.
  assigned_specialist?: string | null;
  // Feature 5: the "What to Expect" value-add card (weather / packing tips /
  // a park fact) generated alongside the proposal.
  follow_up?: WhatToExpect | null;
  /** The proposed package's uploaded hero image URL, snapshotted at proposal
   *  creation time. Used by ProposalView's `.hero` header to show the
   *  package's real photo instead of its decorative gradient. Null/absent
   *  when the package has no hero photo. */
  hero_image_url?: string | null;
  booking_snapshot?: {
    package_name?: string | null;
    duration_days?: number | null;
  } | null;
};

/** Feature 5 — the "What to Expect" card mirroring the server-side
 *  `build_what_to_expect` output in `app/tools/proposal_generator.py`. */
export type WhatToExpect = {
  park: string;
  weather: string;
  packing_tips: string[];
  did_you_know: string;
};

/** Feature 3 — one `match_packages` result flattened into the fields a
 *  comparison card needs. Mirrors `match_summary` in
 *  `app/tools/package_matcher.py`, surfaced via `case.latest_matches`. */
export type LocationSharingScope = "private" | "guide" | "trackers";

export type MomentKind =
  | "fauna"
  | "flora"
  | "person_met"
  | "milestone"
  | "culture_audio";

export type VisibilityScope = "private" | "guide" | "trail_pulse";

export type PersonRole =
  | "guide"
  | "porter"
  | "fellow_traveler"
  | "ranger"
  | "local_host";

export type TrackerSightingItem = {
  id: string;
  moment_kind?: MomentKind;
  species_slugs: string[];
  species_label: string;
  note: string;
  elevation_m?: number | null;
  captured_at: string;
  is_own: boolean;
  same_circuit?: boolean;
  park_label?: string | null;
  tracker_handle: string;
  sensitive_protected: boolean;
  lat: number;
  lng: number;
  location_precision: "field_gps" | "sector_only" | string;
  photo_url?: string | null;
};

export type TrackerSightingsResponse = {
  sightings: TrackerSightingItem[];
  count: number;
  hours: number;
};

export type TrailCompanionItem = {
  encounter_ref: string;
  handle: string;
  display_label: string;
  lat: number;
  lng: number;
  elevation_m?: number | null;
  last_seen_at: string;
  same_circuit: boolean;
  activity_label: string;
  can_meet_here: boolean;
};

export type TrailCompanionsResponse = {
  companions: TrailCompanionItem[];
  count: number;
  sharing_enabled: boolean;
};

export type TrailEncounterRequest = {
  person_name: string;
  person_role: PersonRole;
  note?: string | null;
  lat?: number | null;
  lng?: number | null;
  elevation_m?: number | null;
  location_label?: string | null;
  encounter_ref?: string | null;
  consent_confirmed: boolean;
  visibility_scope?: "private" | "guide";
};

export type PackageMatchSummary = {
  package_id: string;
  name: string;
  tier: string;
  duration_days: number;
  lodges_count: number;
  parks: string[];
  best_for: string;
  score: number;
  reasons: string[];
  country?: string;
  price_usd?: number;
  price_basis?: string;
  includes?: string[];
  best_months?: string[];
  lodges?: string[];
  discovery_status?: string;
  preliminary_message?: string | null;
  /** Uploaded hero image URL for the package, passed through from
   *  `match_summary()` (app/tools/package_matcher.py). Null/absent when no
   *  hero photo has been uploaded yet -- PackageCompare falls back to its
   *  tier-tinted gradient placeholder in that case. */
  hero_image_url?: string | null;
  booking_snapshot?: {
    package_name?: string | null;
    duration_days?: number | null;
  } | null;
};

export type EscalationRecord = {
  id: string;
  status: "open" | "resolved";
  // Full shape only present for staff (unredacted) payloads.
  reason?: string;
  thread_blocked?: boolean;
};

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

export type PaymentRecord = {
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
};

export type ExtraChargeRecord = {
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
};

export type SafariFolioSummary = {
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
};

/**
 * Mirrors `app/state_schema.py::ChecklistItem` — one readiness-checklist
 * entry tracked during PRE_DEPARTURE. Self-attested ticks only — no file
 * uploads in Phase A. `updated_by` is `"client"`, `"agent"`, or
 * `"ops:<email>"`.
 */
export type ChecklistItem = {
  key: string;
  label: string;
  status: "pending" | "done";
  required: boolean;
  note: string | null;
  updated_at: string | null;
  updated_by: string | null;
};

/** Mirrors the `trip_brief` block in `app/live_safari.py::case_payload`. */
export type TripBriefInfo = {
  version: number;
  summary: string;
  generated_at: string;
  url: string;
};

/** A durable Campfire prompt delivered or pending for this case. */
export type CampfirePrompt = {
  id: string;
  prompt_text: string;
  schedule_kind: string;
  definition_id?: string | null;
  delivery_channel: "email" | "in_app_chat" | null;
  delivered_at: string | null;
  created_at: string;
};

/**
 * Mirrors the `photo` block `_sighting_payload` renders for each sighting in
 * `app/live_safari.py::case_payload` — the raw bytes stay in the media store,
 * so the payload only carries whether a photo exists and the gated URL to load
 * it through `GET /api/cases/{id}/sightings/{sid}/photo`.
 */
export type MediaFramingHint = "portrait" | "landscape" | "square";

export type EvidenceTier =
  | "verified_exif_gps"
  | "device_gps"
  | "exif_only"
  | "discrepancy_review"
  | "route_inferred"
  | "unverified_note";

export type SightingPhotoInfo = {
  has_photo: boolean;
  url: string | null;
  is_video?: boolean;
  content_type?: string | null;
  width?: number | null;
  height?: number | null;
  aspect_ratio?: number | null;
  framing_hint?: MediaFramingHint | null;
};

/**
 * Mirrors `app/state_schema.py::SightingRecord` as rendered by
 * `_sighting_payload` (datetimes → ISO strings, `photo` → `SightingPhotoInfo`).
 * `id` is a client-minted UUID (the offline-dedupe key); `location_source` /
 * `location_discrepancy` are server-derived from EXIF reconciliation.
 */
export type SightingSurfaceMedia = {
  id: string;
  usage: "moment_player" | "client_story" | "instagram_export" | "sighting_primary" | "sighting_gallery" | "memoir_cover";
  storage_url: string;
  alt_text: string | null;
  sort_order: number;
};

export type SightingRecord = {
  id: string;
  captured_at: string;
  note: string | null;
  lat: number | null;
  lng: number | null;
  accuracy_m: number | null;
  heading_deg: number | null;
  photo: SightingPhotoInfo;
  /** Closed-surface image bases supplied by the case-scoped media API. */
  media?: SightingSurfaceMedia[];
  location_source: "client_gps" | "exif" | "none";
  location_discrepancy: boolean;
  recorded_by: string;
  synced_at: string;
  moment_kind?: MomentKind;
  visibility_scope?: VisibilityScope;
  person_name?: string | null;
  person_role?: PersonRole | string | null;
  is_mutual_encounter?: boolean;
  elevation_m?: number | null;
  provenance?: string | null;
  species_slugs?: string[];
  tags?: string[];
  share_with_trackers?: boolean;
  location_precision?: string | null;
  evidence_tier?: EvidenceTier | null;
  evidence_summary?: string | null;
  route_chainage_m?: number | null;
  route_progress_pct?: number | null;
  showcase_consent?: boolean;
  showcase_consent_at?: string | null;
  showcase_attribution?: string | null;
};

/** Authoritative case payload — the ONLY source the client portal renders state from. */
export type SafariCase = {
  id: string;
  session_id: string | null;
  user_id: string;
  // The outfitter this case belongs to. Used to resolve branding (name,
  // logo, colour) for a case opened via a direct/shared link
  // (`/client/?case_id=...`), which never goes through the
  // CompanyPicker/StartView slug-based branding flow — see App.tsx's
  // company-branding-from-case effect.
  company_id?: string | null;
  // Case-scoped bearer credential (app/live_safari.py::make_case_access_token)
  // granting this client access to their own case (including chat) with no
  // login required — present on every authoritative envelope, not just a
  // brand-new case's. Optional here only for defensiveness against an older
  // cached/offline snapshot payload that predates this field.
  access_token?: string;
  current_step: SafariJourneyStep;
  client: ClientProfile;
  preferences: TripPreferences | null;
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
  booking?: {
    package_id?: string;
    package_name?: string | null;
    price_usd?: number;
    duration_days?: number | null;
    lodges?: Array<{
      id?: string | null;
      name?: string | null;
      park?: string | null;
      country?: string | null;
      nights?: number;
      lat?: number | null;
      lng?: number | null;
      hero_image_url?: string | null;
    }>;
  } | null;
  location_trail?: Array<{
    lat: number;
    lng: number;
    accuracy_m?: number | null;
    heading_deg?: number | null;
    speed_mps?: number | null;
    ts?: string;
  }>;
  checklist: ChecklistItem[];
  trip_brief: TripBriefInfo | null;
  travel_date: string | null;
  sightings: SightingRecord[];

  // Feature 3: the latest `match_packages` top-N results, persisted server-side
  // so the portal renders visual comparison cards from the authoritative case
  // update (never from ephemeral tool-call frames).
  latest_matches?: PackageMatchSummary[];
  // Feature 4: experiences/animals/places the client asked Zuri to keep on
  // their wish list; carried in the chat context every turn.
  wishlist?: string[];

  // Phase C (plan §Phase C Task 27) — memoir + post-trip metadata. These mirror
  // `SafariCase`'s committed ORM fields in app/state_schema.py; the case_payload
  // renderer appends them in a separate task, so they stay optional here and the
  // POST_TRIP view guards each with a truthiness check.
  memoir_artifact_id?: string | null;
  memoir_generated_at?: string | null;
  memoir_version?: number;
  trip_ended_at?: string | null;
  campfire_prompts?: CampfirePrompt[];
  travel_documents?: TravelDocumentRecord[];

  trip_started_at: string | null;
  // Real-time location sharing toggle (IN_TRIP). The client portal reads
  // this to render the sharing control; the trail itself is served by the
  // internal endpoint (ops-only, token-gated).
  location_sharing_enabled?: boolean;
  location_sharing_scope?: LocationSharingScope;
  location_telemetry_summary?: {
    consent?: boolean;
    sharing_scope?: LocationSharingScope;
    storage?: string;
    retention_hours?: number;
    recorded_samples?: number;
  } | null;
  pending_signals: string[];
  step_entered_at: string;
  time_in_state_seconds: number;
  created_at: string;
  updated_at: string;
  redacted_for_client: boolean;
};

export type CaseEnvelope = { case: SafariCase };

/** Durable, case-owned Campfire record. Assistant text is conversation only;
 * memoir inclusion is available exclusively on traveler memories. */
export type CampfireThreadMessage = {
  id: string;
  turn_id: string | null;
  role: "traveler" | "assistant" | "prompt";
  text: string;
  reviewed_text: string | null;
  status: "partial" | "final";
  include_in_memoir: boolean;
  inclusion_revision: number;
  card_hidden: boolean;
  attachment_ids: string[];
  created_at: string;
};

export type CampfireMessagesPage = {
  messages: CampfireThreadMessage[];
  next_cursor: string | null;
};

export type StoryProgress = {
  revision: number;
  last_stop_id: string | null;
  replay_completed_revision: string | null;
  previewed_edition_id: string | null;
  reflection_dismissed_at: string | null;
  reflection_snoozed_until: string | null;
};

export type MemoirStatus = {
  state: "not_requested" | "queued" | "generating" | "ready" | "ready_partial" | "failed";
  job_id: string | null;
  job_status: string | null;
  version: number | null;
  edition_id: string | null;
  generated_at: string | null;
  outdated: boolean;
  failure_code: string | null;
  source_revision?: string | null;
};

export type MemoirPreview = {
  schema_version: "memoir_preview.v1";
  version: number;
  generated_at: string | null;
  cover_title: string;
  chapters: Array<{ id: string; title: string; occurred_at: string; has_photo: boolean; location_hidden: boolean }>;
  map: { available: boolean; reason?: string };
  sections: Record<string, string>;
};

// ---------------------------------------------------------------------------
// Sighting offline drafts (plan §8 Task 10) — client-side shapes for the
// IndexedDB outbox. `SightingDraft` is the capture-form input (no id /
// captured_at — the outbox mints those); `SightingPostInput` is the shape
// `postSighting` posts as multipart (mirrors `SightingSyncRequest` in
// app/fast_api_app.py). `photo` is a `Blob` while queued; the server stores
// bytes out-of-band and returns a `SightingPhotoInfo` reference.
// ---------------------------------------------------------------------------

export type SightingDraft = {
  caseId: string;
  note: string | null;
  lat: number | null;
  lng: number | null;
  accuracy_m: number | null;
  heading_deg: number | null;
  /** Consent is recorded per immutable entry, never inferred later. */
  location_consent?: boolean;
  media_consent?: boolean;
  moment_kind?: MomentKind;
  visibility_scope?: VisibilityScope;
  person_name?: string | null;
  person_role?: PersonRole | string | null;
  elevation_m?: number | null;
  species_slugs?: string[];
  tags?: string[];
  share_with_trackers?: boolean;
  showcase_consent?: boolean;
  showcase_attribution?: string | null;
  photo: Blob | null;
  captured_at?: string | null;
  media_type?: string | null;
};

export type SightingPostInput = {
  id: string;
  captured_at: string;
  note: string | null;
  lat: number | null;
  lng: number | null;
  accuracy_m: number | null;
  heading_deg: number | null;
  location_consent?: boolean;
  media_consent?: boolean;
  moment_kind?: MomentKind;
  visibility_scope?: VisibilityScope;
  person_name?: string | null;
  person_role?: PersonRole | string | null;
  elevation_m?: number | null;
  species_slugs?: string[];
  tags?: string[];
  share_with_trackers?: boolean;
  showcase_consent?: boolean;
  showcase_attribution?: string | null;
  photo: Blob | null;
  media_type?: string | null;
};

export type CaseEventRecord = {
  id: string;
  ts: string;
  kind: string;
  // Full shape (actor/detail/payload) only present for staff callers; the
  // client-redacted variant only has id/ts/kind (see fast_api_app.py).
  actor?: string;
  detail?: string | null;
  payload?: Record<string, unknown>;
};

export type CaseEventsEnvelope = { events: CaseEventRecord[] };

export type JourneyStoryLocation = {
  lat: number;
  lng: number;
  precision: "area" | "exact" | "planned";
  source: "client_gps" | "exif" | "booking";
};

export type JourneyStoryMedia = {
  id: string;
  kind: "image" | "video";
  url: string;
  width?: number | null;
  height?: number | null;
  aspect_ratio?: number | null;
  framing_hint?: MediaFramingHint | null;
};

export type JourneyStoryItem = {
  id: string;
  kind: "day" | "sighting" | "lodge";
  occurred_at: string | null;
  day_number: number | null;
  title: string;
  description: string | null;
  location_label: string | null;
  location: JourneyStoryLocation | null;
  media: JourneyStoryMedia[];
  moment_kind?: MomentKind | null;
  visibility_scope?: VisibilityScope | null;
  person_name?: string | null;
  person_role?: PersonRole | string | null;
  elevation_m?: number | null;
  species_slugs?: string[];
  tags?: string[];
  evidence_tier?: EvidenceTier | null;
  evidence_summary?: string | null;
  route_chainage_m?: number | null;
  route_progress_pct?: number | null;
  showcase_consent?: boolean;
  showcase_attribution?: string | null;
};

export type JourneyStorySegment = {
  id: string;
  kind: "recorded" | "estimated" | "planned";
  coordinates: Array<[number, number]>;
  started_at: string | null;
  ended_at: string | null;
};

export type AuthoredShotKind = "overview" | "travel" | "settle" | "hold";
export type AuthoredTransition = "cut" | "fade" | "orbit" | "tilt";
export type AuthoredAltitudeBasis = "ground_clamp" | "authored";

/**
 * One server-authored replay shot. `camera_intent` carries only renderer
 * enum names and id references — never coordinates, matching the story privacy
 * contract (exact coordinates never enter URLs, logs, or share surfaces).
 */
export type AuthoredReplayShot = {
  ordinal: number;
  kind: AuthoredShotKind;
  stop_id: string | null;
  camera_intent: {
    mode: "global" | "follow" | "top-down" | "tilt" | "north";
    transition: AuthoredTransition;
    altitude_basis: AuthoredAltitudeBasis;
  };
  source_refs: string[];
  duration_ms: number;
};

export type AuthoredReplay = {
  replay_id: string;
  status: "draft" | "published";
  source_revision: string;
  created_at?: string | null;
};

export type ReplayShotsResponse = {
  replay: AuthoredReplay | null;
  shots: AuthoredReplayShot[];
};

export type TerrainArchetype = "alpine" | "river_gorge" | "savannah_plains" | "coastal_lake";

export type TerrainSamplePoint = {
  lat: number;
  lng: number;
  elev_m: number;
};

export type BeatFlightDirective = {
  stop_id: string;
  hover_agl_m: number;
  beat_agl_m: number;
  pitch_deg: number;
  look_ahead_m: number;
  dwell_ms: number;
  pace_multiplier: number;
  camera_cue: string;
};

export type JourneyFlightDirectorPlan = {
  schema_version: "flight_director.v1";
  story_revision: string;
  source: "gemini_director" | "deterministic_profile";
  model_id: string | null;
  archetype: TerrainArchetype;
  director_summary: string;
  beats: BeatFlightDirective[];
  calibrated_at: string;
};

export type TerrainProfile = {
  archetype: TerrainArchetype;
  min_elev_m: number;
  max_elev_m: number;
  relief_m: number;
  p90_slope_deg: number;
  corridor_length_m: number;
  recommended_overview_agl_m: number;
  recommended_beat_agl_m: number;
  recommended_cruise_agl_m: number;
  recommended_cruise_speed_mps: number;
  recommended_pitch_deg: number;
  elevation_source: string;
  sample_points: TerrainSamplePoint[];
  flight_director?: JourneyFlightDirectorPlan | null;
};

export type JourneyStoryPage = {
  schema_version: "journey_story.v1";
  case_id: string;
  revision: string;
  generated_at: string;
  trip: {
    travel_date: string | null;
    duration_days: number | null;
    trip_ended_at: string | null;
    day_basis: "utc" | "booking";
  };
  items: JourneyStoryItem[];
  segments: JourneyStorySegment[];
  sources: Array<{
    id: "booking" | "sightings" | "recorded_route";
    status: "available" | "empty" | "stale" | "unavailable" | "not_permitted";
    source_label: string;
    observed_at: string | null;
    fetched_at: string | null;
    expires_at: string | null;
  }>;
  terrain_profile?: TerrainProfile | null;
  next_cursor: string | null;
};

/** Browser-safe, case-scoped map configuration. A future control plane owns values and availability. */
export type ImmersiveMapConfig = {
  revision: string;
  immersiveEnabled: boolean;
  precedence: Array<"google-photoreal-direct" | "google-photoreal-ion" | "ion-bing-aerial" | "ion-bing-labels" | "esri-satellite" | "mapbox-globe" | "mapbox-satellite" | "osm-standard" | "offline-raster" | "offline-story">;
  sources: Array<{ sourceId: ImmersiveMapConfig["precedence"][number]; enabled: boolean; health: "ready" | "unavailable" | "quota_limited" | "not_permitted" | "unknown"; reason: string | null; browserCredential?: string; ionAssetId?: number; allowedTerrain: Array<"ion-world-terrain" | "reearth-mapterhorn" | "mapbox-dem" | "ellipsoid"> }>;
};

// ---------------------------------------------------------------------------
// Chat SSE frames (app/chat_service.py contract)
//
// Each frame is a `{"type": ...}` dict. Intermediate frames are all
// `agent_event` — either a text delta (`text`) or a tool-call notice
// (`tool_call`: the tool name only, never args/results) — or an `error`
// frame on a model/runtime failure this turn. The terminal frame, always
// sent last exactly once (even after an error), is `case_update` carrying
// the authoritative `SafariCase`. Honest-UI: only `case_update` (or a
// fresh `GET /api/cases/{id}`) may ever set `current_step` client-side.
// ---------------------------------------------------------------------------

export type AgentEventFrame = { type: "agent_event"; text?: string; tool_call?: string };
export type ChatErrorFrame = { type: "error"; message: string };
export type CaseUpdateFrame = { type: "case_update"; case: SafariCase };
export type MapCommandFrame = { type: "map_command"; schema_version: 1; command: string; payload: unknown };
/** Grounding evidence is chat-only and intentionally has no map payload. */
export type GroundingSourcesFrame = { type: "grounding_sources"; sources: Array<{ title: string; link: string }> };
export type Sage2ExtractionFrame = {
  type: "sage2_extraction";
  persona: "zuri" | "zaabu";
  latency_ms: number;
  slots: Record<string, string>;
  requires_approval?: boolean;
  authority_label?: string;
  changed_slots?: string[];
  missing_fields?: string[];
  jev_intent?: string | null;
  jev_confidence?: number | null;
  policy_envelope?: string;
  sales_queue_action?: string;
  lead_score?: number;
  negotiation_trigger?: boolean;
  recommended_action?: string;
  delight_score?: number | null;
  escalate_to_ops?: boolean;
  rebook_handoff_ready?: boolean;
};
export type ChatFrame =
  | AgentEventFrame
  | ChatErrorFrame
  | CaseUpdateFrame
  | MapCommandFrame
  | GroundingSourcesFrame
  | Sage2ExtractionFrame
  | { type: string; [key: string]: unknown };

// ---------------------------------------------------------------------------
// Auth
// ---------------------------------------------------------------------------

export type MagicLinkResponse =
  | { status: "dev"; dev_token: string }
  | { status: "sent"; link: string };

/** Response of `POST /api/auth/find-case` (Item E "I don't have my case ID"
 *  recovery). Always `{status: "sent"}` regardless of whether a case was
 *  found for the given email — see `app/fast_api_app.py::find_case_by_email`
 *  for why this is intentionally the same shape either way (anti-enumeration). */
export type FindCaseResponse = { status: "sent" };

export type AuthSessionResponse = {
  status: "ok";
  principal: { uid: string | null; email: string | null };
};

// ---------------------------------------------------------------------------
// Chat context (plan §5/§7) — a small, sanitized hint about what the client
// is looking at, sent with each chat turn. Mirrors `ChatContext` in
// `app/chat_service.py`: `view` is validated server-side against a closed
// whitelist (unknown values are dropped, never rejected) and
// `proposal_version` must be a positive int. The authoritative
// `current_step` is NEVER part of this — the server injects it itself from
// the loaded case, never trusting the client for it.
// ---------------------------------------------------------------------------

export type ChatContextView =
  | "journey"
  | "proposal"
  | "payment"
  | "pre_departure"
  | "confirmed"
  | "in_trip"
  | "post_trip";

export type ChatContext = {
  view?: ChatContextView;
  proposal_version?: number;
  // Feature 4: the client's wish list, carried every turn so the agent keeps it
  // in mind during matching. Mirrors `ChatContext.wishlist` server-side.
  wishlist?: string[];
};
