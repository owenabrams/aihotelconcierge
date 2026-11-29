import type { ReactElement } from "react";

import { memoirDownloadUrl } from "../api";
import { JourneyReplay } from "../story/JourneyReplay";
import type { SafariCase } from "../types";
import "./MemoirMapView.css";

type Props = {
  safariCase: SafariCase;
  proposalToken?: string | null;
  onBack?: () => void;
};

function routeBack(): void {
  const url = new URL(window.location.href);
  url.searchParams.delete("view");
  url.searchParams.delete("mode");
  // App is intentionally router-free; restore the authorized post-trip hub.
  window.location.assign(url.toString());
}

/** Adapter for the established ?view=map&mode=post_trip deep link. */
export function MemoirMapView({ safariCase, proposalToken, onBack }: Props): ReactElement {
  return (
    <JourneyReplay
      safariCase={safariCase}
      proposalToken={proposalToken}
      onBack={onBack ?? routeBack}
      memoirDownloadUrl={safariCase.memoir_artifact_id ? memoirDownloadUrl(safariCase.id) : null}
    />
  );
}
