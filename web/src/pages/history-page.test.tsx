import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { describe, expect, it } from "vitest";

import { TooltipProvider } from "@/components/ui/tooltip";
import { messages } from "@/messages";
import { HistoryPage } from "@/pages/history-page";
import { answerApi, json, sentRequests } from "@/test/fake-api";

const text = messages.history;
const funnel = messages.funnel;

const completedRun = {
  run_id: "run-1",
  trigger: "scheduled",
  state: "completed",
  started_at: "2026-11-03T06:00:00Z",
  finished_at: "2026-11-03T06:14:00Z",
  error: null,
  cost_usd: null,
  summary: {
    run_id: "run-1",
    profile_key: "profile-1",
    started_at: "2026-11-03T06:00:00Z",
    finished_at: "2026-11-03T06:14:00Z",
    dry_run: false,
    items_by_source: { "source-a": 300, "source-b": 100 },
    qualified_by_source: { "source-a": 10, "source-b": 2 },
    search_keywords: ["data"],
    keywords_by_source: { "source-a": { data: { found: 300, qualified: 10 } }, "source-b": { data: { found: 100, qualified: 2 } } },
    offers_by_status: { excluded: 30, qualified: 12 },
    merged_count: 8,
    already_seen_count: 350,
    stopped_by_step: { pre_filter_offers: { title: 10 }, rate_relevance: { relevance: 20 }, qualify_offer: {} },
    failed_sources: [],
    cost_by_step: {},
    total_cost_usd: 0.25,
    lookback_days: 1,
    triage_learning: { outcome: "learned", decisions: 24, patterns: 6 },
    average_score: 61.5,
  },
};

const stoppedRun = {
  run_id: "run-2",
  trigger: "manual",
  state: "stopped",
  started_at: "2026-11-02T09:00:00Z",
  finished_at: "2026-11-02T09:05:00Z",
  error: null,
  summary: null,
  cost_usd: 0.04,
};

function renderHistory(runs: unknown[] = [completedRun, stoppedRun], lastRun: unknown = null) {
  answerApi((request) => {
    const path = new URL(request.url).pathname;
    if (path === "/profile") return json({ identity: { name: "Sam Example" } });
    if (path === "/sources") return json([]);
    if (path === "/last-run") return json(lastRun);
    if (path.endsWith("/rerun")) return json({ ...completedRun, state: "running", rerun_sources: ["source-b"] }, 202);
    return json(runs);
  });
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <TooltipProvider>
        <MemoryRouter>
          <HistoryPage />
        </MemoryRouter>
      </TooltipProvider>
    </QueryClientProvider>,
  );
}

