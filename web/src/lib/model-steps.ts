/** The LLM steps whose model the Settings page sets: those of a run in their order, then those
 * outside it (`REQUIRED_STEPS`, src/indijobhunter/config/settings.py). */
export const MODEL_STEPS = ["triage_summary", "relevance", "extract", "effort", "score", "search_keywords", "profile_import", "application_draft", "cv_tailoring"];
