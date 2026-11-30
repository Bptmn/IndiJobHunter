/**
 * The language of the interface and the one saved with the settings, kept in step
 * (docs/decisions.md, "English by default, French as an option").
 *
 * The saved choice wins: signing in on a new device switches to it. Until the user has chosen,
 * the saved one is this browser's, which the sign-in page may have set.
 */
import { useEffect } from "react";

import { setLanguage, useLanguage, type Language } from "@/i18n";
import { useUser, useSaveLanguage } from "@/lib/queries";

/** Once the user is loaded: switch to their language, or save this browser's as theirs. */
export function useLanguageSync(): void {
  const user = useUser();
  const language = useLanguage();
  const save = useSaveLanguage();
  const chosen = user.data?.language;
  const loaded = user.isSuccess;
  const saveLanguage = save.mutate;
  useEffect(() => {
    if (!loaded) return;
    if (chosen) setLanguage(chosen);
    else saveLanguage(language);
    // Only when the user arrives or changes their choice: a switch saves itself.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [loaded, chosen]);
}

/** Switch the interface, and save the choice with the settings when signed in. */
export function useChooseLanguage(): (language: Language) => void {
  const save = useSaveLanguage();
  return (language) => {
    setLanguage(language);
    save.mutate(language);
  };
}
