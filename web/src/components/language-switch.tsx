import { Languages } from "lucide-react";

import { LANGUAGE_NAMES, LANGUAGES, setLanguage, useLanguage, useMessages, type Language } from "@/i18n";
import { cn } from "@/lib/utils";

/**
 * English or French: the language icon, then one button per language, each named in its own
 * language. `onChoose` keeps the choice; without it, only this browser does (before signing in).
 */
export function LanguageSwitch({ onChoose = setLanguage, className }: { onChoose?: (language: Language) => void; className?: string }) {
  const current = useLanguage();
  const text = useMessages().language;
  return (
    <div role="group" aria-label={text.label} className={cn("flex items-center gap-3", className)}>
      <Languages aria-hidden className="size-5 shrink-0 text-muted-foreground" />
      <div className="inline-flex gap-1 rounded-full bg-muted p-1">
        {LANGUAGES.map((language) => {
          const chosen = language === current;
          return (
            <button
              key={language}
              type="button"
              lang={language}
              aria-pressed={chosen}
              onClick={() => onChoose(language)}
              className={cn(
                "inline-flex h-9 items-center rounded-full px-3 text-sm font-semibold transition-colors outline-none focus-visible:ring-3 focus-visible:ring-ring/50",
                chosen ? "bg-primary text-primary-foreground" : "text-muted-foreground hover:bg-accent hover:text-foreground",
              )}
            >
              {LANGUAGE_NAMES[language]}
            </button>
          );
        })}
      </div>
    </div>
  );
}
