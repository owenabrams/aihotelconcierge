import type { ReactElement } from "react";

import type { ReplayStop } from "./journeyReplayModel";

type Props = { stop: ReplayStop | null };

function memoryKind(stop: ReplayStop): string {
  if (stop.kind === "lodge") return "Itinerary stay";
  if (stop.kind === "day") return "Journey chapter";
  return "Selected memory";
}

/** A map-independent description of the currently selected memory. */
export function SelectedMemoryCard({ stop }: Props): ReactElement {
  if (!stop) {
    return <section className="journey-memory-card journey-memory-card--empty"><p>Select a chapter to read the journey.</p></section>;
  }
  const image = stop.media.find((media) => media.kind === "image");

  return (
    <article className="journey-memory-card" aria-label={`Selected memory: ${stop.title}`}>
      {image ? <img src={image.url} alt="" /> : null}
      <p className="journey-eyebrow">{memoryKind(stop)}</p>
      <h3>{stop.title}</h3>
      {stop.description ? <p>{stop.description}</p> : <p className="journey-muted">No additional note was saved for this memory.</p>}
      <p className="journey-location">
        {stop.location_label ?? (stop.plotted ? "Location approved for this private replay" : "Location hidden or not recorded")}
      </p>
      {!stop.plotted ? <p className="journey-muted">This memory remains in the chronology but is not plotted on the route.</p> : null}
    </article>
  );
}
