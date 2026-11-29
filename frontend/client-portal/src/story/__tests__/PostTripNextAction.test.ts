import { describe, expect, it } from "vitest";

import { nextPostTripAction } from "../PostTripNextAction";

describe("nextPostTripAction", () => {
  it("always selects the highest unfinished post-trip action", () => {
    expect(nextPostTripAction({
      hasMemories: true, replayCompleted: false, reflectionOpen: true,
      memoirReady: true, memoirRead: false, rated: false,
    })).toBe("relive");
    expect(nextPostTripAction({
      hasMemories: true, replayCompleted: true, reflectionOpen: false,
      memoirReady: true, memoirRead: false, rated: false,
    })).toBe("memoir");
  });

  it("puts an empty journey into reflection and finished journeys into sharing", () => {
    expect(nextPostTripAction({
      hasMemories: false, replayCompleted: false, reflectionOpen: false,
      memoirReady: false, memoirRead: false, rated: false,
    })).toBe("reflect");
    expect(nextPostTripAction({
      hasMemories: true, replayCompleted: true, reflectionOpen: false,
      memoirReady: true, memoirRead: true, rated: true,
    })).toBe("share");
  });
});
