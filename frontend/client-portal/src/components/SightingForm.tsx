/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Sighting capture form (plan §8 Task 11) — a full-screen view opened from the
 * IN_TRIP “Add sighting” button. Captures a photo (optional), a note, and an
 * optional GPS fix + compass heading sampled at form-open. Uses Capacitor's
 * native Geolocation plugin in the native app (background-safe on Android),
 * falling back to the browser API when running as a PWA.
 *
 * Data-safety contract: submit calls `outbox.enqueue(draft)` then delegates the
 * flush to the parent (`onSaved`). The entry is safe on-device the moment
 * `enqueue` resolves; the network flush is fire-and-forget so capture NEVER
 * blocks on a connection — “Saves instantly — syncs when you’re online.”
 *
 * Location is optional and consent-gated: the first time the form opens we show
 * a one-time privacy notice (localStorage-gated). “Allow location” samples a
 * single GPS fix; “Continue without” (or a browser permission denial) still
 * saves a photo+note entry with no coordinates. Compass (`DeviceOrientationEvent`;
 * iOS needs `requestPermission()` behind a tap) is equally optional.
 */

import { useEffect, useMemo, useRef, useState } from "react";
import type { ReactElement } from "react";

import { getCurrentPosition } from "../offline/geolocation";
import { enqueue } from "../offline/outbox";
import {
  analyzeSafariPhotoOnDevice,
  fetchAiCapabilities,
  getCachedAiCapabilities,
  type LocalVisionAnalysisResult,
} from "../offline/localVision";
import {
  detectSafariBiome,
  getBiomeChips,
  isProtectedSpecies,
  MOMENT_KIND_META,
  MOMENT_KIND_ORDER,
  PERSON_ROLE_OPTIONS,
  type MomentKind,
  type PersonRole,
  type VisibilityScope,
} from "../lib/momentCatalog";
import type { SafariCase, SightingDraft } from "../types";

type SightingFormProps = {
  safariCase: SafariCase;
  online: boolean;
  /** Called after the draft is safely enqueued — the parent closes the form
   *  and kicks off the (non-blocking) flush + journal refresh. */
  onSaved: () => void;
  onCancel: () => void;
  defaultLocationConsent?: boolean;
  defaultShareWithTrackers?: boolean;
  companyName?: string;
  prefill?: Partial<SightingDraft> | null;
};

const NOTE_MAX = 2000;
const CONSENT_KEY = "bigtensafaris_loc_consent_ack";
const MAX_SYNC_IMAGE_BYTES = 8 * 1024 * 1024;
const MAX_SYNC_VIDEO_BYTES = 50 * 1024 * 1024; // 50MB mobile capture budget
const MAX_SYNC_EDGE = 2560;

export interface TripDayOption {
  dayNumber: number;
  label: string;
  subLabel: string;
  dateStr: string; // YYYY-MM-DD
}

export function getAvailableTripDays(travelDateStr: string | null | undefined): TripDayOption[] {
  if (!travelDateStr) {
    return [
      { dayNumber: 1, label: "Day 1", subLabel: "On safari", dateStr: new Date().toISOString().slice(0, 10) }
    ];
  }
  try {
    const start = new Date(travelDateStr);
    const today = new Date();
    const utcStart = Date.UTC(start.getUTCFullYear(), start.getUTCMonth(), start.getUTCDate());
    const utcToday = Date.UTC(today.getUTCFullYear(), today.getUTCMonth(), today.getUTCDate());
    const diffDays = Math.max(0, Math.floor((utcToday - utcStart) / 86_400_000));
    const maxDay = Math.max(diffDays + 1, 1);
    const options: TripDayOption[] = [];
    for (let d = 1; d <= maxDay; d++) {
      const dayDate = new Date(utcStart + (d - 1) * 86_400_000);
      const isToday = d === diffDays + 1;
      const isYesterday = d === diffDays;
      const dateFormatted = dayDate.toLocaleDateString(undefined, {
        weekday: "short",
        month: "short",
        day: "numeric",
      });
      const y = dayDate.getUTCFullYear();
      const m = String(dayDate.getUTCMonth() + 1).padStart(2, "0");
      const day = String(dayDate.getUTCDate()).padStart(2, "0");
      options.push({
        dayNumber: d,
        label: isToday ? `Today (Day ${d})` : isYesterday ? `Yesterday (Day ${d})` : `Day ${d}`,
        subLabel: dateFormatted,
        dateStr: `${y}-${m}-${day}`,
      });
    }
    return options;
  } catch {
    return [
      { dayNumber: 1, label: "Day 1", subLabel: "On safari", dateStr: new Date().toISOString().slice(0, 10) }
    ];
  }
}

export type PreparedMedia = {
  blob: Blob;
  mediaType: "image" | "video";
};

/** Prepare uploaded photo or local video for IndexedDB and sync.
 * Videos bypass canvas downscaling and are validated against the 50MB budget. */
export async function prepareMediaForSync(file: File): Promise<PreparedMedia> {
  const isVideo = file.type.startsWith("video/") || /\.(mp4|mov|webm)$/i.test(file.name);
  if (isVideo) {
    if (file.size > MAX_SYNC_VIDEO_BYTES) {
      throw new Error(`Video exceeds maximum size limit (50 MB). File size: ${(file.size / (1024 * 1024)).toFixed(1)} MB.`);
    }
    return { blob: file, mediaType: "video" };
  }
  if (file.size <= MAX_SYNC_IMAGE_BYTES) {
    return { blob: file, mediaType: "image" };
  }
  const bitmap = await createImageBitmap(file);
  const scale = Math.min(1, MAX_SYNC_EDGE / Math.max(bitmap.width, bitmap.height));
  const canvas = document.createElement("canvas");
  canvas.width = Math.max(1, Math.round(bitmap.width * scale));
  canvas.height = Math.max(1, Math.round(bitmap.height * scale));
  canvas.getContext("2d")?.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
  bitmap.close();
  const blob = await new Promise<Blob | null>((resolve) => canvas.toBlob(resolve, "image/jpeg", 0.88));
  if (!blob) throw new Error("Could not prepare this photo for sync");
  return { blob, mediaType: "image" };
}
type ConsentState = "unknown" | "allowed" | "declined";

