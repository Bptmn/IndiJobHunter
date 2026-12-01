/**
 * The lowest score the inbox shows, set from the list it acts on: a slider from 50 to 100 by steps
 * of 5, marked at 60 and 80 like the score badges' bands (a ring from 60, a filled disc from 80).
 * It is the `min_score_shown` setting itself, saved once released (or moved with the keyboard), not
 * at each step of a drag; the inbox and its counts are then read again. Only offers left to review
 * are hidden under it, so the page shows it on that tab alone; under that tab's empty list, a note
 * says it may be hiding offers.
 */
import { useRef, useState } from "react";

import { Button } from "@/components/ui/button";
import { Slider } from "@/components/ui/slider";
import { useMessages } from "@/i18n";
import { useSaveSettings, useSettings } from "@/lib/queries";
import { cn } from "@/lib/utils";
import { HIGH_SCORE, MID_SCORE } from "@/pages/offers/score-badge";

// Offers scored under it are never kept (`MIN_SCORE_KEPT`, src/indijobhunter/domain/output.py).
const MIN_SCORE_KEPT = 50;
const MAX_SCORE = 100;
const SCORE_STEP = 5;
// Half the thumb's width (`size-6` in components/ui/slider.tsx): the slider keeps its thumb inside
// the track, so a mark sits where the thumb's centre does, not at the bare percentage.
const THUMB_HALF_WIDTH_PX = 12;

/** Where the thumb's centre stands for `score`, as the slider places it (Radix's in-bounds offset). */
function markPosition(score: number): string {
  const percent = ((score - MIN_SCORE_KEPT) / (MAX_SCORE - MIN_SCORE_KEPT)) * 100;
  return `calc(${percent}% + ${THUMB_HALF_WIDTH_PX * (1 - percent / 50)}px)`;
}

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
    <div className={cn("@container flex flex-col gap-1", className)}>
      {/* One line as tall as the toolbar's controls where it has the room (24rem), else the label and
          the value above a slider as wide as the row: a narrow list column, a phone. */}
      <div className="flex flex-wrap items-center gap-x-3 rounded-3xl bg-card px-4 pt-2 pb-1 @sm:h-11 @sm:flex-nowrap @sm:rounded-full @sm:py-0">
        <span aria-hidden className="flex-1 text-sm font-semibold whitespace-nowrap @sm:flex-none">
          {text.label}
        </span>
        <div className="relative order-last flex min-w-24 basis-full items-center @sm:order-none @sm:basis-auto @sm:flex-1">
          {/* The two bands of the score badges, under the thumb. */}
          <span
            aria-hidden
            className="pointer-events-none absolute top-1/2 z-10 size-2.5 -translate-1/2 rounded-full bg-card ring-2 ring-brand"
            style={{ left: markPosition(MID_SCORE) }}
          />
          <span
            aria-hidden
            className="pointer-events-none absolute top-1/2 z-10 size-2.5 -translate-1/2 rounded-full bg-primary ring-2 ring-card"
            style={{ left: markPosition(HIGH_SCORE) }}
          />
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
              className: "z-20",
            }}
            className="h-8"
          />
        </div>
        <span aria-hidden className="w-7 text-right font-bold tabular-nums @sm:order-last">
          {value}
        </span>
      </div>
      <p id="min-score-hint" className="sr-only">
        {text.hint}
      </p>
      {save.isError && (
        <p role="alert" className="px-4 text-sm text-destructive">
          {text.saveFailed}
        </p>
      )}
    </div>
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
