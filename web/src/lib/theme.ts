/**
 * Light or dark theme: follows the system unless the user picked one. The choice is a per-browser
 * convenience kept in localStorage; `public/page-init.js` applies it before the first paint, and
 * `followSystemTheme`, started once with the app, follows the system's changes on every page.
 */
import { useState } from "react";

export type ThemePreference = "system" | "light" | "dark";

export const THEME_PREFERENCES: ThemePreference[] = ["system", "light", "dark"];

const STORAGE_KEY = "indijobhunter.theme";
const DARK_QUERY = "(prefers-color-scheme: dark)";

// A choice the browser's storage refused to keep (storage blocked): it holds until the page is
// reloaded, and the system's switches leave it as it is meanwhile.
let unsavedPreference: ThemePreference | null = null;

function readThemePreference(): ThemePreference {
  if (unsavedPreference) return unsavedPreference;
  try {
    const stored = localStorage.getItem(STORAGE_KEY);
    return stored === "light" || stored === "dark" ? stored : "system";
  } catch {
    return "system"; // storage blocked: follow the system
  }
}

function applyTheme(preference: ThemePreference): void {
  const dark =
    preference === "dark" || (preference === "system" && window.matchMedia(DARK_QUERY).matches);
  document.documentElement.classList.toggle("dark", dark);
}

/**
 * Follows the system's theme while the preference is "system", whatever page is open (the system
 * can switch at dusk). Called once, before the app renders; returns how to stop following it.
 */
export function followSystemTheme(): () => void {
  const query = window.matchMedia(DARK_QUERY);
  const followSystem = () => {
    if (readThemePreference() === "system") applyTheme("system");
  };
  query.addEventListener("change", followSystem);
  return () => query.removeEventListener("change", followSystem);
}

export function useThemePreference(): [ThemePreference, (preference: ThemePreference) => void] {
  const [preference, setPreference] = useState<ThemePreference>(readThemePreference);

  const choosePreference = (next: ThemePreference) => {
    try {
      localStorage.setItem(STORAGE_KEY, next);
      unsavedPreference = null;
    } catch {
      unsavedPreference = next; // storage blocked: kept in this page until it is reloaded
    }
    applyTheme(next);
    setPreference(next);
  };

  return [preference, choosePreference];
}
