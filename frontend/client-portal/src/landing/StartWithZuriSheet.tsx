/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * "Start with Zuri" sheet -- the one lightweight form that all three Zuri
 * touchpoints on the landing page (hero CTA, per-card contextual chips, the
 * closing Zuri chapter CTA) open on top of the page, per
 * docs/landing/BIGTEN_LANDING_PROMPT.md. Submitting creates the case through
 * the same `createCase` API call StartView.tsx uses and hands off to the
 * existing discovery form + chat drawer flow via the same `onCaseReady`
 * contract -- no page load, no separate landing-specific case-creation path.
 *
 * Accessible dialog: `role="dialog"`, `aria-modal`, a focus trap confined to
 * the panel, Escape closes it, and focus returns to the element that opened
 * it (best-effort; falls back silently if that element is gone).
 */

import { useEffect, useRef, useState } from "react";
import type { FormEvent, ReactElement } from "react";

import { createCase } from "../api";
import type { CaseEnvelope } from "../types";

export type StartWithZuriSheetProps = {
  open: boolean;
  /** Pre-fills the "tell Zuri what you're dreaming of" field -- e.g. from a
   *  card's contextual "Ask Zuri about..." chip. Every caller has a message
   *  to forward (possibly `""` for the bare hero/footer CTAs, via
   *  `openSheet` in `LandingPage.tsx`), so this is required rather than
   *  defaulted here. */
  initialMessage: string;
  onClose: () => void;
  onCaseReady: (envelope: CaseEnvelope, dreamTrip: string) => void;
  /** "Already planning with us? Resume" -- closes this sheet and switches
   *  the app to the classic StartView's resume/magic-link flow. */
  onResumeInstead: () => void;
};

const FOCUSABLE_SELECTOR =
  'button, [href], input, select, textarea, [tabindex]:not([tabindex="-1"])';

/** Combines an optional party-size line with the free-text dream-trip
 *  message into the single string forwarded to `onCaseReady` -- exported
 *  for a plain unit test (see `__tests__/StartWithZuriSheet.test.ts`) since
 *  it's pure and has no DOM/React dependency. */
export function buildDreamTripMessage(partySize: string, message: string): string {
  const trimmedMessage = message.trim();
  const trimmedParty = partySize.trim();
  const partyLine = trimmedParty ? `Party size: ${trimmedParty}.` : "";
  if (partyLine && trimmedMessage) return `${partyLine}\n\n${trimmedMessage}`;
  return partyLine || trimmedMessage;
}

