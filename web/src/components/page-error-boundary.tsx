import { Component, type ReactNode } from "react";

import { Button } from "@/components/ui/button";
import { useMessages } from "@/i18n";

/**
 * A page that fails while rendering shows what failed, instead of leaving the whole screen empty;
 * the sidebar stays, so the other pages remain reachable. The shell gives it the page's address
 * as key, so going to another page starts afresh.
 */
export class PageErrorBoundary extends Component<{ children: ReactNode }, { error: Error | null }> {
  state: { error: Error | null } = { error: null };

  static getDerivedStateFromError(error: Error) {
    return { error };
  }

  render() {
    const { error } = this.state;
    if (!error) return this.props.children;
    return <PageError error={error} />;
  }
}

function PageError({ error }: { error: Error }) {
  const text = useMessages().pageError;
  return (
    <div role="alert" className="flex max-w-2xl flex-col gap-3 px-4 pt-5 pb-12 md:px-9 md:pt-9">
      <h1 className="text-[28px] leading-tight font-bold tracking-[-0.03em]">{text.title}</h1>
      <p className="text-muted-foreground">{text.explain}</p>
      <pre className="overflow-x-auto rounded-2xl bg-muted p-4 text-sm whitespace-pre-wrap">{error.message}</pre>
      <Button variant="secondary" className="self-start" onClick={() => window.location.reload()}>
        {text.reload}
      </Button>
    </div>
  );
}
