/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Lodge create/edit modal. `lodge === null` means create mode (POST); otherwise
 * the passed {@link LodgeDetail} is edited (PUT). Covers name, park,
 * description, nightly rate, capacity, and lat/lng. For an existing lodge a
 * month-by-month availability table is loaded from
 * `/api/admin/lodges/{id}/availability` and each row writes back via
 * `PUT /api/admin/lodges/{id}/availability/{month}` on blur (only when the
 * value changed). Availability editing is hidden in create mode — the lodge
 * must exist before it has slots to edit.
 */

import { useEffect, useState } from "react";

import {
  createLodge,
  fetchLodgeAvailability,
  setLodgeAvailability,
  updateLodge,
  type LodgeAvailability,
  type LodgeDetail,
} from "../api";
import { MediaPicker } from "./MediaPicker";

// 3-letter month codes the API expects, with display labels for the table.
const MONTH_ROWS: { code: string; label: string }[] = [
  { code: "jan", label: "January" },
  { code: "feb", label: "February" },
  { code: "mar", label: "March" },
  { code: "apr", label: "April" },
  { code: "may", label: "May" },
  { code: "jun", label: "June" },
  { code: "jul", label: "July" },
  { code: "aug", label: "August" },
  { code: "sep", label: "September" },
  { code: "oct", label: "October" },
  { code: "nov", label: "November" },
  { code: "dec", label: "December" },
];

const CURRENT_YEAR = new Date().getFullYear();

interface FormState {
  name: string;
  park: string;
  country: string;
  description: string;
  nightly_rate_usd: number;
  capacity: number;
  location_lat: string;
  location_lng: string;
  is_active: boolean;
}

function emptyForm(): FormState {
  return {
    name: "",
    park: "",
    country: "",
    description: "",
    nightly_rate_usd: 0,
    capacity: 20,
    location_lat: "",
    location_lng: "",
    is_active: true,
  };
}

function detailToForm(detail: LodgeDetail): FormState {
  return {
    name: detail.name ?? "",
    park: detail.park ?? "",
    country: detail.country ?? "",
    description: detail.description ?? "",
    nightly_rate_usd: detail.nightly_rate_usd ?? 0,
    capacity: detail.capacity ?? 0,
    location_lat: detail.location_lat != null ? String(detail.location_lat) : "",
    location_lng: detail.location_lng != null ? String(detail.location_lng) : "",
    is_active: detail.is_active ?? true,
  };
}

interface LodgeEditProps {
  /** null = create mode; otherwise the lodge to edit. */
  lodge: LodgeDetail | null;
  onClose: () => void;
  onSaved: () => void;
}

