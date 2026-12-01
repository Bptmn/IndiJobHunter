/**
 * A note where the user adds what multiplies a run's searches (keywords, places) or the days a
 * first run reads back: a run's cost grows with each one. Its button opens, in place, the FAQ's
 * answer on how the cost adds up, so the onboarding's steps never send the user away.
 */
import { CircleHelp, TrendingUp } from "lucide-react";
import { useId } from "react";

import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { useMessages } from "@/i18n";

export function CostNote({ text }: { text: string }) {
  const messages = useMessages();
  const titleId = useId();
  // The FAQ's answer itself, so the bubble and the FAQ page never tell it two ways.
  const answer = messages.faq.questions.find((entry) => entry.id === "cost")?.answer ?? [];
  return (
    <div className="flex flex-col items-start gap-2 text-sm text-muted-foreground">
      <p className="flex gap-2">
        <TrendingUp aria-hidden className="mt-0.5 size-4 shrink-0" />
        <span>{text}</span>
      </p>
      <Popover>
        <PopoverTrigger className="ml-6 inline-flex h-9 items-center gap-1.5 rounded-full border-[1.5px] border-muted px-3.5 font-semibold text-brand outline-none hover:bg-brand-soft focus-visible:ring-3 focus-visible:ring-ring/50 data-[state=open]:bg-brand-soft">
          <CircleHelp aria-hidden className="size-4" />
          {messages.costNote.link}
        </PopoverTrigger>
        <PopoverContent
          align="start"
          sideOffset={8}
          collisionPadding={16}
          aria-labelledby={titleId}
          className="max-h-(--radix-popover-content-available-height) w-[min(30rem,calc(100vw-2rem))] gap-3 overflow-y-auto rounded-[28px] p-5 text-[15px] leading-relaxed"
        >
          <h2 id={titleId} className="text-base font-bold">
            {messages.costNote.link}
          </h2>
          {answer.map((paragraph) => (
            <p key={paragraph}>{paragraph}</p>
          ))}
        </PopoverContent>
      </Popover>
    </div>
  );
}
