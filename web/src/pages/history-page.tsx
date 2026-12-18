/**
 * The history of the runs, newest first: what the last runs brought in all, then one row per run
 * with its main figures (new offers, qualified offers, duration, cost). "Details" unfolds the rest:
 * how it started and ended, its average score, what failed, its funnel step by step (what each step
 * passed on and set aside, and why), and its counts per source and per keyword. The latest run that
 * ran, once completed, offers to run its failed sources again, which completes its row.
 */
import { ChevronDown, RotateCcw } from "lucide-react";
import { useEffect, useRef, useState, type ReactNode } from "react";

import type { Schemas } from "@/api/client";
import { Page } from "@/components/page";
import { StartRunError } from "@/components/start-run-error";
import { RunFunnel } from "@/components/run-funnel";
import { Button } from "@/components/ui/button";
import { ProfileGate } from "@/components/profile-gate";
import { messages } from "@/messages";
import { useExplainIfDemo } from "@/lib/demo-unavailable";
import { dateFormat, formatSeconds, formatUsd, numberFormat } from "@/lib/format";
import { useLastRun, useRefreshRunHistory, useRerunFailedSources, useRunHistory, useSourceName } from "@/lib/queries";
import { describeRerun } from "@/lib/reruns";
import { funnelOfSummary, learningOfSummary } from "@/lib/run-funnel";
import { cn } from "@/lib/utils";

type Run = Schemas["RunHistoryEntry"];

// The interface's number formats.
const count = { format: (n: number) => numberFormat().format(n) };
const decimal = { format: (n: number) => numberFormat({ maximumFractionDigits: 1 }).format(n) };
const when = {
  format: (date: Date) => dateFormat({ weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }).format(date),
};

// The row's columns on a wide screen, shared by the header and every row: the run, four figures,
// the button. Narrower (a phone, a tablet beside the menu), the run and the button share a line and
// the figures go below.
const rowColumns = "lg:grid lg:grid-cols-[minmax(9rem,1fr)_repeat(4,minmax(5.5rem,7.5rem))_7rem] lg:items-center lg:gap-x-4";

const sum = (values: Record<string, number>) => Object.values(values).reduce((total, value) => total + value, 0);

/** What a run cost: a completed run's summary says it, a stopped run keeps what it spent. */
const costOf = (run: Run): number | null => run.summary?.total_cost_usd ?? run.cost_usd ?? null;

function runDuration(run: Run): string | null {
  if (!run.finished_at) return null;
  return formatSeconds(Math.round((new Date(run.finished_at).getTime() - new Date(run.started_at).getTime()) / 1000));
}

/** Why a run did not complete, in the interface's words when the reason is a known one. */
function describeError(run: Run): string {
  const text = messages.history;
  if (run.state === "skipped" && run.error?.includes("already in progress")) return text.skippedBusy;
  return run.state === "failed" ? text.failedBecause(run.error ?? "") : (run.error ?? "");
}

export function HistoryPage() {
  return <ProfileGate title={messages.pages.history}><History /></ProfileGate>;
}

