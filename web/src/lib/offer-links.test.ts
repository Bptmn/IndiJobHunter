import { describe, expect, it } from "vitest";

import { safeHref, siteLinks } from "./offer-links";

describe("siteLinks", () => {
  it("gives one link per site, the first source's address first", () => {
    const links = siteLinks(["free_work", "collective"], {
      free_work: "https://www.free-work.com/fr/tech-it/job-mission/dev/agentic-ai",
      collective: "https://www.free-work.com/fr/tech-it/job-mission/dev/agentic-ai?utm_source=indeed",
    });
    expect(links).toEqual([{ href: "https://www.free-work.com/fr/tech-it/job-mission/dev/agentic-ai", host: "free-work.com" }]);
  });

  it("keeps one link per site for two sites, and skips a source without an address", () => {
    const links = siteLinks(["linkedin", "codeur", "collective"], {
      linkedin: "https://www.linkedin.com/jobs/view/1",
      collective: "https://www.collective.work/jobs/fr/ai-xyz",
    });
    expect(links.map((link) => link.host)).toEqual(["linkedin.com", "collective.work"]);
  });
});

describe("safeHref", () => {
  it("accepts https only", () => {
    expect(safeHref("https://example.test/a")).toBe("https://example.test/a");
    expect(safeHref("http://example.test/a")).toBeNull();
    expect(safeHref("javascript:alert(1)")).toBeNull();
    expect(safeHref("not a url")).toBeNull();
    expect(safeHref(undefined)).toBeNull();
  });
});
