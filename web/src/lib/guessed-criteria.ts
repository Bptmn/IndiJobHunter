/**
 * Whether what the user looks for and avoids was guessed from their LinkedIn profile on the
 * onboarding's first step: the second step, the Search criteria, then says so beside the fields,
 * for the user to rewrite them. Kept for the browser tab, through the steps back and forth, and
 * forgotten once the onboarding ends; a browser that keeps nothing only loses the note.
 */
const KEY = "indijobhunter.criteria-guessed";

export function rememberCriteriaGuessed(guessed: boolean): void {
  try {
    if (guessed) sessionStorage.setItem(KEY, "1");
    else sessionStorage.removeItem(KEY);
  } catch {
    // Storage refused (a private window): the note is not shown.
  }
}

export function criteriaGuessed(): boolean {
  try {
    return sessionStorage.getItem(KEY) === "1";
  } catch {
    return false;
  }
}
