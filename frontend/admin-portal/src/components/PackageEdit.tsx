/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Package create/edit modal. `packageId === null` means create mode (POST),
 * otherwise the existing package is loaded (GET) and PUT on save. Covers the
 * mockup's editable sections: basic info + pricing, includes/excludes, best
 * months (Jan–Dec checkboxes), assigned lodges (add/remove + nights), and
 * pre-departure checklist extras. The danger zone archives (is_active=false)
 * or soft-deletes an existing package.
 */

import { useCallback, useEffect, useState } from "react";

import {
  createPackage,
  deletePackage,
  fetchLodges,
  fetchPackage,
  fetchPackageItinerary,
  publishPackage,
  replacePackageItinerary,
  unpublishPackage,
  updatePackage,
  type LodgeItem,
  type PackageDetail,
  type PackageItineraryDay,
} from "../api";
import { MediaPicker } from "./MediaPicker";

/** Full month names (stored in `best_months`); checkboxes are labelled with the
 *  short form below. */
const MONTHS = [
  "January", "February", "March", "April", "May", "June",
  "July", "August", "September", "October", "November", "December",
];
const MONTH_ABBR = [
  "Jan", "Feb", "Mar", "Apr", "May", "Jun",
  "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
];

const TIERS = ["luxury", "mid-range", "budget"];

/** An assigned lodge in the editor. `lodge_id` + `nights` are sent as a
 *  `lodge_assignment`; `name` is carried only for display. `sort_order` is the
 *  array index, recomputed on save. */
interface AssignedLodge {
  lodge_id: string;
  name: string;
  nights: number;
}

interface FormState {
  name: string;
  tier: string;
  duration_days: number;
  parks: string;
  country: string;
  price_usd: number;
  price_basis: string;
  includes: string;
  excludes: string;
  best_months: string[];
  default_slots_per_month: number;
  extras: { key: string; label: string; required: boolean }[];
  lodges: AssignedLodge[];
}

function emptyForm(): FormState {
  return {
    name: "",
    tier: "mid-range",
    duration_days: 7,
    parks: "",
    country: "",
    price_usd: 0,
    price_basis: "per_person_sharing",
    includes: "",
    excludes: "",
    best_months: [],
    default_slots_per_month: 4,
    extras: [],
    lodges: [],
  };
}

function detailToForm(detail: PackageDetail): FormState {
  return {
    name: detail.name ?? "",
    tier: detail.tier ?? "mid-range",
    duration_days: detail.duration_days ?? 0,
    parks: (detail.parks ?? []).join(", "),
    country: detail.country ?? "",
    price_usd: detail.price_usd ?? 0,
    price_basis: detail.price_basis ?? "per_person_sharing",
    includes: (detail.includes ?? []).join("\n"),
    excludes: (detail.excludes ?? []).join("\n"),
    best_months: detail.best_months ?? [],
    default_slots_per_month: detail.default_slots_per_month ?? 4,
    extras: detail.pre_departure_checklist_extras ?? [],
    lodges: (detail.lodges ?? []).map((l) => ({
      lodge_id: l.id,
      name: l.name,
      nights: l.nights ?? 0,
    })),
  };
}

interface PackageEditProps {
  /** null = create mode; a string = edit that package. */
  packageId: string | null;
  onClose: () => void;
  onSaved: () => void;
}

