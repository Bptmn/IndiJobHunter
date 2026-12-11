/**
 * How numbers, dates and offer facts read in the interface's language: rates, budgets, work mode,
 * publication day, amounts in dollars. The words are in the messages (`i18n/`); the formats follow
 * the language's locale. Called while a component renders, so a language switch re-renders them.
 */
import type { Schemas } from "@/api/client";
import { currentLanguage, currentLocale, currentMessages } from "@/i18n";
import type { CriterionId } from "@/i18n/en";
import { placeName, WORLDWIDE } from "@/lib/places";

// One formatter per locale and options: building an `Intl` formatter costs more than using it.
const numberFormats = new Map<string, Intl.NumberFormat>();
const dateFormats = new Map<string, Intl.DateTimeFormat>();

/** A number formatter of the current locale. */
export function numberFormat(options: Intl.NumberFormatOptions = {}): Intl.NumberFormat {
  const key = `${currentLocale()} ${JSON.stringify(options)}`;
  let format = numberFormats.get(key);
  if (!format) numberFormats.set(key, (format = new Intl.NumberFormat(currentLocale(), options)));
  return format;
}

/** A date formatter of the current locale. */
export function dateFormat(options: Intl.DateTimeFormatOptions): Intl.DateTimeFormat {
  const key = `${currentLocale()} ${JSON.stringify(options)}`;
  let format = dateFormats.get(key);
  if (!format) dateFormats.set(key, (format = new Intl.DateTimeFormat(currentLocale(), options)));
  return format;
}

/** An amount in dollars, "$0.48" or "0,48 $", with `digits` decimals. */
export function formatUsd(amount: number, digits = 2): string {
  return numberFormat({
    style: "currency",
    currency: "USD",
    currencyDisplay: "narrowSymbol",
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  }).format(amount);
}

const whole = (amount: number) => numberFormat({ maximumFractionDigits: 0 }).format(amount);

/** "500–700", "600" (both bounds equal), or an open range "≥ 450", "≤ 400"; null without any. */
function range(min: number | null | undefined, max: number | null | undefined): string | null {
  const messages = currentMessages();
  if (min && max) return min === max ? whole(min) : `${whole(min)}–${whole(max)}`;
  if (min) return messages.facts.atLeast(whole(min));
  if (max) return messages.facts.atMost(whole(max));
  return null;
}

/** The short symbol of an ISO 4217 currency ("€", "£", "$", "CHF"); euros without one. */
function currencySymbol(code: string | null | undefined): string {
  try {
    const parts = numberFormat({
      style: "currency",
      currency: code || "EUR",
      currencyDisplay: "narrowSymbol",
    }).formatToParts(0);
    return parts.find((part) => part.type === "currency")?.value ?? code ?? "€";
  } catch {
    return code ?? "€"; // a code Intl does not know
  }
}

type Pay = { text: string | null; label: string };

/**
 * "650 €/day", "600–700 £/day", "≤ 400 €/day", an hourly rate "45 €/h" when the offer states no
 * daily one, a monthly pay with what it pays a day "2,500 $/month, ≈ 125 $/day", or the
 * fixed-price budget "Fixed price 4,000 €" or "Fixed price 1,500 $" (text null when not stated),
 * with the name of what it is: a daily rate, an hourly rate, a monthly pay or a fixed price.
 */
