/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * All-in-one PRE_DEPARTURE Requirements, What-to-Wear & Safari Pass Hub:
 * unifies package checklist confirmations, direct inline proof uploads
 * (permits, visas, vaccination cards, insurance, flights) linked to the
 * traveler's Safari Pass vault, tailored clothing/packing guidance, trip brief,
 * Safari Mode launch, and countdown in a responsive desktop 2-column layout.
 */

import { useEffect, useRef, useState } from "react";
import type { ChangeEvent, ReactElement } from "react";

import {
  getJourneyStory,
  getLodges,
  getStoredToken,
  setTravelDate,
  travelDocumentViewUrl,
  updateChecklistItem,
  uploadTravelDocument,
} from "../api";
import type { LodgePOI } from "../api";
import { resolveAuthorizedMediaUrl } from "../lib/assetUrl";
import { resolveCardImageUrl } from "../lib/safariGraphics";
import { canStartSafariTrip, daysUntilTravelDate } from "../lib/tripReadiness";
import { ExpandableItineraryTimeline } from "./ExpandableItineraryTimeline";
import { OfflineContentPanel } from "./OfflineContentPanel";
import { SafariFolioCard } from "./SafariFolioCard";
import { SafariPassCard } from "./SafariPassCard";
import { Stepper } from "./Stepper";
import { DynamicIslandToast, HeroShareButton, TripHubBar } from "./TripHubBar";
import type { TripHubTabId } from "./TripHubBar";
import { TripPhotosGallery } from "./TripPhotosGallery";
import { ExpeditionPreview } from "../story/ExpeditionPreview";
import type {
  CaseEnvelope,
  ChecklistItem,
  JourneyStoryPage,
  SafariCase,
  TravelDocumentRecord,
  TravelDocumentType,
} from "../types";

type PreDepartureViewProps = {
  case: SafariCase;
  proposalToken?: string | null;
  onRefresh: () => Promise<void> | void;
  onCaseUpdated?: (envelope: CaseEnvelope) => void;
  onOpenChat: () => void;
  onOpenSafariMode?: () => void;
  /** Start the trip — POSTs `start-trip` and applies the returned IN_TRIP
   *  payload (wired by `App.tsx`). Shown when the travel date is reached. */
  onStartTrip: () => Promise<void> | void;
};

function docTypeForChecklistKey(key: string): TravelDocumentType | null {
  const k = key.toLowerCase();
  if (k.includes("visa")) return "visa";
  if (k.includes("vaccin") || k.includes("yellow") || k.includes("health") || k.includes("medical")) {
    return "vaccination";
  }
  if (k.includes("insurance")) return "insurance";
  if (k.includes("flight")) return "flight";
  if (k.includes("passport")) return "passport";
  if (k.includes("permit") || k.includes("gorilla") || k.includes("trek") || k.includes("park")) {
    return "permit";
  }
  return null;
}

function buildPackingGuide(safariCase: SafariCase): string[] {
  const fromFollowUp = safariCase.latest_proposal?.follow_up?.packing_tips ?? [];
  if (fromFollowUp.length > 0) return fromFollowUp;
  const title = (
    safariCase.booking?.package_name ||
    safariCase.latest_proposal?.booking_snapshot?.package_name ||
    ""
  ).toLowerCase();
  const baseTips = [
    "Breathable neutral-toned layers (khaki, olive, stone) for early morning drives and warm afternoons",
    "Warm fleece or insulated windbreaker for chilly dawn departures",
    "Wide-brim sun hat, UV sunglasses, high-SPF sunscreen, and DEET insect repellent",
    "Soft-sided duffel bag (recommended for bush flights) plus spare camera/phone battery pack",
  ];
  if (title.includes("gorilla") || title.includes("bwindi") || title.includes("rwenzori") || title.includes("chimp")) {
    baseTips.unshift(
      "Waterproof hiking boots, gaiters, lightweight rain shell, long trousers, and light gardening gloves for forest trekking",
    );
  } else if (title.includes("zanzibar") || title.includes("beach")) {
    baseTips.unshift(
      "Reef-safe swimwear, light linen resort layers, and water shoes for coral tides",
    );
  }
  return baseTips;
}

