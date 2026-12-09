import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { DemoBanner, REPOSITORY_URL } from "@/components/demo-banner";
import { en as messages } from "@/i18n/en";
import { answerApi, json, sentRequests } from "@/test/fake-api";
import { user } from "@/test/user";

function renderBanner() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <DemoBanner />
    </QueryClientProvider>,
  );
}

describe("the demo's banner", () => {
  it("says the data is invented and leads to the repository to install the app", async () => {
    answerApi(() => json(user({ demo: true })));
    renderBanner();
    const banner = await screen.findByRole("complementary", { name: messages.demo.label });
    expect(banner.textContent).toContain(messages.demo.text);
    const link = screen.getByRole("link", { name: messages.demo.install });
    expect(link.getAttribute("href")).toBe(REPOSITORY_URL);
    expect(link.getAttribute("target")).toBe("_blank");
  });

  it("shows nothing on an install of one's own", async () => {
    answerApi(() => json(user()));
    renderBanner();
    await expect.poll(() => sentRequests.length).toBeGreaterThan(0);
    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(screen.queryByRole("complementary")).toBeNull();
  });
});
