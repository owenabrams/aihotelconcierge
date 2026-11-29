/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Storage management UI for Phase 6 offline content — downloaded map-tile
 * regions (Cache API, `lib/offlineMapDownloader.ts`) and the downloadable
 * offline guide (IndexedDB, `offline/offlineGuideCache.ts`). Rendered from
 * `TravelMap.tsx`'s "Download offline map" entry point (see the
 * `.map-layer-bar` "Offline" control) as a lightweight inline panel rather
 * than a separate route, since it only ever applies to the case currently
 * open in the client portal.
 *
 * Responsibilities:
 *   1. Kick off `prepareOfflineMap` -> `downloadOfflineMap` for the current
 *      case, showing the manifest's estimated size and any storage-quota
 *      warning before the traveller confirms.
 *   2. List every downloaded region (this case's, plus any left over from a
 *      previously viewed case on this device) with size + age, a per-region
 *      delete action, and a "clear all" action.
 *   3. Fetch + cache the offline guide (FAQs + itinerary) for reading with
 *      no network, and show whether the currently displayed copy came from
 *      the network or the offline cache.
 */

import { useCallback, useEffect, useState } from "react";
import type { ReactElement } from "react";

import {
  getOfflineGuideWithFallback,
  prepareOfflineMap,
  type OfflineGuidePayload,
  type OfflineMapManifest,
} from "../api";
import {
  checkStorageQuota,
  clearAllOfflineMaps,
  deleteOfflineMapRegion,
  downloadOfflineMap,
  formatBytes,
  listDownloadedRegions,
  type OfflineMapRegionMeta,
} from "../lib/offlineMapDownloader";

type OfflineContentPanelProps = {
  caseId: string;
  proposalToken?: string | null;
  onClose?: () => void;
};

