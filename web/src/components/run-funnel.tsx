/**
 * A run's funnel, step by step: what each step passed on (a green bar, its width out of what the
 * run collected), what it set aside and why, its errors, and how long it took. While a step goes,
 * the part of its bar still waiting pulses and its progress shows ("120 / 450"); the collection's
 * bar fills source by source, each source's offers being known once it ends. Under the
 * collection and the reading of the listings, each source with its logo: its offers or the pages
 * it went through, a spinner while it reads. The "i" after a step's name says what
 * the step does. Before the funnel, when given, the learning step: what the run learned from the
 * offers the user triaged.
 */
import { Check, Info, LoaderCircle, TriangleAlert } from "lucide-react";
import { useState } from "react";

import { SourceLogo } from "@/components/source-logo";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { useMessages } from "@/i18n";
import { formatSeconds, numberFormat } from "@/lib/format";
import { useSourceName, useSources } from "@/lib/queries";
import { LEARNING_STEP, type FunnelStep, type LearningStep, type SourceShare } from "@/lib/run-funnel";
import { cn } from "@/lib/utils";

const count = (n: number) => numberFormat().format(n);
const share = (part: number, whole: number) => (whole > 0 ? `${(100 * part) / whole}%` : "0%");

export function RunFunnel({ steps, learning = null }: { steps: FunnelStep[]; learning?: LearningStep | null }) {
  // Every bar is drawn against what the run collected, so the funnel narrows step after step.
  const scale = Math.max(1, ...steps.map((step) => step.received ?? 0));
  return (
    <ol className="flex flex-col">
      {learning && <LearningRow step={learning} />}
      {steps.map((step, index) => (
        <FunnelRow key={step.node} step={step} scale={scale} last={index === steps.length - 1} />
      ))}
    </ol>
  );
}

function StepIcon({ state }: { state: FunnelStep["state"] }) {
  if (state === "done")
    return (
      <span className="flex size-7 shrink-0 items-center justify-center rounded-full bg-brand text-primary-foreground">
        <Check aria-hidden className="size-4" strokeWidth={3} />
      </span>
    );
  if (state === "running")
    return (
      <span className="flex size-7 shrink-0 items-center justify-center rounded-full bg-brand-soft text-brand">
        <LoaderCircle aria-hidden className="size-4 animate-spin" strokeWidth={3} />
      </span>
    );
  return <span className="size-7 shrink-0 rounded-full border-2 border-dashed border-muted-foreground/40" />;
}

/** What a step does, on hover or focus of its "i", and on a tap on a touch screen. */
function StepInfo({ node }: { node: FunnelStep["node"] | typeof LEARNING_STEP }) {
  const messages = useMessages();
  const [open, setOpen] = useState(false);
  return (
    <Tooltip open={open} onOpenChange={setOpen} delayDuration={100}>
      <TooltipTrigger asChild>
        <button
          type="button"
          aria-label={messages.funnel.about(messages.run.stages[node] ?? node)}
          className="ml-1.5 inline-flex rounded-full align-[-2px] text-muted-foreground hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
          onClick={() => setOpen((shown) => !shown)}
        >
          <Info aria-hidden className="size-4" />
        </button>
      </TooltipTrigger>
      <TooltipContent side="top" sideOffset={4} className="max-w-72 text-sm leading-snug font-normal">
        {messages.funnel.explain[node]}
      </TooltipContent>
    </Tooltip>
  );
}

