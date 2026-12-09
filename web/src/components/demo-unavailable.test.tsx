import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { ReactNode } from "react";
import { MemoryRouter } from "react-router";
import { describe, expect, it } from "vitest";

import { DemoUnavailableProvider } from "@/components/demo-unavailable";
import { REPOSITORY_URL } from "@/components/demo-banner";
import { LinkedinImportDialog } from "@/components/linkedin-import";
import { TooltipProvider } from "@/components/ui/tooltip";
import { en as messages } from "@/i18n/en";
import { OfferDetail } from "@/pages/offers/offer-detail";
import { RunBanner } from "@/pages/offers/run-banner";
import { SettingsPage } from "@/pages/settings/settings-page";
import { answerApi, json, sentRequests } from "@/test/fake-api";
import { user } from "@/test/user";

const text = messages.demo.unavailable;
const now = new Date().toISOString();

// The theme follows the system's, which jsdom does not have: a light system.
window.matchMedia ??= (query: string) =>
  ({ matches: false, media: query, addEventListener() {}, removeEventListener() {} }) as unknown as MediaQueryList;

const settings = {
  sources: {},
  min_score_shown: 60,
  archive_after_days: 15,
  daily_run_enabled: false,
  daily_run_time: "07:00:00",
  language: "en",
  relevance_prefilter: { threshold: 5 },
  models: {},
};
const offer = {
  offer: {
    offer_id: "offer-1",
    run_id: "run-1",
    title: "AI engineer",
    published_at: now,
    sources: ["codeur"],
    urls_by_source: { codeur: "https://example.com/demo/codeur/1" },
    candidate: { candidate_id: "c-1", source: "codeur", title: "AI engineer", text: "An offer.", published_at: now, facts: {} },
    status: "qualified",
    score: { score: 72, criteria: [] },
  },
  summary: { offer_id: "offer-1", title: "AI engineer", score: 72, published_at: now, sources: ["codeur"], tracking: "to_review" },
  tracking: { status: "to_review", reason: null, note: null, updated_at: null },
};

/** `children` in the app's shell's window, on a demo or an install of one's own, the API answering
 * what each control reads. */
function renderOn(demo: boolean, children: ReactNode) {
  answerApi((request) => {
    const path = new URL(request.url).pathname;
    if (path === "/me") return json(user({ demo }));
    if (path === "/settings") return json(settings);
    if (path === "/models") return json({ models: [], defaults: {} });
    if (path === "/last-run") return json({ run_id: "run-1", state: "completed", started_at: now, finished_at: now, stages: [], summary: null });
    if (path === "/offers/offer-1") return json(offer);
    return json([]);
  });
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  // The user read already, as the shell reads it before any page: a click acts on it at once.
  client.setQueryData(["user"], user({ demo }));
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <TooltipProvider>
          <DemoUnavailableProvider>{children}</DemoUnavailableProvider>
        </TooltipProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

/** The demo's window, open, saying `explanation`, with the way to install the app. */
async function expectExplained(explanation: string) {
  const window = await screen.findByRole("dialog", { name: text.title });
  expect(within(window).getByText(explanation)).toBeTruthy();
  expect(within(window).getByRole("link", { name: messages.demo.install }).getAttribute("href")).toBe(REPOSITORY_URL);
  fireEvent.click(within(window).getAllByRole("button", { name: messages.ui.close })[0]);
  await waitFor(() => expect(screen.queryByRole("dialog", { name: text.title })).toBeNull());
}

/** Whether the client sent anything but reads. */
const wrote = () => sentRequests.some((request) => request.method !== "GET");

describe("what a demo does not offer", () => {
  it("explains a run instead of starting one", async () => {
    renderOn(true, <RunBanner />);
    fireEvent.click(await screen.findByRole("button", { name: messages.run.start }));
    await expectExplained(text.run);
    expect(wrote()).toBe(false);
  });

  it("explains the LinkedIn import instead of opening it", async () => {
    renderOn(true, <LinkedinImportDialog lookingFor="" onImported={() => {}} />);
    fireEvent.click(screen.getByRole("button", { name: messages.linkedinImport.reimport }));
    await expectExplained(text.profileImport);
    expect(screen.queryByRole("dialog", { name: messages.linkedinImport.dialogTitle })).toBeNull();
  });

  it("explains starting again, deleting offers and the daily run, and changes none", async () => {
    renderOn(true, <SettingsPage />);
    fireEvent.click(await screen.findByRole("button", { name: messages.startAgain.button }));
    await expectExplained(text.startAgain);
    fireEvent.click(screen.getByRole("button", { name: messages.deleteOffers.button }));
    await expectExplained(text.deleteOffers);
    const dailyRun = screen.getByRole("switch", { name: messages.settings.dailyRun });
    fireEvent.click(dailyRun);
    await expectExplained(text.dailyRun);
    expect(dailyRun.getAttribute("aria-checked")).toBe("false");
    expect(wrote()).toBe(false);
  });

  it("explains an invented offer's links instead of opening them", async () => {
    renderOn(true, <OfferDetail offerId="offer-1" onBack={() => {}} onDecided={() => {}} />);
    const links = await screen.findAllByRole("link", { name: messages.offers.openOn("example.com") });
    expect(links.length).toBeGreaterThan(1); // the source's logo and the site's button
    for (const link of links) {
      // fireEvent returns false once the click's default, opening the link, was prevented.
      expect(fireEvent.click(link)).toBe(false);
      await expectExplained(text.offerLink);
    }
  });

  it("leaves an install of one's own acting as before", async () => {
    renderOn(false, <SettingsPage />);
    fireEvent.click(await screen.findByRole("button", { name: messages.startAgain.button }));
    expect(await screen.findByRole("dialog", { name: messages.startAgain.confirmTitle })).toBeTruthy();
    expect(screen.queryByRole("dialog", { name: text.title })).toBeNull();
  });
});
