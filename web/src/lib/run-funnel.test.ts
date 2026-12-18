import { describe, expect, it } from "vitest";

import type { Schemas } from "@/api/client";
import { funnelOfStages, funnelOfSummary, learningOfStages, learningOfSummary } from "@/lib/run-funnel";

const summary = {
  run_id: "run-1",
  profile_key: "profile-1",
  started_at: "2026-11-03T06:00:00Z",
  finished_at: "2026-11-03T06:14:00Z",
  dry_run: false,
  items_by_source: { "source-a": 300, "source-b": 100 },
  qualified_by_source: { "source-a": 10, "source-b": 2 },
  search_keywords: [],
  keywords_by_source: {},
  // 400 collected: 350 already seen, 8 merged, 42 new.
  offers_by_status: { excluded: 28, qualified: 12, error: 2 },
  merged_count: 8,
  already_seen_count: 350,
  stopped_by_step: {
    pre_filter_offers: { title: 5, daily_rate: 3 },
    rate_relevance: { relevance: 15, error: 1 },
    qualify_offer: { language: 2, relevance: 3, error: 1 },
  },
  failed_sources: [],
  cost_by_step: {},
  total_cost_usd: 0.25,
  lookback_days: 1,
  triage_learning: { outcome: "too_few", decisions: 0, patterns: 0 },
} satisfies Schemas["RunSummary"];

const at = (minute: number) => `2026-11-03T06:${String(minute).padStart(2, "0")}:00Z`;

describe("a run's funnel", () => {
  it("follows what each step kept and set aside, from the saved summary", () => {
    const steps = funnelOfSummary(summary);
    expect(steps.map((step) => [step.node, step.received, step.kept])).toEqual([
      ["collect_offers", 400, 400],
      ["pre_filter_offers", 400, 34],
      ["rate_relevance", 34, 18],
      ["fetch_offer_details", 18, 18],
      ["qualify_offer", 18, 12],
    ]);
    expect(steps[1]!.setAside).toEqual([
      { reason: "already_seen", count: 350 },
      { reason: "merged", count: 8 },
      { reason: "title", count: 5 },
      { reason: "daily_rate", count: 3 },
    ]);
    expect(steps[4]!.setAside).toEqual([
      { reason: "relevance", count: 3 },
      { reason: "language", count: 2 },
    ]);
    expect([steps[2]!.errors, steps[4]!.errors]).toEqual([1, 1]);
    expect(steps.every((step) => step.state === "done" && step.seconds === null)).toBe(true);
  });

  it("fills in while the run goes, with each step's progress and time", () => {
    const stages: Schemas["StageStatus"][] = [
      { node: "plan_collection", started: 1, finished: 1, started_at: at(0), finished_at: at(0) },
      { node: "collect_offers", started: 2, finished: 2, counts: { raw_items: 400 }, started_at: at(0), finished_at: at(2) },
      {
        node: "pre_filter_offers",
        started: 1,
        finished: 1,
        counts: { to_rate: 34, merges: 8, already_seen_count: 350, results: 8 },
        offers_by_status: { excluded: 8 },
        started_at: at(2),
        finished_at: at(2),
      },
      {
        // The offers start their relevance as they go: 20 rated, 5 being rated, 9 not yet.
        node: "rate_relevance",
        started: 25,
        finished: 20,
        counts: { relevant: 12, results: 8 },
        offers_by_status: { excluded: 7, error: 1 },
        started_at: at(2),
        finished_at: null,
      },
    ];
    const steps = funnelOfStages(stages, false, new Date(at(5)).getTime());
    expect(steps.map((step) => step.state)).toEqual(["done", "done", "running", "waiting", "waiting"]);
    expect(steps[0]).toMatchObject({ kept: 400, seconds: 120, progress: null });
    expect(steps[1]).toMatchObject({
      received: 400,
      kept: 34,
      setAside: [
        { reason: "already_seen", count: 350 },
        { reason: "merged", count: 8 },
        { reason: "excluded", count: 8 },
      ],
    });
    expect(steps[2]).toMatchObject({
      received: 34,
      kept: 12,
      setAside: [{ reason: "excluded", count: 7 }],
      errors: 1,
      progress: { finished: 20, total: 34 },
      seconds: 180,
    });
    expect(steps[3]!.received).toBeNull();
  });
});

