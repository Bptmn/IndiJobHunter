import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router";
import { describe, expect, it } from "vitest";

import { setLanguage } from "@/i18n";
import { en as messages } from "@/i18n/en";
import { SettingsPage } from "@/pages/settings/settings-page";
import { answerApi, json, resetFakeApi, sentRequests } from "@/test/fake-api";

const text = messages.settings;

// The theme follows the system's, which jsdom does not have: a light system.
window.matchMedia ??= (query: string) =>
  ({ matches: false, media: query, addEventListener() {}, removeEventListener() {} }) as unknown as MediaQueryList;
const settings = {
  sources: { free_work: { enabled: true, max_pages: 30 }, linkedin: { enabled: true } },
  min_score_shown: 60,
  archive_after_days: 15,
  daily_run_enabled: false,
  daily_run_time: "07:00:00",
  language: "en",
  relevance_prefilter: { threshold: 5 },
  models: { score: { model: "deepseek/deepseek-v4.1-flash", fallback: { model: "mistralai/mistral-large-4-0" } } },
};
const catalog = [
  { id: "deepseek/deepseek-v4.1-flash", name: "DeepSeek: V4.1 Flash", input_price: 0.09, output_price: 0.18, context_length: 1048576 },
  { id: "mistralai/mistral-large-4-0", name: "Mistral: Large 4", input_price: 0.7, output_price: 2.1, context_length: 1048576 },
  { id: "openai/gpt-6-luna", name: "OpenAI: GPT-6 Luna", input_price: 0.1, output_price: 0.5, context_length: 1050000 },
];
const choices = {
  models: catalog,
  defaults: { score: { model: "deepseek/deepseek-v4.1-flash", structured_output: "function_calling", fallback: { model: "mistralai/mistral-large-4-0" } } },
};
function renderSettings(saved: object = settings, modelChoices: object | null = choices) {
  answerApi(async (request) => {
    const path = new URL(request.url).pathname;
    if (path === "/models") return modelChoices ? json(modelChoices) : json({ detail: "OpenRouter's list of models could not be read" }, 502);
    if (path === "/settings" && request.method === "PATCH") return json({ ...saved, ...(await request.json()) });
    if (path === "/settings") return json(saved);
    if (path === "/me/language") return json(await request.json());
    if (path === "/last-run") return json(null);
    return json({ detail: "not found" }, 404);
  });
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <SettingsPage />
      </MemoryRouter>
    </QueryClientProvider>,
  );  return client;
}

