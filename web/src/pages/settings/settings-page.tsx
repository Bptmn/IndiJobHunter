/**
 * The settings, which tune how the tool works, the defaults of the code until changed here (the
 * sources read have a page of their own): the daily run; the time zone, which its time and the
 * offers new today follow; how a run collects (how far a first run
 * reads back, the lowest relevance kept); the lowest score the inbox shows and when its offers move
 * to the archive; the model of each step, chosen from OpenRouter's list. Each control saves itself
 * at once, each problem the API finds shown on its field. Then the language of the interface, kept
 * with the settings, and the theme, kept in this browser. Last, starting again from zero.
 */
import type { Schemas } from "@/api/client";
import { Field, fieldClasses, FormSection, OtherIssues, SaveStatus, switchClasses } from "@/components/form";
import { LanguageSwitch } from "@/components/language-switch";
import { Page } from "@/components/page";
import { ThemeSwitch } from "@/pages/settings/theme-switch";
import { Switch } from "@/components/ui/switch";
import { useAutoSave } from "@/hooks/use-auto-save";
import { useMessages } from "@/i18n";
import { isIn } from "@/lib/issues";
import { useChooseLanguage } from "@/lib/language";
import { useSaveSettings, useSettings } from "@/lib/queries";
import { timeZoneChoices } from "@/lib/time-zone";
import { CollectionSection } from "@/pages/settings/collection-section";
import { ModelsSection } from "@/pages/settings/models-section";
import { ShownOffersSection } from "@/pages/settings/shown-offers-section";
import { StartAgainSection } from "@/pages/settings/start-again-section";
import { cn } from "@/lib/utils";

type Settings = Schemas["Settings"];

// The fields of the settings this page shows: a problem elsewhere is listed below them.
const PLACED_FIELDS = [
  "daily_run_enabled",
  "daily_run_time",
  "time_zone",
  "first_run_lookback_days",
  "relevance_prefilter",
  "min_score_shown",
  "archive_after_days",
  "models",
];

export function SettingsPage() {
  const messages = useMessages();
  const saved = useSettings();
  return (
    <Page title={messages.pages.settings}>
      {/* A failed refresh keeps the form on screen. */}
      {!saved.data && saved.isError && <p className="text-muted-foreground">{messages.settings.loadFailed}</p>}
      {/* Once more when the browser's time zone is saved, at a first visit opened here, as the form
          keeps the settings it started from. */}
      {saved.data && <SettingsForm key={saved.data.time_zone ? "time zone saved" : "no time zone"} saved={saved.data} />}
    </Page>
  );
}

function SettingsForm({ saved }: { saved: Settings }) {
  const messages = useMessages();
  const text = messages.settings;
  const save = useSaveSettings();
  const chooseLanguage = useChooseLanguage();
  const form = useAutoSave({ saved, save: (_settings, changes) => save.mutateAsync(changes) });
  const draft = form.draft;
  const unplaced = form.issues.filter((issue) => !PLACED_FIELDS.some((path) => isIn(issue.field, path)));
  const dailyRun = form.field("daily_run_enabled");
  const runTime = draft.daily_run_time.slice(0, 5);
  const runTimeField = form.field("daily_run_time");
  const timeZoneField = form.field("time_zone");
  // Until the interface saves the browser's, the API keeps to UTC.
  const timeZone = draft.time_zone ?? "UTC";

  return (
    <div className="flex max-w-3xl flex-col gap-5">
      <FormSection title={text.dailyRun}>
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
              onCheckedChange={(checked) => form.change("daily_run_enabled", checked)}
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

      <FormSection title={text.timeZone} description={text.timeZoneHint}>
        <Field id="time-zone" label={text.timeZone} labelHidden errors={timeZoneField.errors} save={timeZoneField.save}>
          <select
            id="time-zone"
            value={timeZone}
            onChange={(event) => form.change("time_zone", event.target.value)}
            className={cn(fieldClasses, "h-12 w-full max-w-sm")}
          >
            {timeZoneChoices(draft.time_zone).map((zone) => (
              <option key={zone} value={zone}>
                {zone.replaceAll("_", " ")}
              </option>
            ))}
          </select>
        </Field>
      </FormSection>

      <CollectionSection
        firstRunWindow={{
          value: draft.first_run_lookback_days,
          onChange: (days) => form.edit("first_run_lookback_days", days),
          onCommit: (days) => void form.commit("first_run_lookback_days", days),
          field: form.field("first_run_lookback_days"),
        }}
        relevance={{
          // The API always sends it: optional in the schema only because its default is a factory.
          value: draft.relevance_prefilter!.threshold,
          onChange: (threshold) => form.edit("relevance_prefilter.threshold", threshold),
          onCommit: (threshold) => void form.commit("relevance_prefilter.threshold", threshold),
          field: form.field("relevance_prefilter"),
        }}
      />

      <ShownOffersSection
        minScore={{
          value: draft.min_score_shown,
          onChange: (minScore) => form.edit("min_score_shown", minScore),
          onCommit: (minScore) => void form.commit("min_score_shown", minScore),
          field: form.field("min_score_shown"),
        }}
        archiveAfter={{
          value: draft.archive_after_days,
          onChange: (days) => form.edit("archive_after_days", days),
          onCommit: (days) => void form.commit("archive_after_days", days),
          field: form.field("archive_after_days"),
        }}
      />

      <ModelsSection models={draft.models} onChange={(path, value) => form.change(path, value)} field={form.field} />

      <FormSection title={messages.language.label} description={messages.language.description}>
        <LanguageSwitch onChoose={chooseLanguage} />
      </FormSection>

      <FormSection title={messages.theme.label} description={messages.theme.hint}>
        <ThemeSwitch />
      </FormSection>

      <OtherIssues issues={unplaced} />

      <StartAgainSection />
    </div>
  );
}
