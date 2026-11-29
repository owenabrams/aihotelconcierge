/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Airbnb DLS Live Map Edit Toolbar.
 * Floating frosted-glass dock for in-map trail & beat manipulation.
 */

import { useState, useEffect } from "react";
import type { ReactElement } from "react";
import "./MapEditToolbar.css";

type Props = {
  isEditMode: boolean;
  onToggleEditMode: () => void;
  isSnappingEnabled?: boolean;
  onToggleSnapping?: () => void;
  canUndo?: boolean;
  canRedo?: boolean;
  onUndo?: () => void;
  onRedo?: () => void;
  isSaving?: boolean;
  activeStopsCount?: number;
  onResetSnap?: () => void;
};

export function MapEditToolbar({
  isEditMode,
  onToggleEditMode,
  canUndo = false,
  canRedo = false,
  onUndo,
  onRedo,
  isSaving = false,
  activeStopsCount = 0,
  onResetSnap,
}: Props): ReactElement | null {
  const [showHint, setShowHint] = useState(false);

  useEffect(() => {
    if (isEditMode) {
      setShowHint(true);
      const timer = setTimeout(() => setShowHint(false), 5000);
      return () => clearTimeout(timer);
    }
  }, [isEditMode]);

  // Keyboard shortcut listener: Cmd+Z (undo) and Cmd+Shift+Z (redo)
  useEffect(() => {
    if (!isEditMode) return;
    const handleKeyDown = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "z") {
        if (e.shiftKey) {
          e.preventDefault();
          if (canRedo && onRedo) onRedo();
        } else {
          e.preventDefault();
          if (canUndo && onUndo) onUndo();
        }
      }
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [isEditMode, canUndo, canRedo, onUndo, onRedo]);

  if (!isEditMode) return null;

  return (
    <div className="map-edit-toolbar-container" role="toolbar" aria-label="Live map route & beat editor">
      <div className="map-edit-pill-dock">
        <div className="map-edit-active-group">
          <span
            className="map-edit-snap-badge is-freeform"
            title="Direct 1:1 freeform precision. Move pins and trail ropes anywhere over rivers, waterfalls, or mountain peaks without snapping."
          >
            📍 Freeform Precision
          </span>

          {onResetSnap && (
            <button
              type="button"
              className="map-edit-snap-badge is-freeform"
              onClick={onResetSnap}
              title="Reset custom bends and re-align trail directly through waypoints"
              style={{ cursor: "pointer" }}
            >
              🪢 Reset Trail
            </button>
          )}

          <button
            type="button"
            className="map-edit-history-btn"
            onClick={onUndo}
            disabled={!canUndo}
            title="Undo previous move (Cmd+Z)"
            aria-label="Undo"
          >
            ↺
          </button>

          <button
            type="button"
            className="map-edit-history-btn"
            onClick={onRedo}
            disabled={!canRedo}
            title="Redo previous move (Shift+Cmd+Z)"
            aria-label="Redo"
          >
            ↻
          </button>

          <div className={`map-edit-status-pill ${isSaving ? "is-saving" : "is-saved"}`}>
            {isSaving ? "⏳ Saving..." : "✓ Saved"}
          </div>

          <button
            type="button"
            className="map-edit-done-btn"
            onClick={onToggleEditMode}
            title="Save all changes and return to smooth exploration mode"
          >
            Done
          </button>
        </div>
      </div>

      {showHint && (
        <div className="map-edit-hint-toast">
          🪢 Move pins anywhere (rivers, falls, camps) · Bend golden rope knots · Click cards to edit media
        </div>
      )}
    </div>
  );
}
