import { describe, expect, it } from "vitest";

import { pageOfField } from "@/lib/issues";

describe("the page of a field", () => {
  it("is the Settings page for every setting it shows", () => {
    const shown = ["daily_run_enabled", "daily_run_time", "first_run_lookback_days", "relevance_prefilter.threshold", "min_score_shown", "archive_after_days", "models.qualify_offer.model", "language", "time_zone"];
    expect(shown.map(pageOfField)).toEqual(shown.map(() => "settings"));
  });

  it("is none for a field no page shows", () => {
    expect(pageOfField("output_dir")).toBeNull();
  });
});
