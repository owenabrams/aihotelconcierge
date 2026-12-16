/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Authored directed replay (plan Task 16), client side.
 *
 * Surfaces the server-authored Nepal-style shot list as a coordinate-free,
 * textual sequence that stays complete under reduced motion (no automatic
 * camera travel or autoplay) and in 2D. When motion is allowed it steps the
 * main journey to each authored stop; the immersive renderer applies the
 * sibling camera plan for terrain-clamped travel and transitions.
 */

import { useEffect, useMemo, useState } from "react";
import type { ReactElement } from "react";

import { getReplayShots } from "../api";
import type { AuthoredReplayShot, JourneyStoryPage } from "../types";
import { reducedMotionSequence } from "./authoredSceneModel";

type Props = {
  caseId: string;
  proposalToken?: string | null;
  reducedMotion: boolean;
  story: JourneyStoryPage | null;
  onSelectStop: (stopId: string) => void;
};

export function DirectedReplay({ caseId, proposalToken, reducedMotion, story, onSelectStop }: Props): ReactElement | null {
  const [shots, setShots] = useState<AuthoredReplayShot[] | null>(null);
  const [disabled, setDisabled] = useState(false);

  useEffect(() => {
    let cancelled = false;
    setShots(null);
    setDisabled(false);
    if (!story) return undefined;
    void getReplayShots(caseId, proposalToken)
      .then((response) => {
        if (cancelled) return;
        setShots(response.replay && response.replay.status === "published" ? response.shots : []);
      })
      .catch(() => {
        if (cancelled) return;
        setDisabled(true);
        setShots([]);
      });
    return () => {
      cancelled = true;
    };
  }, [caseId, proposalToken, story]);

  const cards = useMemo(() => {
    if (!story || !shots) return [];
    return reducedMotionSequence(shots, story);
  }, [shots, story]);

  if (shots == null || cards.length === 0) return null;

  return (
    <section className="journey-directed" aria-label="Authored directed replay">
      <p className="journey-eyebrow">Directed replay</p>
      <h2>{reducedMotion ? "Journey memories" : "Cinematic journey"}</h2>
      {disabled ? (
        <p className="journey-directed-unavailable" role="status">
          Authored replay is unavailable right now. Your complete 2D journey is below.
        </p>
      ) : (
        <ol className="journey-directed-list">
          {cards.map((card) => {
            const cleanTitle =
              card.title && card.title.trim().toLowerCase() !== card.label.trim().toLowerCase()
                ? card.title.replace(/_/g, " ").trim()
                : null;
            return (
              <li key={card.ordinal} className="journey-directed-card">
                <span className="journey-directed-kind">{card.label}</span>
                {cleanTitle ? (
                  <span className="journey-directed-title"> · {cleanTitle}</span>
                ) : null}
                {!reducedMotion ? (
                  <button
                    type="button"
                    onClick={() => { if (card.stopId) onSelectStop(card.stopId); }}
                    disabled={!card.stopId}
                    data-component-id="journey-directed-jump"
                  >
                    Jump
                  </button>
                ) : null}
              </li>
            );
          })}
        </ol>
      )}
      {reducedMotion ? (
        <p className="journey-directed-note">Reduced motion is on — memories are listed without camera travel.</p>
      ) : null}
    </section>
  );
}
