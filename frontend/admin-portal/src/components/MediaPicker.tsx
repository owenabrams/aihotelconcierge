/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Reusable media (photo/logo) picker for the admin portal. Loads the active
 * media for an entity via `GET /api/admin/{entity_type}/{entity_id}/media`,
 * renders each asset as a thumbnail with an editable alt-text field and a
 * remove button, and exposes two ways to add an asset: a real file picker
 * (`POST .../media/upload`, multipart — stores the bytes server-side) and a
 * paste-a-URL field (`POST .../media` — stores the URL verbatim) for
 * externally-hosted images. Both write to the same list and render the same
 * way (the file-upload path's `storage_url` just happens to be a same-origin
 * `/api/admin/media/{id}/file` link instead of an external URL).
 *
 * The component is intentionally inner-content only — it renders the thumbnail
 * grid and add form but no outer card, so each caller wraps it in its own
 * section (`admin-form-card` for PackageEdit/LodgeEdit, `settings-card` for
 * CompanySettings) with an appropriate title.
 */

import { useCallback, useEffect, useRef, useState } from "react";

import {
  createMediaAsset,
  deleteMediaAsset,
  fetchMedia,
  updateMediaAsset,
  uploadMediaAsset,
  type MediaAsset,
  type MediaAssetKind,
  type MediaType,
  type MediaUsage,
} from "../api";

const ALL_KINDS: MediaAssetKind[] = ["hero", "gallery", "thumbnail", "logo"];
const DEFAULT_USAGES: Record<MediaType, MediaUsage[]> = {
  package: ["package_hero", "package_cover", "proposal_hero", "trip_brief_hero"],
  lodge: ["lodge_hero", "proposal_hero", "trip_brief_hero"],
  company: ["company_hero", "proposal_hero", "trip_brief_hero"],
  point_of_interest: ["poi_primary", "poi_gallery"],
};

function kindForUsage(usage: MediaUsage): MediaAssetKind {
  return usage.endsWith("gallery") ? "gallery" : "hero";
}

interface MediaPickerProps {
  entityType: MediaType;
  entityId: string;
  /** Asset kinds retained for legacy rows and thumbnail presentation. */
  kinds?: MediaAssetKind[];
  /** Closed image surfaces available for this entity. */
  usages?: MediaUsage[];
  /** Label for the add button. Defaults to "Add photo". */
  addLabel?: string;
  /** Placeholder for the URL input. */
  urlPlaceholder?: string;
}

interface DraftState {
  asset_kind: MediaAssetKind;
  usage: MediaUsage;
  storage_url: string;
  alt_text: string;
}

function emptyDraft(usage: MediaUsage): DraftState {
  return { asset_kind: kindForUsage(usage), usage, storage_url: "", alt_text: "" };
}

