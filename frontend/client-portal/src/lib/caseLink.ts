import { setStoredToken } from "../api";

export type CaseLinkParams = {
  caseId: string | null;
  proposalToken: string | null;
};

/**
 * Resolve a shareable case link without confusing the two credential types.
 *
 * `t` remains the existing proposal-token parameter. `case_token` is a
 * one-time bootstrap credential for a newly created case: store it as the
 * bearer credential used by API calls, then immediately remove it from the
 * visible URL/history so it is not copied, bookmarked, or leaked in referrers.
 */
export function readAndConsumeCaseLink(
  location: Pick<Location, "href" | "search"> = window.location,
  history: Pick<History, "replaceState"> = window.history,
): CaseLinkParams {
  const params = new URLSearchParams(location.search);
  const caseId = params.get("case_id");
  const proposalToken = params.get("t");
  const caseToken = params.get("case_token");

  if (caseId && caseToken) {
    const expectedPrefix = `case-access:${caseId}:`;
    if (caseToken.startsWith(expectedPrefix)) {
      setStoredToken(caseToken);
    }
    const cleanUrl = new URL(location.href);
    cleanUrl.searchParams.delete("case_token");
    history.replaceState({}, "", cleanUrl.toString());
  }

  return { caseId, proposalToken };
}
