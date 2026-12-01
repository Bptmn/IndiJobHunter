/** Who the user is, as a LinkedIn profile tells it: the fields of the Profile page and of the
 * onboarding's first step. An experience keeps its line breaks, as LinkedIn's export gives them.
 * On the Profile page each field saves itself (`save`); in the onboarding, "next" saves them all. */
import { Languages } from "lucide-react";

import type { Schemas } from "@/api/client";
import { Field, LinesInput, TermsInput, TextArea, TextInput, type FieldSave } from "@/components/form";
import { useMessages } from "@/i18n";

type Identity = Schemas["Profile"]["identity"];

export function IdentityFields({
  identity,
  onChange,
  errors,
  save,
}: {
  identity: Identity;
  onChange: (patch: Partial<Identity>) => void;
  errors: (field: keyof Identity) => string[];
  save?: (field: keyof Identity) => FieldSave;
}) {
  const messages = useMessages();
  const text = messages.profile.identity;
  return (
    <>
      <div className="grid gap-5 sm:grid-cols-2">
        <Field id="name" label={text.name} errors={errors("name")} save={save?.("name")}>
          <TextInput id="name" value={identity.name} invalid={errors("name").length > 0} onChange={(name) => onChange({ name })} />
        </Field>
        <Field id="job-title" label={text.jobTitle} errors={errors("title")} save={save?.("title")}>
          <TextInput id="job-title" value={identity.title} invalid={errors("title").length > 0} onChange={(title) => onChange({ title })} />
        </Field>
      </div>
      {/* Right under the name: an offer in a language left out is set aside, so the user must see it. */}
      <Field id="languages" label={text.languages} hint={text.languagesHint} hintIcon={Languages} errors={errors("languages")} save={save?.("languages")}>
        <TermsInput
          id="languages"
          hasHint
          values={identity.languages}
          invalid={errors("languages").length > 0}
          onChange={(languages) => onChange({ languages: languages.map((language) => language.toLowerCase()) })}
        />
      </Field>
      <Field id="summary" label={text.summary} hint={text.summaryHint} errors={errors("summary")} save={save?.("summary")}>
        <TextArea id="summary" hasHint rows={6} value={identity.summary} invalid={errors("summary").length > 0} onChange={(summary) => onChange({ summary })} />
      </Field>
      <Field id="skills" label={text.skills} hint={text.skillsHint} errors={errors("skills")} save={save?.("skills")}>
        <TermsInput id="skills" hasHint values={identity.skills} invalid={errors("skills").length > 0} onChange={(skills) => onChange({ skills })} />
      </Field>
      <Field id="experiences" label={text.experiences} hint={text.experiencesHint} errors={errors("experiences")} save={save?.("experiences")}>
        <LinesInput
          id="experiences"
          hasHint
          foldable
          multiline
          values={identity.experiences ?? []}
          addLabel={text.addExperience}
          invalid={errors("experiences").length > 0}
          onChange={(experiences) => onChange({ experiences })}
        />
      </Field>
    </>
  );
}
