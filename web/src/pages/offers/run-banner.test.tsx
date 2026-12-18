import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { describe, expect, it } from "vitest";

import type { Schemas } from "@/api/client";
import { TooltipProvider } from "@/components/ui/tooltip";
import { messages } from "@/messages";
import { RunBanner } from "@/pages/offers/run-banner";
import { answerApi, json, sentRequests } from "@/test/fake-api";

const text = messages.funnel;

/** The banner, the API answering `lastRun` (or what it gives at each request) as the last run. */
function renderBanner(lastRun: unknown) {
  answerApi((request) => {
    const path = new URL(request.url).pathname;
    if (path === "/last-run") return json(typeof lastRun === "function" ? lastRun() : lastRun);
    if (path.endsWith("/stop")) return json({ ...(lastRun as object), stop_requested: true }, 202);
    if (path.endsWith("/rerun")) return json({ ...(lastRun as object), state: "running", rerun_sources: ["codeur"] }, 202);
    return json([]);
  });
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <TooltipProvider>
        <RunBanner />
      </TooltipProvider>
    </QueryClientProvider>,
  );
  return client;
}

const now = new Date().toISOString();
// A run's saved summary, as the API keeps it once the run ends.
const summary = {
  run_id: "run-1",
  profile_key: "profile-1",
  started_at: now,
  finished_at: now,
  dry_run: false,
  items_by_source: { codeur: 10 },
  qualified_by_source: { codeur: 2 },
  search_keywords: ["data"],
  keywords_by_source: {},
  offers_by_status: { qualified: 2 },
  merged_count: 0,
  already_seen_count: 0,
  stopped_by_step: {},
  failed_sources: [],
  cost_by_step: {},
  total_cost_usd: 0.1,
  lookback_days: 1,
  triage_learning: { outcome: "too_few", decisions: 0, patterns: 0 },
} satisfies Schemas["RunSummary"];

