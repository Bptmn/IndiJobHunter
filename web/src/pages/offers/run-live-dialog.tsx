/**
 * The run going now, followed live in a large window: its funnel fills in as the steps go (the
 * banner polls the run every two seconds), then shows what each step set aside and why once the
 * run ends.
 */
import type { Schemas } from "@/api/client";
import { RunFunnel } from "@/components/run-funnel";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { useNow } from "@/hooks/use-now";
import { messages } from "@/messages";
import { formatSeconds, formatTime } from "@/lib/format";
import { useSourceName } from "@/lib/queries";
import { FUNNEL_STEPS, LEARNING_STEP, funnelOfStages, funnelOfSummary, learningOfStages, learningOfSummary, type FunnelNode } from "@/lib/run-funnel";
import { StopRunButton } from "@/pages/offers/stop-run-button";

type Run = Schemas["LastRun"];

export function RunLiveDialog({ run, open, onOpenChange }: { run: Run | null | undefined; open: boolean; onOpenChange: (open: boolean) => void }) {
  const text = messages.funnel;
  const ended = !!run && run.state !== "running";
  // The durations tick every second while the window shows a run going.
  const now = useNow(1000, open && !ended);
  const sourceName = useSourceName();
  if (!run) return null;
  // Its failed sources read again: their own steps while they go, then the run they completed,
  // whose summary alone tells the whole of it (the steps followed are the rerun's only).
  const rerunning = !ended && (run.rerun_sources?.length ?? 0) > 0;
  const stages = ended && (run.summary?.reruns?.length ?? 0) > 0 ? [] : run.stages;
  const steps = run.summary && !rerunning ? funnelOfSummary(run.summary, stages, now) : funnelOfStages(stages, ended, now);
  const learning = run.summary && !rerunning ? learningOfSummary(run.summary, stages, now) : learningOfStages(stages, ended, now);
  const start = rerunning ? (run.stages?.find((stage) => stage.started_at)?.started_at ?? run.started_at) : run.started_at;
  const end = run.finished_at ? new Date(run.finished_at).getTime() : now;
  const elapsed = formatSeconds(Math.max(0, Math.round((end - new Date(start).getTime()) / 1000)));
  const title = rerunning ? messages.run.rerunning((run.rerun_sources ?? []).map(sourceName).join(", ")) : (text.title[run.state] ?? text.title.running);
  // Getting ready and saving are not in the funnel: the header names them while they go.
  const between = !ended && run.stage && run.stage !== LEARNING_STEP && !FUNNEL_STEPS.includes(run.stage as FunnelNode) ? run.stage : null;

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent
        className="max-w-2xl"
        // The window itself takes the focus, not the first step's "i", whose explanation would open.
        onOpenAutoFocus={(event) => {
          event.preventDefault();
          (event.currentTarget as HTMLElement).focus();
        }}
      >
        <DialogHeader>
          <DialogTitle>{title}</DialogTitle>
          <DialogDescription>
            {text.started(formatTime(start), elapsed)}
            {between && <> · {text.now(messages.run.stages[between] ?? between)}</>}
          </DialogDescription>
        </DialogHeader>
        <RunFunnel steps={steps} learning={learning} />
        {run.state === "running" && (
          <div className="flex justify-end">
            <StopRunButton runId={run.run_id} stopping={!!run.stop_requested} />
          </div>
        )}
      </DialogContent>
    </Dialog>
  );
}