function FunnelRow({ step, scale, last }: { step: FunnelStep; scale: number; last: boolean }) {
  const messages = useMessages();
  const text = messages.funnel;
  const waiting = step.state === "waiting";
  const received = step.received ?? 0;
  const kept = step.kept ?? 0;
  const setAside = step.setAside.reduce((total, entry) => total + entry.count, 0);
  // What the step has not handled yet, while it goes.
  const pending = Math.max(0, received - kept - setAside - step.errors);

  return (
    // The icons show a step's state to the eye only: screen readers hear the step running from here.
    <li aria-current={step.state === "running" ? "step" : undefined} className="flex gap-4">
      <div className="flex flex-col items-center">
        <StepIcon state={step.state} />
        {!last && <span aria-hidden className={cn("w-0.5 flex-1", step.state === "done" ? "bg-brand" : "bg-border")} />}
      </div>
      <div className={cn("flex min-w-0 flex-1 flex-col gap-2", last ? "pb-1" : "pb-6")}>
        <div className="flex min-h-7 items-baseline justify-between gap-3">
          {/* The "i" follows the name, on its last line when a narrow screen wraps it. */}
          <p className={cn("min-w-0 font-semibold first-letter:uppercase", waiting && "text-muted-foreground")}>
            {messages.run.stages[step.node]}
            <StepInfo node={step.node} />
          </p>
          <span className="shrink-0 text-sm text-muted-foreground tabular-nums">
            {step.progress && <span className="mr-3 font-medium text-foreground">{messages.run.stageProgress(step.progress.finished, step.progress.total)}</span>}
            {step.seconds !== null && formatSeconds(step.seconds)}
          </span>
        </div>
        {!waiting && step.received !== null && (
          <>
            {step.sourcesEnded ? (
              <SourcesBar ended={step.sourcesEnded} />
            ) : (
              <div aria-hidden className="flex h-3 overflow-hidden rounded-full bg-secondary" style={{ width: share(received, scale) }}>
                <span className="h-full bg-brand transition-[width] duration-700" style={{ width: share(kept, received) }} />
                <span className="h-full bg-muted-foreground/35 transition-[width] duration-700" style={{ width: share(setAside, received) }} />
                <span className="h-full bg-warning transition-[width] duration-700" style={{ width: share(step.errors, received) }} />
                {step.state === "running" && <span className="h-full animate-pulse bg-brand/25" style={{ width: share(pending, received) }} />}
              </div>
            )}
            <p className="flex flex-wrap items-baseline gap-x-4 gap-y-1 text-sm">
              {step.kept !== null && (
                <span>
                  <strong className="text-[17px] font-bold text-brand tabular-nums">{count(kept)}</strong> {text.kept(step.node, kept)}
                </span>
              )}
              {step.setAside.map((entry) => (
                <span key={entry.reason} className="text-muted-foreground">
                  <strong className="font-semibold text-foreground tabular-nums">{count(entry.count)}</strong> {text.setAside(entry.reason, entry.count)}
                </span>
              ))}
              {step.errors > 0 && (
                <span className="text-warning">
                  <strong className="font-semibold tabular-nums">{count(step.errors)}</strong> {text.errors}
                </span>
              )}
            </p>
            {step.sources.length > 0 && (
              <ul className="flex flex-wrap items-center gap-x-5 gap-y-2 text-sm">
                {step.sources.map((sourceShare) => (
                  <SourceShareItem key={sourceShare.source} sourceShare={sourceShare} pages={step.node === "fetch_offer_details"} />
                ))}
              </ul>
            )}
          </>
        )}
      </div>
    </li>
  );
}

/** The collection's bar while it goes: a share per source, green once it is done, orange once it
 * failed, pulsing while it reads. */
function SourcesBar({ ended }: { ended: NonNullable<FunnelStep["sourcesEnded"]> }) {
  const reading = Math.max(0, ended.total - ended.done - ended.failed);
  return (
    <div aria-hidden className="flex h-3 w-full overflow-hidden rounded-full bg-secondary">
      <span className="h-full bg-brand transition-[width] duration-700" style={{ width: share(ended.done, ended.total) }} />
      <span className="h-full bg-warning transition-[width] duration-700" style={{ width: share(ended.failed, ended.total) }} />
      <span className="h-full animate-pulse bg-brand/25" style={{ width: share(reading, ended.total) }} />
    </div>
  );
}

/** A source's share of its step: its logo (its name without one), then its offers or the pages it
 * went through, a spinner and its time while a collection reads, or that it failed. Its detail
 * pages show a spinner only while some are left: once it went through all those asked for, it
 * waits for the offers still being rated. A run that stopped keeps the pages a source went through,
 * and says a collection was interrupted. */