function timeAgo(iso: string): string {
  const then = new Date(iso).getTime();
  if (Number.isNaN(then)) return "unknown";
  const diffMs = Date.now() - then;
  const minutes = Math.floor(diffMs / 60_000);
  if (minutes < 1) return "just now";
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours} hr${hours === 1 ? "" : "s"} ago`;
  const days = Math.floor(hours / 24);
  return `${days} day${days === 1 ? "" : "s"} ago`;
}

export function OfflineContentPanel({ caseId, proposalToken, onClose }: OfflineContentPanelProps): ReactElement {
  const [regions, setRegions] = useState<OfflineMapRegionMeta[]>([]);
  const [regionsLoading, setRegionsLoading] = useState(true);

  const [manifest, setManifest] = useState<OfflineMapManifest | null>(null);
  const [preparing, setPreparing] = useState(false);
  const [prepareError, setPrepareError] = useState<string | null>(null);
  const [quotaWarning, setQuotaWarning] = useState<string | null>(null);

  const [downloading, setDownloading] = useState(false);
  const [downloadProgress, setDownloadProgress] = useState<{ downloaded: number; total: number } | null>(null);
  const [downloadError, setDownloadError] = useState<string | null>(null);
  const [downloadSummary, setDownloadSummary] = useState<{ saved: number; total: number; failed: number } | null>(null);

  const [guide, setGuide] = useState<OfflineGuidePayload | null>(null);
  const [guideFromCache, setGuideFromCache] = useState(false);
  const [guideSavedAt, setGuideSavedAt] = useState<string | null>(null);
  const [guideError, setGuideError] = useState<string | null>(null);
  const [guideLoading, setGuideLoading] = useState(false);

  const refreshRegions = useCallback(async () => {
    setRegionsLoading(true);
    try {
      setRegions(await listDownloadedRegions());
    } finally {
      setRegionsLoading(false);
    }
  }, []);

  useEffect(() => {
    void refreshRegions();
  }, [refreshRegions]);

  const handlePrepare = useCallback(async () => {
    setPreparing(true);
    setPrepareError(null);
    setQuotaWarning(null);
    setManifest(null);
    setDownloadSummary(null);
    try {
      const result = await prepareOfflineMap(caseId, proposalToken);
      setManifest(result);
      if (result.available) {
        const quota = await checkStorageQuota(result.estimated_bytes);
        if (quota.warning) setQuotaWarning(quota.warning);
      }
    } catch (err) {
      setPrepareError(err instanceof Error ? err.message : "Could not prepare the offline map.");
    } finally {
      setPreparing(false);
    }
  }, [caseId, proposalToken]);

  const handleDownload = useCallback(async () => {
    if (!manifest || !manifest.available) return;
    setDownloading(true);
    setDownloadError(null);
    setDownloadSummary(null);
    setDownloadProgress({ downloaded: 0, total: manifest.tiles.length });
    try {
      const result = await downloadOfflineMap(manifest, (progress) => setDownloadProgress(progress));
      setDownloadSummary({ saved: result.tileCount, total: manifest.tiles.length, failed: result.failedTiles });
      setManifest(null);
      await refreshRegions();
    } catch (err) {
      setDownloadError(err instanceof Error ? err.message : "Download failed.");
    } finally {
      setDownloading(false);
    }
  }, [manifest, refreshRegions]);

  const handleDeleteRegion = useCallback(
    async (regionCaseId: string) => {
      await deleteOfflineMapRegion(regionCaseId);
      await refreshRegions();
    },
    [refreshRegions],
  );

  const handleClearAll = useCallback(async () => {
    await clearAllOfflineMaps();
    await refreshRegions();
  }, [refreshRegions]);

  const handleLoadGuide = useCallback(async () => {
    setGuideLoading(true);
    setGuideError(null);
    try {
      const result = await getOfflineGuideWithFallback(caseId, proposalToken);
      setGuide(result.payload);
      setGuideFromCache(result.fromCache);
      setGuideSavedAt(result.savedAt ?? null);
    } catch (err) {
      setGuideError(err instanceof Error ? err.message : "Could not load the offline guide.");
    } finally {
      setGuideLoading(false);
    }
  }, [caseId, proposalToken]);

  return (
    <div className="offline-content-panel" data-component-id="offline-content-panel">
      <div className="offline-content-panel-header">
        <h3 className="serif">Offline content</h3>
        {onClose && (
          <button type="button" className="offline-panel-close" onClick={onClose} aria-label="Close">
            ×
          </button>
        )}
      </div>

      {/* --------------------------------------------------------------- */}
      {/* Offline map download */}
      {/* --------------------------------------------------------------- */}
      <section className="offline-panel-section">
        <h4>Offline map</h4>
        <p className="offline-panel-hint">
          Download map tiles for this trip's route so the map keeps working with no signal.
        </p>
        <p className="offline-panel-hint">
          This uses your approved itinerary and does not request your location or turn on trip tracking.
        </p>

        {!manifest && (
          <button
            type="button"
            className="offline-panel-action"
            onClick={() => void handlePrepare()}
            disabled={preparing}
            data-component-id="btn-prepare-offline-map"
          >
            {preparing ? "Checking route…" : "Download offline map"}
          </button>
        )}

        {prepareError && <div className="offline-panel-error">{prepareError}</div>}

        {manifest && !manifest.available && (
          <div className="offline-panel-hint">{manifest.reason}</div>
        )}

        {manifest && manifest.available && !downloading && (
          <div className="offline-panel-confirm" data-component-id="offline-map-download-prompt">
            <p>
              This will download <strong>{manifest.tile_count} tiles</strong> (~
              {formatBytes(manifest.estimated_bytes)}) covering your route
              {manifest.capped ? " (some detail levels were dropped to keep the download small)" : ""}.
            </p>
            {quotaWarning && <div className="offline-panel-warning">{quotaWarning}</div>}
            <button
              type="button"
              className="offline-panel-action"
              onClick={() => void handleDownload()}
              data-component-id="btn-confirm-offline-map-download"
            >
              Confirm download
            </button>
            <button type="button" className="offline-panel-action-secondary" onClick={() => setManifest(null)}>
              Cancel
            </button>
          </div>
        )}

        {downloading && downloadProgress && (
          <div className="offline-panel-progress" data-component-id="offline-map-download-progress">
            Downloading… {downloadProgress.downloaded}/{downloadProgress.total} tiles
          </div>
        )}
        {downloadError && <div className="offline-panel-error">{downloadError}</div>}
        {downloadSummary && (
          <div className={downloadSummary.failed > 0 ? "offline-panel-warning" : "offline-panel-hint"} role="status">
            {downloadSummary.failed > 0
              ? `Partly saved: ${downloadSummary.saved} of ${downloadSummary.total} map tiles are available offline; ${downloadSummary.failed} could not be saved. Retry to try again.`
              : `Download complete: ${downloadSummary.saved} map tiles are available offline.`}
          </div>
        )}

        <h4>Downloaded regions</h4>
        {regionsLoading && <div className="offline-panel-hint">Loading…</div>}
        {!regionsLoading && regions.length === 0 && (
          <div className="offline-panel-hint">No offline map regions downloaded yet.</div>
        )}
        {!regionsLoading && regions.length > 0 && (
          <ul className="offline-panel-region-list" data-component-id="offline-map-region-list">
            {regions.map((region) => (
              <li key={region.caseId} className="offline-panel-region-item">
                <div>
                  <div>{region.tileCount} tiles · {formatBytes(region.sizeBytes)}</div>
                  <div className="offline-panel-hint">
                    Zoom {Math.min(...region.zoomLevels)}–{Math.max(...region.zoomLevels)} · downloaded{" "}
                    {timeAgo(region.downloadedAt)}
                    {region.caseId === caseId ? "" : " (a different case)"}
                  </div>
                </div>
                <button
                  type="button"
                  className="offline-panel-action-secondary"
                  onClick={() => void handleDeleteRegion(region.caseId)}
                  aria-label="Delete this downloaded region"
                >
                  Delete
                </button>
              </li>
            ))}
          </ul>
        )}
        {!regionsLoading && regions.length > 0 && (
          <button
            type="button"
            className="offline-panel-action-secondary"
            onClick={() => void handleClearAll()}
            data-component-id="btn-clear-offline-maps"
          >
            Clear all downloaded maps
          </button>
        )}
      </section>

      {/* --------------------------------------------------------------- */}
      {/* Offline guide */}
      {/* --------------------------------------------------------------- */}
      <section className="offline-panel-section">
        <h4>Offline guide</h4>
        <p className="offline-panel-hint">
          Save your itinerary and the outfitter's FAQs for reading with no signal.
        </p>
        <button
          type="button"
          className="offline-panel-action"
          onClick={() => void handleLoadGuide()}
          disabled={guideLoading}
          data-component-id="btn-load-offline-guide"
        >
          {guideLoading ? "Loading…" : guide ? "Refresh offline guide" : "Save offline guide"}
        </button>
        {guideError && <div className="offline-panel-error">{guideError}</div>}
        {guide && (
          <div className="offline-guide-view" data-component-id="offline-guide-view">
            {guideFromCache && (
              <div className="offline-panel-warning">
                Offline — showing guide saved {guideSavedAt ? timeAgo(guideSavedAt) : "previously"}.
              </div>
            )}
            {guide.client_name && <p>For {guide.client_name}</p>}
            {guide.travel_date && <p>Travel date: {guide.travel_date}</p>}
            {guide.itinerary.length > 0 && (
              <>
                <h5>Itinerary</h5>
                <ul>
                  {guide.itinerary.map((entry) => (
                    <li key={entry.id}>
                      {entry.name} — {entry.park}
                      {entry.nights > 0 ? `, ${entry.nights} night${entry.nights > 1 ? "s" : ""}` : ""}
                    </li>
                  ))}
                </ul>
              </>
            )}
            {guide.faqs.length > 0 && (
              <>
                <h5>FAQs</h5>
                <ul>
                  {guide.faqs.map((faq) => (
                    <li key={faq.id}>
                      <strong>{faq.question}</strong>
                      <div>{faq.answer}</div>
                    </li>
                  ))}
                </ul>
              </>
            )}
            {guide.itinerary.length === 0 && guide.faqs.length === 0 && (
              <p className="offline-panel-hint">No itinerary or FAQ content available yet for this trip.</p>
            )}
          </div>
        )}
      </section>
    </div>
  );
}
