import type { ReactElement } from "react";

import type { JourneyStoryPage } from "../types";

type Props = { sources: JourneyStoryPage["sources"] };

const statusText: Record<JourneyStoryPage["sources"][number]["status"], string> = {
  available: "Available",
  empty: "No matching data",
  stale: "May be out of date",
  unavailable: "Unavailable",
  not_permitted: "Not permitted",
};

export function SourceStatus({ sources }: Props): ReactElement {
  if (!sources.length) return <p className="journey-muted">No source status is available for this replay.</p>;
  return (
    <details className="journey-source-status">
      <summary>Sources and route details</summary>
      <ul>
        {sources.map((source) => (
          <li key={source.id}>
            <strong>{source.source_label}</strong>
            <span>{statusText[source.status]}</span>
            {source.observed_at ? <small>Observed {new Date(source.observed_at).toLocaleString()}</small> : null}
            {source.expires_at ? <small>Expires {new Date(source.expires_at).toLocaleString()}</small> : null}
          </li>
        ))}
      </ul>
    </details>
  );
}
