import { describe, expect, it } from "vitest";

import { speechReducer } from "../speech";

describe("speech reducer", () => {
  it("keeps only editable transcript text and handles lifecycle failures", () => {
    const listening = speechReducer({ status: "idle", transcript: "" }, { type: "start" });
    expect(listening.status).toBe("listening");
    expect(speechReducer(listening, { type: "result", transcript: "show lions" })).toEqual({ status: "idle", transcript: "show lions" });
    expect(speechReducer(listening, { type: "denied" }).status).toBe("denied");
    expect(speechReducer(listening, { type: "cancel" }).status).toBe("cancelled");
  });
});
