/**
 * A fresh start, under the run banner while no source holds a cursor: before the first run (left
 * for later at the onboarding's end) and after offers were deleted on the Settings page, which
 * makes every site read back from scratch. As at the onboarding's end, the user chooses how far
 * back the next run reads and whether one takes place every day, then starts it.
 */
import { Play } from "lucide-react";
import { useId, useState } from "react";

import { FirstRunDailyRun, FirstRunWindow } from "@/components/first-run-fields";
import { StartRunError } from "@/components/start-run-error";
import { Button } from "@/components/ui/button";
import { useMessages } from "@/i18n";
import { DEFAULT_LOOKBACK_DAYS } from "@/lib/caps";
import { useDemoUnavailable } from "@/lib/demo-unavailable";
import { useStartRun } from "@/lib/queries";

export function FreshStartPanel() {
  const text = useMessages().freshStart;
  const headingId = useId();
  const startRun = useStartRun();
  const unavailable = useDemoUnavailable();
  // The last day, as every run reads a site with nothing read yet, unless the user chooses more.
  const [days, setDays] = useState(DEFAULT_LOOKBACK_DAYS);
  return (
    <section aria-labelledby={headingId} className="flex flex-col gap-5 rounded-4xl bg-brand-soft p-5 md:p-7">
      <div className="flex flex-col gap-1">
        <h2 id={headingId} className="text-lg font-bold tracking-[-0.01em]">
          {text.title}
        </h2>
        <p className="text-sm text-muted-foreground">{text.intro}</p>
      </div>
      <FirstRunWindow days={days} onChange={setDays} />
      <FirstRunDailyRun />
      {startRun.isError && <StartRunError error={startRun.error} />}
      <Button size="lg" className="self-start" disabled={startRun.isPending} onClick={() => unavailable("run") || startRun.mutate({ lookback_days: days })}>
        <Play aria-hidden />
        {text.start}
      </Button>
    </section>
  );
}
