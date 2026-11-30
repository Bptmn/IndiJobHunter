/**
 * The search criteria, in three sections: the missions (what the user wants and avoids, in their
 * own words, and the durations they accept; the title words that set an offer aside are on the
 * keywords page), the pay (the minimums, for freelance work only) and where they work (work modes,
 * the area around their home for hybrid or onsite work, the countries searched, the country they
 * live in and time zones). A change goes to `onChange` by
 * the field's path; `field` tells each field its problems and where its save stands.
 */
import { ChevronDown } from "lucide-react";

import type { Schemas } from "@/api/client";
import { CostNote } from "@/components/cost-note";
import { CountriesInput } from "@/pages/criteria/countries-input";
import { HomeAreaInput } from "@/pages/criteria/home-area-input";
import { Field, FormSection, NumberInput, fieldClasses, type FieldSave } from "@/components/form";
import { LookingForFields } from "@/pages/criteria/looking-for-fields";
import { useMessages } from "@/i18n";
import { MAX_COUNTRIES } from "@/lib/caps";
import { formatUtcOffset, formatWorkMode } from "@/lib/format";
import { acceptsWorkOnSite } from "@/lib/home-area";
import { countryOptions } from "@/lib/places";
import { cn } from "@/lib/utils";

type Profile = Schemas["Profile"];

type SectionProps = {
  profile: Profile;
  onChange: (path: string, value: unknown) => void;
  field: (path: string) => { errors: string[]; save?: FieldSave };
};

// The modes a profile can accept; an offer that states none is always kept.
const ACCEPTABLE_WORK_MODES: Schemas["RemotePolicy"][] = ["full_remote", "hybrid", "onsite"];
// The UTC offsets of the world's time zones, west to east (`TimeZoneRange` in the API).
const UTC_OFFSETS = Array.from({ length: 27 }, (_, index) => index - 12);
const ANY = "any";
// The mission durations, shortest first.
const MISSION_DURATIONS: Schemas["MissionDuration"][] = ["short", "intermediate", "long"];

export function MissionsSection({ profile, onChange, field, guessed = false }: SectionProps & { guessed?: boolean }) {
  const messages = useMessages();
  const text = messages.search;
  const durations = field("durations");
  const accepted = profile.durations ?? MISSION_DURATIONS;
  return (
    <FormSection title={text.missionsTitle} description={text.missionsDescription}>
      <LookingForFields lookingFor={profile.looking_for ?? ""} avoid={profile.avoid ?? ""} guessed={guessed} field={field} onChange={onChange} />
      <Field id="durations" label={text.durations} hint={text.durationsHint} errors={durations.errors} save={durations.save}>
        <div id="durations" role="group" aria-label={text.durations} aria-describedby="durations-hint" className="inline-flex flex-wrap gap-1 self-start rounded-[26px] bg-muted p-1">
          {MISSION_DURATIONS.map((duration) => {
            const isAccepted = accepted.includes(duration);
            return (
              <button
                key={duration}
                type="button"
                aria-pressed={isAccepted}
                onClick={() => onChange("durations", isAccepted ? accepted.filter((other) => other !== duration) : MISSION_DURATIONS.filter((other) => other === duration || accepted.includes(other)))}
                className={cn(
                  "h-10 rounded-full px-4 font-semibold transition-colors outline-none focus-visible:ring-3 focus-visible:ring-ring/50",
                  isAccepted ? "bg-primary text-primary-foreground" : "hover:bg-accent",
                )}
              >
                {messages.offers.durations[duration]}
              </button>
            );
          })}
        </div>
      </Field>
    </FormSection>
  );
}

