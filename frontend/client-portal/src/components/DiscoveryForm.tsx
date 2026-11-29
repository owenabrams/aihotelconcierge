/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Feature 2 — pre-chat discovery questions. Before the Orb chat drawer opens
 * for the first time (INQUIRY_RECEIVED), the client answers 3–4 quick
 * preference questions. Answers are stored in localStorage per case and are
 * NEVER persisted to the server — instead they're injected into the client's
 * first chat message as structured context, so Zuri reads them and folds them
 * into `match_packages` scoring. Rendered as a centered card overlay (the chat
 * drawer is closed while this is shown).
 */

import { useState } from "react";
import type { ReactElement } from "react";

export type DiscoveryAnswers = {
  matters: string;
  milestone: string;
  pace: string;
  mustSee: string;
};

type DiscoveryFormProps = {
  /** The dream-trip text the client typed on the Start screen (may be empty). */
  dreamTrip: string;
  onSubmit: (answers: DiscoveryAnswers) => void;
  onSkip: () => void;
};

const MATTERS_OPTIONS = ["Wildlife density", "Luxury lodges", "Cultural experiences", "Photography"];
const MILESTONE_OPTIONS = ["Honeymoon", "Anniversary", "Birthday", "Just because"];
const PACE_OPTIONS = ["Packed itinerary", "Balanced", "Relaxed"];

/** Turn the captured answers (+ any dream-trip text) into the structured first
 *  chat message Zuri reads. The bracketed block is the structured context the
 *  agent folds into matching; the dream-trip text follows as the client's own
 *  words. */
export function formatDiscoveryMessage(answers: DiscoveryAnswers, dreamTrip: string): string {
  const lines = [
    "[Discovery preferences]",
    `What matters most: ${answers.matters}.`,
    `Milestone: ${answers.milestone}.`,
    `Ideal pace: ${answers.pace}.`,
  ];
  if (answers.mustSee.trim()) {
    lines.push(`Must-see animals or experiences: ${answers.mustSee.trim()}.`);
  }
  const block = lines.join(" ");
  const trip = dreamTrip.trim();
  return trip ? `${block}\n\n${trip}` : block;
}

function RadioRow({
  question,
  options,
  value,
  onPick,
}: {
  question: string;
  options: string[];
  value: string;
  onPick: (opt: string) => void;
}): ReactElement {
  return (
    <fieldset className="disc-field">
      <legend className="disc-q serif">{question}</legend>
      <div className="disc-options">
        {options.map((opt) => (
          <button
            type="button"
            key={opt}
            className={`disc-opt${value === opt ? " selected" : ""}`}
            aria-pressed={value === opt}
            data-component-id={`btn-discovery-${question.replace(/\s+/g, "-").toLowerCase()}-${opt.replace(/\s+/g, "-").toLowerCase()}`}
            onClick={() => onPick(opt)}
          >
            {opt}
          </button>
        ))}
      </div>
    </fieldset>
  );
}

export function DiscoveryForm({ dreamTrip, onSubmit, onSkip }: DiscoveryFormProps): ReactElement {
  const [matters, setMatters] = useState("");
  const [milestone, setMilestone] = useState("");
  const [pace, setPace] = useState("");
  const [mustSee, setMustSee] = useState("");

  const ready = matters && milestone && pace;

  function handleSubmit(): void {
    if (!ready) return;
    onSubmit({ matters, milestone, pace, mustSee });
  }

  return (
    <div className="disc-overlay" role="dialog" aria-modal="true" aria-label="Tell us what matters most">
      <div className="disc-card">
        <p className="disc-eyebrow">Before we begin</p>
        <h2 className="disc-title serif">A few quick questions</h2>
        <p className="disc-sub">This helps Zuri tailor your safari from the very first message.</p>

        <RadioRow question="What matters most?" options={MATTERS_OPTIONS} value={matters} onPick={setMatters} />
        <RadioRow question="Are you celebrating a milestone?" options={MILESTONE_OPTIONS} value={milestone} onPick={setMilestone} />
        <RadioRow question="What's your ideal pace?" options={PACE_OPTIONS} value={pace} onPick={setPace} />

        <fieldset className="disc-field">
          <legend className="disc-q serif">Any must-see animals or experiences?</legend>
          <input
            type="text"
            className="disc-text"
            data-component-id="input-discovery-must-see"
            placeholder="e.g. gorillas, a hot air balloon ride, the Great Migration"
            value={mustSee}
            onChange={(e) => setMustSee(e.target.value)}
          />
        </fieldset>

        <div className="disc-actions">
          <button type="button" className="disc-skip" data-component-id="btn-discovery-skip" onClick={onSkip}>
            Skip for now
          </button>
          <button
            type="button"
            className="disc-submit"
            data-component-id="btn-discovery-submit"
            disabled={!ready}
            onClick={handleSubmit}
          >
            Start chatting
          </button>
        </div>
        {dreamTrip.trim() && <p className="disc-dream">We'll also share your note: “{dreamTrip.trim()}”</p>}
      </div>
    </div>
  );
}