function History() {
  const text = messages.history;
  const history = useRunHistory();
  const runs = history.data ?? [];
  const done = runs.filter((run) => run.summary);
  // The run going, followed as the banner follows it: once it ends, the history is read again.
  const lastRun = useLastRun();
  const going = lastRun.data?.state === "running" ? lastRun.data : null;
  const refreshHistory = useRefreshRunHistory();
  const wasGoing = useRef(!!going);
  useEffect(() => {
    if (wasGoing.current && !going) void refreshHistory();
    wasGoing.current = !!going;
  }, [going, refreshHistory]);

  return (
    <Page title={messages.pages.history}>
      {/* A failed refresh keeps the runs on screen, or the word that there is none. */}
      {!history.data && history.isError && <p className="text-muted-foreground">{text.loadFailed}</p>}
      {history.data && runs.length === 0 && <p className="text-muted-foreground">{text.empty}</p>}
      {done.length > 0 && (
        <section aria-label={text.period(runs.length)} className="flex flex-col gap-4 rounded-4xl bg-brand-soft p-5 md:p-7">
          <h2 className="font-semibold">{text.period(runs.length)}</h2>
          <dl className="grid grid-cols-2 gap-x-6 gap-y-4 md:grid-cols-3">
            <Figure label={text.completed}>{count.format(done.length)}</Figure>
            <Figure label={text.qualified}>{count.format(done.reduce((total, run) => total + (run.summary?.offers_by_status.qualified ?? 0), 0))}</Figure>
            <Figure label={text.cost}>{formatUsd(runs.reduce((total, run) => total + (costOf(run) ?? 0), 0))}</Figure>
          </dl>
        </section>
      )}
      {runs.length > 0 && (
        <div className="flex flex-col gap-2">
          <div aria-hidden className={cn("hidden px-5 text-sm text-muted-foreground", rowColumns)}>
            <span>{text.run}</span>
            <span>{text.newOffers}</span>
            <span>{text.qualified}</span>
            <span>{text.duration}</span>
            <span>{text.cost}</span>
          </div>
          <ol className="flex flex-col gap-2">
            {runs.map((run) => (
              <li key={run.run_id}>
                <RunRow run={run} rerunning={going?.run_id === run.run_id ? (going.rerun_sources ?? []) : []} />
              </li>
            ))}
          </ol>
        </div>
      )}
    </Page>
  );
}

function Figure({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex flex-col gap-0.5">
      <dt className="text-sm text-muted-foreground">{label}</dt>
      <dd className="text-[22px] leading-tight font-bold tabular-nums">{children}</dd>
    </div>
  );
}

/** A figure of a run's row: its label shows on a narrow screen, the header names it on a wide one. */
function RowFigure({ label, tone, children }: { label: string; tone?: string; children: ReactNode }) {
  return (
    <div className="flex flex-col">
      <dt className="text-xs text-muted-foreground lg:sr-only">{label}</dt>
      <dd className={cn("text-[17px] font-bold tabular-nums", tone)}>{children}</dd>
    </div>
  );
}

/** A run's row; `rerunning`, the failed sources of it being read again now. */
function RunRow({ run, rerunning }: { run: Run; rerunning: string[] }) {
  const text = messages.history;
  const [open, setOpen] = useState(false);
  const summary = run.summary;
  const cost = costOf(run);
  const stateTone =
    run.state === "failed" || run.state === "interrupted" ? "text-warning" : run.state === "completed" ? "text-brand" : "text-muted-foreground";
  const detailsId = `run-details-${run.run_id}`;

  return (
    <article className="rounded-3xl bg-card px-4 py-3 md:px-5">
      <div className={cn("flex flex-wrap items-center gap-x-3 gap-y-2", rowColumns)}>
        <h2 className="flex min-w-0 flex-1 items-center gap-2.5 font-semibold">
          <span
            title={text.state[run.state]}
            className={cn("size-2 shrink-0 rounded-full bg-current", stateTone)}
          />
          <span className="sr-only">{text.state[run.state]}, </span>
          <span className="truncate first-letter:uppercase">{when.format(new Date(run.started_at))}</span>
        </h2>
        <dl className="order-last grid w-full grid-cols-4 items-end gap-2 lg:contents">
          <RowFigure label={text.newOffers}>{summary ? count.format(sum(summary.offers_by_status)) : "–"}</RowFigure>
          <RowFigure label={text.qualified} tone="text-brand">
            {summary ? count.format(summary.offers_by_status.qualified ?? 0) : "–"}
          </RowFigure>
          <RowFigure label={text.duration}>{runDuration(run) ?? "–"}</RowFigure>
          <RowFigure label={text.cost}>{cost !== null ? formatUsd(cost) : "–"}</RowFigure>
        </dl>
        <Button type="button" variant="secondary" className="lg:justify-self-end" aria-expanded={open} aria-controls={detailsId} onClick={() => setOpen((shown) => !shown)}>
          {text.details}
          <ChevronDown aria-hidden className={cn("transition-transform", open && "rotate-180")} />
        </Button>
      </div>
      <RunAgain run={run} rerunning={rerunning} />
      {open && (
        <div id={detailsId} className="mt-3 border-t pt-4">
          <RunDetails run={run} />
        </div>
      )}
    </article>
  );
}

