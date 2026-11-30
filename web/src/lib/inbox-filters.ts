/**
 * The inbox's filters and order, kept in the address: a publication period (one choice), and work
 * modes, countries, contracts, ways of pay, durations and sources (any of their choices; an offer
 * matches one of them); then the order, best score first or by duration. The API filters the offers
 * and counts every choice (`GET /offers`); this module only reads and writes the choices. Every
 * offer but an application is deleted 30 days after its publication and archived before (the user's
 * preference, 15 days at most), so "30d" matters in the archive and for applications only.
 */
import type { Schemas } from "@/api/client";

export type WorkMode = Schemas["RemotePolicy"];
export const PUBLICATION_PERIODS = ["24h", "7d", "30d"] as const;
type PublicationPeriod = (typeof PUBLICATION_PERIODS)[number];
export const WORK_MODE_CHOICES: readonly WorkMode[] = ["full_remote", "hybrid", "onsite", "unknown"];
export const CONTRACT_CHOICES = ["freelance", "permanent", "unknown"] as const;
type ContractChoice = (typeof CONTRACT_CHOICES)[number];
/** A daily or hourly rate, a fixed price, or neither stated. */
export const PAY_CHOICES = ["rate", "fixed_price", "unknown"] as const;
type PayChoice = (typeof PAY_CHOICES)[number];
/** How long a mission lasts, or not stated. */
export const DURATION_CHOICES = ["short", "intermediate", "long", "unknown"] as const;
type DurationChoice = (typeof DURATION_CHOICES)[number];
/** Best score first, or by duration, shortest or longest first. */
export const INBOX_SORTS = ["score", "shortest", "longest"] as const;
export type InboxSort = (typeof INBOX_SORTS)[number];
/** The country choice of the offers that name no country, as the API calls it. */
export const NO_COUNTRY = "unknown";

export type InboxFilters = {
  period: PublicationPeriod | null;
  workModes: WorkMode[];
  countries: string[];
  contracts: ContractChoice[];
  pay: PayChoice[];
  durations: DurationChoice[];
  sources: string[];
};

export const NO_FILTERS: InboxFilters = { period: null, workModes: [], countries: [], contracts: [], pay: [], durations: [], sources: [] };

// The address's names, short as the other inbox parameters (status, offer).
const PARAMS = {
  period: "period",
  workModes: "mode",
  countries: "country",
  contracts: "contract",
  pay: "pay",
  durations: "duration",
  sources: "source",
} as const;
const SORT_PARAM = "sort";
// A source's registered name, as the API calls it.
const SOURCE_CHOICE = /^[a-z0-9_-]+$/;
// A country code, a region an offer names instead ("150" Europe, "001" the world), or none.
const COUNTRY_CHOICE = /^(?:[A-Z]{2}|\d{3}|unknown)$/;

function allOf<T extends string>(params: URLSearchParams, name: string, accepts: (value: string) => boolean): T[] {
  return [...new Set(params.getAll(name).filter(accepts))] as T[];
}

/** The filters of the address; a value the API would refuse is left out. */
export function readFilters(params: URLSearchParams): InboxFilters {
  const period = params.get(PARAMS.period);
  return {
    period: PUBLICATION_PERIODS.includes(period as PublicationPeriod) ? (period as PublicationPeriod) : null,
    workModes: allOf<WorkMode>(params, PARAMS.workModes, (value) => WORK_MODE_CHOICES.includes(value as WorkMode)),
    countries: allOf<string>(params, PARAMS.countries, (value) => COUNTRY_CHOICE.test(value)),
    contracts: allOf<ContractChoice>(params, PARAMS.contracts, (value) => CONTRACT_CHOICES.includes(value as ContractChoice)),
    pay: allOf<PayChoice>(params, PARAMS.pay, (value) => PAY_CHOICES.includes(value as PayChoice)),
    durations: allOf<DurationChoice>(params, PARAMS.durations, (value) => DURATION_CHOICES.includes(value as DurationChoice)),
    sources: allOf<string>(params, PARAMS.sources, (value) => SOURCE_CHOICE.test(value)),
  };
}

/** The address with these filters in place of its own. */
export function writeFilters(params: URLSearchParams, filters: InboxFilters): URLSearchParams {
  const updated = new URLSearchParams(params);
  for (const name of Object.values(PARAMS)) updated.delete(name);
  if (filters.period) updated.set(PARAMS.period, filters.period);
  for (const mode of filters.workModes) updated.append(PARAMS.workModes, mode);
  for (const country of filters.countries) updated.append(PARAMS.countries, country);
  for (const contract of filters.contracts) updated.append(PARAMS.contracts, contract);
  for (const pay of filters.pay) updated.append(PARAMS.pay, pay);
  for (const duration of filters.durations) updated.append(PARAMS.durations, duration);
  for (const source of filters.sources) updated.append(PARAMS.sources, source);
  return updated;
}

/** How many choices are made, the period included. */
export function chosenCount(filters: InboxFilters): number {
  return (
    (filters.period ? 1 : 0) +
    filters.workModes.length +
    filters.countries.length +
    filters.contracts.length +
    filters.pay.length +
    filters.durations.length +
    filters.sources.length
  );
}

/** The order of the address; best score first when it names none the API knows. */
export function readSort(params: URLSearchParams): InboxSort {
  const sort = params.get(SORT_PARAM);
  return INBOX_SORTS.includes(sort as InboxSort) ? (sort as InboxSort) : "score";
}

/** The address with this order; the default, best score first, is left out. */
export function writeSort(params: URLSearchParams, sort: InboxSort): URLSearchParams {
  const updated = new URLSearchParams(params);
  if (sort === "score") updated.delete(SORT_PARAM);
  else updated.set(SORT_PARAM, sort);
  return updated;
}

/** The list with the value added, or taken out when it is there. */
export function toggled<T>(list: readonly T[], value: T): T[] {
  return list.includes(value) ? list.filter((item) => item !== value) : [...list, value];
}
