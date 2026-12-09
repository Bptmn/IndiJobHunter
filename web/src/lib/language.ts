/**
 * The language of the interface and the one saved with the settings, kept in step
 * (docs/decisions.md, "English by default, French as an option").
 *
 * The saved choice wins: signing in on a new device switches to it. Until the user has chosen,
 * the saved one is this browser's, which the sign-in page may have set. On a demo, whose settings
 * every visitor shares, each browser keeps its own and saves nothing.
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
  const demo = user.data?.demo ?? false;
  const loaded = user.isSuccess;
  const saveLanguage = save.mutate;
  useEffect(() => {
    if (!loaded) return;
    if (chosen) setLanguage(chosen);
    else if (!demo) saveLanguage(language);
    // Only when the user arrives or changes their choice: a switch saves itself.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [loaded, chosen]);
}

/** Switch the interface, and save the choice with the settings when signed in, but on a demo. */
export function useChooseLanguage(): (language: Language) => void {
  const save = useSaveLanguage();
  const demo = useUser().data?.demo ?? false;
  return (language) => {
    setLanguage(language);
    if (!demo) save.mutate(language);
  };
}
