/**
 * When the inbox's offers move to its archive: how many days after a run found it, 15 at most. The
 * slider saves once released (or moved with the keyboard), not at each step of a drag. The lowest
 * score the inbox shows is set in the inbox itself, beside the order of its offers.
 */
import { FormSection, LabelledSlider, type SliderField } from "@/components/form";
import { useMessages } from "@/i18n";

// An offer moves to the archive this many days after a run found it at the latest
// (`MAX_ARCHIVE_AFTER_DAYS`, src/indijobhunter/config/settings.py).
const MAX_ARCHIVE_AFTER_DAYS = 15;

export function ArchiveSection({
  archiveAfter,
}: {
  /** The days after a run found it that an offer moves to the archive. */
  archiveAfter: SliderField;
}) {
  const messages = useMessages();
  const text = messages.archive;
  return (
    <FormSection title={text.title}>
      <LabelledSlider
        id="archive-after"
        label={text.archiveAfter}
        hint={text.archiveAfterHint}
        min={1}
        max={MAX_ARCHIVE_AFTER_DAYS}
        slider={archiveAfter}
        valueText={messages.form.days}
      />
    </FormSection>
  );
}
