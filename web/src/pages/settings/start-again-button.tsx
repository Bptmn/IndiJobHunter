/**
 * "Start again from zero", in the Settings page's last section: once confirmed, the API deletes
 * everything the app holds about the user (their profile, the settings, the offers and their
 * decisions, the runs), and the onboarding opens as on the first day. The app's password and keys,
 * outside the database, stay. Refused while a run goes, as the API would refuse it.
 */
import { RotateCcw } from "lucide-react";
import { useState } from "react";
import { useNavigate } from "react-router";

import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { useMessages } from "@/i18n";
import { useDemoUnavailable } from "@/lib/demo-unavailable";
import { errorText } from "@/lib/error-text";
import { useStartAgain } from "@/lib/queries";

export function StartAgainButton({ runGoing, runGoingNoteId }: { runGoing: boolean; runGoingNoteId: string }) {
  const text = useMessages().startAgain;
  const startAgain = useStartAgain();
  const unavailable = useDemoUnavailable();
  const navigate = useNavigate();
  const [confirming, setConfirming] = useState(false);

  return (
    <>
      <Button
        variant="destructive"
        disabled={runGoing}
        aria-describedby={runGoing ? runGoingNoteId : undefined}
        onClick={() => {
          if (unavailable("startAgain")) return;
          startAgain.reset(); // an earlier refusal is not this attempt's
          setConfirming(true);
        }}
      >
        <RotateCcw aria-hidden />
        {text.button}
      </Button>
      {/* Kept open while the deletion goes, so its answer is always seen. */}
      <Dialog open={confirming} onOpenChange={(open) => startAgain.isPending || setConfirming(open)}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>{text.confirmTitle}</DialogTitle>
            <DialogDescription>{text.goes}</DialogDescription>
          </DialogHeader>
          <p className="text-sm text-muted-foreground">{text.stays}</p>
          <p className="text-sm font-medium">{text.final}</p>
          {startAgain.isError && (
            <p role="alert" className="text-sm text-destructive">
              {errorText(startAgain.error, text.failed)}
            </p>
          )}
          <div className="flex flex-wrap justify-end gap-2">
            <Button variant="secondary" disabled={startAgain.isPending} onClick={() => setConfirming(false)}>
              {text.cancel}
            </Button>
            <Button
              variant="destructive"
              disabled={startAgain.isPending}
              onClick={() => startAgain.mutate(undefined, { onSuccess: () => navigate("/onboarding", { replace: true }) })}
            >
              <RotateCcw aria-hidden />
              {text.confirm}
            </Button>
          </div>
        </DialogContent>
      </Dialog>
    </>
  );
}
