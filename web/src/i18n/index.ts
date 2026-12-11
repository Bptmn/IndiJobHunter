/**
 * The language of the interface and its texts: English by default, French as an option
 * (docs/decisions.md, "English by default, French as an option").
 *
 * Components read their texts with `useMessages()`, which re-renders them when the language
 * changes. The choice is saved with the settings (`useLanguageSync` in `lib/language.ts`
 * keeps the two in step); the browser keeps a copy, so the sign-in page has it too, and
 * `public/page-init.js` sets `<html lang>` from it before the first paint.
 */
import { useSyncExternalStore } from "react";

import { en, type Messages } from "./en";
import { fr } from "./fr";

export type { Messages };
export type Language = "en" | "fr";

export const LANGUAGES: Language[] = ["en", "fr"];

/** Each language's name in itself, the same whatever language the interface is in. */
export const LANGUAGE_NAMES: Record<Language, string> = { en: "English", fr: "Français" };

const MESSAGES: Record<Language, Messages> = { en, fr };

// The locale of dates and numbers: a European English (day before month, 24-hour clock).
const LOCALES: Record<Language, string> = { en: "en-GB", fr: "fr-FR" };

const STORAGE_KEY = "indijobhunter.language";

function isLanguage(value: unknown): value is Language {
  return value === "en" || value === "fr";
}

function readStoredLanguage(): Language {
  try {
    const stored = localStorage.getItem(STORAGE_KEY);
    return isLanguage(stored) ? stored : "en";
  } catch {
    return "en"; // storage blocked: the default
  }
}

let current: Language = readStoredLanguage();
const listeners = new Set<() => void>();

/** Switch the interface to `language`, kept in this browser. */
export function setLanguage(language: Language): void {
  try {
    localStorage.setItem(STORAGE_KEY, language);
  } catch {
    // storage blocked: the choice lasts until the page is reloaded
  }
  document.documentElement.lang = language;
  if (language === current) return;
  current = language;
  listeners.forEach((listener) => listener());
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

const readLanguage = () => current;

export function useLanguage(): Language {
  return useSyncExternalStore(subscribe, readLanguage, readLanguage);
}

/** The texts of the current language; the component re-renders when it changes. */
export function useMessages(): Messages {
  return MESSAGES[useLanguage()];
}

/** The texts of the current language, for the helpers called while a component renders. */
export function currentMessages(): Messages {
  return MESSAGES[current];
}

/** The locale of dates and numbers ("en-GB", "fr-FR"), for `Intl`. */
export function currentLocale(): string {
  return LOCALES[current];
}

/** The interface's language, for the helpers called while a component renders. */
export function currentLanguage(): Language {
  return current;
}
