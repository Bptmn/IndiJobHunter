/**
 * A run's funnel: what each step received, passed on and set aside, built the same way from the
 * steps a run reports while it goes (`stages`) and from the summary it saves once it ends. The
 * steps that read the sites also give each source's share: its offers collected, or the detail
 * pages it went through out of those it has to.
 *
 * A step of the offers' ways (relevance, detail pages, analysis) ends, for the API, only once every
 * offer's way has: the funnel shows it done as soon as every offer that can reach it went through
 * it, with the time its last offer did.
 */
import type { Schemas } from "@/api/client";

type Stage = Schemas["StageStatus"];
type SourceStatus = Schemas["SourceStatus"];
type Summary = Schemas["RunSummary"];

/** The step before the funnel: what the run learned from the user's triage (docs/run-graph.md). */
export const LEARNING_STEP = "summarize_triage";

/** The steps the funnel shows, in the run's order (docs/run-graph.md). */
export const FUNNEL_STEPS = ["collect_offers", "pre_filter_offers", "rate_relevance", "fetch_offer_details", "qualify_offer"] as const;
export type FunnelNode = (typeof FUNNEL_STEPS)[number];

/** Why offers stopped at a step: a filter stage, offers already read (`already_seen`, `merged`),
 * or, while the run goes and the filter is not known yet, `excluded`. */
type SetAside = { reason: string; count: number };

/** A source's share of the collection or of the detail pages. `stopped`: still reading when the
 * run ended (stopped or failed). */
export type SourceShare = {
  source: string;
  state: "reading" | "done" | "failed" | "stopped";
  /** The offers it collected, or the detail pages it went through (opened, or passed once its
   * site refused or its page budget ran out). */
  count: number;
  /** The detail pages its offers asked for so far; null for a collection. */
  total: number | null;
  /** While it reads, for how long; null once it ended. */
  seconds: number | null;
};

export type FunnelStep = {
  node: FunnelNode;
  state: "done" | "running" | "waiting";
  /** Offers that reached the step; for the collection, what it read. */
  received: number | null;
  /** Offers it passed on to the next step: for the collection, those it read. */
  kept: number | null;
  setAside: SetAside[];
  errors: number;
  /** While a step that runs once per source or per offer goes: how many finished. */
  progress: { finished: number; total: number } | null;
  /** How long it took, or has been going; for a run read back from the database, as it saved it
   * (a run taken up after a restart saved none). */
  seconds: number | null;
  /** For the collection and the detail pages: each source's share, those done first. */
  sources: SourceShare[];
  /** For the collection while it goes: its sources done and failed out of those it started, which
   * its bar shows, a source's offers being known only once it ends. */
  sourcesEnded: { done: number; failed: number; total: number } | null;
};

const sum = (values: Record<string, number> | undefined) => Object.values(values ?? {}).reduce((total, value) => total + value, 0);

/** How long a step took, to its last branch's end once it is `settled` (every offer went through
 * it) or ended, or how long it has been going. */
function secondsOf(stage: Stage | undefined, now: number, settled = false): number | null {
  if (!stage?.started_at) return null;
  const endedAt = stage.finished_at || settled ? (stage.last_branch_finished_at ?? stage.finished_at) : null;
  const end = endedAt ? new Date(endedAt).getTime() : now;
  return Math.max(0, Math.round((end - new Date(stage.started_at).getTime()) / 1000));
}

function stateOf(stage: Stage | undefined, ended: boolean, settled = false): FunnelStep["state"] {
  if (!stage) return "waiting";
  return stage.finished_at || ended || settled ? "done" : "running";
}

function progressOf(stage: Stage | undefined): FunnelStep["progress"] {
  if (!stage || stage.finished_at || stage.started <= 1) return null;
  return { finished: stage.finished, total: stage.started };
}

function readingSeconds(source: SourceStatus, now: number): number {
  return Math.max(0, Math.round((now - new Date(source.started_at).getTime()) / 1000));
}

const shareOrder: Record<SourceShare["state"], number> = { done: 0, failed: 1, stopped: 2, reading: 3 };

/** Done sources first, the most offers or pages first, then those that failed, then those still
 * reading, in the order they started. */
function inShareOrder(shares: SourceShare[]): SourceShare[] {
  return shares
    .map((sourceShare, index) => ({ sourceShare, index }))
    .sort(
      (a, b) =>
        shareOrder[a.sourceShare.state] - shareOrder[b.sourceShare.state] ||
        (a.sourceShare.state === "done" ? b.sourceShare.count - a.sourceShare.count : 0) ||
        a.index - b.index,
    )
    .map(({ sourceShare }) => sourceShare);
}

