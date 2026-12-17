/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Top-level client portal app. Single-page, client-side state (no router).
 * Per-step main view: Start (no case) -> Journey (INQUIRY_RECEIVED/
 * QUALIFYING) -> Proposal (PROPOSAL_SENT) -> Proposal/Payment (NEGOTIATING)
 * -> Confirmed (DEPOSIT_PAID, transient) -> PreDeparture (PRE_DEPARTURE).
 * Honest-UI: the view rendered is always derived from `case.current_step`,
 * refetched after every mutating action and polled every 20s while waiting.
 *
 * Chat (plan §7 Task 7) is no longer a full page: a persistent Orb FAB +
 * bottom-sheet drawer overlay every view once a case exists. Each chat turn
 * carries a small sanitized `context` object reflecting whatever main view
 * is actually on screen (see `chatContextFor` below) — the authoritative
 * `current_step` is never taken from the client; the server injects it
 * itself (see `app/chat_service.py::format_chat_context`).
 */

import { useCallback, useEffect, useRef, useState } from "react";
import type { ReactElement } from "react";

import { createAuthSession, getCaseEvents, getCaseWithFallback, getCompanyById, getCompanyBySlug, getStoredToken, sendMagicLink, setStoredToken, startTrip } from "./api";
import type { Company, CompanyBranding } from "./api";
import { ChatDrawer } from "./components/ChatDrawer";
import { CompanyPicker } from "./components/CompanyPicker";
import { ConfirmedView } from "./components/ConfirmedView";
import { DiscoveryForm, formatDiscoveryMessage } from "./components/DiscoveryForm";
import type { DiscoveryAnswers } from "./components/DiscoveryForm";
import { InTripView } from "./components/InTripView";
import { JourneyView } from "./components/JourneyView";
import { Orb } from "./components/Orb";
import type { OrbMode } from "./components/Orb";
import { PaymentPanel } from "./components/PaymentPanel";
import { PostTripView } from "./components/PostTripView";
import { MemoirMapView } from "./components/MemoirMapView";
import { PreDepartureView } from "./components/PreDepartureView";
import { ProposalView } from "./components/ProposalView";
import { SafariModeView } from "./components/SafariModeView";
import { SightingForm } from "./components/SightingForm";
import { StartView } from "./components/StartView";
import { useChatStream } from "./hooks/useChatStream";
import { LandingPage } from "./landing/LandingPage";
import { decideMainRoute } from "./landing/landingGate";
import { useLandingContent } from "./landing/useLandingContent";
import { readAndConsumeCaseLink } from "./lib/caseLink";
import { enqueueMapCommand, type MapCommand } from "./lib/mapCommands";
import { canStartSafariTrip } from "./lib/tripReadiness";
import { discardFailed, flush, pending } from "./offline/outbox";
import type { OutboxEntry } from "./offline/outbox";
import { ACTIVE_STEPS, FUTURE_STEPS } from "./types";
import type { CaseEnvelope, CaseEventRecord, ChatContext, ChatContextView, SafariCase, SafariJourneyStep } from "./types";

const POLL_INTERVAL_MS = 20_000;

// Installed-PWA case restore (plan §8 Task 9): the last resolved case_id (and
// proposal token, when that was the active credential) is persisted to
// localStorage so an installed PWA reopens the last journey on launch instead
// of the Start screen (installed PWAs launch with no URL query params). The
// bearer auth token lives under its own key in api.ts; this pair is only the
// case-routing hint.
const LAST_CASE_ID_KEY = "last_case_id";
const LAST_PROPOSAL_TOKEN_KEY = "last_proposal_token";

// Phase C (plan §Task 18): the outfitter the visitor picked on the company
// picker, persisted so a returning visitor lands straight on their outfitter's
// branded Start screen instead of re-choosing. Cleared by the "Switch
// outfitter" control in the StartView header.
const WANDERLUST_COMPANY_SLUG_KEY = "wanderlust_company_slug";

function readLocalStorage(key: string): string | null {
  try {
    return localStorage.getItem(key);
  } catch {
    // localStorage unavailable (private mode etc.) — best effort only.
    return null;
  }
}

function writeLocalStorage(key: string, value: string | null): void {
  try {
    if (value) localStorage.setItem(key, value);
    else localStorage.removeItem(key);
  } catch {
    // ignore
  }
}

function prefixAppPath(url: string): string {
  if (typeof window === "undefined") return url;
  const pfx = (window as unknown as { __prefixAppPath?: (u: string) => string }).__prefixAppPath;
  return typeof pfx === "function" ? pfx(url) : url;
}

/** Append `?t=<token>` (and proxy subpath prefix) to case-scoped API media URLs so `<img>` / CSS backgrounds authenticate cleanly. */
function authorizeCaseMediaUrls(c: SafariCase, token: string | null | undefined): SafariCase {
  const withToken = <T extends string | null | undefined>(url: T): T => {
    if (!url) return url;
    let out: string = url;
    if (token && (out.startsWith("/api/cases/") || out.includes("/api/cases/")) && !/[?&]t=/.test(out)) {
      out = `${out}${out.includes("?") ? "&" : "?"}t=${encodeURIComponent(token)}`;
    }
    return prefixAppPath(out) as T;
  };
  return {
    ...c,
    client: c.client
      ? {
          ...c.client,
          avatar_url: withToken(c.client.avatar_url),
        }
      : c.client,
    sightings: (c.sightings || []).map((s) => ({
      ...s,
      photo: s.photo
        ? {
            ...s.photo,
            url: withToken(s.photo.url),
          }
        : s.photo,
      media: s.media
        ? s.media.map((m) => ({
            ...m,
            storage_url: withToken(m.storage_url),
          }))
        : s.media,
    })),
    travel_documents: c.travel_documents
      ? c.travel_documents.map((d) => ({
          ...d,
          url: withToken(d.url),
        }))
      : c.travel_documents,
    trip_brief: c.trip_brief
      ? {
          ...c.trip_brief,
          url: withToken(c.trip_brief.url),
        }
      : c.trip_brief,
  };
}

/** Sub-page shown while the case is pre-DEPOSIT_PAID; DEPOSIT_PAID/PRE_DEPARTURE get their own dedicated views below. */
type MainView = "journey" | "proposal" | "payment";

