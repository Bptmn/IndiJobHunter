/**
 * The inbox's Filters button and its window: work mode, location, publication date, contract, pay,
 * duration, workload and source. Every choice shows how many offers it would show, counted by the API with
 * the other filters applied; one that would show none is greyed out and cannot be chosen, while one
 * already chosen stays clickable so it can be cleared. A choice applies at once: the list behind
 * updates.
 */
import { Check, SlidersHorizontal } from "lucide-react";
import { useState, type ReactNode } from "react";

import type { Schemas } from "@/api/client";
import { Button } from "@/components/ui/button";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { messages } from "@/messages";
import {
  CONTRACT_CHOICES,
  DURATION_CHOICES,
  NO_COUNTRY,
  NO_FILTERS,
  PAY_CHOICES,
  PUBLICATION_PERIODS,
  WORKLOAD_CHOICES,
  WORK_MODE_CHOICES,
  chosenCount,
  toggled,
  type InboxFilters,
  type WorkMode,
} from "@/lib/inbox-filters";
import { placeName } from "@/lib/places";
import { FILTERS_ICON_ONLY_BELOW, FILTERS_ICON_ONLY_PADDING } from "@/pages/offers/toolbar-widths";
import { useSourceName } from "@/lib/queries";
import { cn } from "@/lib/utils";

const FOCUS = "outline-none focus-visible:ring-3 focus-visible:ring-ring/50";