/** The rate and budget minimums, which only mean something for freelance work: none otherwise. */
export function PaySection({ profile, onChange, field }: SectionProps) {
  const messages = useMessages();
  const text = messages.search;
  // The contract types are not edited here (freelance, the product's positioning).
  if (!profile.contract_types.includes("freelance")) return null;
  const rate = field("min_daily_rate");
  const budget = field("min_project_budget");
  return (
    <FormSection title={text.payTitle} description={text.payDescription}>
      <Field id="min-daily-rate" label={text.minDailyRate} hint={text.minDailyRateHint} errors={rate.errors} save={rate.save}>
        <NumberInput
          id="min-daily-rate"
          hasHint
          unit={text.dailyRateUnit}
          value={profile.min_daily_rate}
          invalid={rate.errors.length > 0}
          onChange={(value) => onChange("min_daily_rate", value)}
        />
      </Field>
      <Field id="min-project-budget" label={text.minProjectBudget} hint={text.minProjectBudgetHint} errors={budget.errors} save={budget.save}>
        <NumberInput
          id="min-project-budget"
          hasHint
          unit={text.budgetUnit}
          value={profile.min_project_budget}
          invalid={budget.errors.length > 0}
          onChange={(value) => onChange("min_project_budget", value)}
        />
      </Field>
    </FormSection>
  );
}

export function WorkModeSection({ profile, onChange, field }: SectionProps) {
  const messages = useMessages();
  const text = messages.workMode;
  const workMode = profile.work_mode;
  const accepted = field("work_mode.accepted");
  const countries = field("work_mode.countries");
  const homeArea = field("work_mode.home_area");
  const residence = field("work_mode.residence_country");
  const timeZones = field("work_mode.time_zones");
  const remote = workMode.accepted.includes("full_remote");
  return (
    <FormSection title={text.title} description={text.description}>
      <Field id="work-modes" label={text.accepted} hint={text.acceptedHint} errors={accepted.errors} save={accepted.save}>
        {/* A group is not labelled by a <label>: it names itself. */}
        <div id="work-modes" role="group" aria-label={text.accepted} aria-describedby="work-modes-hint" className="inline-flex flex-wrap gap-1 self-start rounded-[26px] bg-muted p-1">
          {ACCEPTABLE_WORK_MODES.map((mode) => {
            const isAccepted = workMode.accepted.includes(mode);
            return (
              <button
                key={mode}
                type="button"
                aria-pressed={isAccepted}
                onClick={() =>
                  onChange("work_mode.accepted", isAccepted ? workMode.accepted.filter((other) => other !== mode) : [...workMode.accepted, mode])
                }
                className={cn(
                  "h-10 rounded-full px-4 font-semibold transition-colors outline-none focus-visible:ring-3 focus-visible:ring-ring/50",
                  isAccepted ? "bg-primary text-primary-foreground" : "hover:bg-accent",
                )}
              >
                {formatWorkMode(mode)}
              </button>
            );
          })}
        </div>
      </Field>
      {acceptsWorkOnSite(workMode.accepted) && (
        <Field id="home-area" label={text.homeArea} hint={remote ? text.homeAreaHint : `${text.homeAreaHint} ${text.homeAreaOnly}`} errors={homeArea.errors} save={homeArea.save}>
          <HomeAreaInput id="home-area" invalid={homeArea.errors.length > 0} value={workMode.home_area} onChange={(value) => onChange("work_mode.home_area", value)} />
        </Field>
      )}
      {remote && <RemoteFields {...{ workMode, onChange, countries, residence, timeZones }} />}
    </FormSection>
  );
}

/** What serves remote work alone: the countries searched, the country the user lives in and the
 * time zones they can work in. Without full remote, the home area's country is searched and
 * nothing else is checked, so the fields are not shown (what they hold is kept for later). */
