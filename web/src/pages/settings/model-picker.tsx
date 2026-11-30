/**
 * One step's model, chosen from OpenRouter's list rather than typed: a field showing the model in
 * use, which opens the list to search by name or id, each model with its prices; the step's
 * default, which the benchmark chose, comes first. A model the list no longer holds says so.
 */
import { Check, ChevronsUpDown } from "lucide-react";
import { useState } from "react";

import type { Schemas } from "@/api/client";
import { fieldClasses } from "@/components/form";
import { Command, CommandEmpty, CommandGroup, CommandInput, CommandItem, CommandList } from "@/components/ui/command";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { useMessages } from "@/i18n";
import { numberFormat } from "@/lib/format";
import { cn } from "@/lib/utils";

type CatalogModel = Schemas["CatalogModel"];

/** A price per million tokens, to the hundredth of a cent where it is that small. */
function formatPrice(price: number): string {
  return numberFormat({ style: "currency", currency: "USD", currencyDisplay: "narrowSymbol", minimumFractionDigits: 2, maximumFractionDigits: 4 }).format(price);
}

export function ModelPicker({
  id,
  value,
  defaultModel,
  models,
  onChoose,
}: {
  id: string;
  /** The model in use, by its OpenRouter id. */
  value: string;
  /** The model the code sets for this field, chosen by the benchmark. */
  defaultModel: string | undefined;
  /** OpenRouter's models, or none while the list is not loaded. */
  models: CatalogModel[] | undefined;
  onChoose: (model: string) => void;
}) {
  const text = useMessages().settings;
  const [open, setOpen] = useState(false);
  const current = models?.find((model) => model.id === value);
  const recommended = models?.find((model) => model.id === defaultModel);
  const others = models?.filter((model) => model !== recommended) ?? [];
  const choose = (model: string) => {
    setOpen(false);
    if (model !== value) onChoose(model);
  };

  return (
    <div className="flex flex-col gap-1.5">
      <Popover open={open} onOpenChange={setOpen}>
        <PopoverTrigger asChild>
          <button
            id={id}
            type="button"
            role="combobox"
            aria-expanded={open}
            disabled={!models}
            className={cn(fieldClasses, "flex h-12 items-center justify-between gap-2 text-left disabled:cursor-not-allowed disabled:opacity-70")}
          >
            <span className="flex min-w-0 flex-col">
              <span className="truncate">{current?.name ?? (value || text.modelUnset)}</span>
              {current && <span className="truncate text-xs text-muted-foreground">{current.id}</span>}
            </span>
            <ChevronsUpDown aria-hidden className="size-4 shrink-0 text-muted-foreground" />
          </button>
        </PopoverTrigger>
        <PopoverContent align="start" sideOffset={6} collisionPadding={16} className="w-[min(26rem,calc(100vw-2rem))] p-0">
          <Command label={text.modelSearch}>
            <CommandInput placeholder={text.modelSearch} />
            <CommandList label={text.modelList}>
              <CommandEmpty>{text.modelNone}</CommandEmpty>
              {recommended && (
                <CommandGroup heading={text.modelRecommended}>
                  <ModelChoice model={recommended} chosen={recommended.id === value} onChoose={choose} />
                </CommandGroup>
              )}
              <CommandGroup heading={text.modelAll}>
                {others.map((model) => (
                  <ModelChoice key={model.id} model={model} chosen={model.id === value} onChoose={choose} />
                ))}
              </CommandGroup>
            </CommandList>
          </Command>
        </PopoverContent>
      </Popover>
      {models && value && !current && <p className="text-sm text-muted-foreground">{text.modelNotListed}</p>}
    </div>
  );
}

function ModelChoice({ model, chosen, onChoose }: { model: CatalogModel; chosen: boolean; onChoose: (model: string) => void }) {
  const text = useMessages().settings;
  return (
    // Searched by its name and its id.
    <CommandItem value={`${model.name} ${model.id}`} onSelect={() => onChoose(model.id)} className="items-start">
      <Check aria-hidden className={cn("mt-0.5 size-4 shrink-0", !chosen && "invisible")} />
      <span className="flex min-w-0 flex-col">
        <span className="truncate">{model.name}</span>
        <span className="truncate text-xs text-muted-foreground">{model.id}</span>
        <span className="text-xs text-muted-foreground">{text.modelPrices(formatPrice(model.input_price), formatPrice(model.output_price))}</span>
      </span>
    </CommandItem>
  );
}
