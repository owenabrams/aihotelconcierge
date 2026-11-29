/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Journey stepper. Renders strictly from `case.current_step` (never from
 * local/optimistic state) per the honest-UI contract in plan §2.13 — a
 * killed connection or stalled agent turn can never make this show a step
 * ahead of what the server has actually persisted.
 */

import type { ReactElement } from "react";

import type { SafariJourneyStep } from "../types";
import { ACTIVE_STEPS, FUTURE_STEPS } from "../types";

type StepperProps = {
  currentStep: SafariJourneyStep;
};

const ALL_STEPS = [...ACTIVE_STEPS, ...FUTURE_STEPS];

export function Stepper({ currentStep }: StepperProps): ReactElement {
  const currentIndex = ALL_STEPS.findIndex((s) => s.step === currentStep);

  return (
    <nav className="stepper" aria-label="Booking journey progress">
      <div className="track">
        {ALL_STEPS.map((entry, index) => {
          const isFuture = FUTURE_STEPS.some((s) => s.step === entry.step);
          const isDone = currentIndex >= 0 && index < currentIndex;
          const isActive = index === currentIndex;
          const classNames = ["step"];
          if (isDone) classNames.push("done");
          if (isActive) classNames.push("active");
          if (isFuture) classNames.push("future");
          return (
            <div className={classNames.join(" ")} key={entry.step}>
              <span className="bar" />
              <span className="node">{isDone ? "\u2713" : index + 1}</span>
              <div className="lbl">{entry.label}</div>
            </div>
          );
        })}
      </div>
    </nav>
  );
}
