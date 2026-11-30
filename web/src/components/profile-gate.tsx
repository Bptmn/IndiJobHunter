import type { ReactNode } from "react";
import { Navigate } from "react-router";

import { Page } from "@/components/page";
import { Button } from "@/components/ui/button";
import { useMessages } from "@/i18n";
import { useProfile } from "@/lib/queries";

/** A page about the user's profile: its content once the profile is saved, the onboarding before. */
export function ProfileGate({ title, children }: { title: string; children: ReactNode }) {
  const profile = useProfile();
  // Before the profile exists, the onboarding comes first.
  if (profile.data === null) return <Navigate to="/onboarding" replace />;
  // Once loaded, the page stays even when a later refresh fails (the API redeploying while the tab
  // was in the background): a text being typed is never swapped for an error.
  if (profile.data) return children;
  // A failed request is not a missing profile.
  if (profile.isError) return <ProfileLoadFailed title={title} onRetry={() => void profile.refetch()} />;
  return <Page title={title}>{null}</Page>;
}

/** The profile could not be loaded, and nothing was before: the page says so, and offers to try again. */
export function ProfileLoadFailed({ title, onRetry }: { title: string; onRetry: () => void }) {
  const messages = useMessages();
  return (
    <Page title={title}>
      <p className="text-muted-foreground">{messages.profile.loadFailed}</p>
      <Button variant="secondary" className="self-start" onClick={onRetry}>
        {messages.offers.retry}
      </Button>
    </Page>
  );
}
