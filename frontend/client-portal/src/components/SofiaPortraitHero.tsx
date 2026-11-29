/**
 * SofiaPortraitHero — Reusable organic iridescent explorer header modeled after
 * the "Sofia Lane" frame: an SVG luminance/alpha mask (`maskContentUnits="objectBoundingBox"`)
 * clipping the uploaded explorer portrait inside an emerald/coral liquid-glass
 * border, delicate orbital arcs, floating glossy spheres, glass pill tag,
 * Georgia serif heading, and vector verified emblem.
 */

import { useId, useRef, useState } from "react";
import type { ChangeEvent, CSSProperties, ReactElement, ReactNode } from "react";

import { caseMediaUrl, uploadClientAvatar } from "../api";
import type { CaseEnvelope, SafariCase } from "../types";

type SofiaPortraitHeroProps = {
  safariCase: SafariCase;
  proposalToken?: string | null;
  onCaseUpdated?: (envelope: CaseEnvelope) => void;
  variant?: "compact" | "editorial";
  heading?: string;
  badgeLabel?: string;
  subtitle?: string;
  tagline?: string;
  actions?: ReactNode;
  className?: string;
};

function initialsForName(name: string | null | undefined): string {
  const clean = (name || "").trim();
  if (!clean) return "EX";
  const parts = clean.split(/\s+/).filter(Boolean);
  if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase();
  return `${parts[0][0] ?? ""}${parts[parts.length - 1][0] ?? ""}`.toUpperCase();
}