export function formatPay(offer: {
  daily_rate_min?: number | null;
  daily_rate_max?: number | null;
  daily_rate_currency?: string | null;
  hourly_rate_min?: number | null;
  hourly_rate_max?: number | null;
  hourly_rate_currency?: string | null;
  monthly_pay_min?: number | null;
  monthly_pay_max?: number | null;
  monthly_pay_currency?: string | null;
  monthly_pay_per_day_min?: number | null;
  monthly_pay_per_day_max?: number | null;
  budget_min?: number | null;
  budget_max?: number | null;
  budget_currency?: string | null;
}): Pay {
  const messages = currentMessages();
  const labels = messages.facts.labels;
  const rate = range(offer.daily_rate_min, offer.daily_rate_max);
  if (rate) {
    const currency = currencySymbol(offer.daily_rate_currency);
    return { text: messages.facts.dailyRate(rate, currency), label: labels.dailyRate };
  }
  const hourly = range(offer.hourly_rate_min, offer.hourly_rate_max);
  if (hourly) return { text: messages.facts.hourlyRate(hourly, currencySymbol(offer.hourly_rate_currency)), label: labels.hourlyRate };
  const monthly = range(offer.monthly_pay_min, offer.monthly_pay_max);
  if (monthly) {
    const currency = currencySymbol(offer.monthly_pay_currency);
    // What it pays a day, the figure the minimum daily rate reads; the API gives none for a salary.
    // An open bound keeps its mark on the monthly pay only: "≤ 9,000 €/month, ≈ 450 €/day".
    const dayMin = offer.monthly_pay_per_day_min;
    const dayMax = offer.monthly_pay_per_day_max;
    const oneDay = dayMin || dayMax;
    const perDay = dayMin && dayMax ? range(dayMin, dayMax) : oneDay ? whole(oneDay) : null;
    const text = perDay ? messages.facts.monthlyPayAndRate(monthly, perDay, currency) : messages.facts.monthlyPay(monthly, currency);
    return { text, label: labels.monthlyPay };
  }
  const budget = range(offer.budget_min, offer.budget_max);
  if (budget) return { text: messages.facts.fixedPrice(budget, currencySymbol(offer.budget_currency)), label: labels.fixedPrice };
  return { text: null, label: labels.dailyRate };
}

/**
 * The work a fixed-price offer's estimate counts and what its price pays a day over the fewest
 * days ("15–30 days of work, ≈ 180 $/day"), or null when it counts none. A single figure is both
 * bounds, as the filter reads it, and the days keep a decimal, so the rate shown is the one the
 * filter compared.
 */
export function formatEffort(
  effort: Schemas["EffortEstimate"] | null | undefined,
  budgetMax: number | null | undefined,
  budgetCurrency: string | null | undefined,
): string | null {
  const counts = [effort?.effort_days_min, effort?.effort_days_max].filter((count): count is number => !!count);
  if (counts.length === 0) return null;
  const facts = currentMessages().facts;
  const fewest = Math.min(...counts);
  const most = Math.max(...counts);
  const day = (count: number) => numberFormat({ maximumFractionDigits: 1 }).format(count);
  const days = fewest === most ? day(fewest) : `${day(fewest)}–${day(most)}`;
  if (!budgetMax) return facts.effortDays(days);
  return facts.effortDaysAndRate(days, whole(budgetMax / fewest), currencySymbol(budgetCurrency));
}

/** The work mode, with the regions a remote offer limits candidates to ("Full remote from: Spain"). */
export function formatWorkMode(policy: Schemas["RemotePolicy"] | null | undefined, remoteRegions: string[] = []): string | null {
  const messages = currentMessages();
  switch (policy) {
    case "full_remote": {
      // The world is no limit to show.
      const regions = remoteRegions.filter((region) => region !== WORLDWIDE);
      return regions.length > 0 ? messages.facts.fullRemoteFrom(regions.map(placeName).join(", ")) : messages.facts.fullRemote;
    }
    case "hybrid":
      return messages.facts.hybrid;
    case "onsite":
      return messages.facts.onsite;
    default:
      return null;
  }
}

/** A UTC offset in hours: "UTC", "UTC+3", "UTC−5", "UTC+5:30". */
export function formatUtcOffset(offset: number): string {
  if (offset === 0) return "UTC";
  const hours = Math.trunc(Math.abs(offset));
  const minutes = Math.round((Math.abs(offset) - hours) * 60);
  return `UTC${offset < 0 ? "\u2212" : "+"}${hours}${minutes ? `:${String(minutes).padStart(2, "0")}` : ""}`;
}

