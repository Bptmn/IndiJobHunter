/**
 * The model of each step and the one tried when it fails, chosen from OpenRouter's list (`GET
 * /models`): the steps of a run in their order, then those outside it. A warning says the defaults
 * were chosen by a benchmark and another model can change what a run costs. Each choice saves at
 * once; a model chosen anew comes with the code's way of answering, and the step's default chosen
 * again is no longer stored, so it follows the code.
 */
import { TriangleAlert } from "lucide-react";

import type { Schemas } from "@/api/client";
import { Field, FormSection, type FieldSave } from "@/components/form";
import { useMessages } from "@/i18n";
import { MODEL_STEPS } from "@/lib/model-steps";
import { useModelChoices } from "@/lib/queries";
import { cn } from "@/lib/utils";
import { ModelPicker } from "@/pages/settings/model-picker";

export function ModelsSection({
  models,
  onChange,
  field,
}: {
  models: Schemas["Settings"]["models"];
  onChange: (path: string, value: string) => void;
  field: (path: string) => { errors: string[]; save: FieldSave };
}) {
  const text = useMessages().settings;
  const choices = useModelChoices();
  return (
    <FormSection title={text.models} description={text.modelsHint}>
      <p className="flex gap-2 rounded-2xl bg-muted p-4 text-sm">
        <TriangleAlert aria-hidden className="mt-0.5 size-4 shrink-0" />
        <span>{text.modelsWarning}</span>
      </p>
      {!choices.data && choices.isError && <p className="text-sm text-muted-foreground">{text.modelsUnavailable}</p>}
      {MODEL_STEPS.filter((step) => models[step]).map((step, index) => {
        const words = text.steps[step];
        const defaults = choices.data?.defaults[step];
        const fields = [
          { path: `models.${step}.model`, label: text.model, value: models[step]?.model ?? "", defaultModel: defaults?.model },
          {
            path: `models.${step}.fallback.model`,
            label: text.fallback,
            value: models[step]?.fallback?.model ?? "",
            defaultModel: defaults?.fallback?.model,
          },
        ];
        return (
          // A screen reader names the step on entering its fields.
          <div key={step} role="group" aria-labelledby={`step-${step}`} className={cn("flex flex-col gap-3 border-t border-border pt-5", index === 0 && "mt-1")}>
            <div className="flex flex-col gap-0.5">
              <h3 id={`step-${step}`} className="font-bold">
                {words?.label ?? step}
              </h3>
              {words && <p className="text-sm text-muted-foreground">{words.hint}</p>}
            </div>
            <div className="grid gap-4 sm:grid-cols-2">
              {fields.map(({ path, label, value, defaultModel }) => {
                const id = path.replaceAll(".", "-");
                const state = field(path);
                return (
                  <Field key={path} id={id} label={label} errors={state.errors} save={state.save}>
                    <ModelPicker id={id} value={value} defaultModel={defaultModel} models={choices.data?.models} onChoose={(model) => onChange(path, model)} />
                  </Field>
                );
              })}
            </div>
          </div>
        );
      })}
    </FormSection>
  );
}
