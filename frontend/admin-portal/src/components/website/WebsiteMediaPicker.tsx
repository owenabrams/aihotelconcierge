/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Reusable "pick an image from the website media library" modal. Used by the
 * brand/hero editor (logo, posters, favicon) and the card editor (card image +
 * ordered gallery). Lets the operator either choose an existing library asset
 * (with alt text) or upload a new one inline, and hands the selected asset +
 * alt back to the caller — the caller decides how to write it into the
 * `LandingContent` (a single URL vs a full `LandingImage`).
 */

import { useCallback, useEffect, useRef, useState } from "react";

import {
  fetchWebsiteMedia,
  uploadWebsiteMedia,
  type WebsiteMedia,
} from "../../api";

interface WebsiteMediaPickerProps {
  open: boolean;
  title: string;
  /** Restrict to a single media kind (logo/poster/favicon/image). */
  kind?: WebsiteMedia["kind"];
  /** When true the picker requires non-empty alt text before "Use image". */
  requireAlt: boolean;
  onClose: () => void;
  onSelect: (media: WebsiteMedia, alt: string) => void;
}

export function WebsiteMediaPicker({
  open,
  title,
  kind,
  requireAlt,
  onClose,
  onSelect,
}: WebsiteMediaPickerProps) {
  const [media, setMedia] = useState<WebsiteMedia[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [uploading, setUploading] = useState(false);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [alt, setAlt] = useState("");
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setMedia(await fetchWebsiteMedia(kind));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load media");
    } finally {
      setLoading(false);
    }
  }, [kind]);

  useEffect(() => {
    if (open) {
      setSelectedId(null);
      setAlt("");
      void load();
    }
  }, [open, load]);

  const selected = media.find((m) => m.id === selectedId) ?? null;

  function choose(id: string) {
    setSelectedId(id);
    const item = media.find((m) => m.id === id);
    setAlt(item?.alt_text ?? "");
  }

  async function handleFileSelected(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    setUploading(true);
    setError(null);
    try {
      const created = await uploadWebsiteMedia(file, { kind: kind ?? "image" });
      await load();
      setSelectedId(created.id);
      setAlt(created.alt_text ?? "");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to upload image");
    } finally {
      setUploading(false);
    }
  }

  if (!open) return null;

  const canUse = selected !== null && (!requireAlt || alt.trim().length > 0);

  return (
    <div className="modal-overlay" onClick={onClose} data-component-id="website-media-picker-overlay">
      <div className="modal-content ws-media-picker" onClick={(e) => e.stopPropagation()}>
        <div className="modal-head">
          <h2>{title}</h2>
          <button className="icon-btn-danger" onClick={onClose} aria-label="Close">
            ✕
          </button>
        </div>
        <div className="modal-body">
          {error && <div className="error-banner">{error}</div>}

          {loading ? (
            <div className="loading">Loading media…</div>
          ) : media.length === 0 ? (
            <p className="admin-form-hint">No images yet — upload one below.</p>
          ) : (
            <div className="media-grid">
              {media.map((item) => (
                <div
                  className={`media-thumb${item.id === selectedId ? " selected" : ""}`}
                  key={item.id}
                  onClick={() => choose(item.id)}
                  data-component-id={`website-media-pick-${item.id}`}
                >
                  <div className="media-thumb-img">
                    <img
                      src={item.urls.src800}
                      alt={item.alt_text ?? ""}
                      loading="lazy"
                      onError={(e) => {
                        const img = e.currentTarget;
                        img.style.opacity = "0.6";
                      }}
                    />
                  </div>
                </div>
              ))}
            </div>
          )}

          <div className="admin-form-group">
            <label>
              Alt text{requireAlt ? " (required)" : ""}{" "}
              <span className="ws-count">{(alt ?? "").length}/512</span>
            </label>
            <input
              className="admin-form-input"
              type="text"
              value={alt}
              maxLength={512}
              placeholder="Describe the image for screen readers"
              onChange={(e) => setAlt(e.target.value)}
              data-component-id="website-media-picker-alt"
            />
          </div>

          <div className="media-add">
            <input
              ref={fileInputRef}
              type="file"
              accept="image/*"
              onChange={handleFileSelected}
              style={{ display: "none" }}
              data-component-id="website-media-picker-file"
            />
            <button
              className="admin-btn-ghost"
              onClick={() => fileInputRef.current?.click()}
              disabled={uploading}
              data-component-id="website-media-picker-upload"
            >
              {uploading ? "Uploading…" : "Upload new"}
            </button>
            <span className="spacer" />
            <button
              className="admin-btn-primary"
              disabled={!canUse}
              onClick={() => selected && onSelect(selected, alt.trim())}
              data-component-id="website-media-picker-use"
            >
              Use image
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
