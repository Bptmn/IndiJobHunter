import { ChevronDown, type LucideIcon } from "lucide-react";

import { cn } from "@/lib/utils";

/**
 * One choice among a few, as the browser's own picker, such as the inbox's order. Filled like the
 * other controls, so it reads as clickable.
 */
export function ChoiceSelect<T extends string>({
  label,
  value,
  options,
  onChange,
  className,
}: {
  label: string;
  value: T;
  options: { value: T; label: string }[];
  onChange: (value: T) => void;
  className?: string;
}) {
  return (
    <div className={cn("relative", className)}>
      <select
        aria-label={label}
        value={value}
        onChange={(event) => onChange(event.target.value as T)}
        className="h-11 w-full appearance-none rounded-full bg-card pr-11 pl-4 font-semibold outline-none focus-visible:ring-3 focus-visible:ring-ring/50"
      >
        {options.map((option) => (
          <option key={option.value} value={option.value}>
            {option.label}
          </option>
        ))}
      </select>
      <ChevronDown aria-hidden className="pointer-events-none absolute top-1/2 right-4 size-4 -translate-y-1/2 text-muted-foreground" />
    </div>
  );
}

/**
 * The same choice behind an outlined round icon, for a secondary choice on a phone: the phone's
 * own picker opens over it, and the page writes the chosen value beside it as information.
 */
export function IconChoiceSelect<T extends string>({
  icon: Icon,
  label,
  value,
  options,
  onChange,
}: {
  icon: LucideIcon;
  label: string;
  value: T;
  options: { value: T; label: string }[];
  onChange: (value: T) => void;
}) {
  return (
    <span className="relative inline-flex size-11 shrink-0 items-center justify-center rounded-full border border-border bg-background transition-colors hover:bg-muted has-[select:focus-visible]:ring-3 has-[select:focus-visible]:ring-ring/50 dark:border-input dark:bg-input/30 dark:hover:bg-input/50">
      <Icon aria-hidden className="size-4" />
      <select
        aria-label={label}
        value={value}
        onChange={(event) => onChange(event.target.value as T)}
        className="absolute inset-0 cursor-pointer appearance-none rounded-full opacity-0 outline-none"
      >
        {options.map((option) => (
          <option key={option.value} value={option.value}>
            {option.label}
          </option>
        ))}
      </select>
    </span>
  );
}