describe("the steps of the offers' ways while they go", () => {
  it("counts each step's offers out of all those that can reach it so far", () => {
    const stages: Schemas["StageStatus"][] = [
      { node: "pre_filter_offers", started: 1, finished: 1, counts: { to_rate: 40 }, started_at: at(0), finished_at: at(0) },
      { node: "analyse_offer", started: 40, finished: 20, started_at: at(0), finished_at: null },
      { node: "rate_relevance", started: 30, finished: 28, counts: { relevant: 12, results: 16 }, offers_by_status: { excluded: 16 }, started_at: at(0), finished_at: null },
      // One offer listed in full and eight pages read; three relevant offers wait for theirs.
      {
        node: "fetch_offer_details",
        started: 12,
        finished: 9,
        counts: { to_qualify: 9 },
        started_at: at(1),
        finished_at: null,
        sources: [{ source: "linkedin", state: "reading", count: 8, total: 11, started_at: at(1) }],
      },
      { node: "qualify_offer", started: 7, finished: 4, counts: { results: 4 }, offers_by_status: { qualified: 3, excluded: 1 }, started_at: at(1), finished_at: null },
    ];
    const [, , relevance, details, qualify] = funnelOfStages(stages, false, new Date(at(3)).getTime());
    expect(relevance).toMatchObject({ received: 40, kept: 12, progress: { finished: 28, total: 40 } });
    expect(details).toMatchObject({ received: 12, kept: 9, progress: { finished: 9, total: 12 } });
    expect(qualify).toMatchObject({ received: 9, kept: 3, progress: { finished: 4, total: 9 } });
  });
});

describe("a step of the offers' ways once every offer went through it", () => {
  const before = (relevanceFinished: number, detailsFinished: number, linkedinPages: number): Schemas["StageStatus"][] => [
    { node: "pre_filter_offers", started: 1, finished: 1, counts: { to_rate: 40 }, started_at: at(0), finished_at: at(0) },
    { node: "analyse_offer", started: 40, finished: 30, started_at: at(1), finished_at: null },
    {
      node: "rate_relevance",
      started: relevanceFinished,
      finished: relevanceFinished,
      counts: { relevant: 12 },
      offers_by_status: { excluded: relevanceFinished - 12 },
      started_at: at(1),
      finished_at: null,
      last_branch_finished_at: at(4),
    },
    {
      node: "fetch_offer_details",
      started: 12,
      finished: detailsFinished,
      counts: { to_qualify: detailsFinished },
      started_at: at(2),
      finished_at: null,
      last_branch_finished_at: at(7),
      sources: [{ source: "linkedin", state: "reading", count: linkedinPages, total: 11, started_at: at(2) }],
    },
  ];

  it("shows the relevance done, with its time to its last offer, while the pages are read", () => {
    const [, , relevance, details] = funnelOfStages(before(40, 9, 8), false, Date.parse(at(9)));
    expect(relevance).toMatchObject({ state: "done", progress: null, seconds: 180 });
    expect(details).toMatchObject({ state: "running", progress: { finished: 9, total: 12 } });
    expect(details!.sources.map((share) => share.state)).toEqual(["reading"]);
  });

  it("shows the pages done once every relevant offer went through them, and each source done", () => {
    const [, , , details] = funnelOfStages(before(40, 12, 11), false, Date.parse(at(9)));
    expect(details).toMatchObject({ state: "done", progress: null, seconds: 300 });
    expect(details!.sources.map((share) => [share.state, share.seconds])).toEqual([["done", null]]);
  });

  it("shows the analysis done once every offer read in full went through it, after the pages", () => {
    const analysis = (finished: number): Schemas["StageStatus"] => ({
      node: "qualify_offer",
      started: finished,
      finished,
      offers_by_status: { qualified: 3, excluded: finished - 3 },
      started_at: at(3),
      finished_at: null,
      last_branch_finished_at: at(8),
    });
    // The pages still going: 12 offers may reach the analysis, 9 did.
    expect(funnelOfStages([...before(40, 9, 8), analysis(9)], false, Date.parse(at(9)))[4]!.state).toBe("running");
    const [, , , details, qualify] = funnelOfStages([...before(40, 12, 11), analysis(12)], false, Date.parse(at(9)));
    expect(details!.state).toBe("done");
    expect(qualify).toMatchObject({ state: "done", progress: null, seconds: 300 });
  });

  it("keeps a step going while offers can still reach it", () => {
    // 38 of 40 offers rated: two more may still be relevant and ask for their page.
    const [, , relevance, details] = funnelOfStages(before(38, 12, 11), false, Date.parse(at(9)));
    expect([relevance!.state, details!.state]).toEqual(["running", "running"]);
  });
});

describe("the collection's bar while it goes", () => {
  it("counts the sources done and failed out of those it started, then no more once it ended", () => {
    const sources: Schemas["SourceStatus"][] = [
      { source: "free_work", state: "done", count: 31, started_at: at(0), finished_at: at(1) },
      { source: "codeur", state: "done", count: 33, started_at: at(0), finished_at: at(1) },
      { source: "upwork", state: "failed", count: 0, started_at: at(0), finished_at: at(0) },
      { source: "linkedin", state: "reading", count: 0, started_at: at(0) },
    ];
    const going = { node: "collect_offers", started: 8, finished: 3, counts: { raw_items: 64 }, started_at: at(0), finished_at: null, sources };
    expect(funnelOfStages([going], false, Date.parse(at(2)))[0]!.sourcesEnded).toEqual({ done: 2, failed: 1, total: 8 });
    expect(funnelOfStages([{ ...going, finished: 8, finished_at: at(5) }])[0]!.sourcesEnded).toBeNull();
  });
});

