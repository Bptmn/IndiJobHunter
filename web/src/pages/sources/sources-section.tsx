/**
 * The sources the runs read: one switch per source of the settings (its `enabled`), each with its
 * logo, its name and what the site offers (`GET /sources`), on the Sources page; the form that
 * holds the settings saves it. Outside the onboarding, a source with options shows them folded
 * under it: each a number between its bounds, named and explained by the source itself, saved once
 * typed.
 */
import type { Schemas } from "@/api/client";
import { Field, FormSection, NumberInput, SaveStatus, switchClasses, type FieldSave } from "@/components/form";
import { SourceLogo } from "@/components/source-logo";
import { Switch } from "@/components/ui/switch";
import { useLanguage, useMessages } from "@/i18n";
import { numberFormat } from "@/lib/format";
import { useSources } from "@/lib/queries";

type FieldState = { errors: string[]; save: FieldSave };

/** How the Sources page sets the sources' options: their values change through the form. */
export type SourceOptionsControl = {
  onChange: (source: string, option: string, value: number) => void;
  field: (path: string) => FieldState;
};

export function SourcesSection({
  sources,
  field,
  onChange,
  options,
}: {
  sources: Schemas["Settings"]["sources"];
  field: FieldState;
  onChange: (source: string, on: boolean) => void;
  /** Shows each source's options, on the Sources page outside the onboarding. */
  options?: SourceOptionsControl;
}) {
  const messages = useMessages();
  const text = messages.sources;
  const language = useLanguage();
  const infos = useSources().data;
  const names = Object.keys(sources);
  return (
    <FormSection title={text.section} description={text.hint}>
      <ul className="flex flex-col gap-3">
        {names.map((source) => {
          const info = infos?.find((other) => other.name === source);
          const values = sources[source] ?? {};
          return (
            <li key={source} className="flex flex-col gap-3">
              <div className="flex min-h-12 items-center justify-between gap-6">
                <label htmlFor={`source-${source}`} className="flex items-center gap-3">
                  <SourceLogo source={source} size="sm" decorative />
                  <span className="flex flex-col">
                    <span className="font-semibold">{info?.display_name ?? source}</span>
                    {info?.description?.[language] && <span className="text-sm text-muted-foreground">{info.description[language]}</span>}
                    {info?.remote_only && <span className="text-sm text-muted-foreground">{text.remoteOnly}</span>}
                  </span>
                </label>
                <Switch
                  id={`source-${source}`}
                  className={switchClasses}
                  checked={values.enabled !== false}
                  onCheckedChange={(checked) => onChange(source, checked)}
                />
              </div>
              {options && info && info.options.length > 0 && (
                <details className="group ml-11">
                  <summary className="w-fit cursor-pointer rounded-full border border-border px-3 py-1 text-sm font-medium select-none hover:bg-muted">
                    {text.options}
                    <span className="sr-only">{` · ${info.display_name}`}</span>
                  </summary>
                  <div className="mt-4 flex flex-col gap-5">
                    {info.options.map((option) => {
                      const path = `sources.${source}.${option.name}`;
                      const id = `source-${source}-${option.name}`;
                      const state = options.field(path);
                      const value = values[option.name];
                      const range = text.between(numberFormat().format(option.minimum), numberFormat().format(option.maximum));
                      return (
                        <Field key={option.name} id={id} label={option.label[language]} hint={`${option.hint[language]} ${range}`} errors={state.errors} save={state.save}>
                          <NumberInput
                            id={id}
                            hasHint
                            invalid={state.errors.length > 0}
                            value={typeof value === "number" ? value : option.default}
                            // Emptied, the option takes its default again.
                            onChange={(next) => options.onChange(source, option.name, next ?? option.default)}
                          />
                        </Field>
                      );
                    })}
                  </div>
                </details>
              )}
            </li>
          );
        })}
      </ul>
      {field.errors.map((error, index) => (
        <p key={`${index} ${error}`} role="alert" className="text-sm text-destructive">
          {error}
        </p>
      ))}
      <SaveStatus save={field.save} />
    </FormSection>
  );
}
