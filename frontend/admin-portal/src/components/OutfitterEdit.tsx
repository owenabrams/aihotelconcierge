/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Outfitter (company) create/edit modal, super-admin only. `company === null`
 * means create mode (POST `/api/admin/companies`, requires `name` + `slug`);
 * otherwise the passed {@link AdminCompany} is edited (PUT
 * `/api/admin/companies/{id}`). Covers brand identity, brand colour (reuses
 * {@link CompanySettings}'s preset swatches + hex input + live preview
 * pattern), Jitsi video-call config, and an active/inactive toggle — there is
 * no delete route, so deactivating is how an outfitter is retired. Mirrors
 * {@link PointOfInterestEdit}'s modal structure.
 */

import { useEffect, useState } from "react";

import { createCompany, updateCompany, type AdminCompany } from "../api";
import { MediaPicker } from "./MediaPicker";

/** Brand-colour presets — same set as {@link CompanySettings}. */
const COLOR_PRESETS: string[] = [
  "#4A235A",
  "#C2653D",
  "#C08A2D",
  "#2E4229",
  "#1A1A2E",
  "#7A1F5C",
];

interface FormState {
  name: string;
  slug: string;
  brand_color: string;
  support_email: string;
  sender_email: string;
  booking_url: string;
  is_active: boolean;
  jitsi_enabled: boolean;
  jitsi_domain: string;
  jitsi_room_prefix: string;
}

function emptyForm(): FormState {
  return {
    name: "",
    slug: "",
    brand_color: "",
    support_email: "",
    sender_email: "",
    booking_url: "",
    is_active: true,
    jitsi_enabled: false,
    jitsi_domain: "",
    jitsi_room_prefix: "",
  };
}

function companyToForm(c: AdminCompany): FormState {
  return {
    name: c.name ?? "",
    slug: c.slug ?? "",
    brand_color: c.brand_color ?? "",
    support_email: c.support_email ?? "",
    sender_email: c.sender_email ?? "",
    booking_url: c.booking_url ?? "",
    is_active: c.is_active,
    jitsi_enabled: c.jitsi_enabled ?? false,
    jitsi_domain: c.jitsi_domain ?? "",
    jitsi_room_prefix: c.jitsi_room_prefix ?? "",
  };
}

// Derive a URL-safe slug suggestion from the outfitter name (create mode
// only — never auto-overwrites a slug the operator has already touched).
function slugify(name: string): string {
  return name
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "");
}

interface OutfitterEditProps {
  /** null = create mode; otherwise the outfitter to edit. */
  company: AdminCompany | null;
  onClose: () => void;
  onSaved: () => void;
}

