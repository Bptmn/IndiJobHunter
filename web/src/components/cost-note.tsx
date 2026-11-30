/**
 * A note where the user adds what multiplies a run's searches (keywords, places): a run's cost
 * grows with each one, and the FAQ's first answer says how it adds up.
 */
import { CircleHelp, TrendingUp } from "lucide-react";
import { Link } from "react-router";

import { useMessages } from "@/i18n";

export function CostNote({ text }: { text: string }) {
  const messages = useMessages();
  return (
    <div className="flex flex-col items-start gap-2 text-sm text-muted-foreground">
      <p className="flex gap-2">
        <TrendingUp aria-hidden className="mt-0.5 size-4 shrink-0" />
        <span>{text}</span>
      </p>
      <Link
        to="/faq#cost"
        className="ml-6 inline-flex h-9 items-center gap-1.5 rounded-full border-[1.5px] border-muted px-3.5 font-semibold text-brand hover:bg-brand-soft"
      >
        <CircleHelp aria-hidden className="size-4" />
        {messages.costNote.link}
      </Link>
    </div>
  );
}
