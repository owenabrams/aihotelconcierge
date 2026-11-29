/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Website "Media" tab: the shared image library backing the landing page.
 *
 * Every upload is validated + rendered server-side into two WebP renditions
 * (`src800`/`src1600`) and stored in the media object store; the grid below
 * shows `src800` thumbnails. Alt text is editable inline, delete is soft (the
 * backend refuses while a draft/published landing still references the asset),
 * and the "in use" badge surfaces that dependency so an operator removes the
 * reference from content before deleting.
 */

import { useCallback, useEffect, useRef, useState } from "react";

import {
  deleteWebsiteMedia,
  fetchWebsiteMedia,
  updateWebsiteMedia,
  uploadWebsiteMedia,
  type WebsiteMedia,
} from "../../api";

const KIND_LABELS: Record<WebsiteMedia["kind"], string> = {
  image: "Card / gallery image",
  logo: "Logo",
  poster: "Hero poster",
  favicon: "Favicon",
};

interface WebsiteMediaLibraryProps {
  readOnly: boolean;
}

export function WebsiteMediaLibrary({ readOnly }: WebsiteMediaLibraryProps) {
  const [media, setMedia] = useState<WebsiteMedia[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [uploading, setUploading] = useState(false);
  const [altDraft, setAltDraft] = useState("");
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setMedia(await fetchWebsiteMedia());
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load media");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  async function handleFileSelected(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    setUploading(true);
    setError(null);
    try {
      await uploadWebsiteMedia(file, { kind: "image", alt_text: altDraft.trim() || undefined });
      setAltDraft("");
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to upload image");
    } finally {
      setUploading(false);
    }
  }

  async function handleAltBlur(item: WebsiteMedia, value: string) {
    const next = value.trim();
    if (next === (item.alt_text ?? "")) return;
    try {
      const updated = await updateWebsiteMedia(item.id, { alt_text: next });
      setMedia((rows) => rows.map((r) => (r.id === item.id ? updated : r)));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to update alt text");
    }
  }

  async function handleDelete(item: WebsiteMedia) {
    if (!window.confirm("Delete this image from the library?")) return;
    try {
      await deleteWebsiteMedia(item.id);
      setMedia((rows) => rows.filter((r) => r.id !== item.id));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not delete (it may still be in use)");
    }
  }

  if (loading) return <div className="loading">Loading media…</div>;

  return (
    <section className="ws-editor">
      <div className="ws-editor-head">
        <h3>Media library</h3>
        <p className="admin-form-hint">
          Upload images once and reuse them across the hero, cards, and galleries.
        </p>
      </div>

      {error && <div className="error-banner">{error}</div>}

      {!readOnly && (
        <div className="media-add">
          <input
            className="admin-form-input media-add-alt"
            type="text"
            value={altDraft}
            placeholder="alt text (optional)"
            onChange={(e) => setAltDraft(e.target.value)}
            data-component-id="website-media-new-alt"
          />
          <input
            ref={fileInputRef}
            type="file"
            accept="image/*"
            onChange={handleFileSelected}
            style={{ display: "none" }}
            data-component-id="website-media-file"
          />
          <button
            className="admin-btn-primary"
            onClick={() => fileInputRef.current?.click()}
            disabled={uploading}
            data-component-id="website-media-upload"
          >
            {uploading ? "Uploading…" : "Upload image"}
          </button>
        </div>
      )}

      {media.length === 0 ? (
        <p className="admin-form-hint">
          No images in the library yet. Upload one above to get started.
        </p>
      ) : (
        <div className="media-grid">
          {media.map((item) => (
            <div className="media-thumb" key={item.id} data-component-id={`website-media-${item.id}`}>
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
                  <span className="media-thumb-kind">
                  {KIND_LABELS[item.kind]}
                  {item.in_use ? " · in use" : ""}
                </span>
              </div>
              <input
                className="admin-form-input media-thumb-alt"
                type="text"
                placeholder="alt text"
                defaultValue={item.alt_text ?? ""}
                disabled={readOnly}
                onBlur={(e) => handleAltBlur(item, e.target.value)}
                data-component-id={`website-media-alt-${item.id}`}
              />
              {!readOnly && (
                <button
                  className="icon-btn-danger media-thumb-remove"
                  onClick={() => handleDelete(item)}
                  disabled={item.in_use}
                  aria-label={`Delete ${KIND_LABELS[item.kind]}`}
                  data-component-id={`website-media-remove-${item.id}`}
                >
                  ✕
                </button>
              )}
            </div>
          ))}
        </div>
      )}
    </section>
  );
}