describe("the run banner", () => {
  it("opens the run going now in a window that follows its steps", async () => {
    renderBanner({
      run_id: "run-1",
      state: "running",
      started_at: now,
      stage: "rate_relevance",
      stages: [
        { node: "collect_offers", started: 2, finished: 2, counts: { raw_items: 400 }, started_at: now, finished_at: now },
        {
          node: "pre_filter_offers",
          started: 1,
          finished: 1,
          counts: { to_rate: 34, merges: 8, already_seen_count: 350 },
          offers_by_status: { excluded: 8 },
          started_at: now,
          finished_at: now,
        },
        { node: "rate_relevance", started: 34, finished: 20, counts: { relevant: 12 }, offers_by_status: { excluded: 8 }, started_at: now },
      ],
    });

    fireEvent.click(await screen.findByRole("button", { name: text.liveDetails }));

    const window = await screen.findByRole("dialog", { name: text.title.running });
    expect(within(window).getByText("400").parentElement?.textContent).toBe(`400 ${text.kept("collect_offers", 400)}`);
    expect(within(window).getByText("34").parentElement?.textContent).toBe(`34 ${text.kept("pre_filter_offers", 34)}`);
    expect(within(window).getByText("20 / 34")).toBeTruthy();
    expect(within(window).getByText(messages.run.stages.qualify_offer!)).toBeTruthy();

    // The "i" after a step's name says what the step does.
    const step = messages.run.stages.pre_filter_offers!;
    fireEvent.click(within(window).getByRole("button", { name: text.about(step) }));
    expect((await screen.findAllByText(text.explain.pre_filter_offers!)).length).toBeGreaterThan(0);
  });

  it("has the offers read again once the run ends", async () => {
    let ended = false;
    const client = renderBanner(() =>
      ended
        ? { run_id: "run-1", state: "completed", started_at: now, finished_at: now, stages: [], summary: null }
        : { run_id: "run-1", state: "running", started_at: now, stage: "qualify_offer", stages: [] },
    );
    // The inbox as it was read before the run's new offers.
    const inbox = ["inbox", "to_review", {}];
    client.setQueryData(inbox, { offers: [] });
    await screen.findByText(messages.run.running);

    ended = true;
    await act(() => client.refetchQueries({ queryKey: ["last-run"] }));

    await waitFor(() => expect(client.getQueryState(inbox)?.isInvalidated).toBe(true));
  });

  it("has the offers read again each time the run going now qualifies one", async () => {
    let qualified = 0;
    const client = renderBanner(() => ({
      run_id: "run-1",
      state: "running",
      started_at: now,
      stage: "analyse_offer",
      stages: [{ node: "analyse_offer", started: 3, finished: qualified, offers_by_status: { qualified }, started_at: now }],
    }));
    const inbox = ["inbox", "to_review", {}];
    client.setQueryData(inbox, { offers: [] });
    // The banner's step while the offers go, with how many ended their way.
    expect(await screen.findByText(`${messages.run.stages.analyse_offer!} · 0 / 3`)).toBeTruthy();
    expect(client.getQueryState(inbox)?.isInvalidated).toBe(false);

    qualified = 1;
    await act(() => client.refetchQueries({ queryKey: ["last-run"] }));

    await waitFor(() => expect(client.getQueryState(inbox)?.isInvalidated).toBe(true));
  });

  it("announces where the run stands but not its polled progress, then how it ended", async () => {
    let ended = false;
    const client = renderBanner(
      () =>
        ended
          ? { run_id: "run-1", state: "completed", started_at: now, finished_at: now, stages: [], summary: { ...summary, failed_sources: ["codeur"] } }
          : {
              run_id: "run-1",
              state: "running",
              started_at: now,
              stage: "rate_relevance",
              stages: [{ node: "rate_relevance", started: 34, finished: 20, counts: {}, started_at: now }],
            },
    );

    const progress = await screen.findByText(`${messages.run.stages.rate_relevance} · 20 / 34`);
    const status = screen.getByRole("status");
    expect(status.textContent).toBe(messages.run.running);
    expect(status.contains(progress)).toBe(false);

    ended = true;
    await act(() => client.refetchQueries({ queryKey: ["last-run"] }));

    await waitFor(() => expect(screen.getByRole("status").textContent).toContain(messages.run.failedSources("codeur")));
  });

  it("tells a run a restart cut short for good, which can start again", async () => {
    renderBanner({ run_id: "run-1", state: "interrupted", started_at: now, finished_at: now, stages: [], summary: null });

    expect(await screen.findByText(messages.run.interrupted)).toBeTruthy();
    expect(screen.getByRole("status").textContent).toContain(messages.run.interruptedNote);
    expect((screen.getByRole("button", { name: messages.run.start }) as HTMLButtonElement).disabled).toBe(false);
  });

  it("tells a run going on after a restart", async () => {
    renderBanner({ run_id: "run-1", state: "running", started_at: now, resumed: true, stage: "qualify_offer", stages: [] });

    expect(await screen.findByText(messages.run.resumed)).toBeTruthy();
    expect(screen.getByText(messages.run.running)).toBeTruthy();
  });

  it("offers no live details when no run goes", async () => {
    renderBanner({ run_id: "run-1", state: "completed", started_at: now, finished_at: now, stages: [], summary: null });
    await screen.findByText(/Run /);
    expect(screen.queryByRole("button", { name: text.liveDetails })).toBeNull();
  });

  it("links a run refused for what the profile lacks to the page that holds it", async () => {
    answerApi((request) => {
      const path = new URL(request.url).pathname;
      if (path === "/last-run") return json({ run_id: "run-1", state: "completed", started_at: now, finished_at: now, stages: [], summary: null });
      if (path === "/runs") {
        const issues = [{ field: "work_mode.home_area", message: "name the city you would go to work from, for hybrid or onsite work" }];
        return json({ detail: "invalid profile", source: "profile", issues }, 422);
      }
      return json([]);
    });
    const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
    render(
      <QueryClientProvider client={client}>
        <MemoryRouter>
          <TooltipProvider>
            <RunBanner />
          </TooltipProvider>
        </MemoryRouter>
      </QueryClientProvider>,
    );

    fireEvent.click(await screen.findByRole("button", { name: messages.run.start }));

    const refusal = await screen.findByRole("alert");
    expect(refusal.textContent).toContain(messages.run.startFailed);
    const link = within(refusal).getByRole("link", { name: messages.run.completeOn(messages.pages.criteria) });
    expect(link.getAttribute("href")).toBe("/criteria");
  });

  it("shows the run already going when the API refuses to start one", async () => {
    // The daily run started after the banner read the last run.
    let lastRun: object = { run_id: "run-1", state: "completed", started_at: now, finished_at: now, stages: [], summary: null };
    answerApi((request) => {
      const path = new URL(request.url).pathname;
      if (path === "/last-run") return json(lastRun);
      if (path === "/runs") {
        lastRun = { run_id: "run-2", state: "running", started_at: now, stage: "collect_offers", stages: [] };
        return json({ detail: "A run of this profile is already in progress." }, 409);
      }
      return json([]);
    });
    const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
    render(
      <QueryClientProvider client={client}>
        <TooltipProvider>
          <RunBanner />
        </TooltipProvider>
      </QueryClientProvider>,
    );

    fireEvent.click(await screen.findByRole("button", { name: messages.run.start }));

    expect(await screen.findByRole("button", { name: text.liveDetails })).toBeTruthy();
    expect(screen.getByRole("button", { name: messages.stopRun.stop })).toBeTruthy();
    expect(screen.queryByRole("button", { name: messages.run.start })).toBeNull();
    expect(screen.getByRole("alert").textContent).toBe(messages.errors.runInProgress);

    // Once that run ends, the refusal goes with it.
    lastRun = { run_id: "run-2", state: "completed", started_at: now, finished_at: now, stages: [], summary: null };
    await act(() => client.refetchQueries({ queryKey: ["last-run"] }));
    expect(await screen.findByRole("button", { name: messages.run.start })).toBeTruthy();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("shows the run ended when the API refuses to stop it, as it ended just before", async () => {
    let lastRun: object = { run_id: "run-1", state: "running", started_at: now, stage: "qualify_offer", stages: [] };
    answerApi((request) => {
      const path = new URL(request.url).pathname;
      if (path === "/last-run") return json(lastRun);
      if (path.endsWith("/stop")) return json({ detail: "The run is not running." }, 409);
      return json([]);
    });
    const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
    render(
      <QueryClientProvider client={client}>
        <TooltipProvider>
          <RunBanner />
        </TooltipProvider>
      </QueryClientProvider>,
    );

    fireEvent.click(await screen.findByRole("button", { name: messages.stopRun.stop }));
    const confirm = await screen.findByRole("dialog", { name: messages.stopRun.confirmTitle });
    // The run ends between the banner's last poll and the click.
    lastRun = { run_id: "run-1", state: "completed", started_at: now, finished_at: now, stages: [], summary: null };
    fireEvent.click(within(confirm).getByRole("button", { name: messages.stopRun.stop }));

    expect(await screen.findByRole("button", { name: messages.run.start })).toBeTruthy();
    expect(screen.queryByRole("button", { name: messages.stopRun.stop })).toBeNull();
  });

  it("stops the run going now once the user confirms", async () => {
    renderBanner({ run_id: "run-1", state: "running", started_at: now, stage: "collect_offers", stages: [] });

    fireEvent.click(await screen.findByRole("button", { name: messages.stopRun.stop }));
    const confirm = await screen.findByRole("dialog", { name: messages.stopRun.confirmTitle });
    expect(sentRequests.some((request) => request.url.endsWith("/stop"))).toBe(false);
    fireEvent.click(within(confirm).getByRole("button", { name: messages.stopRun.stop }));

    await screen.findByRole("button", { name: messages.stopRun.stopping });
    const stop = sentRequests.find((request) => request.url.endsWith("/stop"));
    expect(stop?.method).toBe("POST");
    expect(new URL(stop!.url).pathname).toBe("/runs/run-1/stop");
  });

  it("offers to run the failed sources of the latest run again, then follows them", async () => {
    const ended = { run_id: "run-1", state: "completed", started_at: now, finished_at: now, stages: [], summary: { ...summary, failed_sources: ["codeur"] } };
    let rerunning = false;
    const client = renderBanner(() =>
      rerunning ? { ...ended, state: "running", finished_at: null, stage: "collect_offers", rerun_sources: ["codeur"] } : { ...ended, sources_to_run_again: ["codeur"] },
    );

    fireEvent.click(await screen.findByRole("button", { name: messages.run.rerun("codeur") }));

    await waitFor(() => expect(sentRequests.some((request) => request.url.endsWith("/rerun"))).toBe(true));
    const rerun = sentRequests.find((request) => request.url.endsWith("/rerun"));
    expect(rerun?.method).toBe("POST");
    expect(new URL(rerun!.url).pathname).toBe("/runs/run-1/rerun");
    rerunning = true;
    await act(() => client.refetchQueries({ queryKey: ["last-run"] }));
    expect(await screen.findByText(messages.run.rerunning("codeur"))).toBeTruthy();
    expect(screen.queryByRole("button", { name: messages.run.rerun("codeur") })).toBeNull();
  });

  it("says how the latest run of its failed sources again ended", async () => {
    renderBanner({
      run_id: "run-1",
      state: "completed",
      started_at: now,
      finished_at: now,
      stages: [],
      summary: {
        ...summary,
        reruns: [{ sources: ["codeur"], started_at: now, finished_at: now, outcome: "completed", failed_sources: [], new_offers: 3, qualified: 1, cost_usd: 0.01 }],
      },
    });
    await waitFor(() => expect(screen.getByRole("status").textContent).toContain("codeur run again today at"));
    expect(screen.getByRole("status").textContent).toContain("3 new offers, 1 qualified");
  });
});