describe("the run history", () => {
  it("shows each run on one row with its main figures, the rest behind Details", async () => {
    renderHistory();

    const row = (await screen.findAllByRole("article"))[0] as HTMLElement;
    // New offers are every offer the run analysed: 30 set aside and 12 qualified.
    expect(within(row).getByText("42")).toBeTruthy();
    expect(within(row).getByText("12")).toBeTruthy();
    expect(within(row).getByText("14 min")).toBeTruthy();
    expect(within(row).getByText("$0.25")).toBeTruthy();
    expect(within(row).queryByText(funnel.stepByStep)).toBeNull();
    expect(within(row).queryByText(text.byKeyword)).toBeNull();

    const details = within(row).getByRole("button", { name: text.details });
    expect(details.getAttribute("aria-expanded")).toBe("false");
    fireEvent.click(details);

    expect(details.getAttribute("aria-expanded")).toBe("true");
    expect(within(row).getByText(text.trigger.scheduled)).toBeTruthy();
    // The funnel: 400 collected, 350 already seen, 8 duplicates, 10 set aside by their title, 32 new
    // offers rated, 20 not relevant enough, 12 kept.
    expect(within(row).getByText(funnel.stepByStep)).toBeTruthy();
    expect(within(row).getByText("350").parentElement?.textContent).toBe(`350 ${funnel.setAside("already_seen", 350)}`);
    expect(within(row).getByText("32").parentElement?.textContent).toBe(`32 ${funnel.kept("pre_filter_offers", 32)}`);
    expect(within(row).getByText("20").parentElement?.textContent).toBe(`20 ${funnel.setAside("relevance", 20)}`);
    // Before the funnel, what the run learned from the triaged offers.
    expect(within(row).getByText(messages.run.stages.summarize_triage)).toBeTruthy();
    expect(within(row).getByText("24").parentElement?.textContent).toBe(`24 ${funnel.learning.decisions(24)}`);
    expect(within(row).getByText("6").parentElement?.textContent).toBe(`6 ${funnel.learning.patterns(6)}`);
    expect(within(row).getByText(text.bySource)).toBeTruthy();
    // What each source qualified, then found.
    expect(within(row).getByText(text.sourceYieldHint)).toBeTruthy();
    const sourceRows = within(row).getByText(text.bySource).parentElement?.querySelectorAll("li");
    expect([...(sourceRows ?? [])].map((item) => item.textContent)).toEqual(["source-a10 / 300", "source-b2 / 100"]);
    expect(within(row).getByText(text.byKeyword)).toBeTruthy();
    // What the keyword qualified, then found, on each site; an offer counts once per site and keyword.
    expect(within(row).getByText(text.keywordYieldHint)).toBeTruthy();
    const keywordRow = within(row).getByRole("rowheader", { name: "data" }).closest("tr");
    expect(keywordRow?.textContent).toBe("data10 / 3002 / 100");
  });

  it("keeps a stopped run with what it cost, and says which of its offers stayed", async () => {
    renderHistory();

    const row = (await screen.findAllByRole("article"))[1] as HTMLElement;
    expect(within(row).getByText("$0.04")).toBeTruthy();
    fireEvent.click(within(row).getByRole("button", { name: text.details }));
    expect(within(row).getAllByText(text.state.stopped).length).toBeGreaterThan(0);
    expect(within(row).getByText(text.stoppedNote)).toBeTruthy();
    // The totals count what the stopped run cost too.
    expect(screen.getByText("$0.29")).toBeTruthy();
  });

  it("keeps saying there is no run when a refresh fails", async () => {
    answerApi((request) => {
      const path = new URL(request.url).pathname;
      if (path === "/profile") return json({ identity: { name: "Sam Example" } });
      return json([]);
    });
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={client}>
        <TooltipProvider>
          <MemoryRouter>
            <HistoryPage />
          </MemoryRouter>
        </TooltipProvider>
      </QueryClientProvider>,
    );
    expect(await screen.findByText(text.empty)).toBeTruthy();

    answerApi(() => json({ detail: "down" }, 502));
    await act(() => client.refetchQueries());
    // The page hears of the failure on the next task, as TanStack Query notifies its observers.
    await act(() => new Promise((resolve) => setTimeout(resolve, 0)));

    expect(screen.getByText(text.empty)).toBeTruthy();
  });

  it("offers to run the failed sources of the latest run again, and lists those run again", async () => {
    const failed = {
      ...completedRun,
      sources_to_run_again: ["source-b"],
      summary: {
        ...completedRun.summary,
        failed_sources: ["source-b"],
        reruns: [{ sources: ["source-b"], started_at: "2026-11-03T08:00:00Z", finished_at: "2026-11-03T08:02:00Z", outcome: "completed", failed_sources: ["source-b"], new_offers: 0, qualified: 0, cost_usd: 0 }],
      },
    };
    renderHistory([failed, stoppedRun]);

    const row = (await screen.findAllByRole("article"))[0] as HTMLElement;
    fireEvent.click(within(row).getByRole("button", { name: messages.run.rerun("source-b") }));
    await waitFor(() => expect(sentRequests.some((request) => new URL(request.url).pathname === "/runs/run-1/rerun")).toBe(true));
    // The other run offers nothing.
    expect(within((await screen.findAllByRole("article"))[1] as HTMLElement).queryByRole("button", { name: /again/ })).toBeNull();

    fireEvent.click(within(row).getByRole("button", { name: text.details }));
    expect(within(row).getByText(text.reruns)).toBeTruthy();
    expect(within(row).getByText(/source-b failed again 3 Nov at/)).toBeTruthy();
  });

  it("says which failed sources run again while they go, and offers no button", async () => {
    renderHistory([{ ...completedRun, summary: { ...completedRun.summary, failed_sources: ["source-b"] } }], {
      ...completedRun,
      state: "running",
      stages: [],
      rerun_sources: ["source-b"],
    });
    const row = (await screen.findAllByRole("article"))[0] as HTMLElement;
    expect(await within(row).findByText(messages.run.rerunning("source-b"))).toBeTruthy();
    expect(within(row).queryByRole("button", { name: messages.run.rerun("source-b") })).toBeNull();
  });
});