describe("the settings page", () => {
  it("chooses a step's model from OpenRouter's list, the benchmark's first, saved at once", async () => {
    renderSettings();
    const group = await screen.findByRole("group", { name: text.steps.score.label });
    expect(screen.getByText(text.modelsWarning)).toBeTruthy();
    const model = within(group).getByRole("combobox", { name: text.model });
    await waitFor(() => expect((model as HTMLButtonElement).disabled).toBe(false));
    expect(model.textContent).toContain("DeepSeek: V4.1 Flash");
    fireEvent.click(model);

    const list = await screen.findByRole("listbox");
    const recommended = within(list).getByRole("group", { name: text.modelRecommended });
    expect(within(recommended).getByText("DeepSeek: V4.1 Flash")).toBeTruthy();
    fireEvent.click(within(list).getByText("OpenAI: GPT-6 Luna"));

    await expect.poll(() => sentRequests.some((request) => request.method === "PATCH")).toBe(true);
    const [write] = sentRequests.filter((request) => request.method === "PATCH");
    expect(await write.json()).toEqual({ models: { score: { model: "openai/gpt-6-luna" } } });
  });

  it("chooses a step's fallback from the list too", async () => {
    renderSettings();
    const group = await screen.findByRole("group", { name: text.steps.score.label });
    const fallback = within(group).getByRole("combobox", { name: text.fallback });
    await waitFor(() => expect((fallback as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(fallback);
    const list = await screen.findByRole("listbox", { name: text.modelList });
    fireEvent.click(within(list).getByText("OpenAI: GPT-6 Luna"));

    await expect.poll(() => sentRequests.some((request) => request.method === "PATCH")).toBe(true);
    const [write] = sentRequests.filter((request) => request.method === "PATCH");
    expect(await write.json()).toEqual({ models: { score: { fallback: { model: "openai/gpt-6-luna" } } } });
  });

  it("says when a model is no longer listed, and when the list cannot be loaded", async () => {
    renderSettings({ ...settings, models: { score: { model: "vendor/gone", fallback: { model: "mistralai/mistral-large-4-0" } } } });
    expect(await screen.findByText(text.modelNotListed)).toBeTruthy();
    cleanup();
    resetFakeApi();
    renderSettings(settings, null);
    expect(await screen.findByText(text.modelsUnavailable)).toBeTruthy();
    const group = screen.getByRole("group", { name: text.steps.score.label });
    expect((within(group).getByRole("combobox", { name: text.model }) as HTMLButtonElement).disabled).toBe(true);
  });

  it("sets the lowest relevance kept", async () => {
    renderSettings();
    const relevance = await screen.findByRole("slider", { name: text.relevance });
    expect(relevance.getAttribute("aria-valuetext")).toBe("5 / 10");
    fireEvent.keyDown(relevance, { key: "ArrowRight" });

    await expect.poll(() => sentRequests.some((request) => request.method === "PATCH")).toBe(true);
    const [write] = sentRequests.filter((request) => request.method === "PATCH");
    expect(await write.json()).toEqual({ relevance_prefilter: { threshold: 6 } });
  });

  it("moves offers to the archive 15 days after they were found at most, fewer once chosen", async () => {
    renderSettings();
    const slider = await screen.findByRole("slider", { name: messages.archive.archiveAfter });
    expect(slider.getAttribute("aria-valuemax")).toBe("15");
    expect(slider.getAttribute("aria-valuetext")).toBe(messages.form.days(15));
    fireEvent.keyDown(slider, { key: "ArrowLeft" });

    expect(await screen.findByText(messages.form.saved)).toBeTruthy();
    const [write] = sentRequests.filter((request) => request.method === "PATCH");
    expect(await write.json()).toEqual({ archive_after_days: 14 });
  });

  it("leaves the lowest score shown to the inbox", async () => {
    renderSettings();
    expect(await screen.findByRole("slider", { name: messages.archive.archiveAfter })).toBeTruthy();
    expect(screen.queryByRole("slider", { name: messages.offers.minScore.label })).toBeNull();
  });

  it("leaves the sources to their own page", async () => {
    renderSettings();
    expect(await screen.findByRole("heading", { name: text.dailyRun })).toBeTruthy();
    expect(screen.queryByRole("switch", { name: /linkedin/i })).toBeNull();
  });

  it("names the Sources page for a problem with a source the API finds while saving here", async () => {
    renderSettings();
    const dailyRun = await screen.findByRole("switch", { name: text.dailyRun });
    answerApi(() =>
      json(
        {
          detail: "settings: sources.free_work.max_pages — Input should be less than or equal to 100",
          source: "settings",
          issues: [{ field: "sources.free_work.max_pages", message: "Input should be less than or equal to 100" }],
        },
        422,
      ),
    );
    fireEvent.click(dailyRun);

    const problem = `${messages.pages.sources}${messages.ui.colon}${messages.form.issue("Input should be less than or equal to 100")}`;
    expect((await screen.findAllByRole("alert")).map((alert) => alert.textContent)).toContain(problem);
  });

  it("shows the daily run, and switches it on with its time", async () => {
    renderSettings();
    expect(await screen.findByRole("heading", { name: text.dailyRun })).toBeTruthy();
    expect(screen.getByText(text.dailyRunOff)).toBeTruthy();
    fireEvent.click(screen.getByRole("switch", { name: text.dailyRun }));

    expect(await screen.findByLabelText(text.dailyRunTime)).toBeTruthy();
    const [write] = sentRequests.filter((request) => request.method === "PATCH");
    expect(await write.json()).toEqual({ daily_run_enabled: true });
  });

  it("chooses the time zone, the daily run's time said in it", async () => {
    renderSettings({ ...settings, daily_run_enabled: true, time_zone: "Europe/Paris" });
    const zone = (await screen.findByRole("combobox", { name: text.timeZone })) as HTMLSelectElement;
    expect(zone.value).toBe("Europe/Paris");
    expect(screen.getByText(text.dailyRunTimeHint("Europe/Paris"))).toBeTruthy();
    fireEvent.change(zone, { target: { value: "America/New_York" } });

    await expect.poll(() => sentRequests.some((request) => request.method === "PATCH")).toBe(true);
    const [write] = sentRequests.filter((request) => request.method === "PATCH");
    expect(await write.json()).toEqual({ time_zone: "America/New_York" });
    expect(await screen.findByText(text.dailyRunTimeHint("America/New_York"))).toBeTruthy();
  });

  it("shows the browser's time zone once the first visit saved it", async () => {
    const client = renderSettings({ ...settings, daily_run_enabled: true, time_zone: null });
    const zone = (await screen.findByRole("combobox", { name: text.timeZone })) as HTMLSelectElement;
    expect(zone.value).toBe("UTC");
    // As the app shell's first save answers.
    act(() => client.setQueryData(["settings"], { ...settings, daily_run_enabled: true, time_zone: "Europe/Paris" }));
    await waitFor(() => expect((screen.getByRole("combobox", { name: text.timeZone }) as HTMLSelectElement).value).toBe("Europe/Paris"));
  });

  it("keeps its form when a later refresh fails", async () => {
    const client = renderSettings();
    expect(await screen.findByRole("switch", { name: text.dailyRun })).toBeTruthy();

    // The API goes down (a redeployment while the tab was in the background), then the tab comes back.
    answerApi(() => json({ detail: "down" }, 502));
    await act(() => client.refetchQueries());
    // The page hears of the failure on the next task, as TanStack Query notifies its observers.
    await act(() => new Promise((resolve) => setTimeout(resolve, 0)));

    expect(screen.queryByText(text.loadFailed)).toBeNull();
    expect(screen.getByRole("switch", { name: text.dailyRun })).toBeTruthy();
  });

  it("keeps the language of the interface with the settings", async () => {
    renderSettings();
    const languages = await screen.findByRole("group", { name: messages.language.label });
    fireEvent.click(within(languages).getByRole("button", { name: "Français" }));

    await expect.poll(() => sentRequests.some((request) => request.method === "PUT")).toBe(true);
    const [write] = sentRequests.filter((request) => request.method === "PUT");
    expect(new URL(write.url).pathname).toBe("/me/language");
    expect(await write.json()).toEqual({ language: "fr" });
    act(() => setLanguage("en"));
  });
});

describe("starting again from zero", () => {
  const startAgain = messages.startAgain;

  function renderWithOnboarding(lastRun: object | null = null, deletion = () => new Response(null, { status: 204 })) {
    answerApi((request) => {
      const path = new URL(request.url).pathname;
      if (path === "/data" && request.method === "DELETE") return deletion();
      if (path === "/settings") return json(settings);
      if (path === "/last-run") return json(lastRun);
      return json({ detail: "not found" }, 404);
    });
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    // A profile already read, as after the onboarding: it must not outlive the deletion.
    client.setQueryData(["profile"], { identity: { name: "Camille" } });
    render(
      <QueryClientProvider client={client}>
        <MemoryRouter initialEntries={["/settings"]}>
          <Routes>
            <Route path="/settings" element={<SettingsPage />} />
            <Route path="/onboarding" element={<p>the onboarding</p>} />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>,
    );
    return client;
  }

  const deletions = () => sentRequests.filter((request) => request.method === "DELETE");

  it("deletes everything once confirmed, then opens the onboarding", async () => {
    const client = renderWithOnboarding();
    fireEvent.click(await screen.findByRole("button", { name: startAgain.button }));
    const dialog = await screen.findByRole("dialog", { name: startAgain.confirmTitle });
    expect(within(dialog).getByText(startAgain.stays)).toBeTruthy();
    expect(deletions()).toHaveLength(0);

    fireEvent.click(within(dialog).getByRole("button", { name: startAgain.confirm }));

    expect(await screen.findByText("the onboarding")).toBeTruthy();
    expect(deletions().map((request) => new URL(request.url).pathname)).toEqual(["/data"]);
    expect(client.getQueryData(["profile"])).toBeUndefined();
  });

  it("says a refusal, and shows it no more once the dialog opens again", async () => {
    renderWithOnboarding(null, () => json({ detail: "run r1 is in progress" }, 409));
    fireEvent.click(await screen.findByRole("button", { name: startAgain.button }));
    let dialog = await screen.findByRole("dialog", { name: startAgain.confirmTitle });
    fireEvent.click(within(dialog).getByRole("button", { name: startAgain.confirm }));
    expect(await within(dialog).findByRole("alert")).toHaveProperty("textContent", messages.errors.runInProgress);

    fireEvent.click(within(dialog).getByRole("button", { name: startAgain.cancel }));
    await expect.poll(() => screen.queryByRole("dialog")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: startAgain.button }));
    dialog = await screen.findByRole("dialog", { name: startAgain.confirmTitle });
    expect(within(dialog).queryByRole("alert")).toBeNull();
  });

  it("deletes nothing when cancelled", async () => {
    renderWithOnboarding();
    fireEvent.click(await screen.findByRole("button", { name: startAgain.button }));
    const dialog = await screen.findByRole("dialog", { name: startAgain.confirmTitle });
    fireEvent.click(within(dialog).getByRole("button", { name: startAgain.cancel }));

    await expect.poll(() => screen.queryByRole("dialog")).toBeNull();
    expect(deletions()).toHaveLength(0);
  });

  it("is refused while a run goes", async () => {
    renderWithOnboarding({ run_id: "r1", state: "running", started_at: "2026-11-26T07:00:00Z" });
    const button = await screen.findByRole("button", { name: startAgain.button });
    await expect.poll(() => (button as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getByText(messages.dataSection.runGoing)).toBeTruthy();
    expect(screen.getByRole("button", { name: messages.deleteOffers.button })).toHaveProperty("disabled", true);
  });
});

describe("deleting offers", () => {
  const text = messages.deleteOffers;
  const counts = { to_review: 12, interested: 3, applied: 1, dismissed: 7, archived: 40 };

  function renderWithInbox(deletion = () => json({ counts: { ...counts, to_review: 0, dismissed: 0 }, first_run: true })) {
    answerApi((request) => {
      const path = new URL(request.url).pathname;
      if (path === "/stored-offers" && request.method === "DELETE") return deletion();
      if (path === "/stored-offers") return json({ counts, first_run: false });
      if (path === "/settings") return json(settings);
      if (path === "/last-run") return json(null);
      return json({ detail: "not found" }, 404);
    });
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={client}>
        <MemoryRouter initialEntries={["/settings"]}>
          <Routes>
            <Route path="/settings" element={<SettingsPage />} />
            <Route path="/offers" element={<p>the inbox</p>} />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>,
    );
  }

  const deletions = () => sentRequests.filter((request) => request.method === "DELETE");
  async function openDialog() {
    fireEvent.click(await screen.findByRole("button", { name: text.button }));
    const dialog = await screen.findByRole("dialog", { name: text.title });
    // Every stored offer, counted by tab, the lowest score shown hiding none.
    await within(dialog).findByRole("checkbox", { name: `${messages.trackingStatus.to_review} (12)` });
    return dialog;
  }

  it("deletes the tabs ticked, with the warning, then opens the inbox", async () => {
    renderWithInbox();
    const dialog = await openDialog();
    expect(within(dialog).getByText(text.warning)).toBeTruthy();
    expect(within(dialog).getByRole("checkbox", { name: `${messages.offers.archivedTab} (40)` })).toBeTruthy();
    const confirm = within(dialog).getByRole("button", { name: text.confirm });
    expect(confirm).toHaveProperty("disabled", true); // nothing ticked yet

    fireEvent.click(within(dialog).getByRole("checkbox", { name: `${messages.trackingStatus.dismissed} (7)` }));
    fireEvent.click(within(dialog).getByRole("checkbox", { name: `${messages.trackingStatus.to_review} (12)` }));
    expect(confirm).toHaveProperty("disabled", false);
    fireEvent.click(confirm);

    expect(await screen.findByText("the inbox")).toBeTruthy();
    const [deletion] = deletions();
    expect(new URL(deletion.url).pathname).toBe("/stored-offers");
    expect(new URL(deletion.url).searchParams.getAll("tab")).toEqual(["to_review", "dismissed"]);
  });

  it("deletes nothing when cancelled", async () => {
    renderWithInbox();
    const dialog = await openDialog();
    fireEvent.click(within(dialog).getByRole("checkbox", { name: `${messages.trackingStatus.to_review} (12)` }));
    fireEvent.click(within(dialog).getByRole("button", { name: text.cancel }));

    await expect.poll(() => screen.queryByRole("dialog")).toBeNull();
    expect(deletions()).toHaveLength(0);
  });

  it("says a refusal and stays open", async () => {
    renderWithInbox(() => json({ detail: "a run is in progress" }, 409));
    const dialog = await openDialog();
    fireEvent.click(within(dialog).getByRole("checkbox", { name: `${messages.trackingStatus.to_review} (12)` }));
    fireEvent.click(within(dialog).getByRole("button", { name: text.confirm }));

    expect(await within(dialog).findByRole("alert")).toHaveProperty("textContent", messages.errors.runInProgress);
    expect(screen.queryByText("the inbox")).toBeNull();
  });
});
