/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * QuickMemorySheet (Phase 2) — Fast 3-second field memory capture bottom sheet
 * designed for bumpy game drives and low/offline connectivity. Persists directly
 * to the IndexedDB sighting outbox (`enqueue`) before returning cleanly so
 * entries never fail when cellular signal drops, with 1-tap handoff to the
 * full `SightingForm` whenever detailed tags/species/compass metadata are wanted.
 */

import { useEffect, useMemo, useRef, useState } from "react";
import type { ChangeEvent, FormEvent, ReactElement } from "react";

import type { LodgePOI } from "../api";
import { enqueue } from "../offline/outbox";
import type { SafariCase, SightingDraft } from "../types";

type QuickMemorySheetProps = {
  open: boolean;
  safariCase: SafariCase;
  lodges: LodgePOI[];
  online: boolean;
  defaultLocationLabel?: string | null;
  onSaved: (message: string) => void;
  onClose: () => void;
  onOpenFullLogger: (prefill?: Partial<SightingDraft>) => void;
};

async function compactPhotoForOutbox(file: File): Promise<Blob> {
  if (!file.type.startsWith("image/") || file.size <= 1_800_000) return file;
  if (typeof document === "undefined" || typeof createImageBitmap !== "function") return file;
  try {
    const bmp = await createImageBitmap(file);
    const scale = Math.min(1, 1600 / Math.max(bmp.width, bmp.height));
    const width = Math.max(1, Math.round(bmp.width * scale));
    const height = Math.max(1, Math.round(bmp.height * scale));
    const canvas = document.createElement("canvas");
    canvas.width = width;
    canvas.height = height;
    const ctx = canvas.getContext("2d");
    if (!ctx) {
      bmp.close();
      return file;
    }
    ctx.drawImage(bmp, 0, 0, width, height);
    bmp.close();
    const resized = await new Promise<Blob | null>((resolve) =>
      canvas.toBlob((b) => resolve(b), "image/jpeg", 0.84),
    );
    return resized && resized.size < file.size ? resized : file;
  } catch {
    return file;
  }
}

