import { describe, expect, it } from "vitest";
import { PROVIDER_CATALOG } from "../providers/catalog";

describe("provider attribution", () => {
  it("keeps an attribution label for every catalog source", () => {
    expect(Object.values(PROVIDER_CATALOG).every((source) => source.attribution.length > 0)).toBe(true);
  });
});
