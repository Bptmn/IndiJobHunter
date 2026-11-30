/** The caps the API's models refuse to go past, known to the interface so it says so before saving. */

// The most keywords saved: `MAX_KEYWORDS`, config/keywords.py.
export const MAX_KEYWORDS = 10;
// The longest keyword: `MAX_KEYWORD_CHARS`, config/keywords.py.
export const MAX_KEYWORD_CHARS = 40;
// The most places (countries or regions) a profile searches: `MAX_COUNTRIES`, config/profile.py.
export const MAX_COUNTRIES = 5;
// The furthest back a run reads a site: `MAX_LOOKBACK_DAYS`, domain/output.py.
export const MAX_LOOKBACK_DAYS = 7;
// How far back a site with nothing read yet is read, unless a run asks for more (the onboarding's
// first run): `DEFAULT_LOOKBACK_DAYS`, domain/output.py.
export const DEFAULT_LOOKBACK_DAYS = 1;