/**
 * Everything the row leaves out: how the run started and ended, what failed, what became of what it
 * read step by step, and its counts per source and per keyword.
 */
function RunDetails({ run }: { run: Run }) {
  const text = messages.history;
  const sourceName = useSourceName();
  const summary = run.summary;
  const bySource = Object.entries(summary?.items_by_source ?? {}).sort(([, a], [, b]) => b - a);

  return (
    <div className="flex flex-col gap-5">
      <dl className="grid grid-cols-2 gap-x-6 gap-y-4 md:grid-cols-4">
        <Detail label={text.triggerLabel}>
          {text.trigger[run.trigger]}
        </Detail>
        <Detail label={text.stateLabel}>{text.state[run.state]}</Detail>
        {summary && <Detail label={text.averageScore}>{summary.average_score != null ? decimal.format(summary.average_score) : "–"}</Detail>}
      </dl>

      {summary && summary.failed_sources.length > 0 && (
        <p className="text-sm font-medium text-warning">{messages.run.failedSources(summary.failed_sources.map(sourceName).join(", "))}</p>
      )}
      {run.error && <p className="text-sm text-muted-foreground">{describeError(run)}</p>}
      {run.state === "stopped" && <p className="text-sm text-muted-foreground">{text.stoppedNote}</p>}
      {run.state === "interrupted" && <p className="text-sm text-muted-foreground">{text.interruptedNote}</p>}
      {summary?.reruns && summary.reruns.length > 0 && <Reruns reruns={summary.reruns} />}

      {summary && (
        <section className="flex flex-col gap-3">
          <h3 className="text-sm font-semibold text-muted-foreground">{messages.funnel.stepByStep}</h3>
          <RunFunnel steps={funnelOfSummary(summary)} learning={learningOfSummary(summary)} />
        </section>
      )}

      {summary && bySource.length > 0 && (
        <SourceYields rows={bySource.map(([source, found]) => [sourceName(source), summary.qualified_by_source[source] ?? 0, found])} />
      )}
      {summary && <KeywordYields summary={summary} />}
    </div>
  );
}

/** Under the latest run that ran, its failed sources and the button that runs them again, or which
 * of them run again now. */
function RunAgain({ run, rerunning }: { run: Run; rerunning: string[] }) {
  const sourceName = useSourceName();
  const rerun = useRerunFailedSources();
  const explainIfDemo = useExplainIfDemo();
  const toRunAgain = run.sources_to_run_again ?? [];
  const names = (sources: string[]) => sources.map(sourceName).join(", ");
  if (rerunning.length > 0) return <p className="mt-2 text-sm text-muted-foreground">{messages.run.rerunning(names(rerunning))}</p>;
  if (toRunAgain.length === 0) return null;
  return (
    <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-2">
      <p className="text-sm font-medium text-warning">{messages.run.failedSources(names(run.summary?.failed_sources ?? toRunAgain))}</p>
      <Button type="button" variant="outline" disabled={rerun.isPending} onClick={() => explainIfDemo("run") || rerun.mutate(run.run_id)}>
        <RotateCcw aria-hidden />
        {messages.run.rerun(names(toRunAgain))}
      </Button>
      {rerun.isError && <StartRunError error={rerun.error} className="basis-full" />}
    </div>
  );
}