export function OutfitterEdit({ company, onClose, onSaved }: OutfitterEditProps) {
  const isCreate = company === null;
  const [form, setForm] = useState<FormState>(emptyForm);
  const [slugTouched, setSlugTouched] = useState(!isCreate);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (company) setForm(companyToForm(company));
  }, [company]);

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

  function handleNameChange(value: string) {
    update("name", value);
    if (isCreate && !slugTouched) {
      update("slug", slugify(value));
    }
  }

  function handleSlugChange(value: string) {
    setSlugTouched(true);
    update("slug", value);
  }

  function handleColorHex(value: string) {
    let v = value.trim();
    if (v && !v.startsWith("#")) v = `#${v}`;
    v = v.toUpperCase();
    update("brand_color", v);
  }

  function buildPayload(): Record<string, unknown> {
    return {
      name: form.name.trim(),
      slug: form.slug.trim(),
      brand_color: form.brand_color.trim() || null,
      support_email: form.support_email.trim() || null,
      sender_email: form.sender_email.trim() || null,
      booking_url: form.booking_url.trim() || null,
      is_active: form.is_active,
      jitsi_enabled: form.jitsi_enabled,
      jitsi_domain: form.jitsi_domain.trim() || null,
      jitsi_room_prefix: form.jitsi_room_prefix.trim() || null,
    };
  }

  async function handleSave() {
    if (!form.name.trim()) {
      setError("Outfitter name is required.");
      return;
    }
    if (!form.slug.trim()) {
      setError("Slug is required.");
      return;
    }
    setSaving(true);
    setError(null);
    try {
      const payload = buildPayload();
      if (isCreate) {
        await createCompany(payload);
      } else {
        // slug is immutable-in-practice here — still send it, the backend
        // accepts a partial update either way.
        await updateCompany((company as AdminCompany).id, payload);
      }
      onSaved();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save outfitter");
    } finally {
      setSaving(false);
    }
  }

  async function handleDeactivate() {
    if (isCreate) return;
    if (
      !window.confirm(
        "Deactivate this outfitter? Its staff will lose admin access and it will drop off the public outfitter list.",
      )
    )
      return;
    setSaving(true);
    setError(null);
    try {
      await updateCompany((company as AdminCompany).id, { is_active: false });
      onSaved();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to deactivate outfitter");
    } finally {
      setSaving(false);
    }
  }

  const previewColor = form.brand_color.trim() || "#4A235A";

  return (
    <div className="modal-overlay" onClick={onClose} data-component-id="outfitter-edit-overlay">
      <div
        className="modal-content"
        onClick={(e) => e.stopPropagation()}
        data-component-id="outfitter-edit-modal"
      >
        <div className="modal-head">
          <div>
            <div className="modal-crumb">
              Outfitters / {isCreate ? "New outfitter" : "Edit outfitter"}
            </div>
            <h2>{isCreate ? "New outfitter" : form.name || "Edit outfitter"}</h2>
          </div>
          <div className="modal-actions">
            <button
              className="admin-btn-ghost"
              onClick={onClose}
              data-component-id="btn-outfitter-cancel"
            >
              Cancel
            </button>
            <button
              className="admin-btn-primary"
              onClick={handleSave}
              disabled={saving || !form.name.trim() || !form.slug.trim()}
              data-component-id="btn-outfitter-save"
            >
              {saving ? "Saving…" : isCreate ? "Create outfitter" : "Save changes"}
            </button>
          </div>
        </div>

        <div className="modal-body">
          {error && <div className="error-banner">{error}</div>}

          {/* Details */}
          <section className="admin-form-card">
            <h3 className="admin-form-card-title">Outfitter details</h3>
            <div className="admin-form-row">
              <div className="admin-form-group">
                <label>Name</label>
                <input
                  className="admin-form-input"
                  type="text"
                  value={form.name}
                  onChange={(e) => handleNameChange(e.target.value)}
                  data-component-id="inp-outfitter-name"
                />
              </div>
              <div className="admin-form-group">
                <label>Slug</label>
                <input
                  className="admin-form-input"
                  type="text"
                  placeholder="e.g. serengeti-trails"
                  value={form.slug}
                  onChange={(e) => handleSlugChange(e.target.value)}
                  disabled={!isCreate}
                  data-component-id="inp-outfitter-slug"
                />
              </div>
            </div>
            <div className="admin-form-row">
              <div className="admin-form-group">
                <label>Support email</label>
                <input
                  className="admin-form-input"
                  type="email"
                  placeholder="concierge@example.travel"
                  value={form.support_email}
                  onChange={(e) => update("support_email", e.target.value)}
                  data-component-id="inp-outfitter-support-email"
                />
              </div>
              <div className="admin-form-group">
                <label>Public booking URL</label>
                <input
                  className="admin-form-input"
                  type="text"
                  placeholder="example.wanderlust.app"
                  value={form.booking_url}
                  onChange={(e) => update("booking_url", e.target.value)}
                  data-component-id="inp-outfitter-booking-url"
                />
              </div>
            </div>
            <div className="admin-form-row">
              <div className="admin-form-group">
                <label>
                  Sending email{" "}
                  <span className="settings-field-hint">
                    "From" address for automated emails — must be on a
                    verified sending domain, otherwise the platform default is
                    used
                  </span>
                </label>
                <input
                  className="admin-form-input"
                  type="email"
                  placeholder="onboarding@yourdomain.com"
                  value={form.sender_email}
                  onChange={(e) => update("sender_email", e.target.value)}
                  data-component-id="inp-outfitter-sender-email"
                />
              </div>
            </div>
          </section>

          {/* Brand colour */}
          <section className="admin-form-card">
            <h3 className="admin-form-card-title">Brand colour</h3>
            <div className="color-grid">
              <div>
                <div className="swatches" role="radiogroup" aria-label="Brand colour presets">
                  {COLOR_PRESETS.map((hex) => (
                    <button
                      key={hex}
                      type="button"
                      className={`swatch${form.brand_color.toUpperCase() === hex ? " sel" : ""}`}
                      style={{ background: hex }}
                      onClick={() => update("brand_color", hex)}
                      aria-label={`Preset ${hex}`}
                      data-component-id={`outfitter-swatch-${hex.replace("#", "")}`}
                    >
                      <span className="swatch-chk" aria-hidden="true">✓</span>
                    </button>
                  ))}
                </div>
                <div className="color-picker">
                  <label htmlFor="outfitter-brand-hex">Hex</label>
                  <input
                    id="outfitter-brand-hex"
                    className="color-picker-input"
                    type="text"
                    value={form.brand_color}
                    onChange={(e) => handleColorHex(e.target.value)}
                    maxLength={7}
                    aria-label="Brand colour hex value"
                    data-component-id="inp-outfitter-brand-hex"
                  />
                </div>
              </div>
              <div
                className="color-preview"
                style={{ ["--live" as string]: previewColor } as React.CSSProperties}
                aria-live="polite"
              >
                <div className="color-preview-top">
                  <span className="color-preview-lbl">Live preview</span>
                  <span className="color-preview-hex">{previewColor.toUpperCase()}</span>
                </div>
                <div className="color-preview-card">
                  <div className="color-preview-bar" />
                  <div className="color-preview-cardbody">
                    <div className="color-preview-heading">{form.name || "New outfitter"}</div>
                    <div className="color-preview-sub">{form.slug || "slug"}</div>
                  </div>
                </div>
              </div>
            </div>
          </section>

          {/* Logo — only for an existing outfitter (needs an id to attach
              media to). Mirrors CompanySettings.tsx's own logo MediaPicker
              (same entityType="company", usages={["company_hero", "proposal_hero", "trip_brief_hero"]}) so a super-admin
              editing another outfitter from this modal can set/replace its
              logo without switching into that outfitter's own settings. */}
          {!isCreate && (
            <section className="admin-form-card">
              <h3 className="admin-form-card-title">Logo</h3>
              <p className="admin-form-hint">
                Shown on the outfitter picker and portal header. Upload a logo from your
                device, or paste an image URL if it's already hosted elsewhere.
              </p>
              <MediaPicker
                entityType="company"
                entityId={company.id}
                usages={["company_hero", "proposal_hero", "trip_brief_hero"]}
                addLabel="Add logo"
                urlPlaceholder="https://cdn.example.com/logo.png"
              />
            </section>
          )}

          {/* Video calls */}
          <section className="admin-form-card">
            <h3 className="admin-form-card-title">Video calls (Jitsi Meet)</h3>
            <div className="active-toggle large" style={{ marginBottom: 16 }}>
              <span className={`active-toggle-label${form.jitsi_enabled ? " on" : ""}`}>
                {form.jitsi_enabled ? "Enabled" : "Disabled"}
              </span>
              <button
                className={`toggle-switch${form.jitsi_enabled ? " on" : ""}`}
                onClick={() => update("jitsi_enabled", !form.jitsi_enabled)}
                aria-pressed={form.jitsi_enabled}
                aria-label="Toggle video calls"
                data-component-id="toggle-outfitter-jitsi-enabled"
              />
            </div>
            {form.jitsi_enabled && (
              <div className="admin-form-row">
                <div className="admin-form-group">
                  <label>Jitsi domain</label>
                  <input
                    className="admin-form-input"
                    type="text"
                    placeholder="meet.jit.si"
                    value={form.jitsi_domain}
                    onChange={(e) => update("jitsi_domain", e.target.value)}
                    data-component-id="inp-outfitter-jitsi-domain"
                  />
                </div>
                <div className="admin-form-group">
                  <label>Room name prefix</label>
                  <input
                    className="admin-form-input"
                    type="text"
                    placeholder="safari"
                    maxLength={64}
                    value={form.jitsi_room_prefix}
                    onChange={(e) => update("jitsi_room_prefix", e.target.value)}
                    data-component-id="inp-outfitter-jitsi-room-prefix"
                  />
                </div>
              </div>
            )}
          </section>

          {/* Status */}
          <section className="admin-form-card">
            <h3 className="admin-form-card-title">Status</h3>
            <p className="admin-form-hint">
              Inactive outfitters are hidden from the public outfitter list and their staff
              lose admin access.
            </p>
            <div className="active-toggle large">
              <span className={`active-toggle-label${form.is_active ? " on" : ""}`}>
                {form.is_active ? "Active" : "Inactive"}
              </span>
              <button
                className={`toggle-switch${form.is_active ? " on" : ""}`}
                onClick={() => update("is_active", !form.is_active)}
                aria-pressed={form.is_active}
                aria-label="Toggle outfitter active"
                data-component-id="toggle-outfitter-active"
              />
            </div>
          </section>

          {/* Danger zone — only for an existing outfitter. */}
          {!isCreate && (
            <section className="admin-form-card danger-zone">
              <h3 className="admin-form-card-title">Danger zone</h3>
              <p className="admin-form-hint">
                Deactivating hides this outfitter from the public list and revokes its staff's
                admin access, but keeps its record and data for reference.
              </p>
              <div className="danger-actions">
                <button
                  className="admin-btn-danger"
                  onClick={handleDeactivate}
                  disabled={saving || !form.is_active}
                  data-component-id="btn-outfitter-deactivate"
                >
                  Deactivate outfitter
                </button>
              </div>
            </section>
          )}
        </div>
      </div>
    </div>
  );
}
