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
// The longest draft of an application: `MAX_DRAFT_CHARS`, analysis/application_draft.py.
export const MAX_DRAFT_CHARS = 5000;
// The longest note the user gives the AI for one draft: `MAX_DRAFT_NOTE_CHARS`, same file.
export const MAX_DRAFT_NOTE_CHARS = 500;
// The longest note the user gives the AI for one CV: `MAX_CV_NOTE_CHARS`, analysis/cv_tailoring.py.
export const MAX_CV_NOTE_CHARS = 500;
// The longest search of the inbox: `MAX_SEARCH_CHARS`, reporting/inbox.py.
export const MAX_SEARCH_CHARS = 200;
