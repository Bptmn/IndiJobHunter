/**
 * Which offers the inbox shows: those scored at least the user's minimum, never under 50 (an offer
 * scored under 50 is not kept at all). The others stay stored, and one the user decided on shows
 * whatever its score. Every offer is scored on the same criteria, which the section names so the
 * score means something. Then how many days after a run found it an offer moves to the archive, 15
 * at most. Each slider saves once released (or moved with the keyboard), not at each step of a drag.
 */
import { FormSection, LabelledSlider, type SliderField } from "@/components/form";
import { useMessages } from "@/i18n";

// Offers scored under it are never kept (`MIN_SCORE_KEPT`, src/indijobhunter/domain/output.py).
const MIN_SCORE_KEPT = 50;
// An offer moves to the archive this many days after a run found it at the latest
// (`MAX_ARCHIVE_AFTER_DAYS`, src/indijobhunter/config/settings.py).
const MAX_ARCHIVE_AFTER_DAYS = 15;

export function ShownOffersSection({
  minScore,
  archiveAfter,
}: {
  /** The lowest score the inbox shows. */
  minScore: SliderField;
  /** The days after a run found it that an offer moves to the archive. */
  archiveAfter: SliderField;
}) {
  const messages = useMessages();
  const text = messages.shownOffers;
  return (
    <FormSection title={text.title} description={text.description}>
      <LabelledSlider
        id="min-score"
        label={text.minScore}
        hint={text.minScoreHint}
        min={MIN_SCORE_KEPT}
        max={100}
        step={5}
        slider={minScore}
        valueText={String}
        suffix=" / 100"
      />
      <LabelledSlider
        id="archive-after"
        label={text.archiveAfter}
        hint={text.archiveAfterHint}
        min={1}
        max={MAX_ARCHIVE_AFTER_DAYS}
        slider={archiveAfter}
        valueText={text.days}
      />
    </FormSection>
  );
}