export function StartWithZuriSheet({
  open,
  initialMessage,
  onClose,
  onCaseReady,
  onResumeInstead,
}: StartWithZuriSheetProps): ReactElement | null {
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [phone, setPhone] = useState("");
  const [partySize, setPartySize] = useState("2");
  const [message, setMessage] = useState(initialMessage);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const panelRef = useRef<HTMLDivElement>(null);
  const firstFieldRef = useRef<HTMLInputElement>(null);
  const previouslyFocusedRef = useRef<HTMLElement | null>(null);

  // Re-seed the message whenever a new chip prefill arrives while the sheet
  // is (re)opened -- e.g. the visitor closes the sheet from one chip and
  // opens it again from a different one.
  useEffect(() => {
    if (open) setMessage(initialMessage);
  }, [open, initialMessage]);

  useEffect(() => {
    if (!open) return undefined;
    previouslyFocusedRef.current = document.activeElement as HTMLElement | null;
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    const focusTimer = window.setTimeout(() => firstFieldRef.current?.focus(), 0);

    function onKeyDown(e: KeyboardEvent): void {
      if (e.key === "Escape") {
        e.preventDefault();
        onClose();
        return;
      }
      if (e.key !== "Tab" || !panelRef.current) return;
      const focusable = Array.from(
        panelRef.current.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR),
      ).filter((el) => !el.hasAttribute("disabled"));
      if (focusable.length === 0) return;
      const first = focusable[0];
      const last = focusable[focusable.length - 1];
      if (e.shiftKey && document.activeElement === first) {
        e.preventDefault();
        last.focus();
      } else if (!e.shiftKey && document.activeElement === last) {
        e.preventDefault();
        first.focus();
      }
    }

    document.addEventListener("keydown", onKeyDown);
    return () => {
      window.clearTimeout(focusTimer);
      document.removeEventListener("keydown", onKeyDown);
      document.body.style.overflow = previousOverflow;
      previouslyFocusedRef.current?.focus?.();
    };
  }, [open, onClose]);

  if (!open) return null;

  async function handleSubmit(e: FormEvent): Promise<void> {
    e.preventDefault();
    setSubmitting(true);
    setError(null);
    try {
      const envelope = await createCase({
        name,
        email,
        phone: phone.trim() || undefined,
        source: "website",
      });
      onCaseReady(envelope, buildDreamTripMessage(partySize, message));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Something went wrong. Please try again.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="bt-sheet" role="presentation">
      <div className="bt-sheet__backdrop" onClick={onClose} aria-hidden="true" />
      <div
        className="bt-sheet__panel"
        role="dialog"
        aria-modal="true"
        aria-labelledby="bt-sheet-title"
        ref={panelRef}
      >
        <button
          type="button"
          className="bt-sheet__close"
          onClick={onClose}
          aria-label="Close"
          data-component-id="btn-close-zuri-sheet"
        >
          &times;
        </button>
        <h2 id="bt-sheet-title" className="bt-sheet__title serif">
          Plan my safari with Zuri
        </h2>
        <p className="bt-sheet__sub">
          Tell Zuri a little about you and your trip. This starts a private conversation — no
          account, no obligation.
        </p>

        {error && <p className="bt-sheet__error">{error}</p>}

        <form onSubmit={(e) => void handleSubmit(e)} className="bt-sheet__form">
          <div className="bt-sheet__field">
            <label htmlFor="bt-sheet-name">Your name</label>
            <input
              id="bt-sheet-name"
              ref={firstFieldRef}
              data-component-id="input-landing-name"
              value={name}
              onChange={(e) => setName(e.target.value)}
              required
            />
          </div>
          <div className="bt-sheet__field">
            <label htmlFor="bt-sheet-email">Email</label>
            <input
              id="bt-sheet-email"
              type="email"
              autoComplete="email"
              data-component-id="input-landing-email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              required
            />
          </div>
          <div className="bt-sheet__field">
            <label htmlFor="bt-sheet-phone">WhatsApp / Phone (optional)</label>
            <input
              id="bt-sheet-phone"
              type="tel"
              inputMode="tel"
              autoComplete="tel"
              placeholder="+256 772 123 456"
              data-component-id="input-landing-phone"
              value={phone}
              onChange={(e) => setPhone(e.target.value)}
            />
            <span className="field-hint">
              For fast itinerary, permit &amp; WhatsApp updates if email is delayed.
            </span>
          </div>
          <div className="bt-sheet__field">
            <label htmlFor="bt-sheet-party-size">Party size</label>
            <input
              id="bt-sheet-party-size"
              type="number"
              min={1}
              data-component-id="input-landing-party-size"
              value={partySize}
              onChange={(e) => setPartySize(e.target.value)}
            />
          </div>
          <div className="bt-sheet__field">
            <label htmlFor="bt-sheet-message">Tell Zuri what you're dreaming of (optional)</label>
            <textarea
              id="bt-sheet-message"
              data-component-id="input-landing-message"
              value={message}
              onChange={(e) => setMessage(e.target.value)}
              placeholder="e.g. Gorilla trekking in Uganda, two of us, next July…"
              rows={3}
            />
          </div>
          <button
            className="bt-landing__btn-primary"
            type="submit"
            disabled={submitting}
            data-component-id="btn-submit-landing-sheet"
          >
            {submitting ? "Starting…" : "Start my safari journey"}
          </button>
        </form>

        <button
          type="button"
          className="bt-sheet__resume-link"
          onClick={onResumeInstead}
          data-component-id="btn-landing-resume-instead"
        >
          Already planning with us? Resume
        </button>
      </div>
    </div>
  );
}