function RemoteFields({
  workMode,
  onChange,
  countries,
  residence,
  timeZones,
}: {
  workMode: Profile["work_mode"];
  onChange: SectionProps["onChange"];
  countries: ReturnType<SectionProps["field"]>;
  residence: ReturnType<SectionProps["field"]>;
  timeZones: ReturnType<SectionProps["field"]>;
}) {
  const messages = useMessages();
  const text = messages.workMode;
  const range = workMode.time_zones ?? null;
  // Named in the interface's language, which the messages follow.
  const countryChoices = countryOptions().map((option) => ({ value: option.code, label: option.name }));
  return (
    <>
      <Field id="countries" label={text.countries} hint={text.countriesHint} errors={countries.errors} save={countries.save}>
        <CountriesInput
          id="countries"
          hasHint
          values={workMode.countries}
          max={MAX_COUNTRIES}
          full={text.countriesMax(MAX_COUNTRIES)}
          invalid={countries.errors.length > 0}
          onChange={(values) => onChange("work_mode.countries", values)}
        />
        <CostNote text={messages.costNote.countries} />
      </Field>
      <Field id="residence-country" label={text.residence} hint={text.residenceHint} errors={residence.errors} save={residence.save}>
        <PlainSelect
          id="residence-country"
          describedBy="residence-country-hint"
          invalid={residence.errors.length > 0}
          value={workMode.residence_country}
          options={countryChoices}
          onChange={(value) => onChange("work_mode.residence_country", value)}
        />
      </Field>
      <Field id="time-zones-from" label={text.timeZones} hint={text.timeZonesHint} errors={timeZones.errors} save={timeZones.save}>
        <div className="flex flex-wrap items-center gap-3">
          <PlainSelect
            id="time-zones-from"
            label={text.timeZonesFrom}
            describedBy="time-zones-from-hint"
            value={range ? String(range.from_utc_offset) : ANY}
            options={[{ value: ANY, label: text.timeZonesAny }, ...UTC_OFFSETS.map((offset) => ({ value: String(offset), label: formatUtcOffset(offset) }))]}
            onChange={(value) => {
              if (value === ANY) return onChange("work_mode.time_zones", null);
              const from = Number(value);
              onChange("work_mode.time_zones", { from_utc_offset: from, to_utc_offset: Math.max(from, range?.to_utc_offset ?? from) });
            }}
          />
          {range && (
            <>
              <span className="text-muted-foreground">{text.timeZonesTo}</span>
              <PlainSelect
                id="time-zones-to"
                label={text.timeZonesToLabel}
                describedBy="time-zones-from-hint"
                value={String(range.to_utc_offset)}
                options={UTC_OFFSETS.filter((offset) => offset >= range.from_utc_offset).map((offset) => ({ value: String(offset), label: formatUtcOffset(offset) }))}
                onChange={(value) => onChange("work_mode.time_zones", { ...range, to_utc_offset: Number(value) })}
              />
            </>
          )}
        </div>
      </Field>
    </>
  );
}

/** One choice in a list: a UTC offset, or the country the user lives in. `label` names it when no
 * <label> does (the second time-zone list). */
function PlainSelect({
  id,
  label,
  describedBy,
  invalid,
  value,
  options,
  onChange,
}: {
  id: string;
  label?: string;
  describedBy: string;
  invalid?: boolean;
  value: string;
  options: { value: string; label: string }[];
  onChange: (value: string) => void;
}) {
  return (
    // Never wider than its column: a country's long name would push a phone's page sideways.
    <div className="relative max-w-full self-start">
      <select
        id={id}
        aria-label={label}
        aria-describedby={describedBy}
        aria-invalid={invalid || undefined}
        value={value}
        onChange={(event) => onChange(event.target.value)}
        className={cn(fieldClasses, "h-12 w-auto max-w-full min-w-36 appearance-none truncate pr-11 font-semibold tabular-nums")}
      >
        {options.map((option) => (
          <option key={option.value} value={option.value}>
            {option.label}
          </option>
        ))}
      </select>
      <ChevronDown aria-hidden className="pointer-events-none absolute top-1/2 right-4 size-4 -translate-y-1/2 text-muted-foreground" />
    </div>
  );
}
