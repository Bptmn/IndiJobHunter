/**
 * The daily run, switched on or off, and its time once on: the Settings page's first section, and
 * the onboarding's last step, which adds a note that the run starts only while the app runs. Each
 * control saves itself at once through the settings' form it is given.
 */
import type { Schemas } from "@/api/client";
import { Field, fieldClasses, FormSection, SaveStatus, switchClasses } from "@/components/form";
import { Switch } from "@/components/ui/switch";
import type { useAutoSave } from "@/hooks/use-auto-save";
import { useMessages } from "@/i18n";
import { useExplainIfDemo } from "@/lib/demo-unavailable";
import { cn } from "@/lib/utils";

type SettingsForm = ReturnType<typeof useAutoSave<Schemas["Settings"]>>;

export function DailyRunSection({ form, note }: { form: SettingsForm; note?: string }) {
  const text = useMessages().settings;
  const draft = form.draft;
  const dailyRun = form.field("daily_run_enabled");
  const runTime = draft.daily_run_time.slice(0, 5);
  const runTimeField = form.field("daily_run_time");
  const explainIfDemo = useExplainIfDemo();
  // Until the interface saves the browser's, the API keeps to UTC.
  const timeZone = draft.time_zone ?? "UTC";
  return (
    <FormSection title={text.dailyRun} description={note}>
      <div className="flex flex-col gap-2">
        <div className="flex items-center justify-between gap-6">
          <p id="daily-run-state" className="text-muted-foreground">
            {draft.daily_run_enabled ? text.dailyRunOn(runTime) : text.dailyRunOff}
          </p>
          <Switch
            aria-label={text.dailyRun}
            aria-describedby="daily-run-state"
            className={switchClasses}
            checked={draft.daily_run_enabled}
            // A demo runs nothing: switching the daily run on explains why instead.
            onCheckedChange={(checked) => (checked && explainIfDemo("dailyRun")) || form.change("daily_run_enabled", checked)}
          />
        </div>
        <SaveStatus save={dailyRun.save} />
      </div>
      {draft.daily_run_enabled && (
        <Field id="daily-run-time" label={text.dailyRunTime} hint={text.dailyRunTimeHint(timeZone)} errors={runTimeField.errors} save={runTimeField.save}>
          <input
            id="daily-run-time"
            type="time"
            step={60}
            value={runTime}
            aria-describedby="daily-run-time-hint"
            // Kept with its seconds, as the API answers it, so the same time is no change.
            onChange={(event) => event.target.value && form.change("daily_run_time", `${event.target.value}:00`)}
            className={cn(fieldClasses, "h-12 w-40 tabular-nums")}
          />
        </Field>
      )}
    </FormSection>
  );
}
