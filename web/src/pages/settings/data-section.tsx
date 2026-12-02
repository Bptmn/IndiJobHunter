/**
 * The Settings page's last section, the user's data: delete offers, to start again from a clean
 * inbox with the profile kept, or start again from zero, everything deleted. Both are refused
 * while a run goes, as the API would refuse them.
 */
import { FormSection } from "@/components/form";
import { useMessages } from "@/i18n";
import { useLastRun } from "@/lib/queries";
import { DeleteOffersButton } from "@/pages/settings/delete-offers-button";
import { StartAgainButton } from "@/pages/settings/start-again-button";

const RUN_GOING_NOTE = "data-run-going";

export function DataSection() {
  const text = useMessages().dataSection;
  const runGoing = useLastRun().data?.state === "running";
  return (
    <FormSection title={text.title} description={text.description}>
      <div className="flex flex-col gap-2">
        <div className="flex flex-wrap gap-2">
          <DeleteOffersButton runGoing={runGoing} runGoingNoteId={RUN_GOING_NOTE} />
          <StartAgainButton runGoing={runGoing} runGoingNoteId={RUN_GOING_NOTE} />
        </div>
        {runGoing && (
          <p id={RUN_GOING_NOTE} className="text-sm text-muted-foreground">
            {text.runGoing}
          </p>
        )}
      </div>
    </FormSection>
  );
}
