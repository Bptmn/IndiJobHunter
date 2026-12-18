/**
 * The latest run (when, how it ended, failed sources) and "run now", with its current step while it
 * goes. While a run goes, "See live details" opens its funnel in a large window. A completed run
 * whose sources failed offers to run them again, which completes that run (docs/interface.md).
 */
import { Activity, Play, RotateCcw } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import type { Schemas } from "@/api/client";
import { StartRunError } from "@/components/start-run-error";
import { Button } from "@/components/ui/button";
import { messages } from "@/messages";
import { useExplainIfDemo } from "@/lib/demo-unavailable";
import { formatDay, formatTime } from "@/lib/format";
import { useLastRun, useRefreshAfterRun, useRerunFailedSources, useSourceName, useStartRun } from "@/lib/queries";
import { describeRerun } from "@/lib/reruns";
import { RunLiveDialog } from "@/pages/offers/run-live-dialog";
import { StopRunButton } from "@/pages/offers/stop-run-button";

/** `canStart` false leaves "Start a run" to the fresh start's panel, which gives the run its days. */
export function RunBanner({ canStart = true }: { canStart?: boolean }) {
  const text = messages.run;
  const lastRun = useLastRun(); // polled while a run goes
  const startRun = useStartRun();
  const rerun = useRerunFailedSources();
  const explainIfDemo = useExplainIfDemo();
  const refreshAfterRun = useRefreshAfterRun();
  const run = lastRun.data;
  const running = run?.state === "running";
  // Stays open once the run ends, to show how it ended.
  const [liveOpen, setLiveOpen] = useState(false);

  // While a run goes, each offer it qualifies appears in the inbox at once: counted once its way
  // ended, when the run has handed it to the database.
  const qualified = running ? (run.stages?.find((step) => step.node === "analyse_offer")?.offers_by_status?.qualified ?? 0) : 0;
  const previousQualified = useRef(qualified);
  useEffect(() => {
    if (qualified > previousQualified.current) void refreshAfterRun();
    previousQualified.current = qualified;
  }, [qualified, refreshAfterRun]);

  // When a run ends, its offers and summary appear, and a start it refused (a run already going)
  // says so no more: "Start a run" can be clicked again.
  const previousState = useRef(run?.state);
  const forgetRefusedStart = startRun.reset;
  const forgetRefusedRerun = rerun.reset;
  useEffect(() => {
    if (previousState.current === "running" && !running) {
      void refreshAfterRun();
      forgetRefusedStart();
      forgetRefusedRerun();
    }
    previousState.current = run?.state;
  }, [run?.state, running, refreshAfterRun, forgetRefusedStart, forgetRefusedRerun]);

  const sourceName = useSourceName();
  const failedSources = run?.summary?.failed_sources ?? [];
  const toRunAgain = running ? [] : (run?.sources_to_run_again ?? []);
  const names = (sources: string[]) => sources.map(sourceName).join(", ");
  // A title that says where the run stands, and under it what helps to read it: while it goes,
  // its step and progress; once it ends, how it went.
  let title: string = text.never;
  let titleTone = "";
  let progress: string | null = null;
  const details: { text: string; tone?: string }[] = [];
  if (running) {
    // The step running now, and for a fan-out (one branch per source or per offer) how far it is.
    const stage = run.stage;
    const current = run.stages?.find((step) => step.node === stage);
    const rerunning = run.rerun_sources ?? [];
    title = run.stop_requested ? text.stopping : rerunning.length > 0 ? text.rerunning(names(rerunning)) : text.running;
    const parts = stage ? [text.stages[stage] ?? stage] : [];
    if (current && current.started > 1) parts.push(text.stageProgress(current.finished, current.started));
    if (parts.length > 0) progress = parts.join(" · ");
    if (run.resumed) details.push({ text: text.resumed });
  } else if (run) {
    const when = text.lastAt(formatDay(run.started_at), formatTime(run.started_at));
    const endings: Partial<Record<Schemas["LastRun"]["state"], string>> = {
      failed: text.failed,
      skipped: text.skipped,
      stopped: text.stopped,
      interrupted: text.interrupted,
    };
    const ended = endings[run.state];
    title = ended ?? when;
    if (ended) details.push({ text: when });
    if (run.state === "failed" || run.state === "interrupted") titleTone = "text-warning";
    if (run.state === "interrupted") details.push({ text: text.interruptedNote });
    if (failedSources.length > 0) details.push({ text: text.failedSources(names(failedSources)), tone: "text-warning" });
    const lastRerun = run.summary?.reruns?.at(-1);
    if (lastRerun) details.push({ text: describeRerun(lastRerun, names) });
  }

  return (
    <section aria-label={messages.run.banner} className="flex flex-col gap-4 rounded-4xl bg-brand-soft p-5 sm:flex-row sm:flex-wrap sm:items-center sm:justify-between">
      <div className="flex min-w-0 items-start gap-3">
        <span
          aria-hidden
          className={`mt-2 size-2.5 shrink-0 rounded-full ${running ? "animate-pulse bg-brand" : titleTone ? "bg-warning" : "bg-brand"}`}
        />
        <div className="flex min-w-0 flex-col gap-0.5">
          {/* Where the run stands and how it ended are announced; its progress, which changes at
              every poll, is not. */}
          <div role="status" className="flex flex-col gap-0.5">
            <p className={`font-semibold ${titleTone}`}>{title}</p>
            {details.map((detail) => (
              <p key={detail.text} className={`text-sm first-letter:uppercase ${detail.tone ?? "text-muted-foreground"}`}>
                {detail.text}
              </p>
            ))}
          </div>
          {progress && <p className="text-sm text-muted-foreground first-letter:uppercase">{progress}</p>}
        </div>
      </div>
      <div className="flex flex-wrap gap-2 sm:justify-end">
        {running && (
          <Button size="lg" variant="outline" onClick={() => setLiveOpen(true)}>
            <Activity aria-hidden />
            {messages.funnel.liveDetails}
          </Button>
        )}
        {running && <StopRunButton runId={run.run_id} stopping={!!run.stop_requested} size="lg" />}
        {run && toRunAgain.length > 0 && (
          <Button size="lg" variant="outline" disabled={rerun.isPending} onClick={() => explainIfDemo("run") || rerun.mutate(run.run_id)}>
            <RotateCcw aria-hidden />
            {text.rerun(names(toRunAgain))}
          </Button>
        )}
        {!running && canStart && (
          <Button size="lg" disabled={startRun.isPending} onClick={() => explainIfDemo("run") || startRun.mutate()}>
            <Play aria-hidden />
            {text.start}
          </Button>
        )}
      </div>
      <RunLiveDialog run={run} open={liveOpen} onOpenChange={setLiveOpen} />
      {startRun.isError && <StartRunError error={startRun.error} className="basis-full" />}
      {rerun.isError && <StartRunError error={rerun.error} className="basis-full" />}
    </section>
  );
}
