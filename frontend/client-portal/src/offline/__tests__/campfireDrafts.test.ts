import "fake-indexeddb/auto";
import { beforeEach, describe, expect, it } from "vitest";

import { clearCampfireDraft, loadCampfireDraft, saveCampfireDraft } from "../campfireDrafts";

const DATABASE = "safari-campfire-drafts";

beforeEach(async () => {
  await new Promise<void>((resolve, reject) => {
    const request = indexedDB.deleteDatabase(DATABASE);
    request.onsuccess = () => resolve();
    request.onerror = () => reject(request.error);
  });
});

describe("Campfire device drafts", () => {
  it("keeps failed composing text scoped to one case and clears it after acknowledgement", async () => {
    await saveCampfireDraft("case-a", "The lioness watched us from the grass.");
    await saveCampfireDraft("case-b", "A separate journey.");

    expect(await loadCampfireDraft("case-a")).toBe("The lioness watched us from the grass.");
    expect(await loadCampfireDraft("case-b")).toBe("A separate journey.");

    await clearCampfireDraft("case-a");
    expect(await loadCampfireDraft("case-a")).toBe("");
    expect(await loadCampfireDraft("case-b")).toBe("A separate journey.");
  });
});
