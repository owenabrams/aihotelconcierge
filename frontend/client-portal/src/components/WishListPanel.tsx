/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Feature 4 — collapsible wish-list panel rendered at the top of the Orb chat
 * drawer, below the context chip. The items come from `safariCase.wishlist`
 * (the authoritative case payload — the `add_to_wishlist` tool appends them
 * server-side), and each is shown as a checkable list item so the client can
 * mark off what they're set on. The checked state is local UI state (not
 * persisted); the items themselves are the source of truth.
 */

import { useState } from "react";
import type { ReactElement } from "react";

type WishListPanelProps = {
  items: string[];
  defaultExpanded?: boolean;
};

export function WishListPanel({ items, defaultExpanded = false }: WishListPanelProps): ReactElement | null {
  const [expanded, setExpanded] = useState(defaultExpanded);
  const [checked, setChecked] = useState<Record<string, boolean>>({});

  if (!items || items.length === 0) return null;

  function toggle(item: string): void {
    setChecked((prev) => ({ ...prev, [item]: !prev[item] }));
  }

  return (
    <section className="wishlist" aria-label="Your safari wish list" data-component-id="panel-wishlist">
      <button
        type="button"
        className="wishlist-head"
        aria-expanded={expanded}
        aria-controls="wishlist-items"
        data-component-id="btn-wishlist-toggle"
        onClick={() => setExpanded((v) => !v)}
      >
        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" aria-hidden="true">
          <path
            d="M12 21s-7-4.35-7-10a4 4 0 0 1 7-2.65A4 4 0 0 1 19 11c0 5.65-7 10-7 10Z"
            stroke="#B4552D"
            strokeWidth="2"
            strokeLinejoin="round"
          />
        </svg>
        <span className="serif">Your wish list</span>
        <span className="wishlist-count">{items.length}</span>
        <svg
          className={`wishlist-chev${expanded ? " open" : ""}`}
          width="12"
          height="12"
          viewBox="0 0 24 24"
          fill="none"
          aria-hidden="true"
        >
          <path d="M6 9l6 6 6-6" stroke="#6e5f49" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
        </svg>
      </button>
      {expanded && (
        <ul className="wishlist-items" id="wishlist-items">
          {items.map((item) => (
            <li key={item}>
              <label className={`wishlist-item${checked[item] ? " checked" : ""}`}>
                <input
                  type="checkbox"
                  data-component-id={`check-wishlist-${item.slice(0, 16)}`}
                  checked={!!checked[item]}
                  onChange={() => toggle(item)}
                />
                <span className="wishlist-box" aria-hidden="true">
                  <svg width="10" height="10" viewBox="0 0 24 24" fill="none">
                    <path d="M5 12l4 4 10-10" stroke="#fff" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round" />
                  </svg>
                </span>
                <span className="wishlist-text">{item}</span>
              </label>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