export function MediaPicker({
  entityType,
  entityId,
  kinds = ALL_KINDS,
  usages,
  addLabel = "Add photo",
  urlPlaceholder = "https://cdn.example.com/safari.jpg",
}: MediaPickerProps) {
  const selectableUsages = usages ?? DEFAULT_USAGES[entityType];
  const [media, setMedia] = useState<MediaAsset[]>([]);
  const [loading, setLoading] = useState(false);
  const [draft, setDraft] = useState<DraftState>(emptyDraft(selectableUsages[0]));
  const [saving, setSaving] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const load = useCallback(async () => {
    if (!entityId) return;
    setLoading(true);
    setError(null);
    try {
      setMedia(await fetchMedia(entityType, entityId));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load media");
    } finally {
      setLoading(false);
    }
  }, [entityType, entityId]);

  useEffect(() => {
    load();
  }, [load]);

  function flash(text: string) {
    setMsg(text);
    window.setTimeout(() => setMsg(null), 1500);
  }

  async function handleAdd() {
    const url = draft.storage_url.trim();
    if (!url) {
      setError("A image URL is required.");
      return;
    }
    setSaving(true);
    setError(null);
    try {
      await createMediaAsset(entityType, entityId, {
        asset_kind: draft.asset_kind,
        usage: draft.usage,
        storage_url: url,
        alt_text: draft.alt_text.trim() || undefined,
        sort_order: media.length,
      });
      setDraft(emptyDraft(draft.usage));
      await load();
      flash("Added");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to add media");
    } finally {
      setSaving(false);
    }
  }

  async function handleFileSelected(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    // Reset the input immediately so selecting the same file again re-fires
    // onChange (browsers don't fire it for an unchanged value otherwise).
    e.target.value = "";
    if (!file) return;
    setUploading(true);
    setError(null);
    try {
      await uploadMediaAsset(entityType, entityId, file, {
        asset_kind: draft.asset_kind,
        usage: draft.usage,
        alt_text: draft.alt_text.trim() || undefined,
        sort_order: media.length,
      });
      setDraft(emptyDraft(draft.usage));
      await load();
      flash("Uploaded");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to upload media");
    } finally {
      setUploading(false);
    }
  }

  async function handleAltBlur(asset: MediaAsset, value: string) {
    const next = value.trim();
    if (next === (asset.alt_text ?? "")) return;
    try {
      await updateMediaAsset(asset.id, { alt_text: next || null });
      setMedia((rows) =>
        rows.map((r) => (r.id === asset.id ? { ...r, alt_text: next || null } : r)),
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to update alt text");
    }
  }

  async function handleRemove(asset: MediaAsset) {
    if (!window.confirm("Remove this photo?")) return;
    try {
      await deleteMediaAsset(asset.id);
      setMedia((rows) => rows.filter((r) => r.id !== asset.id));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to remove media");
    }
  }

  return (
    <div className="media-picker" data-component-id={`media-picker-${entityType}`}>
      {error && <div className="error-banner">{error}</div>}

      {loading ? (
        <div className="loading">Loading photos…</div>
      ) : media.length === 0 ? (
        <p className="admin-form-hint">
          No photos yet. Upload one from your device or paste an image URL below.
        </p>
      ) : (
        <div className="media-grid">
          {media.map((asset) => (
            <div className="media-thumb" key={asset.id} data-component-id={`media-thumb-${asset.id}`}>
              <div className="media-thumb-img">
                {asset.storage_url ? (
                  <img
                    src={asset.storage_url}
                    alt={asset.alt_text ?? ""}
                    loading="lazy"
                    onError={(e) => {
                      const img = e.currentTarget;
                      img.style.opacity = "0.6";
                    }}
                  />
                ) : (
                  <span className="media-thumb-placeholder" aria-hidden="true">no url</span>
                )}
                <span className="media-thumb-kind">{asset.usage ?? asset.asset_kind}</span>
              </div>
              <input
                className="admin-form-input media-thumb-alt"
                type="text"
                placeholder="alt text"
                defaultValue={asset.alt_text ?? ""}
                onBlur={(e) => handleAltBlur(asset, e.target.value)}
                data-component-id={`media-alt-${asset.id}`}
              />
              <button
                className="icon-btn-danger media-thumb-remove"
                onClick={() => handleRemove(asset)}
                aria-label={`Remove ${asset.usage ?? asset.asset_kind} photo`}
                data-component-id={`media-remove-${asset.id}`}
              >
                ✕
              </button>
            </div>
          ))}
        </div>
      )}

      <div className="media-add">
        <select
          className="admin-form-select media-add-kind"
          value={draft.usage}
          onChange={(e) => {
            const usage = e.target.value as MediaUsage;
            setDraft((d) => ({ ...d, usage, asset_kind: kindForUsage(usage) }));
          }}
          aria-label="Image surface"
          data-component-id={`media-add-usage-${entityType}`}
        >
          {selectableUsages.map((usage) => (
            <option key={usage} value={usage}>
              {usage.replaceAll("_", " ")}
            </option>
          ))}
        </select>
        <input
          className="admin-form-input media-add-url"
          type="url"
          value={draft.storage_url}
          placeholder={urlPlaceholder}
          onChange={(e) => setDraft((d) => ({ ...d, storage_url: e.target.value }))}
          data-component-id={`media-add-url-${entityType}`}
        />
        <input
          className="admin-form-input media-add-alt"
          type="text"
          value={draft.alt_text}
          placeholder="alt text (optional)"
          onChange={(e) => setDraft((d) => ({ ...d, alt_text: e.target.value }))}
          data-component-id={`media-add-alt-${entityType}`}
        />
        <input
          ref={fileInputRef}
          className="media-add-file-input"
          type="file"
          accept="image/*"
          onChange={handleFileSelected}
          style={{ display: "none" }}
          data-component-id={`media-add-file-${entityType}`}
        />
        <button
          className="admin-btn-primary"
          onClick={() => fileInputRef.current?.click()}
          disabled={uploading}
          data-component-id={`media-add-file-btn-${entityType}`}
        >
          {uploading ? "Uploading…" : "Upload from device"}
        </button>
        <button
          className="admin-btn-ghost"
          onClick={handleAdd}
          disabled={saving || !draft.storage_url.trim()}
          data-component-id={`media-add-btn-${entityType}`}
        >
          {saving ? "Adding…" : addLabel}
        </button>
        {msg && <span className="media-add-msg">{msg}</span>}
      </div>
    </div>
  );
}
