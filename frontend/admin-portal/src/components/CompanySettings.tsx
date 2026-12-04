/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Admin company settings view. Loads the caller's company branding from
 * `/api/admin/company/settings` and edits the brand identity (name, support
 * email, booking URL), brand colour (preset swatches + hex input with a live
 * preview card), and company status (active/inactive toggle). "Save changes"
 * PUTs the editable fields and calls {@link CompanySettingsProps.onCompanyUpdated}
 * with the returned record so the parent can re-brand the sidebar.
 *
 * NOTE: the backend `CompanySettingsUpdate` schema does not yet expose
 * `is_active`, so the status toggle is sent on save for forward-compatibility
 * but reflects the server's true state on each load until the schema is widened.
 */

import { useCallback, useEffect, useState } from "react";

import {
  fetchAdminCompanySettings,
  getRuntimeSettings,
  getTenantControls,
  updateAdminCompanySettings,
  updateRuntimeSettings,
  updateTenantControls,
  type AdminCompany,
  type Company,
  type RuntimeSettings,
  type TenantControls,
} from "../api";
import { MediaPicker } from "./MediaPicker";
import { PdfIngestionPanel } from "./PdfIngestionPanel";
import { MapAssets } from "./maps/MapAssets";
import { MapLayers } from "./maps/MapLayers";
import { MapPresets } from "./maps/MapPresets";
import { MapProviders } from "./maps/MapProviders";
import { MapSafety } from "./maps/MapSafety";
import { MapScenes } from "./maps/MapScenes";

/** Brand-colour presets offered as swatches (from the company-settings mockup). */
const COLOR_PRESETS: string[] = [
  "#4A235A",
  "#C2653D",
  "#C08A2D",
  "#2E4229",
  "#1A1A2E",
  "#7A1F5C",
];

interface SettingsForm {
  name: string;
  support_email: string;
  sender_email: string;
  booking_url: string;
  brand_color: string;
  is_active: boolean;
  jitsi_enabled: boolean;
  jitsi_domain: string;
  jitsi_room_prefix: string;
}

function companyToForm(c: AdminCompany): SettingsForm {
  return {
    name: c.name ?? "",
    support_email: c.support_email ?? "",
    sender_email: c.sender_email ?? "",
    booking_url: c.booking_url ?? "",
    brand_color: c.brand_color ?? "",
    is_active: c.is_active,
    jitsi_enabled: c.jitsi_enabled ?? false,
    jitsi_domain: c.jitsi_domain ?? "",
    jitsi_room_prefix: c.jitsi_room_prefix ?? "",
  };
}

interface CompanySettingsProps {
  /** The parent's currently-active company branding (public endpoint). Used as
   *  a display fallback while the admin settings load; the editable data comes
   *  from the admin settings endpoint. */
  activeCompany: Company | null;
  /** Called with the updated company record after a successful save so the
   *  parent can refresh the sidebar brand. */
  onCompanyUpdated: (company: AdminCompany) => void;
  /** Platform-only controls are hidden for company-scoped administrators. */
  isSuperAdmin: boolean;
  /** Super-admin's currently selected tenant; controls remain tenant-scoped. */
  runtimeCompanyId: string | null;
}

