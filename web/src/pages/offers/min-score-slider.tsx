/**
 * The lowest score the inbox shows, set from the list it acts on: a button beside the filters,
 * "Lowest score: 60", which opens a slider from 50 to 100 by steps of 5. It is the
 * `min_score_shown` setting itself, saved once released (or moved with the keyboard), not at each
 * step of a drag; the inbox and its counts are then read again. Only offers left to review are
 * hidden under it, so the page shows it on that tab alone; under that tab's empty list, a note says
 * it may be hiding offers.
 */
import { ChevronDown } from "lucide-react";
import { useRef, useState } from "react";

import { Button } from "@/components/ui/button";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { Slider } from "@/components/ui/slider";
import { useMessages } from "@/i18n";
import { useSaveSettings, useSettings } from "@/lib/queries";
import { cn } from "@/lib/utils";

// Offers scored under it are never kept (`MIN_SCORE_KEPT`, src/indijobhunter/domain/output.py).
const MIN_SCORE_KEPT = 50;
const MAX_SCORE = 100;
const SCORE_STEP = 5;

export function MinScoreSlider({ onSaved, className }: { onSaved: () => void; className?: string }) {
  const messages = useMessages();
  const text = messages.offers.minScore;
  const settings = useSettings();
  const save = useSaveSettings();
  // The value while the thumb moves; null once it is the saved one again.
  const [moving, setMoving] = useState<number | null>(null);
  // The last score sent and not answered yet: a move back to the stored score while it travels is
  // a change too.
  const sending = useRef<number | null>(null);
  const saved = settings.data?.min_score_shown;
  if (saved === undefined) return null;
  const value = moving ?? saved;

  const commit = (next: number) => {
    if (next === (sending.current ?? saved)) {
      if (sending.current === null) setMoving(null);
      return;
    }
    sending.current = next;
    save.mutate(
      { min_score_shown: next },
      {
        // Saved, the inbox is read again (useSaveSettings); a later move still waiting keeps its value.
        onSuccess: () => {
          if (sending.current !== next) return;
          sending.current = null;
          setMoving(null);
          onSaved();
        },
        // Refused or lost, the slider goes back to the saved score, and says so.
        onError: () => {
          sending.current = null;
          setMoving(null);
        },
      },
    );
  };

  return (
    <>
      <Popover>
        {/* A filled pill like Filters beside it, its value written, a chevron: the slider opens under it. */}
        <PopoverTrigger
          className={cn(
            "inline-flex h-11 shrink-0 items-center gap-2 rounded-full bg-card px-4 font-semibold whitespace-nowrap transition-colors outline-none hover:bg-accent focus-visible:ring-3 focus-visible:ring-ring/50",
            className,
          )}
        >
          <span>
            {text.short}
            {messages.ui.colon}
            <span className="tabular-nums">{value}</span>
          </span>
          <ChevronDown aria-hidden className="size-4 text-muted-foreground" />
        </PopoverTrigger>
        <PopoverContent
          aria-label={text.label}
          align="start"
          sideOffset={6}
          collisionPadding={16}
          className="w-[min(20rem,calc(100vw-2rem))] gap-3 rounded-2xl p-4"
        >
          <div className="flex items-center justify-between gap-3">
            <span aria-hidden className="font-semibold">
              {text.label}
            </span>
            <span aria-hidden className="font-bold tabular-nums">
              {value}
            </span>
          </div>
          <Slider
            min={MIN_SCORE_KEPT}
            max={MAX_SCORE}
            step={SCORE_STEP}
            value={[value]}
            onValueChange={([next]) => next !== undefined && setMoving(next)}
            onValueCommit={([next]) => next !== undefined && commit(next)}
            thumbProps={{
              "aria-label": text.label,
              "aria-valuetext": messages.score.label(value),
              "aria-describedby": "min-score-hint",
            }}
            className="h-8"
          />
          <p id="min-score-hint" className="text-muted-foreground">
            {text.hint}
          </p>
        </PopoverContent>
      </Popover>
      {/* Outside the popover, which may be closed before the answer comes: a line of its own in the toolbar. */}
      {save.isError && (
        <p role="alert" className="basis-full px-4 text-sm text-destructive">
          {text.saveFailed}
        </p>
      )}
    </>
  );
}

/**
 * Under an empty "To review" list, while the lowest score shown is above 50: the setting stays from
 * one day to the next, so an empty list could read as a run that found nothing. It says the score
 * may be hiding offers (the inbox's counts leave hidden ones out, so it cannot be sure) and offers
 * to lower it to 50 at once, the list then read again. Nothing while the score is 50. Its button goes
 * once the score is saved: `onLowered` puts the focus somewhere that stays.
 */
export function MinScoreEmptyNote({ onLowered }: { onLowered: () => void }) {
  const messages = useMessages();
  const text = messages.offers.minScore;
  const settings = useSettings();
  const save = useSaveSettings();
  const saved = settings.data?.min_score_shown;
  if (saved === undefined || saved <= MIN_SCORE_KEPT) return null;
  return (
    <div className="flex flex-col items-start gap-3 px-3 pb-3">
      <p className="text-muted-foreground">{text.mayHide(saved)}</p>
      <Button variant="outline" disabled={save.isPending} onClick={() => save.mutate({ min_score_shown: MIN_SCORE_KEPT }, { onSuccess: onLowered })}>
        {text.lower}
      </Button>
      {save.isError && (
        <p role="alert" className="text-sm text-destructive">
          {text.saveFailed}
        </p>
      )}
    </div>
  );
}
