import { beforeEach, describe, expect, it } from "vitest";

const storage = new Map<string, string>();
Object.defineProperty(globalThis, "localStorage", {
  configurable: true,
  value: {
    clear: () => storage.clear(),
    getItem: (key: string) => storage.get(key) ?? null,
    removeItem: (key: string) => storage.delete(key),
    setItem: (key: string, value: string) => storage.set(key, value),
  },
});

import { getStoredToken, setStoredToken } from "../../api";
import { readAndConsumeCaseLink } from "../caseLink";

describe("readAndConsumeCaseLink", () => {
  beforeEach(() => {
    localStorage.clear();
    setStoredToken(null);
  });

  it("stores a matching case token and removes it from the visible URL", () => {
    const caseId = "case-123";
    const caseToken = `case-access:${caseId}:secret`;
    const location = {
      href: `https://example.test/client/?case_id=${caseId}&case_token=${encodeURIComponent(caseToken)}`,
      search: `?case_id=${caseId}&case_token=${encodeURIComponent(caseToken)}`,
    };
    let replaced = "";
    const history = {
      replaceState: (_state: unknown, _unused: string, url?: string | URL | null) => {
        replaced = String(url ?? "");
      },
    };

    expect(readAndConsumeCaseLink(location, history)).toEqual({
      caseId,
      proposalToken: null,
    });
    expect(getStoredToken()).toBe(caseToken);
    expect(replaced).toBe(`https://example.test/client/?case_id=${caseId}`);
  });

  it("does not store a case token for a different case", () => {
    const location = {
      href: "https://example.test/client/?case_id=case-123&case_token=case-access%3Aother%3Asecret",
      search: "?case_id=case-123&case_token=case-access%3Aother%3Asecret",
    };
    const history = { replaceState: () => undefined };

    readAndConsumeCaseLink(location, history);
    expect(getStoredToken()).toBeNull();
  });

  it("preserves proposal-token behavior", () => {
    setStoredToken(null);
    const location = {
      href: "https://example.test/client/?case_id=case-123&t=proposal-secret",
      search: "?case_id=case-123&t=proposal-secret",
    };
    const history = { replaceState: () => undefined };

    expect(readAndConsumeCaseLink(location, history)).toEqual({
      caseId: "case-123",
      proposalToken: "proposal-secret",
    });
    expect(getStoredToken()).toBeNull();
  });
});
