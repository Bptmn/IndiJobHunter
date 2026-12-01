/**
 * Who the user is, as a LinkedIn profile would tell it: name, title, working languages (right
 * under them: an offer in another is set aside), summary, skills, experiences, which "re-import"
 * fills again from LinkedIn's PDF, read for what the user looks for (set on the search criteria,
 * like how offers are scored). The form saves itself: skills and languages at once, each text
 * from the button under it; each problem shows on its field.
 */
import { useState } from "react";
import { useNavigate } from "react-router";

import type { Schemas } from "@/api/client";
import { FormSection, OtherIssues } from "@/components/form";
import { IdentityFields } from "@/components/identity-fields";
import { LinkedinImportDialog } from "@/components/linkedin-import";
import { OnboardingSteps } from "@/components/onboarding-steps";
import { Page } from "@/components/page";
import { ProfileGate } from "@/components/profile-gate";
import { useAutoSave } from "@/hooks/use-auto-save";
import { useIsOnboarding } from "@/hooks/use-is-onboarding";
import { useWarnBeforeLeaving } from "@/hooks/use-warn-before-leaving";
import { useMessages } from "@/i18n";
import { withImported } from "@/lib/imported-identity";
import { showFirstInvalidField } from "@/lib/first-invalid-field";
import { isIn } from "@/lib/issues";
import { useProfile, useSaveProfile } from "@/lib/queries";

type Profile = Schemas["Profile"];
type Identity = Profile["identity"];

const TEXT_FIELDS = ["identity.name", "identity.title", "identity.summary", "identity.experiences"];

// An experience left empty is not one.
function withoutEmptyExperiences(profile: Profile): Profile {
  const experiences = (profile.identity.experiences ?? []).filter((line) => line.trim() !== "");
  return { ...profile, identity: { ...profile.identity, experiences } };
}

export function ProfilePage() {
  const messages = useMessages();
  return <ProfileGate title={messages.pages.profile}><ProfileEditor /></ProfileGate>;
}

function ProfileEditor() {
  const saved = useProfile();
  // The gate shows it once the profile is loaded. The form owns the page: the re-import button in
  // the title feeds its fields.
  return saved.data ? <IdentityForm saved={saved.data} /> : null;
}

function IdentityForm({ saved }: { saved: Profile }) {
  const messages = useMessages();
  const text = messages.profile.identity;
  const save = useSaveProfile();
  const onboarding = useIsOnboarding();
  // During the onboarding, a text not saved yet saves however the user leaves the step.
  const form = useAutoSave({ saved, save: save.mutateAsync, textFields: TEXT_FIELDS, prepare: withoutEmptyExperiences, saveTextsOnLeave: onboarding });
  const [imported, setImported] = useState(false);
  useWarnBeforeLeaving(form.hasUnsavedText);

  const identity = form.draft.identity;
  const path = (field: keyof Identity) => `identity.${field}`;
  const change = (patch: Partial<Identity>) => form.changeMany(Object.entries(patch).map(([field, value]) => [`identity.${field}`, value]));
  // A problem outside this page's fields (the rest of the profile) is said below them.
  const elsewhere = form.issues.filter((issue) => !isIn(issue.field, "identity"));

  // As the onboarding's first step, "next" saves the texts not saved yet, then goes to the search
  // criteria; it stays on the page when a field is wrong.
  const navigate = useNavigate();
  const next = async () => {
    if (await form.saveTexts()) navigate("/criteria?onboarding=1");
    else showFirstInvalidField();
  };

  const reimport = (
    <LinkedinImportDialog
      lookingFor={saved.looking_for}
      onImported={(read) => {
        // What changed goes through the fields' own rule: the lists save, the texts wait. The
        // country and the missions guessed are the Search criteria's, which keep theirs.
        const filled = withImported(identity, read.identity);
        change(Object.fromEntries(Object.entries(filled).filter(([field, value]) => JSON.stringify(value) !== JSON.stringify(identity[field as keyof Identity]))));
        setImported(true);
      }}
    />
  );

  const steps = (position: "top" | "bottom") =>
    onboarding && <OnboardingSteps page="profile" position={position} busy={form.saving} onNext={() => void next()} />;

  return (
    <Page title={messages.pages.profile} action={reimport} narrow>
      <div className="flex max-w-3xl flex-col gap-5">
        {steps("top")}
        {imported && form.hasUnsavedText && (
          <p role="status" className="px-2 text-sm font-medium text-brand">
            {messages.linkedinImport.done}
          </p>
        )}
        <FormSection title={text.title} description={text.description}>
          <IdentityFields
            identity={identity}
            onChange={change}
            errors={(field) => form.field(path(field)).errors}
            save={(field) => form.field(path(field)).save}
          />
        </FormSection>

        <OtherIssues issues={elsewhere} />
        {steps("bottom")}
      </div>
    </Page>
  );
}