export function SofiaPortraitHero({
  safariCase,
  proposalToken,
  onCaseUpdated,
  variant = "editorial",
  heading,
  badgeLabel = "Safari Explorer",
  subtitle,
  tagline,
  actions,
  className = "",
}: SofiaPortraitHeroProps): ReactElement {
  const rawId = useId();
  const safeId = rawId.replace(/[^a-zA-Z0-9_-]/g, "");
  const maskId = `sofia-blob-mask-${safeId}`;
  const gradEmeraldId = `sofia-grad-em-${safeId}`;
  const gradCoralId = `sofia-grad-co-${safeId}`;
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const [uploading, setUploading] = useState(false);
  const [uploadError, setUploadError] = useState<string | null>(null);

  const avatarUrl = caseMediaUrl(safariCase.client.avatar_url ?? null, proposalToken);
  const displayName = heading ?? safariCase.client.name ?? "Explorer";
  const initials = initialsForName(safariCase.client.name);

  async function handleFileChange(event: ChangeEvent<HTMLInputElement>): Promise<void> {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file) return;
    setUploading(true);
    setUploadError(null);
    try {
      const envelope = await uploadClientAvatar(safariCase.id, file, proposalToken);
      onCaseUpdated?.(envelope);
    } catch (err) {
      setUploadError(err instanceof Error ? err.message : "Could not upload explorer photo");
    } finally {
      setUploading(false);
    }
  }

  return (
    <section
      className={`sofia-hero sofia-hero-${variant} ${className}`.trim()}
      aria-label={`${displayName} explorer header`}
      data-component-id={`sofia-portrait-hero-${variant}`}
    >
      {/* Hidden SVG objectBoundingBox alpha mask per Modern Web Guidance complex-shapes */}
      <svg width="0" height="0" className="sofia-mask-defs" aria-hidden="true" focusable="false">
        <defs>
          <mask id={maskId} maskContentUnits="objectBoundingBox">
            <path
              d="M0.17,0.14 C0.34,0.03 0.72,0.03 0.87,0.18 C0.99,0.31 0.96,0.68 0.81,0.84 C0.67,0.99 0.34,0.96 0.19,0.82 C0.04,0.68 0.03,0.24 0.17,0.14 Z"
              fill="white"
            />
          </mask>
        </defs>
      </svg>

      <div className="sofia-stage-portrait">
        {/* Decorative iridescent glass border, orbits, and spheres */}
        <svg
          className="sofia-frame-ornaments"
          viewBox="0 0 260 250"
          fill="none"
          aria-hidden="true"
        >
          <defs>
            <linearGradient id={gradEmeraldId} x1="0%" y1="0%" x2="100%" y2="100%">
              <stop offset="0%" stopColor="#147D52" stopOpacity="0.95" />
              <stop offset="48%" stopColor="#8FD4B6" stopOpacity="0.65" />
              <stop offset="100%" stopColor="#0E4E34" stopOpacity="0.92" />
            </linearGradient>
            <linearGradient id={gradCoralId} x1="100%" y1="0%" x2="0%" y2="100%">
              <stop offset="0%" stopColor="#EE8360" stopOpacity="0.92" />
              <stop offset="55%" stopColor="#F8D2BF" stopOpacity="0.58" />
              <stop offset="100%" stopColor="#D35B39" stopOpacity="0.88" />
            </linearGradient>
          </defs>

          {/* Subtle golden orbital wire curves */}
          <ellipse
            cx="132"
            cy="126"
            rx="110"
            ry="68"
            transform="rotate(-18 132 126)"
            stroke="rgba(192, 138, 45, 0.42)"
            strokeWidth="1.2"
          />
          <ellipse
            cx="128"
            cy="128"
            rx="94"
            ry="88"
            transform="rotate(24 128 128)"
            stroke="rgba(20, 125, 82, 0.28)"
            strokeWidth="1.1"
          />

          {/* Outer iridescent liquid glass ribbon */}
          <path
            d="M44,44 C82,16 176,18 214,56 C244,86 236,174 200,210 C166,244 86,238 50,204 C16,170 12,68 44,44 Z"
            stroke={`url(#${gradEmeraldId})`}
            strokeWidth="9"
            strokeLinejoin="round"
            opacity="0.72"
          />
          <path
            d="M52,36 C96,14 186,24 220,66 C248,100 232,184 192,216 C158,242 78,230 44,194 C14,160 22,52 52,36 Z"
            stroke={`url(#${gradCoralId})`}
            strokeWidth="5"
            strokeLinejoin="round"
            opacity="0.82"
          />
          <path
            d="M48,40 C88,18 180,22 216,60 C244,90 234,178 196,212 C162,242 82,234 46,198 C16,164 18,60 48,40 Z"
            stroke="rgba(255, 255, 255, 0.72)"
            strokeWidth="1.5"
          />
        </svg>

        {/* Floating glossy 3D spheres */}
        <span className="sofia-sphere sofia-sphere-emerald-top" aria-hidden="true" />
        <span className="sofia-sphere sofia-sphere-coral-mid" aria-hidden="true" />
        <span className="sofia-sphere sofia-sphere-emerald-bottom" aria-hidden="true" />

        {/* Masked portrait surface + interactive upload trigger */}
        <button
          type="button"
          className="sofia-photo-trigger"
          onClick={() => fileInputRef.current?.click()}
          disabled={uploading}
          aria-label={avatarUrl ? "Change your explorer photo" : "Upload your explorer photo"}
          title={avatarUrl ? "Change your explorer photo" : "Upload your explorer photo"}
          data-component-id="btn-upload-explorer-photo"
        >
          <span
            className="sofia-photo-clip"
            style={
              {
                WebkitMaskImage: `url(#${maskId})`,
                maskImage: `url(#${maskId})`,
              } as CSSProperties
            }
          >
            {avatarUrl ? (
              <img
                src={avatarUrl}
                alt={`${safariCase.client.name || "Explorer"} portrait`}
                className="sofia-photo-img"
              />
            ) : (
              <span className="sofia-photo-fallback" aria-hidden="true">
                <span className="sofia-photo-initials">{initials}</span>
                <span className="sofia-photo-hint">Add photo</span>
              </span>
            )}
          </span>
          <span className="sofia-photo-cam-badge" aria-hidden="true">
            <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.1" strokeLinecap="round" strokeLinejoin="round">
              <path d="M23 19a2 2 0 0 1-2 2H3a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h4l2-3h6l2 3h4a2 2 0 0 1 2 2z" />
              <circle cx="12" cy="13" r="4" />
            </svg>
          </span>
        </button>

        {/* Glass floating tag pill on left edge */}
        <div className="sofia-glass-pill" aria-hidden="true">
          <span>{uploading ? "Uploading…" : badgeLabel}</span>
          <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round">
            <path d="M12 2L14.8 9.2L22 12L14.8 14.8L12 22L9.2 14.8L2 12L9.2 9.2Z" />
          </svg>
        </div>

        <input
          ref={fileInputRef}
          type="file"
          accept="image/jpeg,image/png,image/webp,image/*"
          className="sr-only-input"
          onChange={(e) => void handleFileChange(e)}
          aria-hidden="true"
          tabIndex={-1}
        />
      </div>

      <div className="sofia-identity">
        <div className="sofia-name-row">
          <h1
            className="sofia-name serif"
            data-component-id={variant === "editorial" ? "text-posttrip-welcome" : "text-safari-mode-welcome"}
          >
            {displayName}
          </h1>
          <span className="sofia-verified-dot" aria-label="Verified safari traveler" title="Verified safari traveler">
            <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="#fff" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
              <polyline points="20 6 9 17 4 12" />
            </svg>
          </span>
        </div>
        {subtitle && (
          <p className="sofia-subtitle" data-component-id={variant === "editorial" ? "text-posttrip-dates" : undefined}>
            {subtitle}
          </p>
        )}
        {tagline && <p className="sofia-tagline">{tagline}</p>}
        {uploadError && (
          <div className="sofia-upload-error" role="status">
            {uploadError}
          </div>
        )}
        {actions && <div className="sofia-hero-actions">{actions}</div>}
      </div>
    </section>
  );
}