describe("the sources of the steps that read the sites", () => {
  it("shows each source's offers once it is done, and those still reading with their time", () => {
    const collect: Schemas["StageStatus"] = {
      node: "collect_offers",
      started: 3,
      finished: 2,
      counts: { raw_items: 146 },
      started_at: at(0),
      finished_at: null,
      sources: [
        { source: "linkedin", state: "reading", count: 0, started_at: at(0) },
        { source: "codeur", state: "failed", count: 0, started_at: at(0), finished_at: at(0) },
        { source: "free_work", state: "done", count: 146, started_at: at(0), finished_at: at(1) },
      ],
    };
    const [collection] = funnelOfStages([collect], false, Date.parse(at(9)));
    expect(collection!.progress).toEqual({ finished: 2, total: 3 });
    // Done first, then failed, then still reading.
    expect(collection!.sources).toEqual([
      { source: "free_work", state: "done", count: 146, total: null, seconds: null },
      { source: "codeur", state: "failed", count: 0, total: null, seconds: null },
      { source: "linkedin", state: "reading", count: 0, total: null, seconds: 540 },
    ]);
    // A run that stopped leaves no source reading.
    const [stopped] = funnelOfStages([collect], true, Date.parse(at(9)));
    expect(stopped!.sources.map((share) => share.state)).toEqual(["done", "failed", "stopped"]);
  });

  it("follows the detail pages each source opened while the step goes", () => {
    const stages: Schemas["StageStatus"][] = [
      { node: "rate_relevance", started: 40, finished: 40, counts: { relevant: 50 }, started_at: at(2), finished_at: at(3) },
      {
        // Each relevant offer reaches it: 40 passed on, 10 still waiting for their page.
        node: "fetch_offer_details",
        started: 50,
        finished: 40,
        counts: { to_qualify: 40 },
        started_at: at(3),
        finished_at: null,
        sources: [
          { source: "linkedin", state: "reading", count: 37, total: 47, started_at: at(3) },
          { source: "welcome_to_the_jungle", state: "done", count: 2, total: 2, started_at: at(3), finished_at: at(3) },
        ],
      },
    ];
    const details = funnelOfStages(stages, false, Date.parse(at(5)))[3]!;
    // 1 offer listed in full needs no page: 1 + 37 + 2 handled out of 50.
    expect(details).toMatchObject({ state: "running", received: 50, kept: 40, progress: { finished: 40, total: 50 } });
    expect(details.sources.map((share) => [share.source, share.count, share.total])).toEqual([
      ["welcome_to_the_jungle", 2, 2],
      ["linkedin", 37, 47],
    ]);
    // A run stopped meanwhile keeps the pages each source went through.
    const stopped = funnelOfStages(stages, true, Date.parse(at(5)))[3]!;
    expect(stopped.sources.map((share) => [share.source, share.state, share.count])).toEqual([
      ["welcome_to_the_jungle", "done", 2],
      ["linkedin", "stopped", 37],
    ]);
  });

  it("shows each source's offers from the saved summary, the failed ones after", () => {
    const saved = { ...summary, items_by_source: { "source-a": 300, "source-b": 100, "source-c": 0 }, failed_sources: ["source-c"] };
    const [collection, , , details] = funnelOfSummary(saved);
    expect(collection!.sources).toEqual([
      { source: "source-a", state: "done", count: 300, total: null, seconds: null },
      { source: "source-b", state: "done", count: 100, total: null, seconds: null },
      { source: "source-c", state: "failed", count: 0, total: null, seconds: null },
    ]);
    expect(details!.sources).toEqual([]); // the pages opened are not saved
  });
});

describe("the time each step took, from the saved summary", () => {
  it("shows the durations the run saved, a step it did not save without one", () => {
    const saved = { ...summary, step_seconds: { summarize_triage: 2, collect_offers: 531, rate_relevance: 95 } };
    expect(funnelOfSummary(saved).map((step) => step.seconds)).toEqual([531, null, 95, null, null]);
    expect(learningOfSummary(saved).seconds).toBe(2);
  });
});

describe("the learning step", () => {
  it("says what the run learned once it ended", () => {
    const learning = { outcome: "learned" as const, decisions: 24, patterns: 6 };
    const stage = { node: "summarize_triage", started: 1, finished: 1, started_at: at(0), finished_at: at(1) };
    expect(learningOfSummary({ ...summary, triage_learning: learning }, [stage])).toEqual({ state: "done", seconds: 60, learning });
  });

  it("waits, then goes, while the run goes", () => {
    expect(learningOfStages([], false, Date.parse(at(0)))).toEqual({ state: "waiting", seconds: null, learning: null });
    const going = { node: "summarize_triage", started: 1, finished: 0, started_at: at(0) };
    expect(learningOfStages([going], false, Date.parse(at(1)))).toEqual({ state: "running", seconds: 60, learning: null });
  });
});