/** The working hours an offer requires ("UTC−8 to UTC−5 hours", "4 h overlap with UTC−5"), or null. */
export function formatTimeZone(requirement: Schemas["TimeZoneRequirement"] | null | undefined): string | null {
  if (!requirement) return null;
  const texts = currentMessages().facts;
  const low = formatUtcOffset(requirement.utc_offset_min);
  const zones = requirement.utc_offset_max === requirement.utc_offset_min ? low : texts.zoneRange(low, formatUtcOffset(requirement.utc_offset_max));
  const overlap = requirement.overlap_hours;
  return overlap ? texts.timeZoneOverlap(zones, numberFormat().format(overlap)) : texts.timeZone(zones);
}

/** The requirements of the profile an offer does not state ("Not stated: contract and duration"), or null. */
export function formatUnconfirmed(requirements: Schemas["InboxOffer"]["unconfirmed_requirements"] = []): string | null {
  if (requirements.length === 0) return null;
  const texts = currentMessages().facts.unconfirmed;
  return texts.notStated(new Intl.ListFormat(currentLocale(), { type: "conjunction" }).format(requirements.map((requirement) => texts.names[requirement])));
}

/** How long a mission lasts: in the site's or the offer's own words ("1 to 3 months") when the
 * offer is written in the interface's language, else its longest figure in that language ("6
 * months" for "6 mois", "3 weeks" under a month, "3 days" under a week), else its bucket ("2 to 6 months"), or null. The
 * bucket is what the filters use. */
export function formatDuration(
  offer: Pick<Schemas["InboxOffer"], "duration" | "duration_months" | "mission_duration" | "language">,
): string | null {
  const stated = offer.duration?.trim();
  const sameLanguage = !offer.language || offer.language.toLowerCase() === currentLanguage();
  if (stated && sameLanguage) return stated;
  const months = offer.duration_months;
  if (months != null && months > 0) {
    if (months < 1) {
      // Under a week in days ("3 days"), else in weeks ("3 weeks"), never longer than stated.
      const days = Math.max(1, Math.round((months * 365) / 12));
      if (days < 7) return numberFormat({ style: "unit", unit: "day", unitDisplay: "long" }).format(days);
      return numberFormat({ style: "unit", unit: "week", unitDisplay: "long" }).format(Math.round(days / 7));
    }
    return numberFormat({ style: "unit", unit: "month", unitDisplay: "long", maximumFractionDigits: 1 }).format(months);
  }
  if (stated) return stated;
  return offer.mission_duration ? currentMessages().offers.durations[offer.mission_duration] : null;
}

/** "today", "yesterday" or "22 Oct" ("aujourd’hui", "hier" or "22 oct." in French). */
export function formatDay(iso: string, now: Date = new Date()): string {
  const messages = currentMessages();
  const date = new Date(iso);
  const days = Math.round(
    (new Date(now.toDateString()).getTime() - new Date(date.toDateString()).getTime()) / 86_400_000,
  );
  if (days === 0) return messages.facts.today;
  if (days === 1) return messages.facts.yesterday;
  return dateFormat({ day: "numeric", month: "short" }).format(date);
}

export function formatTime(iso: string): string {
  return dateFormat({ hour: "2-digit", minute: "2-digit" }).format(new Date(iso));
}

/** A scoring criterion's name. */
export function formatCriterion(id: string): string {
  return currentMessages().criteria[id as CriterionId];
}

/** A duration: "45 s", "3 min 20 s", "12 min", "1 h 05"; the units read the same in both languages. */
export function formatSeconds(seconds: number): string {
  if (seconds < 60) return `${seconds} s`;
  const minutes = Math.floor(seconds / 60);
  if (minutes < 10) return seconds % 60 ? `${minutes} min ${seconds % 60} s` : `${minutes} min`;
  if (minutes < 60) return `${minutes} min`;
  return `${Math.floor(minutes / 60)} h ${String(minutes % 60).padStart(2, "0")}`;
}
