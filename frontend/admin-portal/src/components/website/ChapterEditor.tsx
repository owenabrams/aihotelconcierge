/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Single chapter editor: number/navLabel/title/kicker/intro plus its ordered
 * card list. Cards can be reordered (arrows + native drag handles), added, and
 * removed. Each chapter must keep at least one card (backend `cards` min 1).
 */

import { useState } from "react";

import type { LandingChapter } from "@wanderlust/landing/schema";

import { CardEditor } from "./CardEditor";
import { LIMITS, emptyCard, move } from "./websiteForm";

interface ChapterEditorProps {
  chapter: LandingChapter;
  onChange: (chapter: LandingChapter) => void;
  readOnly: boolean;
}

export function ChapterEditor({ chapter, onChange, readOnly }: ChapterEditorProps) {
  const [dragIndex, setDragIndex] = useState<number | null>(null);

  function patch(p: Partial<LandingChapter>) {
    onChange({ ...chapter, ...p });
  }

  function setCards(cards: LandingChapter["cards"]) {
    onChange({ ...chapter, cards });
  }

  function updateCard(index: number, card: LandingChapter["cards"][number]) {
    setCards(chapter.cards.map((c, i) => (i === index ? card : c)));
  }

  function addCard() {
    setCards([...chapter.cards, emptyCard()]);
  }

  function removeCard(index: number) {
    setCards(chapter.cards.filter((_, i) => i !== index));
  }

  function moveCard(from: number, to: number) {
    setCards(move(chapter.cards, from, to));
  }

  function onCardDrop(target: number) {
    if (dragIndex !== null && dragIndex !== target) moveCard(dragIndex, target);
    setDragIndex(null);
  }

  return (
    <div className="ws-chapter-editor">
      <div className="admin-form-row">
        <div className="admin-form-group">
          <label>Number</label>
          <input
            className="admin-form-input"
            value={chapter.number}
            disabled={readOnly}
            onChange={(e) => patch({ number: e.target.value })}
            placeholder="02"
            data-component-id="inp-website-chapter-number"
          />
        </div>
        <div className="admin-form-group">
          <label>Nav label</label>
          <input
            className="admin-form-input"
            value={chapter.navLabel}
            maxLength={LIMITS.chapterNavLabelMax}
            disabled={readOnly}
            onChange={(e) => patch({ navLabel: e.target.value })}
            placeholder="The Bush"
            data-component-id="inp-website-chapter-navlabel"
          />
        </div>
        <div className="admin-form-group">
          <label>Title</label>
          <input
            className="admin-form-input"
            value={chapter.title}
            maxLength={LIMITS.chapterTitleMax}
            disabled={readOnly}
            onChange={(e) => patch({ title: e.target.value })}
            data-component-id="inp-website-chapter-title"
          />
        </div>
        <div className="admin-form-group">
          <label>Kicker</label>
          <input
            className="admin-form-input"
            value={chapter.kicker}
            maxLength={LIMITS.chapterKickerMax}
            disabled={readOnly}
            onChange={(e) => patch({ kicker: e.target.value })}
            data-component-id="inp-website-chapter-kicker"
          />
        </div>
      </div>

      <div className="admin-form-group">
        <label>
          Intro <span className="ws-count">{chapter.intro.length}/{LIMITS.chapterIntroMax}</span>
        </label>
        <textarea
          className="admin-form-textarea"
          value={chapter.intro}
          maxLength={LIMITS.chapterIntroMax}
          disabled={readOnly}
          rows={3}
          onChange={(e) => patch({ intro: e.target.value })}
          data-component-id="inp-website-chapter-intro"
        />
      </div>

      <div className="ws-card-list">
        {chapter.cards.map((card, i) => (
          <div
            className="ws-card-row"
            key={card.id}
            draggable={!readOnly}
            onDragStart={() => setDragIndex(i)}
            onDragOver={(e) => e.preventDefault()}
            onDrop={() => onCardDrop(i)}
            data-component-id={`card-row-${i}`}
          >
            <div className="ws-row-controls">
              <span className="ws-drag-handle" aria-hidden="true">
                ⠿
              </span>
              <button
                className="icon-btn"
                type="button"
                onClick={() => moveCard(i, i - 1)}
                disabled={readOnly || i === 0}
                aria-label="Move card up"
                data-component-id={`btn-website-card-up-${i}`}
              >
                ↑
              </button>
              <button
                className="icon-btn"
                type="button"
                onClick={() => moveCard(i, i + 1)}
                disabled={readOnly || i === chapter.cards.length - 1}
                aria-label="Move card down"
                data-component-id={`btn-website-card-down-${i}`}
              >
                ↓
              </button>
            </div>

            <div className="ws-row-main">
              <div className="ws-row-head">
                <span className="ws-card-number">Card {i + 1}</span>
                <button
                  className="icon-btn-danger"
                  type="button"
                  onClick={() => removeCard(i)}
                  disabled={readOnly || chapter.cards.length <= 1}
                  aria-label={`Remove card ${i + 1}`}
                  data-component-id={`btn-website-card-remove-${i}`}
                >
                  ✕
                </button>
              </div>
              <CardEditor card={card} onChange={(c) => updateCard(i, c)} readOnly={readOnly} />
            </div>
          </div>
        ))}
      </div>

      <button
        className="admin-btn-ghost"
        type="button"
        onClick={addCard}
        disabled={readOnly}
        data-component-id="btn-website-card-add"
      >
        + Add card
      </button>
    </div>
  );
}
