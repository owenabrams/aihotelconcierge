import type { ReactElement } from "react";

import type { ReplayDay } from "./replayController";
import type { InTripBundle } from "./TodaysStory";

type Props = {
  days: ReplayDay[];
  selectedDayId: string | null;
  onSelectDay: (dayId: string) => void;
};

/** The narrative ladder stays usable whether or not a map renderer is available. */
export function ContextBundles({ days, selectedDayId, onSelectDay }: Props): ReactElement {
  return (
    <nav className="journey-context" aria-label="Journey chapters">
      <p className="journey-eyebrow">Your journey</p>
      <ol>
        {days.map((day) => (
          <li key={day.id}>
            <button
              type="button"
              aria-current={day.id === selectedDayId ? "step" : undefined}
              onClick={() => onSelectDay(day.id)}
              data-component-id={`journey-chapter-${day.id}`}
            >
              <strong>{day.label}</strong>
              <span>{day.stops.length} {day.stops.length === 1 ? "memory" : "memories"}</span>
            </button>
          </li>
        ))}
      </ol>
    </nav>
  );
}

type InTripProps = {
  selected: InTripBundle;
  onSelect: (bundle: InTripBundle) => void;
};

/** Traveler-language map context. These tabs only change presentation; they never request permission. */
export function InTripContextBundles({ selected, onSelect }: InTripProps): ReactElement {
  const bundles: Array<{ id: InTripBundle; label: string }> = [
    { id: "my_day", label: "My day" },
    { id: "wildlife", label: "Wildlife & places" },
    { id: "essentials", label: "Travel essentials" },
  ];
  return (
    <nav className="intrip-context-bundles" aria-label="Map context">
      {bundles.map((bundle) => (
        <button
          key={bundle.id}
          type="button"
          aria-pressed={bundle.id === selected}
          data-component-id={`bundle-${bundle.id.replace("_", "-")}`}
          onClick={() => onSelect(bundle.id)}
        >
          {bundle.label}
        </button>
      ))}
    </nav>
  );
}
