/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Single landing-card editor: kicker, title, body, the embedded "Ask Zuri
 * about…" chip, and — since Phase 2 — the card image + ordered gallery, both
 * picked from the shared website media library (or uploaded inline).
 */

import { useState } from "react";

import type { LandingCard, LandingImage } from "@wanderlust/landing/schema";

import { WebsiteMediaPicker } from "./WebsiteMediaPicker";
import { LIMITS, move } from "./websiteForm";

interface CardEditorProps {
  card: LandingCard;
  onChange: (card: LandingCard) => void;
  readOnly: boolean;
}

export function CardEditor({ card, onChange, readOnly }: CardEditorProps) {
  const [picker, setPicker] = useState<"image" | "gallery" | null>(null);

  function patch(p: Partial<LandingCard>) {
    onChange({ ...card, ...p });
  }

  function patchChip(p: Partial<LandingCard["chip"]>) {
    onChange({ ...card, chip: { ...card.chip, ...p } });
  }

  function landingImage(src800: string, src1600: string, alt: string): LandingImage {
    return { src800, src1600, alt };
  }

  function onImageSelect(src800: string, src1600: string, alt: string) {
    patch({ image: landingImage(src800, src1600, alt) });
    setPicker(null);
  }

  function onGallerySelect(src800: string, src1600: string, alt: string) {
    patch({ gallery: [...(card.gallery ?? []), landingImage(src800, src1600, alt)] });
    setPicker(null);
  }

  const gallery = card.gallery ?? [];
  const galleryFull = gallery.length >= LIMITS.galleryMax;

  return (
    <div className="ws-card-editor">
      <div className="admin-form-group">
        <label>Kicker</label>
        <input
          className="admin-form-input"
          value={card.kicker}
          maxLength={LIMITS.cardKickerMax}
          disabled={readOnly}
          onChange={(e) => patch({ kicker: e.target.value })}
          placeholder="CHAPTER 02 · THE BUSH"
          data-component-id="inp-website-card-kicker"
        />
      </div>
      <div className="admin-form-group">
        <label>Title</label>
        <input
          className="admin-form-input"
          value={card.title}
          maxLength={LIMITS.cardTitleMax}
          disabled={readOnly}
          onChange={(e) => patch({ title: e.target.value })}
          data-component-id="inp-website-card-title"
        />
      </div>
      <div className="admin-form-group">
        <label>
          Body <span className="ws-count">{card.body.length}/{LIMITS.cardBodyMax}</span>
        </label>
        <textarea
          className="admin-form-textarea"
          value={card.body}
          maxLength={LIMITS.cardBodyMax}
          disabled={readOnly}
          rows={4}
          onChange={(e) => patch({ body: e.target.value })}
          data-component-id="inp-website-card-body"
        />
      </div>

      <div className="ws-media-panel">
        <strong className="ws-subhead">Card image</strong>
        {card.image ? (
          <div className="ws-media-row">
            <img className="ws-media-preview" src={card.image.src800} alt={card.image.alt} />
            {!readOnly && (
              <div className="ws-media-actions">
                <button className="admin-btn-ghost" onClick={() => setPicker("image")} data-component-id="btn-website-card-image-change">
                  Change
                </button>
                <button className="admin-btn-ghost" onClick={() => patch({ image: undefined })} data-component-id="btn-website-card-image-remove">
                  Remove
                </button>
              </div>
            )}
          </div>
        ) : (
          !readOnly && (
            <button className="admin-btn-ghost" onClick={() => setPicker("image")} data-component-id="btn-website-card-image-add">
              Add image
            </button>
          )
        )}
      </div>

      <div className="ws-media-panel">
        <strong className="ws-subhead">
          Gallery <span className="ws-count">{gallery.length}/{LIMITS.galleryMax}</span>
        </strong>
        {gallery.length > 0 && (
          <div className="media-grid">
            {gallery.map((img, i) => (
              <div className="media-thumb" key={`${img.src800}-${i}`} data-component-id={`website-card-gallery-${i}`}>
                <div className="media-thumb-img">
                  <img src={img.src800} alt={img.alt} loading="lazy" />
                </div>
                {!readOnly && (
                  <div className="ws-media-actions">
                    <button
                      className="admin-btn-ghost"
                      onClick={() => patch({ gallery: move(gallery, i, i - 1) })}
                      disabled={i === 0}
                      aria-label="Move up"
                      data-component-id={`website-card-gallery-up-${i}`}
                    >
                      ↑
                    </button>
                    <button
                      className="admin-btn-ghost"
                      onClick={() => patch({ gallery: move(gallery, i, i + 1) })}
                      disabled={i === gallery.length - 1}
                      aria-label="Move down"
                      data-component-id={`website-card-gallery-down-${i}`}
                    >
                      ↓
                    </button>
                    <button
                      className="icon-btn-danger"
                      onClick={() => patch({ gallery: gallery.filter((_, j) => j !== i) })}
                      aria-label="Remove from gallery"
                      data-component-id={`website-card-gallery-remove-${i}`}
                    >
                      ✕
                    </button>
                  </div>
                )}
              </div>
            ))}
          </div>
        )}
        {!readOnly && !galleryFull && (
          <button className="admin-btn-ghost" onClick={() => setPicker("gallery")} data-component-id="btn-website-card-gallery-add">
            Add to gallery
          </button>
        )}
      </div>

      <div className="ws-chip-editor">
        <strong className="ws-subhead">Ask Zuri chip</strong>
        <div className="admin-form-group">
          <label>Label</label>
          <input
            className="admin-form-input"
            value={card.chip.label}
            maxLength={LIMITS.chipLabelMax}
            disabled={readOnly}
            onChange={(e) => patchChip({ label: e.target.value })}
            data-component-id="inp-website-card-chip-label"
          />
        </div>
        <div className="admin-form-group">
          <label>Message</label>
          <textarea
            className="admin-form-textarea"
            value={card.chip.message}
            maxLength={LIMITS.chipMessageMax}
            disabled={readOnly}
            rows={2}
            onChange={(e) => patchChip({ message: e.target.value })}
            data-component-id="inp-website-card-chip-message"
          />
        </div>
      </div>

      <WebsiteMediaPicker
        open={picker !== null}
        title={picker === "gallery" ? "Add to gallery" : "Card image"}
        kind="image"
        requireAlt
        onClose={() => setPicker(null)}
        onSelect={(media, alt) => {
          if (picker === "gallery") onGallerySelect(media.urls.src800, media.urls.src1600, alt);
          else onImageSelect(media.urls.src800, media.urls.src1600, alt);
        }}
      />
    </div>
  );
}
