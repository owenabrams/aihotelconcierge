import { useEffect, useState } from "react";
import type { ReactElement } from "react";

import type { JourneyStorySegment } from "../types";
import { ContextBundles } from "./ContextBundles";
import type { ReplayStop } from "./journeyReplayModel";
import type { ReplayDay } from "./replayController";
import { SelectedMemoryCard } from "./SelectedMemoryCard";
import { SourceStatus } from "./SourceStatus";
import type { JourneyStoryState } from "./JourneyStoryProvider";

type Props = {
  state: JourneyStoryState;
  days: ReplayDay[];
  selectedDayId: string | null;
  selectedStop: ReplayStop | null;
  selectedStopId: string | null;
  overview: boolean;
  onSelectDay: (dayId: string) => void;
  onSelectStop: (stopId: string) => void;
  onInteraction: () => void;
};

function useOnline(): boolean {
  const [online, setOnline] = useState(() => typeof navigator === "undefined" || navigator.onLine);
  useEffect(() => {
    const update = () => setOnline(navigator.onLine);
    window.addEventListener("online", update);
    window.addEventListener("offline", update);
    return () => {
      window.removeEventListener("online", update);
      window.removeEventListener("offline", update);
    };
  }, []);
  return online;
}

function segmentLabel(segment: JourneyStorySegment): string {
  if (segment.kind === "recorded") return "Recorded route segment";
  if (segment.kind === "estimated") return "Estimated connection";
  return "Planned itinerary connection";
}

/** Complete 2D replay content; a map engine is intentionally not required. */
export function JourneyReplay2D({
  state,
  days,
  selectedDayId,
  selectedStop,
  selectedStopId,
  overview,
  onSelectDay,
  onSelectStop,
  onInteraction,
}: Props): ReactElement {
  const online = useOnline();
  const selectedDay = days.find((day) => day.id === selectedDayId) ?? null;
  const displayedStops = overview ? days.flatMap((day) => day.stops) : selectedDay?.stops ?? [];
  const segments = state.story?.segments ?? [];

  return (
    <div className="journey-replay-2d">
      <aside className="journey-sidebar">
        <ContextBundles days={days} selectedDayId={selectedDayId} onSelectDay={onSelectDay} />
        <SourceStatus sources={state.story?.sources ?? []} />
      </aside>

      <section className="journey-stage" aria-label="Journey route and selected memory">
        <div className="journey-hierarchy">
          <span>Journey overview</span>{overview ? <><b>›</b><strong>Full route</strong></> : <><b>›</b><span>{selectedDay?.label ?? "Select a chapter"}</span><b>›</b><strong>{selectedStop?.title ?? "Select a memory"}</strong></>}
        </div>
        <section
          className="journey-route-schematic"
          aria-label="Route schematic and textual alternative"
          onPointerDown={onInteraction}
          onKeyDown={onInteraction}
          tabIndex={0}
        >
          <p className="journey-eyebrow">Read-only route</p>
          <h2>{online ? overview ? "Full journey route schematic" : "Route schematic" : "Saved journey chronology"}</h2>
          <p>
            {online
              ? "This is a route schematic, not a navigational map. Select a chapter or memory to continue."
              : "Map imagery is unavailable offline. Your chapters and memories remain available below."}
          </p>
          {segments.length ? (
            <ul className="journey-route-key">
              {segments.map((segment) => <li key={segment.id} className={`journey-route-key--${segment.kind}`}>{segmentLabel(segment)}</li>)}
            </ul>
          ) : <p className="journey-muted">No approved route segments are available for this replay.</p>}
          <p className="journey-muted">Recorded paths, estimated links and planned stays are kept distinct. This replay never requests your location.</p>
        </section>

        {displayedStops.length ? (
          <section className="journey-day-stops" aria-label={overview ? "Full journey memories" : `${selectedDay?.label} memories`}>
            <p className="journey-eyebrow">{overview ? "Full journey" : selectedDay?.label}</p>
            <h2>{overview ? "Every memory in trip order" : selectedDay?.dayNumber == null ? "Memories without a recorded day" : "Your memories in trip order"}</h2>
            <div className="journey-stop-list">
              {displayedStops.map((stop, index) => (
                <button
                  key={stop.id}
                  type="button"
                  aria-current={stop.id === selectedStopId ? "step" : undefined}
                  onClick={() => onSelectStop(stop.id)}
                  data-component-id={`journey-stop-${stop.kind}`}
                >
                  <span>{String(index + 1).padStart(2, "0")} · {stop.kind === "lodge" ? "Itinerary stay" : "Memory"}</span>
                  <strong>{stop.title}</strong>
                  {!stop.plotted ? <em>Not plotted</em> : null}
                </button>
              ))}
            </div>
          </section>
        ) : <section className="journey-day-stops"><h2>Your journey</h2><p className="journey-muted">Choose a chapter to read the chronology.</p></section>}

        <SelectedMemoryCard stop={selectedStop} />
        <p className="journey-privacy">Read-only replay · Location tracking is off · Sensitive coordinates remain hidden.</p>
      </section>
    </div>
  );
}
