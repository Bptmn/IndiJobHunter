import { describe, expect, it } from "vitest";

import { formatWorkMode } from "@/lib/format";
import { placeName } from "@/lib/places";

describe("placeName", () => {
  it("names the regions a site names where a client wants its freelancers", () => {
    expect(placeName("019")).toBe("Americas");
    expect(placeName("142")).toBe("Asia");
    expect(placeName("150")).toBe("Europe");
    expect(placeName("FR")).toBe("France");
  });

  it("shows them in a remote offer's work mode", () => {
    expect(formatWorkMode("full_remote", ["019", "142"])).toBe("Full remote from: Americas, Asia");
  });
});
