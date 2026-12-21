/** Who the user is, as a LinkedIn profile tells it: the fields of the Profile page and of the
 * onboarding's first step. Each position has its role, company, place and dates, which a CV shows,
 * and its description, which keeps its line breaks as LinkedIn's export gives them.
 * On the Profile page each field saves itself (`save`); in the onboarding, "next" saves them all. */
import { Languages, Plus, Trash2 } from "lucide-react";

import type { Schemas } from "@/api/client";
import { Field, TermsInput, TextArea, TextInput, type FieldSave } from "@/components/form";
import { Button } from "@/components/ui/button";
import { messages } from "@/messages";

type Identity = Schemas["Profile"]["identity"];
type Experience = Schemas["Experience"];

const EMPTY_EXPERIENCE: Experience = { role: "", company: "", location: "", start: "", end: "", description: "" };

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
        <ExperiencesInput
          id="experiences"
          values={identity.experiences ?? []}
          invalid={errors("experiences").length > 0}
          onChange={(experiences) => onChange({ experiences })}
        />
      </Field>
    </>
  );
}

/** The positions, newest first, each a card of its fields, with a button to add one and one to
 * remove each. */
function ExperiencesInput({
  id,
  values,
  invalid,
  onChange,
}: {
  id: string;
  values: Experience[];
  invalid: boolean;
  onChange: (values: Experience[]) => void;
}) {
  const text = messages.profile.identity;
  const change = (index: number, patch: Partial<Experience>) => onChange(values.map((value, at) => (at === index ? { ...value, ...patch } : value)));
  const add = () => {
    onChange([...values, { ...EMPTY_EXPERIENCE }]);
    // Once rendered, the new position's role takes the focus.
    const role = values.length === 0 ? id : `${id}-${values.length}`;
    requestAnimationFrame(() => document.getElementById(role)?.focus());
  };

  return (
    <div className="flex flex-col gap-3">
      {values.map((experience, index) => {
        // The first position's role is the field the label names.
        const prefix = index === 0 ? id : `${id}-${index}`;
        const field = (name: keyof Experience) => (name === "role" ? prefix : `${prefix}-${name}`);
        const input = (name: keyof Experience, label: string) => (
          <div className="flex flex-col gap-1.5">
            <label htmlFor={field(name)} className="text-sm font-medium text-muted-foreground">
              {label}
            </label>
            <TextInput id={field(name)} value={experience[name] ?? ""} invalid={invalid} onChange={(value) => change(index, { [name]: value })} />
          </div>
        );
        return (
          // Positions have no id: keyed by position and count, as the lines of a list.
          <div key={`${index}/${values.length}`} className="flex flex-col gap-3 rounded-3xl border border-border p-4">
            <div className="grid gap-3 sm:grid-cols-2">
              {input("role", text.experienceRole)}
              {input("company", text.experienceCompany)}
            </div>
            <div className="grid gap-3 sm:grid-cols-[2fr_1fr_1fr]">
              {input("location", text.experienceLocation)}
              {input("start", text.experienceStart)}
              {input("end", text.experienceEnd)}
            </div>
            <div className="flex flex-col gap-1.5">
              <label htmlFor={field("description")} className="text-sm font-medium text-muted-foreground">
                {text.experienceDescription}
              </label>
              <TextArea id={field("description")} rows={3} value={experience.description ?? ""} invalid={invalid} onChange={(description) => change(index, { description })} />
            </div>
            <Button type="button" variant="ghost" className="self-end" onClick={() => onChange(values.filter((_, at) => at !== index))}>
              <Trash2 aria-hidden />
              {text.removeExperience}
            </Button>
          </div>
        );
      })}
      <Button type="button" variant="secondary" className="self-start" onClick={add} id={values.length === 0 ? id : undefined}>
        <Plus aria-hidden />
        {text.addExperience}
      </Button>
    </div>
  );
}