function readUrlParams(): { caseId: string | null; token: string | null } {
  const params = new URLSearchParams(window.location.search);
  if (params.get("landing") === "1" || params.get("homepage") === "1") {
    return { caseId: null, token: null };
  }
  const { caseId, proposalToken } = readAndConsumeCaseLink();
  if (caseId) return { caseId, token: proposalToken };
  // No URL params (e.g. an installed PWA launch): fall back to the last case
  // we restored, so the client lands on their journey, not the Start screen.
  const storedCaseId = readLocalStorage(LAST_CASE_ID_KEY);
  if (storedCaseId) {
    return { caseId: storedCaseId, token: readLocalStorage(LAST_PROPOSAL_TOKEN_KEY) };
  }
  return { caseId: null, token: null };
}

/** Shareable per-outfitter link (`/client/?outfitter={slug}`): lets an
 *  outfitter hand a prospective client a link that lands them directly on
 *  their own branded Start screen instead of the generic CompanyPicker.
 *  Distinct from `?case_id=...` (an existing case) — this is for a visitor
 *  who has no case yet. Read once on first load; `null` when absent so the
 *  normal CompanyPicker/localStorage-restore flow is untouched. */
function readOutfitterSlugParam(): string | null {
  const params = new URLSearchParams(window.location.search);
  return params.get("outfitter");
}

/** CMS preview (`?preview=<revision>` or `?revision=<revision|draft>`): read
 *  once and handed to `useLandingContent` so staff can preview a draft/revision
 *  with their shared-origin `firebase_token`. `null` when absent. */
function readPreviewParam(): string | null {
  const params = new URLSearchParams(window.location.search);
  return params.get("preview") ?? params.get("revision");
}

function pushCaseIdToUrl(caseId: string, token?: string | null): void {
  const url = new URL(window.location.href);
  url.searchParams.set("case_id", caseId);
  if (token) url.searchParams.set("t", token);
  window.history.replaceState({}, "", url.toString());
  // Persist so an installed PWA restores this case on next launch.
  writeLocalStorage(LAST_CASE_ID_KEY, caseId);
  writeLocalStorage(LAST_PROPOSAL_TOKEN_KEY, token ?? null);
}

/** Clears a stale stored case so a gone/unauthorized case doesn't loop a failed load on every launch. Safe to call after a definitive 404/403 — NOT after a transient network error (offline relaunch must still restore). */
function clearStoredCase(): void {
  writeLocalStorage(LAST_CASE_ID_KEY, null);
  writeLocalStorage(LAST_PROPOSAL_TOKEN_KEY, null);
}

function stepLabelFor(step: SafariJourneyStep): string {
  const all = [...ACTIVE_STEPS, ...FUTURE_STEPS];
  return all.find((s) => s.step === step)?.label ?? step;
}

/** Maps the current main view (plus the authoritative step) to the sanitized `ChatContext` sent with each turn. */
function chatContextFor(mainView: MainView, safariCase: SafariCase): ChatContext {
  let view: ChatContextView;
  if (safariCase.current_step === "DEPOSIT_PAID") {
    view = "confirmed";
  } else if (safariCase.current_step === "PRE_DEPARTURE") {
    view = "pre_departure";
  } else if (safariCase.current_step === "IN_TRIP") {
    view = "in_trip";
  } else if (safariCase.current_step === "POST_TRIP") {
    view = "post_trip";
  } else {
    view = mainView;
  }
  const context: ChatContext = { view };
  if (view === "proposal" && safariCase.latest_proposal) {
    context.proposal_version = safariCase.latest_proposal.version;
  }
  // Feature 4: carry the client's wish list every turn so the agent keeps it in
  // mind during matching (mirrors ChatContext.wishlist server-side).
  if (safariCase.wishlist && safariCase.wishlist.length > 0) {
    context.wishlist = safariCase.wishlist;
  }
  return context;
}

/** Human-readable "Viewing: …" half of the drawer's context chip. */
function viewLabelFor(context: ChatContext, safariCase: SafariCase): string {
  switch (context.view) {
    case "proposal":
      return context.proposal_version ? `Proposal v${context.proposal_version}` : "Your proposal";
    case "payment":
      return "Payment";
    case "confirmed":
      return "Deposit confirmation";
    case "pre_departure":
      return "Pre-departure";
    case "in_trip":
      return "On safari";
    case "post_trip":
      return "Welcome home";
    default:
      return safariCase.client.name ? `${safariCase.client.name}'s journey` : "Your safari journey";
  }
}

