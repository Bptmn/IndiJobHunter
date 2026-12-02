/**
 * What a first run is given: how far back it reads, with the note on its cost, and the daily run,
 * offered with it. The onboarding's last step shows them, and so does the inbox while no site has
 * been read yet (after offers were deleted, or a first run left for later).
 */
import type { Schemas } from "@/api/client";
import { CostNote } from "@/components/cost-note";
import { DailyRunSection } from "@/components/daily-run-section";
import { FormSection, LabelledSlider } from "@/components/form";
import { useAutoSave } from "@/hooks/use-auto-save";
import { useMessages } from "@/i18n";
import { MAX_LOOKBACK_DAYS } from "@/lib/caps";
import { useSaveSettings, useSettings } from "@/lib/queries";

/** How many days back the first run reads, a week at most: that run's own, never a setting. */
export function FirstRunWindow({ days, onChange }: { days: number; onChange: (days: number) => void }) {
  const messages = useMessages();
  const text = messages.onboarding;
  return (
    <FormSection title={text.firstRunWindow}>
      <LabelledSlider
        id="first-run-days"
        label={text.firstRunDays}
        hint={text.firstRunDaysHint}
        min={1}
        max={MAX_LOOKBACK_DAYS}
        slider={{ value: days, onChange, onCommit: onChange, field: { errors: [] } }}
        valueText={messages.form.days}
      />
      <CostNote text={messages.costNote.firstRun} />
    </FormSection>
  );
}

/** The daily run, offered with the first run: a setting, saved at once as on the Settings page. */
export function FirstRunDailyRun() {
  const saved = useSettings();
  // Without the settings, the first run goes on without it: the Settings page offers it too.
  if (!saved.data) return null;
  // Once more when the browser's time zone is saved, as the form keeps the settings it started from.
  return <FirstRunDailyRunForm key={saved.data.time_zone ? "time zone saved" : "no time zone"} saved={saved.data} />;
}

function FirstRunDailyRunForm({ saved }: { saved: Schemas["Settings"] }) {
  const save = useSaveSettings();
  const form = useAutoSave({ saved, save: (_settings, changes) => save.mutateAsync(changes) });
  return <DailyRunSection form={form} note={useMessages().onboarding.dailyRunNote} />;
}