export function QuickMemorySheet({
  open,
  safariCase,
  lodges,
  online,
  defaultLocationLabel,
  onSaved,
  onClose,
  onOpenFullLogger,
}: QuickMemorySheetProps): ReactElement | null {
  const stopOptions = useMemo(() => {
    const set = new Set<string>();
    if (defaultLocationLabel?.trim()) set.add(defaultLocationLabel.trim());
    for (const l of lodges) {
      if (l.park?.trim()) set.add(l.park.trim());
      else if (l.name?.trim()) set.add(l.name.trim());
    }
    if (set.size === 0 && safariCase.booking?.package_name) {
      set.add(safariCase.booking.package_name);
    }
    return Array.from(set).slice(0, 5);
  }, [defaultLocationLabel, lodges, safariCase.booking?.package_name]);

  const [note, setNote] = useState("");
  const [stopLabel, setStopLabel] = useState(() => defaultLocationLabel?.trim() || stopOptions[0] || "");
  const [photoBlob, setPhotoBlob] = useState<Blob | null>(null);
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const fileRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    if (defaultLocationLabel?.trim()) {
      setStopLabel(defaultLocationLabel.trim());
    } else if (!stopLabel && stopOptions[0]) {
      setStopLabel(stopOptions[0]);
    }
  }, [defaultLocationLabel, stopOptions, stopLabel]);

  useEffect(() => {
    return () => {
      if (previewUrl && typeof URL !== "undefined" && typeof URL.revokeObjectURL === "function") {
        URL.revokeObjectURL(previewUrl);
      }
    };
  }, [previewUrl]);

  if (!open) return null;

  async function handleFileChange(e: ChangeEvent<HTMLInputElement>): Promise<void> {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    setError(null);
    const compacted = await compactPhotoForOutbox(file);
    setPhotoBlob(compacted);
    if (typeof URL !== "undefined" && typeof URL.createObjectURL === "function") {
      if (previewUrl) URL.revokeObjectURL(previewUrl);
      setPreviewUrl(URL.createObjectURL(compacted));
    }
  }

  async function handleSubmit(e: FormEvent): Promise<void> {
    e.preventDefault();
    const cleanNote = note.trim();
    const cleanStop = stopLabel.trim();
    if (!cleanNote && !photoBlob) {
      setError("Add a short note or attach a photo.");
      return;
    }
    setSaving(true);
    setError(null);
    try {
      const combinedNote =
        cleanStop && !cleanNote.toLowerCase().includes(cleanStop.toLowerCase())
          ? (cleanNote ? `${cleanNote} — ${cleanStop}` : cleanStop)
          : cleanNote || cleanStop;
      await enqueue({
        caseId: safariCase.id,
        note: combinedNote || null,
        lat: null,
        lng: null,
        accuracy_m: null,
        heading_deg: null,
        location_consent: Boolean(safariCase.location_sharing_enabled),
        media_consent: true,
        moment_kind: "fauna",
        tags: cleanStop ? [`stop:${cleanStop}`] : [],
        photo: photoBlob,
      });
      setNote("");
      setPhotoBlob(null);
      if (previewUrl && typeof URL !== "undefined" && typeof URL.revokeObjectURL === "function") {
        URL.revokeObjectURL(previewUrl);
      }
      setPreviewUrl(null);
      onSaved(online ? "Memory saved · syncing" : "Saved offline · queued for Wi-Fi");
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save offline memory.");
    } finally {
      setSaving(false);
    }
  }

  return (
    <div
      className="quick-memory-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label="Add Trip Memory"
      data-component-id="quick-memory-sheet"
      onClick={onClose}
    >
      <form
        className="quick-memory-sheet"
        onClick={(e) => e.stopPropagation()}
        onSubmit={(e) => void handleSubmit(e)}
      >
        <div className="quick-memory-head">
          <div>
            <h3 className="serif">Add Trip Memory</h3>
            <p style={{ margin: "2px 0 0", fontSize: "12px", color: "#6e5f49" }}>
              {online ? "Saves to journal & photos" : "Offline ready · saves safely to device"}
            </p>
          </div>
          <button
            type="button"
            className="itin-mini-btn"
            onClick={onClose}
            aria-label="Close memory sheet"
          >
            Close
          </button>
        </div>

        <label className="quick-memory-photo-slot">
          <div style={{ display: "flex", alignItems: "center", gap: "10px" }}>
            {previewUrl ? (
              <img src={previewUrl} alt="Selected memory" className="quick-memory-photo-preview" />
            ) : (
              <span
                style={{
                  width: "44px",
                  height: "44px",
                  borderRadius: "12px",
                  background: "#ffffff",
                  border: "1px solid rgba(44, 36, 23, 0.12)",
                  display: "inline-flex",
                  alignItems: "center",
                  justifyContent: "center",
                }}
                aria-hidden="true"
              >
                <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="#2e4229" strokeWidth="2">
                  <path d="M23 19a2 2 0 0 1-2 2H3a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h4l2-3h6l2 3h4a2 2 0 0 1 2 2z" />
                  <circle cx="12" cy="13" r="4" />
                </svg>
              </span>
            )}
            <div>
              <strong style={{ fontSize: "13px", color: "#141916", display: "block" }}>
                {photoBlob ? "Photo attached" : "Attach photo or camera shot"}
              </strong>
              <small style={{ fontSize: "11.5px", color: "#6e5f49" }}>
                Auto-compressed for fast 3G upload
              </small>
            </div>
          </div>
          <span className="itin-mini-btn">{photoBlob ? "Replace" : "Choose"}</span>
          <input
            ref={fileRef}
            type="file"
            accept="image/*"
            capture="environment"
            style={{ display: "none" }}
            onChange={(e) => void handleFileChange(e)}
            data-component-id="input-quick-memory-photo"
          />
        </label>

        <input
          type="text"
          className="quick-memory-input"
          value={note}
          onChange={(e) => setNote(e.target.value)}
          placeholder="What did you spot? (e.g. Lions at morning crossing)"
          aria-label="Memory note"
          data-component-id="input-quick-memory-note"
        />

        {stopOptions.length > 0 && (
          <div className="quick-memory-stops" aria-label="Quick stop locations">
            {stopOptions.map((loc) => (
              <button
                key={loc}
                type="button"
                className={`quick-memory-stop-chip ${stopLabel === loc ? "active" : ""}`}
                onClick={() => setStopLabel(loc)}
              >
                {loc}
              </button>
            ))}
          </div>
        )}

        <input
          type="text"
          className="quick-memory-input"
          value={stopLabel}
          onChange={(e) => setStopLabel(e.target.value)}
          placeholder="Stop or park name (optional)"
          aria-label="Stop or park name"
          data-component-id="input-quick-memory-stop"
        />

        {error && (
          <div className="honest card" style={{ padding: "8px 12px" }} role="alert">
            {error}
          </div>
        )}

        <div className="quick-memory-footer">
          <button
            type="button"
            className="quick-memory-full-btn"
            data-component-id="btn-quick-memory-full-logger"
            onClick={() => {
              onClose();
              onOpenFullLogger({
                note: note.trim() || null,
                photo: photoBlob,
                tags: stopLabel.trim() ? [`stop:${stopLabel.trim()}`] : [],
              });
            }}
          >
            Species tags, voice &amp; GPS options
          </button>

          <div className="quick-memory-actions">
            <button type="button" className="quick-memory-cancel" onClick={onClose}>
              Cancel
            </button>
            <button
              type="submit"
              className="quick-memory-save"
              disabled={saving || (!note.trim() && !photoBlob)}
              data-component-id="btn-quick-memory-save"
            >
              {saving ? "Saving..." : "Save Memory"}
            </button>
          </div>
        </div>
      </form>
    </div>
  );
}
