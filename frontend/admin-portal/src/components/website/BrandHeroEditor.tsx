/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Brand & Hero editor. Logo, hero posters, and favicon are Phase 2 media:
 * each has both a URL input (paste an external URL) and a "Pick from library"
 * button (choose/upload via the website media library). The hero *video* URLs
 * remain plain URL inputs until resumable video upload lands (Phase 3). Hero
 * headline/subtitle/CTA copy is fixed by the design and intentionally not
 * editable here — it is not part of the `LandingContent` schema.
 */

import { useState } from "react";

import type { LandingBrand } from "@wanderlust/landing/schema";
import type { WebsiteMedia } from "../../api";

import { WebsiteMediaPicker } from "./WebsiteMediaPicker";
import { LIMITS } from "./websiteForm";

interface BrandHeroEditorProps {
  brand: LandingBrand;
  onChange: (brand: LandingBrand) => void;
  readOnly: boolean;
}

interface MediaFieldProps {
  label: string;
  value: string | undefined;
  kind: Extract<WebsiteMedia["kind"], "logo" | "poster" | "favicon">;
  readOnly: boolean;
  onChange: (value: string) => void;
  dataId: string;
}

function MediaField({ label, value, kind, readOnly, onChange, dataId }: MediaFieldProps) {
  const [pickerOpen, setPickerOpen] = useState(false);

  return (
    <div className="admin-form-group">
      <label>
        {label} <span className="ws-count">{(value ?? "").length}/{LIMITS.refMax}</span>
      </label>
      <input
        className="admin-form-input"
        value={value ?? ""}
        maxLength={LIMITS.refMax}
        disabled={readOnly}
        onChange={(e) => onChange(e.target.value.trim() === "" ? "" : e.target.value)}
        placeholder="/client/landing/…"
        data-component-id={dataId}
      />
      {value && (
        <img
          className="ws-media-preview"
          src={value}
          alt={`${label} preview`}
          loading="lazy"
        />
      )}
      {!readOnly && (
        <div className="ws-media-actions">
          <button
            className="admin-btn-ghost"
            onClick={() => setPickerOpen(true)}
            data-component-id={`${dataId}-pick`}
          >
            Pick from library
          </button>
          {value && (
            <button
              className="admin-btn-ghost"
              onClick={() => onChange("")}
              data-component-id={`${dataId}-clear`}
            >
              Clear
            </button>
          )}
        </div>
      )}
      <WebsiteMediaPicker
        open={pickerOpen}
        title={`Choose ${label.toLowerCase()}`}
        kind={kind}
        requireAlt={false}
        onClose={() => setPickerOpen(false)}
        onSelect={(media) => {
          onChange(media.urls.src800);
          setPickerOpen(false);
        }}
      />
    </div>
  );
}

export function BrandHeroEditor({ brand, onChange, readOnly }: BrandHeroEditorProps) {
  function update(key: keyof LandingBrand, value: string) {
    onChange({ ...brand, [key]: value.trim() === "" ? undefined : value });
  }

  return (
    <section className="ws-editor">
      <div className="ws-editor-head">
        <h3>Brand & Hero</h3>
        <p className="admin-form-hint">
          Logo, favicon, and hero posters can be pasted as URLs or picked from the
          media library. Hero video is URL-only until video upload lands. Hero
          headline and button copy are part of the page design.
        </p>
      </div>

      <div className="admin-form-row">
        <MediaField
          label="Logo"
          value={brand.logoUrl}
          kind="logo"
          readOnly={readOnly}
          onChange={(v) => update("logoUrl", v)}
          dataId="inp-website-brand-logo"
        />
        <MediaField
          label="Favicon"
          value={brand.faviconUrl}
          kind="favicon"
          readOnly={readOnly}
          onChange={(v) => update("faviconUrl", v)}
          dataId="inp-website-brand-favicon"
        />
        <MediaField
          label="Poster (wide)"
          value={brand.posterUrlWide}
          kind="poster"
          readOnly={readOnly}
          onChange={(v) => update("posterUrlWide", v)}
          dataId="inp-website-brand-poster-wide"
        />
        <MediaField
          label="Poster (portrait)"
          value={brand.posterUrlPortrait}
          kind="poster"
          readOnly={readOnly}
          onChange={(v) => update("posterUrlPortrait", v)}
          dataId="inp-website-brand-poster-portrait"
        />

        <div className="admin-form-group full">
          <label>Hero video (wide)</label>
          <input
            className="admin-form-input"
            value={brand.heroVideoWideUrl ?? ""}
            maxLength={LIMITS.refMax}
            disabled={readOnly}
            onChange={(e) => update("heroVideoWideUrl", e.target.value)}
            placeholder="https://…"
            data-component-id="inp-website-brand-video-wide"
          />
        </div>
        <div className="admin-form-group full">
          <label>Hero video (portrait)</label>
          <input
            className="admin-form-input"
            value={brand.heroVideoPortraitUrl ?? ""}
            maxLength={LIMITS.refMax}
            disabled={readOnly}
            onChange={(e) => update("heroVideoPortraitUrl", e.target.value)}
            placeholder="https://…"
            data-component-id="inp-website-brand-video-portrait"
          />
        </div>
      </div>
    </section>
  );
}
