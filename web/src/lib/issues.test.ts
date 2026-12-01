import { describe, expect, it } from "vitest";

import { pageOfField } from "@/lib/issues";

describe("the page of a field", () => {
  it("is the Settings page for every setting it shows", () => {
    const shown = ["daily_run_enabled", "daily_run_time", "relevance_prefilter.threshold", "archive_after_days", "models.qualify_offer.model", "language", "time_zone"];
    expect(shown.map(pageOfField)).toEqual(shown.map(() => "settings"));
  });

  it("is the Offers page for the lowest score shown, set in the inbox", () => {
    expect(pageOfField("min_score_shown")).toBe("offers");
  });

  it("is none for a field no page shows", () => {
    expect(pageOfField("output_dir")).toBeNull();
  });
});
