/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Point-of-interest create/edit modal. `poi === null` means create mode
 * (POST); otherwise the passed {@link PointOfInterestDetail} is edited (PUT).
 * Covers name, category, park, description, lat/lng, and an optional
 * starts_at/ends_at date window for dated events (e.g. a migration season or
 * festival) — leaving both blank makes the POI permanent, always visible on
 * the client map. Mirrors {@link LodgeEdit}'s structure minus the
 * availability grid and photo picker, which are lodge-specific.
 */

import { useEffect, useState } from "react";

import {
  createPointOfInterest,
  updatePointOfInterest,
  type PointOfInterestDetail,
} from "../api";
import { MediaPicker } from "./MediaPicker";

interface FormState {
  name: string;
  category: string;
  park: string;
  description: string;
  location_lat: string;
  location_lng: string;
  // Bound to <input type="datetime-local">, which needs "YYYY-MM-DDTHH:mm"
  // (no timezone, no seconds) — converted to/from ISO UTC at the payload/
  // detail boundary in buildPayload()/detailToForm().
  starts_at: string;
  ends_at: string;
  is_active: boolean;
  thing_kind: string;
  category_slug: string;
  species_slugs: string;
  tags: string;
  provenance: string;
  observed_at: string;
  location_precision: string;
  safety_radius_m: string;
  moderation_status: string;
}

function emptyForm(): FormState {
  return {
    name: "",
    category: "",
    park: "",
    description: "",
    location_lat: "",
    location_lng: "",
    starts_at: "",
    ends_at: "",
    is_active: true,
    thing_kind: "place",
    category_slug: "",
    species_slugs: "",
    tags: "",
    provenance: "operator",
    observed_at: "",
    location_precision: "approximate",
    safety_radius_m: "",
    moderation_status: "approved",
  };
}

