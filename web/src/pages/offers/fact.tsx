import type { LucideIcon } from "lucide-react";
import type { ReactNode } from "react";

import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { useMessages } from "@/i18n";
import { cn } from "@/lib/utils";

const sizeClasses = {
  md: { text: "gap-2.5 text-[15px]", icon: "size-5" },
  sm: { text: "gap-1.5 text-[13px] text-muted-foreground", icon: "size-4" },
};

/**
 * One piece of information about an offer (rate, work mode, duration...): an icon and a text,
 * with no fill or outline, so it never reads as something to click. Its name ("Daily rate")
 * shows on hover and is read by screen readers, since an icon alone can be ambiguous. The warning
 * tone marks what the user should check, such as a requirement the offer does not state.
 */
export function Fact({
  icon: Icon,
  label,
  size = "md",
  tone,
  children,
}: {
  icon: LucideIcon;
  label: string;
  size?: keyof typeof sizeClasses;
  tone?: "warning";
  children: ReactNode;
}) {
  const messages = useMessages();
  return (
    // A short delay, so moving the mouse across a list does not flash every fact's name.
    <Tooltip delayDuration={400}>
      <TooltipTrigger asChild>
        <span className={cn("inline-flex items-center", sizeClasses[size].text, tone && "text-warning")}>
          <Icon aria-hidden className={cn("shrink-0", tone ? "text-warning" : "text-muted-foreground", sizeClasses[size].icon)} />
          <span className="sr-only">
            {label}
            {messages.ui.colon}
          </span>
          {children}
        </span>
      </TooltipTrigger>
      <TooltipContent side="top" sideOffset={4}>
        {label}
      </TooltipContent>
    </Tooltip>
  );
}
