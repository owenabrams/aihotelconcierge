/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Chapters list editor: ordered chapter rows (accordion) with drag + arrow
 * reordering, add/remove, and an inline {@link ChapterEditor} for the expanded
 * chapter. At least one chapter is always kept (backend `chapters` min 1).
 */

import { useState } from "react";

import type { LandingChapter } from "@wanderlust/landing/schema";

import { ChapterEditor } from "./ChapterEditor";
import { emptyChapter, move } from "./websiteForm";

interface ChaptersEditorProps {
  chapters: LandingChapter[];
  onChange: (chapters: LandingChapter[]) => void;
  readOnly: boolean;
}

export function ChaptersEditor({ chapters, onChange, readOnly }: ChaptersEditorProps) {
  const [expandedId, setExpandedId] = useState<string | null>(null);
  const [dragIndex, setDragIndex] = useState<number | null>(null);

  function updateChapter(id: string, chapter: LandingChapter) {
    onChange(chapters.map((c) => (c.id === id ? chapter : c)));
  }

  function add() {
    const chapter = emptyChapter(undefined, String(chapters.length + 1).padStart(2, "0"));
    onChange([...chapters, chapter]);
    setExpandedId(chapter.id);
  }

  function remove(id: string) {
    onChange(chapters.filter((c) => c.id !== id));
    if (expandedId === id) setExpandedId(null);
  }

  function moveChapter(from: number, to: number) {
    onChange(move(chapters, from, to));
  }

  function onDrop(target: number) {
    if (dragIndex !== null && dragIndex !== target) moveChapter(dragIndex, target);
    setDragIndex(null);
  }

  return (
    <section className="ws-editor">
      <div className="ws-editor-head">
        <h3>Chapters</h3>
        <p className="admin-form-hint">
          The scroll chapters on the landing page. Drag rows (or use the arrows) to
          reorder; expand a chapter to edit its copy and cards.
        </p>
      </div>

      <div className="ws-chapter-list">
        {chapters.map((chapter, i) => {
          const expanded = expandedId === chapter.id;
          return (
            <div
              className={`ws-chapter-row${expanded ? " expanded" : ""}`}
              key={chapter.id}
              draggable={!readOnly}
              onDragStart={() => setDragIndex(i)}
              onDragOver={(e) => e.preventDefault()}
              onDrop={() => onDrop(i)}
              data-component-id={`chapter-row-${i}`}
            >
              <div className="ws-chapter-row-head">
                <div className="ws-row-controls">
                  <span className="ws-drag-handle" aria-hidden="true">
                    ⠿
                  </span>
                  <button
                    className="icon-btn"
                    type="button"
                    onClick={() => moveChapter(i, i - 1)}
                    disabled={readOnly || i === 0}
                    aria-label="Move chapter up"
                    data-component-id={`btn-website-chapter-up-${i}`}
                  >
                    ↑
                  </button>
                  <button
                    className="icon-btn"
                    type="button"
                    onClick={() => moveChapter(i, i + 1)}
                    disabled={readOnly || i === chapters.length - 1}
                    aria-label="Move chapter down"
                    data-component-id={`btn-website-chapter-down-${i}`}
                  >
                    ↓
                  </button>
                </div>

                <button
                  className="ws-chapter-toggle"
                  type="button"
                  onClick={() => setExpandedId(expanded ? null : chapter.id)}
                  data-component-id={`btn-website-chapter-toggle-${i}`}
                >
                  <span className="ws-chapter-number">{chapter.number}</span>
                  <span className="ws-chapter-label">
                    {chapter.title || chapter.navLabel || "Untitled chapter"}
                  </span>
                  <span className="ws-chapter-cards">{chapter.cards.length} cards</span>
                  <span className="ws-chevron" aria-hidden="true">
                    {expanded ? "▾" : "▸"}
                  </span>
                </button>

                <button
                  className="icon-btn-danger"
                  type="button"
                  onClick={() => remove(chapter.id)}
                  disabled={readOnly || chapters.length <= 1}
                  aria-label={`Remove chapter ${i + 1}`}
                  data-component-id={`btn-website-chapter-remove-${i}`}
                >
                  ✕
                </button>
              </div>

              {expanded && (
                <ChapterEditor
                  chapter={chapter}
                  onChange={(c) => updateChapter(chapter.id, c)}
                  readOnly={readOnly}
                />
              )}
            </div>
          );
        })}
      </div>

      <button
        className="admin-btn-ghost"
        type="button"
        onClick={add}
        disabled={readOnly}
        data-component-id="btn-website-chapter-add"
      >
        + Add chapter
      </button>
    </section>
  );
}