export default function App(): ReactElement {
  const [safariCase, setSafariCase] = useState<SafariCase | null>(null);
  const [proposalToken, setProposalToken] = useState<string | null>(null);
  const [mainView, setMainView] = useState<MainView>("journey");
  const [universalView, setUniversalView] = useState<"standard" | "safari_mode" | "globe">(() => {
    const params = new URLSearchParams(window.location.search);
    if (params.get("view") === "3d" || params.get("view") === "globe") return "globe";
    if (params.get("view") === "safari") return "safari_mode";
    return "standard";
  });
  const [initialChatMessage, setInitialChatMessage] = useState<string | null>(null);
  const [events, setEvents] = useState<CaseEventRecord[]>([]);
  const [loading, setLoading] = useState(true);
  const [magicLinkStatus, setMagicLinkStatus] = useState<string | null>(null);
  const [magicLinkEmail, setMagicLinkEmail] = useState("");
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [chatInput, setChatInput] = useState("");
  const [unread, setUnread] = useState(false);
  // Feature 2: pre-chat discovery questions. Before the Orb drawer opens for
  // the first time (INQUIRY_RECEIVED), a short preference card is shown instead.
  // Gated once per case via localStorage so a reload doesn't re-prompt.
  const [showDiscovery, setShowDiscovery] = useState(false);
  // Phase C (plan §Task 18): selected outfitter branding. Null until a company
  // is chosen on the picker (or restored from localStorage) — when null AND
  // there's no case context, the CompanyPicker is shown. `companyLoading`
  // covers the stored-slug → full-branding fetch on launch.
  const [companyBranding, setCompanyBranding] = useState<CompanyBranding | null>(null);
  const [companyLoading, setCompanyLoading] = useState(false);
  // Outfitters listed in LANDING_OUTFITTER_SLUGS show the cinematic
  // LandingPage instead of the classic StartView once branding resolves.
  // "Resume my journey" (and the sheet's resume link) flips this true to
  // fall back to StartView's resume/magic-link flow without touching any
  // case_id/proposal-token restore logic below.
  const [showClassicStart, setShowClassicStart] = useState(false);
  // Shareable per-outfitter link (`?outfitter=<slug>`): true while resolving
  // the slug from the URL so the picker doesn't flash before the outfitter's
  // branding loads. Distinct from `companyLoading` (the localStorage-restore
  // path) only in its error UX: an invalid/inactive slug shows an explicit
  // "link not valid" notice instead of silently falling through to the
  // CompanyPicker, since a bad shared link is the outfitter's own mistake to
  // fix, not something the visitor should have to work around unassisted.
  const [outfitterLinkError, setOutfitterLinkError] = useState<string | null>(null);
  // Phase B (plan §8 Task 11): offline/sync state for the IN_TRIP journal.
  const [online, setOnline] = useState<boolean>(() =>
    typeof navigator !== "undefined" ? navigator.onLine : true,
  );
  const [pendingEntries, setPendingEntries] = useState<OutboxEntry[]>([]);
  const [syncing, setSyncing] = useState(false);
  const [lastSyncedAt, setLastSyncedAt] = useState<string | null>(null);
  const [showCapture, setShowCapture] = useState(false);
  const [capturePrefill, setCapturePrefill] = useState<Partial<import("./types").SightingDraft> | null>(null);
  const [captureBanner, setCaptureBanner] = useState<string | null>(null);
  const [startingTrip, setStartingTrip] = useState(false);
  const [mapCommands, setMapCommands] = useState<MapCommand[]>([]);
  const pollRef = useRef<number | null>(null);
  const sentInitialRef = useRef(false);
  const prevMessageCountRef = useRef(0);
  // Stable refs so the flush/online/visibility effects can fire a flush without
  // re-subscribing on every render (the handlers read the latest case id/token).
  const caseIdRef = useRef<string | null>(null);
  const tokenRef = useRef<string | null>(null);

  const applyCase = useCallback((envelope: CaseEnvelope) => {
    const existingToken = getStoredToken();
    // Case-scoped access token (app/live_safari.py::make_case_access_token):
    // refresh whenever switching between case-scoped sessions (preserving a
    // magic-link / Identity Platform session that does not start with
    // `case-access:`), and do so before updating `safariCase` so child mounts
    // immediately authorize API fetches and tokenized <img> URLs cleanly.
    if (envelope.case.access_token && (!existingToken || existingToken.startsWith("case-access:"))) {
      setStoredToken(envelope.case.access_token);
    }
    const mediaToken = envelope.case.access_token || existingToken;
    setSafariCase(authorizeCaseMediaUrls(envelope.case, mediaToken));
    // Every authoritative envelope (getCase, mutation, chat case_update) is a
    // fresh sync point — record it so the sync strip / offline banner can show
    // "last synced HH:MM" / "showing data saved at HH:MM".
    setLastSyncedAt(new Date().toISOString());
    const step = envelope.case.current_step;
    if (step === "PROPOSAL_SENT") {
      setMainView("proposal");
    } else if (step === "NEGOTIATING") {
      setMainView((prev) => (prev === "payment" ? "payment" : "proposal"));
    } else {
      setMainView("journey");
    }
  }, []);

  const refreshEvents = useCallback(async (caseId: string) => {
    try {
      const envelope = await getCaseEvents(caseId);
      setEvents(envelope.events);
    } catch {
      // Notifications are best-effort; a failed fetch should not break the app.
    }
  }, []);

  const refreshCase = useCallback(
    async (caseId: string, token?: string | null) => {
      const { envelope, fromSnapshot, savedAt } = await getCaseWithFallback(caseId, token);
      applyCase(envelope);
      if (fromSnapshot && savedAt) {
        // Snapshot data is not a fresh sync point — show its saved-at time in
        // the offline banner / sync strip instead of the current clock.
        setLastSyncedAt(savedAt);
      }
      if (!fromSnapshot) {
        await refreshEvents(caseId);
      }
    },
    [applyCase, refreshEvents],
  );

  // Phase B: re-read the offline outbox for the active case. The IN_TRIP
  // timeline renders pending entries from here (the one sanctioned honest-UI
  // exception to "render only from the server payload"). Best-effort — an
  // unavailable IndexedDB must never break the view.
  const refreshPending = useCallback(async (caseId: string) => {
    try {
      setPendingEntries(await pending(caseId));
    } catch {
      // IndexedDB unavailable (private mode, quota) — best effort only.
    }
  }, []);

  // Coordinated flush + refresh: POST queued sightings one-at-a-time, then
  // re-read the outbox (pending badges clear) and re-fetch the authoritative
  // case (synced sightings appear). The outbox mutex serializes concurrent
  // calls; doing the refresh HERE (after `flush` settles) — rather than firing
  // a second `flush` from the capture form — guarantees the UI doesn't go
  // stale when the mutex would otherwise short-circuit a concurrent flush.
  const syncNow = useCallback(
    async (caseId: string, token?: string | null) => {
      setSyncing(true);
      try {
        await flush(caseId);
      } catch {
        // flush swallows most errors internally; a thrown error here is still
        // non-fatal — the entries stay queued for the next trigger.
      }
      await refreshPending(caseId);
      await refreshCase(caseId, token).catch(() => undefined);
      setSyncing(false);
    },
    [refreshPending, refreshCase],
  );

  // Chat lives here (Orb + drawer), hoisted above the case exists/not-exists
  // conditional renders below per rules-of-hooks — `caseId` is "" until a
  // case loads, at which point `useChatStream`'s internal effect hydrates
  // persisted ADK turns or seeds a stage-appropriate greeting once.
  const initialGreeting = safariCase
    ? safariCase.current_step === "POST_TRIP"
      ? `Welcome home${safariCase.client.name ? `, ${safariCase.client.name}` : ""}! I'm Zaabu, your campfire companion. Pull up a log and tell me your favorite moment from ${safariCase.booking?.package_name || "your safari"}.`
      : safariCase.current_step === "IN_TRIP"
        ? `Hope you're having an unforgettable day on ${safariCase.booking?.package_name || "safari"}! Ask me about routes, wildlife sightings, lodges, or tap Sighting to capture a moment.`
        : safariCase.current_step === "PRE_DEPARTURE"
          ? `Welcome to your all-in-one Pre-Departure Hub${safariCase.booking?.package_name ? ` for ${safariCase.booking.package_name}` : ""}! Here you can confirm every trip requirement, review what to wear and pack, and upload your passport, visas, permits, and vaccination certificates directly onto your Safari Pass.`
          : safariCase.current_step === "PROPOSAL_SENT"
            ? `Your tailored proposal${safariCase.latest_proposal?.booking_snapshot?.package_name ? ` for ${safariCase.latest_proposal.booking_snapshot.package_name}` : ""} is ready above. Ask any questions or tap Request Changes / Accept & Reserve.`
            : safariCase.current_step === "NEGOTIATING"
              ? "Welcome back — let me know if you'd like any changes to your proposal, or say the word when you're ready to reserve."
              : safariCase.current_step === "DEPOSIT_PAID"
                ? `Your deposit is confirmed! I'm preparing your pre-departure checklist${safariCase.booking?.package_name ? ` for ${safariCase.booking.package_name}` : ""}.`
                : `Welcome${safariCase.client.name ? `, ${safariCase.client.name}` : ""}! I'm Zuri, your safari concierge. Tell me your travel month, group size, and wishlist so I can match the best safari options for you.`
    : undefined;
  const offlineFactSummary = safariCase
    ? [
        safariCase.booking?.package_name || safariCase.latest_proposal?.package_id || "Safari Itinerary",
        `Step: ${safariCase.current_step}`,
        safariCase.checklist.length
          ? `Checklist: ${safariCase.checklist.filter((c) => c.status === "done").length}/${safariCase.checklist.length} done`
          : null,
        safariCase.sightings.length
          ? `Sightings logged: ${safariCase.sightings.length}`
          : null,
        safariCase.trip_brief?.summary ? `Brief: ${safariCase.trip_brief.summary}` : null,
      ]
        .filter(Boolean)
        .join(" | ")
    : undefined;
  const {
    messages,
    sendMessage,
    submitEdgeFeedback,
    streaming,
    lastToolCall,
    activeToolLabel,
    turnSteps,
    lastError,
    matchHint,
    mapCommand,
    sage2Extraction,
  } = useChatStream({
    caseId: safariCase?.id ?? "",
    onCaseUpdate: applyCase,
    initialGreeting,
    proposalToken,
    offlineFactSummary,
  });

  useEffect(() => {
    if (mapCommand) setMapCommands((queue) => enqueueMapCommand(queue, mapCommand));
  }, [mapCommand]);

  // Browser tab title (Task 19 follow-up): `index.html`'s <title> is a
  // static build artifact hardcoded to "Big Ten Safaris" from before
  // multi-tenancy existed, so it never reflects the outfitter the client
  // actually picked/was invited by. Keep the tab title in sync with the
  // resolved company branding once available; fall back to the static
  // default (set in index.html) until branding resolves.
  useEffect(() => {
    if (companyBranding?.name) {
      document.title = `${companyBranding.name} — Your Journey`;
    }
  }, [companyBranding]);

  // Resolve a case from the URL (proposal/magic link) on first load, or —
  // when there are no URL params (installed PWA launch) — from the last case
  // persisted to localStorage (plan §8 Task 9).
  useEffect(() => {
    const { caseId, token } = readUrlParams();
    if (!caseId) {
      setLoading(false);
      return;
    }
    setProposalToken(token);
    // Persist the resolved case so an installed PWA relaunch (no URL params)
    // restores it. Done before the fetch so an offline launch still records
    // the case to restore once back online; a definitive 404/403 below clears
    // a genuinely gone/unauthorized case.
    pushCaseIdToUrl(caseId, token);
    refreshCase(caseId, token)
      .catch((err: unknown) => {
        // Fall through to the start view if the case/token is invalid. A
        // definitive 404/403 means the stored case is gone or unauthorized —
        // clear it so a dead case_id doesn't loop a failed load on every
        // launch. Transient network errors (offline launch) are left alone so
        // the next online launch still restores the last case.
        const msg = err instanceof Error ? err.message : "";
        if (/^40[43]\b/.test(msg)) clearStoredCase();
      })
      .finally(() => setLoading(false));
  }, [refreshCase]);

  // Honest-UI polling: re-fetch the authoritative case every 20s while a
  // case is active, so a killed connection or stalled agent turn never
  // leaves the UI stuck showing stale/optimistic state.
  useEffect(() => {
    if (!safariCase) return undefined;
    if (pollRef.current) window.clearInterval(pollRef.current);
    pollRef.current = window.setInterval(() => {
      void refreshCase(safariCase.id, proposalToken).catch(() => undefined);
    }, POLL_INTERVAL_MS);
    return () => {
      if (pollRef.current) window.clearInterval(pollRef.current);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [safariCase?.id]);

  // Phase B (plan §8 Task 11): keep stable refs to the active case id / token
  // so the online/visibility flush handlers below can fire without re-subscribing
  // on every render (and without reading stale closures).
  useEffect(() => {
    caseIdRef.current = safariCase?.id ?? null;
  }, [safariCase?.id]);
  useEffect(() => {
    tokenRef.current = proposalToken;
  }, [proposalToken]);

  // Online/offline indicator + flush triggers. The outbox flushes when we come
  // back online, when the tab becomes visible again, and once on app start while
  // IN_TRIP — plus the manual "Sync now" button (syncNow). Offline, the Orb/chat
  // switches to its disabled mode and the journal keeps working.
  useEffect(() => {
    const goOnline = () => {
      setOnline(true);
      const id = caseIdRef.current;
      if (id) void syncNow(id, tokenRef.current);
    };
    const goOffline = () => setOnline(false);
    const onVisibility = () => {
      if (document.visibilityState === "visible") {
        const id = caseIdRef.current;
        if (id) void syncNow(id, tokenRef.current);
      }
    };
    window.addEventListener("online", goOnline);
    window.addEventListener("offline", goOffline);
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      window.removeEventListener("online", goOnline);
      window.removeEventListener("offline", goOffline);
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, [syncNow]);

  // On entering IN_TRIP, load the pending outbox and attempt an initial flush
  // (drains anything queued while the app was closed). Runs once per case id.
  useEffect(() => {
    if (!safariCase || safariCase.current_step !== "IN_TRIP") return;
    const id = safariCase.id;
    void refreshPending(id);
    if (navigator.onLine) void syncNow(id, proposalToken);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [safariCase?.id, safariCase?.current_step]);

  // The drawer auto-opens on JourneyView (INQUIRY_RECEIVED/QUALIFYING) since
  // chat is the whole experience at this stage (plan §7 Task 7) — once per
  // case, so the client can still close it and keep it closed. Gate on the
  // authoritative `current_step` rather than `mainView === "journey"`:
  // `mainView` also falls back to "journey" for DEPOSIT_PAID/PRE_DEPARTURE
  // (its `else` branch covers every step besides PROPOSAL_SENT/NEGOTIATING),
  // so keying off `mainView` alone force-reopened the drawer on every load
  // of a pre-departure case even after the client explicitly closed it.
  const autoOpenedForCaseRef = useRef<string | null>(null);
  const discoveryResolvedForCaseRef = useRef<string | null>(null);
  useEffect(() => {
    if (!safariCase) return;
    const isJourneyStep =
      safariCase.current_step === "INQUIRY_RECEIVED" || safariCase.current_step === "QUALIFYING";
    if (mainView !== "journey" || !isJourneyStep) return;
    if (autoOpenedForCaseRef.current === safariCase.id) return;
    autoOpenedForCaseRef.current = safariCase.id;
    const key = `discovery_done_${safariCase.id}`;
    if (readLocalStorage(key)) {
      discoveryResolvedForCaseRef.current = safariCase.id;
      setDrawerOpen(true);
    } else {
      discoveryResolvedForCaseRef.current = safariCase.id;
      setShowDiscovery(true);
    }
  }, [safariCase, mainView]);

  // The pending dream-trip message (typed on StartView) auto-sends once the
  // discovery gate has resolved (submitted or skipped). `discoveryResolvedForCaseRef`
  // prevents a double-send race in the first commit before `setShowDiscovery(true)` flushes.
  useEffect(() => {
    if (!safariCase) return;
    if (mainView !== "journey") return;
    if (discoveryResolvedForCaseRef.current !== safariCase.id) return;
    if (showDiscovery) return;
    if (!initialChatMessage || sentInitialRef.current) return;
    sentInitialRef.current = true;
    void sendMessage(initialChatMessage, chatContextFor("journey", safariCase));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [safariCase, mainView, initialChatMessage, showDiscovery]);

  // Unread dot: a frame arrived (message count grew) while the drawer was closed.
  useEffect(() => {
    if (messages.length > prevMessageCountRef.current && !drawerOpen) {
      setUnread(true);
    }
    prevMessageCountRef.current = messages.length;
  }, [messages.length, drawerOpen]);

  useEffect(() => {
    if (drawerOpen) setUnread(false);
  }, [drawerOpen]);

  // Phase C (plan §Task 18): when there's no case context and no resolved
  // branding yet, restore the last chosen outfitter from localStorage so a
  // returning visitor lands on their branded Start screen. If the stored slug
  // 404s (outfitter deactivated), clear it so the picker shows instead.
  useEffect(() => {
    if (safariCase) return; // a case is loaded — the picker is moot
    if (companyBranding) return; // already resolved (chosen this session)
    if (readOutfitterSlugParam()) return; // an explicit shared link always wins — its own effect handles this
    const slug = readLocalStorage(WANDERLUST_COMPANY_SLUG_KEY);
    if (!slug) return; // nothing stored → CompanyPicker shows
    let cancelled = false;
    setCompanyLoading(true);
    getCompanyBySlug(slug)
      .then((branding) => {
        if (!cancelled) setCompanyBranding(branding);
      })
      .catch((err: unknown) => {
        const msg = err instanceof Error ? err.message : "";
        if (/^404\b/.test(msg) && !cancelled) {
          writeLocalStorage(WANDERLUST_COMPANY_SLUG_KEY, null);
        }
      })
      .finally(() => {
        if (!cancelled) setCompanyLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [safariCase, companyBranding]);

  // Shareable per-outfitter link (`?outfitter=<slug>`): resolves once on
  // first load, ahead of (and independent from) the localStorage-restore
  // effect above — an explicit link in the URL always wins over whatever
  // outfitter was previously remembered, since the visitor followed this
  // specific link on purpose. Skipped entirely when a `case_id` is present
  // (that flow resolves branding from the loaded case instead, below).
  useEffect(() => {
    if (safariCase) return;
    if (companyBranding) return;
    const { caseId } = readUrlParams();
    if (caseId) return; // case_id flow owns branding resolution
    const slug = readOutfitterSlugParam();
    if (!slug) return; // no shared link → normal picker/localStorage flow
    let cancelled = false;
    setCompanyLoading(true);
    setOutfitterLinkError(null);
    getCompanyBySlug(slug)
      .then((branding) => {
        if (cancelled) return;
        setCompanyBranding(branding);
        writeLocalStorage(WANDERLUST_COMPANY_SLUG_KEY, branding.slug);
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        const msg = err instanceof Error ? err.message : "";
        setOutfitterLinkError(
          /^404\b/.test(msg)
            ? "This outfitter link is no longer valid. Please ask them for a new link, or pick your outfitter below."
            : "We couldn't load this outfitter's link right now. Please pick your outfitter below.",
        );
      })
      .finally(() => {
        if (!cancelled) setCompanyLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [safariCase, companyBranding]);

  // Direct/shared case links (e.g. a proposal or magic-link URL carrying
  // `?case_id=...`) skip the CompanyPicker/StartView slug-based flow
  // entirely, so `companyBranding` never gets resolved via the effect above.
  // Once a case has loaded, resolve branding straight from its `company_id`
  // so the journey view renders under the correct outfitter's branding
  // instead of falling through to the CompanyPicker.
  useEffect(() => {
    if (!safariCase) return; // no case loaded yet
    if (companyBranding) return; // already resolved (e.g. picker/localStorage)
    const companyId = safariCase.company_id;
    if (!companyId) return; // pre-migration case with no company_id on record
    let cancelled = false;
    getCompanyById(companyId)
      .then((branding) => {
        if (!cancelled) {
          setCompanyBranding(branding);
          writeLocalStorage(WANDERLUST_COMPANY_SLUG_KEY, branding.slug);
        }
      })
      .catch(() => {
        // Best-effort: if the lookup fails, the CompanyPicker/static
        // fallbacks still apply — never block the case view on this.
      });
    return () => {
      cancelled = true;
    };
  }, [safariCase, companyBranding]);

  // Visitor picked an outfitter on the CompanyPicker: persist the slug so a
  // relaunch remembers it, then fetch full branding to restyle the app shell.
  // Falls back to the lightweight list item if the branding fetch fails, so
  // selection never blocks the user on a transient error.
  function handleSelectCompany(company: Company): void {
    writeLocalStorage(WANDERLUST_COMPANY_SLUG_KEY, company.slug);
    setOutfitterLinkError(null);
    setCompanyLoading(true);
    getCompanyBySlug(company.slug)
      .then((branding) => setCompanyBranding(branding))
      .catch(() => {
        setCompanyBranding({
          id: company.id,
          name: company.name,
          slug: company.slug,
          brand_color: company.brand_color,
          logo_artifact_id: null,
          support_email: company.support_email,
          booking_url: null,
        });
      })
      .finally(() => setCompanyLoading(false));
  }

  // "Switch outfitter" (StartView header): clear the stored choice + branding
  // so the CompanyPicker shows again.
  function handleSwitchOutfitter(): void {
    writeLocalStorage(WANDERLUST_COMPANY_SLUG_KEY, null);
    setCompanyBranding(null);
    setShowClassicStart(false);
  }

  function handleCaseReady(envelope: CaseEnvelope, dreamTrip: string): void {
    pushCaseIdToUrl(envelope.case.id);
    sentInitialRef.current = false;
    applyCase(envelope);
    const key = `discovery_done_${envelope.case.id}`;
    if (!readLocalStorage(key)) {
      setShowDiscovery(true);
    }
    discoveryResolvedForCaseRef.current = envelope.case.id;
    autoOpenedForCaseRef.current = envelope.case.id;
    setInitialChatMessage(dreamTrip.trim() || null);
    void refreshEvents(envelope.case.id);
  }

  async function handleResume(caseId: string, email: string): Promise<void> {
    // Dev/AUTH_DISABLED path: /api/auth/session accepts any dev_token and
    // the backend does not actually check the email against the case in
    // that mode. In production, magic-link sign-in issues a real ID token
    // which is what require_case_access checks against case.client.email.
    try {
      const session = await createAuthSession({ dev_token: email });
      if (session.status === "ok" && session.principal.email) {
        setStoredToken(`dev-token-${session.principal.email}`);
      }
    } catch {
      // Ignore — AUTH may be enabled and require a real magic-link flow first.
    }
    pushCaseIdToUrl(caseId);
    await refreshCase(caseId, null);
  }

  async function handleSendMagicLink(): Promise<void> {
    setMagicLinkStatus("Sending…");
    try {
      const resp = await sendMagicLink(magicLinkEmail);
      if (resp.status === "dev") {
        setStoredToken(resp.dev_token);
        setMagicLinkStatus("Signed in (dev mode).");
      } else {
        setMagicLinkStatus("Check your email for a sign-in link.");
      }
    } catch (err) {
      setMagicLinkStatus(err instanceof Error ? err.message : "Could not send the link.");
    }
  }

  async function handleSendChat(): Promise<void> {
    if (!safariCase) return;
    const text = chatInput;
    setChatInput("");
    await sendMessage(text, chatContextFor(mainView, safariCase));
  }

  // Feature 3: a package "tell me more" pick from the comparison cards sends an
  // arbitrary text into the chat (distinct from the typed-input `onSend`).
  async function handleSendChatText(text: string): Promise<void> {
    if (!safariCase) return;
    await sendMessage(text, chatContextFor(mainView, safariCase));
  }

  // Feature 2: discovery answers become the client's structured opening message
  // (the dream-trip note from StartView is folded in), then the drawer opens.
  function handleDiscoverySubmit(answers: DiscoveryAnswers): void {
    if (!safariCase) return;
    writeLocalStorage(`discovery_done_${safariCase.id}`, "1");
    discoveryResolvedForCaseRef.current = safariCase.id;
    sentInitialRef.current = true;
    const dreamTrip = initialChatMessage ?? "";
    const msg = formatDiscoveryMessage(answers, dreamTrip);
    setInitialChatMessage(null); // consumed — suppress the plain auto-send
    setShowDiscovery(false);
    setDrawerOpen(true);
    void sendMessage(msg, chatContextFor("journey", safariCase));
  }

  function handleDiscoverySkip(): void {
    if (!safariCase) return;
    writeLocalStorage(`discovery_done_${safariCase.id}`, "1");
    setShowDiscovery(false);
    setDrawerOpen(true);
    // Any pending dream-trip note is sent by the initialChatMessage effect now
    // that showDiscovery is false; if none, the drawer just opens.
  }

  // Phase B (plan §8 Task 11): IN_TRIP journal handlers.
  function handleSyncNow(): void {
    if (!safariCase) return;
    void syncNow(safariCase.id, proposalToken);
  }

  function handleOpenCapture(prefill?: Partial<import("./types").SightingDraft>): void {
    setCapturePrefill(prefill ?? null);
    setShowCapture(true);
  }

  function handleCancelCapture(): void {
    setShowCapture(false);
    setCapturePrefill(null);
  }

  // The form has already enqueued the draft (safe on-device). Close the form
  // immediately, then kick off the coordinated flush + refresh so the new
  // pending entry renders and — once online — syncs and is replaced by the
  // authoritative sighting.
  function handleSavedCapture(): void {
    setShowCapture(false);
    setCapturePrefill(null);
    setCaptureBanner("Saved to your 3D Safari Map & Memoir.");
    window.setTimeout(() => setCaptureBanner(null), 5000);
    if (safariCase) void syncNow(safariCase.id, proposalToken);
  }

  async function handleDiscardFailed(id: string): Promise<void> {
    try {
      await discardFailed(id);
    } catch {
      // best effort
    }
    if (safariCase) void refreshPending(safariCase.id);
  }

  // PRE_DEPARTURE -> IN_TRIP via the client "Start my trip" CTA. The server
  // re-verifies the travel date; on success the returned IN_TRIP payload is
  // applied (applyCase) and App re-routes to InTripView. Never optimistic.
  async function handleStartTrip(): Promise<void> {
    if (!safariCase || startingTrip) return;
    setStartingTrip(true);
    try {
      const envelope = await startTrip(safariCase.id, proposalToken);
      applyCase(envelope);
      setUniversalView("standard");
      setMainView("journey");
      setCaptureBanner("Your live 3D Safari Map & Sighting Journal is now active.");
      window.setTimeout(() => setCaptureBanner(null), 5000);
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Could not start your trip right now.";
      setCaptureBanner(msg);
      window.setTimeout(() => setCaptureBanner(null), 6000);
      throw err;
    } finally {
      setStartingTrip(false);
    }
  }

  // Company picker gate (plan §Task 18): with no case context, show the
  // outfitter picker until a company is chosen (or restored from storage).
  // `companyLoading` covers the stored-slug → branding fetch on launch so the
  // visitor doesn't flash the picker before their remembered outfitter loads.
  const previewRevision = readPreviewParam();
  const landingEnabledNow =
    !safariCase &&
    !!companyBranding &&
    decideMainRoute({ hasSafariCase: false, companyBranding, showClassicStart }) === "landing";
  const landingContentState = useLandingContent(companyBranding?.slug ?? "", {
    revision: previewRevision,
    enabled: landingEnabledNow,
  });

  if (loading || (!safariCase && companyLoading && !companyBranding)) {
    return <div className="loading">{companyLoading ? "Loading your outfitter…" : "Loading your safari journey…"}</div>;
  }

  if (!safariCase) {
    if (!companyBranding) {
      return <CompanyPicker onSelect={handleSelectCompany} linkError={outfitterLinkError} />;
    }
    const route = decideMainRoute({ hasSafariCase: false, companyBranding, showClassicStart });
    if (route === "landing") {
      return (
        <LandingPage
          company={companyBranding}
          content={landingContentState.content}
          onCaseReady={handleCaseReady}
          onShowClassicStart={() => setShowClassicStart(true)}
          onSwitchOutfitter={handleSwitchOutfitter}
        />
      );
    }
    return (
      <>
        <StartView
          company={companyBranding}
          onSwitchOutfitter={handleSwitchOutfitter}
          onCaseReady={handleCaseReady}
          onResume={handleResume}
        />
        <div className="phone" style={{ paddingTop: 0 }}>
          <div className="startpage" style={{ paddingTop: 0 }}>
            <div className="field">
              <label htmlFor="magic-link-email">Or sign in with a magic link</label>
              <input
                id="magic-link-email"
                type="email"
                data-component-id="input-magic-link-email"
                value={magicLinkEmail}
                onChange={(e) => setMagicLinkEmail(e.target.value)}
                placeholder="you@example.com"
              />
            </div>
            <button
              className="btn-secondary"
              onClick={() => void handleSendMagicLink()}
              data-component-id="btn-send-magic-link"
            >
              Send magic link
            </button>
            {magicLinkStatus && <div className="honest">{magicLinkStatus}</div>}
          </div>
        </div>
      </>
    );
  }

  const chatContext = chatContextFor(mainView, safariCase);
  const contextLabel = `Viewing: ${viewLabelFor(chatContext, safariCase)} · Step: ${stepLabelFor(safariCase.current_step)}`;
  const mode: OrbMode = safariCase.escalation_blocked
    ? "blocked"
    : lastToolCall
      ? "tool"
      : streaming
        ? "streaming"
        : lastError && !drawerOpen
          ? "error"
          : "idle";

  let mainContent: ReactElement;
  if (universalView === "globe") {
    mainContent = (
      <MemoirMapView
        safariCase={safariCase}
        proposalToken={proposalToken}
        onBack={() => setUniversalView("standard")}
      />
    );
  } else if (universalView === "safari_mode") {
    mainContent = (
      <SafariModeView
        safariCase={safariCase}
        proposalToken={proposalToken}
        companyName={companyBranding?.name}
        orbMode={mode}
        unread={unread}
        onOpenChat={() => setDrawerOpen(true)}
        onSendChatText={(text) => {
          setDrawerOpen(true);
          void handleSendChatText(text);
        }}
        onCaseUpdated={applyCase}
        onOpenGlobe={() => setUniversalView("globe")}
        onExitSafariMode={() => setUniversalView("standard")}
        onStartTrip={handleStartTrip}
        startingTrip={startingTrip}
        onOpenProposal={
          safariCase.proposals && safariCase.proposals.length > 0
            ? () => {
                setUniversalView("standard");
                setMainView("proposal");
              }
            : undefined
        }
      />
    );
  } else if (mainView === "proposal") {
    mainContent = (
      <ProposalView
        safariCase={safariCase}
        proposalToken={proposalToken}
        onCaseUpdate={applyCase}
        onRequestChanges={() => setDrawerOpen(true)}
        onGoToPayment={() => setMainView("payment")}
        companyName={companyBranding?.name}
      />
    );
  } else if (mainView === "payment" && safariCase.current_step === "NEGOTIATING") {
    mainContent = (
      <PaymentPanel
        safariCase={safariCase}
        proposalToken={proposalToken}
        onGoToChat={() => setMainView("proposal")}
        onCaseUpdate={applyCase}
        companyName={companyBranding?.name}
      />
    );
  } else if (safariCase.current_step === "DEPOSIT_PAID") {
    mainContent = <ConfirmedView safariCase={safariCase} />;
  } else if (safariCase.current_step === "IN_TRIP") {
    // Phase B (plan §8 Task 11): the client's field journal renders strictly
    // from the authoritative payload + the offline outbox's pending entries.
    mainContent = (
      <InTripView
        safariCase={safariCase}
        events={events}
        pendingEntries={pendingEntries}
        online={online}
        syncing={syncing}
        lastSyncedAt={lastSyncedAt}
        onSyncNow={handleSyncNow}
        onOpenCapture={handleOpenCapture}
        onQuickMemorySaved={handleSavedCapture}
        onDiscardFailed={handleDiscardFailed}
        onCaseUpdated={applyCase}
        companyName={companyBranding?.name}
        proposalToken={proposalToken}
        mapCommands={mapCommands}
      />
    );
  } else if (safariCase.current_step === "PRE_DEPARTURE") {
    mainContent = (
      <PreDepartureView
        case={safariCase}
        proposalToken={proposalToken}
        onRefresh={() => refreshCase(safariCase.id, proposalToken)}
        onCaseUpdated={applyCase}
        onOpenChat={() => setDrawerOpen(true)}
        onOpenSafariMode={() => setUniversalView("safari_mode")}
        onStartTrip={handleStartTrip}
      />
    );
  } else if (safariCase.current_step === "POST_TRIP") {
    // When the memoir's "View interactive trail map" link is clicked
    // (?view=map), show the in-trip map; when ?mode=3d is requested on a
    // completed showcase expedition (e.g. Mount Elgon), launch straight into
    // the 3D Journey Replay surface.
    const mapParams = new URLSearchParams(window.location.search);
    const wantsMapView = mapParams.get("view") === "map" && mapParams.get("mode") === "post_trip";
    const wantsPostTrip3d = mapParams.get("mode") === "3d" || mapParams.get("view") === "3d" || mapParams.get("view") === "globe";
    if (wantsMapView) {
      mainContent = <MemoirMapView safariCase={safariCase} proposalToken={proposalToken} />;
    } else if (wantsPostTrip3d) {
      mainContent = (
        <MemoirMapView
          safariCase={safariCase}
          proposalToken={proposalToken}
          onBack={() => {
            const url = new URL(window.location.href);
            url.searchParams.delete("mode");
            if (url.searchParams.get("view") === "3d" || url.searchParams.get("view") === "globe") {
              url.searchParams.delete("view");
            }
            window.history.replaceState({}, "", url.toString());
            setUniversalView("standard");
          }}
        />
      );
    } else {
      mainContent = (
        <PostTripView
          case={safariCase}
          proposalToken={proposalToken}
          events={events}
          onRefresh={() => void refreshCase(safariCase.id, proposalToken).catch(() => undefined)}
          onCaseUpdated={applyCase}
          onOpenGlobe={() => setUniversalView("globe")}
          onOpenChat={() => setDrawerOpen(true)}
        />
      );
    }
  } else {
    mainContent = (
      <JourneyView
        safariCase={safariCase}
        events={events}
        companyName={companyBranding?.name}
        streaming={streaming}
        onOpenChat={() => setDrawerOpen(true)}
        onOpenProposal={
          safariCase.proposals && safariCase.proposals.length > 0
            ? () => setMainView("proposal")
            : undefined
        }
        onPickPackage={(name) => {
          setDrawerOpen(true);
          void handleSendChatText(`Tell me more about ${name}`);
        }}
        onRequestProposal={(match) => {
          setDrawerOpen(true);
          void handleSendChatText(
            `Please generate a formal proposal for ${match.name ?? match.package_id} (package_id: ${match.package_id}) with exact total pricing.`,
          );
        }}
      />
    );
  }

  const canStartTrip = canStartSafariTrip(safariCase);

  return (
    <>
      {universalView !== "globe" && (
        <aside className="universal-globe-banner" aria-label="Quick journey navigation">
          <div className="universal-globe-banner-inner">
            {canStartTrip && (
              <button
                type="button"
                className="universal-banner-btn universal-banner-start-trip"
                onClick={() => void handleStartTrip().catch(() => {})}
                disabled={startingTrip}
                data-component-id="btn-universal-start-trip"
              >
                <span>{startingTrip ? "Starting safari..." : "Start my trip"}</span>
              </button>
            )}
            {safariCase.proposals && safariCase.proposals.length > 0 && (
              <button
                type="button"
                className={`universal-banner-btn${mainView === "proposal" ? " active" : " btn-proposal-ready-glow"}`}
                onClick={() => setMainView(mainView === "proposal" ? "journey" : "proposal")}
                data-component-id="btn-toggle-proposal-view"
              >
                <span>{mainView === "proposal" ? "<- Journey" : "View Proposal"}</span>
              </button>
            )}
            <button
              type="button"
              className="universal-banner-btn"
              onClick={() => setDrawerOpen(true)}
              data-component-id="btn-banner-open-chat"
            >
              <span>{safariCase.current_step === "POST_TRIP" ? "Chat with Zaabu" : "Chat with Zuri"}</span>
            </button>
            <button
              type="button"
              className={`universal-banner-btn${universalView === "safari_mode" ? " active" : ""}`}
              onClick={() =>
                setUniversalView(universalView === "safari_mode" ? "standard" : "safari_mode")
              }
              data-component-id="btn-universal-safari-mode"
            >
              <span>{universalView === "safari_mode" ? "Standard View" : "Safari Mode"}</span>
            </button>
            <button
              type="button"
              className="universal-banner-btn universal-banner-globe"
              onClick={() => setUniversalView("globe")}
              data-component-id="btn-universal-3d-globe"
            >
              <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
                <circle cx="12" cy="12" r="10" />
                <path d="M12 2a14.5 14.5 0 0 0 0 20 14.5 14.5 0 0 0 0-20" />
                <path d="M2 12h20" />
              </svg>
              3D Safari Globe
            </button>
          </div>
        </aside>
      )}
      <div className="companion-live-region" aria-live="polite" role="status">
        {captureBanner && <div className="companion-toast">{captureBanner}</div>}
      </div>
      {mainContent}
      {universalView !== "safari_mode" && (
        <Orb
          mode={mode}
          currentStep={safariCase.current_step}
          unread={unread}
          open={drawerOpen}
          onToggle={() => setDrawerOpen((v) => !v)}
          offline={!online}
        />
      )}
      <ChatDrawer
        open={drawerOpen}
        onClose={() => setDrawerOpen(false)}
        safariCase={safariCase}
        mode={mode}
        contextLabel={contextLabel}
        messages={messages}
        matchHint={matchHint}
        lastError={lastError}
        streaming={streaming}
        input={chatInput}
        onInputChange={setChatInput}
        onSend={() => void handleSendChat()}
        onSendText={(text) => void handleSendChatText(text)}
        onStaleCaseDetected={clearStoredCase}
        sage2Extraction={sage2Extraction}
        activeToolLabel={activeToolLabel}
        turnSteps={turnSteps}
        onEdgeFeedback={submitEdgeFeedback}
        onNavigateAction={(action) => {
          setDrawerOpen(false);
          if (action === "proposal") {
            setUniversalView("standard");
            setMainView("proposal");
          } else if (action === "map") {
            setUniversalView("globe");
          } else if (action === "memoir") {
            setUniversalView("standard");
            setMainView("journey");
          } else if (action === "start_trip") {
            void handleStartTrip().catch(() => {});
          }
        }}
      />
      {showDiscovery && safariCase && (
        <DiscoveryForm
          dreamTrip={initialChatMessage ?? ""}
          onSubmit={handleDiscoverySubmit}
          onSkip={handleDiscoverySkip}
        />
      )}
      {showCapture && safariCase.current_step === "IN_TRIP" && (
        <SightingForm
          safariCase={safariCase}
          online={online}
          onSaved={handleSavedCapture}
          onCancel={handleCancelCapture}
          companyName={companyBranding?.name}
          prefill={capturePrefill}
          defaultLocationConsent={Boolean(safariCase.location_sharing_enabled)}
          defaultShareWithTrackers={Boolean(
            safariCase.location_sharing_enabled && safariCase.location_sharing_scope === "trackers",
          )}
        />
      )}
    </>
  );
}