/** The sources' shares of a step the run reported: `ended` once the run stopped, so none still
 * reads; `settled` once every offer went through the step, so each one's pages are done. */
function sharesOf(stage: Stage | undefined, ended: boolean, now: number, settled = false): SourceShare[] {
  return inShareOrder(
    (stage?.sources ?? []).map((source) => {
      const reading = source.state === "reading" && !ended && !settled;
      const state = source.state !== "reading" ? source.state : ended ? "stopped" : settled ? "done" : "reading";
      return {
        source: source.source,
        state,
        count: source.count ?? 0,
        total: source.total ?? null,
        seconds: reading ? readingSeconds(source, now) : null,
      };
    }),
  );
}

/** Each source's offers from a run's summary, those that failed after. */
function sharesOfSummary(summary: Summary): SourceShare[] {
  return inShareOrder(
    Object.entries(summary.items_by_source).map(([source, count]) => ({
      source,
      state: summary.failed_sources.includes(source) ? "failed" : "done",
      count,
      total: null,
      seconds: null,
    })),
  );
}

/** The funnel of a run that ended, from its summary; each step's duration comes from `stages` when
 * the process still has them, else from the summary. */
export function funnelOfSummary(summary: Summary, stages: Stage[] = [], now = Date.now()): FunnelStep[] {
  const byNode = new Map(stages.map((stage) => [stage.node, stage]));
  const stopped = summary.stopped_by_step;
  const reasons = (node: FunnelNode): SetAside[] =>
    Object.entries(stopped[node] ?? {})
      .filter(([reason]) => reason !== "error")
      .map(([reason, count]) => ({ reason, count }))
      .sort((a, b) => b.count - a.count);
  const errorsAt = (node: FunnelNode) => stopped[node]?.error ?? 0;

  const collected = sum(summary.items_by_source);
  // Every new offer is in `offers_by_status`; each step keeps those not stopped at it or before.
  const afterPreFilter = sum(summary.offers_by_status) - sum(stopped.pre_filter_offers);
  const afterRelevance = afterPreFilter - sum(stopped.rate_relevance);
  const step = (node: FunnelNode, fields: Pick<FunnelStep, "received" | "kept"> & Partial<FunnelStep>): FunnelStep => ({
    node,
    state: "done",
    setAside: [],
    errors: 0,
    progress: null,
    seconds: secondsOf(byNode.get(node), now) ?? summary.step_seconds?.[node] ?? null,
    sources: [],
    sourcesEnded: null,
    ...fields,
  });
  return [
    step("collect_offers", { received: collected, kept: collected, sources: sharesOfSummary(summary) }),
    step("pre_filter_offers", {
      received: collected,
      kept: afterPreFilter,
      setAside: [
        { reason: "already_seen", count: summary.already_seen_count },
        { reason: "merged", count: summary.merged_count },
        ...reasons("pre_filter_offers"),
      ].filter((entry) => entry.count > 0),
    }),
    step("rate_relevance", { received: afterPreFilter, kept: afterRelevance, setAside: reasons("rate_relevance"), errors: errorsAt("rate_relevance") }),
    // The pages each source opened are not saved: known only while the process has the run's steps.
    step("fetch_offer_details", { received: afterRelevance, kept: afterRelevance, sources: sharesOf(byNode.get("fetch_offer_details"), true, now) }),
    step("qualify_offer", {
      received: afterRelevance,
      kept: summary.offers_by_status.qualified ?? 0,
      setAside: reasons("qualify_offer"),
      errors: errorsAt("qualify_offer"),
    }),
  ];
}

/** The funnel of a run going now, from the steps it reported so far; `ended` once it stopped
 * (failed), so no step shows as still going. */