function SourceShareItem({ sourceShare, pages }: { sourceShare: SourceShare; pages: boolean }) {
  const messages = useMessages();
  const text = messages.funnel.source;
  const sourceName = useSourceName();
  const hasLogo = !!useSources().data?.find((source) => source.name === sourceShare.source)?.logo;
  const reading = sourceShare.state === "reading";
  const pagesLeft = sourceShare.total === null || sourceShare.count < sourceShare.total;
  const figure = pages ? messages.run.stageProgress(sourceShare.count, sourceShare.total ?? sourceShare.count) : count(sourceShare.count);
  return (
    <li className="flex items-center gap-1.5 tabular-nums">
      {hasLogo ? <SourceLogo source={sourceShare.source} size="sm" /> : <span className="font-medium">{sourceName(sourceShare.source)}</span>}
      {sourceShare.state === "failed" ? (
        <span className="flex items-center gap-1 text-warning">
          <TriangleAlert aria-hidden className="size-4" />
          {text.failed}
        </span>
      ) : sourceShare.state === "stopped" && !pages ? (
        <span className="text-muted-foreground">{text.stopped}</span>
      ) : reading && !pages ? (
        // A collection's offers are known at its end: until then, how long it has been reading.
        <span className="flex items-center gap-1 text-muted-foreground">
          <LoaderCircle aria-hidden className="size-4 animate-spin text-brand" strokeWidth={3} />
          <span className="sr-only">{text.reading}</span>
          {sourceShare.seconds !== null && formatSeconds(sourceShare.seconds)}
        </span>
      ) : (
        <span className="flex items-center gap-1">
          {reading && pagesLeft && <LoaderCircle aria-hidden className="size-4 animate-spin text-brand" strokeWidth={3} />}
          <strong className="font-semibold">{figure}</strong>
          <span className="sr-only">{pages ? text.pages : text.offers(sourceShare.count)}</span>
        </span>
      )}
    </li>
  );
}

/** The learning step's row: like a step of the funnel, with what it learned instead of a bar. */
function LearningRow({ step }: { step: LearningStep }) {
  const messages = useMessages();
  const text = messages.funnel.learning;
  const learning = step.learning;
  const figure = (n: number) => <strong className="text-[17px] font-bold text-brand tabular-nums">{count(n)}</strong>;
  return (
    <li aria-current={step.state === "running" ? "step" : undefined} className="flex gap-4">
      <div className="flex flex-col items-center">
        <StepIcon state={step.state} />
        <span aria-hidden className={cn("w-0.5 flex-1", step.state === "done" ? "bg-brand" : "bg-border")} />
      </div>
      <div className="flex min-w-0 flex-1 flex-col gap-2 pb-6">
        <div className="flex min-h-7 items-baseline justify-between gap-3">
          <p className={cn("min-w-0 font-semibold first-letter:uppercase", step.state === "waiting" && "text-muted-foreground")}>
            {messages.run.stages[LEARNING_STEP]}
            <StepInfo node={LEARNING_STEP} />
          </p>
          {step.seconds !== null && <span className="shrink-0 text-sm text-muted-foreground tabular-nums">{formatSeconds(step.seconds)}</span>}
        </div>
        {learning?.outcome === "learned" && (
          <p className="flex flex-wrap items-baseline gap-x-4 gap-y-1 text-sm">
            <span>
              {figure(learning.decisions)} {text.decisions(learning.decisions)}
            </span>
            <span>
              {figure(learning.patterns)} {text.patterns(learning.patterns)}
            </span>
          </p>
        )}
        {learning?.outcome === "reused" && <p className="text-sm text-muted-foreground">{text.reused(learning.patterns)}</p>}
        {learning?.outcome === "too_few" && <p className="text-sm text-muted-foreground">{text.tooFew}</p>}
        {learning?.outcome === "failed" && <p className="text-sm text-warning">{text.failed}</p>}
      </div>
    </li>
  );
}