export function LodgeEdit({ lodge, onClose, onSaved }: LodgeEditProps) {
  const isCreate = lodge === null;
  const [form, setForm] = useState<FormState>(emptyForm);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Availability (edit mode only): editable months + the server baseline so we
  // only write a month when its value actually changed. The baseline is set
  // once from the server fetch and updated only after a successful write — it
  // must NOT follow local edits, or changes would never be detected on blur.
  const [availability, setAvailability] = useState<LodgeAvailability | null>(null);
  const [baselineMonths, setBaselineMonths] = useState<Record<string, number>>({});
  const [availLoading, setAvailLoading] = useState(false);
  const [availMsg, setAvailMsg] = useState<string | null>(null);

  useEffect(() => {
    if (lodge) setForm(detailToForm(lodge));
  }, [lodge]);

  // Load availability for an existing lodge.
  useEffect(() => {
    if (isCreate || !lodge) return;
    let cancelled = false;
    setAvailLoading(true);
    fetchLodgeAvailability(lodge.id, CURRENT_YEAR)
      .then((data) => {
        if (cancelled) return;
        setAvailability(data);
        setBaselineMonths({ ...data.months });
      })
      .catch((err) => {
        if (!cancelled)
          setError(err instanceof Error ? err.message : "Failed to load availability");
      })
      .finally(() => {
        if (!cancelled) setAvailLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [isCreate, lodge]);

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

  function setMonth(code: string, value: number) {
    setAvailability((a) =>
      a ? { months: { ...a.months, [code]: value } } : { months: { [code]: value } },
    );
  }

  // Write a month back on blur only if it differs from the server baseline.
  async function commitMonth(code: string) {
    if (isCreate || !lodge || !availability) return;
    const current = availability.months[code];
    const baseline = baselineMonths[code];
    if (current === baseline) return;
    setAvailMsg("Saving…");
    try {
      await setLodgeAvailability(lodge.id, code, current ?? 0);
      setBaselineMonths((b) => ({ ...b, [code]: current ?? 0 }));
      setAvailMsg("Saved");
      window.setTimeout(() => setAvailMsg(null), 1500);
    } catch (err) {
      setAvailMsg(null);
      setError(err instanceof Error ? err.message : "Failed to update availability");
    }
  }

  function buildPayload(): Record<string, unknown> {
    const lat = form.location_lat.trim() === "" ? null : Number(form.location_lat);
    const lng = form.location_lng.trim() === "" ? null : Number(form.location_lng);
    return {
      name: form.name.trim(),
      park: form.park.trim(),
      country: form.country.trim() || null,
      description: form.description.trim() || null,
      nightly_rate_usd: Number(form.nightly_rate_usd) || 0,
      capacity: Number(form.capacity) || 0,
      location_lat: Number.isFinite(lat as number) ? lat : null,
      location_lng: Number.isFinite(lng as number) ? lng : null,
    };
  }

  async function handleSave() {
    if (!form.name.trim()) {
      setError("Lodge name is required.");
      return;
    }
    if (!form.park.trim()) {
      setError("Park is required.");
      return;
    }
    setSaving(true);
    setError(null);
    try {
      const payload = buildPayload();
      if (isCreate) {
        await createLodge(payload);
      } else {
        await updateLodge((lodge as LodgeDetail).id, payload);
      }
      onSaved();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save lodge");
    } finally {
      setSaving(false);
    }
  }

  async function handleDeactivate() {
    if (isCreate) return;
    if (!window.confirm("Deactivate this lodge? It will be hidden from new packages.")) return;
    setSaving(true);
    setError(null);
    try {
      await updateLodge((lodge as LodgeDetail).id, { is_active: false });
      onSaved();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to deactivate lodge");
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="modal-overlay" onClick={onClose} data-component-id="lodge-edit-overlay">
      <div
        className="modal-content"
        onClick={(e) => e.stopPropagation()}
        data-component-id="lodge-edit-modal"
      >
        <div className="modal-head">
          <div>
            <div className="modal-crumb">Lodges / {isCreate ? "New lodge" : "Edit lodge"}</div>
            <h2>{isCreate ? "New lodge" : form.name || "Edit lodge"}</h2>
          </div>
          <div className="modal-actions">
            <button className="admin-btn-ghost" onClick={onClose} data-component-id="btn-lodge-cancel">
              Cancel
            </button>
            <button
              className="admin-btn-primary"
              onClick={handleSave}
              disabled={saving || !form.name.trim() || !form.park.trim()}
              data-component-id="btn-lodge-save"
            >
              {saving ? "Saving…" : isCreate ? "Create lodge" : "Save changes"}
            </button>
          </div>
        </div>

        <div className="modal-body">
          {error && <div className="error-banner">{error}</div>}

          {/* Details */}
          <section className="admin-form-card">
            <h3 className="admin-form-card-title">Lodge details</h3>
            <div className="admin-form-row">
              <div className="admin-form-group">
                <label>Lodge name</label>
                <input
                  className="admin-form-input"
                  type="text"
                  value={form.name}
                  onChange={(e) => update("name", e.target.value)}
                  data-component-id="inp-lodge-name"
                />
              </div>
              <div className="admin-form-group">
                <label>Park</label>
                <input
                  className="admin-form-input"
                  type="text"
                  value={form.park}
                  onChange={(e) => update("park", e.target.value)}
                  data-component-id="inp-lodge-park"
                />
              </div>
            </div>
            <div className="admin-form-row">
              <div className="admin-form-group">
                <label>Country</label>
                <input
                  className="admin-form-input"
                  type="text"
                  value={form.country}
                  placeholder="e.g. Tanzania, Kenya, Uganda, Rwanda"
                  onChange={(e) => update("country", e.target.value)}
                  data-component-id="inp-lodge-country"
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
                  data-component-id="inp-lodge-description"
                />
              </div>
            </div>
            <div className="admin-form-row">
              <div className="admin-form-group">
                <label>Nightly rate (USD)</label>
                <input
                  className="admin-form-input"
                  type="number"
                  min={0}
                  value={form.nightly_rate_usd}
                  onChange={(e) => update("nightly_rate_usd", Number(e.target.value))}
                  data-component-id="inp-lodge-rate"
                />
              </div>
              <div className="admin-form-group">
                <label>Capacity (guests)</label>
                <input
                  className="admin-form-input"
                  type="number"
                  min={0}
                  value={form.capacity}
                  onChange={(e) => update("capacity", Number(e.target.value))}
                  data-component-id="inp-lodge-capacity"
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
                  placeholder="e.g. -1.2345"
                  onChange={(e) => update("location_lat", e.target.value)}
                  data-component-id="inp-lodge-lat"
                />
              </div>
              <div className="admin-form-group">
                <label>Longitude</label>
                <input
                  className="admin-form-input"
                  type="text"
                  inputMode="decimal"
                  value={form.location_lng}
                  placeholder="e.g. 29.8765"
                  onChange={(e) => update("location_lng", e.target.value)}
                  data-component-id="inp-lodge-lng"
                />
              </div>
            </div>
          </section>

          {/* Photos — only for an existing lodge (needs an id to attach to). */}
          {!isCreate && (
            <section className="admin-form-card">
              <h3 className="admin-form-card-title">Photos</h3>
              <p className="admin-form-hint">
                Add lodge photos (a hero image plus gallery thumbnails). Upload a file from
                your device, or paste an image URL if it's already hosted elsewhere.
              </p>
              <MediaPicker
                entityType="lodge"
                entityId={(lodge as LodgeDetail).id}
                usages={["lodge_hero", "proposal_hero", "trip_brief_hero"]}
                addLabel="Add photo"
              />
            </section>
          )}

          {/* Availability — only for an existing lodge. */}
          {isCreate ? (
            <section className="admin-form-card">
              <h3 className="admin-form-card-title">Availability</h3>
              <p className="admin-form-hint">
                Save the lodge first, then edit its monthly availability.
              </p>
            </section>
          ) : (
            <section className="admin-form-card">
              <div className="availability-head">
                <h3 className="admin-form-card-title">Availability ({CURRENT_YEAR})</h3>
                {availMsg && <span className="availability-msg">{availMsg}</span>}
              </div>
              {availLoading ? (
                <div className="loading">Loading availability…</div>
              ) : (
                <table className="availability-grid">
                  <thead>
                    <tr>
                      <th>Month</th>
                      <th>Available slots</th>
                    </tr>
                  </thead>
                  <tbody>
                    {MONTH_ROWS.map((row) => (
                      <tr key={row.code}>
                        <td>{row.label}</td>
                        <td>
                          <input
                            className="admin-form-input availability-input"
                            type="number"
                            min={0}
                            value={availability?.months[row.code] ?? 0}
                            onChange={(e) => setMonth(row.code, Number(e.target.value))}
                            onBlur={() => commitMonth(row.code)}
                            data-component-id={`inp-avail-${row.code}`}
                          />
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </section>
          )}

          {/* Danger zone — only for an existing lodge. */}
          {!isCreate && (
            <section className="admin-form-card danger-zone">
              <h3 className="admin-form-card-title">Danger zone</h3>
              <p className="admin-form-hint">
                Deactivating hides this lodge from new packages but keeps it on
                existing itineraries.
              </p>
              <div className="danger-actions">
                <button
                  className="admin-btn-danger"
                  onClick={handleDeactivate}
                  disabled={saving}
                  data-component-id="btn-lodge-deactivate"
                >
                  Deactivate lodge
                </button>
              </div>
            </section>
          )}
        </div>
      </div>
    </div>
  );
}
