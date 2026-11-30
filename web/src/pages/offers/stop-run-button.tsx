/**
 * "Stop the run", for the run going now, with a confirmation: the offers the run already
 * showed stay, the rest of its work is not kept. Once asked, the button says the run is stopping
 * until it ends.
 */
import { Square } from "lucide-react";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { useMessages } from "@/i18n";
import { errorText } from "@/lib/error-text";
import { useStopRun } from "@/lib/queries";

export function StopRunButton({ runId, stopping, size }: { runId: string; stopping: boolean; size?: "lg" }) {
  const text = useMessages().stopRun;
  const stopRun = useStopRun();
  const [confirming, setConfirming] = useState(false);
  const asked = stopping || stopRun.isSuccess;

  return (
    <>
      <Button size={size} variant="destructive" disabled={asked || stopRun.isPending} onClick={() => setConfirming(true)}>
        <Square aria-hidden className="fill-current" />
        {asked ? text.stopping : text.stop}
      </Button>
      <Dialog open={confirming} onOpenChange={setConfirming}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>{text.confirmTitle}</DialogTitle>
            <DialogDescription>{text.confirmExplain}</DialogDescription>
          </DialogHeader>
          {stopRun.isError && (
            <p role="alert" className="text-sm text-destructive">
              {errorText(stopRun.error, text.failed)}
            </p>
          )}
          <div className="flex flex-wrap justify-end gap-2">
            <Button variant="secondary" onClick={() => setConfirming(false)}>
              {text.keepGoing}
            </Button>
            <Button
              variant="destructive"
              disabled={stopRun.isPending}
              onClick={() => stopRun.mutate(runId, { onSuccess: () => setConfirming(false) })}
            >
              <Square aria-hidden className="fill-current" />
              {text.stop}
            </Button>
          </div>
        </DialogContent>
      </Dialog>
    </>
  );
}
