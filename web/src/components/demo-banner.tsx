/**
 * On a demo instance (`GET /me` says so), a line above every page: the data is invented and comes
 * back every night, runs are off, and the app is installed from its repository for one's own
 * search (docs/deployment.md, "A demo instance").
 */
import { ArrowUpRight, FlaskConical } from "lucide-react";

import { useMessages } from "@/i18n";
import { useUser } from "@/lib/queries";

/** Where the app is installed from: the public repository, which its README starts from. */
export const REPOSITORY_URL = "https://github.com/Bptmn/IndiJobHunter";

export function DemoBanner() {
  const messages = useMessages();
  const demo = useUser().data?.demo ?? false;
  if (!demo) return null;
  return (
    <aside
      aria-label={messages.demo.label}
      className="mx-4 mt-4 flex flex-col gap-3 rounded-4xl bg-muted px-5 py-4 text-sm sm:flex-row sm:items-center sm:justify-between md:mx-9 md:mt-6"
    >
      <p className="flex gap-2.5">
        <FlaskConical aria-hidden className="mt-0.5 size-4 shrink-0" />
        <span>{messages.demo.text}</span>
      </p>
      <a
        href={REPOSITORY_URL}
        target="_blank"
        rel="noopener noreferrer"
        className="inline-flex h-10 shrink-0 items-center gap-1.5 self-start rounded-full bg-background px-4 font-semibold text-brand outline-none hover:bg-brand-soft focus-visible:ring-3 focus-visible:ring-ring/50 sm:self-auto"
      >
        {messages.demo.install}
        <ArrowUpRight aria-hidden className="size-4" />
      </a>
    </aside>
  );
}
