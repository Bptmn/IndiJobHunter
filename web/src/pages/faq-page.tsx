/**
 * Questions and answers: how a run's cost adds up and its orders of magnitude, how long a run
 * takes, why so few offers are kept, how to get better offers for less, what a change of the
 * profile does, where an offer went, why a source fails, what the proxy and the LinkedIn session
 * are for, and where the user's data goes. One card per question, its answer folded under it
 * until the question is clicked, each reachable by its anchor (`/faq#cost`, the link of the cost
 * notes on the Keywords and Search criteria pages), which opens that answer.
 */
import { useEffect, useState } from "react";
import { ChevronDown } from "lucide-react";
import { useLocation } from "react-router";
import { cn } from "cn";

import { Page } from "@/components/page";
import { useMessages } from "@/i18n";

export function FaqPage() {
  const messages = useMessages();
  const text = messages.faq;
  const { hash } = useLocation();
  // The answer a link names is open, at the first render as when the anchor changes on a page
  // already shown (the browser's Back to `/faq#cost`).
  const [opened, setOpened] = useState<ReadonlySet<string>>(() => new Set(hash ? [hash.slice(1)] : []));
  const [openedForHash, setOpenedForHash] = useState(hash);
  if (hash !== openedForHash) {
    setOpenedForHash(hash);
    if (hash) setOpened((current) => new Set(current).add(hash.slice(1)));
  }
  // The router does not scroll to an anchor: the answer a link names comes into view.
  useEffect(() => {
    if (hash) document.getElementById(hash.slice(1))?.scrollIntoView();
  }, [hash]);

  function toggle(id: string) {
    setOpened((current) => {
      const next = new Set(current);
      if (!next.delete(id)) next.add(id);
      return next;
    });
  }

  return (
    <Page title={text.title} narrow>
      <p className="max-w-3xl text-muted-foreground">{text.intro}</p>
      <div className="flex max-w-3xl flex-col gap-3">
        {text.questions.map((entry) => {
          const open = opened.has(entry.id);
          return (
            <section key={entry.id} id={entry.id} className="scroll-mt-6 rounded-4xl bg-card">
              {/* A heading holding its button, so the questions read as headings and toggle as buttons. */}
              <h2 className="text-lg font-bold tracking-[-0.01em]">
                <button
                  type="button"
                  id={`${entry.id}-question`}
                  aria-expanded={open}
                  aria-controls={`${entry.id}-answer`}
                  onClick={() => toggle(entry.id)}
                  className="group flex w-full items-center justify-between gap-4 rounded-4xl p-5 text-left outline-none focus-visible:ring-3 focus-visible:ring-ring/50 md:px-7"
                >
                  {entry.question}
                  <span className="flex size-9 shrink-0 items-center justify-center rounded-full bg-secondary text-secondary-foreground transition-colors group-hover:bg-[color-mix(in_oklch,var(--secondary),var(--foreground)_5%)]">
                    <ChevronDown aria-hidden className={cn("size-5 transition-transform", open && "rotate-180")} />
                  </span>
                </button>
              </h2>
              {/* No region role: with this many answers open at once, landmarks would crowd a screen reader's list. */}
              <div id={`${entry.id}-answer`} hidden={!open} className="px-5 pb-5 md:px-7 md:pb-7">
                {entry.list ? (
                  <ul className="flex list-disc flex-col gap-2 pl-5 text-[15px] leading-relaxed">
                    {entry.answer.map((point) => (
                      <li key={point}>{point}</li>
                    ))}
                  </ul>
                ) : (
                  <div className="flex flex-col gap-3">
                    {entry.answer.map((paragraph) => (
                      <p key={paragraph} className="text-[15px] leading-relaxed">
                        {paragraph}
                      </p>
                    ))}
                  </div>
                )}
              </div>
            </section>
          );
        })}
      </div>
    </Page>
  );
}
