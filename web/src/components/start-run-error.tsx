/**
 * Why a run did not start. A run the API refuses for something it needs of the profile or the
 * settings (`422`: what the user looks for, the home city of hybrid or onsite work, a source left)
 * names the field; the interface links to the page that holds it, as the API's messages are
 * English. Any other failure is told by `errorText`.
 */
import { Link } from "react-router";

import { ApiError } from "@/api/client";
import { Button } from "@/components/ui/button";
import { useMessages } from "@/i18n";
import { errorText } from "@/lib/error-text";
import { pageOfField } from "@/lib/issues";
import { cn } from "@/lib/utils";

export function StartRunError({ error, className }: { error: Error | null; className?: string }) {
  const messages = useMessages();
  const fields = error instanceof ApiError && error.status === 422 ? error.issues : [];
  const pages = [...new Set(fields.map((issue) => pageOfField(issue.field)))].filter((page) => page !== null);
  return (
    <div role="alert" className={cn("flex flex-col items-start gap-2 text-sm text-destructive", className)}>
      <p>{errorText(error, messages.run.startFailed)}</p>
      {pages.map((page) => (
        // An outlined pill: the banner it sits on is filled, where a muted outline would vanish.
        <Button key={page} asChild variant="outline" className="h-9 px-3.5 text-brand">
          <Link to={`/${page}`}>{messages.run.completeOn(messages.pages[page])}</Link>
        </Button>
      ))}
    </div>
  );
}
