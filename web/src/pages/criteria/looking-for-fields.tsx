/**
 * What the user looks for, and what they want to avoid, in their own words: two texts the AI reads
 * to judge relevance, score offers and propose keywords, each saved from the button under it. The
 * examples are a fictitious person's. When the onboarding guessed both
 * from the LinkedIn profile, a note above them says so, for the user to rewrite them.
 */
import { Sparkles } from "lucide-react";

import { Field, TextArea, type FieldSave } from "@/components/form";
import { useMessages } from "@/i18n";

export function LookingForFields({
  lookingFor,
  avoid,
  guessed = false,
  field,
  onChange,
}: {
  lookingFor: string;
  avoid: string;
  guessed?: boolean;
  field: (path: string) => { errors: string[]; save?: FieldSave };
  onChange: (path: "looking_for" | "avoid", value: string) => void;
}) {
  const messages = useMessages();
  const text = messages.lookingFor;
  const lookingForField = field("looking_for");
  const avoidField = field("avoid");
  return (
    <>
      {guessed && (
        <p className="flex gap-3 rounded-3xl bg-brand-soft p-4 text-sm">
          <Sparkles aria-hidden className="mt-0.5 size-4 shrink-0 text-brand" />
          {text.guessed}
        </p>
      )}
      <Field id="looking-for" label={text.label} hint={text.hint} errors={lookingForField.errors} save={lookingForField.save}>
        <TextArea
          id="looking-for"
          hasHint
          rows={guessed ? 6 : 4}
          value={lookingFor}
          placeholder={text.placeholder}
          invalid={lookingForField.errors.length > 0}
          onChange={(value) => onChange("looking_for", value)}
        />
      </Field>
      <Field id="avoid" label={text.avoidLabel} hint={text.avoidHint} errors={avoidField.errors} save={avoidField.save}>
        <TextArea
          id="avoid"
          hasHint
          rows={guessed ? 5 : 3}
          value={avoid}
          placeholder={text.avoidPlaceholder}
          invalid={avoidField.errors.length > 0}
          onChange={(value) => onChange("avoid", value)}
        />
      </Field>
    </>
  );
}