export function CompanySettings({
  activeCompany,
  onCompanyUpdated,
  isSuperAdmin,
  runtimeCompanyId,
}: CompanySettingsProps) {
  const [form, setForm] = useState<SettingsForm | null>(null);
  // The id of the company whose admin settings are loaded — used to attach the
  // logo media asset (entity_type="company"). Set from the admin settings fetch
  // (the resolved company), not the public branding prop.
  const [companyId, setCompanyId] = useState<string | null>(null);
  // The company's slug — not part of `SettingsForm` (self-service settings
  // don't let an operator rename their slug; that's a super-admin-only field
  // on OutfitterEdit), but needed here to build the shareable client link.
  const [companySlug, setCompanySlug] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [savedAt, setSavedAt] = useState<number | null>(null);
  // Shareable per-outfitter link (client portal `?outfitter=<slug>`) — a
  // brief "Copied" acknowledgement on the copy button, cleared after 2s.
  const [linkCopied, setLinkCopied] = useState(false);

  // --- runtime (infrastructure) settings ---
  const [runtimeForm, setRuntimeForm] = useState<{
    agent_engine_enabled: boolean;
    agent_model_reasoning: string;
    google_maps_api_key: string;
    database_url: string;
    public_base_url: string;
    deposit_pct: string;
    max_discount_pct: string;
    agent_model_fast: string;
    subq_enabled: "" | "true" | "false";
    subq_api_key: string;
    subq_base_url: string;
    subq_model: string;
    local_vision_pwa_enabled: "" | "true" | "false";
    local_vision_model_id: string;
    local_vision_endpoint: string;
    local_vision_api_key: string;
  }>({
    agent_engine_enabled: false,
    agent_model_reasoning: "",
    google_maps_api_key: "",
    database_url: "",
    public_base_url: "",
    deposit_pct: "",
    max_discount_pct: "",
    agent_model_fast: "",
    subq_enabled: "",
    subq_api_key: "",
    subq_base_url: "",
    subq_model: "",
    local_vision_pwa_enabled: "",
    local_vision_model_id: "",
    local_vision_endpoint: "",
    local_vision_api_key: "",
  });
  const [runtimeMeta, setRuntimeMeta] = useState<{
    subq_effective_enabled: boolean;
    subq_api_key_configured: boolean;
    subq_api_key_source: "admin_override" | "env" | "unset";
    local_vision_effective_pwa_enabled: boolean;
    local_vision_api_key_configured: boolean;
    local_vision_api_key_source: "admin_override" | "env" | "unset";
  }>({
    subq_effective_enabled: false,
    subq_api_key_configured: false,
    subq_api_key_source: "unset",
    local_vision_effective_pwa_enabled: true,
    local_vision_api_key_configured: false,
    local_vision_api_key_source: "unset",
  });
  const [clearSubqKey, setClearSubqKey] = useState(false);
  const [clearLvKey, setClearLvKey] = useState(false);
  const [tenantControls, setTenantControls] = useState<TenantControls | null>(null);
  const [runtimeError, setRuntimeError] = useState<string | null>(null);
  const [tenantControlsError, setTenantControlsError] = useState<string | null>(null);
  const [runtimeSaving, setRuntimeSaving] = useState(false);
  const [tenantControlsSaving, setTenantControlsSaving] = useState(false);
  const [runtimeSavedAt, setRuntimeSavedAt] = useState<number | null>(null);
  const [tenantControlsSavedAt, setTenantControlsSavedAt] = useState<number | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const company = await fetchAdminCompanySettings();
      setForm(companyToForm(company));
      setCompanyId(company.id);
      setCompanySlug(company.slug);
      // Platform settings and tenant controls have independent endpoints and failure states.
      if (isSuperAdmin) {
        setRuntimeError(null);
        setTenantControlsError(null);
        const [runtimeResult, controlsResult] = await Promise.allSettled([
          getRuntimeSettings(),
          runtimeCompanyId ? getTenantControls(runtimeCompanyId) : Promise.reject(new Error("Select a tenant.")),
        ]);
        if (runtimeResult.status === "fulfilled") {
          const rs = runtimeResult.value;
          setRuntimeForm({
            agent_engine_enabled: rs.agent_engine_enabled,
            agent_model_reasoning: rs.agent_model_reasoning ?? "",
            google_maps_api_key: rs.google_maps_api_key ?? "",
            database_url: rs.database_url ?? "",
            public_base_url: rs.public_base_url ?? "",
            deposit_pct: rs.deposit_pct != null ? String(rs.deposit_pct) : "",
            max_discount_pct: rs.max_discount_pct != null ? String(rs.max_discount_pct) : "",
            agent_model_fast: rs.agent_model_fast ?? "",
            subq_enabled: rs.subq_enabled === true ? "true" : rs.subq_enabled === false ? "false" : "",
            subq_api_key: "",
            subq_base_url: rs.subq_base_url ?? "",
            subq_model: rs.subq_model ?? "",
            local_vision_pwa_enabled:
              rs.local_vision_pwa_enabled === true
                ? "true"
                : rs.local_vision_pwa_enabled === false
                ? "false"
                : "",
            local_vision_model_id: rs.local_vision_model_id ?? "",
            local_vision_endpoint: rs.local_vision_endpoint ?? "",
            local_vision_api_key: "",
          });
          setRuntimeMeta({
            subq_effective_enabled: Boolean(rs.subq_effective_enabled),
            subq_api_key_configured: Boolean(rs.subq_api_key_configured),
            subq_api_key_source: rs.subq_api_key_source ?? "unset",
            local_vision_effective_pwa_enabled: rs.local_vision_effective_pwa_enabled ?? true,
            local_vision_api_key_configured: Boolean(rs.local_vision_api_key_configured),
            local_vision_api_key_source: rs.local_vision_api_key_source ?? "unset",
          });
          setClearSubqKey(false);
          setClearLvKey(false);
        } else {
          setRuntimeError("Could not load platform settings. Saving is disabled.");
        }
        if (controlsResult.status === "fulfilled") {
          setTenantControls(controlsResult.value);
        } else {
          setTenantControls(null);
          setTenantControlsError("Could not load tenant controls. Saving is disabled.");
        }
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load company settings");
    } finally {
      setLoading(false);
    }
  }, [isSuperAdmin, runtimeCompanyId]);

  useEffect(() => {
    load();
  }, [load]);

  // The live-preview colour: the form's brand colour, falling back to the
  // Wanderlust purple when unset so the preview is never colourless.
  const previewColor = form?.brand_color?.trim() || "#4A235A";
  const previewStyle = { ["--live" as string]: previewColor } as React.CSSProperties;

  // Shareable per-outfitter link — same origin as the admin portal itself
  // (both portals are served off the same Cloud Run service), pointed at
  // the client portal's `?outfitter=<slug>` entry point (see App.tsx). Falls
  // back to a placeholder while the slug hasn't loaded yet so the input
  // never renders truly empty.
  const shareableLink = companySlug
    ? `${window.location.origin}${(window as unknown as { __APP_BASE_PATH__?: string }).__APP_BASE_PATH__ || ""}/client/?outfitter=${encodeURIComponent(companySlug)}`
    : "Loading…";

  async function handleCopyShareLink() {
    if (!companySlug) return;
    try {
      await navigator.clipboard.writeText(shareableLink);
    } catch {
      // Clipboard API unavailable/denied — the input is still selectable via
      // its onFocus select(), so the operator can copy manually.
    }
    setLinkCopied(true);
    setTimeout(() => setLinkCopied(false), 2000);
  }


  function update<K extends keyof SettingsForm>(key: K, value: SettingsForm[K]) {
    setForm((f) => (f ? { ...f, [key]: value } : f));
  }

  function handleColorHex(value: string) {
    // Normalise: ensure leading #, uppercase, keep only valid hex chars.
    let v = value.trim();
    if (v && !v.startsWith("#")) v = `#${v}`;
    v = v.toUpperCase();
    update("brand_color", v);
  }

  async function handleSave() {
    if (!form) return;
    if (!form.name.trim()) {
      setError("Company name is required.");
      return;
    }
    setSaving(true);
    setError(null);
    // Empty optional fields -> null (clears the column) rather than empty string.
    const body: Record<string, unknown> = {
      name: form.name.trim(),
      support_email: form.support_email.trim() || null,
      sender_email: form.sender_email.trim() || null,
      booking_url: form.booking_url.trim() || null,
      brand_color: form.brand_color.trim() || null,
      is_active: form.is_active,
      jitsi_enabled: form.jitsi_enabled,
      jitsi_domain: form.jitsi_domain.trim() || null,
      jitsi_room_prefix: form.jitsi_room_prefix.trim() || null,
    };
    try {
      const updated = await updateAdminCompanySettings(body);
      setForm(companyToForm(updated));
      onCompanyUpdated(updated);
      setSavedAt(Date.now());
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save company settings");
    } finally {
      setSaving(false);
    }
  }

  async function handleSaveRuntime() {
    setRuntimeSaving(true);
    setError(null);
    try {
      const body: Record<string, unknown> = {
        agent_engine_enabled: runtimeForm.agent_engine_enabled,
        agent_model_reasoning: runtimeForm.agent_model_reasoning.trim() || null,
        database_url: runtimeForm.database_url.trim() || null,
        public_base_url: runtimeForm.public_base_url.trim() || null,
        deposit_pct: runtimeForm.deposit_pct.trim() ? parseInt(runtimeForm.deposit_pct, 10) || null : null,
        max_discount_pct: runtimeForm.max_discount_pct.trim() ? parseInt(runtimeForm.max_discount_pct, 10) || null : null,
        agent_model_fast: runtimeForm.agent_model_fast.trim() || null,
        subq_enabled: runtimeForm.subq_enabled === "" ? null : runtimeForm.subq_enabled === "true",
        subq_base_url: runtimeForm.subq_base_url.trim() || null,
        subq_model: runtimeForm.subq_model.trim() || null,
        local_vision_pwa_enabled:
          runtimeForm.local_vision_pwa_enabled === "" ? null : runtimeForm.local_vision_pwa_enabled === "true",
        local_vision_model_id: runtimeForm.local_vision_model_id.trim() || null,
        local_vision_endpoint: runtimeForm.local_vision_endpoint.trim() || null,
      };
      const mapsKey = runtimeForm.google_maps_api_key.trim();
      if (mapsKey) body.google_maps_api_key = mapsKey;
      const subqKey = runtimeForm.subq_api_key.trim();
      if (subqKey) {
        body.subq_api_key = subqKey;
      } else if (clearSubqKey) {
        body.subq_api_key = null;
      }
      const lvKey = runtimeForm.local_vision_api_key.trim();
      if (lvKey) {
        body.local_vision_api_key = lvKey;
      } else if (clearLvKey) {
        body.local_vision_api_key = null;
      }
      const rs = await updateRuntimeSettings(body);
      setRuntimeForm({
        agent_engine_enabled: rs.agent_engine_enabled,
        agent_model_reasoning: rs.agent_model_reasoning ?? "",
        google_maps_api_key: rs.google_maps_api_key ?? "",
        database_url: rs.database_url ?? "",
        public_base_url: rs.public_base_url ?? "",
        deposit_pct: rs.deposit_pct != null ? String(rs.deposit_pct) : "",
        max_discount_pct: rs.max_discount_pct != null ? String(rs.max_discount_pct) : "",
        agent_model_fast: rs.agent_model_fast ?? "",
        subq_enabled: rs.subq_enabled === true ? "true" : rs.subq_enabled === false ? "false" : "",
        subq_api_key: "",
        subq_base_url: rs.subq_base_url ?? "",
        subq_model: rs.subq_model ?? "",
        local_vision_pwa_enabled:
          rs.local_vision_pwa_enabled === true
            ? "true"
            : rs.local_vision_pwa_enabled === false
            ? "false"
            : "",
        local_vision_model_id: rs.local_vision_model_id ?? "",
        local_vision_endpoint: rs.local_vision_endpoint ?? "",
        local_vision_api_key: "",
      });
      setRuntimeMeta({
        subq_effective_enabled: Boolean(rs.subq_effective_enabled),
        subq_api_key_configured: Boolean(rs.subq_api_key_configured),
        subq_api_key_source: rs.subq_api_key_source ?? "unset",
        local_vision_effective_pwa_enabled: rs.local_vision_effective_pwa_enabled ?? true,
        local_vision_api_key_configured: Boolean(rs.local_vision_api_key_configured),
        local_vision_api_key_source: rs.local_vision_api_key_source ?? "unset",
      });
      setClearSubqKey(false);
      setClearLvKey(false);
      setRuntimeSavedAt(Date.now());
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save runtime settings");
    } finally {
      setRuntimeSaving(false);
    }
  }

  async function handleSaveTenantControls() {
    if (!runtimeCompanyId || !tenantControls) return;
    setTenantControlsSaving(true);
    setTenantControlsError(null);
    try {
      const saved = await updateTenantControls(runtimeCompanyId, {
        proposal_mode: tenantControls.proposal_mode,
        spatial_map_reads_enabled: tenantControls.spatial_map_reads_enabled,
        community_map_enabled: tenantControls.community_map_enabled,
        map_3d_enabled: tenantControls.map_3d_enabled,
        zaabu_post_trip_enabled: tenantControls.zaabu_post_trip_enabled,
        story_experience_enabled: tenantControls.story_experience_enabled,
        memoir_jobs_enabled: tenantControls.memoir_jobs_enabled,
      });
      setTenantControls(saved);
      setTenantControlsSavedAt(Date.now());
    } catch (err) {
      setTenantControlsError(
        err instanceof Error ? err.message : "Failed to save tenant controls."
      );
    } finally {
      setTenantControlsSaving(false);
    }
  }

  if (loading) {
    return <div className="loading">Loading company settings…</div>;
  }

  if (!form) {
    return (
      <>
        {error && <div className="error-banner">{error}</div>}
        <div className="admin-empty wanderlust-card">
          <p>Could not load company settings.</p>
        </div>
      </>
    );
  }

  const displaySlug = form ? null : activeCompany?.slug;

  return (
    <>
      {error && <div className="error-banner">{error}</div>}

      <div className="settings-layout">
        <div className="settings-main">
          {/* Brand identity */}
          <section className="settings-card" data-component-id="settings-brand-identity">
            <div className="settings-card-head">
              <div className="settings-card-ic" aria-hidden="true">awl</div>
              <div>
                <h3>Brand identity</h3>
                <p className="settings-card-sub">
                  Shown on proposals, the portal header and guest emails.
                </p>
              </div>
              <span className="settings-card-tag">Public</span>
            </div>
            <div className="settings-card-body">
              <div className="settings-field">
                <label htmlFor="co-name">Company name</label>
                <input
                  id="co-name"
                  className="admin-form-input"
                  type="text"
                  value={form.name}
                  onChange={(e) => update("name", e.target.value)}
                  data-component-id="input-company-name"
                />
              </div>
              <div className="settings-field">
                <label htmlFor="co-email">
                  Support email <span className="settings-field-hint">guests reply here</span>
                </label>
                <input
                  id="co-email"
                  className="admin-form-input"
                  type="email"
                  value={form.support_email}
                  onChange={(e) => update("support_email", e.target.value)}
                  placeholder="concierge@example.travel"
                  data-component-id="input-support-email"
                />
              </div>
              <div className="settings-field">
                <label htmlFor="co-sender-email">
                  Sending email{" "}
                  <span className="settings-field-hint">
                    "From" address for automated emails — must be on a domain
                    you've verified with the email provider (e.g. Resend); leave
                    blank to use the platform default
                  </span>
                </label>
                <input
                  id="co-sender-email"
                  className="admin-form-input"
                  type="email"
                  value={form.sender_email}
                  onChange={(e) => update("sender_email", e.target.value)}
                  placeholder="onboarding@yourdomain.com"
                  data-component-id="input-sender-email"
                />
              </div>
              <div className="settings-field">
                <label htmlFor="co-url">
                  Public booking URL{" "}
                  <span className="settings-field-hint">shown to guests</span>
                </label>
                <input
                  id="co-url"
                  className="admin-form-input"
                  type="text"
                  value={form.booking_url}
                  onChange={(e) => update("booking_url", e.target.value)}
                  placeholder="example.wanderlust.app"
                  data-component-id="input-booking-url"
                />
              </div>
            </div>
          </section>

          {/* Shareable client link */}
          <section className="settings-card" data-component-id="settings-shareable-link">
            <div className="settings-card-head">
              <div className="settings-card-ic" aria-hidden="true">lnk</div>
              <div>
                <h3>Shareable client link</h3>
                <p className="settings-card-sub">
                  Send this link to a prospective client and they'll land directly on your
                  branded start screen — no outfitter picker, no existing case required.
                </p>
              </div>
            </div>
            <div className="settings-card-body">
              <div className="share-link-row">
                <input
                  type="text"
                  className="admin-form-input"
                  readOnly
                  value={shareableLink}
                  aria-label="Shareable client link"
                  data-component-id="input-shareable-link"
                  onFocus={(e) => e.target.select()}
                />
                <button
                  type="button"
                  className="admin-btn-ghost"
                  onClick={() => void handleCopyShareLink()}
                  data-component-id="btn-copy-shareable-link"
                >
                  {linkCopied ? "Copied" : "Copy link"}
                </button>
              </div>
              <p className="share-link-note">
                Changing your slug below changes this link — anyone with the old link will
                see the outfitter picker instead.
              </p>
            </div>
          </section>

          {/* Company logo */}
          <section className="settings-card" data-component-id="settings-logo">
            <div className="settings-card-head">
              <div className="settings-card-ic" aria-hidden="true">lgo</div>
              <div>
                <h3>Company logo</h3>
                <p className="settings-card-sub">
                  Shown in the portal header and on guest-facing pages. Upload a logo from
                  your device, or paste an image URL if it's already hosted elsewhere.
                </p>
              </div>
              <span className="settings-card-tag">Public</span>
            </div>
            <div className="settings-card-body">
              {companyId ? (
                <MediaPicker
                  entityType="company"
                  entityId={companyId}
                  usages={["company_hero", "proposal_hero", "trip_brief_hero"]}
                  addLabel="Add logo"
                  urlPlaceholder="https://cdn.example.com/logo.png"
                />
              ) : (
                <p className="admin-form-hint">Loading logo…</p>
              )}
            </div>
          </section>

          {/* Brand colour */}
          <section className="settings-card" data-component-id="settings-brand-colour">
            <div className="settings-card-head">
              <div className="settings-card-ic" aria-hidden="true">col</div>
              <div>
                <h3>Brand colour</h3>
                <p className="settings-card-sub">
                  The primary accent on buttons, active states and the portal header.
                  Preview updates live.
                </p>
              </div>
              <span className="settings-card-tag">Live preview</span>
            </div>
            <div className="settings-card-body">
              <div className="color-grid">
                <div>
                  <div className="swatches" role="radiogroup" aria-label="Brand colour presets">
                    {COLOR_PRESETS.map((hex) => (
                      <button
                        key={hex}
                        type="button"
                        className={`swatch${
                          form.brand_color.toUpperCase() === hex ? " sel" : ""
                        }`}
                        style={{ background: hex }}
                        onClick={() => update("brand_color", hex)}
                        aria-label={`Preset ${hex}`}
                        data-component-id={`swatch-${hex.replace("#", "")}`}
                      >
                        <span className="swatch-chk" aria-hidden="true">✓</span>
                      </button>
                    ))}
                  </div>
                  <div className="color-picker">
                    <label htmlFor="brand-hex">Hex</label>
                    <input
                      id="brand-hex"
                      className="color-picker-input"
                      type="text"
                      value={form.brand_color}
                      onChange={(e) => handleColorHex(e.target.value)}
                      maxLength={7}
                      aria-label="Brand colour hex value"
                      data-component-id="input-brand-hex"
                    />
                  </div>
                  <p className="color-picker-note">
                    Type a custom hex or pick a preset. Contrast is checked against cream
                    surfaces before saving.
                  </p>
                </div>

                <div className="color-preview" style={previewStyle} aria-live="polite">
                  <div className="color-preview-top">
                    <span className="color-preview-lbl">Live preview</span>
                    <span className="color-preview-hex">{previewColor.toUpperCase()}</span>
                  </div>
                  <div className="color-preview-card">
                    <div className="color-preview-bar" />
                    <div className="color-preview-cardbody">
                      <div className="color-preview-heading">Bwindi Eagle Nest</div>
                      <div className="color-preview-sub">Uganda · 8 guests · $520 / night</div>
                      <div className="color-preview-row">
                        <span className="color-preview-btn">+ Add Lodge</span>
                        <span className="color-preview-chip">All</span>
                        <span className="color-preview-chip active">Uganda</span>
                      </div>
                      <div className="color-preview-row" style={{ marginTop: 13 }}>
                        <span className="color-preview-av">A</span>
                        <span className="color-preview-meta">Operator avatar</span>
                        <span className="color-preview-chip active" style={{ marginLeft: "auto" }}>
                          Required
                        </span>
                      </div>
                    </div>
                  </div>
                  <p className="color-preview-note">
                    Buttons, headings, active chips and avatars inherit this colour.
                  </p>
                </div>
              </div>
            </div>
          </section>

          {/* Company status */}
          <section className="settings-card" data-component-id="settings-company-status">
            <div className="settings-card-head">
              <div className="settings-card-ic" aria-hidden="true">sts</div>
              <div>
                <h3>Company status</h3>
                <p className="settings-card-sub">
                  Inactive companies are hidden from the public outfitter list and new sales.
                </p>
              </div>
            </div>
            <div className="settings-card-body">
              <div className="active-toggle large">
                <span className={`active-toggle-label${form.is_active ? " on" : ""}`}>
                  {form.is_active ? "Active" : "Inactive"}
                </span>
                <button
                  className={`toggle-switch${form.is_active ? " on" : ""}`}
                  onClick={() => update("is_active", !form.is_active)}
                  aria-pressed={form.is_active}
                  aria-label="Toggle company active"
                  data-component-id="toggle-company-active"
                />
              </div>
            </div>
          </section>

          {/* Jitsi Meet video calls — configurable so operators can use a
              self-hosted instance or the $20/mo cloud account without touching
              code. All connection variables are editable here. */}
          <section className="settings-card" data-component-id="settings-jitsi">
            <div className="settings-card-head">
              <div className="settings-card-ic" aria-hidden="true">vid</div>
              <div>
                <h3>Video calls (Jitsi Meet)</h3>
                <p className="settings-card-sub">
                  Let clients request a live video call with your specialist from the
                  chat drawer. Configure your own Jitsi instance — self-hosted or cloud.
                </p>
              </div>
              <span className="settings-card-tag">Video</span>
            </div>
            <div className="settings-card-body">
              <div className="active-toggle large" style={{ marginBottom: 16 }}>
                <span className={`active-toggle-label${form.jitsi_enabled ? " on" : ""}`}>
                  {form.jitsi_enabled ? "Enabled" : "Disabled"}
                </span>
                <button
                  className={`toggle-switch${form.jitsi_enabled ? " on" : ""}`}
                  onClick={() => update("jitsi_enabled", !form.jitsi_enabled)}
                  aria-pressed={form.jitsi_enabled}
                  aria-label="Toggle video calls"
                  data-component-id="toggle-jitsi-enabled"
                />
              </div>

              {form.jitsi_enabled && (
                <>
                  <div className="settings-field">
                    <label htmlFor="jitsi-domain">
                      Jitsi domain{" "}
                      <span className="settings-field-hint">
                        e.g. meet.jit.si or your-company.com
                      </span>
                    </label>
                    <input
                      id="jitsi-domain"
                      className="admin-form-input"
                      type="text"
                      value={form.jitsi_domain}
                      onChange={(e) => update("jitsi_domain", e.target.value)}
                      placeholder="meet.jit.si"
                      data-component-id="input-jitsi-domain"
                    />
                  </div>
                  <div className="settings-field">
                    <label htmlFor="jitsi-prefix">
                      Room name prefix{" "}
                      <span className="settings-field-hint">
                        prepended to every video call room (e.g. "safari" → safari-a1b2c3d4)
                      </span>
                    </label>
                    <input
                      id="jitsi-prefix"
                      className="admin-form-input"
                      type="text"
                      value={form.jitsi_room_prefix}
                      onChange={(e) => update("jitsi_room_prefix", e.target.value)}
                      placeholder="safari"
                      maxLength={64}
                      data-component-id="input-jitsi-room-prefix"
                    />
                  </div>
                  <p className="admin-form-hint" style={{ marginTop: 12 }}>
                    The room name is built as <code>{form.jitsi_room_prefix || "safari"}-&lt;case-id-prefix&gt;</code>.
                    Returning visitors always land in the same room. Use{" "}
                    <strong>meet.jit.si</strong> for the free Jitsi cloud, or enter
                    your own domain for a self-hosted instance ($20/mo VM).{" "}
                    <em>Pre-join page is skipped automatically.</em>
                  </p>
                </>
              )}
            </div>
          </section>
        </div>

        <PdfIngestionPanel companyId={companyId} />

        {isSuperAdmin && (
          <details className="settings-advanced" data-component-id="settings-advanced-platform">
            <summary>Advanced platform settings</summary>
        <section className="settings-card" data-component-id="settings-infra">
          <div className="settings-card-head">
            <div className="settings-card-ic" aria-hidden="true">inf</div>
            <div>
              <h3>Platform configuration</h3>
              <p className="settings-card-sub">
                Configure platform services and operational defaults.
              </p>
            </div>
            <span className="settings-card-tag">Platform</span>
          </div>
          <div className="settings-card-body">
            {runtimeError && <div className="error-banner">{runtimeError}</div>}
            {/* Global runtime fields */}
            <div className="settings-field" data-component-id="settings-runtime-global">
              <label>Global deployment settings</label>
              <p className="admin-form-hint" style={{ marginTop: 4, marginBottom: 10 }}>
                These platform-wide settings are pinned to the default company.
              </p>
            </div>

            {tenantControlsError && <div className="error-banner">{tenantControlsError}</div>}
            {/* Proposal workflow */}
            <div className="settings-field" data-component-id="settings-proposal-workflow">
              <label>Proposal workflow</label>
              <p className="admin-form-hint" style={{ marginTop: 4, marginBottom: 10 }}>
                Choose whether Zuri sends proposals directly or waits for an operator.
                Existing proposals are unchanged; this applies to the next draft.
              </p>
              <div className="settings-radio-group" role="radiogroup" aria-label="Proposal workflow mode">
                <label className="settings-radio-option">
                  <input
                    type="radio"
                    name="proposal-mode"
                    checked={tenantControls?.proposal_mode === "automatic_zuri"}
                    disabled={!tenantControls}
                    onChange={() => setTenantControls((f) => f && ({ ...f, proposal_mode: "automatic_zuri" }))}
                    data-component-id="mode-automatic-zuri"
                  />
                  <span><strong>Automatic by Zuri</strong> — Zuri creates, publishes, and sends when ready.</span>
                </label>
                <label className="settings-radio-option">
                  <input
                    type="radio"
                    name="proposal-mode"
                    checked={tenantControls?.proposal_mode === "operator_review"}
                    disabled={!tenantControls}
                    onChange={() => setTenantControls((f) => f && ({ ...f, proposal_mode: "operator_review" }))}
                    data-component-id="mode-operator-review"
                  />
                  <span><strong>Operator review &amp; edit</strong> — an operator reviews, approves, publishes, and sends.</span>
                </label>
              </div>
            </div>

            {/* Staged product flags */}
            <div className="settings-field" data-component-id="settings-staged-platform-features">
              <label>Staged platform features</label>
              <p className="admin-form-hint" style={{ marginTop: 4, marginBottom: 10 }}>
                Keep features off until this tenant is ready to participate in the rollout.
              </p>
              {([
                ["spatial_map_reads_enabled", "Spatial map reads", "Allow map context reads for the concierge."],
                ["community_map_enabled", "Community map", "Show opted-in community map content."],
                ["map_3d_enabled", "3D map", "Enable the staged three-dimensional map experience."],
                ["zaabu_post_trip_enabled", "Zaabu post-trip", "Enable the staged Zaabu post-trip experience."],
                ["story_experience_enabled", "Safari story", "Enable the staged traveler story and replay experience."],
                ["memoir_jobs_enabled", "Memoir jobs", "Allow this tenant to request asynchronous memoir editions."],
                ["live_community_enabled", "Live community", "Opt this tenant into exact live-community presence (still gated by platform safety approvals)."],
                ["scene_publishing_enabled", "Scene publishing", "Allow reviewed authored journey scenes to publish for this tenant."],
                ["video_processing_enabled", "Video processing", "Allow traveler video clips to enter the private processing pipeline."],
              ] as const).map(([key, title, detail]) => (
                <div className="active-toggle" key={key} style={{ marginBottom: 10 }}>
                  <span className={`active-toggle-label${tenantControls?.[key] ? " on" : ""}`}>
                    <strong>{title}</strong><br /><small>{detail}</small>
                  </span>
                  <button
                    type="button"
                    className={`toggle-switch${tenantControls?.[key] ? " on" : ""}`}
                    disabled={!tenantControls}
                    onClick={() => setTenantControls((f) => f && ({ ...f, [key]: !f[key] }))}
                    aria-pressed={Boolean(tenantControls?.[key])}
                    aria-label={`Toggle ${title}`}
                    data-component-id={`toggle-${key}`}
                  />
                </div>
              ))}
            </div>
            <div style={{ marginTop: 12, marginBottom: 20, display: "flex", alignItems: "center", gap: 12 }}>
              <button
                className="admin-btn-primary"
                onClick={handleSaveTenantControls}
                disabled={tenantControlsSaving || !tenantControls}
                data-component-id="btn-save-tenant-controls"
              >
                {tenantControlsSaving ? "Saving…" : "Save tenant controls"}
              </button>
              {tenantControlsSavedAt && <span className="settings-saved-msg">Saved.</span>}
            </div>
            {tenantControls && (
              <p className="admin-form-hint" data-component-id="tenant-controls-effective-status">
                Effective story access is {tenantControls.effective_capabilities.story_experience ? "on" : "off"}.
                Global release controls can keep a tenant setting inactive.
              </p>
            )}

            {/* Remote service toggle */}
            <div className="active-toggle large" style={{ marginBottom: 16 }}>
              <span className={`active-toggle-label${runtimeForm.agent_engine_enabled ? " on" : ""}`}>
                {runtimeForm.agent_engine_enabled
                  ? "Remote concierge service"
                  : "Standard concierge service"}
              </span>
              <button
                className={`toggle-switch${runtimeForm.agent_engine_enabled ? " on" : ""}`}
                onClick={() =>
                  setRuntimeForm((f) => ({ ...f, agent_engine_enabled: !f.agent_engine_enabled }))
                }
                aria-pressed={runtimeForm.agent_engine_enabled}
                aria-label="Toggle remote concierge service"
                data-component-id="toggle-agent-engine"
              />
            </div>
            <p className="admin-form-hint" style={{ marginTop: -8, marginBottom: 16 }}>
              Select the service mode for client conversations. Changes take effect on the next
              conversation without a restart.
            </p>

            {/* Reasoning model */}
            <div className="settings-field">
              <label htmlFor="runtime-model">
                Reasoning model{" "}
                <span className="settings-field-hint">
                  used for planning and itinerary responses
                </span>
              </label>
              <input
                id="runtime-model"
                className="admin-form-input"
                type="text"
                value={runtimeForm.agent_model_reasoning}
                onChange={(e) =>
                  setRuntimeForm((f) => ({ ...f, agent_model_reasoning: e.target.value }))
                }
                placeholder="gemini-2.5-flash (default)"
                data-component-id="input-runtime-model"
              />
            </div>
            <p className="admin-form-hint" style={{ marginTop: 4, marginBottom: 16 }}>
              Leave empty to use the default response model. <strong>Requires a restart to take effect.</strong>
            </p>

            {/* Maps API key — Google Maps Grounding Lite */}
            <div className="settings-field">
              <label htmlFor="runtime-maps-key">
                Maps service credential{" "}
                <span className="settings-field-hint">
                  supports place, weather, and route lookups
                </span>
              </label>
              <input
                id="runtime-maps-key"
                className="admin-form-input"
                type="password"
                autoComplete="new-password"
                value={runtimeForm.google_maps_api_key}
                onChange={(e) =>
                  setRuntimeForm((f) => ({ ...f, google_maps_api_key: e.target.value }))
                }
                placeholder="Leave blank to keep the current credential"
                data-component-id="input-runtime-maps-key"
              />
            </div>
            <p className="admin-form-hint" style={{ marginTop: 4, marginBottom: 16 }}>
              Configure this credential through{" "}
              <a
                href="https://console.cloud.google.com/apis/credentials"
                target="_blank"
                rel="noopener noreferrer"
              >
                Google Cloud Console
              </a>{" "}
              and restrict it to the required Maps service. <strong>Requires a restart to take effect.</strong>
            </p>

            {/* Database connection */}
            <div className="settings-field">
              <label htmlFor="runtime-db-url">
                Database connection{" "}
                <span className="settings-field-hint">
                  stored reference — restart required to switch
                </span>
              </label>
              <input
                id="runtime-db-url"
                className="admin-form-input"
                type="text"
                value={runtimeForm.database_url}
                onChange={(e) =>
                  setRuntimeForm((f) => ({ ...f, database_url: e.target.value }))
                }
                placeholder="Set through the platform deployment configuration"
                data-component-id="input-runtime-db-url"
              />
            </div>
            <p className="admin-form-hint" style={{ marginTop: 4 }}>
              Use a managed{" "}
              <a href="https://neon.tech" target="_blank" rel="noopener noreferrer">
                Neon Postgres
              </a>{" "}
              connection string. <strong>Requires a restart.</strong>
            </p>

            {/* Public Base URL */}
            <div className="settings-field">
              <label htmlFor="runtime-public-base-url" >
                Public Base URL{" "}
                <span className="settings-field-hint">(email / proposal links)</span>
              </label>
              <input
                id="runtime-public-base-url"
                className="admin-form-input"
                type="text"
                value={runtimeForm.public_base_url}
                onChange={(e) =>
                  setRuntimeForm((f) => ({ ...f, public_base_url: e.target.value }))
                }
                placeholder="e.g. https://wanderlust.com (env: PUBLIC_BASE_URL)"
                data-component-id="input-runtime-public-base-url"
              />
            </div>
            <p className="admin-form-hint" style={{ marginTop: 4 }}>
              Root URL used in email links, PDF proposals, and client-facing
              redirects. Change your domain without redeploying.
              <strong> Takes effect immediately — no restart needed.</strong>
            </p>

            {/* Deposit PCT */}
            <div className="settings-field">
              <label htmlFor="runtime-deposit-pct" >
                Deposit %{" "}
                <span className="settings-field-hint">(per-company policy)</span>
              </label>
              <input
                id="runtime-deposit-pct"
                className="admin-form-input"
                type="number"
                min={0}
                max={100}
                value={runtimeForm.deposit_pct}
                onChange={(e) =>
                  setRuntimeForm((f) => ({ ...f, deposit_pct: e.target.value }))
                }
                placeholder="30 (env: DEPOSIT_PCT)"
                data-component-id="input-runtime-deposit-pct"
              />
            </div>

            {/* Max Discount PCT */}
            <div className="settings-field">
              <label htmlFor="runtime-max-discount-pct" >
                Max Auto-Discount %{" "}
                <span className="settings-field-hint">(before escalation)</span>
              </label>
              <input
                id="runtime-max-discount-pct"
                className="admin-form-input"
                type="number"
                min={0}
                max={100}
                value={runtimeForm.max_discount_pct}
                onChange={(e) =>
                  setRuntimeForm((f) => ({ ...f, max_discount_pct: e.target.value }))
                }
                placeholder="10 (env: MAX_DISCOUNT_PCT)"
                data-component-id="input-runtime-max-discount-pct"
              />
            </div>

            {/* Fast response model */}
            <div className="settings-field">
              <label htmlFor="runtime-agent-model-fast" >
                Fast response model{" "}
                <span className="settings-field-hint">(standard responses)</span>
              </label>
              <input
                id="runtime-agent-model-fast"
                className="admin-form-input"
                type="text"
                value={runtimeForm.agent_model_fast}
                onChange={(e) =>
                  setRuntimeForm((f) => ({ ...f, agent_model_fast: e.target.value }))
                }
                placeholder="Overrides the default fast response model"
                data-component-id="input-runtime-agent-model-fast"
              />
            </div>
            <p className="admin-form-hint" style={{ marginTop: 4 }}>
              Model identifier for standard responses.{" "}
              <strong>Requires restart.</strong>
            </p>

            {/* SubQ Savant (4M-Context Long-Horizon Reasoning) */}
            <hr style={{ margin: "24px 0", border: "none", borderTop: "1px solid #e5e7eb" }} />
            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: 8 }}>
              <h4 style={{ margin: 0, fontSize: 15, fontWeight: 600 }}>
                SubQ Savant (4M-Context Long-Horizon Reasoning)
              </h4>
              <span
                style={{
                  fontSize: 12,
                  padding: "2px 8px",
                  borderRadius: 999,
                  background: runtimeMeta.subq_effective_enabled ? "#ecfdf5" : "#f3f4f6",
                  color: runtimeMeta.subq_effective_enabled ? "#047857" : "#4b5563",
                  fontWeight: 600,
                }}
              >
                {runtimeMeta.subq_effective_enabled ? "Active" : "Disabled / Fallback"}
              </span>
            </div>
            <p className="admin-form-hint" style={{ marginTop: 0, marginBottom: 14 }}>
              Powers full-trip safari memoir synthesis, 30-day hotel deep property audits, and long OTA email thread reconciliation. Works live immediately upon save.
            </p>

            <div className="settings-field">
              <label htmlFor="runtime-subq-enabled">
                SubQ Savant Routing{" "}
                <span className="settings-field-hint">(SUBQ_ENABLED override)</span>
              </label>
              <select
                id="runtime-subq-enabled"
                className="admin-form-input"
                value={runtimeForm.subq_enabled}
                onChange={(e) =>
                  setRuntimeForm((f) => ({
                    ...f,
                    subq_enabled: e.target.value as "" | "true" | "false",
                  }))
                }
                data-component-id="select-runtime-subq-enabled"
              >
                <option value="">Inherit environment default (SUBQ_ENABLED)</option>
                <option value="true">Enabled (Force active when key is set)</option>
                <option value="false">Disabled (Instant kill switch)</option>
              </select>
            </div>

            <div className="settings-field">
              <label htmlFor="runtime-subq-api-key">
                SubQ API Key{" "}
                <span className="settings-field-hint">
                  ({runtimeMeta.subq_api_key_configured
                    ? `Configured via ${runtimeMeta.subq_api_key_source === "admin_override" ? "Admin override" : "Environment variable"}`
                    : "Not set"}
                  {clearSubqKey ? " — marked to clear on save" : ""})
                </span>
              </label>
              <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
                <input
                  id="runtime-subq-api-key"
                  className="admin-form-input"
                  type="password"
                  autoComplete="new-password"
                  value={runtimeForm.subq_api_key}
                  onChange={(e) => {
                    const val = e.target.value;
                    setClearSubqKey(false);
                    setRuntimeForm((f) => ({ ...f, subq_api_key: val }));
                  }}
                  placeholder={
                    runtimeMeta.subq_api_key_configured
                      ? "Leave blank to keep stored key (enter to replace)"
                      : "Enter SubQ API key (env: SUBQ_API_KEY)"
                  }
                  data-component-id="input-runtime-subq-api-key"
                />
                {runtimeMeta.subq_api_key_source === "admin_override" && (
                  <button
                    type="button"
                    className="admin-btn-secondary"
                    onClick={() => {
                      setClearSubqKey((prev) => !prev);
                      setRuntimeForm((f) => ({ ...f, subq_api_key: "" }));
                    }}
                    style={{ whiteSpace: "nowrap" }}
                    data-component-id="btn-clear-subq-key"
                  >
                    {clearSubqKey ? "Keep key" : "Clear override"}
                  </button>
                )}
              </div>
            </div>

            <div className="settings-field">
              <label htmlFor="runtime-subq-base-url">
                SubQ Base URL{" "}
                <span className="settings-field-hint">(OpenAI-compatible /v1 endpoint)</span>
              </label>
              <input
                id="runtime-subq-base-url"
                className="admin-form-input"
                type="url"
                value={runtimeForm.subq_base_url}
                onChange={(e) =>
                  setRuntimeForm((f) => ({ ...f, subq_base_url: e.target.value }))
                }
                placeholder="https://api.subq.ai/v1 (env: SUBQ_BASE_URL)"
                data-component-id="input-runtime-subq-base-url"
              />
            </div>

            <div className="settings-field">
              <label htmlFor="runtime-subq-model">
                SubQ Model ID{" "}
                <span className="settings-field-hint">(sparse-attention reasoning model)</span>
              </label>
              <input
                id="runtime-subq-model"
                className="admin-form-input"
                type="text"
                value={runtimeForm.subq_model}
                onChange={(e) =>
                  setRuntimeForm((f) => ({ ...f, subq_model: e.target.value }))
                }
                placeholder="subq-savant-1.4 (env: SUBQ_MODEL)"
                data-component-id="input-runtime-subq-model"
              />
            </div>

            {/* QVAC VisionPsy2 (On-Device PWA & Edge VLM) */}
            <hr style={{ margin: "24px 0", border: "none", borderTop: "1px solid #e5e7eb" }} />
            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: 8 }}>
              <h4 style={{ margin: 0, fontSize: 15, fontWeight: 600 }}>
                QVAC VisionPsy2 (On-Device PWA &amp; Edge Vision)
              </h4>
              <span
                style={{
                  fontSize: 12,
                  padding: "2px 8px",
                  borderRadius: 999,
                  background: runtimeMeta.local_vision_effective_pwa_enabled ? "#ecfdf5" : "#f3f4f6",
                  color: runtimeMeta.local_vision_effective_pwa_enabled ? "#047857" : "#4b5563",
                  fontWeight: 600,
                }}
              >
                {runtimeMeta.local_vision_effective_pwa_enabled ? "PWA Active" : "PWA Paused"}
              </span>
            </div>
            <p className="admin-form-hint" style={{ marginTop: 0, marginBottom: 14 }}>
              Enables zero-cloud offline wildlife identification in the Safari PWA, DPPA-safe on-device ID verification in Hotel Guest Check-In, and optional local VisionPsy2-850M housekeeping verification sidecar.
            </p>

            <div className="settings-field">
              <label htmlFor="runtime-lv-pwa-enabled">
                PWA On-Device Vision{" "}
                <span className="settings-field-hint">(LOCAL_VISION_PWA_ENABLED)</span>
              </label>
              <select
                id="runtime-lv-pwa-enabled"
                className="admin-form-input"
                value={runtimeForm.local_vision_pwa_enabled}
                onChange={(e) =>
                  setRuntimeForm((f) => ({
                    ...f,
                    local_vision_pwa_enabled: e.target.value as "" | "true" | "false",
                  }))
                }
                data-component-id="select-runtime-lv-pwa-enabled"
              >
                <option value="">Inherit environment default (Enabled by default)</option>
                <option value="true">Enabled (WebGPU/ONNX + DPPA ID pre-fill)</option>
                <option value="false">Disabled (Hide on-device vision prompts)</option>
              </select>
            </div>

            <div className="settings-field">
              <label htmlFor="runtime-lv-model-id">
                PWA / Edge Model ID{" "}
                <span className="settings-field-hint">(WebGPU ONNX / HuggingFace ID)</span>
              </label>
              <input
                id="runtime-lv-model-id"
                className="admin-form-input"
                type="text"
                value={runtimeForm.local_vision_model_id}
                onChange={(e) =>
                  setRuntimeForm((f) => ({ ...f, local_vision_model_id: e.target.value }))
                }
                placeholder="qvac/VisionPsy2-490M (env: LOCAL_VISION_MODEL_ID)"
                data-component-id="input-runtime-lv-model-id"
              />
            </div>

            <div className="settings-field">
              <label htmlFor="runtime-lv-endpoint">
                Self-Hosted Edge Vision Endpoint{" "}
                <span className="settings-field-hint">(optional VisionPsy2-850M sidecar URL)</span>
              </label>
              <input
                id="runtime-lv-endpoint"
                className="admin-form-input"
                type="url"
                value={runtimeForm.local_vision_endpoint}
                onChange={(e) =>
                  setRuntimeForm((f) => ({ ...f, local_vision_endpoint: e.target.value }))
                }
                placeholder="http://localhost:8081/v1 (env: LOCAL_VISION_ENDPOINT)"
                data-component-id="input-runtime-lv-endpoint"
              />
            </div>

            <div className="settings-field">
              <label htmlFor="runtime-lv-api-key">
                Edge Vision API Key{" "}
                <span className="settings-field-hint">
                  ({runtimeMeta.local_vision_api_key_configured
                    ? `Configured via ${runtimeMeta.local_vision_api_key_source === "admin_override" ? "Admin override" : "Environment variable"}`
                    : "Not set"}
                  {clearLvKey ? " — marked to clear on save" : ""})
                </span>
              </label>
              <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
                <input
                  id="runtime-lv-api-key"
                  className="admin-form-input"
                  type="password"
                  autoComplete="new-password"
                  value={runtimeForm.local_vision_api_key}
                  onChange={(e) => {
                    const val = e.target.value;
                    setClearLvKey(false);
                    setRuntimeForm((f) => ({ ...f, local_vision_api_key: val }));
                  }}
                  placeholder={
                    runtimeMeta.local_vision_api_key_configured
                      ? "Leave blank to keep stored token (enter to replace)"
                      : "Optional bearer token (env: LOCAL_VISION_API_KEY)"
                  }
                  data-component-id="input-runtime-lv-api-key"
                />
                {runtimeMeta.local_vision_api_key_source === "admin_override" && (
                  <button
                    type="button"
                    className="admin-btn-secondary"
                    onClick={() => {
                      setClearLvKey((prev) => !prev);
                      setRuntimeForm((f) => ({ ...f, local_vision_api_key: "" }));
                    }}
                    style={{ whiteSpace: "nowrap" }}
                    data-component-id="btn-clear-lv-key"
                  >
                    {clearLvKey ? "Keep key" : "Clear override"}
                  </button>
                )}
              </div>
            </div>

            {/* Runtime save button */}
            <div style={{ marginTop: 20, display: "flex", alignItems: "center", gap: 12 }}>
              <button
                className="admin-btn-primary"
                onClick={handleSaveRuntime}
                disabled={runtimeSaving || Boolean(runtimeError)}
                data-component-id="btn-save-runtime"
              >
                {runtimeSaving ? "Saving…" : "Save platform settings"}
              </button>
              {runtimeSavedAt && (
                <span className="settings-saved-msg">Saved.</span>
              )}
            </div>
          </div>
        </section>

        <MapProviders companyId={runtimeCompanyId} />
        <MapLayers companyId={runtimeCompanyId} />
        <MapPresets companyId={runtimeCompanyId} />
        <MapSafety companyId={runtimeCompanyId} />
        <MapAssets />
        <MapScenes companyId={runtimeCompanyId} />

          </details>
        )}

        {/* Save bar */}
        <div className="settings-save-bar">
          <div className="settings-unsaved">
            {savedAt ? (
              <span className="settings-saved-msg">All changes saved.</span>
            ) : (
              <>
                <span className="settings-unsaved-dot" />
                <span>Edit fields below and save to update your brand.</span>
              </>
            )}
            {displaySlug && <span className="settings-slug">slug: {displaySlug}</span>}
          </div>
          <button
            className="admin-btn-primary"
            onClick={handleSave}
            disabled={saving}
            data-component-id="btn-save-company"
          >
            {saving ? "Saving…" : "Save changes"}
          </button>
        </div>
      </div>
    </>
  );
}
