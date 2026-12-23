/**
 * Who the user is, as a LinkedIn profile would tell it: name, title, working languages (right
 * under them: an offer in another is set aside), summary, skills, experiences, which "re-import"
 * fills again from LinkedIn's PDF, read for what the user looks for (set on the search criteria,
 * like how offers are scored), then what a tailored CV shows besides: the contact, which never
 * reaches the AI but for the links an application draft may show, the education and the
 * certifications. The form saves itself: skills and
 * languages at once, each text from the button under it; each problem shows on its field.
 */
import { useState } from "react";
import { useNavigate } from "react-router";

import type { Schemas } from "@/api/client";
import { Field, FormSection, LinesInput, OtherIssues, TextInput, type FieldSave } from "@/components/form";
import { IdentityFields } from "@/components/identity-fields";
import { isBlankExperience } from "@/lib/experiences";
import { LinkedinImportDialog } from "@/components/linkedin-import";
import { OnboardingSteps } from "@/components/onboarding-steps";
import { Page } from "@/components/page";
import { ProfileGate } from "@/components/profile-gate";
import { useAutoSave } from "@/hooks/use-auto-save";
import { useIsOnboarding } from "@/hooks/use-is-onboarding";
import { useWarnBeforeLeaving } from "@/hooks/use-warn-before-leaving";
import { messages } from "@/messages";
import { withImported } from "@/lib/imported-identity";
import { showFirstInvalidField } from "@/lib/first-invalid-field";
import { isIn } from "@/lib/issues";
import { useProfile, useSaveProfile } from "@/lib/queries";

type Profile = Schemas["Profile"];
type Identity = Profile["identity"];

type CvDetails = NonNullable<Profile["cv"]>;

// A profile saved before its CV's details has none yet.
const NO_CV_DETAILS: CvDetails = { email: "", phone: "", location: "", links: [], education: [], certifications: [] };

const CV_FIELDS = ["email", "phone", "location", "links", "education", "certifications"] as const;
const TEXT_FIELDS = ["identity.name", "identity.title", "identity.summary", "identity.experiences", ...CV_FIELDS.map((field) => `cv.${field}`)];

// A position, a link or a line left empty is not one.
function withoutEmptyEntries(profile: Profile): Profile {
  const experiences = (profile.identity.experiences ?? []).filter((experience) => !isBlankExperience(experience));
  const lines = (values: string[] | undefined) => (values ?? []).filter((line) => line.trim() !== "");
  const cv = profile.cv ?? NO_CV_DETAILS;
  return {
    ...profile,
    identity: { ...profile.identity, experiences },
    cv: { ...cv, links: lines(cv.links), education: lines(cv.education), certifications: lines(cv.certifications) },
  };
}

export function ProfilePage() {
  return <ProfileGate title={messages.pages.profile}><ProfileEditor /></ProfileGate>;
}

function ProfileEditor() {
  const saved = useProfile();
  // The gate shows it once the profile is loaded. The form owns the page: the re-import button in
  // the title feeds its fields.
  return saved.data ? <IdentityForm saved={saved.data} /> : null;
}

function IdentityForm({ saved }: { saved: Profile }) {
  const text = messages.profile.identity;
  const save = useSaveProfile();
  const onboarding = useIsOnboarding();
  // During the onboarding, a text not saved yet saves however the user leaves the step.
  const form = useAutoSave({ saved, save: save.mutateAsync, textFields: TEXT_FIELDS, prepare: withoutEmptyEntries, saveTextsOnLeave: onboarding });
  const [imported, setImported] = useState(false);
  useWarnBeforeLeaving(form.hasUnsavedText);

  const identity = form.draft.identity;
  const path = (field: keyof Identity) => `identity.${field}`;
  const change = (patch: Partial<Identity>) => form.changeMany(Object.entries(patch).map(([field, value]) => [`identity.${field}`, value]));
  // A problem outside this page's fields (the rest of the profile) is said below them.
  const elsewhere = form.issues.filter((issue) => !isIn(issue.field, "identity") && !isIn(issue.field, "cv"));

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
        const changed = Object.entries(filled).filter(([field, value]) => JSON.stringify(value) !== JSON.stringify(identity[field as keyof Identity]));
        // The education and certifications it lists fill the CV's; the contact is never read.
        const cvLists = (["education", "certifications"] as const).filter((field) => read[field].length > 0);
        form.changeMany([
          ...changed.map(([field, value]): [string, unknown] => [`identity.${field}`, value]),
          ...cvLists.map((field): [string, unknown] => [`cv.${field}`, read[field]]),
        ]);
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

        <FormSection title={messages.profile.cv.title} description={messages.profile.cv.description}>
          <CvDetailsFields
            cv={form.draft.cv ?? NO_CV_DETAILS}
            onChange={(field, value) => form.change(`cv.${field}`, value)}
            field={(field) => form.field(`cv.${field}`)}
          />
        </FormSection>

        <OtherIssues issues={elsewhere} />
        {steps("bottom")}
      </div>
    </Page>
  );
}

/** What a CV shows besides who the user is: their contact, links, education and certifications. */
function CvDetailsFields({
  cv,
  onChange,
  field,
}: {
  cv: CvDetails;
  onChange: (field: keyof CvDetails, value: unknown) => void;
  field: (field: keyof CvDetails) => { errors: string[]; save: FieldSave };
}) {
  const text = messages.profile.cv;
  const lines = (name: "links" | "education" | "certifications", label: string, hint: string, addLabel: string) => (
    <Field id={`cv-${name}`} label={label} hint={hint} errors={field(name).errors} save={field(name).save}>
      <LinesInput
        id={`cv-${name}`}
        hasHint
        values={cv[name] ?? []}
        addLabel={addLabel}
        invalid={field(name).errors.length > 0}
        onChange={(values) => onChange(name, values)}
      />
    </Field>
  );
  const single = (name: "email" | "phone" | "location", label: string, hint?: string) => (
    <Field id={`cv-${name}`} label={label} hint={hint} errors={field(name).errors} save={field(name).save}>
      <TextInput id={`cv-${name}`} hasHint={hint !== undefined} value={cv[name] ?? ""} invalid={field(name).errors.length > 0} onChange={(value) => onChange(name, value)} />
    </Field>
  );
  return (
    <>
      <div className="grid gap-5 sm:grid-cols-2">
        {single("email", text.email)}
        {single("phone", text.phone)}
      </div>
      {single("location", text.location, text.locationHint)}
      {lines("links", text.links, text.linksHint, text.addLink)}
      {lines("education", text.education, text.educationHint, text.addEducation)}
      {lines("certifications", text.certifications, text.certificationsHint, text.addCertification)}
    </>
  );
}
