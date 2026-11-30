/**
 * The sources the runs read, a page of its own: one switch per source of the settings, each with
 * what the site offers and, folded under it, its options (`components/sources-section.tsx`). Each
 * control saves itself at once (an option once typed), each problem the API finds shown on its
 * field, and a problem with another setting listed below them. The onboarding's fourth step, with
 * `?onboarding=1`: the switches alone, between the step's banners, leading to the last step, the
 * first run.
 */
import { useNavigate } from "react-router";

import type { Schemas } from "@/api/client";
import { OtherIssues, type FieldSave } from "@/components/form";
import { OnboardingSteps } from "@/components/onboarding-steps";
import { Page } from "@/components/page";
import { SourcesSection } from "@/pages/sources/sources-section";
import { useAutoSave } from "@/hooks/use-auto-save";
import { useIsOnboarding } from "@/hooks/use-is-onboarding";
import { useMessages } from "@/i18n";
import { errorsAt, isIn } from "@/lib/issues";
import { useSaveSettings, useSettings } from "@/lib/queries";

/** Whether a problem is on a source's option (`sources.linkedin.max_detail_requests`), shown on it. */
function isSourceOption(field: string) {
  const [root, , option] = field.split(".");
  return root === "sources" && option !== undefined && option !== "enabled";
}

/** One save state for several fields: the switches of the sources, each its own path. */
function together(saves: FieldSave[]): FieldSave {
  return {
    saving: saves.some((save) => save.saving),
    saved: saves.some((save) => save.saved),
    failure: saves.find((save) => save.failure)?.failure ?? null,
    unsaved: false,
    onSave: () => {},
    onCancel: () => {},
  };
}

export function SourcesPage() {
  const messages = useMessages();
  const saved = useSettings();
  return (
    <Page title={messages.pages.sources}>
      {/* A failed refresh keeps the switches on screen. */}
      {!saved.data && saved.isError && <p className="text-muted-foreground">{messages.settings.loadFailed}</p>}
      {saved.data && <SourcesForm saved={saved.data} />}
    </Page>
  );
}

function SourcesForm({ saved }: { saved: Schemas["Settings"] }) {
  const save = useSaveSettings();
  const form = useAutoSave({ saved, save: (_settings, changes) => save.mutateAsync(changes) });
  const sourceNames = Object.keys(form.draft.sources ?? {});
  // The switches' own problems and saves: an option's show on it.
  const switches = {
    errors: errorsAt(
      form.issues.filter((issue) => !isSourceOption(issue.field)),
      "sources",
    ),
    save: together(sourceNames.map((source) => form.field(`sources.${source}.enabled`).save)),
  };
  const unplaced = form.issues.filter((issue) => !isIn(issue.field, "sources"));
  const onboarding = useIsOnboarding();
  const navigate = useNavigate();
  const next = async () => {
    if (await form.saveTexts()) navigate("/onboarding?step=first-run");
  };
  const steps = (position: "top" | "bottom") =>
    onboarding && <OnboardingSteps page="sources" position={position} busy={form.saving} onNext={() => void next()} saveBeforeBack={form.saveTexts} />;
  return (
    <div className="flex max-w-3xl flex-col gap-5">
      {steps("top")}
      <SourcesSection
        sources={form.draft.sources ?? {}}
        field={switches}
        onChange={(source, on) => form.change(`sources.${source}.enabled`, on)}
        // The onboarding keeps to the switches: the options wait on the page itself.
        options={onboarding ? undefined : { onChange: (source, option, value) => form.change(`sources.${source}.${option}`, value), field: form.field }}
      />
      <OtherIssues issues={unplaced} />
      {steps("bottom")}
    </div>
  );
}
