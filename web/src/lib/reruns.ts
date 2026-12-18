/**
 * A run's failed sources read again (`RunSummary.reruns`): how each ended, in the words the banner
 * and the history show under the run they completed.
 */
import type { Schemas } from "@/api/client";
import { formatTime } from "@/lib/format";
import { messages } from "@/messages";

/** How a run of a run's failed sources again ended, in a line under the run. */
export function describeRerun(rerun: Schemas["SourceRerun"], names: (sources: string[]) => string): string {
  const ended = messages.run.rerunEnded;
  const time = formatTime(rerun.finished_at);
  if (rerun.outcome === "stopped") return ended.stopped(names(rerun.sources), time);
  if (rerun.outcome === "failed") return ended.failed(names(rerun.sources), time);
  const read = rerun.sources.filter((source) => !(rerun.failed_sources ?? []).includes(source));
  if (read.length === 0) return ended.failedAgain(names(rerun.sources), time);
  return ended.completed(names(read), time, rerun.new_offers ?? 0, rerun.qualified ?? 0);
}