function readConsent(): ConsentState {
  try {
    const v = localStorage.getItem(CONSENT_KEY);
    if (v === "allowed" || v === "declined") return v;
  } catch {
    // localStorage unavailable — treat as unknown so the notice shows once.
  }
  return "unknown";
}

function writeConsent(value: "allowed" | "declined"): void {
  try {
    localStorage.setItem(CONSENT_KEY, value);
  } catch {
    // best effort only
  }
}

const COMPASS_DIRS = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"];
function headingLabel(deg: number): string {
  return COMPASS_DIRS[Math.round(deg / 45) % 8];
}

// DeviceOrientationEvent quirks not in the standard TS DOM lib.
type DeviceOrientationEventWithPermission = typeof DeviceOrientationEvent & {
  requestPermission?: () => Promise<"granted" | "denied">;
};
type OrientationData = {
  webkitCompassHeading?: number;
  alpha?: number | null;
};

type GpsFix = { lat: number; lng: number; accuracy_m: number | null };
type GpsStatus = "idle" | "sampling" | "denied" | "unavailable" | "error";

export function SightingForm({
  safariCase,
  online,
  onSaved,
  onCancel,
  defaultLocationConsent,
  defaultShareWithTrackers,
  companyName = "your safari team",
  prefill = null,
}: SightingFormProps): ReactElement {
  const dayOptions = useMemo(() => getAvailableTripDays(safariCase.travel_date), [safariCase.travel_date]);
  const defaultDay = dayOptions.length > 0 ? dayOptions[dayOptions.length - 1].dayNumber : 1;
  const [selectedDay, setSelectedDay] = useState<number | "custom">(defaultDay);
  const [customDateTime, setCustomDateTime] = useState<string>("");

  const activeDayOption = typeof selectedDay === "number" ? dayOptions.find((d) => d.dayNumber === selectedDay) : null;
  const activeDayNumber = activeDayOption?.dayNumber ?? (typeof selectedDay === "number" ? selectedDay : 1);
  const isPastDay = typeof selectedDay === "number" && selectedDay !== defaultDay;
  const dayHeaderLabel = activeDayOption ? activeDayOption.label : selectedDay === "custom" ? "Custom Moment" : `Day ${activeDayNumber}`;
  const daySubLabel = activeDayOption?.subLabel ? `${activeDayOption.subLabel} · On safari` : "On safari";

  const biomeInfo = useMemo(() => detectSafariBiome(safariCase), [safariCase]);
  const [momentKind, setMomentKind] = useState<MomentKind>(
    () => (prefill?.moment_kind as MomentKind | undefined) ?? "fauna",
  );
  const [personName, setPersonName] = useState(() => prefill?.person_name ?? "");
  const [personRole, setPersonRole] = useState<PersonRole>(
    () => (prefill?.person_role as PersonRole | undefined) ?? "fellow_traveler",
  );
  const [personConsent, setPersonConsent] = useState(() => Boolean(prefill?.person_name));
  const [elevationInput, setElevationInput] = useState(() =>
    prefill?.elevation_m != null ? String(prefill.elevation_m) : "",
  );

  const [note, setNote] = useState(() => prefill?.note ?? "");
  const [videoUrl, setVideoUrl] = useState("");
  const [speciesSlugs, setSpeciesSlugs] = useState<string[]>(() => prefill?.species_slugs ?? []);
  const [mediaBlob, setMediaBlob] = useState<Blob | null>(null);
  const [mediaUrl, setMediaUrl] = useState<string | null>(null);
  const [mediaType, setMediaType] = useState<"image" | "video" | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const resolvedDefaultLocation =
    defaultLocationConsent ?? Boolean(safariCase.location_sharing_enabled);
  const [consent, setConsent] = useState<ConsentState>(() => {
    const stored = readConsent();
    if (stored === "allowed" || resolvedDefaultLocation) return "allowed";
    return stored;
  });
  const [visibilityScope, setVisibilityScope] = useState<VisibilityScope>(() => {
    if (prefill?.visibility_scope) {
      if (prefill.moment_kind === "person_met" && prefill.visibility_scope === "trail_pulse") {
        return "private";
      }
      return prefill.visibility_scope;
    }
    if (
      defaultShareWithTrackers ??
      (safariCase.location_sharing_enabled && safariCase.location_sharing_scope === "trackers")
    ) {
      return prefill?.moment_kind === "person_met" ? "private" : "trail_pulse";
    }
    if (safariCase.location_sharing_enabled && safariCase.location_sharing_scope === "guide") {
      return "guide";
    }
    return "private";
  });

  const [gps, setGps] = useState<GpsFix | null>(null);
  const [gpsStatus, setGpsStatus] = useState<GpsStatus>("idle");

  const [heading, setHeading] = useState<number | null>(null);
  const [compassStatus, setCompassStatus] = useState<"idle" | "requested" | "unavailable">("idle");
  const compassListenerRef = useRef<((e: OrientationData) => void) | null>(null);

  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [showcaseConsent, setShowcaseConsent] = useState(false);
  const [showcaseAttribution, setShowcaseAttribution] = useState("");

  const ytMatch = videoUrl.trim().match(
    /(?:youtube\.com\/(?:watch\?v=|embed\/|shorts\/)|youtu\.be\/)([a-zA-Z0-9_-]{11})/
  );
  const previewVideoId = ytMatch ? ytMatch[1] : null;
  const sensitiveSelected = isProtectedSpecies(speciesSlugs, note);
  const biomeChips = useMemo(
    () => getBiomeChips(biomeInfo.biome, momentKind),
    [biomeInfo.biome, momentKind],
  );
  const activeKindMeta = MOMENT_KIND_META[momentKind];
  const shareWithTrackers = visibilityScope === "trail_pulse" && momentKind !== "person_met";

  function handleSelectMomentKind(nextKind: MomentKind): void {
    setMomentKind(nextKind);
    if (nextKind === "person_met") {
      setShowcaseConsent(false);
      if (visibilityScope === "trail_pulse") {
        setVisibilityScope("private");
      }
    }
  }

  function toggleSpeciesChip(slug: string): void {
    setSpeciesSlugs((prev) =>
      prev.includes(slug) ? prev.filter((item) => item !== slug) : [...prev, slug],
    );
  }

  const [visionEnabled, setVisionEnabled] = useState<boolean>(
    () => getCachedAiCapabilities().local_vision_pwa_enabled,
  );
  const [visionBusy, setVisionBusy] = useState(false);
  const [visionResult, setVisionResult] = useState<LocalVisionAnalysisResult | null>(null);

  useEffect(() => {
    void fetchAiCapabilities().then((caps) => {
      setVisionEnabled(caps.local_vision_pwa_enabled);
    });
  }, []);

  async function handleIdentifyWildlife(): Promise<void> {
    if (!mediaBlob || mediaType !== "image") return;
    setVisionBusy(true);
    setError(null);
    try {
      const result = await analyzeSafariPhotoOnDevice(mediaBlob, {
        speciesHints: biomeChips,
        parkName: biomeInfo.label,
        momentKind,
      });
      setVisionResult(result);
      if (result.species.length > 0) {
        setSpeciesSlugs((prev) => Array.from(new Set([...prev, ...result.species])));
      }
      setNote((prev) => {
        const trimmed = prev.trim();
        if (!trimmed) return result.caption;
        if (trimmed.includes(result.caption)) return prev;
        return `${trimmed}\n\n${result.caption}`;
      });
    } catch (err) {
      setError(err instanceof Error ? err.message : "On-device vision analysis failed.");
    } finally {
      setVisionBusy(false);
    }
  }

  // -- media preview blob URL lifecycle -----------------------------------
  useEffect(() => {
    return () => {
      if (mediaUrl) URL.revokeObjectURL(mediaUrl);
    };
  }, [mediaUrl]);

  // -- GPS: sample once on form open when consent already allowed ---------
  useEffect(() => {
    if (consent !== "allowed") return;
    void sampleGps(setGps, setGpsStatus);
  }, [consent]);

  // -- compass listener cleanup -------------------------------------------
  useEffect(() => {
    return () => {
      removeOrientationListener(compassListenerRef.current);
      compassListenerRef.current = null;
    };
  }, []);

  async function handleMediaChosen(file: File | undefined): Promise<void> {
    if (!file) return;
    setError(null);
    try {
      const prepared = await prepareMediaForSync(file);
      if (mediaUrl) URL.revokeObjectURL(mediaUrl);
      setMediaBlob(prepared.blob);
      setMediaType(prepared.mediaType);
      setMediaUrl(URL.createObjectURL(prepared.blob));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not process media file.");
    }
  }

  function clearMedia(): void {
    if (mediaUrl) URL.revokeObjectURL(mediaUrl);
    setMediaBlob(null);
    setMediaType(null);
    setMediaUrl(null);
    setVisionResult(null);
    if (fileInputRef.current) fileInputRef.current.value = "";
  }

  function handleAllowLocation(): void {
    writeConsent("allowed");
    setConsent("allowed");
    // sampleGps fires via the consent effect above.
  }

  function handleContinueWithout(): void {
    writeConsent("declined");
    setConsent("declined");
  }

  function handleRetryGps(): void {
    void sampleGps(setGps, setGpsStatus);
  }

  function handleEnableCompass(): void {
    void enableCompass(setHeading, setCompassStatus, compassListenerRef);
  }

  async function handleSave(): Promise<void> {
    setSaving(true);
    setError(null);
    try {
      const cleanNote = note.trim();
      const cleanVideo = videoUrl.trim();
      const combinedNote = cleanVideo
        ? (cleanNote ? `${cleanNote}\n\n${cleanVideo}` : cleanVideo)
        : (cleanNote || null);

      let targetCapturedAt: string;
      if (selectedDay === "custom" && customDateTime) {
        targetCapturedAt = new Date(customDateTime).toISOString();
      } else if (typeof selectedDay === "number" && selectedDay === defaultDay) {
        targetCapturedAt = new Date().toISOString();
      } else if (activeDayOption) {
        targetCapturedAt = new Date(`${activeDayOption.dateStr}T12:00:00.000Z`).toISOString();
      } else {
        targetCapturedAt = new Date().toISOString();
      }

      const locationConsented = consent === "allowed" && gps !== null;
      const effectiveScope: VisibilityScope =
        momentKind === "person_met" && visibilityScope === "trail_pulse"
          ? "private"
          : !locationConsented && visibilityScope === "trail_pulse"
          ? "guide"
          : visibilityScope;
      const parsedElevation = elevationInput.trim() ? Number(elevationInput.trim()) : null;
      const validElevation =
        parsedElevation !== null && Number.isFinite(parsedElevation) ? parsedElevation : null;

      const draft: SightingDraft = {
        caseId: safariCase.id,
        note: combinedNote,
        lat: gps?.lat ?? null,
        lng: gps?.lng ?? null,
        accuracy_m: gps?.accuracy_m ?? null,
        heading_deg: heading,
        location_consent: locationConsented,
        media_consent: mediaBlob !== null,
        moment_kind: momentKind,
        visibility_scope: effectiveScope,
        person_name: momentKind === "person_met" ? personName.trim() || null : null,
        person_role: momentKind === "person_met" ? personRole : null,
        elevation_m: validElevation,
        species_slugs: speciesSlugs,
        tags: momentKind === "person_met" ? ["person_met", `role:${personRole}`] : undefined,
        share_with_trackers: Boolean(locationConsented && effectiveScope === "trail_pulse"),
        showcase_consent: Boolean(mediaBlob !== null && momentKind !== "person_met" && showcaseConsent),
        showcase_attribution:
          mediaBlob !== null && momentKind !== "person_met" && showcaseConsent
            ? showcaseAttribution.trim() || null
            : null,
        photo: mediaBlob,
        captured_at: targetCapturedAt,
        media_type: mediaType === "video" ? (mediaBlob?.type || "video/mp4") : (mediaBlob ? "image/jpeg" : null),
      };
      await enqueue(draft);
      onSaved();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save your sighting. It’s still safe to retry.");
      setSaving(false);
    }
  }

  const charCount = note.length;
  const personNeedsConsent = momentKind === "person_met" && (!personName.trim() || !personConsent);
  const canSave =
    !saving &&
    !personNeedsConsent &&
    (mediaBlob != null ||
      note.trim().length > 0 ||
      videoUrl.trim().length > 0 ||
      (momentKind === "person_met" && personName.trim().length > 0 && personConsent));

  return (
    <div className="sighting-form-overlay" role="dialog" aria-modal="true" aria-label="Add a sighting">
      <div className="phone capturepage">
        <header className="appbar">
          <button
            className="back"
            data-component-id="btn-capture-back"
            aria-label="Back to journal"
            onClick={onCancel}
          >
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round">
              <path d="m15 5-7 7 7 7" />
            </svg>
          </button>
          <div>
            <h1 className="serif">New sighting</h1>
            <div className="sub">{dayHeaderLabel} · On safari</div>
          </div>
          <span className="status">
            <span className={online ? "dot-live" : "dot-off"} /> {online ? "Online" : "Offline"}
          </span>
        </header>

        <div className="ctx">
          <span className="daypill">{dayHeaderLabel}</span>
          <div className="where serif">
            {daySubLabel}
            <small>Tap to capture or record a sighting from your trip</small>
          </div>
        </div>

        {/* Day Selector for Any Past Day */}
        <div className="day-picker-section">
          <div className="field-label" style={{ marginTop: 0 }}>
            Which day did you see this?
            <span className="opt">Add to any past day</span>
          </div>
          <div className="day-pills-row" role="radiogroup" aria-label="Select safari trip day">
            {dayOptions.map((opt) => {
              const active = selectedDay === opt.dayNumber;
              return (
                <button
                  key={opt.dayNumber}
                  type="button"
                  role="radio"
                  aria-checked={active}
                  data-component-id={`btn-select-day-${opt.dayNumber}`}
                  className={`day-selector-pill ${active ? "active" : ""}`}
                  onClick={() => setSelectedDay(opt.dayNumber)}
                >
                  <span className="day-pill-name">{opt.label}</span>
                  <span className="day-pill-date">{opt.subLabel}</span>
                </button>
              );
            })}
            <button
              type="button"
              role="radio"
              aria-checked={selectedDay === "custom"}
              data-component-id="btn-select-day-custom"
              className={`day-selector-pill ${selectedDay === "custom" ? "active" : ""}`}
              onClick={() => setSelectedDay("custom")}
            >
              <span className="day-pill-name">Custom Date</span>
              <span className="day-pill-date">Calendar</span>
            </button>
          </div>
          {selectedDay === "custom" && (
            <div className="custom-datetime-wrap">
              <input
                type="datetime-local"
                className="custom-datetime-input"
                data-component-id="input-custom-datetime"
                value={customDateTime}
                max={new Date().toISOString().slice(0, 16)}
                onChange={(e) => setCustomDateTime(e.target.value)}
                aria-label="Pick exact date and time"
              />
            </div>
          )}
          {isPastDay && (
            <div className="past-day-notice" role="status">
              <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
                <rect x="3" y="4" width="18" height="18" rx="2" />
                <line x1="16" y1="2" x2="16" y2="6" />
                <line x1="8" y1="2" x2="8" y2="6" />
                <line x1="3" y1="10" x2="21" y2="10" />
              </svg>
              <span>
                Adding to <strong>Day {activeDayNumber} ({activeDayOption?.subLabel})</strong> — this sighting will be placed chronologically into your Day {activeDayNumber} journal, story reel, and 3D map trail.
              </span>
            </div>
          )}
        </div>

        <section>
          <div className="field-label">
            What kind of moment?
            <span className="biome-preset-badge">{biomeInfo.label}</span>
          </div>
          <div className="moment-kind-row" role="radiogroup" aria-label="Moment type">
            {MOMENT_KIND_ORDER.map((kind) => {
              const meta = MOMENT_KIND_META[kind];
              const active = momentKind === kind;
              return (
                <button
                  key={kind}
                  type="button"
                  role="radio"
                  aria-checked={active}
                  data-component-id={`btn-moment-kind-${kind}`}
                  className={`moment-kind-pill ${active ? "selected" : ""}`}
                  style={
                    active
                      ? { backgroundColor: meta.color, borderColor: meta.color, color: "#ffffff" }
                      : { borderColor: meta.borderColor }
                  }
                  onClick={() => handleSelectMomentKind(kind)}
                >
                  <MomentKindSvgIcon kind={kind} />
                  <span>{meta.label}</span>
                </button>
              );
            })}
          </div>

          {momentKind === "person_met" && (
            <div className="person-met-box" data-component-id="panel-person-met">
              <div className="field-label" style={{ marginTop: 0 }}>
                Who did you meet? <span className="opt">Consent required</span>
              </div>
              <input
                type="text"
                className="person-name-input"
                data-component-id="input-person-name"
                maxLength={120}
                placeholder="Name or trail nickname (e.g. Samuel, Head Porter Bosco, Clara)"
                value={personName}
                onChange={(e) => setPersonName(e.target.value)}
              />
              <div className="species-chip-row" style={{ margin: "2px 0" }} role="radiogroup" aria-label="Person role">
                {PERSON_ROLE_OPTIONS.map((opt) => (
                  <button
                    key={opt.value}
                    type="button"
                    role="radio"
                    aria-checked={personRole === opt.value}
                    data-component-id={`chip-role-${opt.value}`}
                    className={`species-chip ${personRole === opt.value ? "selected" : ""}`}
                    onClick={() => setPersonRole(opt.value)}
                  >
                    {opt.label}
                  </button>
                ))}
              </div>
              <label className="person-consent-check">
                <input
                  type="checkbox"
                  checked={personConsent}
                  data-component-id="checkbox-person-consent"
                  onChange={(e) => setPersonConsent(e.target.checked)}
                />
                <span>They agreed to be remembered in my private trip journal</span>
              </label>
            </div>
          )}

          <div className="field-label">
            {momentKind === "person_met" ? "Shared context tags" : "Quick Trail Tags"}
            <span className="opt">1-tap {biomeInfo.label}</span>
          </div>
          <div className="species-chip-row" role="group" aria-label="Tag biome moments">
            {biomeChips.map((chip) => {
              const selected = speciesSlugs.includes(chip.slug);
              return (
                <button
                  key={chip.slug}
                  type="button"
                  aria-pressed={selected}
                  className={`species-chip ${selected ? "selected" : ""} ${chip.protected ? "protected" : ""}`}
                  data-component-id={`chip-species-${chip.slug}`}
                  onClick={() => toggleSpeciesChip(chip.slug)}
                >
                  {chip.label}
                  {chip.protected ? " (Sector Only)" : ""}
                </button>
              );
            })}
          </div>

          {(biomeInfo.biome === "alpine" || momentKind === "milestone") && (
            <div style={{ marginBottom: "14px" }}>
              <div className="field-label">Elevation (m) <span className="opt">optional</span></div>
              <input
                type="number"
                className="elevation-input"
                data-component-id="input-elevation-m"
                min={-500}
                max={9000}
                placeholder="e.g. 3890"
                value={elevationInput}
                onChange={(e) => setElevationInput(e.target.value)}
              />
            </div>
          )}

          <div className="field-label">Media <span className="opt">Photo or Device Video</span></div>
          <input
            ref={fileInputRef}
            type="file"
            accept="image/*,video/*"
            capture="environment"
            data-component-id="input-camera-capture"
            className="cam-input"
            onChange={(e) => { void handleMediaChosen(e.target.files?.[0]); }}
          />
          <div
            className="cam"
            data-component-id="cam-tap-area"
            role="button"
            tabIndex={0}
            aria-label={mediaBlob ? `Change ${mediaType || "media"}` : "Tap to capture a photo or select a video"}
            onClick={() => fileInputRef.current?.click()}
            onKeyDown={(e) => {
              if (e.key === "Enter" || e.key === " ") {
                e.preventDefault();
                fileInputRef.current?.click();
              }
            }}
          >
            {mediaUrl ? (
              mediaType === "video" ? (
                <div className="cam-media-preview-wrap" onClick={(e) => e.stopPropagation()}>
                  <video
                    className="cam-preview-video"
                    src={mediaUrl}
                    controls
                    playsInline
                    aria-label="Uploaded video preview"
                  />
                  <div className="cam-media-tag">
                    Local Device Video Attached ({((mediaBlob?.size ?? 0) / (1024 * 1024)).toFixed(1)} MB)
                  </div>
                </div>
              ) : (
                <img className="cam-preview" src={mediaUrl} alt="Sighting photo preview" />
              )
            ) : (
              <>
                <span className="cap-label" aria-hidden="true">Camera / Video</span>
                <span className="corner tl" aria-hidden="true" />
                <span className="corner tr" aria-hidden="true" />
                <span className="corner bl" aria-hidden="true" />
                <span className="corner br" aria-hidden="true" />
                <div className="ring" aria-hidden="true">
                  <svg width="34" height="34" viewBox="0 0 24 24" fill="none" stroke="#fff" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
                    <path d="M14.5 4h-5L8 6H5a2 2 0 0 0-2 2v9a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2V8a2 2 0 0 0-2-2h-3z" />
                    <circle cx="12" cy="12.5" r="3.5" />
                  </svg>
                </div>
                <div className="tap">Tap to capture or upload</div>
                <div className="tap-sub">Photo or video clip — a note alone is fine</div>
              </>
            )}
          </div>
          {mediaBlob && (
            <div style={{ display: "flex", flexWrap: "wrap", gap: 8, alignItems: "center", marginTop: 8 }}>
              <button className="btn-retake" data-component-id="btn-retake-photo" onClick={clearMedia}>
                Remove {mediaType === "video" ? "video" : "photo"}
              </button>
              {mediaType === "image" && visionEnabled && (
                <button
                  type="button"
                  className="btn-retake"
                  data-component-id="btn-identify-wildlife"
                  disabled={visionBusy}
                  onClick={() => { void handleIdentifyWildlife(); }}
                  style={{
                    backgroundColor: "#eef2ff",
                    color: "#312e81",
                    borderColor: "#c7d2fe",
                  }}
                >
                  {visionBusy ? "Analyzing on device..." : "Identify Wildlife On-Device"}
                </button>
              )}
            </div>
          )}
          {visionResult && (
            <div
              data-component-id="card-local-vision-result"
              style={{
                marginTop: 8,
                padding: "10px 12px",
                borderRadius: 10,
                backgroundColor: "#f8fafc",
                border: "1px solid #cbd5e1",
                fontSize: 13,
                lineHeight: 1.45,
                color: "#0f172a",
              }}
            >
              <div style={{ fontWeight: 600, marginBottom: 4 }}>
                {visionResult.primaryLabel} ({Math.round(visionResult.confidence * 100)}% confidence)
              </div>
              <div style={{ color: "#334155" }}>{visionResult.caption}</div>
              <div style={{ marginTop: 4, fontSize: 11, color: "#475569" }}>
                Processed 100% locally ({visionResult.modelId} via {visionResult.engine}, {visionResult.inferenceMs} ms)
              </div>
            </div>
          )}

          <div className="field-label">Note</div>
          <p className="capture-prompt">What did you notice? A sound, a place, a feeling, or a species name all help you remember the moment.</p>
          <textarea
            className="note-area"
            data-component-id="input-sighting-note"
            maxLength={NOTE_MAX}
            placeholder={activeKindMeta.placeholder}
            aria-label="Sighting note"
            value={note}
            onChange={(e) => setNote(e.target.value)}
          />
          <div className="charcount">
            {charCount} / {NOTE_MAX}
          </div>

          <div className="field-label">
            Video Link <span className="opt">YouTube / Vimeo (optional)</span>
          </div>
          <p className="capture-prompt">Paste a video link to attach to your 3D Safari Globe &amp; journey replay card.</p>
          <input
            type="url"
            className="video-url-input"
            data-component-id="input-sighting-video"
            placeholder="https://www.youtube.com/watch?v=... or https://youtu.be/..."
            value={videoUrl}
            onChange={(e) => setVideoUrl(e.target.value)}
          />
          {previewVideoId && (
            <div className="video-preview-badge">
              <img
                src={`https://img.youtube.com/vi/${previewVideoId}/hqdefault.jpg`}
                alt="Video thumbnail preview"
                className="video-thumb-preview"
              />
              <span className="video-preview-label">Verified Eyewitness Video Attachment</span>
            </div>
          )}

          <div className="field-label">
            Visibility &amp; Park Trail Pulse <span className="opt">optional</span>
          </div>

          <div className="sighting-sharing-controls">
            <label className="safari-switch-row">
              <span>
                <strong>Pin coordinates to 3D Map &amp; Memoir</strong>
                <small>Uses current GPS or photo EXIF when available</small>
              </span>
              <input
                type="checkbox"
                role="switch"
                className="safari-switch"
                checked={consent === "allowed"}
                data-component-id="switch-pin-location"
                onChange={(e) => {
                  if (e.target.checked) {
                    handleAllowLocation();
                  } else {
                    handleContinueWithout();
                  }
                }}
              />
            </label>

            <div className="visibility-scope-grid" role="radiogroup" aria-label="Moment visibility scope">
              {(
                [
                  {
                    scope: "private" as VisibilityScope,
                    title: "Just My Memoir",
                    desc: "Saved solely to your journal & keepsake book",
                    disabled: false,
                  },
                  {
                    scope: "guide" as VisibilityScope,
                    title: "My Guide & Team",
                    desc: "Visible to your guide and operations desk",
                    disabled: false,
                  },
                  {
                    scope: "trail_pulse" as VisibilityScope,
                    title: "Park Trail Pulse (24-72h)",
                    desc:
                      momentKind === "person_met"
                        ? "Disabled — people you meet stay private"
                        : "Anonymized trail pin for wildlife & flora",
                    disabled: momentKind === "person_met" || consent !== "allowed",
                  },
                ]
              ).map((opt) => {
                const selected = visibilityScope === opt.scope;
                return (
                  <button
                    key={opt.scope}
                    type="button"
                    role="radio"
                    aria-checked={selected}
                    disabled={opt.disabled}
                    data-component-id={`visibility-scope-${opt.scope}`}
                    className={`visibility-scope-card ${selected ? "selected" : ""}`}
                    onClick={() => setVisibilityScope(opt.scope)}
                  >
                    <strong>{opt.title}</strong>
                    <span>{opt.desc}</span>
                  </button>
                );
              })}
            </div>
          </div>

          <div
            className="sighting-showcase-consent-box"
            style={{
              marginTop: 10,
              padding: "10px 12px",
              borderRadius: 12,
              border: "1px solid rgba(192, 138, 45, 0.25)",
              background: "rgba(255, 250, 240, 0.72)",
            }}
          >
            <label className="safari-switch-row" style={{ marginBottom: showcaseConsent ? 8 : 0 }}>
              <span>
                <strong>Feature photo in Outfitter Showcase (Optional)</strong>
                <small>
                  {momentKind === "person_met"
                    ? "Disabled for private people encounters"
                    : !mediaBlob
                      ? "Attach a photo or clip above to enable showcase permission"
                      : "Explicitly allow this memory photo in curated route previews (revocable anytime)"}
                </small>
              </span>
              <input
                type="checkbox"
                role="switch"
                className="safari-switch"
                checked={showcaseConsent && mediaBlob !== null && momentKind !== "person_met"}
                disabled={mediaBlob === null || momentKind === "person_met"}
                data-component-id="switch-showcase-consent"
                onChange={(e) => setShowcaseConsent(e.target.checked)}
              />
            </label>
            {showcaseConsent && mediaBlob !== null && momentKind !== "person_met" && (
              <input
                type="text"
                className="video-url-input"
                maxLength={80}
                placeholder="Credit name (optional, e.g. First Name)"
                aria-label="Showcase photo credit name"
                data-component-id="input-showcase-attribution"
                value={showcaseAttribution}
                onChange={(e) => setShowcaseAttribution(e.target.value)}
              />
            )}
          </div>

          {momentKind === "person_met" && (
            <div className="hint" style={{ color: "#3730a3", marginBottom: "8px" }}>
              People you meet stay private to your memoir or guide — they never appear on Park Trail Pulse.
            </div>
          )}

          {consent === "allowed" && shareWithTrackers && sensitiveSelected && (
            <div className="conservation-protection-notice" role="note" data-component-id="notice-sensitive-species">
              Protected species detected: coordinates shared on Park Trail Pulse are automatically coarsened to an ~11 km conservation sector.
            </div>
          )}

          {consent === "unknown" ? (
            <ConsentNotice onAllow={handleAllowLocation} onWithout={handleContinueWithout} />
          ) : (
            <LocationRow
              gps={gps}
              gpsStatus={gpsStatus}
              heading={heading}
              compassStatus={compassStatus}
              onRetryGps={handleRetryGps}
              onEnableCompass={handleEnableCompass}
              onRemoveGps={() => setGps(null)}
            />
          )}

          <div className="hint">
            <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="#9A8B72" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
              <circle cx="12" cy="12" r="9" />
              <path d="M12 8h.01M11 12h1v4h1" />
            </svg>
            You can save without location any time. Your guide&apos;s GPS stays the official record.
          </div>

          {error && <div className="error">{error}</div>}
        </section>

        <div className="savebar">
          <button
            className="btn-save"
            data-component-id="btn-save-to-journal"
            aria-label={
              consent === "allowed" && shareWithTrackers
                ? "Pin sighting and share with animal trackers"
                : "Pin sighting to 3D map and memoir"
            }
            disabled={!canSave}
            onClick={() => void handleSave()}
          >
            <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="#fff" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
              <path d="M5 3h11l3 3v15H5z" />
              <path d="M9 3v5h6V3M9 15h6M9 11h6" />
            </svg>
            {saving
              ? "Saving..."
              : consent === "allowed" && shareWithTrackers
                ? "Pin & Share with Trackers"
                : "Pin to 3D Map & Memoir"}
          </button>
          <div className="microcopy">
            <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="#9A8B72" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
              <path d="M17 8a4 4 0 0 0-4-4h-2a4 4 0 0 0 0 8h2" />
              <path d="M7 16a4 4 0 0 0 4 4h2a4 4 0 0 0 0-8h-2" />
            </svg>
            Saves instantly — syncs when you’re online
          </div>
        </div>
      </div>

      {/* one-time consent dialog layered over the form */}
      {consent === "unknown" && (
        <>
          <div className="scrim" aria-hidden="true" />
          <div className="dialog-wrap">
            <div className="dialog" role="dialog" aria-modal="true" aria-labelledby="consent-title" aria-describedby="consent-sub">
              <div className="grab" aria-hidden="true" />
              <div className="consent-head">
                <div className="consent-ico" aria-hidden="true">
                  <svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="#fff" strokeWidth="2.1" strokeLinecap="round" strokeLinejoin="round">
                    <path d="M12 2a8 8 0 0 0-8 8c0 5 8 12 8 12s8-7 8-12a8 8 0 0 0-8-8Z" />
                    <circle cx="12" cy="10" r="2.6" />
                  </svg>
                </div>
                <div>
                  <h2 className="serif" id="consent-title">Location access</h2>
                  <p id="consent-sub">Pin your sightings on the map — your call, every time.</p>
                </div>
              </div>
              <p className="consent-copy">
                Adding your spot makes each sighting richer. Here’s exactly what that means for your privacy:
              </p>
              <ul className="priv-list" aria-label="What location access means">
                <li>
                  <span className="pi" aria-hidden="true"><PlusIcon /></span>
                  <span><b>Completely optional</b><span className="d">Save a sighting with a photo and note alone — location is never required.</span></span>
                </li>
                <li>
                  <span className="pi" aria-hidden="true"><PerEntryIcon /></span>
                  <span><b>Attached per entry only</b><span className="d">A spot is captured for the single entry you’re adding — nothing more.</span></span>
                </li>
                <li>
                  <span className="pi" aria-hidden="true"><VisibleIcon /></span>
                  <span><b>Visible to you and {companyName}</b><span className="d">Your safari specialist and lodge teams can see your journal — no one else.</span></span>
                </li>
                <li>
                  <span className="pi" aria-hidden="true"><NoBgIcon /></span>
                  <span><b>Never in the background</b><span className="d">Your location is sampled only while you add an entry with the app open — never tracked on the go.</span></span>
                </li>
              </ul>
              <div className="consent-actions">
                <button className="btn-allow" data-component-id="btn-allow-location" onClick={handleAllowLocation}>
                  <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="#fff" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
                    <path d="M12 2a8 8 0 0 0-8 8c0 5 8 12 8 12s8-7 8-12a8 8 0 0 0-8-8Z" />
                    <circle cx="12" cy="10" r="2.6" />
                  </svg>
                  Allow location
                </button>
                <button className="btn-without" data-component-id="btn-continue-without" onClick={handleContinueWithout}>
                  Continue without
                </button>
              </div>
              <div className="consent-foot">
                <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
                  <path d="M12 22s8-3.5 8-9V5l-8-3-8 3v8c0 5.5 8 9 8 9z" />
                </svg>
                You can change this any time in settings.
              </div>
            </div>
          </div>
        </>
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// GPS / compass sampling helpers (foreground-only, best-effort, never fatal)
// ---------------------------------------------------------------------------

async function sampleGps(
  setGps: (fix: GpsFix | null) => void,
  setStatus: (s: GpsStatus) => void,
): Promise<void> {
  setStatus("sampling");
  try {
    const pos = await getCurrentPosition({
      enableHighAccuracy: true,
      timeout: 10_000,
    });
    setGps({
      lat: pos.latitude,
      lng: pos.longitude,
      accuracy_m: pos.accuracy,
    });
    setStatus("idle");
  } catch (err: any) {
    const code = err?.code;
    if (code === "permission_denied") {
      setStatus("denied");
    } else if (code === "position_unavailable" || code === "timeout") {
      setStatus("unavailable");
    } else {
      setStatus("unavailable");
    }
  }
}

function orientationToHeading(data: OrientationData): number | null {
  // iOS Safari exposes webkitCompassHeading (0 = north, clockwise).
  if (typeof data.webkitCompassHeading === "number" && !Number.isNaN(data.webkitCompassHeading)) {
    return ((data.webkitCompassHeading % 360) + 360) % 360;
  }
  // Android/Chrome expose alpha (0 = north on -180..180 compass in absolute mode).
  if (typeof data.alpha === "number" && !Number.isNaN(data.alpha)) {
    return (360 - ((data.alpha % 360) + 360) % 360) % 360;
  }
  return null;
}

function removeOrientationListener(fn: ((e: OrientationData) => void) | null): void {
  if (!fn || typeof window === "undefined") return;
  try {
    window.removeEventListener("deviceorientationabsolute", fn as EventListener);
    window.removeEventListener("deviceorientation", fn as EventListener);
  } catch {
    // ignore
  }
}

async function enableCompass(
  setHeading: (h: number | null) => void,
  setStatus: (s: "idle" | "requested" | "unavailable") => void,
  listenerRef: React.MutableRefObject<((e: OrientationData) => void) | null>,
): Promise<void> {
  if (typeof window === "undefined" || typeof DeviceOrientationEvent === "undefined") {
    setStatus("unavailable");
    return;
  }
  const handler = (e: OrientationData): void => {
    const h = orientationToHeading(e);
    if (h != null) setHeading(h);
  };
  const attach = (): void => {
    listenerRef.current = handler;
    window.addEventListener("deviceorientationabsolute", handler as EventListener);
    window.addEventListener("deviceorientation", handler as EventListener);
  };
  const withPerm = DeviceOrientationEvent as DeviceOrientationEventWithPermission;
  if (typeof withPerm.requestPermission === "function") {
    setStatus("requested");
    try {
      const result = await withPerm.requestPermission();
      if (result === "granted") {
        attach();
        setStatus("idle");
      } else {
        setStatus("unavailable");
      }
    } catch {
      setStatus("unavailable");
    }
  } else {
    // No permission gate (Android/desktop) — listen directly.
    attach();
    setStatus("idle");
  }
}

// ---------------------------------------------------------------------------
// Sub-components
// ---------------------------------------------------------------------------

function ConsentNotice({
  onAllow,
  onWithout,
}: {
  onAllow: () => void;
  onWithout: () => void;
}): ReactElement {
  // Inline teaser of the consent copy shown behind the dialog (the dialog
  // itself is rendered at the overlay level). This row just reserves the
  // location slot so the form layout doesn't jump when the dialog closes.
  return (
    <div className="locrow locrow-pending" aria-label="Location access pending">
      <div className="pin" aria-hidden="true">
        <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="var(--green-deep)" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
          <path d="M12 2a8 8 0 0 0-8 8c0 5 8 12 8 12s8-7 8-12a8 8 0 0 0-8-8Z" />
          <circle cx="12" cy="10" r="2.5" />
        </svg>
      </div>
      <div className="l-main">
        <div className="l-title">Choose location access</div>
        <div className="l-sub">Answer the prompt to capture a spot — or continue without.</div>
      </div>
    </div>
  );
}

function LocationRow({
  gps,
  gpsStatus,
  heading,
  compassStatus,
  onRetryGps,
  onEnableCompass,
  onRemoveGps,
}: {
  gps: GpsFix | null;
  gpsStatus: GpsStatus;
  heading: number | null;
  compassStatus: "idle" | "requested" | "unavailable";
  onRetryGps: () => void;
  onEnableCompass: () => void;
  onRemoveGps: () => void;
}): ReactElement {
  const gpsLabel =
    gps != null
      ? `${gps.lat >= 0 ? "N" : "S"} ${Math.abs(gps.lat).toFixed(2)}\u00b0 ${gps.lng >= 0 ? "E" : "W"} ${Math.abs(gps.lng).toFixed(2)}\u00b0`
      : null;
  const accLabel = gps?.accuracy_m != null ? `\u00b1${Math.round(gps.accuracy_m)} m` : null;

  return (
    <div className="locrow" data-component-id="row-optional-location">
      <div className="pin" aria-hidden="true">
        <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="var(--green-deep)" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
          <path d="M12 2a8 8 0 0 0-8 8c0 5 8 12 8 12s8-7 8-12a8 8 0 0 0-8-8Z" />
          <circle cx="12" cy="10" r="2.5" />
        </svg>
      </div>
      <div className="l-main">
        {gps != null ? (
          <>
            <div className="l-title">GPS captured</div>
            <div className="l-sub">Attached to this entry only — never tracked in the background</div>
            <div className="chips">
              <span className="gpschip" data-component-id="chip-gps-fix">
                {gpsLabel} {accLabel && <span className="acc">{accLabel}</span>}
              </span>
              {heading != null && (
                <span className="compass" data-component-id="chip-compass-heading">
                  {headingLabel(heading)} {Math.round(heading)}{"\u00b0"}
                </span>
              )}
            </div>
          </>
        ) : gpsStatus === "sampling" ? (
          <>
            <div className="l-title">Capturing your spot…</div>
            <div className="l-sub">A single GPS reading for this entry</div>
          </>
        ) : (
          <>
            <div className="l-title">No location captured</div>
            <div className="l-sub">
              {gpsStatus === "denied"
                ? "Location permission was denied — you can still save without it."
                : "Location is optional — your entry saves without it."}
            </div>
            <div className="chips">
              <button className="btn-chip" data-component-id="btn-retry-gps" onClick={onRetryGps}>
                Capture spot
              </button>
              {compassStatus !== "unavailable" && heading == null && (
                <button className="btn-chip" data-component-id="btn-enable-compass" onClick={onEnableCompass}>
                  {compassStatus === "requested" ? "Enable compass" : "Add compass"}
                </button>
              )}
            </div>
          </>
        )}
      </div>
      {gps != null && (
        <button className="drop" data-component-id="btn-remove-location" aria-label="Remove location from this entry" onClick={onRemoveGps}>
          Remove
        </button>
      )}
    </div>
  );
}

const PlusIcon = (): ReactElement => (
  <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
    <path d="M5 12h14M12 5v14" />
  </svg>
);
const PerEntryIcon = (): ReactElement => (
  <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
    <path d="M5 3h11l3 3v15H5z" />
    <path d="M9 3v5h6" />
  </svg>
);
const VisibleIcon = (): ReactElement => (
  <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
    <circle cx="12" cy="8" r="4" />
    <path d="M4 21c0-4 4-6 8-6s8 2 8 6" />
  </svg>
);
const NoBgIcon = (): ReactElement => (
  <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
    <circle cx="12" cy="12" r="9" />
    <path d="M5 5l14 14" />
  </svg>
);

function MomentKindSvgIcon({ kind }: { kind: MomentKind }): ReactElement {
  switch (kind) {
    case "flora":
      return (
        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <path d="M11 20A7 7 0 0 1 9.8 6.1C15.5 5 17 4.48 19 2c1 2 2 4.18 2 8 0 5.5-4.78 10-10 10Z" />
          <path d="M2 21c0-3 1.85-5.36 5.08-6C9.5 14.52 12 13 13 12" />
        </svg>
      );
    case "person_met":
      return (
        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2" />
          <circle cx="9" cy="7" r="4" />
          <path d="M22 21v-2a4 4 0 0 0-3-3.87" />
          <path d="M16 3.13a4 4 0 0 1 0 7.75" />
        </svg>
      );
    case "milestone":
      return (
        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <path d="m8 3 4 8 5-5 5 15H2L8 3z" />
        </svg>
      );
    case "culture_audio":
      return (
        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <path d="M9 18V5l12-2v13" />
          <circle cx="6" cy="18" r="3" />
          <circle cx="18" cy="16" r="3" />
        </svg>
      );
    case "fauna":
    default:
      return (
        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <path d="M23 19a2 2 0 0 1-2 2H3a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h4l2-3h6l2 3h4a2 2 0 0 1 2 2z" />
          <circle cx="12" cy="13" r="4" />
        </svg>
      );
  }
}
