import { Monitor, Moon, Sun, type LucideIcon } from "lucide-react";

import { useMessages } from "@/i18n";
import { THEME_PREFERENCES, useThemePreference, type ThemePreference } from "@/lib/theme";
import { cn } from "@/lib/utils";

const themeIcons: Record<ThemePreference, LucideIcon> = {
  system: Monitor,
  light: Sun,
  dark: Moon,
};

/** System, light or dark: one button each, an icon and its name; the system's is the default. */
export function ThemeSwitch() {
  const text = useMessages().theme;
  const [preference, setPreference] = useThemePreference();
  return (
    <div role="group" aria-label={text.label} className="inline-flex flex-wrap gap-1 self-start rounded-[26px] bg-muted p-1">
      {THEME_PREFERENCES.map((option) => {
        const Icon = themeIcons[option];
        const chosen = option === preference;
        return (
          <button
            key={option}
            type="button"
            aria-pressed={chosen}
            onClick={() => setPreference(option)}
            className={cn(
              "inline-flex h-9 items-center gap-2 rounded-full px-3 text-sm font-semibold transition-colors outline-none focus-visible:ring-3 focus-visible:ring-ring/50",
              chosen ? "bg-primary text-primary-foreground" : "text-muted-foreground hover:bg-accent hover:text-foreground",
            )}
          >
            <Icon aria-hidden className="size-4" />
            {text[option]}
          </button>
        );
      })}
    </div>
  );
}
