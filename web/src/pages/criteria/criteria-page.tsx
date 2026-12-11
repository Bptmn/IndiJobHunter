/**
 * The search criteria: what the user looks for and avoids, the pay minimums and where they work.
 * All of it is part of the profile, saved field by field: the controls at once, each text from the
 * button under it; each problem the API finds shows on its field. The onboarding's second step.
 */
import { useState } from "react";
import { useNavigate } from "react-router";

import { ApiError, type Schemas } from "@/api/client";
import { OtherIssues } from "@/components/form";
import { OnboardingSteps } from "@/components/onboarding-steps";
import { Page } from "@/components/page";
import { ProfileGate } from "@/components/profile-gate";
import { useAutoSave } from "@/hooks/use-auto-save";
import { useIsOnboarding } from "@/hooks/use-is-onboarding";
import { useWarnBeforeLeaving } from "@/hooks/use-warn-before-leaving";
import { useMessages } from "@/i18n";
import { showFirstInvalidField } from "@/lib/first-invalid-field";
import { criteriaGuessed } from "@/lib/guessed-criteria";
import { acceptsWorkOnSite } from "@/lib/home-area";
import { isIn } from "@/lib/issues";
import { useCity, useProfile, useProposeKeywordsAhead, useSaveProfile } from "@/lib/queries";
import { MissionsSection, PaySection, WorkModeSection } from "@/pages/criteria/criteria-sections";

type Profile = Schemas["Profile"];

const TEXT_FIELDS = ["looking_for", "avoid"];
// The fields of the profile this page shows: a problem elsewhere is listed below them.
const PLACED_FIELDS = ["looking_for", "avoid", "durations", "min_daily_rate", "min_project_budget", "work_mode"];

export function CriteriaPage() {
  const messages = useMessages();
  return <ProfileGate title={messages.pages.criteria}><CriteriaEditor /></ProfileGate>;
}

function CriteriaEditor() {
  const messages = useMessages();
  const saved = useProfile();
  // The gate shows it once the profile is loaded.
  return <Page title={messages.pages.criteria}>{saved.data && <CriteriaForm saved={saved.data} />}</Page>;
}

function CriteriaForm({ saved }: { saved: Profile }) {
  const messages = useMessages();
  const save = useSaveProfile();
  const onboarding = useIsOnboarding();
  // During the onboarding, a text not saved yet saves however the user leaves the step.
  const form = useAutoSave({ saved, save: save.mutateAsync, textFields: TEXT_FIELDS, saveTextsOnLeave: onboarding });
  useWarnBeforeLeaving(form.hasUnsavedText);

  // A run needs what the user looks for, and the home area for hybrid or onsite work: the
  // onboarding asks for them before its next step, never before the user had a chance to fill
  // them in; outside it, a missing city shows at once, as a run would be refused for it (a saved
  // profile may lack it, or hold one a rebuilt city table lost).
  const [askedForNext, setAskedForNext] = useState(false);
  const lookingForMissing = !form.draft.looking_for?.trim();
  const homeArea = form.draft.work_mode.home_area;
  const homeCity = useCity(homeArea?.city_id);
  const homeCityLost = homeCity.error instanceof ApiError && homeCity.error.status === 404;
  const homeAreaMissing = acceptsWorkOnSite(form.draft.work_mode.accepted) && (!homeArea || homeCityLost);
  const field = (path: string) => {
    const shown = form.field(path);
    if (askedForNext && path === "looking_for" && lookingForMissing) return { ...shown, errors: [...shown.errors, messages.lookingFor.required] };
    if (path === "work_mode.home_area" && homeAreaMissing && (askedForNext || !onboarding)) return { ...shown, errors: [...shown.errors, messages.workMode.homeAreaRequired] };
    return shown;
  };
  const unplaced = form.issues.filter((issue) => !PLACED_FIELDS.some((path) => isIn(issue.field, path)));

  const navigate = useNavigate();
  const proposeKeywordsAhead = useProposeKeywordsAhead();
  const next = async () => {
    if (lookingForMissing || homeAreaMissing) {
      setAskedForNext(true);
      showFirstInvalidField();
      return;
    }
    if (await form.saveTexts()) {
      // The keywords read what the user looks for and avoids: asked again if either changed.
      void proposeKeywordsAhead({ looking_for: form.draft.looking_for, avoid: form.draft.avoid ?? "" });
      navigate("/keywords?onboarding=1");
    } else showFirstInvalidField();
  };

  // Going back saves the texts too, so that they are still there on the way forward.
  const saveBeforeBack = async () => {
    const savedTexts = await form.saveTexts();
    if (!savedTexts) showFirstInvalidField();
    return savedTexts;
  };

  const sectionProps = { profile: form.draft, onChange: form.change, field };
  const steps = (position: "top" | "bottom") =>
    onboarding && <OnboardingSteps page="criteria" position={position} busy={form.saving} onNext={() => void next()} saveBeforeBack={saveBeforeBack} />;

  return (
    <div className="flex max-w-3xl flex-col gap-5">
      {steps("top")}
      <MissionsSection {...sectionProps} guessed={onboarding && criteriaGuessed()} />
      <PaySection {...sectionProps} />
      <WorkModeSection {...sectionProps} />

      <OtherIssues issues={unplaced} />
      {steps("bottom")}
    </div>
  );
}
