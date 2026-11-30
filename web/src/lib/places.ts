/**
 * Countries and regions as the API stores them: ISO 3166-1 alpha-2 codes ("FR"), and the UN M49
 * codes of Europe ("150") and the world ("001"), each standing for its countries
 * (`src/indijobhunter/domain/places.py`, whose list this one repeats). The countries' names come
 * from the browser, in the interface's language; the two regions' are in the messages, as not every
 * browser names them.
 */
import { currentLocale, currentMessages } from "@/i18n";

export const WORLDWIDE = "001";
const EUROPE = "150";

type PlaceOption = { code: string; name: string };

const COUNTRY_CODES = [
  "AD", "AE", "AF", "AG", "AI", "AL", "AM", "AO", "AQ", "AR", "AS", "AT", "AU", "AW", "AX", "AZ", "BA", "BB", "BD", "BE", "BF", "BG", "BH",
  "BI", "BJ", "BL", "BM", "BN", "BO", "BQ", "BR", "BS", "BT", "BV", "BW", "BY", "BZ", "CA", "CC", "CD", "CF", "CG", "CH", "CI", "CK", "CL",
  "CM", "CN", "CO", "CR", "CU", "CV", "CW", "CX", "CY", "CZ", "DE", "DJ", "DK", "DM", "DO", "DZ", "EC", "EE", "EG", "EH", "ER", "ES", "ET",
  "FI", "FJ", "FK", "FM", "FO", "FR", "GA", "GB", "GD", "GE", "GF", "GG", "GH", "GI", "GL", "GM", "GN", "GP", "GQ", "GR", "GS", "GT", "GU",
  "GW", "GY", "HK", "HM", "HN", "HR", "HT", "HU", "ID", "IE", "IL", "IM", "IN", "IO", "IQ", "IR", "IS", "IT", "JE", "JM", "JO", "JP", "KE",
  "KG", "KH", "KI", "KM", "KN", "KP", "KR", "KW", "KY", "KZ", "LA", "LB", "LC", "LI", "LK", "LR", "LS", "LT", "LU", "LV", "LY", "MA", "MC",
  "MD", "ME", "MF", "MG", "MH", "MK", "ML", "MM", "MN", "MO", "MP", "MQ", "MR", "MS", "MT", "MU", "MV", "MW", "MX", "MY", "MZ", "NA", "NC",
  "NE", "NF", "NG", "NI", "NL", "NO", "NP", "NR", "NU", "NZ", "OM", "PA", "PE", "PF", "PG", "PH", "PK", "PL", "PM", "PN", "PR", "PS", "PT",
  "PW", "PY", "QA", "RE", "RO", "RS", "RU", "RW", "SA", "SB", "SC", "SD", "SE", "SG", "SH", "SI", "SJ", "SK", "SL", "SM", "SN", "SO", "SR",
  "SS", "ST", "SV", "SX", "SY", "SZ", "TC", "TD", "TF", "TG", "TH", "TJ", "TK", "TL", "TM", "TN", "TO", "TR", "TT", "TV", "TW", "TZ", "UA",
  "UG", "UM", "US", "UY", "UZ", "VA", "VC", "VE", "VG", "VI", "VN", "VU", "WF", "WS", "XK", "YE", "YT", "ZA", "ZM", "ZW",] as const;

const displayNames = new Map<string, Intl.DisplayNames>();
// The places sorted by name, once per locale: sorting some 250 names at each render costs.
const sortedPlaces = new Map<string, readonly PlaceOption[]>();

// Lower case without accents, so "eta" finds "États-Unis".
function foldForSearch(text: string): string {
  return text.normalize("NFD").replace(/\p{Diacritic}/gu, "").toLowerCase().trim();
}

/** The name of a place code in the interface's language ("FR" -> "France", "150" -> "Europe"). */
export function placeName(code: string): string {
  if (code === EUROPE) return currentMessages().places.europe;
  if (code === WORLDWIDE) return currentMessages().places.world;
  const locale = currentLocale();
  let names = displayNames.get(locale);
  if (!names) displayNames.set(locale, (names = new Intl.DisplayNames([locale], { type: "region", fallback: "code" })));
  return names.of(code) ?? code;
}

/** Every place the user can choose, named in the interface's language: Europe and the world first,
 * then the countries in alphabetical order. */
export function placeOptions(): readonly PlaceOption[] {
  const locale = currentLocale();
  let places = sortedPlaces.get(locale);
  if (!places) {
    const countries = COUNTRY_CODES.map((code) => ({ code, name: placeName(code) })).sort((a, b) => a.name.localeCompare(b.name, locale));
    places = [{ code: EUROPE, name: placeName(EUROPE) }, { code: WORLDWIDE, name: placeName(WORLDWIDE) }, ...countries];
    sortedPlaces.set(locale, places);
  }
  return places;
}

/** The countries alone, never a region, named in the interface's language in alphabetical order:
 * where one lives. */
export function countryOptions(): PlaceOption[] {
  return placeOptions().filter((option) => option.code !== EUROPE && option.code !== WORLDWIDE);
}

/** The places whose name matches what the user typed, those that start with it first. */
export function matchingPlaces(options: readonly PlaceOption[], typed: string): readonly PlaceOption[] {
  const query = foldForSearch(typed);
  if (!query) return options;
  const starting = options.filter((option) => foldForSearch(option.name).startsWith(query) || option.code.toLowerCase() === query);
  const containing = options.filter((option) => !starting.includes(option) && foldForSearch(option.name).includes(query));
  return [...starting, ...containing];
}

/** The country of the browser's language ("fr-BE" -> "BE", "fr" -> "FR"), when it is one of the codes. */
export function browserCountry(languages: readonly string[] = navigator.languages): string | null {
  for (const language of languages) {
    try {
      const region = new Intl.Locale(language).maximize().region;
      if (region && (COUNTRY_CODES as readonly string[]).includes(region)) return region;
    } catch {
      // Not a valid language tag: try the next one.
    }
  }
  return null;
}