export function InboxFiltersButton({
  filters,
  counts,
  shown,
  onChange,
}: {
  filters: InboxFilters;
  // The counts of every choice; undefined until the inbox has loaded once.
  counts: Schemas["FilterCounts"] | undefined;
  // How many offers the list shows with these filters.
  shown: number;
  onChange: (filters: InboxFilters) => void;
}) {
  const text = messages.offers;
  const sourceName = useSourceName();
  const [open, setOpen] = useState(false);
  const chosen = chosenCount(filters);
  const modeLabels: Record<WorkMode, string> = {
    full_remote: messages.facts.fullRemote,
    hybrid: messages.facts.hybrid,
    onsite: messages.facts.onsite,
    unknown: text.unknown,
  };
  const count = (counted: Record<string, number> | undefined, value: string) => counted?.[value] ?? 0;

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <button
          type="button"
          disabled={!counts}
          className={cn(
            "inline-flex h-11 items-center gap-2 rounded-full px-4 font-semibold transition-colors disabled:opacity-50",
            FILTERS_ICON_ONLY_PADDING,
            FOCUS,
            chosen ? "bg-primary text-primary-foreground hover:bg-primary-hover" : "bg-card hover:bg-accent",
          )}
        >
          <SlidersHorizontal aria-hidden className="size-4" />
          <span className={FILTERS_ICON_ONLY_BELOW}>{text.filterButton}</span>
          {/* A space for screen readers; a flex row draws none. */}
          {chosen > 0 && <> <span className="tabular-nums opacity-80">· {chosen}</span></>}
        </button>
      </PopoverTrigger>
      <PopoverContent
        align="start"
        sideOffset={8}
        collisionPadding={16}
        aria-label={text.filterButton}
        className="max-h-(--radix-popover-content-available-height) w-[min(27.5rem,calc(100vw-2rem))] gap-0 overflow-hidden rounded-[28px] p-0 text-base"
      >
        {/* The choices scroll when the window is short; the actions below stay in view. */}
        <div className="flex min-h-0 flex-col gap-4 overflow-y-auto p-5 pb-4">
          <FilterGroup title={text.filterGroups.workMode}>
            {WORK_MODE_CHOICES.map((mode) => (
              <ChoicePill
                key={mode}
                label={modeLabels[mode]}
                count={count(counts?.work_mode, mode)}
                chosen={filters.workModes.includes(mode)}
                onToggle={() => onChange({ ...filters, workModes: toggled(filters.workModes, mode) })}
              />
            ))}
          </FilterGroup>
          <FilterGroup title={text.filterGroups.country}>
            {(counts?.country ?? []).map(({ country, count: offers }) => (
              <ChoicePill
                key={country}
                label={country === NO_COUNTRY ? text.unknown : placeName(country)}
                count={offers}
                chosen={filters.countries.includes(country)}
                onToggle={() => onChange({ ...filters, countries: toggled(filters.countries, country) })}
              />
            ))}
          </FilterGroup>
          <FilterGroup title={text.filterGroups.period}>
            {PUBLICATION_PERIODS.map((period) => (
              <ChoicePill
                key={period}
                label={text.periods[period]}
                count={count(counts?.period, period)}
                chosen={filters.period === period}
                // One period at a time: choosing it again clears it.
                onToggle={() => onChange({ ...filters, period: filters.period === period ? null : period })}
              />
            ))}
          </FilterGroup>
          <FilterGroup title={text.filterGroups.contract}>
            {CONTRACT_CHOICES.map((contract) => (
              <ChoicePill
                key={contract}
                label={text.contracts[contract]}
                count={count(counts?.contract, contract)}
                chosen={filters.contracts.includes(contract)}
                onToggle={() => onChange({ ...filters, contracts: toggled(filters.contracts, contract) })}
              />
            ))}
          </FilterGroup>
          <FilterGroup title={text.filterGroups.pay}>
            {PAY_CHOICES.map((pay) => (
              <ChoicePill
                key={pay}
                label={text.pays[pay]}
                count={count(counts?.pay, pay)}
                chosen={filters.pay.includes(pay)}
                onToggle={() => onChange({ ...filters, pay: toggled(filters.pay, pay) })}
              />
            ))}
          </FilterGroup>
          <FilterGroup title={text.filterGroups.duration}>
            {DURATION_CHOICES.map((duration) => (
              <ChoicePill
                key={duration}
                label={text.durations[duration]}
                count={count(counts?.duration, duration)}
                chosen={filters.durations.includes(duration)}
                onToggle={() => onChange({ ...filters, durations: toggled(filters.durations, duration) })}
              />
            ))}
          </FilterGroup>
          <FilterGroup title={text.filterGroups.workload}>
            {WORKLOAD_CHOICES.map((workload) => (
              <ChoicePill
                key={workload}
                label={text.workloads[workload]}
                count={count(counts?.workload, workload)}
                chosen={filters.workloads.includes(workload)}
                onToggle={() => onChange({ ...filters, workloads: toggled(filters.workloads, workload) })}
              />
            ))}
          </FilterGroup>
          <FilterGroup title={text.filterGroups.source}>
            {(counts?.source ?? []).map(({ source, count: offers }) => (
              <ChoicePill
                key={source}
                label={sourceName(source)}
                count={offers}
                chosen={filters.sources.includes(source)}
                onToggle={() => onChange({ ...filters, sources: toggled(filters.sources, source) })}
              />
            ))}
          </FilterGroup>
        </div>
        <div className="flex flex-wrap items-center justify-between gap-3 border-t px-5 py-3.5">
          <Button variant="secondary" disabled={chosen === 0} onClick={() => onChange(NO_FILTERS)}>
            {text.clearFilters}
          </Button>
          <Button onClick={() => setOpen(false)}>{text.showOffers(shown)}</Button>
        </div>
      </PopoverContent>
    </Popover>
  );
}

function FilterGroup({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div role="group" aria-label={title} className="flex flex-col gap-2.5">
      <p aria-hidden className="text-sm font-semibold text-muted-foreground">
        {title}
      </p>
      <div className="flex flex-wrap gap-2">{children}</div>
    </div>
  );
}

function ChoicePill({ label, count, chosen, onToggle }: { label: string; count: number; chosen: boolean; onToggle: () => void }) {
  return (
    <button
      type="button"
      aria-pressed={chosen}
      disabled={count === 0 && !chosen}
      onClick={onToggle}
      className={cn(
        "inline-flex h-9 items-center gap-1.5 rounded-full px-3.5 text-sm transition-colors",
        FOCUS,
        chosen
          ? "bg-primary pl-2.5 font-semibold text-primary-foreground hover:bg-primary-hover"
          : "bg-secondary font-medium hover:bg-[color-mix(in_oklch,var(--secondary),var(--foreground)_8%)]",
        // Without a fill, a choice that would show no offer reads as not clickable.
        "disabled:cursor-not-allowed disabled:bg-transparent disabled:text-muted-foreground disabled:opacity-55",
      )}
    >
      {chosen && <Check aria-hidden className="size-3.5" strokeWidth={2.6} />}
      {label}{" "}
      <span className="tabular-nums opacity-75">{messages.offers.choiceCount(count)}</span>
    </button>
  );
}