export function PackageEdit({ packageId, onClose, onSaved }: PackageEditProps) {
  const isCreate = packageId === null;
  const [form, setForm] = useState<FormState>(emptyForm);
  const [loading, setLoading] = useState(!isCreate);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [itinerary, setItinerary] = useState<PackageItineraryDay[]>([]);
  const [itineraryStatus, setItineraryStatus] = useState<"needs_review" | "draft" | "published">("needs_review");
  const [itineraryRevision, setItineraryRevision] = useState<number | null>(null);

  // Lodge picker state: the full lodge list to choose from, plus the draft
  // selection (which lodge + how many nights) the admin is about to add.
  const [allLodges, setAllLodges] = useState<LodgeItem[]>([]);
  const [pickLodgeId, setPickLodgeId] = useState("");
  const [pickNights, setPickNights] = useState(1);

  // Load the existing package (edit mode) and the full lodge list for the
  // picker, in parallel.
  const load = useCallback(async () => {
    if (isCreate) {
      setLoading(false);
      try {
        setAllLodges(await fetchLodges(false));
      } catch {
        // picker stays empty — adding lodges just won't be available
      }
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const [detail, lodges, savedItinerary] = await Promise.all([
        fetchPackage(packageId as string),
        fetchLodges(false),
        fetchPackageItinerary(packageId as string),
      ]);
      setForm(detailToForm(detail));
      setAllLodges(lodges);
      setItinerary(savedItinerary.days);
      setItineraryStatus(savedItinerary.itinerary_status);
      setItineraryRevision(savedItinerary.itinerary_revision);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load package");
    } finally {
      setLoading(false);
    }
  }, [isCreate, packageId]);

  useEffect(() => {
    load();
  }, [load]);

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

  function toggleMonth(month: string) {
    setForm((f) => ({
      ...f,
      best_months: f.best_months.includes(month)
        ? f.best_months.filter((m) => m !== month)
        : [...f.best_months, month],
    }));
  }

  function addLodge() {
    if (!pickLodgeId) return;
    const lodge = allLodges.find((l) => l.id === pickLodgeId);
    if (!lodge) return;
    if (form.lodges.some((l) => l.lodge_id === pickLodgeId)) return;
    setForm((f) => ({
      ...f,
      lodges: [...f.lodges, { lodge_id: lodge.id, name: lodge.name, nights: pickNights }],
    }));
    setPickLodgeId("");
    setPickNights(1);
  }

  function removeLodge(lodgeId: string) {
    setForm((f) => ({ ...f, lodges: f.lodges.filter((l) => l.lodge_id !== lodgeId) }));
  }

  function setLodgeNights(lodgeId: string, nights: number) {
    setForm((f) => ({
      ...f,
      lodges: f.lodges.map((l) => (l.lodge_id === lodgeId ? { ...l, nights } : l)),
    }));
  }

  function addItineraryDay() {
    setItinerary((days) => [
      ...days,
      {
        day_number: days.length + 1,
        headline: "",
        location: "",
        description: "",
        lodge_id: null,
        meals: [],
      },
    ]);
  }

  function updateItineraryDay(index: number, patch: Partial<PackageItineraryDay>) {
    setItinerary((days) => days.map((day, i) => (i === index ? { ...day, ...patch } : day)));
  }

  function removeItineraryDay(index: number) {
    setItinerary((days) => days.filter((_, i) => i !== index).map((day, i) => ({ ...day, day_number: i + 1 })));
  }

  function moveItineraryDay(index: number, direction: -1 | 1) {
    setItinerary((days) => {
      const target = index + direction;
      if (target < 0 || target >= days.length) return days;
      const next = [...days];
      [next[index], next[target]] = [next[target], next[index]];
      return next.map((day, i) => ({ ...day, day_number: i + 1 }));
    });
  }

  async function saveItinerary() {
    if (isCreate) return;
    setSaving(true);
    setError(null);
    try {
      const saved = await replacePackageItinerary(packageId as string, itinerary.map((day, index) => ({
        day_number: index + 1,
        headline: day.headline?.trim() || null,
        location: day.location?.trim() || null,
        description: day.description?.trim() || null,
        lodge_id: day.lodge_id || null,
        meals: day.meals ?? [],
      })));
      setItinerary(saved.days);
      setItineraryStatus(saved.itinerary_status);
      setItineraryRevision(saved.itinerary_revision);
      update("duration_days", saved.duration_days);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save itinerary");
    } finally {
      setSaving(false);
    }
  }

  async function changePublishState() {
    if (isCreate) return;
    setSaving(true);
    setError(null);
    try {
      const saved = itineraryStatus === "published"
        ? await unpublishPackage(packageId as string)
        : await publishPackage(packageId as string);
      setItineraryStatus(saved.itinerary_status);
      setItineraryRevision(saved.itinerary_revision);
      update("duration_days", saved.duration_days);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to change publication state");
    } finally {
      setSaving(false);
    }
  }

  function addExtra() {
    setForm((f) => ({
      ...f,
      extras: [...f.extras, { key: "", label: "", required: false }],
    }));
  }

  function updateExtra(index: number, patch: Partial<{ key: string; label: string; required: boolean }>) {
    setForm((f) => ({
      ...f,
      extras: f.extras.map((x, i) => (i === index ? { ...x, ...patch } : x)),
    }));
  }

  function removeExtra(index: number) {
    setForm((f) => ({ ...f, extras: f.extras.filter((_, i) => i !== index) }));
  }

  function buildPayload(): Record<string, unknown> {
    return {
      name: form.name.trim(),
      tier: form.tier,
      duration_days: Number(form.duration_days) || 0,
      parks: form.parks
        .split(",")
        .map((s) => s.trim())
        .filter(Boolean),
      country: form.country.trim() || null,
      price_usd: Number(form.price_usd) || 0,
      price_basis: form.price_basis,
      includes: form.includes
        .split("\n")
        .map((s) => s.trim())
        .filter(Boolean),
      excludes: form.excludes
        .split("\n")
        .map((s) => s.trim())
        .filter(Boolean),
      best_months: form.best_months,
      default_slots_per_month: Number(form.default_slots_per_month) || 0,
      pre_departure_checklist_extras: form.extras.filter((x) => x.key.trim() || x.label.trim()),
      lodge_assignments: form.lodges.map((l, i) => ({
        lodge_id: l.lodge_id,
        nights: Number(l.nights) || 0,
        sort_order: i,
      })),
    };
  }

  async function handleSave() {
    if (!form.name.trim()) {
      setError("Package name is required.");
      return;
    }
    setSaving(true);
    setError(null);
    try {
      const payload = buildPayload();
      if (isCreate) {
        await createPackage(payload);
      } else {
        await updatePackage(packageId as string, payload);
      }
      onSaved();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save package");
    } finally {
      setSaving(false);
    }
  }

  async function handleArchive() {
    if (isCreate) return;
    if (!window.confirm("Archive this package? It will be hidden from new sales.")) return;
    setSaving(true);
    setError(null);
    try {
      await updatePackage(packageId as string, { is_active: false });
      onSaved();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to archive package");
    } finally {
      setSaving(false);
    }
  }

  async function handleDelete() {
    if (isCreate) return;
    if (!window.confirm("Delete this package? This cannot be undone.")) return;
    setSaving(true);
    setError(null);
    try {
      await deletePackage(packageId as string);
      onSaved();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to delete package");
    } finally {
      setSaving(false);
    }
  }

  // Region guard: a package's `parks` field is the list of regions its
  // itinerary actually visits. Lodges outside those regions are hidden from
  // the picker by default so an admin can't accidentally assign a client to
  // a lodge in a region they won't travel to (the server enforces the same
  // rule on save — see `_validate_lodge_assignments` in fast_api_app.py).
  // If the package has no parks set yet, there is nothing to filter against
  // and every lodge remains selectable.
  const packageParks = form.parks
    .split(",")
    .map((s) => s.trim())
    .filter(Boolean);
  const notYetAdded = allLodges.filter(
    (l) => !form.lodges.some((al) => al.lodge_id === l.id),
  );
  const availableToAdd =
    packageParks.length === 0
      ? notYetAdded
      : notYetAdded.filter((l) => packageParks.includes(l.park));
  const outOfRegionCount = notYetAdded.length - availableToAdd.length;
  const mismatchedAssigned = form.lodges.filter((assigned) => {
    if (packageParks.length === 0) return false;
    const lodge = allLodges.find((l) => l.id === assigned.lodge_id);
    return lodge != null && !packageParks.includes(lodge.park);
  });

  return (
    <div className="modal-overlay" onClick={onClose} data-component-id="pkg-edit-overlay">
      <div
        className="modal-content"
        onClick={(e) => e.stopPropagation()}
        data-component-id="pkg-edit-modal"
      >
        <div className="modal-head">
          <div>
            <div className="modal-crumb">Packages / {isCreate ? "New package" : "Edit package"}</div>
            <h2>{isCreate ? "New package" : form.name || "Edit package"}</h2>
          </div>
          <div className="modal-actions">
            <button className="admin-btn-ghost" onClick={onClose} data-component-id="btn-pkg-cancel">
              Cancel
            </button>
            <button
              className="admin-btn-primary"
              onClick={handleSave}
              disabled={saving || loading || !form.name.trim()}
              data-component-id="btn-pkg-save"
            >
              {saving ? "Saving…" : isCreate ? "Create package" : "Save changes"}
            </button>
          </div>
        </div>

        <div className="modal-body">
          {error && <div className="error-banner">{error}</div>}

          {loading ? (
            <div className="loading">Loading package…</div>
          ) : (
            <>
              {/* Basic info + pricing */}
              <section className="admin-form-card">
                <h3 className="admin-form-card-title">Basic info</h3>
                <div className="admin-form-row">
                  <div className="admin-form-group full">
                    <label>Package name</label>
                    <input
                      className="admin-form-input"
                      type="text"
                      value={form.name}
                      onChange={(e) => update("name", e.target.value)}
                      data-component-id="inp-pkg-name"
                    />
                  </div>
                </div>
                <div className="admin-form-row">
                  <div className="admin-form-group">
                    <label>Tier</label>
                    <select
                      className="admin-form-select"
                      value={form.tier}
                      onChange={(e) => update("tier", e.target.value)}
                      data-component-id="inp-pkg-tier"
                    >
                      {TIERS.map((t) => (
                        <option key={t} value={t}>
                          {t}
                        </option>
                      ))}
                    </select>
                  </div>
                  <div className="admin-form-group">
                    <label>Duration (days)</label>
                    <input
                      className="admin-form-input"
                      type="number"
                      value={isCreate ? form.duration_days : itinerary.length}
                      disabled={!isCreate}
                      onChange={(e) => update("duration_days", Number(e.target.value))}
                      data-component-id="inp-pkg-duration"
                    />
                    {!isCreate && <p className="admin-form-hint">Derived from the authored day list.</p>}
                  </div>
                </div>
                <div className="admin-form-row">
                  <div className="admin-form-group full">
                    <label>Parks (comma-separated)</label>
                    <input
                      className="admin-form-input"
                      type="text"
                      value={form.parks}
                      placeholder="Serengeti, Ngorongoro, …"
                      onChange={(e) => update("parks", e.target.value)}
                      data-component-id="inp-pkg-parks"
                    />
                  </div>
                </div>
                <div className="admin-form-row">
                  <div className="admin-form-group full">
                    <label>Country</label>
                    <input
                      className="admin-form-input"
                      type="text"
                      value={form.country}
                      placeholder="e.g. Tanzania, Kenya, Uganda, Rwanda"
                      onChange={(e) => update("country", e.target.value)}
                      data-component-id="inp-pkg-country"
                    />
                    <p className="admin-form-hint">
                      Which country this package's parks are in. Left blank, the
                      backend fills this in automatically from the parks list
                      above where it recognizes them.
                    </p>
                  </div>
                </div>
                <div className="admin-form-row">
                  <div className="admin-form-group">
                    <label>Price (USD)</label>
                    <input
                      className="admin-form-input"
                      type="number"
                      min={0}
                      value={form.price_usd}
                      onChange={(e) => update("price_usd", Number(e.target.value))}
                      data-component-id="inp-pkg-price"
                    />
                  </div>
                  <div className="admin-form-group">
                    <label>Price basis</label>
                    <input
                      className="admin-form-input"
                      type="text"
                      value={form.price_basis}
                      onChange={(e) => update("price_basis", e.target.value)}
                      data-component-id="inp-pkg-price-basis"
                    />
                  </div>
                </div>
              </section>

              {/* Includes / excludes */}
              <section className="admin-form-card">
                <h3 className="admin-form-card-title">Includes &amp; excludes</h3>
                <div className="admin-form-row">
                  <div className="admin-form-group">
                    <label>Includes (one per line)</label>
                    <textarea
                      className="admin-form-textarea"
                      value={form.includes}
                      onChange={(e) => update("includes", e.target.value)}
                      data-component-id="inp-pkg-includes"
                    />
                  </div>
                  <div className="admin-form-group">
                    <label>Excludes (one per line)</label>
                    <textarea
                      className="admin-form-textarea"
                      value={form.excludes}
                      onChange={(e) => update("excludes", e.target.value)}
                      data-component-id="inp-pkg-excludes"
                    />
                  </div>
                </div>
              </section>

              {/* Best months */}
              <section className="admin-form-card">
                <h3 className="admin-form-card-title">Best months</h3>
                <div className="month-checkboxes">
                  {MONTHS.map((month, i) => (
                    <label
                      key={month}
                      className={`month-checkbox${form.best_months.includes(month) ? " on" : ""}`}
                    >
                      <input
                        type="checkbox"
                        checked={form.best_months.includes(month)}
                        onChange={() => toggleMonth(month)}
                        data-component-id={`inp-pkg-month-${MONTH_ABBR[i].toLowerCase()}`}
                      />
                      {MONTH_ABBR[i]}
                    </label>
                  ))}
                </div>
              </section>

              {/* Exact authored day list */}
              {!isCreate && (
                <section className="admin-form-card" data-component-id="pkg-itinerary-editor">
                  <div className="itinerary-editor-head">
                    <div>
                      <h3 className="admin-form-card-title">Day-by-day itinerary</h3>
                      <p className="admin-form-hint">Zuri will use these exact days. It cannot add, fill, or change the program.</p>
                    </div>
                    <span className={`itinerary-status ${itineraryStatus}`}>{itineraryStatus === "needs_review" ? "Needs review" : itineraryStatus}</span>
                  </div>
                  {itineraryStatus === "needs_review" && (
                    <div className="warning-banner">Legacy package: lodge summaries remain readable, but it cannot enter new matching or proposals until every day is authored and published.</div>
                  )}
                  {itinerary.map((day, index) => (
                    <div className="itinerary-day" key={day.id ?? index}>
                      <strong>Day {index + 1}</strong>
                      <input className="admin-form-input" placeholder="Headline" value={day.headline ?? ""} onChange={(e) => updateItineraryDay(index, { headline: e.target.value })} />
                      <input className="admin-form-input" placeholder="Location" value={day.location ?? ""} onChange={(e) => updateItineraryDay(index, { location: e.target.value })} />
                      <select className="admin-form-select" value={day.lodge_id ?? ""} onChange={(e) => updateItineraryDay(index, { lodge_id: e.target.value || null })}>
                        <option value="">No overnight lodge</option>
                        {allLodges.map((lodge) => <option key={lodge.id} value={lodge.id}>{lodge.name} · {lodge.park}</option>)}
                      </select>
                      <textarea className="admin-form-textarea" placeholder="Operator-authored day description" value={day.description ?? ""} onChange={(e) => updateItineraryDay(index, { description: e.target.value })} />
                      <div className="itinerary-day-actions">
                        <button className="admin-btn-ghost" onClick={() => moveItineraryDay(index, -1)} disabled={index === 0} aria-label={`Move day ${index + 1} earlier`}>↑</button>
                        <button className="admin-btn-ghost" onClick={() => moveItineraryDay(index, 1)} disabled={index === itinerary.length - 1} aria-label={`Move day ${index + 1} later`}>↓</button>
                        <button className="icon-btn-danger" onClick={() => removeItineraryDay(index)} aria-label={`Remove day ${index + 1}`}>✕</button>
                      </div>
                    </div>
                  ))}
                  <div className="danger-actions">
                    <button className="admin-btn-ghost" onClick={addItineraryDay}>+ Add day</button>
                    <button className="admin-btn-primary" onClick={saveItinerary} disabled={saving}>Save days</button>
                    <button className="admin-btn-ghost" onClick={changePublishState} disabled={saving || itinerary.length === 0}>
                      {itineraryStatus === "published" ? "Unpublish" : "Publish itinerary"}
                    </button>
                  </div>
                  {itineraryRevision != null && <p className="admin-form-hint">Published revision {itineraryRevision}.</p>}
                  {itineraryStatus !== "published" && itinerary.length === 0 && <p className="admin-form-hint">Publishing is blocked until you author at least one consecutive day.</p>}
                </section>
              )}

              {/* Lodges */}
              <section className="admin-form-card">
                <h3 className="admin-form-card-title">Lodges in this package</h3>
                {form.lodges.length === 0 && (
                  <p className="admin-form-hint">No lodges assigned yet.</p>
                )}
                {mismatchedAssigned.length > 0 && (
                  <div className="warning-banner" data-component-id="pkg-lodge-region-warning">
                    {mismatchedAssigned.length === 1 ? "This lodge is" : "These lodges are"}{" "}
                    outside the package's regions ({packageParks.join(", ")}) — clients would be
                    routed to a park they don't visit:{" "}
                    {mismatchedAssigned.map((l) => l.name).join(", ")}. Remove{" "}
                    {mismatchedAssigned.length === 1 ? "it" : "them"} or add its region to
                    "Parks" above.
                  </div>
                )}
                {form.lodges.map((lodge, i) => (
                  <div className="lodge-assign-row" key={lodge.lodge_id}>
                    <span className="lodge-assign-order">{i + 1}</span>
                    <span className="lodge-assign-name">{lodge.name}</span>
                    <label className="lodge-assign-nights">
                      nights
                      <input
                        type="number"
                        min={0}
                        value={lodge.nights}
                        onChange={(e) => setLodgeNights(lodge.lodge_id, Number(e.target.value))}
                        data-component-id={`inp-pkg-lodge-nights-${lodge.lodge_id}`}
                      />
                    </label>
                    <button
                      className="icon-btn-danger"
                      onClick={() => removeLodge(lodge.lodge_id)}
                      aria-label={`Remove ${lodge.name}`}
                      data-component-id={`btn-pkg-lodge-remove-${lodge.lodge_id}`}
                    >
                      ✕
                    </button>
                  </div>
                ))}
                <div className="lodge-picker">
                  <select
                    className="admin-form-select"
                    value={pickLodgeId}
                    onChange={(e) => setPickLodgeId(e.target.value)}
                    data-component-id="inp-pkg-lodge-pick"
                  >
                    <option value="">Select a lodge…</option>
                    {availableToAdd.map((l) => (
                      <option key={l.id} value={l.id}>
                        {l.name} · {l.park}
                      </option>
                    ))}
                  </select>
                  <label className="lodge-picker-nights">
                    nights
                    <input
                      type="number"
                      min={1}
                      value={pickNights}
                      onChange={(e) => setPickNights(Number(e.target.value))}
                      data-component-id="inp-pkg-lodge-pick-nights"
                    />
                  </label>
                  <button
                    className="admin-btn-ghost"
                    onClick={addLodge}
                    disabled={!pickLodgeId}
                    data-component-id="btn-pkg-lodge-add"
                  >
                    + Add lodge
                  </button>
                </div>
                {packageParks.length === 0 ? (
                  <p className="admin-form-hint">
                    Set "Parks" above to restrict this list to lodges in the package's regions.
                  </p>
                ) : outOfRegionCount > 0 ? (
                  <p className="admin-form-hint">
                    {outOfRegionCount} lodge{outOfRegionCount === 1 ? "" : "s"} outside this
                    package's regions ({packageParks.join(", ")}) {outOfRegionCount === 1 ? "is" : "are"}{" "}
                    hidden from this list.
                  </p>
                ) : null}
              </section>

              {/* Photos — only for an existing package (needs an id to attach to). */}
              {!isCreate && (
                <section className="admin-form-card">
                  <h3 className="admin-form-card-title">Photos</h3>
                  <p className="admin-form-hint">
                    Add a hero image (shown on the catalogue card and proposal) and
                    gallery thumbnails. Upload a file from your device, or paste an image
                    URL if it's already hosted elsewhere.
                  </p>
                  <MediaPicker
                    entityType="package"
                    entityId={packageId as string}
                    usages={["package_hero", "package_cover", "proposal_hero", "trip_brief_hero"]}
                    addLabel="Add photo"
                  />
                </section>
              )}

              {/* Pre-departure extras */}
              <section className="admin-form-card">
                <h3 className="admin-form-card-title">Pre-departure checklist extras</h3>
                {form.extras.length === 0 && (
                  <p className="admin-form-hint">No extra checklist items for this package.</p>
                )}
                {form.extras.map((extra, i) => (
                  <div className="extra-row" key={i}>
                    <input
                      className="admin-form-input"
                      type="text"
                      placeholder="key"
                      value={extra.key}
                      onChange={(e) => updateExtra(i, { key: e.target.value })}
                      data-component-id={`inp-pkg-extra-key-${i}`}
                    />
                    <input
                      className="admin-form-input"
                      type="text"
                      placeholder="label"
                      value={extra.label}
                      onChange={(e) => updateExtra(i, { label: e.target.value })}
                      data-component-id={`inp-pkg-extra-label-${i}`}
                    />
                    <label className="extra-required">
                      <input
                        type="checkbox"
                        checked={extra.required}
                        onChange={(e) => updateExtra(i, { required: e.target.checked })}
                        data-component-id={`inp-pkg-extra-required-${i}`}
                      />
                      required
                    </label>
                    <button
                      className="icon-btn-danger"
                      onClick={() => removeExtra(i)}
                      aria-label="Remove extra"
                      data-component-id={`btn-pkg-extra-remove-${i}`}
                    >
                      ✕
                    </button>
                  </div>
                ))}
                <button
                  className="admin-btn-ghost"
                  onClick={addExtra}
                  data-component-id="btn-pkg-extra-add"
                >
                  + Add item
                </button>
              </section>

              {/* Danger zone — only for an existing package. */}
              {!isCreate && (
                <section className="admin-form-card danger-zone">
                  <h3 className="admin-form-card-title">Danger zone</h3>
                  <p className="admin-form-hint">
                    Archiving hides this package from new sales but keeps past
                    bookings. Deleting is permanent.
                  </p>
                  <div className="danger-actions">
                    <button
                      className="admin-btn-ghost"
                      onClick={handleArchive}
                      disabled={saving}
                      data-component-id="btn-pkg-archive"
                    >
                      Archive package
                    </button>
                    <button
                      className="admin-btn-danger"
                      onClick={handleDelete}
                      disabled={saving}
                      data-component-id="btn-pkg-delete"
                    >
                      Delete
                    </button>
                  </div>
                </section>
              )}
            </>
          )}
        </div>
      </div>
    </div>
  );
}
