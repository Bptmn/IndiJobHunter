import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useLocation } from "react-router";
import { describe, expect, it } from "vitest";

import { en as messages } from "@/i18n/en";
import { SourcesPage } from "@/pages/sources/sources-page";
import { answerApi, json, sentRequests } from "@/test/fake-api";

const text = messages.sources;

const settings = {
  sources: { free_work: { enabled: true, max_pages: 30 }, linkedin: { enabled: true } },
  min_score_shown: 60,
  archive_after_days: 15,
  daily_run_enabled: false,
  daily_run_time: "07:00:00",
  language: "en",
  first_run_lookback_days: 1,
  relevance_prefilter: { threshold: 5 },
  models: { score: { model: "some/model", fallback: { model: "other/model" } } },
};
// LinkedIn as `GET /sources` describes it, with its one option here.
const linkedin = {
  name: "linkedin",
  display_name: "LinkedIn",
  description: { en: "The largest job board.", fr: "Le plus grand site." },
  options: [
    {
      name: "max_detail_requests",
      kind: "integer",
      default: 200,
      minimum: 0,
      maximum: 1000,
      label: { en: "Offer pages read per pass", fr: "Pages d'offres lues par passage" },
      hint: { en: "Only for the offers kept.", fr: "Seulement pour les offres retenues." },
    },
  ],
};

function renderSources(saved: object = settings) {
  answerApi(async (request) => {
    const path = new URL(request.url).pathname;
    if (path === "/sources") return json([linkedin]);
    if (path === "/settings" && request.method === "PATCH") return json({ ...saved, ...(await request.json()) });
    if (path === "/settings") return json(saved);
    return json({ detail: "not found" }, 404);
  });
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <SourcesPage />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return client;
}

describe("the sources page", () => {
  it("is a page of its own, named after the sources", async () => {
    renderSources();
    expect(await screen.findByRole("heading", { level: 1, name: messages.pages.sources })).toBeTruthy();
    expect(await screen.findByRole("heading", { name: text.section })).toBeTruthy();
  });

  it("saves a switch at once, alone, in the settings only, the profile untouched", async () => {
    renderSources();
    fireEvent.click(await screen.findByRole("switch", { name: /linkedin/i }));

    expect(await screen.findByText(messages.form.saved)).toBeTruthy();
    expect(screen.queryByRole("button", { name: messages.form.save })).toBeNull();
    const writes = sentRequests.filter((request) => request.method !== "GET");
    expect(writes.map((request) => new URL(request.url).pathname)).toEqual(["/settings"]);
    // Only the switch travels: every other setting keeps what the API holds.
    expect(await writes[0].json()).toEqual({ sources: { linkedin: { enabled: false } } });
  });

  it("saves a source's option once typed, alone, its problem shown on it", async () => {
    renderSources();
    fireEvent.click(await screen.findByText(text.options));
    const option = screen.getByLabelText("Offer pages read per pass") as HTMLInputElement;
    expect(option.value).toBe("200"); // the option's default, the settings naming none
    expect(screen.getByText("Only for the offers kept. Between 0 and 1,000.")).toBeTruthy();
    fireEvent.change(option, { target: { value: "120" } });
    fireEvent.blur(option);

    await expect.poll(() => sentRequests.some((request) => request.method === "PATCH")).toBe(true);
    const [write] = sentRequests.filter((request) => request.method === "PATCH");
    expect(await write.json()).toEqual({ sources: { linkedin: { max_detail_requests: 120 } } });
  });

  it("shows a source's option refused on it, not under the switches", async () => {
    renderSources();
    answerApi(async (request) => {
      const path = new URL(request.url).pathname;
      if (path === "/sources") return json([linkedin]);
      if (path === "/settings" && request.method === "PATCH")
        return json(
          {
            detail: "settings: sources.linkedin.max_detail_requests — Input should be less than or equal to 1000",
            source: "settings",
            issues: [{ field: "sources.linkedin.max_detail_requests", message: "Input should be less than or equal to 1000" }],
          },
          422,
        );
      return json(settings);
    });
    fireEvent.click(await screen.findByText(text.options));
    const option = screen.getByLabelText("Offer pages read per pass");
    fireEvent.change(option, { target: { value: "1500" } });
    fireEvent.blur(option);

    const refusal = messages.form.issue("Input should be less than or equal to 1000");
    expect(await screen.findByText(refusal)).toBeTruthy();
    expect(screen.getAllByText(refusal)).toHaveLength(1);
    expect(option.getAttribute("aria-invalid")).toBe("true");
  });

  it("lets every source be switched on, each with what it offers", async () => {
    answerApi(async (request) => {
      const path = new URL(request.url).pathname;
      if (path === "/sources")
        return json([linkedin]);
      return json({
        ...settings,
        sources: { free_work: { enabled: false }, linkedin: { enabled: true }, codeur: { enabled: true }, collective: { enabled: true } },
      });
    });
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={client}>
        <MemoryRouter>
          <SourcesPage />
        </MemoryRouter>
      </QueryClientProvider>,
    );
    expect(await screen.findByText("The largest job board.")).toBeTruthy();
    expect((screen.getByRole("switch", { name: /free_work/i }) as HTMLButtonElement).disabled).toBe(false);
  });
});

/** Where the app is, for a step that leads to the next. */
function Location() {
  const location = useLocation();
  return <p data-testid="location">{`${location.pathname}${location.search}`}</p>;
}

describe("the onboarding's sources step, on the sources page", () => {
  function renderStep() {
    answerApi(async (request) => {
      const path = new URL(request.url).pathname;
      if (path === "/sources") return json([linkedin, { ...linkedin, name: "himalayas", display_name: "Himalayas", description: { en: "Remote jobs only.", fr: "Du télétravail." }, remote_only: true }]);
      if (path === "/settings" && request.method === "PATCH") return json({ ...settings, ...(await request.json()) });
      return json({ ...settings, sources: { linkedin: { enabled: true }, himalayas: { enabled: false } } });
    });
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={client}>
        <MemoryRouter initialEntries={["/sources?onboarding=1"]}>
          <Routes>
            <Route path="/sources" element={<SourcesPage />} />
            <Route path="*" element={null} />
          </Routes>
          <Location />
        </MemoryRouter>
      </QueryClientProvider>,
    );
  }

  it("shows the switches alone between the step's banners, and saves a choice at once", async () => {
    renderStep();
    expect(await screen.findAllByText(`${messages.onboarding.step(4, 4)} · ${messages.onboarding.sourcesStep}`)).toHaveLength(2);
    expect(screen.getAllByText(messages.onboarding.sourcesIntro)).toHaveLength(2);
    expect(await screen.findByText("Remote jobs only.")).toBeTruthy();
    expect(screen.getAllByText(messages.sources.remoteOnly)).toHaveLength(1); // Himalayas only
    // The options wait on the page itself.
    expect(screen.queryByText(text.options)).toBeNull();

    fireEvent.click(screen.getByRole("switch", { name: /himalayas/i }));
    const saved = await waitFor(() => {
      const changes = sentRequests.filter((request) => request.method === "PATCH");
      expect(changes).toHaveLength(1);
      return changes;
    });
    expect(await saved[0]!.json()).toEqual({ sources: { himalayas: { enabled: true } } });
  });

  it("leads to the first run once finished", async () => {
    renderStep();
    const [finish] = await screen.findAllByRole("button", { name: messages.onboarding.finish });
    fireEvent.click(finish!);
    await waitFor(() => expect(screen.getByTestId("location").textContent).toBe("/onboarding?step=ready"));
  });
});
