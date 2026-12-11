import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useLocation } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";

import { en as messages } from "@/i18n/en";
import { OnboardingPage } from "@/pages/onboarding/onboarding-page";
import { user } from "@/test/user";
import { answerApi, json, sentRequests } from "@/test/fake-api";

const text = messages.onboarding;

function renderOwnProfileStep() {
  answerApi(() => json({ detail: "no profile yet" }, 404));
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={["/onboarding?step=profile"]}>
        <OnboardingPage />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("the onboarding's own profile", () => {
  afterEach(() => vi.restoreAllMocks());

  it("shows the profile's fields once the user chooses to fill them by hand", async () => {
    renderOwnProfileStep();
    const byHand = await screen.findByRole("button", { name: text.fillByHand });
    expect(screen.queryByLabelText(messages.profile.identity.name)).toBeNull();

    fireEvent.click(byHand);
    expect(screen.getByLabelText(messages.profile.identity.name)).toBeTruthy();
    expect(screen.queryByRole("button", { name: text.fillByHand })).toBeNull();
  });

  it("says what to do in the banner at the top and leads on from the one at the foot", async () => {
    renderOwnProfileStep();
    expect(await screen.findAllByText(`${text.step(1, 5)} · ${text.profileStep}`)).toHaveLength(2);
    expect(screen.getAllByText(text.profileIntro)).toHaveLength(1);
    expect(screen.getAllByRole("button", { name: text.next })).toHaveLength(1);
  });

  it.each([
    ["BE", { countries: ["BE"], residence_country: "BE" }],
    // A profile that shows no country: the browser's language decides, as without an import.
    [null, { countries: ["DE"], residence_country: "DE" }],
  ])("starts where the user lives and the offers' location at the LinkedIn profile's country (%s)", async (imported, sent) => {
    vi.spyOn(navigator, "languages", "get").mockReturnValue(["de-DE"]);
    renderOwnProfileStep();
    const identity = { name: "Sam Lee", title: "Data engineer", summary: "", skills: ["dbt"], experiences: [], languages: ["en"] };
    const scrolled = vi.spyOn(Element.prototype, "scrollIntoView");
    answerApi((request) => {
      const path = new URL(request.url).pathname;
      if (path === "/identity/from-linkedin-pdf")
        return json({ identity, residence_country: imported, looking_for: "- Data platforms", avoid: "- Reporting only", cost: { step: "profile_import", model: "m" } });
      if (path === "/onboarding/own-profile") return new Response(null, { status: 204 });
      if (path === "/profile/keywords/proposal") return json(null);
      if (path === "/profile/keywords/generate") return json({ keywords: ["dbt"], title_exclusions: [], looking_for: "- Data platforms", avoid: "- Reporting only" });
      if (path === "/me") return json(user());
      return json({ detail: "no profile yet" }, 404);
    });

    const pdf = new File(["%PDF-1.4 profile"], "Profile.pdf", { type: "application/pdf" });
    fireEvent.drop(await screen.findByText(messages.linkedinImport.drop), { dataTransfer: { files: [pdf] } });
    // The window says the analysis is done, then closes itself and "Who you are" comes into view.
    expect(await screen.findByRole("dialog", { name: messages.linkedinImport.analysed })).toBeTruthy();
    await screen.findByDisplayValue("Sam Lee", undefined, { timeout: 3000 });
    expect(screen.queryByRole("dialog")).toBeNull();
    await waitFor(() => expect(scrolled.mock.contexts.some((element) => (element as Element).id === "who-you-are")).toBe(true));
    fireEvent.click(screen.getAllByRole("button", { name: text.next })[0]!);

    await waitFor(() => expect(sentRequests.some((request) => new URL(request.url).pathname === "/onboarding/own-profile")).toBe(true));
    const start = sentRequests.find((request) => new URL(request.url).pathname === "/onboarding/own-profile");
    // The missions guessed are saved with the profile, for the next step to show them.
    expect(await start?.json()).toMatchObject({ ...sent, looking_for: "- Data platforms", avoid: "- Reporting only" });
    // The keywords are asked for at once, ready when their step comes.
    await waitFor(() => expect(sentRequests.some((request) => new URL(request.url).pathname === "/profile/keywords/generate")).toBe(true));
    await waitFor(() => expect(sessionStorage.getItem("indijobhunter.criteria-guessed")).toBe("1"));
  });
});

describe("the onboarding's last step, the first run", () => {
  const settings = {
    sources: { free_work: { enabled: true, max_pages: 30 } },
    min_score_shown: 60,
    archive_after_days: 15,
    daily_run_enabled: false,
    daily_run_time: "07:00:00",
    time_zone: "Europe/Paris",
    language: "en",
    relevance_prefilter: { threshold: 5 },
    models: {},
  };

  function Location() {
    const location = useLocation();
    return <p data-testid="location">{`${location.pathname}${location.search}`}</p>;
  }

  function renderFirstRunStep(address = "/onboarding?step=first-run", kept: string | null = "first_run") {
    answerApi((request) => {
      const path = new URL(request.url).pathname;
      if (path === "/onboarding" && request.method === "PUT") return request.json().then((body) => json(body));
      if (path === "/onboarding") return json({ step: kept });
      if (path === "/runs") return json({ run_id: "019a0000-0000-7000-8000-000000000001", state: "running", started_at: "2026-11-30T08:00:00Z", stages: [] }, 202);
      if (path === "/settings" && request.method === "PATCH") return request.json().then((changes) => json({ ...settings, ...changes }));
      if (path === "/settings") return json(settings);
      return json({ identity: { name: "Sam Lee" } }); // the profile exists
    });
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={client}>
        <MemoryRouter initialEntries={[address]}>
          <Routes>
            <Route path="/onboarding" element={<OnboardingPage />} />
            <Route path="*" element={null} />
          </Routes>
          <Location />
        </MemoryRouter>
      </QueryClientProvider>,
    );
  }

  const location = () => screen.getByTestId("location").textContent;
  const runsStarted = () => sentRequests.filter((request) => new URL(request.url).pathname === "/runs");

  it("reads the last day unless the user chooses more, a week at most, and says what it costs", async () => {
    renderFirstRunStep();
    expect(await screen.findAllByText(`${text.step(5, 5)} · ${text.firstRunStep}`)).toHaveLength(2);
    expect(screen.getByText(messages.costNote.firstRun)).toBeTruthy();
    const days = screen.getByRole("slider", { name: text.firstRunDays });
    expect(days.getAttribute("aria-valuetext")).toBe(messages.form.days(1));
    expect(days.getAttribute("aria-valuemax")).toBe("7");
    fireEvent.keyDown(days, { key: "ArrowRight" });
    fireEvent.keyDown(days, { key: "ArrowRight" });
    expect(days.getAttribute("aria-valuetext")).toBe(messages.form.days(3));

    fireEvent.click(screen.getByRole("button", { name: text.startFirstRun }));
    await waitFor(() => expect(location()).toBe("/offers"));
    expect(runsStarted()).toHaveLength(1);
    expect(await runsStarted()[0]!.json()).toEqual({ lookback_days: 3 });
  });

  it("offers the daily run, saved at once, and says it needs the app running", async () => {
    renderFirstRunStep();
    expect(await screen.findByText(text.dailyRunNote)).toBeTruthy();
    expect(screen.queryByLabelText(messages.settings.dailyRunTime)).toBeNull();

    fireEvent.click(screen.getByRole("switch", { name: messages.settings.dailyRun }));
    await waitFor(() => expect(sentRequests.some((request) => request.method === "PATCH")).toBe(true));
    const write = sentRequests.find((request) => request.method === "PATCH")!;
    expect(new URL(write.url).pathname).toBe("/settings");
    expect(await write.json()).toEqual({ daily_run_enabled: true });
    expect(await screen.findByLabelText(messages.settings.dailyRunTime)).toBeTruthy();
    expect(runsStarted()).toHaveLength(0);
  });

  it("can be left for later, starting nothing and ending the onboarding", async () => {
    renderFirstRunStep();
    fireEvent.click((await screen.findAllByRole("button", { name: text.later }))[0]!);
    await waitFor(() => expect(location()).toBe("/offers"));
    expect(runsStarted()).toHaveLength(0);
    const ended = sentRequests.find((request) => request.method === "PUT" && new URL(request.url).pathname === "/onboarding");
    expect(await ended?.json()).toEqual({ step: null });
  });

  it.each([
    ["/onboarding?step=first-run", null, "/offers"], // the onboarding ended
    ["/onboarding", "keywords", "/keywords?onboarding=1"], // the step kept, never moved back
    ["/onboarding", "profile", "/profile?onboarding=1"], // the first step, once the profile exists
  ])("opens %s, with the step %s kept, as %s", async (address, kept, opened) => {
    renderFirstRunStep(address, kept);
    await waitFor(() => expect(location()).toBe(opened));
    expect(sentRequests.some((request) => request.method === "PUT")).toBe(false);
  });

  it("keeps what the onboarding guessed until it ends, so going back a step loses nothing", async () => {
    sessionStorage.setItem("indijobhunter.criteria-guessed", "1");
    renderFirstRunStep();
    expect(await screen.findAllByRole("button", { name: text.back })).toHaveLength(1);
    expect(sessionStorage.getItem("indijobhunter.criteria-guessed")).toBe("1");

    fireEvent.click(screen.getAllByRole("button", { name: text.later })[0]!);
    await waitFor(() => expect(location()).toBe("/offers"));
    expect(sessionStorage.getItem("indijobhunter.criteria-guessed")).toBeNull();
  });
});

describe("a profile that could not be loaded", () => {
  it("says so, instead of offering to create one", async () => {
    answerApi(() => json({ detail: "down" }, 502));
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={client}>
        <MemoryRouter initialEntries={["/onboarding"]}>
          <OnboardingPage />
        </MemoryRouter>
      </QueryClientProvider>,
    );

    expect(await screen.findByText(messages.profile.loadFailed)).toBeTruthy();
    expect(screen.getByRole("button", { name: messages.offers.retry })).toBeTruthy();
    expect(screen.queryByRole("button", { name: text.fillByHand })).toBeNull();
  });
});