export function funnelOfStages(stages: Stage[], ended = false, now = Date.now()): FunnelStep[] {
  const byNode = new Map(stages.map((stage) => [stage.node, stage]));
  const collect = byNode.get("collect_offers");
  const preFilter = byNode.get("pre_filter_offers");
  const relevance = byNode.get("rate_relevance");
  const details = byNode.get("fetch_offer_details");
  const qualify = byNode.get("qualify_offer");
  // A step's counts are known once it finished; a fan-out's grow as its branches finish.
  const finished = (stage: Stage | undefined, key: string) => (stage?.finished_at ? (stage.counts?.[key] ?? 0) : null);
  const growing = (stage: Stage | undefined, key: string) => (stage ? (stage.counts?.[key] ?? 0) : null);

  const collected = growing(collect, "raw_items");
  const toRate = finished(preFilter, "to_rate");
  // Without a relevance filter the run goes straight to the details: every offer to rate is kept.
  const relevant = relevance ? growing(relevance, "relevant") : details ? toRate : null;
  // Each offer's way writes what its detail-page step passed on, page read or not needed.
  const toQualify = growing(details, "to_qualify");
  // The steps of the offers' ways start as each offer reaches them: their progress counts the
  // offers that went through out of all those that can reach them so far.
  // A step of the offers' ways is settled once every offer that can reach it went through it: the
  // previous step settled, and as many offers passed it as reached it.
  const relevanceSettled = relevance ? toRate !== null && relevance.finished >= toRate : toRate !== null;
  const detailsSettled = !!details && relevanceSettled && relevant !== null && toQualify !== null && toQualify >= relevant;
  const qualifySettled = !!qualify && detailsSettled && toQualify !== null && qualify.finished >= toQualify;
  const going = (stage: Stage | undefined, settled = false) => !ended && !settled && stage !== undefined && !stage.finished_at;
  const ofOffers = (stage: Stage | undefined, total: number | null, settled: boolean) =>
    going(stage, settled) && total !== null ? { finished: stage!.finished, total } : null;
  const base = (node: FunnelNode, stage: Stage | undefined, settled = false) => ({
    node,
    state: stateOf(stage, ended, settled),
    progress: ended || settled ? null : progressOf(stage),
    seconds: secondsOf(stage, now, ended || settled),
    errors: stage?.offers_by_status?.error ?? 0,
    sources: sharesOf(stage, ended, now, settled),
    sourcesEnded: null,
  });
  const collectShares = sharesOf(collect, ended, now);
  const ofSources = (state: SourceShare["state"]) => collectShares.filter((share) => share.state === state).length;
  const excluded = (stage: Stage | undefined): SetAside[] => {
    const count = stage?.offers_by_status?.excluded ?? 0;
    return count > 0 ? [{ reason: "excluded", count }] : [];
  };
  return [
    {
      ...base("collect_offers", collect),
      received: collected,
      kept: collected,
      setAside: [],
      sourcesEnded: going(collect) ? { done: ofSources("done"), failed: ofSources("failed"), total: collect!.started } : null,
    },
    {
      ...base("pre_filter_offers", preFilter),
      received: preFilter ? collected : null,
      kept: toRate,
      setAside: preFilter?.finished_at
        ? [
            { reason: "already_seen", count: preFilter.counts?.already_seen_count ?? 0 },
            { reason: "merged", count: preFilter.counts?.merges ?? 0 },
            ...excluded(preFilter),
          ].filter((entry) => entry.count > 0)
        : [],
    },
    {
      ...base("rate_relevance", relevance, relevanceSettled),
      received: relevance ? toRate : null,
      kept: relevant,
      setAside: excluded(relevance),
      progress: ofOffers(relevance, toRate, relevanceSettled),
    },
    {
      ...base("fetch_offer_details", details, detailsSettled),
      received: details ? relevant : null,
      kept: toQualify,
      setAside: [],
      progress: going(details, detailsSettled) && toQualify !== null && relevant !== null ? { finished: toQualify, total: relevant } : null,
    },
    {
      ...base("qualify_offer", qualify, qualifySettled),
      received: qualify ? toQualify : null,
      kept: qualify ? (qualify.offers_by_status?.qualified ?? 0) : null,
      setAside: excluded(qualify),
      progress: ofOffers(qualify, toQualify, qualifySettled),
    },
  ];
}

/** The learning step: its state and duration, and once the run ended what it learned. */
export type LearningStep = {
  state: FunnelStep["state"];
  seconds: number | null;
  learning: Schemas["TriageLearning"] | null;
};

/** The learning step of a run that ended, with what it learned. */
export function learningOfSummary(summary: Summary, stages: Stage[] = [], now = Date.now()): LearningStep {
  const stage = stages.find((entry) => entry.node === LEARNING_STEP);
  const seconds = secondsOf(stage, now) ?? summary.step_seconds?.[LEARNING_STEP] ?? null;
  return { state: "done", seconds, learning: summary.triage_learning };
}

/** The learning step of a run going now: what it learned shows once the run's summary exists. */
export function learningOfStages(stages: Stage[], ended = false, now = Date.now()): LearningStep {
  const stage = stages.find((entry) => entry.node === LEARNING_STEP);
  return { state: stateOf(stage, ended), seconds: secondsOf(stage, now), learning: null };
}