function formatDate(ts: string): string {
  try {
    return new Date(ts).toLocaleString(undefined, {
      dateStyle: "medium",
      timeStyle: "short",
    });
  } catch {
    return ts;
  }
}

function todayIsoDate(): string {
  const now = new Date();
  return `${now.getUTCFullYear()}-${String(now.getUTCMonth() + 1).padStart(2, "0")}-${String(
    now.getUTCDate(),
  ).padStart(2, "0")}`;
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

function TravelDateForm({
  caseId,
  currentValue,
  onRefresh,
  onClose,
  onRefreshWarning,
  canCancel,
}: {
  caseId: string;
  currentValue?: string;
  onRefresh: () => Promise<void> | void;
  onClose: () => void;
  onRefreshWarning: () => void;
  canCancel: boolean;
}): ReactElement {
  const minimumDate = todayIsoDate();
  const [value, setValue] = useState(currentValue && currentValue > minimumDate ? currentValue : minimumDate);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleSave(): Promise<void> {
    setBusy(true);
    setError(null);
    try {
      await setTravelDate(caseId, value);
      try {
        await onRefresh();
      } catch {
        onRefreshWarning();
      } finally {
        onClose();
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save your travel date.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="predep-datepicker" aria-label="Set your departure date">
      <label htmlFor="travel-date-input">When do you fly?</label>
      <div className="predep-datepicker-row">
        <input
          id="travel-date-input"
          type="date"
          data-component-id="input-travel-date"
          min={minimumDate}
          value={value}
          onChange={(e) => setValue(e.target.value)}
        />
        <button
          className="btn-primary"
          data-component-id="btn-save-travel-date"
          onClick={() => void handleSave()}
          disabled={busy || !value}
        >
          {busy ? "Saving…" : "Save"}
        </button>
        {canCancel && (
          <button type="button" className="predep-cancel-date" onClick={onClose} disabled={busy}>
            Cancel
          </button>
        )}
      </div>
      {error && <div className="error">{error}</div>}
    </div>
  );
}

function ChecklistRow({
  item,
  caseId,
  proposalToken,
  documents,
  packingTips,
  expanded,
  onToggle,
  onRefresh,
  onCaseUpdated,
  onRefreshWarning,
  onOpenChat,
}: {
  item: ChecklistItem;
  caseId: string;
  proposalToken?: string | null;
  documents: TravelDocumentRecord[];
  packingTips: string[];
  expanded: boolean;
  onToggle: () => void;
  onRefresh: () => Promise<void> | void;
  onCaseUpdated?: (envelope: CaseEnvelope) => void;
  onRefreshWarning: () => void;
  onOpenChat: () => void;
}): ReactElement {
  const [note, setNote] = useState(item.note ?? "");
  const [busy, setBusy] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const mappedDocType = docTypeForChecklistKey(item.key);
  const linkedDocs = documents.filter(
    (doc) =>
      doc.checklist_key === item.key ||
      (mappedDocType !== null && !doc.checklist_key && doc.doc_type === mappedDocType),
  );

  async function applyUpdate(status: "done" | "pending"): Promise<void> {
    setBusy(true);
    setError(null);
    try {
      await updateChecklistItem(caseId, item.key, status, note);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not update this item.");
      setBusy(false);
      return;
    }
    try {
      await onRefresh();
    } catch {
      onRefreshWarning();
    } finally {
      setBusy(false);
    }
  }

  const MAX_TRAVEL_DOC_BYTES = 10 * 1024 * 1024;

  async function handleFileSelected(e: ChangeEvent<HTMLInputElement>): Promise<void> {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file || !mappedDocType) return;
    if (file.size > MAX_TRAVEL_DOC_BYTES) {
      setError("File exceeds 10 MB (try compressing PDFs under 4.5 MB before uploading).");
      return;
    }
    setUploading(true);
    setError(null);
    try {
      const envelope = await uploadTravelDocument(
        caseId,
        file,
        mappedDocType,
        item.label,
        proposalToken,
        item.key,
      );
      if (onCaseUpdated) {
        onCaseUpdated(envelope);
      } else {
        await onRefresh();
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not upload document.");
    } finally {
      setUploading(false);
    }
  }

  const statusClass = item.status === "done" ? "done" : "pending";
  const confirmedInChat = item.updated_by === "agent";

  return (
    <div className={`predep-item ${statusClass}`} role="listitem">
      <button
        className="predep-item-head"
        data-component-id={`checklist-item-${item.key}`}
        aria-expanded={expanded}
        onClick={onToggle}
      >
        <span className="tick" aria-hidden="true">
          {item.status === "done" ? (
            <svg width="13" height="13" viewBox="0 0 24 24" fill="none">
              <path
                d="m5 12.5 4.5 4.5L19 7.5"
                stroke="#fff"
                strokeWidth="3"
                strokeLinecap="round"
                strokeLinejoin="round"
              />
            </svg>
          ) : (
            <svg width="12" height="12" viewBox="0 0 24 24" fill="none">
              <path d="M12 6v6l4 2.5" stroke="#96691C" strokeWidth="2.5" strokeLinecap="round" />
            </svg>
          )}
        </span>
        <span className="predep-item-labels">
          <span className="t">{item.label}</span>
          {confirmedInChat && <span className="s predep-chat-hint">Confirmed in chat</span>}
        </span>
        <span className={`badge ${statusClass}`}>
          {item.status === "done" ? "Done" : "Pending · open to confirm"}
        </span>
        <svg
          className={`chev ${expanded ? "open" : ""}`}
          width="12"
          height="12"
          viewBox="0 0 24 24"
          fill="none"
          aria-hidden="true"
        >
          <path d="m9 5 7 7-7 7" stroke="#9A8B72" strokeWidth="2.5" strokeLinecap="round" />
        </svg>
      </button>

      {linkedDocs.length > 0 && (
        <div className="predep-doc-chips predep-doc-chips-bar">
          {linkedDocs.map((doc) => (
            <a
              key={doc.id}
              className="predep-doc-pill"
              href={travelDocumentViewUrl(caseId, doc.id, proposalToken)}
              target="_blank"
              rel="noopener noreferrer"
              data-component-id={`link-checklist-doc-${doc.id}`}
            >
              View / Saved in Safari Pass: {doc.title}
            </a>
          ))}
        </div>
      )}

      {expanded && (
        <div className="predep-item-body">
          {item.updated_at && (
            <div className="predep-item-meta">
              Last updated {formatDate(item.updated_at)}
              {confirmedInChat ? " — confirmed in chat with your concierge" : ""}
            </div>
          )}

          {item.key === "packing" && packingTips.length > 0 && (
            <div className="predep-inline-packing">
              <strong>Recommended for your route:</strong>
              <ul>
                {packingTips.slice(0, 4).map((tip) => (
                  <li key={tip}>{tip}</li>
                ))}
              </ul>
            </div>
          )}

          {mappedDocType && (
            <div className="predep-upload-inline">
              <input
                ref={fileInputRef}
                type="file"
                accept="image/jpeg,image/png,image/webp,application/pdf"
                onChange={(e) => void handleFileSelected(e)}
                style={{ display: "none" }}
                data-component-id={`input-upload-checklist-${item.key}`}
              />
              <button
                type="button"
                className="predep-upload-proof-btn"
                onClick={() => fileInputRef.current?.click()}
                disabled={uploading || busy}
                data-component-id={`btn-upload-checklist-${item.key}`}
              >
                <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" aria-hidden="true">
                  <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4" />
                  <polyline points="17 8 12 3 7 8" />
                  <line x1="12" y1="3" x2="12" y2="15" />
                </svg>
                <span>
                  {uploading
                    ? "Uploading proof to Safari Pass…"
                    : linkedDocs.length > 0
                      ? "Upload another copy (Photo / PDF)"
                      : "Upload & confirm proof (Photo / PDF)"}
                </span>
              </button>
              <span className="predep-upload-hint">
                Automatically saves to your Safari Pass and marks this requirement ready.
              </span>
            </div>
          )}

          <div className="field">
            <label htmlFor={`note-${item.key}`}>Note (optional)</label>
            <input
              id={`note-${item.key}`}
              type="text"
              data-component-id={`input-note-${item.key}`}
              value={note}
              onChange={(e) => setNote(e.target.value)}
              placeholder="e.g. policy number, flight number…"
            />
          </div>
          {error && <div className="error">{error}</div>}
          <button
            className="btn-primary"
            data-component-id={`btn-mark-${item.status === "done" ? "undo" : "done"}-${item.key}`}
            onClick={() => void applyUpdate(item.status === "done" ? "pending" : "done")}
            disabled={busy || uploading}
          >
            {busy ? "Saving…" : item.status === "done" ? "Mark as pending" : "Confirm as complete"}
          </button>
          <button
            className="btn-orb"
            data-component-id={`btn-ask-concierge-${item.key}`}
            onClick={onOpenChat}
          >
            Ask the concierge
          </button>
        </div>
      )}
    </div>
  );
}

function StartTripCta({ onStartTrip }: { onStartTrip: () => Promise<void> | void }): ReactElement {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleStart(): Promise<void> {
    setBusy(true);
    setError(null);
    try {
      await onStartTrip();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not start your trip. Try again in a moment.");
      setBusy(false);
    }
  }

  return (
    <div className="ctabar" data-component-id="start-trip-cta">
      <button
        className="btn-start"
        data-component-id="btn-start-my-trip"
        aria-label="Start my trip — open your field journal"
        disabled={busy}
        onClick={() => void handleStart()}
      >
        <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="#fff" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
          <path d="M5 3h11l3 3v15H5z" />
          <circle cx="12" cy="13" r="3.2" />
        </svg>
        {busy ? "Starting…" : "Start my trip"}
      </button>
      <div className="honest">Opens your field journal · your guide’s GPS stays the official record.</div>
      {error && <div className="error">{error}</div>}
    </div>
  );
}

export function PreDepartureView({
  case: safariCase,
  proposalToken,
  onRefresh,
  onCaseUpdated,
  onOpenChat,
  onOpenSafariMode,
  onStartTrip,
}: PreDepartureViewProps): ReactElement {
  const [expandedKey, setExpandedKey] = useState<string | null>(
    () => safariCase.checklist.find((item) => item.status !== "done")?.key ?? null,
  );
  const [editingTravelDate, setEditingTravelDate] = useState(false);
  const [refreshWarning, setRefreshWarning] = useState<string | null>(null);
  const [story, setStory] = useState<JourneyStoryPage | null>(null);
  const [lodges, setLodges] = useState<LodgePOI[]>([]);
  const [showOfflineContent, setShowOfflineContent] = useState(false);
  const [hubTab, setHubTab] = useState<TripHubTabId>("readiness");
  const [islandToast, setIslandToast] = useState<string | null>(null);
  const islandTimerRef = useRef<number | null>(null);

  function showIslandToast(msg: string): void {
    setIslandToast(msg);
    if (typeof window !== "undefined") {
      if (islandTimerRef.current) window.clearTimeout(islandTimerRef.current);
      islandTimerRef.current = window.setTimeout(() => setIslandToast(null), 2400);
    }
  }
  const showRefreshWarning = (): void => setRefreshWarning("Saved, but latest details could not be refreshed.");

  const latestProposal = safariCase.latest_proposal;

  const checklist = safariCase.checklist;
  const documents = safariCase.travel_documents ?? [];
  const done = checklist.filter((item) => item.status === "done").length;
  const totalItems = checklist.length;
  const ringDeg = totalItems > 0 ? (done / totalItems) * 360 : 0;

  const [startingBannerTrip, setStartingBannerTrip] = useState(false);
  const [bannerStartError, setBannerStartError] = useState<string | null>(null);

  const days = safariCase.travel_date != null ? daysUntilTravelDate(safariCase.travel_date) : null;
  const canStartTrip = canStartSafariTrip(safariCase);

  async function handleBannerStartTrip(): Promise<void> {
    if (startingBannerTrip) return;
    setStartingBannerTrip(true);
    setBannerStartError(null);
    try {
      await onStartTrip();
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Could not start your trip right now.";
      setBannerStartError(msg);
    } finally {
      setStartingBannerTrip(false);
    }
  }

  const [predepResolvedHeroUrl, setPredepResolvedHeroUrl] = useState<string | null>(null);
  useEffect(() => {
    let cancelled = false;
    getLodges(safariCase.id)
      .then((data) => {
        if (!cancelled) {
          setPredepResolvedHeroUrl(data.hero_image_url ?? null);
          setLodges(data.lodges ?? []);
        }
      })
      .catch(() => {
        // Fallback resolves cleanly via resolveCardImageUrl below.
      });
    return () => {
      cancelled = true;
    };
  }, [safariCase.id]);

  const bookedPackageTitle =
    safariCase.booking?.package_name ||
    latestProposal?.booking_snapshot?.package_name ||
    null;

  const predepHeroUrl = resolveCardImageUrl(
    predepResolvedHeroUrl ?? latestProposal?.hero_image_url,
    {
      package_id: safariCase.booking?.package_id ?? latestProposal?.package_id,
      name: bookedPackageTitle ?? "safari",
    },
  );

  useEffect(() => {
    const controller = new AbortController();
    setStory(null);
    getJourneyStory(safariCase.id, { signal: controller.signal }).then(
      (page) => {
        if (!controller.signal.aborted) setStory(page);
      },
      () => {
        // A story preview is never required to prepare for or start a trip.
      },
    );
    return () => controller.abort();
  }, [safariCase.id]);

  const packingGuide = buildPackingGuide(safariCase);
  const weatherPreview = latestProposal?.follow_up?.weather;

  return (
    <div className="phone predeparturepage">
      <DynamicIslandToast message={islandToast} />
      <Stepper currentStep={safariCase.current_step} />
      <header
        className="hero predep-hero"
        style={
          predepHeroUrl
            ? {
                backgroundImage: `linear-gradient(180deg, rgba(20,15,8,0.22) 35%, rgba(20,15,8,0.8) 100%), url('${predepHeroUrl}')`,
                backgroundSize: "cover",
                backgroundPosition: "center",
              }
            : undefined
        }
      >
        <HeroShareButton
          shareTitle={bookedPackageTitle ? `${bookedPackageTitle} · Big Ten Safaris` : "My Big Ten Safaris Trip"}
          onCopied={showIslandToast}
        />
        <div className="kicker">Pre-departure{bookedPackageTitle ? ` · ${bookedPackageTitle}` : ""}</div>
        {refreshWarning && <div className="honest predep-refresh-warning" role="status">{refreshWarning}</div>}
        {days != null && !editingTravelDate ? (
          <>
            <div className="count" data-component-id="text-days-to-departure">
              {Math.max(0, days)}
            </div>
            <div className="until serif">
              {days > 0 ? "days until your safari" : "Ready to start"}
            </div>
            <div className="date">You fly on {formatTravelDate(safariCase.travel_date as string)}</div>
            <button
              type="button"
              className="predep-change-date"
              data-component-id="btn-change-travel-date"
              onClick={() => setEditingTravelDate(true)}
            >
              Change date
            </button>
          </>
        ) : (
          <TravelDateForm
            caseId={safariCase.id}
            currentValue={safariCase.travel_date ?? undefined}
            onRefresh={onRefresh}
            onClose={() => setEditingTravelDate(false)}
            onRefreshWarning={showRefreshWarning}
            canCancel={safariCase.travel_date != null}
          />
        )}
      </header>

      <TripHubBar
        activeTab={hubTab}
        onSelect={setHubTab}
        ariaLabel="Pre-departure trip sections"
        tabs={[
          { id: "readiness", label: "Readiness", badge: totalItems > done ? totalItems - done : null },
          { id: "itinerary", label: "Itinerary", badge: lodges.length > 0 ? lodges.length : null },
          { id: "photos", label: "Photos" },
        ]}
      />

      {canStartTrip && (
        <div className="celebrate" role="status" aria-label="Your safari is ready to start">
          <div className="sun" aria-hidden="true" />
          <div className="txt">
            <h2 className="serif">Ready to start your safari</h2>
            <p>
              All set{safariCase.client.name ? `, ${safariCase.client.name}` : ""} — tap{" "}
              <strong>Start my trip</strong> below to activate your live 3D Safari Map and field
              journal.
            </p>
            {bannerStartError && <p className="celebrate-error">{bannerStartError}</p>}
          </div>
          <button
            type="button"
            className="celebrate-cta"
            onClick={() => void handleBannerStartTrip()}
            disabled={startingBannerTrip}
            data-component-id="btn-predep-banner-start-trip"
          >
            {startingBannerTrip ? "Starting safari..." : "Start my trip"}
          </button>
        </div>
      )}

      {hubTab === "itinerary" && (
        <div className="trip-view-panel" style={{ marginBottom: "18px" }}>
          <ExpandableItineraryTimeline
            safariCase={safariCase}
            story={story}
            lodges={lodges}
          />
        </div>
      )}

      {hubTab === "photos" && (
        <div className="trip-view-panel" style={{ marginBottom: "18px" }}>
          <TripPhotosGallery
            safariCase={safariCase}
            lodges={lodges}
            story={story}
            readOnly
            onNotify={showIslandToast}
          />
        </div>
      )}

      {hubTab === "readiness" && (
      <>
      <ExpeditionPreview
        story={story}
        onGetReadyOffline={() => setShowOfflineContent(true)}
        onAskConcierge={onOpenChat}
      />

      {showOfflineContent && (
        <section aria-label="Offline preparation">
          <OfflineContentPanel caseId={safariCase.id} onClose={() => setShowOfflineContent(false)} />
        </section>
      )}

      <div className="predep-workspace-grid">
        <div className="predep-col-primary">
          <section>
            <h2 className="sec serif">Get travel-ready</h2>
            <div className="readyhead" aria-label={`Readiness progress: ${done} of ${totalItems} complete`}>
              <div
                className="ring"
                role="img"
                aria-label={`Progress ring, ${done} of ${totalItems} items complete`}
                style={{ background: `conic-gradient(var(--brand-gold) 0 ${ringDeg}deg, var(--line) ${ringDeg}deg 360deg)` }}
              >
                <div className="hole">
                  <span className="n">
                    {done}/{totalItems}
                  </span>
                  <span className="of">ready</span>
                </div>
              </div>
              <div>
                <div className="t">
                  {totalItems === 0
                    ? "Your checklist is on its way"
                    : done === totalItems
                      ? "All set — nicely done!"
                      : "Keep going!"}
                </div>
                <p>
                  {totalItems === 0
                    ? "Ask your concierge if it hasn't appeared yet."
                    : `${done} of ${totalItems} requirements confirmed. Upload permits, visas & vaccine cards right here or tick each step.`}
                </p>
              </div>
            </div>

            {totalItems === 0 ? (
              <div className="honest card">Your readiness checklist hasn&apos;t been set up yet — ask your concierge.</div>
            ) : (
              <>
                <p id="predep-checklist-guidance" className="predep-checklist-guidance">
                  Open any requirement below to upload your proof (automatically added to your Safari Pass) or add notes and confirm.
                </p>
                <div
                  className="list predep-list"
                  role="list"
                  aria-label="Readiness checklist"
                  aria-describedby="predep-checklist-guidance"
                >
                  {checklist.map((item) => (
                    <ChecklistRow
                      key={item.key}
                      item={item}
                      caseId={safariCase.id}
                      proposalToken={proposalToken}
                      documents={documents}
                      packingTips={packingGuide}
                      expanded={expandedKey === item.key}
                      onToggle={() => setExpandedKey((prev) => (prev === item.key ? null : item.key))}
                      onRefresh={onRefresh}
                      onCaseUpdated={onCaseUpdated}
                      onRefreshWarning={showRefreshWarning}
                      onOpenChat={onOpenChat}
                    />
                  ))}
                </div>
              </>
            )}
          </section>

          <section>
            <h2 className="sec serif">Trip brief</h2>
            {safariCase.trip_brief ? (() => {
              const briefUrl =
                resolveAuthorizedMediaUrl(
                  safariCase.trip_brief.url,
                  proposalToken || safariCase.access_token || getStoredToken(),
                ) || safariCase.trip_brief.url;
              return (
                <>
                  <iframe
                    className="proposalframe predep-briefframe"
                    title="Your trip brief"
                    src={briefUrl}
                  />
                  <div className="honest" style={{ display: "flex", flexWrap: "wrap", justifyContent: "space-between", alignItems: "center", gap: "8px" }}>
                    <span>
                      Trip brief v{safariCase.trip_brief.version} — generated{" "}
                      {formatDate(safariCase.trip_brief.generated_at)}
                    </span>
                    <a
                      href={briefUrl}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="linkbtn"
                      data-component-id="link-open-trip-brief"
                    >
                      Open full brief
                    </a>
                  </div>
                </>
              );
            })() : (
              <div className="honest card">
                Request your trip brief from your concierge — weather, routes, and wildlife timing for your dates.
                <button className="btn-orb predep-ask-brief" data-component-id="btn-ask-concierge-brief" onClick={onOpenChat}>
                  Request trip brief
                </button>
              </div>
            )}
          </section>

          <section aria-label="Live journey sharing preview">
            <h2 className="sec serif">Live 3D Companion &amp; Privacy Controls</h2>
            <div className="predep-sharing-preview" data-component-id="card-predep-sharing-preview">
              <p className="predep-sharing-lead">
                Once your safari begins, your interactive 3D Map and field journal unlock with three optional visibility modes — private by default until you opt in:
              </p>
              <ul className="predep-sharing-modes">
                <li><strong>Private 3D Journal:</strong> Keeps every wildlife sighting and trail strictly on your account and memoir.</li>
                <li><strong>Guide Live Check-ins:</strong> Shares a rolling 2-hour foreground trail with your assigned safari team for smoother lodge arrivals.</li>
                <li><strong>Animal Tracker Network:</strong> Shares anonymized wildlife pins only, automatically masking rhinos, pangolins, and mountain gorillas to ~11 km conservation sectors.</li>
              </ul>
            </div>
          </section>
        </div>

        <aside className="predep-col-secondary" aria-label="Safari pass, packing guide, and deposit">
          <section className="predep-pass-section">
            <h2 className="sec serif">Your Safari Pass &amp; Documents</h2>
            <SafariPassCard
              safariCase={safariCase}
              proposalToken={proposalToken}
              onCaseUpdated={onCaseUpdated}
            />
          </section>

          <section>
            <article className="predep-packing-card" data-component-id="card-predep-packing-guide">
              <div className="predep-packing-head">
                <h2 className="serif">What to Wear &amp; Pack</h2>
                {latestProposal?.follow_up?.park && (
                  <span className="predep-packing-park">{latestProposal.follow_up.park}</span>
                )}
              </div>
              {weatherPreview && <p className="predep-packing-weather">{weatherPreview}</p>}
              <ul className="predep-packing-list">
                {packingGuide.map((tip) => (
                  <li key={tip}>{tip}</li>
                ))}
              </ul>
            </article>
          </section>

          {onOpenSafariMode && (
            <section>
              <article className="predep-safarimode-intro">
                <div>
                  <h3 className="serif">Explore your Safari Mode View</h3>
                  <p>
                    See your weather forecast, Safari Pass ticket, route map, and requirements together in one dashboard.
                  </p>
                </div>
                <button
                  type="button"
                  className="btn-secondary"
                  onClick={onOpenSafariMode}
                  data-component-id="btn-predep-open-safari-mode"
                >
                  Open Safari Mode
                </button>
              </article>
            </section>
          )}

          <section>
            <h2 className="sec serif">Balance &amp; Payments</h2>
            <SafariFolioCard
              safariCase={safariCase}
              proposalToken={proposalToken}
              onRefresh={onRefresh}
              onCaseUpdated={onCaseUpdated}
            />
          </section>
        </aside>
      </div>
      </>
      )}

      {canStartTrip && <StartTripCta onStartTrip={onStartTrip} />}
    </div>
  );
}
