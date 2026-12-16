/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * IN_TRIP view (plan §8 Task 11) — the client’s field journal, shown when
 * `safariCase.current_step === "IN_TRIP"`. Renders strictly from the
 * authoritative `safariCase` payload (sightings, travel_date, pending_signals)
 * plus the offline outbox’s pending entries — the one sanctioned honest-UI
 * exception, each badged “pending sync”. The Zaabu Orb/chat drawer are rendered
 * globally by `App.tsx`; this view adds the “Add sighting” capture entry point
 * positioned beside (above) the orb so both stay visible.
 *
 * Design refs:
 *   /code/.plans/designs/client-portal-intrip-home.html
 *   /code/.plans/designs/client-portal-intrip-offline.html
 */

import { lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { ReactElement } from "react";

import {
  getLodges,
  getPointsOfInterest,
  getNotices,
  getTrackerSightings,
  getTrailCompanions,
  postTrailEncounter,
  toggleLocationSharing,
  checkPoiProximityAndNotify,
} from "../api";
import type { CaseEnvelope, LodgePOI, PointOfInterestMapPin, SafetyNotice } from "../api";
import type {
  CaseEventRecord,
  PersonRole,
  SafariCase,
  SightingDraft,
  TrailCompanionItem,
} from "../types";
import type { MapCommand } from "../lib/mapCommands";
import { PERSON_ROLE_OPTIONS } from "../lib/momentCatalog";
import type { MapEntity } from "../maps/entities/entityModel";
import type { OutboxEntry } from "../offline/outbox";
import { getShowcaseClientLink } from "../api";
import { formatTimeOfDay, tripDayFromTravel } from "../utils";
import { hasActivePushSubscription, isPushSupported, optInToPush, optOutOfPush } from "../lib/push";
import { supportsWebGL } from "../lib/webgl";
import { ExpandableItineraryTimeline } from "./ExpandableItineraryTimeline";
import { JournalTimeline } from "./JournalTimeline";
import { LiveJourneyCompanionBar, describeSharingMode } from "./LiveJourneyCompanionBar";
import { QuickMemorySheet } from "./QuickMemorySheet";
import { SafariFolioCard } from "./SafariFolioCard";
import { Stepper } from "./Stepper";
import { TravelMap } from "./TravelMap";
import type { GPSPosition } from "./TravelMap";
import { DynamicIslandToast, HeroShareButton, TripHubBar } from "./TripHubBar";
import type { TripHubTabId } from "./TripHubBar";
import { TripPhotosGallery } from "./TripPhotosGallery";
import type { LocationSharingScope, TrackerSightingItem } from "../types";
import { InTripContextBundles } from "../story/ContextBundles";
import { JourneyStoryProvider, useJourneyStory } from "../story/JourneyStoryProvider";
import { JourneyReplay3D } from "../story/JourneyReplay3D";
import { SourceStatus } from "../story/SourceStatus";
import { TodaysStory, type InTripBundle } from "../story/TodaysStory";
import { useJourneySelection } from "../story/useJourneySelection";
import { describeGpsStatus, GpsRecorder, type GpsRecorderStatus } from "../tracking/gpsRecorder";
import { SAFARI_FIELD_MISSIONS } from "../maps/missions/fieldMissionsCatalog";
import { ExpeditionStudioModal } from "./ExpeditionStudioModal";

const MISSION_CASE_MAP: Record<string, { caseId: string; token: string }> = {
  "mission-01-jinja-nile-overtime": { caseId: "case_jinja_nile_rafting_extreme", token: "jinja_rafting_token_2026" },
  "mission-02-migration-crossing": { caseId: "case_tz_migration_2026", token: "7d8f303869a52bdb10c2147e1ad0902c" },
  "mission-03-bwindi-gorilla-canopy": { caseId: "a69ca2b5583943ad8591446b23c439bf", token: "6bce66a92a85eb25e767a2627e5fe131" },
  "mission-04-dawn-balloon-drift": { caseId: "case_tz_migration_2026", token: "7d8f303869a52bdb10c2147e1ad0902c" },
  "mission-05-kazinga-channel-glide": { caseId: "a69ca2b5583943ad8591446b23c439bf", token: "6bce66a92a85eb25e767a2627e5fe131" },
  "mission-06-ngorongoro-caldera": { caseId: "case_tz_migration_2026", token: "7d8f303869a52bdb10c2147e1ad0902c" },
  "mission-07-moru-kopjes-lions": { caseId: "case_tz_migration_2026", token: "7d8f303869a52bdb10c2147e1ad0902c" },
  "mission-08-ishasha-tree-lions": { caseId: "a69ca2b5583943ad8591446b23c439bf", token: "6bce66a92a85eb25e767a2627e5fe131" },
  "mission-09-jinja-itanda-cataracts": { caseId: "case_jinja_nile_rafting_extreme", token: "jinja_rafting_token_2026" },
  "mission-10-starlight-savannah": { caseId: "a69ca2b5583943ad8591446b23c439bf", token: "6bce66a92a85eb25e767a2627e5fe131" },
  "mission-11-rwenzori-margherita-ascent": { caseId: "case_rwenzori_margherita_summit", token: "rwenzori_summit_token_2026" },
};

const PolarstepsMap = lazy(() => import("./PolarstepsMap"));

type InTripViewProps = {
  safariCase: SafariCase;
  events: CaseEventRecord[];
  pendingEntries: OutboxEntry[];
  online: boolean;
  /** A flush is currently in flight (drives the Sync-now button state). */
  syncing: boolean;
  /** ISO timestamp of the last successful authoritative fetch/mutation. */
  lastSyncedAt: string | null;
  onSyncNow: () => void;
  onOpenCapture: (prefill?: Partial<SightingDraft>) => void;
  onQuickMemorySaved?: () => void;
  onDiscardFailed: (id: string) => void;
  /** Called when location sharing is toggled and the case payload is updated. */
  onCaseUpdated: (envelope: CaseEnvelope) => void;
  companyName?: string;
  /** Proposal token for a logged-out visitor; passed through to `TravelMap`
   *  for its Phase 6 offline-map-prepare / offline-guide requests. */
  proposalToken?: string | null;
  mapCommands?: MapCommand[];
};

export function InTripView({
  safariCase,
  events,
  pendingEntries,
  online,
  syncing,
  lastSyncedAt,
  onSyncNow,
  onOpenCapture,
  onQuickMemorySaved,
  onDiscardFailed,
  onCaseUpdated,
  companyName = "Big Ten Safaris",
  proposalToken,
  mapCommands = [],
}: InTripViewProps): ReactElement {
  const tripDay = tripDayFromTravel(safariCase.travel_date);
  const [hubTab, setHubTab] = useState<TripHubTabId>("map");
  const [quickSheetOpen, setQuickSheetOpen] = useState(false);
  const [quickDefaultLocation, setQuickDefaultLocation] = useState<string | null>(null);
  const [islandToast, setIslandToast] = useState<string | null>(null);
  const islandTimerRef = useRef<number | null>(null);

  function showIslandToast(msg: string): void {
    setIslandToast(msg);
    if (typeof window !== "undefined") {
      if (islandTimerRef.current) window.clearTimeout(islandTimerRef.current);
      islandTimerRef.current = window.setTimeout(() => setIslandToast(null), 2400);
    }
  }
  // Post-trip views reuse this component for a read-only itinerary/map. Never
  // start browser location watches or client proximity beacons once the trip
  // has ended, regardless of a stale sharing preference.
  const isActiveTrip = safariCase.current_step === "IN_TRIP" && !safariCase.trip_ended_at;

  // ------------------------------------------------------------------
  // Location sharing state
  // ------------------------------------------------------------------
  // Who the location is actually shared with: the case's own assigned safari
  // specialist (the same real human already named on the proposal/chat, via
  // `ProposalRecord.assigned_specialist` — see ChatDrawer.tsx) rather than a
  // hardcoded city. A trip can be in any of the catalogue's countries (e.g.
  // Uganda, Tanzania, Kenya, Rwanda), and the specialist assigned to a case
  // is not tied to any one office location, so "Kampala" was simply wrong
  // whenever the specialist wasn't in Kampala or the trip wasn't in Uganda.
  // Falls back to a location-agnostic "safari team" label when no specialist
  // is configured for this case, instead of ever naming a specific place.
  const specialistName = safariCase.latest_proposal?.assigned_specialist ?? null;
  const sharingPartnerLabel = specialistName
    ? `${specialistName}, your safari specialist`
    : "your safari team";
  const sharingEnabled = safariCase.location_sharing_enabled ?? false;
  const currentSharingScope =
    safariCase.location_sharing_scope ?? (sharingEnabled ? "guide" : "private");
  const activeModeSummary = describeSharingMode(sharingEnabled, currentSharingScope);
  const [toggling, setToggling] = useState(false);
  const [companionToast, setCompanionToast] = useState<string | null>(null);
  const [wizardNonce, setWizardNonce] = useState(0);
  const [trackerMapCommands, setTrackerMapCommands] = useState<MapCommand[]>([]);
  const [sharingBannerDismissed, setSharingBannerDismissed] = useState<boolean>(() => {
    try {
      return window.localStorage.getItem(`safari_sharing_banner_dismissed_${safariCase.id}`) === "1";
    } catch {
      return false;
    }
  });
  const [mapMode, setMapMode] = useState<"2d" | "3d">(() => {
    const p = new URLSearchParams(window.location.search);
    return (
      p.get("view") === "3d" ||
      p.get("view") === "globe" ||
      p.get("mode") === "3d" ||
      p.get("mission_id") != null
        ? "3d"
        : "2d"
    );
  });

  const showCompanionToast = useCallback((msg: string) => {
    setCompanionToast(msg);
    window.setTimeout(() => {
      setCompanionToast((prev) => (prev === msg ? null : prev));
    }, 5000);
  }, []);

  const handleUpdateSharing = useCallback(
    async (enabled: boolean, scope: LocationSharingScope) => {
      setToggling(true);
      try {
        const envelope = await toggleLocationSharing(safariCase.id, enabled, scope);
        onCaseUpdated(envelope);
        const desc = describeSharingMode(enabled, scope);
        showCompanionToast(`Sharing updated: ${desc.headline}`);
      } catch {
        showCompanionToast("Could not update sharing mode — check connection and retry.");
      } finally {
        setToggling(false);
      }
    },
    [safariCase.id, onCaseUpdated, showCompanionToast],
  );

  // ------------------------------------------------------------------
  // Push notification opt-in (Phase 4) — off by default; the traveller
  // explicitly turns this on. Independent of location sharing above: this
  // controls whether the *server* may push a notification to this device
  // (route/POI proximity alerts), not whether the specialist sees the dot
  // on the map.
  // ------------------------------------------------------------------
  const [pushSupported] = useState(() => isPushSupported());
  const [pushSubscribed, setPushSubscribed] = useState(false);
  const [pushBusy, setPushBusy] = useState(false);
  const [pushError, setPushError] = useState<string | null>(null);
  const [preferencesOpen, setPreferencesOpen] = useState(false);
  const [folioDrawerOpen, setFolioDrawerOpen] = useState(false);

  useEffect(() => {
    if (!pushSupported) return;
    let cancelled = false;
    hasActivePushSubscription().then((active) => {
      if (!cancelled) setPushSubscribed(active);
    });
    return () => {
      cancelled = true;
    };
  }, [pushSupported]);

  const handleTogglePush = useCallback(async () => {
    if (!pushSupported || pushBusy) return;
    setPushBusy(true);
    setPushError(null);
    try {
      if (pushSubscribed) {
        await optOutOfPush(safariCase.id);
        setPushSubscribed(false);
      } else {
        const result = await optInToPush(safariCase.id);
        if (result.ok) {
          setPushSubscribed(true);
        } else if (result.reason === "denied") {
          setPushError("Notification permission was denied in your browser settings.");
        } else if (result.reason !== "unsupported") {
          setPushError(result.message ?? "Couldn't enable notifications.");
        }
      }
    } finally {
      setPushBusy(false);
    }
  }, [pushSupported, pushSubscribed, pushBusy, safariCase.id]);

  // ------------------------------------------------------------------
  // Lodge POI data for the map
  // ------------------------------------------------------------------
  const [lodges, setLodges] = useState<LodgePOI[]>([]);

  useEffect(() => {
    let cancelled = false;
    getLodges(safariCase.id).then((data) => {
      if (!cancelled) setLodges(data.lodges);
    }).catch(() => {
      // lodges unavailable — map still renders without pins.
    });
    return () => { cancelled = true; };
  }, [safariCase.id]);

  // ------------------------------------------------------------------
  // Points-of-interest data for the map (landmarks + currently-active
  // dated events), mirroring the lodge-pins fetch above. Scoped to the
  // current trip day (`?current_day=N`) so the backend can return only the
  // current day's package/itinerary-stop POIs.
  // ------------------------------------------------------------------
  const [pointsOfInterest, setPointsOfInterest] = useState<PointOfInterestMapPin[]>([]);

  useEffect(() => {
    let cancelled = false;
    getPointsOfInterest(
      safariCase.id,
      isActiveTrip ? tripDay ?? undefined : undefined,
      !isActiveTrip,
    ).then((data) => {
      if (!cancelled) setPointsOfInterest(data.points_of_interest);
    }).catch(() => {
      // points of interest unavailable — map still renders without POI pins.
    });
    return () => { cancelled = true; };
  }, [safariCase.id, tripDay, isActiveTrip]);

  // ------------------------------------------------------------------
  // Safety notices for the current trip day — trip-day-scoped advisories
  // (`?current_day=N`) shown as a dedicated map layer in PolarstepsMap.
  // Fetched only once a current day is known (trip in progress); otherwise
  // the notices layer simply stays empty.
  // ------------------------------------------------------------------
  const [notices, setNotices] = useState<SafetyNotice[]>([]);
  const [trailCompanions, setTrailCompanions] = useState<TrailCompanionItem[]>([]);
  const [trailPulse, setTrailPulse] = useState<TrackerSightingItem[]>([]);
  const [encounterTarget, setEncounterTarget] = useState<{
    name: string;
    role: PersonRole;
    note: string;
    lat?: number | null;
    lng?: number | null;
    elevation_m?: number | null;
    location_label?: string | null;
    encounter_ref?: string | null;
    consentConfirmed: boolean;
  } | null>(null);
  const [savingEncounter, setSavingEncounter] = useState(false);

  useEffect(() => {
    let cancelled = false;
    getTrailCompanions(safariCase.id)
      .then((res) => {
        if (!cancelled) setTrailCompanions(res.companions || []);
      })
      .catch(() => {});
    getTrackerSightings(safariCase.id, 72)
      .then((res) => {
        if (!cancelled) setTrailPulse(res.sightings || []);
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [safariCase.id, safariCase.sightings.length]);

  useEffect(() => {
    if (!isActiveTrip || tripDay == null) {
      setNotices([]);
      return;
    }
    let cancelled = false;
    getNotices(safariCase.id, tripDay).then((data) => {
      if (!cancelled) setNotices(data.notices);
    }).catch(() => {
      // notices unavailable — the notices layer just renders nothing.
    });
    return () => { cancelled = true; };
  }, [safariCase.id, tripDay, isActiveTrip]);

  // ------------------------------------------------------------------
  // GPS tracking — bounded foreground recorder (Task 14).
  //
  // The recorder owns the honest pipeline: geolocation watch → dedicated
  // `gpsOutbox` (IndexedDB) → batched flush to the telemetry endpoints with
  // per-sample acks. Permission denied / unavailable / low accuracy /
  // foreground paused / outbox queued are observable states (chip below) —
  // never silent. A pause keeps the queued buffer; switching sharing off
  // withdraws and purges it.
  // ------------------------------------------------------------------
  const [currentPosition, setCurrentPosition] = useState<GPSPosition | null>(null);
  const [gpsStatus, setGpsStatus] = useState<GpsRecorderStatus | null>(null);
  const recorderRef = useRef<GpsRecorder | null>(null);
  // Throttle POI-proximity-notify calls (Phase 4) — only check every 2
  // minutes even though GPS ticks arrive much more often, so we don't spam
  // the endpoint (and the server's push dispatch) on every fix.
  const lastProximityCheckRef = useRef<number>(0);
  const POI_PROXIMITY_CHECK_INTERVAL_MS = 120_000;

  // Latest drive-state values for the recorder callbacks without restarting
  // the geolocation watch on every dependency change.
  const sharingEnabledRef = useRef(sharingEnabled);
  const pushSubscribedRef = useRef(pushSubscribed);
  const onlineRef = useRef(online);
  useEffect(() => {
    sharingEnabledRef.current = sharingEnabled;
    pushSubscribedRef.current = pushSubscribed;
    onlineRef.current = online;
  }, [sharingEnabled, pushSubscribed, online]);

  useEffect(() => {
    if (!isActiveTrip) return;
    const recorder = new GpsRecorder({
      caseId: safariCase.id,
      isEnabled: () => sharingEnabledRef.current,
      isDocumentVisible: () => document.visibilityState === "visible",
      onPosition: (loc) => {
        const point: GPSPosition = {
          lat: loc.lat,
          lng: loc.lng,
          accuracy_m: loc.accuracy_m,
          heading_deg: null,
        };
        setCurrentPosition(point);

        // Client-side POI-proximity detection (Phase 4) — only when the
        // traveller has opted into push notifications; throttled above.
        if (pushSubscribedRef.current && onlineRef.current) {
          const now = Date.now();
          if (now - lastProximityCheckRef.current >= POI_PROXIMITY_CHECK_INTERVAL_MS) {
            lastProximityCheckRef.current = now;
            checkPoiProximityAndNotify(safariCase.id, point.lat, point.lng).catch(() => {
              // best-effort — a missed proximity check is not user-visible.
            });
          }
        }
      },
    });
    recorderRef.current = recorder;
    const unsubscribe = recorder.subscribe(setGpsStatus);
    if (sharingEnabledRef.current) {
      void recorder.start();
    }
    return () => {
      unsubscribe();
      recorderRef.current = null;
      void recorder.stop();
    };
  }, [safariCase.id, isActiveTrip]);

  // Start/pause with the consent toggle; switching sharing off withdraws —
  // stops the watch and purges the unsent outbox on this device.
  useEffect(() => {
    const recorder = recorderRef.current;
    if (!recorder) return;
    if (sharingEnabled) {
      void recorder.start();
    } else {
      void recorder.withdraw();
    }
  }, [sharingEnabled]);
  const durationDays = safariCase.preferences?.duration_days ?? null;
  const inferredDaySpan = useMemo(() => {
    const dates = new Set(
      (safariCase.sightings ?? [])
        .map((s) => (s.captured_at ? String(s.captured_at).slice(0, 10) : ""))
        .filter(Boolean),
    );
    return dates.size > 0 ? dates.size : 1;
  }, [safariCase.sightings]);
  const dayNumber =
    tripDay != null && tripDay >= 1
      ? (durationDays != null ? Math.min(durationDays, tripDay) : tripDay)
      : (durationDays != null ? Math.min(durationDays, inferredDaySpan) : inferredDaySpan);
  const dayOf = durationDays != null ? ` Day ${dayNumber} of ${durationDays}` : ` Day ${dayNumber}`;

  // ------------------------------------------------------------------
  // Current-lodge resolution for the in-trip hero background image.
  //
  // `lodges` (from GET /api/cases/{id}/lodges) is returned in itinerary
  // order (sorted by the package's lodge `sort_order`), each with a
  // `nights` count — mirroring how TravelMap.tsx already reasons about
  // per-lodge night counts for its map-pin tooltips. We walk the list
  // accumulating nights to find which lodge's stay window contains the
  // current `dayNumber` (e.g. lodge A with nights=3 covers days 1-3,
  // lodge B with nights=2 covers days 4-5, etc). If `dayNumber` runs past
  // the sum of all known nights (unknown/late trip day), we fall back to
  // the last lodge in the itinerary. If there are no lodges at all (no
  // proposal, catalogue unavailable), there's nothing to resolve and the
  // hero keeps its decorative gradient.
  const currentLodgeStay = useMemo(() => {
    if (lodges.length === 0) return null;
    let cursor = 0;
    for (const lodge of lodges) {
      cursor += lodge.nights > 0 ? lodge.nights : 0;
      if (dayNumber <= cursor) {
        return lodge;
      }
    }
    return lodges[lodges.length - 1] ?? null;
  }, [lodges, dayNumber]);
  const currentLodgeHeroUrl = currentLodgeStay?.hero_image_url ?? null;
  const heroTitle = safariCase.booking?.package_name || "Your Safari Expedition";
  const heroParkSubtitle = currentLodgeStay
    ? `${currentLodgeStay.name}${currentLodgeStay.park ? ` · ${currentLodgeStay.park}` : ""}`
    : null;
  const mergedMapCommands = useMemo(
    () => [...mapCommands, ...trackerMapCommands],
    [mapCommands, trackerMapCommands],
  );
  const gpsStatusLabel = gpsStatus ? describeGpsStatus(gpsStatus) : null;

  const dismissSharingBanner = useCallback(() => {
    setSharingBannerDismissed(true);
    try {
      window.localStorage.setItem(`safari_sharing_banner_dismissed_${safariCase.id}`, "1");
    } catch {
      // ignore storage errors
    }
  }, [safariCase.id]);

  const pendingCount = pendingEntries.filter((e) => !e.failed).length;
  const failedCount = pendingEntries.length - pendingCount;

  const syncLabel = !online
    ? "Sync now"
    : syncing
      ? "Syncing…"
      : pendingCount > 0
        ? "Sync now"
        : "All synced";
  const syncDisabled = !online || syncing || (online && pendingCount === 0);

  const photoCount =
    (safariCase.sightings?.filter((s) => Boolean(s.photo?.has_photo && s.photo?.url)).length ?? 0) +
    pendingEntries.filter((e) => Boolean(e.photo)).length;
  const journalCount = (safariCase.sightings?.length ?? 0) + pendingEntries.length;

  return (
    <div className="phone intrippage">
      <DynamicIslandToast message={islandToast} />
      <header className="appbar">
        <div className="logo" aria-hidden="true">
          <svg width="20" height="20" viewBox="0 0 24 24" fill="none">
            <path d="M4 18c2-6 6-9 8-9s6 3 8 9" stroke="var(--green-deep)" strokeWidth="2" strokeLinecap="round" />
            <circle cx="12" cy="6.5" r="2.5" fill="var(--green-deep)" />
          </svg>
        </div>
        <div>
          <h1 className="serif">{companyName}</h1>
          <div className="sub">Your safari journal</div>
        </div>
        <span className="status">
          <span className={online ? "dot-live" : "dot-off"} /> {online ? "On safari" : "Offline"}
        </span>
      </header>

      <Stepper currentStep={safariCase.current_step} />

      <header
        className="intrip-hero"
        style={currentLodgeHeroUrl ? {
          backgroundImage: `linear-gradient(180deg, rgba(20,15,8,0.15) 40%, rgba(20,15,8,0.75) 100%), url('${currentLodgeHeroUrl}')`,
          backgroundSize: "cover",
          backgroundPosition: "center",
        } : undefined}
      >
        <HeroShareButton
          shareTitle={`${heroTitle} · Big Ten Safaris`}
          onCopied={showIslandToast}
        />
        <div className="kicker">
          <span className="trip-pill">In trip</span>
          {dayOf}
        </div>
        <div className="day" data-component-id="text-trip-day" aria-label={`Day ${dayNumber}`}>
          Day {dayNumber}
        </div>
        <div className="place serif">{heroTitle}</div>
        {heroParkSubtitle && <div className="mdate">{heroParkSubtitle}</div>}
        {safariCase.travel_date && (
          <div className="mdate">Your trip began {formatTravelDate(safariCase.travel_date)}</div>
        )}
      </header>

      <TripHubBar
        activeTab={hubTab}
        onSelect={setHubTab}
        ariaLabel="Safari journey modes"
        tabs={[
          { id: "map", label: "Map" },
          { id: "itinerary", label: "Itinerary", badge: lodges.length > 0 ? lodges.length : null },
          { id: "journal", label: "Journal", badge: journalCount > 0 ? journalCount : null, dot: pendingCount > 0 },
          { id: "photos", label: "Photos", badge: photoCount > 0 ? photoCount : null },
        ]}
      />

      <div className="companion-live-region" aria-live="polite" role="status">
        {companionToast && (
          <div className="companion-toast" data-component-id="toast-companion-status">
            <span>{companionToast}</span>
          </div>
        )}
      </div>

      {isActiveTrip && !sharingEnabled && !sharingBannerDismissed && (
        <section
          className="intrip-sharing-optin"
          aria-label="Share your live safari journey"
          data-component-id="card-intrip-sharing-optin"
        >
          <div>
            <span className="intrip-optin-kicker">Optional Live Companion</span>
            <h2 className="serif">Would you like to share your 3D journey or wildlife pins?</h2>
            <p>
              Private by default. Enable foreground check-ins with {sharingPartnerLabel} or join the
              anonymized Animal Tracker network (endangered rhinos, pangolins, and gorillas are
              protected within 11 km sectors).
            </p>
          </div>
          <div className="intrip-sharing-optin-actions">
            <button
              type="button"
              className="btn-companion-primary"
              disabled={toggling}
              onClick={() => setWizardNonce((n) => n + 1)}
              data-component-id="btn-optin-open-wizard"
            >
              Choose Sharing Level
            </button>
            <button
              type="button"
              className="btn-companion-secondary"
              disabled={toggling}
              onClick={() => void handleUpdateSharing(true, "guide")}
              data-component-id="btn-optin-guide-live"
            >
              Guide Live Only
            </button>
            <button
              type="button"
              className="btn-companion-ghost"
              onClick={dismissSharingBanner}
              data-component-id="btn-optin-stay-private"
            >
              Keep Private
            </button>
          </div>
        </section>
      )}

      <LiveJourneyCompanionBar
        safariCase={safariCase}
        gpsActive={Boolean(sharingEnabled && gpsStatus?.state === "tracking")}
        gpsSampleCount={safariCase.location_trail?.length ?? safariCase.location_telemetry_summary?.recorded_samples ?? 0}
        gpsStatusText={gpsStatusLabel}
        externalWizardNonce={wizardNonce}
        onUpdateSharing={handleUpdateSharing}
        onOpen3DMap={() => setMapMode("3d")}
        onFocusSightingForm={onOpenCapture}
        onFocusTrackerPoint={(item: TrackerSightingItem) => {
          setMapMode("3d");
          setTrackerMapCommands((prev) => [
            ...prev.slice(-19),
            {
              schema_version: 1,
              command: "show_wildlife_location",
              payload: {
                observations: [
                  {
                    label: `${item.species_label} (${item.tracker_handle})`,
                    species_slug: item.species_slugs?.[0] || "wildlife",
                    location: {
                      lat: item.lat,
                      lng: item.lng,
                      radius_m: item.sensitive_protected ? 11000 : 500,
                      precision: item.sensitive_protected ? "area" : "approximate",
                    },
                    observed_at: item.captured_at,
                    source: "community",
                  },
                ],
              },
            },
          ]);
          showCompanionToast(
            `Centered on ${item.species_label} (${item.tracker_handle})${item.sensitive_protected ? " — sector protected" : ""}`,
          );
        }}
        sharingBusy={toggling}
      />

      {!online && (
        <div className="offline-banner" role="status" aria-label="Offline — showing saved data">
          <span className="ico" aria-hidden="true">
            <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
              <path d="M12 9v4M12 17h.01" />
              <path d="M10.3 3.9 1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0Z" />
            </svg>
          </span>
          <div>
            <div className="t">Offline</div>
            <div className="s">
              Showing entries{lastSyncedAt ? ` from ${formatTimeOfDay(lastSyncedAt)}` : ""} · kept safe on your device
            </div>
          </div>
        </div>
      )}

      {/* Editorial micro-status strip */}
      <div className="safari-editorial-strip">
        <div className="sync" role="status" aria-label="Sync status">
          <span className={`dot ${online ? "on" : "off"}`} aria-hidden="true" />
          <span className="label">
            {online ? (
              pendingCount > 0 ? (
                <span className="pend">{pendingCount} {pendingCount === 1 ? "entry" : "entries"} pending</span>
              ) : lastSyncedAt ? (
                <span className="when">Synced {formatTimeOfDay(lastSyncedAt)}</span>
              ) : (
                "Connected"
              )
            ) : (
              <span className="pend">Stored locally</span>
            )}
          </span>
          <button
            className="now"
            data-component-id="btn-sync-now"
            disabled={syncDisabled}
            aria-label={syncLabel}
            onClick={onSyncNow}
          >
            {syncLabel}
          </button>
        </div>

        <div className="safari-strip-actions">
          {(safariCase.folio || safariCase.payment) && (
            <button
              type="button"
              className={`safari-prefs-toggle${(safariCase.folio?.balance_due_cents ?? 0) > 0 ? " has-due" : ""}`}
              onClick={() => setFolioDrawerOpen((prev) => !prev)}
              aria-expanded={folioDrawerOpen}
              aria-label="Trip folio and extra costs"
              data-component-id="btn-intrip-toggle-folio"
            >
              <span>
                {(safariCase.folio?.balance_due_cents ?? 0) > 0
                  ? `Folio · $${Math.ceil((safariCase.folio?.balance_due_cents ?? 0) / 100).toLocaleString()} Due`
                  : "Trip Folio"}
              </span>
              <svg
                className={`chevron-icon ${folioDrawerOpen ? "open" : ""}`}
                width="12"
                height="12"
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                strokeWidth="2.5"
                strokeLinecap="round"
                strokeLinejoin="round"
              >
                <polyline points="6 9 12 15 18 9" />
              </svg>
            </button>
          )}
          <button
            type="button"
            className="safari-prefs-toggle"
            onClick={() => setPreferencesOpen((prev) => !prev)}
            aria-expanded={preferencesOpen}
            aria-label="Safety & companion preferences"
          >
            <span>Safety &amp; Team</span>
            <svg
              className={`chevron-icon ${preferencesOpen ? "open" : ""}`}
              width="12"
              height="12"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2.5"
              strokeLinecap="round"
              strokeLinejoin="round"
            >
              <polyline points="6 9 12 15 18 9" />
            </svg>
          </button>
        </div>
      </div>

      {folioDrawerOpen && (
        <div className="safari-folio-drawer" data-component-id="drawer-intrip-folio">
          <SafariFolioCard
            safariCase={safariCase}
            proposalToken={proposalToken}
            compact
            onCaseUpdated={onCaseUpdated}
          />
        </div>
      )}

      {preferencesOpen && (
        <div className="safari-preferences-drawer">
          <div className="location-sharing-bar">
            <div className="location-sharing-label">
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                <path d="M12 2a8 8 0 0 0-8 8c0 5 8 12 8 12s8-7 8-12a8 8 0 0 0-8-8Z" />
                <circle cx="12" cy="10" r="3" />
              </svg>
              <span className="location-sharing-text">
                Mode: <strong>{activeModeSummary.badge}</strong> — {activeModeSummary.headline}
              </span>
            </div>
            <div className="intrip-sharing-quick-row">
              <button
                type="button"
                className="btn-companion-secondary"
                disabled={toggling}
                onClick={() => setWizardNonce((n) => n + 1)}
                data-component-id="btn-drawer-change-sharing-mode"
              >
                Change Mode
              </button>
              {sharingEnabled && (
                <button
                  type="button"
                  className="btn-companion-ghost"
                  disabled={toggling}
                  onClick={() => void handleUpdateSharing(false, "private")}
                  data-component-id="btn-drawer-pause-sharing"
                >
                  Pause / Private
                </button>
              )}
            </div>
          </div>

          {/* Honest recorder status */}
          {gpsStatusLabel != null && (
            <div className="location-sharing-bar gps-recorder-status" role="status">
              <span className="location-sharing-text">{gpsStatusLabel}</span>
            </div>
          )}

          {/* Push notification opt-in */}
          {pushSupported && (
            <div className="location-sharing-bar" data-component-id="push-notify-bar">
              <div className="location-sharing-label">
                <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                  <path d="M18 8a6 6 0 0 0-12 0c0 7-3 9-3 9h18s-3-2-3-9" />
                  <path d="M13.73 21a2 2 0 0 1-3.46 0" />
                </svg>
                <span className="location-sharing-text">
                  {pushSubscribed
                    ? "Landmark & route proximity alerts"
                    : "Get notified about nearby landmarks"}
                </span>
              </div>
              <button
                type="button"
                className={`location-sharing-toggle ${pushSubscribed ? "active" : ""}`}
                disabled={pushBusy}
                onClick={() => void handleTogglePush()}
                aria-label={pushSubscribed ? "Turn off notifications" : "Turn on notifications"}
                data-component-id="btn-toggle-push-notify"
              >
                <span className="toggle-track">
                  <span className="toggle-thumb" />
                </span>
              </button>
            </div>
          )}
          {pushError && <div className="rating-error">{pushError}</div>}
        </div>
      )}

      <InTripStorySurface
        safariCase={safariCase}
        events={events}
        pendingEntries={pendingEntries}
        onDiscardFailed={onDiscardFailed}
        onCaseUpdated={onCaseUpdated}
        lodges={lodges}
        pointsOfInterest={pointsOfInterest}
        notices={notices}
        trailCompanions={trailCompanions}
        trailPulse={trailPulse}
        currentPosition={currentPosition}
        online={online}
        proposalToken={proposalToken}
        mapCommands={mergedMapCommands}
        currentDay={isActiveTrip ? tripDay ?? undefined : undefined}
        failedCount={failedCount}
        hubTab={hubTab}
        onHubTabChange={setHubTab}
        onNotify={showIslandToast}
        onOpenQuickMemory={(locLabel) => {
          setQuickDefaultLocation(locLabel ?? null);
          setQuickSheetOpen(true);
        }}
        mapMode={mapMode}
        onMapModeChange={setMapMode}
        onOpenCapture={onOpenCapture}
        onOpenEncounterForCompanion={(comp) => {
          setEncounterTarget({
            name: comp.display_label.split(" (")[0] || comp.handle,
            role: "fellow_traveler",
            note: `Crossed paths on the trail (${comp.activity_label}).`,
            lat: comp.lat,
            lng: comp.lng,
            elevation_m: comp.elevation_m ?? null,
            location_label: comp.activity_label,
            encounter_ref: comp.encounter_ref,
            consentConfirmed: false,
          });
        }}
        onOpenEncounterForEntity={(entity) => {
          const fallbackName = (entity.context.label || "Trail Companion").split(" (")[0];
          setEncounterTarget({
            name: fallbackName,
            role: entity.type === "safari_vehicle" ? "guide" : "fellow_traveler",
            note: entity.context.activity
              ? `Met on trail during ${entity.context.activity}.`
              : "Crossed paths along the route.",
            lat: entity.position.latitude,
            lng: entity.position.longitude,
            elevation_m: entity.context.elevationM ?? null,
            location_label: entity.context.activity ?? null,
            encounter_ref: entity.context.encounterRef ?? null,
            consentConfirmed: false,
          });
        }}
      />

      {encounterTarget && (
        <div
          className="sighting-form-overlay"
          role="dialog"
          aria-modal="true"
          aria-label="Log We Met Here Encounter"
          style={{
            position: "fixed",
            inset: 0,
            zIndex: 90,
            background: "rgba(18, 15, 12, 0.56)",
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            padding: "16px",
          }}
        >
          <div
            style={{
              background: "#fff",
              borderRadius: "20px",
              padding: "20px",
              width: "min(440px, 100%)",
              boxShadow: "0 20px 50px rgba(0, 0, 0, 0.25)",
              display: "grid",
              gap: "12px",
            }}
          >
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
              <div>
                <div style={{ fontSize: "11px", fontWeight: 700, textTransform: "uppercase", letterSpacing: "0.08em", color: "#4f46e5" }}>
                  We Met Here
                </div>
                <h3 className="serif" style={{ margin: "2px 0 0", fontSize: "19px" }}>
                  Remember Someone You Met
                </h3>
              </div>
              <button
                type="button"
                onClick={() => setEncounterTarget(null)}
                style={{ border: "1px solid #e5e5e5", background: "#fff", borderRadius: "999px", width: "34px", height: "34px", cursor: "pointer" }}
                aria-label="Close encounter form"
              >
                x
              </button>
            </div>

            <input
              type="text"
              className="person-name-input"
              value={encounterTarget.name}
              onChange={(e) => setEncounterTarget({ ...encounterTarget, name: e.target.value })}
              placeholder="Name or trail nickname"
              data-component-id="modal-encounter-name"
            />

            <div className="species-chip-row" style={{ margin: 0 }}>
              {PERSON_ROLE_OPTIONS.map((opt) => (
                <button
                  key={opt.value}
                  type="button"
                  className={`species-chip ${encounterTarget.role === opt.value ? "selected" : ""}`}
                  onClick={() => setEncounterTarget({ ...encounterTarget, role: opt.value })}
                >
                  {opt.label}
                </button>
              ))}
            </div>

            <textarea
              className="note-area"
              style={{ minHeight: "86px" }}
              value={encounterTarget.note}
              onChange={(e) => setEncounterTarget({ ...encounterTarget, note: e.target.value })}
              placeholder="Note from your conversation on the trail..."
            />

            <label className="person-consent-check">
              <input
                type="checkbox"
                checked={encounterTarget.consentConfirmed}
                data-component-id="modal-encounter-consent"
                onChange={(e) =>
                  setEncounterTarget({ ...encounterTarget, consentConfirmed: e.target.checked })
                }
              />
              <span>They agreed to be remembered in my private trip journal</span>
            </label>

            <div style={{ display: "flex", gap: "8px", justifyContent: "flex-end" }}>
              <button
                type="button"
                className="btn-companion-ghost"
                onClick={() => setEncounterTarget(null)}
              >
                Cancel
              </button>
              <button
                type="button"
                className="btn-companion-primary"
                disabled={savingEncounter || !encounterTarget.name.trim() || !encounterTarget.consentConfirmed}
                data-component-id="modal-encounter-save"
                onClick={async () => {
                  setSavingEncounter(true);
                  try {
                    const env = await postTrailEncounter(safariCase.id, {
                      person_name: encounterTarget.name.trim(),
                      person_role: encounterTarget.role,
                      note: encounterTarget.note.trim() || null,
                      lat: encounterTarget.lat ?? currentPosition?.lat ?? null,
                      lng: encounterTarget.lng ?? currentPosition?.lng ?? null,
                      elevation_m: encounterTarget.elevation_m ?? null,
                      location_label: encounterTarget.location_label ?? null,
                      encounter_ref: encounterTarget.encounter_ref ?? null,
                      consent_confirmed: encounterTarget.consentConfirmed,
                      visibility_scope: "private",
                    });
                    onCaseUpdated(env);
                    showCompanionToast(`Remembered ${encounterTarget.name.trim()} in your trail journal.`);
                    setEncounterTarget(null);
                  } catch {
                    showCompanionToast("Could not save trail encounter right now.");
                  } finally {
                    setSavingEncounter(false);
                  }
                }}
              >
                {savingEncounter ? "Saving..." : "Save to My Journal"}
              </button>
            </div>
          </div>
        </div>
      )}

      <QuickMemorySheet
        open={quickSheetOpen}
        safariCase={safariCase}
        lodges={lodges}
        online={online}
        defaultLocationLabel={quickDefaultLocation ?? heroParkSubtitle ?? null}
        onSaved={(msg) => {
          showIslandToast(msg);
          if (onQuickMemorySaved) {
            onQuickMemorySaved();
          } else {
            onSyncNow();
          }
        }}
        onClose={() => setQuickSheetOpen(false)}
        onOpenFullLogger={(prefill) => onOpenCapture(prefill)}
      />

      <div className="addbar">
        <button
          className="btn-add"
          data-component-id="btn-add-sighting"
          aria-label="Add a new memory or sighting"
          onClick={() => {
            setQuickDefaultLocation(heroParkSubtitle ?? null);
            setQuickSheetOpen(true);
          }}
        >
          <span className="plus" aria-hidden="true">+</span> Add Memory
        </button>
      </div>
    </div>
  );
}

type InTripStorySurfaceProps = Pick<InTripViewProps, "safariCase" | "events" | "pendingEntries" | "online" | "onDiscardFailed" | "proposalToken" | "mapCommands" | "onCaseUpdated" | "onOpenCapture"> & {
  lodges: LodgePOI[];
  pointsOfInterest: PointOfInterestMapPin[];
  notices: SafetyNotice[];
  trailCompanions: TrailCompanionItem[];
  trailPulse: TrackerSightingItem[];
  currentPosition: GPSPosition | null;
  currentDay?: number;
  failedCount: number;
  hubTab: TripHubTabId;
  onHubTabChange: (tab: TripHubTabId) => void;
  onNotify: (msg: string) => void;
  onOpenQuickMemory: (locLabel?: string | null) => void;
  mapMode: "2d" | "3d";
  onMapModeChange: (mode: "2d" | "3d") => void;
  onOpenEncounterForCompanion: (comp: TrailCompanionItem) => void;
  onOpenEncounterForEntity: (entity: MapEntity) => void;
};

/** Keeps map pins, journal rows and the detail card on one case-scoped selection. */
function InTripStorySurface({ safariCase, events, pendingEntries, onDiscardFailed, onCaseUpdated, lodges, pointsOfInterest, notices, trailCompanions, trailPulse, currentPosition, online, proposalToken, mapCommands, currentDay, failedCount, hubTab, onHubTabChange, onNotify, onOpenQuickMemory, mapMode, onMapModeChange, onOpenCapture, onOpenEncounterForCompanion, onOpenEncounterForEntity }: InTripStorySurfaceProps): ReactElement {
  const refreshKey = safariCase.sightings.map((sighting) => sighting.id).join("|");
  return (
    <JourneyStoryProvider caseId={safariCase.id} proposalToken={proposalToken} refreshKey={refreshKey}>
      <InTripStoryContent
        safariCase={safariCase}
        events={events}
        pendingEntries={pendingEntries}
        onDiscardFailed={onDiscardFailed}
        onCaseUpdated={onCaseUpdated}
        lodges={lodges}
        pointsOfInterest={pointsOfInterest}
        notices={notices}
        trailCompanions={trailCompanions}
        trailPulse={trailPulse}
        currentPosition={currentPosition}
        online={online}
        proposalToken={proposalToken}
        mapCommands={mapCommands}
        currentDay={currentDay}
        failedCount={failedCount}
        hubTab={hubTab}
        onHubTabChange={onHubTabChange}
        onNotify={onNotify}
        onOpenQuickMemory={onOpenQuickMemory}
        mapMode={mapMode}
        onMapModeChange={onMapModeChange}
        onOpenCapture={onOpenCapture}
        onOpenEncounterForCompanion={onOpenEncounterForCompanion}
        onOpenEncounterForEntity={onOpenEncounterForEntity}
      />
    </JourneyStoryProvider>
  );
}

function InTripStoryContent(props: InTripStorySurfaceProps): ReactElement {
  const story = useJourneyStory();
  const selection = useJourneySelection(props.safariCase.id, story.stops);
  const [bundle, setBundle] = useState<InTripBundle>("my_day");
  const { mapMode, onMapModeChange } = props;
  const setMapMode = onMapModeChange;
  const [mapChromeStyle, setMapChromeStyle] = useState<"classic" | "hallstatt">(() => {
    try {
      return window.localStorage.getItem("safari_map_chrome_style") === "hallstatt"
        ? "hallstatt"
        : "classic";
    } catch {
      return "classic";
    }
  });
  const toggleMapChrome = useCallback(() => {
    setMapChromeStyle((prev) => {
      const next = prev === "classic" ? "hallstatt" : "classic";
      try {
        window.localStorage.setItem("safari_map_chrome_style", next);
        window.dispatchEvent(new CustomEvent("safari-map-chrome-change", { detail: next }));
      } catch {
        // ignore storage errors
      }
      return next;
    });
  }, []);

  useEffect(() => {
    const syncChrome = (event: Event) => {
      const detail = (event as CustomEvent<"classic" | "hallstatt">).detail;
      if (detail === "classic" || detail === "hallstatt") {
        setMapChromeStyle(detail);
        return;
      }
      try {
        const stored = window.localStorage.getItem("safari_map_chrome_style");
        if (stored === "classic" || stored === "hallstatt") setMapChromeStyle(stored);
      } catch {
        // ignore
      }
    };
    window.addEventListener("safari-map-chrome-change", syncChrome);
    window.addEventListener("storage", syncChrome);
    return () => {
      window.removeEventListener("safari-map-chrome-change", syncChrome);
      window.removeEventListener("storage", syncChrome);
    };
  }, []);
  const initialMissionId = useMemo(() => {
    return new URLSearchParams(window.location.search).get("mission_id");
  }, []);
  const currentSelectValue = initialMissionId ? `exp:${initialMissionId}` : props.safariCase.id;
  const [isStudioOpen, setIsStudioOpen] = useState(false);
  const [selectedDraftId, setSelectedDraftId] = useState<string | null>(null);
  const selectedSightingId = selection.selectedStop?.kind === "sighting"
    ? selection.selectedStop.id.replace(/^sighting:/, "")
    : selectedDraftId;
  const plannedStay = useMemo(() => {
    let remaining = props.currentDay ?? 1;
    for (const lodge of props.lodges) {
      remaining -= Math.max(0, lodge.nights);
      if (remaining <= 0) return lodge.name;
    }
    return props.lodges[props.lodges.length - 1]?.name ?? null;
  }, [props.currentDay, props.lodges]);
  const selectSighting = useCallback((id: string | null) => {
    setSelectedDraftId(id);
    selection.selectStop(id ? `sighting:${id}` : null);
  }, [selection]);

  return (
    <>
      {props.hubTab === "photos" ? (
        <div className="trip-view-panel">
          <TripPhotosGallery
            safariCase={props.safariCase}
            pendingEntries={props.pendingEntries}
            lodges={props.lodges}
            story={story.story}
            onAddMemory={() => props.onOpenQuickMemory(plannedStay)}
            onNotify={props.onNotify}
          />
        </div>
      ) : (
        <div className="trip-dual-workspace">
          <div className="trip-view-panel" style={{ minWidth: 0 }}>
            {props.hubTab === "itinerary" && (
              <div style={{ marginBottom: "18px" }}>
                <ExpandableItineraryTimeline
                  safariCase={props.safariCase}
                  story={story.story}
                  lodges={props.lodges}
                  currentDay={props.currentDay}
                  onAddMemoryForDay={(loc) => props.onOpenQuickMemory(loc)}
                  onSelectStopId={(stopId) => {
                    selection.selectStop(stopId);
                    props.onHubTabChange("map");
                  }}
                />
              </div>
            )}

            {props.hubTab === "map" && (
              <>
                <div className="safari-map-mode-nav">
                  <div className="safari-segmented-control" role="tablist" aria-label="Map Perspective">
                    <button
                      type="button"
                      role="tab"
                      aria-selected={mapMode === "2d"}
                      className={`safari-segment-btn btn-mode-toggle ${mapMode === "2d" ? "active" : ""}`}
                      onClick={() => setMapMode("2d")}
                    >
                      <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
                        <polygon points="1 6 1 22 8 18 16 22 23 18 23 2 16 6 8 2 1 6" />
                        <line x1="8" y1="2" x2="8" y2="18" />
                        <line x1="16" y1="6" x2="16" y2="22" />
                      </svg>
                      Trail Map
                    </button>
                    <button
                      type="button"
                      role="tab"
                      aria-selected={mapMode === "3d"}
                      className={`safari-segment-btn btn-mode-toggle ${mapMode === "3d" ? "active" : ""}`}
                      onClick={() => setMapMode("3d")}
                    >
                      <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
                        <circle cx="12" cy="12" r="10" />
                        <path d="M12 2a14.5 14.5 0 0 0 0 20 14.5 14.5 0 0 0 0-20" />
                        <path d="M2 12h20" />
                      </svg>
                      3D Globe &amp; Replay
                    </button>
                  </div>

                  <div className="safari-journey-selector-pill" style={{ marginLeft: "auto", display: "flex", alignItems: "center", gap: "8px", flexWrap: "wrap" }}>
                    {currentSelectValue.startsWith("exp:") ? (
                      <span
                        style={{
                          fontSize: "11px",
                          fontWeight: 700,
                          letterSpacing: "0.04em",
                          textTransform: "uppercase",
                          padding: "3px 8px",
                          borderRadius: "999px",
                          background: "rgba(180, 83, 9, 0.12)",
                          color: "#b45309",
                          border: "1px solid rgba(180, 83, 9, 0.25)",
                          display: "inline-flex",
                          alignItems: "center",
                          gap: "4px",
                        }}
                        title="Verified Guest Memoir & Curated Field Mission"
                      >
                        Curated Expedition
                      </span>
                    ) : (
                      <span
                        style={{
                          fontSize: "11px",
                          fontWeight: 700,
                          letterSpacing: "0.04em",
                          textTransform: "uppercase",
                          padding: "3px 8px",
                          borderRadius: "999px",
                          background: "rgba(40, 94, 62, 0.12)",
                          color: "#285e3e",
                          border: "1px solid rgba(40, 94, 62, 0.25)",
                          display: "inline-flex",
                          alignItems: "center",
                          gap: "4px",
                        }}
                        title="Official Flagship Circuit Curated by Master Naturalists"
                      >
                        Master Safari Journey
                      </span>
                    )}
                    <select
                      id="signature-journey-select"
                      value={currentSelectValue}
                      aria-label="Switch signature safari journey or 3D expedition"
                      style={{
                        padding: "6px 12px",
                        borderRadius: "999px",
                        border: "1px solid var(--line, rgba(0,0,0,0.15))",
                        background: "#fff",
                        color: "var(--ink, #1c1917)",
                        fontSize: "12px",
                        fontWeight: "600",
                        cursor: "pointer",
                        boxShadow: "0 2px 6px rgba(0,0,0,0.04)",
                      }}
                      onChange={(e) => {
                        const val = e.target.value;
                        if (val.startsWith("exp:")) {
                          const missionId = val.replace("exp:", "");
                          const target = MISSION_CASE_MAP[missionId];
                          if (target) {
                            void getShowcaseClientLink(target.caseId)
                              .then((res) => {
                                window.location.search = `?case_id=${encodeURIComponent(res.case_id)}&t=${encodeURIComponent(res.token)}&mission_id=${encodeURIComponent(missionId)}&mode=3d`;
                              })
                              .catch(() => {
                                window.location.search = `?case_id=${encodeURIComponent(target.caseId)}&t=${encodeURIComponent(target.token)}&mission_id=${encodeURIComponent(missionId)}&mode=3d`;
                              });
                          }
                        } else {
                          void getShowcaseClientLink(val)
                            .then((res) => {
                              window.location.search = `?case_id=${encodeURIComponent(res.case_id)}&t=${encodeURIComponent(res.token)}&mode=${encodeURIComponent(mapMode)}`;
                            })
                            .catch(() => {
                              const t = val === props.safariCase.id ? (props.proposalToken ?? "") : "";
                              window.location.search = t
                                ? `?case_id=${encodeURIComponent(val)}&t=${encodeURIComponent(t)}`
                                : `?case_id=${encodeURIComponent(val)}`;
                            });
                        }
                      }}
                    >
                      <optgroup label="YOUR ACTIVE SAFARI">
                        <option value={props.safariCase.id}>
                          {props.safariCase.booking?.package_name || "My Active Safari Expedition"} (Current Trip)
                        </option>
                      </optgroup>
                      <optgroup label="MASTER SAFARI JOURNEYS (Flagship Circuits)">
                        <option value="a69ca2b5583943ad8591446b23c439bf">Uganda Gorilla &amp; Savannah Circuit (7 Days)</option>
                        <option value="case_tz_migration_2026">Tanzania Great Migration &amp; Caldera (9 Days)</option>
                        <option value="case_jinja_nile_rafting_extreme">Nile River Explorers: Grade 5 Rafting &amp; Falls (Jinja)</option>
                        <option value="case_rwenzori_margherita_summit">Rwenzori Mountains: Alistair &amp; Elena Summit (8 Days)</option>
                        <option value="case_rwenzori_clara_botanical">Rwenzori Mountains: Clara&apos;s Botanical Trek (8 Days)</option>
                        <option value="case_studio_ea6f090d">Mount Elgon Caldera &amp; Sipi Falls Trek (5 Days)</option>
                      </optgroup>
                      <optgroup label="CURATED EXPEDITIONS &amp; GUEST MEMOIRS">
                        {SAFARI_FIELD_MISSIONS.map((m) => (
                          <option key={m.id} value={`exp:${m.id}`}>
                            {String(m.number).padStart(2, "0")} · {m.title}
                          </option>
                        ))}
                      </optgroup>
                    </select>

                    <button
                      type="button"
                      className={`btn-map-chrome-toggle${mapChromeStyle === "hallstatt" ? " hallstatt" : ""}`}
                      onClick={toggleMapChrome}
                      data-component-id="btn-toggle-map-chrome"
                      title="Switch between Classic and Hallstatt minimalist map chrome (1-click reversible)"
                    >
                      {mapChromeStyle === "hallstatt" ? "Map Style: Hallstatt" : "Map Style: Classic"}
                    </button>

                    <button
                      type="button"
                      className="btn-expedition-studio-trigger"
                      onClick={() => setIsStudioOpen(true)}
                      style={{
                        display: "inline-flex",
                        alignItems: "center",
                        gap: "6px",
                        padding: "6px 14px",
                        borderRadius: "999px",
                        border: "1px solid #d4a373",
                        background: "linear-gradient(135deg, #1c2219 0%, #293224 100%)",
                        color: "#d4a373",
                        fontSize: "12px",
                        fontWeight: "700",
                        cursor: "pointer",
                        boxShadow: "0 2px 8px rgba(0,0,0,0.12)",
                        transition: "all 0.2s ease",
                      }}
                      title="Open Expedition Studio to build, engineer, and preview a new expedition"
                    >
                      Expedition Studio
                    </button>
                  </div>
                </div>

                <div className={`map-chrome-stage map-chrome-${mapChromeStyle}`}>
                {mapMode === "3d" ? (
                  <JourneyReplay3D
                    caseId={props.safariCase.id}
                    proposalToken={props.proposalToken}
                    clientName={props.safariCase.client?.name}
                    selectedStop={selection.selectedStop}
                    segments={story.story?.segments ?? []}
                    storyItems={story.story?.items ?? []}
                    terrainProfile={story.story?.terrain_profile ?? null}
                    trailCompanions={props.trailCompanions}
                    autoLoad={true}
                    onSelectStop={selection.selectStop}
                    onLogEncounter={props.onOpenEncounterForEntity}
                    onClose={() => setMapMode("2d")}
                  />
                ) : supportsWebGL() && props.online ? (
                  <Suspense fallback={<div className="map-loading">Loading map…</div>}>
                    <PolarstepsMap
                      safariCase={props.safariCase}
                      lodges={props.lodges}
                      pointsOfInterest={props.pointsOfInterest}
                      sightings={props.safariCase.sightings ?? []}
                      trailCompanions={props.trailCompanions}
                      trailPulse={props.trailPulse}
                      onLogEncounter={props.onOpenEncounterForCompanion}
                      onForkPulseSighting={(item) =>
                        props.onOpenCapture({
                          moment_kind: item.moment_kind ?? "fauna",
                          species_slugs: item.species_slugs,
                          elevation_m: item.elevation_m ?? null,
                          note: item.note
                            ? `Seen near ${item.park_label ?? "the same circuit"}: ${item.note}`
                            : "",
                        })
                      }
                      currentPosition={props.currentPosition}
                      online={props.online}
                      proposalToken={props.proposalToken}
                      mapCommands={props.mapCommands}
                      currentDay={props.currentDay}
                      notices={props.notices}
                      selectedSightingId={selectedSightingId}
                      onSelectSighting={selectSighting}
                      onCaseUpdated={props.onCaseUpdated}
                    />
                  </Suspense>
                ) : (
                  <TravelMap
                    safariCase={props.safariCase}
                    lodges={props.lodges}
                    pointsOfInterest={props.pointsOfInterest}
                    currentPosition={props.currentPosition}
                    online={props.online}
                    proposalToken={props.proposalToken}
                    mapCommands={props.mapCommands}
                    currentDay={props.currentDay}
                  />
                )}
                </div>
              </>
            )}

            {(props.hubTab === "map" || props.hubTab === "journal") && (
              <>
                <section className="intrip-story-surface">
                  <InTripContextBundles selected={bundle} onSelect={setBundle} />
                  <TodaysStory
                    bundle={bundle}
                    sightings={props.safariCase.sightings}
                    pendingEntries={props.pendingEntries}
                    plannedStay={plannedStay}
                    sources={story.story?.sources ?? []}
                    selectedSightingId={selectedSightingId}
                    onSelectSighting={selectSighting}
                  />
                  <details className="intrip-story-details">
                    <summary>Sources & map details</summary>
                    <SourceStatus sources={story.story?.sources ?? []} />
                    {story.offlineSavedAt && <p>Showing a saved journey story from {new Date(story.offlineSavedAt).toLocaleString()}.</p>}
                    {story.error && <p>Journey context is unavailable right now; your journal and map remain available.</p>}
                  </details>
                </section>

                <section>
                  <h2 className="sec serif">Journal <small>{props.pendingEntries.some((entry) => !entry.failed) ? `${props.pendingEntries.filter((entry) => !entry.failed).length} pending sync` : "newest first"}</small></h2>
                  <JournalTimeline
                    sightings={props.safariCase.sightings}
                    pendingEntries={props.pendingEntries}
                    events={props.events}
                    travelDate={props.safariCase.travel_date}
                    onDiscardFailed={props.onDiscardFailed}
                    selectedSightingId={selectedSightingId}
                    onSelectSighting={selectSighting}
                  />
                  {props.failedCount > 0 && <div className="honest card" data-component-id="failed-entries-note">{props.failedCount} {props.failedCount === 1 ? "entry" : "entries"} couldn’t sync — review and discard {props.failedCount === 1 ? "it" : "them"} in the timeline above.</div>}
                  <div className="foot">Location is captured only when you add an entry while the app is open.</div>
                </section>
              </>
            )}
          </div>

          <aside className="trip-dual-aside desktop-paired" aria-label="Trip photos companion gallery">
            <TripPhotosGallery
              safariCase={props.safariCase}
              pendingEntries={props.pendingEntries}
              lodges={props.lodges}
              story={story.story}
              onAddMemory={() => props.onOpenQuickMemory(plannedStay)}
              onNotify={props.onNotify}
            />
          </aside>
        </div>
      )}

      <ExpeditionStudioModal
        isOpen={isStudioOpen}
        onClose={() => setIsStudioOpen(false)}
      />
    </>
  );
}

function formatTravelDate(travelDateIso: string): string {
  try {
    const [year, month, day] = travelDateIso.split("-").map(Number);
    return new Date(Date.UTC(year, month - 1, day)).toLocaleDateString(undefined, {
      weekday: "short",
      day: "numeric",
      month: "short",
      year: "numeric",
      timeZone: "UTC",
    });
  } catch {
    return travelDateIso;
  }
}
