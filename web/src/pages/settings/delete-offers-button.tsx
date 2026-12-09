/**
 * "Delete offers", in the Settings page's last section: a dialog lists the inbox's tabs (each
 * tracking status's current offers, and the archive) with how many offers each holds, every one
 * stored, the lowest score shown hiding none; the user ticks those that go. The API deletes them
 * with what the runs remembered of them, and every site reads back from scratch: the inbox, which
 * opens next, offers to choose how far back the next run reads. The profile, keywords, settings
 * and the history of the runs stay. Refused while a run goes, as the API would refuse it.
 */
import { Trash2, TriangleAlert } from "lucide-react";
import { useState } from "react";
import { useNavigate } from "react-router";

import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { useMessages } from "@/i18n";
import { useDemoUnavailable } from "@/lib/demo-unavailable";
import { errorText } from "@/lib/error-text";
import { useDeleteOffers, useStoredOffers } from "@/lib/queries";
import { INBOX_TABS, type InboxTab } from "@/lib/tracking-status";

export function DeleteOffersButton({ runGoing, runGoingNoteId }: { runGoing: boolean; runGoingNoteId: string }) {
  const messages = useMessages();
  const text = messages.deleteOffers;
  const [open, setOpen] = useState(false);
  const [chosen, setChosen] = useState<ReadonlySet<InboxTab>>(new Set());
  // Counted when the dialog opens, and again at each opening: until then, the counts of an earlier
  // opening show and cannot be ticked.
  const stored = useStoredOffers({ enabled: open });
  const deleteOffers = useDeleteOffers();
  const unavailable = useDemoUnavailable();
  const navigate = useNavigate();
  const tabLabel = (tab: InboxTab) => (tab === "archived" ? messages.offers.archivedTab : messages.trackingStatus[tab]);
  const toggle = (tab: InboxTab, checked: boolean) => {
    const next = new Set(chosen);
    if (checked) next.add(tab);
    else next.delete(tab);
    setChosen(next);
  };

  return (
    <>
      <Button
        variant="outline"
        disabled={runGoing}
        aria-describedby={runGoing ? runGoingNoteId : undefined}
        onClick={() => {
          if (unavailable("deleteOffers")) return;
          deleteOffers.reset(); // an earlier refusal is not this attempt's
          setChosen(new Set());
          setOpen(true);
        }}
      >
        <Trash2 aria-hidden />
        {text.button}
      </Button>
      {/* Kept open while the deletion goes, so its answer is always seen. */}
      <Dialog open={open} onOpenChange={(next) => deleteOffers.isPending || setOpen(next)}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>{text.title}</DialogTitle>
            <DialogDescription>{text.description}</DialogDescription>
          </DialogHeader>
          {!stored.data && stored.isError ? (
            <p className="text-sm text-muted-foreground">{text.loadFailed}</p>
          ) : (
            <fieldset className="flex flex-col gap-1" disabled={!stored.data || stored.isFetching || deleteOffers.isPending}>
              <legend className="sr-only">{text.choose}</legend>
              {INBOX_TABS.map((tab) => (
                <label key={tab} className="flex min-h-11 cursor-pointer items-center gap-3 rounded-xl px-2 hover:bg-accent has-disabled:cursor-default">
                  <input
                    type="checkbox"
                    className="size-5 shrink-0 accent-primary"
                    checked={chosen.has(tab)}
                    onChange={(event) => toggle(tab, event.target.checked)}
                  />
                  <span>{stored.data ? messages.trackingStatusCount(tabLabel(tab), stored.data.counts[tab] ?? 0) : tabLabel(tab)}</span>
                </label>
              ))}
            </fieldset>
          )}
          <p className="flex gap-2 rounded-2xl bg-muted p-4 text-sm">
            <TriangleAlert aria-hidden className="mt-0.5 size-4 shrink-0" />
            <span>{text.warning}</span>
          </p>
          <p className="text-sm text-muted-foreground">{text.next}</p>
          <p className="text-sm font-medium">{text.final}</p>
          {deleteOffers.isError && (
            <p role="alert" className="text-sm text-destructive">
              {errorText(deleteOffers.error, text.failed)}
            </p>
          )}
          <div className="flex flex-wrap justify-end gap-2">
            <Button variant="secondary" disabled={deleteOffers.isPending} onClick={() => setOpen(false)}>
              {text.cancel}
            </Button>
            <Button
              variant="destructive"
              disabled={chosen.size === 0 || !stored.data || stored.isFetching || deleteOffers.isPending}
              onClick={() =>
                deleteOffers.mutate(
                  INBOX_TABS.filter((tab) => chosen.has(tab)),
                  { onSuccess: () => navigate("/offers") },
                )
              }
            >
              <Trash2 aria-hidden />
              {text.confirm}
            </Button>
          </div>
        </DialogContent>
      </Dialog>
    </>
  );
}