// ISO datetime (possibly with a "Z"/offset) -> value for <input type="datetime-local">.
function isoToLocalInput(iso: string | null): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(
    d.getHours(),
  )}:${pad(d.getMinutes())}`;
}

// <input type="datetime-local"> value -> ISO string (or null when blank).
function localInputToIso(value: string): string | null {
  if (!value.trim()) return null;
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return null;
  return d.toISOString();
}

function detailToForm(detail: PointOfInterestDetail): FormState {
  return {
    name: detail.name ?? "",
    category: detail.category ?? "",
    park: detail.park ?? "",
    description: detail.description ?? "",
    location_lat: detail.location_lat != null ? String(detail.location_lat) : "",
    location_lng: detail.location_lng != null ? String(detail.location_lng) : "",
    starts_at: isoToLocalInput(detail.starts_at),
    ends_at: isoToLocalInput(detail.ends_at),
    is_active: detail.is_active ?? true,
    thing_kind: detail.thing_kind ?? "place",
    category_slug: detail.category_slug ?? "",
    species_slugs: (detail.species_slugs ?? []).join(", "),
    tags: (detail.tags ?? []).join(", "),
    provenance: detail.provenance ?? "operator",
    observed_at: isoToLocalInput(detail.observed_at),
    location_precision: detail.location_precision ?? "approximate",
    safety_radius_m: detail.safety_radius_m != null ? String(detail.safety_radius_m) : "",
    moderation_status: detail.moderation_status ?? "approved",
  };
}

interface PointOfInterestEditProps {
  /** null = create mode; otherwise the point of interest to edit. */
  poi: PointOfInterestDetail | null;
  onClose: () => void;
  onSaved: () => void;
}

export function PointOfInterestEdit({ poi, onClose, onSaved }: PointOfInterestEditProps) {
  const isCreate = poi === null;
  const [form, setForm] = useState<FormState>(emptyForm);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (poi) setForm(detailToForm(poi));
  }, [poi]);

  // Esc closes the modal.
  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if (e.key === "Escape") onClose();
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  function update<K extends keyof FormState>(key: K, value: FormState[K]) {
    setForm((f) => ({ ...f, [key]: value }));
  }

  function buildPayload(): Record<string, unknown> {
    const lat = form.location_lat.trim() === "" ? null : Number(form.location_lat);
    const lng = form.location_lng.trim() === "" ? null : Number(form.location_lng);
    const safetyRadius = form.safety_radius_m.trim() === "" ? null : Number(form.safety_radius_m);
    const splitSlugs = (value: string) => value.split(",").map((item) => item.trim()).filter(Boolean);
    return {
      name: form.name.trim(),
      category: form.category.trim(),
      park: form.park.trim(),
      description: form.description.trim() || null,
      location_lat: Number.isFinite(lat as number) ? lat : null,
      location_lng: Number.isFinite(lng as number) ? lng : null,
      starts_at: localInputToIso(form.starts_at),
      ends_at: localInputToIso(form.ends_at),
      thing_kind: form.thing_kind || null,
      category_slug: form.category_slug || null,
      species_slugs: splitSlugs(form.species_slugs),
      tags: splitSlugs(form.tags),
      provenance: form.provenance || null,
      observed_at: localInputToIso(form.observed_at),
      location_precision: form.location_precision || null,
      safety_radius_m: Number.isFinite(safetyRadius as number) ? safetyRadius : null,
      moderation_status: form.moderation_status || null,
    };
  }

  async function handleSave() {
    if (!form.name.trim()) {
      setError("Name is required.");
      return;
    }
    if (!form.category.trim()) {
      setError("Category is required.");
      return;
    }
    if (!form.park.trim()) {
      setError("Park is required.");
      return;
    }
    if (form.starts_at && form.ends_at && form.starts_at > form.ends_at) {
      setError("The start date must be before the end date.");
      return;
    }
    setSaving(true);
    setError(null);
    try {
      const payload = buildPayload();
      if (isCreate) {
        await createPointOfInterest(payload);
      } else {
        await updatePointOfInterest((poi as PointOfInterestDetail).id, payload);
      }
      onSaved();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save point of interest");
    } finally {
      setSaving(false);
    }
  }

  async function handleDeactivate() {
    if (isCreate) return;
    if (
      !window.confirm(
        "Deactivate this point of interest? It will be hidden from the client map.",
      )
    )
      return;
    setSaving(true);
    setError(null);
    try {
      await updatePointOfInterest((poi as PointOfInterestDetail).id, { is_active: false });
      onSaved();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to deactivate point of interest");
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="modal-overlay" onClick={onClose} data-component-id="poi-edit-overlay">
      <div
        className="modal-content"
        onClick={(e) => e.stopPropagation()}
        data-component-id="poi-edit-modal"
      >
        <div className="modal-head">
          <div>
            <div className="modal-crumb">
              Points of Interest / {isCreate ? "New point of interest" : "Edit point of interest"}
            </div>
            <h2>{isCreate ? "New point of interest" : form.name || "Edit point of interest"}</h2>
          </div>
          <div className="modal-actions">
            <button className="admin-btn-ghost" onClick={onClose} data-component-id="btn-poi-cancel">
              Cancel
            </button>
            <button
              className="admin-btn-primary"
              onClick={handleSave}
              disabled={saving || !form.name.trim() || !form.category.trim() || !form.park.trim()}
              data-component-id="btn-poi-save"
            >
              {saving ? "Saving…" : isCreate ? "Create point of interest" : "Save changes"}
            </button>
          </div>
        </div>

        <div className="modal-body">
          {error && <div className="error-banner">{error}</div>}

          {/* Details */}
          <section className="admin-form-card">
            <h3 className="admin-form-card-title">Point of interest details</h3>
            <div className="admin-form-row">
              <div className="admin-form-group">
                <label>Name</label>
                <input
                  className="admin-form-input"
                  type="text"
                  value={form.name}
                  onChange={(e) => update("name", e.target.value)}
                  data-component-id="inp-poi-name"
                />
              </div>
              <div className="admin-form-group">
                <label>Category</label>
                <input
                  className="admin-form-input"
                  type="text"
                  placeholder="e.g. viewpoint, ranger_post, event"
                  value={form.category}
                  onChange={(e) => update("category", e.target.value)}
                  data-component-id="inp-poi-category"
                />
              </div>
            </div>
            <div className="admin-form-row">
              <div className="admin-form-group">
                <label>Park</label>
                <input
                  className="admin-form-input"
                  type="text"
                  value={form.park}
                  onChange={(e) => update("park", e.target.value)}
                  data-component-id="inp-poi-park"
                />
              </div>
            </div>
            <div className="admin-form-row">
              <div className="admin-form-group full">
                <label>Description</label>
                <textarea
                  className="admin-form-textarea"
                  value={form.description}
                  onChange={(e) => update("description", e.target.value)}
                  data-component-id="inp-poi-description"
                />
              </div>
            </div>
            <div className="admin-form-row">
              <div className="admin-form-group">
                <label>Latitude</label>
                <input
                  className="admin-form-input"
                  type="text"
                  inputMode="decimal"
                  value={form.location_lat}
                  placeholder="e.g. -0.1957"
                  onChange={(e) => update("location_lat", e.target.value)}
                  data-component-id="inp-poi-lat"
                />
              </div>
              <div className="admin-form-group">
                <label>Longitude</label>
                <input
                  className="admin-form-input"
                  type="text"
                  inputMode="decimal"
                  value={form.location_lng}
                  placeholder="e.g. 29.8916"
                  onChange={(e) => update("location_lng", e.target.value)}
                  data-component-id="inp-poi-lng"
                />
              </div>
            </div>
          </section>

          <section className="admin-form-card">
            <h3 className="admin-form-card-title">Structured map data</h3>
            <p className="admin-form-hint">Use approved vocabulary so map tools can show a safe, moderated approximate location.</p>
            <div className="admin-form-row">
              <SelectField label="Thing kind" value={form.thing_kind} onChange={(value) => update("thing_kind", value)} options={["place", "wildlife", "event", "observation"]} />
              <SelectField label="Category" value={form.category_slug} onChange={(value) => update("category_slug", value)} options={["", "viewpoint", "waterhole", "ranger_post", "picnic_site", "lodge", "camp", "route", "event"]} />
            </div>
            <div className="admin-form-row">
              <div className="admin-form-group"><label>Species slugs</label><input className="admin-form-input" value={form.species_slugs} onChange={(e) => update("species_slugs", e.target.value)} placeholder="lion, african-elephant" /></div>
              <div className="admin-form-group"><label>Tags</label><input className="admin-form-input" value={form.tags} onChange={(e) => update("tags", e.target.value)} placeholder="big_five, conservation" /></div>
            </div>
            <div className="admin-form-row">
              <SelectField label="Provenance" value={form.provenance} onChange={(value) => update("provenance", value)} options={["operator", "guide", "client", "imported", "inferred"]} />
              <SelectField label="Location precision" value={form.location_precision} onChange={(value) => update("location_precision", value)} options={["exact", "approximate", "area", "withheld"]} />
            </div>
            <div className="admin-form-row">
              <div className="admin-form-group"><label>Observed at</label><input className="admin-form-input" type="datetime-local" value={form.observed_at} onChange={(e) => update("observed_at", e.target.value)} /></div>
              <div className="admin-form-group"><label>Safety radius (m)</label><input className="admin-form-input" type="number" min="0" value={form.safety_radius_m} onChange={(e) => update("safety_radius_m", e.target.value)} /></div>
              <SelectField label="Moderation" value={form.moderation_status} onChange={(value) => update("moderation_status", value)} options={["draft", "pending", "approved", "rejected", "archived"]} />
            </div>
          </section>

          {/* Dated event window */}
          <section className="admin-form-card">
            <h3 className="admin-form-card-title">Event window (optional)</h3>
            <p className="admin-form-hint">
              Leave both dates blank for a permanent point of interest that's always shown on
              the map. Set a start and/or end date for a seasonal or one-off event — the
              client map only shows it while the current date falls inside this window.
            </p>
            <div className="admin-form-row">
              <div className="admin-form-group">
                <label>Starts at</label>
                <input
                  className="admin-form-input"
                  type="datetime-local"
                  value={form.starts_at}
                  onChange={(e) => update("starts_at", e.target.value)}
                  data-component-id="inp-poi-starts-at"
                />
              </div>
              <div className="admin-form-group">
                <label>Ends at</label>
                <input
                  className="admin-form-input"
                  type="datetime-local"
                  value={form.ends_at}
                  onChange={(e) => update("ends_at", e.target.value)}
                  data-component-id="inp-poi-ends-at"
                />
              </div>
            </div>
          </section>

          {/* Photos — only for an existing point of interest (needs an id to
              attach to). kinds includes "gallery" alongside "hero" (not just
              "hero" alone) since a POI is a map pin a client taps into for
              more detail, same rationale as package/lodge photos. */}
          {!isCreate && (
            <section className="admin-form-card">
              <h3 className="admin-form-card-title">Photos</h3>
              <p className="admin-form-hint">
                Add a hero image (shown on the catalogue card and client map) and gallery
                photos. Upload a file from your device, or paste an image URL if it's
                already hosted elsewhere.
              </p>
              <MediaPicker
                entityType="point_of_interest"
                entityId={poi.id}
                usages={["poi_primary", "poi_gallery"]}
                addLabel="Add photo"
              />
            </section>
          )}

          {/* Danger zone — only for an existing point of interest. */}
          {!isCreate && (
            <section className="admin-form-card danger-zone">
              <h3 className="admin-form-card-title">Danger zone</h3>
              <p className="admin-form-hint">
                Deactivating hides this point of interest from the client map but keeps its
                record for reference.
              </p>
              <div className="danger-actions">
                <button
                  className="admin-btn-danger"
                  onClick={handleDeactivate}
                  disabled={saving}
                  data-component-id="btn-poi-deactivate"
                >
                  Deactivate point of interest
                </button>
              </div>
            </section>
          )}
        </div>
      </div>
    </div>
  );
}

function SelectField({ label, value, onChange, options }: { label: string; value: string; onChange: (value: string) => void; options: string[] }) {
  return (
    <div className="admin-form-group">
      <label>{label}</label>
      <select className="admin-form-input" value={value} onChange={(e) => onChange(e.target.value)}>
        {options.map((option) => <option key={option || "empty"} value={option}>{option || "— None —"}</option>)}
      </select>
    </div>
  );
}