/** The runs of a run's failed sources again, oldest first: when, how each ended, how long, its cost. */
function Reruns({ reruns }: { reruns: Schemas["SourceRerun"][] }) {
  const text = messages.history;
  const sourceName = useSourceName();
  const names = (sources: string[]) => sources.map(sourceName).join(", ");
  return (
    <section className="flex flex-col gap-2">
      <h3 className="text-sm font-semibold text-muted-foreground">{text.reruns}</h3>
      <p className="text-sm text-muted-foreground">{text.rerunsHint}</p>
      <ul className="flex flex-col">
        {reruns.map((rerun) => (
          <li key={rerun.started_at} className="flex justify-between gap-4 py-1 text-[15px]">
            <span className="min-w-0 break-words first-letter:uppercase">{describeRerun(rerun, names)}</span>
            <span className="tabular-nums whitespace-nowrap text-muted-foreground">
              {formatSeconds(Math.round((new Date(rerun.finished_at).getTime() - new Date(rerun.started_at).getTime()) / 1000))}
              {rerun.cost_usd != null && <> · {formatUsd(rerun.cost_usd)}</>}
            </span>
          </li>
        ))}
      </ul>
    </section>
  );
}

function Detail({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex flex-col gap-0.5">
      <dt className="text-sm text-muted-foreground">{label}</dt>
      <dd className="text-[17px] font-semibold tabular-nums">{children}</dd>
    </div>
  );
}

/** What each keyword qualified and found on each site that searched with it, keywords in the order searched. */
function KeywordYields({ summary }: { summary: Schemas["RunSummary"] }) {
  const text = messages.history;
  const sourceName = useSourceName();
  const sources = Object.keys(summary.keywords_by_source);
  if (sources.length === 0 || summary.search_keywords.length === 0) return null;
  return (
    <section className="flex flex-col gap-2">
      <h3 className="text-sm font-semibold text-muted-foreground">{text.byKeyword}</h3>
      <p className="text-sm text-muted-foreground">{text.keywordYieldHint}</p>
      {/* Only the table scrolls sideways on a phone, never the page. */}
      <div className="overflow-x-auto">
        <table className="w-full text-[15px]">
          <thead>
            <tr className="text-left text-sm text-muted-foreground">
              <th scope="col" className="py-1 pr-4 font-medium">{text.keyword}</th>
              {sources.map((source) => (
                <th key={source} scope="col" className="px-2 py-1 text-right font-medium whitespace-nowrap">
                  {sourceName(source)}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {summary.search_keywords.map((keyword) => (
              <tr key={keyword}>
                <th scope="row" className="py-1 pr-4 text-left font-normal break-words">{keyword}</th>
                {sources.map((source) => {
                  const counts = summary.keywords_by_source[source]?.[keyword];
                  return (
                    <td key={source} className="px-2 py-1 text-right tabular-nums whitespace-nowrap">
                      {counts ? (
                        <>
                          <span className={cn(counts.qualified > 0 && "font-semibold text-brand")}>{count.format(counts.qualified)}</span>
                          <span className="text-muted-foreground"> / {count.format(counts.found)}</span>
                        </>
                      ) : (
                        "–"
                      )}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

/** What each source qualified out of what it found, as the keywords' table shows it. */
function SourceYields({ rows }: { rows: [string, number, number][] }) {
  const text = messages.history;
  return (
    <div className="flex flex-col gap-2">
      <h3 className="text-sm font-semibold text-muted-foreground">{text.bySource}</h3>
      <p className="text-sm text-muted-foreground">{text.sourceYieldHint}</p>
      <ul className="flex flex-col">
        {rows.map(([name, qualified, found]) => (
          <li key={name} className="flex justify-between gap-4 py-1 text-[15px]">
            <span className="min-w-0 break-words">{name}</span>
            <span className="tabular-nums whitespace-nowrap">
              <span className={cn(qualified > 0 && "font-semibold text-brand")}>{count.format(qualified)}</span>
              <span className="text-muted-foreground"> / {count.format(found)}</span>
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}
